#!/usr/bin/env python3
"""Per-model token-window budget tracker and deterministic auto-save/compaction controller.

Tracks active session token consumption against exact per-model context windows
(honoring host-reported `model_context_window` when supplied, with calibrated
model-family defaults otherwise) and drives two deterministic thresholds:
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
import uuid
from collections.abc import Iterator
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

TOKEN_BUDGET_STATE_REL = ".agents/working/token-budget-state-v1.json"
CACHE_EPOCH_STATE_REL = ".agents/working/cache-epoch-v1.json"
SOFT_FLUSH_RATIO = 0.65
AUTO_COMPACT_RATIO = 0.80
DEFAULT_MODEL_WINDOW = 128_000
MAX_TRANSCRIPT_TAIL_BYTES = 64 * 1024

# Exact model-family context window defaults (tokens).
# Host-reported `model_context_window` always takes precedence when present.
# Longer/more-specific families precede short prefixes (`o3`, `o4-mini`).
MODEL_CONTEXT_WINDOWS: dict[str, int] = {
    "gemini-2.5-pro": 1_000_000,
    "gemini-2.5-flash": 1_000_000,
    "gemini-3": 1_000_000,
    "gemini-4": 1_000_000,
    "carbon": 1_000_000,
    "hydrogen": 1_000_000,
    "neon": 1_000_000,
    "claude-sonnet-4": 200_000,
    "claude-opus-4": 200_000,
    "claude-3-7": 200_000,
    "claude-3-5": 200_000,
    "gpt-5-codex": 256_000,
    "gpt-5": 400_000,
    "gpt-4.1": 1_000_000,
    "gpt-4o": 128_000,
    "deepseek-v4": 128_000,
    "deepseek-r1": 128_000,
    "deepseek-chat": 128_000,
    "deepseek-reasoner": 128_000,
    "glm-4.5": 128_000,
    "qwen": 128_000,
    "llama": 128_000,
    "codex": 256_000,
    "o4-mini": 200_000,
    "o3": 200_000,
}

_SHORT_BOUNDARY_PREFIXES = frozenset({"o3", "o4-mini"})
_TOKEN_COUNT_RE = re.compile(r'"total_tokens"\s*:\s*(\d+)')
_WINDOW_RE = re.compile(r'"model_context_window"\s*:\s*(\d+)')


def _lock_fd(fd: int) -> None:
    if os.name == "posix":
        import fcntl

        fcntl.flock(fd, fcntl.LOCK_EX)
    elif os.name == "nt":
        import msvcrt

        msvcrt.locking(fd, msvcrt.LK_LOCK, 1)


def _unlock_fd(fd: int) -> None:
    if os.name == "posix":
        import fcntl

        fcntl.flock(fd, fcntl.LOCK_UN)
    elif os.name == "nt":
        import msvcrt

        msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)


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


def _prefix_matches_model(prefix: str, norm: str, norm_hyphen: str) -> bool:
    if prefix in _SHORT_BOUNDARY_PREFIXES:
        pat = rf"(?:^|[^a-z0-9]){re.escape(prefix)}(?:$|[^a-z0-9])"
        return bool(re.search(pat, norm) or re.search(pat, norm_hyphen))
    return prefix in norm or prefix in norm_hyphen


def _utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def resolve_model_context_window(
    model_name: str | None = None,
    reported_window: int | None = None,
    *,
    effective_cap: int | None = None,
) -> tuple[int, str]:
    """Return `(window_tokens, source_label)` for the active model."""
    if (
        isinstance(reported_window, int)
        and not isinstance(reported_window, bool)
        and reported_window >= 4_096
    ):
        win = reported_window
        source = "host_reported"
    else:
        norm = str(model_name or "").strip().lower()
        norm_hyphen = norm.replace(".", "-")
        win = DEFAULT_MODEL_WINDOW
        source = "default_fallback"
        if norm:
            for prefix, candidate in MODEL_CONTEXT_WINDOWS.items():
                if _prefix_matches_model(prefix, norm, norm_hyphen):
                    win = candidate
                    source = f"model_table:{prefix}"
                    break
    if isinstance(effective_cap, int) and effective_cap >= 4_096:
        win = min(win, effective_cap)
    return win, source


def _pos_int(val: Any) -> int | None:
    if isinstance(val, int) and not isinstance(val, bool) and val > 0:
        return val
    return None


def _extract_nested_usage(
    payload: dict[str, Any], used: int | None, window: int | None
) -> tuple[int | None, int | None]:
    usage = (
        payload.get("usage") or payload.get("token_usage") or payload.get("tokenUsage")
    )
    if isinstance(usage, dict):
        if used is None:
            used = _pos_int(
                usage.get("total_tokens")
                or usage.get("input_tokens")
                or usage.get("prompt_tokens")
            )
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
            used = _pos_int(last_u.get("total_tokens") or last_u.get("input_tokens"))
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
    window = _pos_int(
        payload.get("model_context_window") or payload.get("context_window")
    )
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


def _evaluate_token_budget_entry(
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
    p_used, p_win, p_model = extract_usage_from_payload(payload)
    raw_tpath = str(
        (payload or {}).get("transcript_path")
        or (payload or {}).get("transcriptPath")
        or prev.get("transcript_path")
        or ""
    ).strip()[:512]
    baseline_bytes = _resolve_transcript_baseline(prev, raw_tpath)
    t_used, t_win, t_size = _inspect_transcript_tail_details(
        raw_tpath or None, baseline_bytes=baseline_bytes
    )
    eff_model = str(model_name or p_model or prev.get("model") or "").strip()[:120]
    eff_reported_win = reported_window or p_win or t_win or prev.get("reported_window")
    window_tokens, window_source = resolve_model_context_window(
        eff_model, eff_reported_win
    )

    prev_est = int(prev.get("used_tokens") or 0)
    turns = int(prev.get("turns") or 0) + (
        1 if event_name in ("UserPromptSubmit", "SessionStart", "PreInvocation") else 0
    )
    tool_calls = int(prev.get("tool_calls") or 0) + (
        1 if event_name == "PostToolUse" else 0
    )
    used_tokens, estimation_source = _estimate_used_tokens(
        event_name=event_name,
        p_used=p_used,
        t_used=t_used,
        prev_est=prev_est,
        window_tokens=window_tokens,
        compact_threshold=compact_threshold,
        delta_bytes=delta_bytes,
    )
    ratio = round(max(0.0, min(1.0, used_tokens / max(1, window_tokens))), 4)
    zone, recommended_action = _classify_budget_zone(
        ratio, soft_threshold, compact_threshold
    )

    soft_flushed = bool(prev.get("soft_flushed", False))
    compact_flushed = bool(prev.get("compact_flushed", False))
    trigger_soft_flush = (
        zone in ("soft_flush", "auto_compact_ready")
    ) and not soft_flushed
    trigger_auto_compact = (zone == "auto_compact_ready") and not compact_flushed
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
        "model": eff_model or "unknown",
        "window_tokens": window_tokens,
        "window_source": window_source,
        "reported_window": eff_reported_win,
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
        "transcript_path": raw_tpath,
        "transcript_bytes_at_compaction": int(next_baseline),
        "last_transcript_bytes": int(t_size),
        "turns": turns,
        "tool_calls": tool_calls,
        "last_event": event_name,
        "updated_at": _utc_now(),
    }
    return entry, trigger_soft_flush, trigger_auto_compact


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
    except OSError:
        # silent-fallback-allow: non-blocking hook telemetry on read-only workspaces
        state = load_token_budget_state(repo)
        prev = dict(state.setdefault("sessions", {}).get(sid) or {})
        entry, trigger_soft_flush, trigger_auto_compact = _evaluate_token_budget_entry(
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
            sessions: dict[str, Any] = (
                dict(raw.get("sessions"))
                if isinstance(raw.get("sessions"), dict)
                else {}
            )
            top_epoch = max(0, int(raw.get("epoch") or 0)) + 1
            global_epoch = (
                max(0, int(raw.get("global_epoch") or 0))
                if isinstance(raw.get("sessions"), dict)
                else max(0, int(raw.get("epoch") or 0))
            )
            if sid and sid != "unknown":
                prev_sess = (
                    sessions.get(sid) if isinstance(sessions.get(sid), dict) else {}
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
