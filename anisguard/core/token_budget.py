#!/usr/bin/env python3
"""Per-model token-window budget tracker and deterministic auto-save/compaction controller.

Tracks active session token consumption against exact per-model context windows
(the owner's limit first, then the host-reported `model_context_window`, then
calibrated model-family defaults) and drives two deterministic thresholds, but only
from an exact count against a known limit:
- >= 65% (`soft_flush`): flush episodic/work-journal + HeLa + compiled tier circuit.
- >= 80% (`auto_compact_ready`): write lossless structured causal PreCompact snapshot
  (preserving `why_root_cause`, `rejected_paths`, `owner_intent`, `open_micro_threads`,
  `active_anchors`, and bitemporal `valid_at`/`invalid_at` markers) and arm clean
  Turn-1 post-compaction reload.

Strictly zero-LLM, zero-daemon, atomic, and bounded (<10 ms per hook call).
"""

from __future__ import annotations

import contextlib
import json
import os
import re
import sys
import uuid
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from anisguard.core import model_context

TOKEN_BUDGET_STATE_REL = ".agents/working/token-budget-state-v1.json"
CACHE_EPOCH_STATE_REL = ".agents/working/cache-epoch-v1.json"
SOFT_FLUSH_RATIO = 0.65
AUTO_COMPACT_RATIO = 0.80
DEFAULT_MODEL_WINDOW = 128_000
MAX_TRANSCRIPT_TAIL_BYTES = 64 * 1024

_TOKEN_COUNT_RE = re.compile(r'"total_tokens"\s*:\s*(\d+)')
_WINDOW_RE = re.compile(r'"model_context_window"\s*:\s*(\d+)')


def _lock_fd(fd: int) -> None:
    if sys.platform == "win32":
        import msvcrt

        msvcrt.locking(fd, msvcrt.LK_LOCK, 1)
    elif os.name == "posix":
        import fcntl

        fcntl.flock(fd, fcntl.LOCK_EX)


def _unlock_fd(fd: int) -> None:
    if sys.platform == "win32":
        import msvcrt

        os.lseek(fd, 0, os.SEEK_SET)
        msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)
    elif os.name == "posix":
        import fcntl

        fcntl.flock(fd, fcntl.LOCK_UN)


@contextlib.contextmanager
def advisory_file_lock(lock_path: Path) -> Iterator[None]:
    """Cross-platform exclusive advisory lock (0-byte 0o600 regular file, symlink-safe)."""
    if lock_path.is_symlink():
        raise OSError(f"refusing to lock symlink: {lock_path}")
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    flags = os.O_RDWR | os.O_CREAT | getattr(os, "O_NOFOLLOW", 0)
    fd = os.open(lock_path, flags, 0o600)
    try:
        _lock_fd(fd)
        yield
    finally:
        try:
            _unlock_fd(fd)
        except OSError:
            # silent-fallback-allow: unlock best-effort before closing lock descriptor
            pass
        os.close(fd)


def atomic_write_json_secure(
    path: Path, obj: dict[str, Any], *, fsync: bool = False
) -> None:
    """Atomic symlink-safe JSON write using O_EXCL/O_NOFOLLOW/0o600 temp file."""
    if path.is_symlink():
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.parent / f".{path.name}.{uuid.uuid4().hex}.tmp"
    flags = (
        os.O_WRONLY
        | os.O_CREAT
        | os.O_EXCL
        | getattr(os, "O_NOFOLLOW", 0)
        | getattr(os, "O_BINARY", 0)
    )
    fd = os.open(tmp, flags, 0o600)
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(
                (
                    json.dumps(obj, indent=2, sort_keys=True, ensure_ascii=False) + "\n"
                ).encode("utf-8")
            )
            handle.flush()
            if fsync:
                os.fsync(handle.fileno())
        os.replace(tmp, path)
    finally:
        try:
            tmp.unlink()
        except FileNotFoundError:
            pass


def _utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def resolve_model_context_window(
    model_name: str | None = None,
    reported_window: int | None = None,
    *,
    effective_cap: int | None = None,
    client: str = "",
) -> tuple[int, str]:
    """Return `(window_tokens, source_label)` for the active model.

    `default_fallback` means the limit is unknown; do not act on its percentage.
    """
    if chosen := model_context.owner_window(model_name):
        win, source = chosen
    elif (
        isinstance(reported_window, int)
        and not isinstance(reported_window, bool)
        and reported_window >= 4_096
    ):
        win = reported_window
        source = "host_reported"
    else:
        win, source = model_context.known_window(model_name, client) or (
            DEFAULT_MODEL_WINDOW,
            "default_fallback",
        )
    if isinstance(effective_cap, int) and effective_cap >= 4_096:
        win = min(win, effective_cap)
    return win, source


_pos_int = model_context.positive_int


def _extract_nested_usage(
    payload: dict[str, Any], used: int | None, window: int | None
) -> tuple[int | None, int | None]:
    usage = (
        payload.get("usage") or payload.get("token_usage") or payload.get("tokenUsage")
    )
    if isinstance(usage, dict):
        if used is None:
            used = model_context.request_tokens(usage)
        if window is None:
            window = _pos_int(
                usage.get("model_context_window") or usage.get("context_window")
            )
    tc = payload.get("token_count")
    info = tc.get("info") if isinstance(tc, dict) else None
    if isinstance(info, dict):
        if window is None:
            window = _pos_int(info.get("model_context_window"))
        last_u = info.get("last_token_usage") or info.get("total_token_usage")
        if used is None and isinstance(last_u, dict):
            used = model_context.request_tokens(last_u)
    return used, window


def extract_usage_from_payload(
    payload: dict[str, Any] | None,
) -> tuple[int | None, int | None, str]:
    """Extract `(used_tokens, reported_window, model_name)` from multi-host hook payloads."""
    if not isinstance(payload, dict):
        return None, None, ""
    model_name = str(
        payload.get("model")
        or payload.get("model_name")
        or payload.get("modelName")
        or (payload.get("usage") or {}).get("model")
        or ""
    ).strip()[:120]

    used: int | None = None
    for key in ("context_tokens", "active_tokens", "total_tokens", "input_tokens"):
        v = _pos_int(payload.get(key))
        if v is not None:
            used = v
            break
    context_window = payload.get("context_window")
    if isinstance(context_window, dict):
        context_window = context_window.get("context_window_size")
    window = _pos_int(payload.get("model_context_window") or context_window)
    used, window = _extract_nested_usage(payload, used, window)
    return used, window, model_name


def _inspect_transcript_tail_details(
    transcript_path: str | Path | None,
    *,
    baseline_bytes: int = 0,
) -> tuple[int | None, int | None, int]:
    """Return `(estimated_or_exact_tokens, exact_window, transcript_size_bytes)`."""
    if not transcript_path:
        return None, None, 0
    p = Path(transcript_path)
    try:
        if p.is_symlink() or not p.is_file():
            return None, None, 0
        size = p.stat().st_size
        base = max(0, int(baseline_bytes))
        if base > size:
            # Transcript was truncated/rotated after compaction.
            base = 0
        read_start = max(base, size - MAX_TRANSCRIPT_TAIL_BYTES)
        with open(p, "rb") as fh:
            if read_start > 0:
                fh.seek(read_start)
            tail = fh.read(MAX_TRANSCRIPT_TAIL_BYTES).decode("utf-8", errors="replace")
    except OSError:
        # silent-fallback-allow: transcript file may be absent or rotated mid-turn
        return None, None, 0

    tok_matches = _TOKEN_COUNT_RE.findall(tail)
    win_matches = _WINDOW_RE.findall(tail)
    exact_tokens = int(tok_matches[-1]) if tok_matches else None
    exact_window = int(win_matches[-1]) if win_matches else None
    effective_bytes = max(0, size - base)
    if exact_tokens is None and effective_bytes > 0:
        # Calibrated fallback: ~4.2 UTF-8 bytes per JSONL transcript token
        exact_tokens = max(1, int(effective_bytes / 4.2))
    return exact_tokens, exact_window, size


def inspect_transcript_tail_tokens(
    transcript_path: str | Path | None,
    *,
    baseline_bytes: int = 0,
) -> tuple[int | None, int | None]:
    """Bounded tail-read (<=64 KiB) of a host transcript JSONL for exact or byte-estimated tokens."""
    tokens, window, _ = _inspect_transcript_tail_details(
        transcript_path, baseline_bytes=baseline_bytes
    )
    return tokens, window


def _atomic_write_json(path: Path, obj: dict[str, Any]) -> None:
    atomic_write_json_secure(path, obj, fsync=False)


def load_token_budget_state(repo: Path) -> dict[str, Any]:
    path = repo / TOKEN_BUDGET_STATE_REL
    if not path.is_file() or path.is_symlink():
        return {
            "schema_version": 1,
            "sessions": {},
            "latest_session_id": "",
            "updated_at": "",
        }
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(raw, dict) and isinstance(raw.get("sessions"), dict):
            return raw
    except (OSError, json.JSONDecodeError):
        # silent-fallback-allow: missing or corrupt token-budget-state-v1.json resets cleanly
        pass
    return {
        "schema_version": 1,
        "sessions": {},
        "latest_session_id": "",
        "updated_at": "",
    }


def _estimate_used_tokens(
    *,
    event_name: str,
    p_used: int | None,
    t_used: int | None,
    prev_est: int,
    window_tokens: int,
    compact_threshold: float,
    delta_bytes: int,
) -> tuple[int, str]:
    if event_name == "PreCompact":
        used = (
            p_used
            if p_used is not None
            else max(prev_est, int(window_tokens * compact_threshold))
        )
        return max(0, int(used)), "precompact_event"
    if p_used is not None:
        return max(0, int(p_used)), "payload_exact"
    if t_used is not None:
        return max(0, int(max(t_used, prev_est))), "transcript_tail"
    increment = max(0, int(delta_bytes / 3.8)) + (
        650 if event_name == "PostToolUse" else 420
    )
    return max(0, int(prev_est + increment)), "calibrated_estimator"


def _classify_budget_zone(
    ratio: float, soft_threshold: float, compact_threshold: float
) -> tuple[str, str]:
    if ratio >= compact_threshold:
        return "auto_compact_ready", "lossless_precompact_and_reload"
    if ratio >= soft_threshold:
        return "soft_flush", "flush_episodic_hela_and_circuit"
    return "healthy", "none"


def _persist_token_budget_state(
    repo: Path, state: dict[str, Any], sid: str, entry: dict[str, Any]
) -> None:
    sessions = state.setdefault("sessions", {})
    sessions[sid] = entry
    if len(sessions) > 24:
        ordered = sorted(
            sessions.items(),
            key=lambda kv: str((kv[1] or {}).get("updated_at") or ""),
        )
        state["sessions"] = dict(ordered[-24:])
    state["latest_session_id"] = sid
    state["updated_at"] = entry["updated_at"]
    try:
        _atomic_write_json(repo / TOKEN_BUDGET_STATE_REL, state)
    except OSError:
        # silent-fallback-allow: non-blocking hook telemetry on read-only workspaces
        pass


def _budget_lock_path(repo: Path) -> Path:
    return Path(repo) / ".agents" / "working" / ".token-budget-state.lock"


def _epoch_lock_path(repo: Path) -> Path:
    return Path(repo) / ".agents" / "working" / ".cache-epoch.lock"


def _resolve_transcript_baseline(prev: dict[str, Any], raw_tpath: str) -> int:
    if not raw_tpath:
        return 0
    prev_path = str(prev.get("transcript_path") or "")
    if prev_path and prev_path != raw_tpath:
        return 0
    return max(0, int(prev.get("transcript_bytes_at_compaction") or 0))


@dataclass(frozen=True)
class _SessionContext:
    """What is known about one conversation's size, and how reliably."""

    used: int | None
    estimated: int | None
    window: int
    window_source: str
    reported_window: int | None
    model: str
    client: str
    transcript_path: str
    baseline_bytes: int
    transcript_bytes: int
    source: str


def _carried_window(prev: dict[str, Any], model: str, client: str) -> int | None:
    """Reuse an earlier reported limit only for the same model in the same client."""
    before = str(prev.get("model") or "")
    same_model = model_context.normalize_model(
        "" if before == "unknown" else before
    ) == model_context.normalize_model(model)
    if same_model and str(prev.get("client") or "") == client:
        return prev.get("reported_window")
    return None


def _read_session_context(
    repo: Path,
    prev: dict[str, Any],
    payload: dict[str, Any] | None,
    model_name: str | None,
    reported_window: int | None,
) -> _SessionContext:
    """Prefer exact counts from the client, then from its log, then an estimate."""
    used, window, model = extract_usage_from_payload(payload)
    source = "payload_exact"
    path = str(
        (payload or {}).get("transcript_path")
        or (payload or {}).get("transcriptPath")
        or prev.get("transcript_path")
        or ""
    ).strip()[:512]
    baseline = _resolve_transcript_baseline(prev, path)
    reading = (
        model_context.read_transcript(path, baseline_bytes=baseline) if path else None
    )
    client = reading.client if reading else str(prev.get("client") or "")
    estimated, tail_window, size = _inspect_transcript_tail_details(
        path or None, baseline_bytes=baseline
    )
    if reading:
        tail_window = reading.window
        if used is None:
            used, source = reading.used, "transcript_exact"
    if not client and (
        ".claude" in Path(path).parts or str(model).startswith("claude-")
    ):
        client = "claude"
        # Claude Code logs quote other files, so text found there is not a limit.
        tail_window = None
    model = str(
        model_name or model or (reading.model if reading else "") or prev.get("model")
    )
    model = "" if model in ("None", "unknown") else model.strip()[:120]
    reported = (
        reported_window or window or tail_window or _carried_window(prev, model, client)
    )
    limit, limit_source = resolve_model_context_window(
        model,
        reported,
        client=client,
        effective_cap=(
            model_context.claude_compact_window(
                model,
                reported or (model_context.known_window(model, client) or (0, ""))[0],
                repo,
            )
            if client == "claude"
            else None
        ),
    )
    return _SessionContext(
        used=used,
        estimated=estimated,
        window=limit,
        window_source=limit_source,
        reported_window=reported,
        model=model,
        client=client,
        transcript_path=path,
        baseline_bytes=baseline,
        transcript_bytes=size,
        source=source,
    )


def _evaluate_token_budget_entry(
    repo: Path,
    prev: dict[str, Any],
    *,
    sid: str,
    event_name: str,
    payload: dict[str, Any] | None,
    delta_bytes: int,
    model_name: str | None,
    reported_window: int | None,
    soft_threshold: float,
    compact_threshold: float,
) -> tuple[dict[str, Any], bool, bool]:
    context = _read_session_context(repo, prev, payload, model_name, reported_window)
    window_tokens = context.window
    baseline_bytes, t_size = context.baseline_bytes, context.transcript_bytes
    prev_est = int(prev.get("used_tokens") or 0)
    turns = int(prev.get("turns") or 0) + (
        1 if event_name in ("UserPromptSubmit", "SessionStart", "PreInvocation") else 0
    )
    tool_calls = int(prev.get("tool_calls") or 0) + (
        1 if event_name == "PostToolUse" else 0
    )
    used_tokens, estimation_source = _estimate_used_tokens(
        event_name=event_name,
        p_used=context.used,
        t_used=context.estimated,
        prev_est=prev_est,
        window_tokens=window_tokens,
        compact_threshold=compact_threshold,
        delta_bytes=delta_bytes,
    )
    if estimation_source == "payload_exact":
        estimation_source = context.source
    ratio = round(max(0.0, min(1.0, used_tokens / max(1, window_tokens))), 4)
    zone, recommended_action = _classify_budget_zone(
        ratio, soft_threshold, compact_threshold
    )

    # Only an exact count against a known limit may drive automatic actions. A
    # guess must not use up the one automatic save that a later exact count needs.
    measured = (
        estimation_source in ("payload_exact", "transcript_exact")
        and context.window_source != "default_fallback"
    )
    soft_flushed = bool(prev.get("soft_flushed", False))
    compact_flushed = bool(prev.get("compact_flushed", False))
    trigger_soft_flush = (
        measured and zone in ("soft_flush", "auto_compact_ready") and not soft_flushed
    )
    trigger_auto_compact = (
        measured and zone == "auto_compact_ready" and not compact_flushed
    )
    if trigger_soft_flush:
        soft_flushed = True
    if trigger_auto_compact or event_name == "PreCompact":
        compact_flushed = True
        soft_flushed = True
    if event_name == "PreCompact":
        compaction_phase = "host_precompact"
        next_baseline = t_size if t_size > 0 else baseline_bytes
    elif zone == "auto_compact_ready":
        compaction_phase = "threshold_reached"
        next_baseline = baseline_bytes
    else:
        compaction_phase = str(prev.get("compaction_phase") or "active")
        next_baseline = baseline_bytes

    entry = {
        "session_id": sid,
        "model": context.model or "unknown",
        "client": context.client,
        "window_tokens": window_tokens,
        "window_source": context.window_source,
        "reported_window": context.reported_window,
        "measured": measured,
        "used_tokens": used_tokens,
        "ratio": ratio,
        "percent": round(ratio * 100.0, 1),
        "zone": zone,
        "recommended_action": recommended_action,
        "estimation_source": estimation_source,
        "soft_threshold": soft_threshold,
        "compact_threshold": compact_threshold,
        "soft_flushed": soft_flushed,
        "compact_flushed": compact_flushed,
        "compaction_phase": compaction_phase,
        "compacted_epoch": int(prev.get("compacted_epoch") or 0),
        "transcript_path": context.transcript_path,
        "transcript_bytes_at_compaction": int(next_baseline),
        "last_transcript_bytes": int(t_size),
        "turns": turns,
        "tool_calls": tool_calls,
        "last_event": event_name,
        "updated_at": _utc_now(),
    }
    return entry, trigger_soft_flush, trigger_auto_compact


def _remember_reported_window(entry: dict[str, Any]) -> None:
    """Share a reported limit; failing to must not change the recorded budget."""
    try:
        model_context.learn_window(
            entry["model"], entry["client"], entry["reported_window"]
        )
    except OSError as error:
        sys.stderr.write(f"[token_budget] model limit not remembered: {error}\n")


def evaluate_and_record_token_budget(
    repo: Path,
    *,
    session_id: str,
    event_name: str,
    payload: dict[str, Any] | None = None,
    delta_bytes: int = 0,
    model_name: str | None = None,
    reported_window: int | None = None,
    soft_threshold: float = SOFT_FLUSH_RATIO,
    compact_threshold: float = AUTO_COMPACT_RATIO,
    persist: bool = True,
) -> dict[str, Any]:
    """Update per-session token budget accounting and return deterministic zone/action."""
    sid = str(session_id or "default").strip()[:80] or "default"
    should_persist = persist and not _is_read_only_budget_env()
    lock_ctx = (
        advisory_file_lock(_budget_lock_path(repo))
        if should_persist
        else contextlib.nullcontext()
    )
    try:
        with lock_ctx:
            state = load_token_budget_state(repo)
            prev = dict(state.setdefault("sessions", {}).get(sid) or {})
            entry, trigger_soft_flush, trigger_auto_compact = (
                _evaluate_token_budget_entry(
                    repo,
                    prev,
                    sid=sid,
                    event_name=event_name,
                    payload=payload,
                    delta_bytes=delta_bytes,
                    model_name=model_name,
                    reported_window=reported_window,
                    soft_threshold=soft_threshold,
                    compact_threshold=compact_threshold,
                )
            )
            if should_persist:
                _persist_token_budget_state(repo, state, sid, entry)
                if entry["window_source"] == "host_reported":
                    _remember_reported_window(entry)
    except OSError:
        # silent-fallback-allow: non-blocking hook telemetry on read-only workspaces
        state = load_token_budget_state(repo)
        prev = dict(state.setdefault("sessions", {}).get(sid) or {})
        entry, trigger_soft_flush, trigger_auto_compact = _evaluate_token_budget_entry(
            repo,
            prev,
            sid=sid,
            event_name=event_name,
            payload=payload,
            delta_bytes=delta_bytes,
            model_name=model_name,
            reported_window=reported_window,
            soft_threshold=soft_threshold,
            compact_threshold=compact_threshold,
        )
    return {
        **entry,
        "trigger_soft_flush": trigger_soft_flush,
        "trigger_auto_compact": trigger_auto_compact,
    }


def _stat_transcript_size(raw_path: str) -> int:
    if not raw_path:
        return 0
    try:
        p = Path(raw_path)
        if not p.is_symlink() and p.is_file():
            return int(p.stat().st_size)
    except OSError:
        # silent-fallback-allow: optional transcript may be unavailable on reset
        pass
    return 0


def reset_post_compaction_session_budget(
    repo: Path, *, session_id: str, cache_epoch: int
) -> dict[str, Any]:
    """Reset a session's token budget after real host compaction when fresh Turn 1 begins."""
    sid = str(session_id or "").strip()[:80]
    if not sid or cache_epoch <= 0:
        return {"reset": False}
    read_only = _is_read_only_budget_env()
    lock_ctx = (
        contextlib.nullcontext()
        if read_only
        else advisory_file_lock(_budget_lock_path(repo))
    )
    try:
        with lock_ctx:
            state = load_token_budget_state(repo)
            sessions = state.get("sessions") or {}
            prev = sessions.get(sid) if isinstance(sessions, dict) else None
            if not isinstance(prev, dict):
                return {"reset": False}
            already_epoch = int(prev.get("compacted_epoch") or 0)
            if (
                already_epoch >= cache_epoch
                and prev.get("compaction_phase") != "host_precompact"
            ):
                return {"reset": False, "compacted_epoch": already_epoch}
            t_path = str(prev.get("transcript_path") or "")
            live_size = _stat_transcript_size(t_path)
            baseline = max(
                int(prev.get("transcript_bytes_at_compaction") or 0),
                int(prev.get("last_transcript_bytes") or 0),
                live_size,
            )
            updated = {
                **prev,
                "used_tokens": 0,
                "ratio": 0.0,
                "percent": 0.0,
                "zone": "healthy",
                "recommended_action": "none",
                "estimation_source": "post_compaction_reset",
                "soft_flushed": False,
                "compact_flushed": False,
                "compaction_phase": "post_compaction_ready",
                "compacted_epoch": int(cache_epoch),
                "transcript_bytes_at_compaction": baseline,
                "last_event": "PostCompactionTurn1",
                "updated_at": _utc_now(),
            }
            if read_only:
                return {**updated, "reset": True, "persisted": False}
            _persist_token_budget_state(repo, state, sid, updated)
            return {**updated, "reset": True, "persisted": True}
    except OSError:
        # silent-fallback-allow: non-blocking reset degrades safely on read-only FS
        return {"reset": False, "persisted": False}


def _default_budget_summary(sessions_count: int) -> dict[str, Any]:
    return {
        "active": False,
        "model": "unknown",
        "window_tokens": DEFAULT_MODEL_WINDOW,
        "used_tokens": 0,
        "percent": 0.0,
        "ratio": 0.0,
        "zone": "healthy",
        "compaction_phase": "active",
        "soft_threshold_percent": int(SOFT_FLUSH_RATIO * 100),
        "compact_threshold_percent": int(AUTO_COMPACT_RATIO * 100),
        "sessions_tracked": sessions_count,
    }


def summarize_token_budget(repo: Path, *, session_id: str = "") -> dict[str, Any]:
    """Return per-session (when session_id given) or latest session token-budget summary."""
    state = load_token_budget_state(repo)
    sessions = state.get("sessions") or {}
    if not isinstance(sessions, dict):
        return _default_budget_summary(0)
    req_sid = str(session_id or "").strip()[:80]
    target_id = req_sid if req_sid else str(state.get("latest_session_id") or "")
    entry = sessions.get(target_id) if target_id else None
    if not isinstance(entry, dict):
        return _default_budget_summary(len(sessions))
    return {
        "active": True,
        "session_id": entry.get("session_id", target_id),
        "model": entry.get("model", "unknown"),
        "window_tokens": int(entry.get("window_tokens") or DEFAULT_MODEL_WINDOW),
        "used_tokens": int(entry.get("used_tokens") or 0),
        "percent": float(entry.get("percent") or 0.0),
        "ratio": float(entry.get("ratio") or 0.0),
        "zone": entry.get("zone", "healthy"),
        "recommended_action": entry.get("recommended_action", "none"),
        "estimation_source": entry.get("estimation_source", "calibrated_estimator"),
        "soft_flushed": bool(entry.get("soft_flushed", False)),
        "compact_flushed": bool(entry.get("compact_flushed", False)),
        "compaction_phase": str(entry.get("compaction_phase") or "active"),
        "compacted_epoch": int(entry.get("compacted_epoch") or 0),
        "soft_threshold_percent": int(
            float(entry.get("soft_threshold") or SOFT_FLUSH_RATIO) * 100
        ),
        "compact_threshold_percent": int(
            float(entry.get("compact_threshold") or AUTO_COMPACT_RATIO) * 100
        ),
        "updated_at": entry.get("updated_at", ""),
        "sessions_tracked": len(sessions),
    }


def _is_read_only_budget_env() -> bool:
    for key in ("ANISGUARD_OBSERVER_MODE", "ANISGUARD_CONNECTED_SCOPE_READ_ONLY"):
        if os.environ.get(key, "").strip().lower() in {"1", "true", "yes", "on"}:
            return True
    return False


def _load_raw_cache_epoch(repo: Path) -> dict[str, Any]:
    path = Path(repo) / CACHE_EPOCH_STATE_REL
    if not path.is_file() or path.is_symlink():
        return {}
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
        return raw if isinstance(raw, dict) else {}
    except (OSError, json.JSONDecodeError, ValueError, TypeError):
        # silent-fallback-allow: corrupted cache-epoch state defaults cleanly to epoch 0
        return {}


def read_cache_epoch(repo: Path, *, session_id: str = "") -> dict[str, Any]:
    """Read current monotonic post-compaction cache epoch (session-isolated when session_id set)."""
    raw = _load_raw_cache_epoch(repo)
    if not raw:
        return {
            "schema_version": 2,
            "epoch": 0,
            "global_epoch": 0,
            "reason": "initial",
            "session_id": str(session_id or "")[:80],
            "updated_at": "",
        }
    top_epoch = max(0, int(raw.get("epoch") or 0))
    sessions = raw.get("sessions") if isinstance(raw.get("sessions"), dict) else None
    global_epoch = (
        max(0, int(raw.get("global_epoch") or 0)) if sessions is not None else top_epoch
    )
    sid = str(session_id or "").strip()[:80]
    if sid and sid != "unknown" and sessions is not None:
        entry = sessions.get(sid) if isinstance(sessions.get(sid), dict) else {}
        sess_epoch = max(0, int(entry.get("epoch") or 0))
        effective = max(sess_epoch, global_epoch)
        return {
            "schema_version": 2,
            "epoch": effective,
            "global_epoch": global_epoch,
            "reason": str(entry.get("reason") or raw.get("reason") or "initial")[:80],
            "session_id": sid,
            "updated_at": str(entry.get("updated_at") or raw.get("updated_at") or "")[
                :40
            ],
        }
    return {
        "schema_version": 2 if sessions is not None else 1,
        "epoch": top_epoch,
        "global_epoch": global_epoch,
        "reason": str(raw.get("reason") or "initial")[:80],
        "session_id": str(raw.get("session_id") or "")[:80],
        "updated_at": str(raw.get("updated_at") or "")[:40],
    }


def _prune_epoch_sessions(
    sessions: dict[str, Any], max_items: int = 32
) -> dict[str, Any]:
    if len(sessions) <= max_items:
        return sessions
    ordered = sorted(
        sessions.items(),
        key=lambda kv: str((kv[1] or {}).get("updated_at") or ""),
    )
    return dict(ordered[-max_items:])


def bump_cache_epoch(
    repo: Path,
    *,
    reason: str = "precompact",
    session_id: str = "",
) -> dict[str, Any]:
    """Increment monotonic cache epoch on PreCompact (session-scoped when session_id provided)."""
    sid = str(session_id or "").strip()[:80]
    if _is_read_only_budget_env():
        current = read_cache_epoch(repo, session_id=sid)
        return {**current, "persisted": False, "skipped": "read_only"}
    now_iso = _utc_now()
    clean_reason = str(reason or "precompact")[:80]
    path = Path(repo) / CACHE_EPOCH_STATE_REL
    try:
        with advisory_file_lock(_epoch_lock_path(repo)):
            raw = _load_raw_cache_epoch(repo)
            raw_sessions = raw.get("sessions")
            sessions: dict[str, Any] = (
                dict(raw_sessions) if isinstance(raw_sessions, dict) else {}
            )
            top_epoch = max(0, int(raw.get("epoch") or 0)) + 1
            global_epoch = (
                max(0, int(raw.get("global_epoch") or 0))
                if isinstance(raw_sessions, dict)
                else max(0, int(raw.get("epoch") or 0))
            )
            if sid and sid != "unknown":
                raw_prev = sessions.get(sid)
                prev_sess: dict[str, Any] = (
                    raw_prev if isinstance(raw_prev, dict) else {}
                )
                next_sess_epoch = max(0, int(prev_sess.get("epoch") or 0)) + 1
                sessions[sid] = {
                    "epoch": next_sess_epoch,
                    "reason": clean_reason,
                    "updated_at": now_iso,
                }
                sessions = _prune_epoch_sessions(sessions)
                returned_epoch = max(next_sess_epoch, global_epoch)
            else:
                global_epoch = top_epoch
                returned_epoch = top_epoch

            updated = {
                "schema_version": 2,
                "epoch": top_epoch,
                "global_epoch": global_epoch,
                "reason": clean_reason,
                "session_id": sid,
                "updated_at": now_iso,
                "sessions": sessions,
            }
            atomic_write_json_secure(path, updated, fsync=False)
            return {**updated, "epoch": returned_epoch, "persisted": True}
    except OSError:
        # silent-fallback-allow: non-blocking hook cache-epoch bump degrades safely on read-only FS
        current = read_cache_epoch(repo, session_id=sid)
        return {**current, "persisted": False}
