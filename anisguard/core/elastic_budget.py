"""Prototype B: Two-Regime Elastic Per-Turn Token Budget State Machine.

Solves the Turn-1 broad-aperture vs. Turn-2+ precision-clamp tradeoff safely:
- Regime 1 (`turn1_burst`): Opens a bounded Turn-1 prefix aperture (up to
  `min(cfg_cap, 10% of context_window)`) ONLY when ALL 5 guards hold:
  1. `is_turn1` (or fresh post-compaction `cache_epoch`),
  2. session has not already bursted in this `cache_epoch` (anti-re-burst latch),
  3. verified large context window (`>= 500,000` tokens) with `< 15%` used,
  4. high-scope architecture/deep-build prompt (never ack/trivial fix),
  5. bounded hard ceiling (`<= 100,000` tokens).
- Regime 2 (`turn2_precision_clamp`): Automatically clamps Turn 2+ (and all
  `< 500k` windows) into escalating delta-only / pointer-only / hard-clamp tiers
  and emits 1-line stale-file markers when Turn-1 delivered files drift on disk.

Defaults strictly to `shadow` telemetry (`ANISGUARD_ELASTIC_BUDGET=off|shadow|on`)
so live budgets remain untouched until explicitly enabled or promoted.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

ELASTIC_STATE_REL = ".agents/working/elastic-budget-state-v1.json"
LARGE_WINDOW_MIN_TOKENS = 500_000
DEFAULT_BURST_CAP_TOKENS = 48_000
HARD_MAX_BURST_CAP_TOKENS = 100_000
MAX_BURST_WINDOW_FRACTION = 0.10
BYTES_PER_TOKEN_EST = 4

TURN2_NORMAL_CLAMP_BYTES = 8_192
TURN2_SURGICAL_CLAMP_BYTES = 2_048
TURN2_HARD_CLAMP_BYTES = 1_024

_BROAD_CUE_RE = re.compile(
    r"\b(?:architect(?:ure)?|refactor|redesign|migrate|migration|across\s+all|"
    r"end[- ]to[- ]end|full\s+(?:audit|comparison|plan|rewrite|subsystem)|"
    r"multi[- ](?:module|file|repo)|hybridiz(?:e|ation)|compare)\b",
    re.IGNORECASE,
)
_FILE_MENTION_RE = re.compile(r"\b[A-Za-z0-9_.-]+\.(?:py|ts|tsx|js|cpp|hpp|json|md)\b")


def _utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _is_read_only_env() -> bool:
    for key in ("ANISGUARD_OBSERVER_MODE", "ANISGUARD_CONNECTED_SCOPE_READ_ONLY"):
        if os.environ.get(key, "").strip().lower() in {"1", "true", "yes", "on"}:
            return True
    return False


def resolve_elastic_budget_mode(cfg_obj: dict[str, Any] | None = None) -> str:
    """Resolve `off | shadow | on` mode (defaults safely to `shadow`)."""
    raw = os.environ.get("ANISGUARD_ELASTIC_BUDGET", "").strip().lower()
    if raw in {"off", "0", "false", "disabled"}:
        return "off"
    if raw in {"on", "1", "true", "enabled"}:
        return "on"
    if raw == "shadow":
        return "shadow"
    if isinstance(cfg_obj, dict):
        cfg_val = str(cfg_obj.get("elastic_budget_mode") or "").strip().lower()
        if cfg_val in {"off", "shadow", "on"}:
            return cfg_val
    return "shadow"


def _load_elastic_state(repo: Path) -> dict[str, Any]:
    path = Path(repo) / ELASTIC_STATE_REL
    if not path.is_file() or path.is_symlink():
        return {"schema_version": 1, "sessions": {}}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(data, dict) and isinstance(data.get("sessions"), dict):
            return data
    except (OSError, json.JSONDecodeError):
        # silent-fallback-allow: corrupted elastic budget telemetry resets cleanly
        pass
    return {"schema_version": 1, "sessions": {}}


def _save_elastic_state(repo: Path, state: dict[str, Any]) -> None:
    if _is_read_only_env():
        return
    path = Path(repo) / ELASTIC_STATE_REL
    try:
        from anisguard.core import token_budget as _tb

        sessions = state.get("sessions")
        if isinstance(sessions, dict) and len(sessions) > 16:
            ordered = sorted(
                sessions.items(),
                key=lambda kv: str((kv[1] or {}).get("updated_at") or ""),
            )[-16:]
            state["sessions"] = dict(ordered)
        _tb.atomic_write_json_secure(path, state, fsync=False)
    except OSError:
        # silent-fallback-allow: non-blocking elastic budget telemetry degrades safely
        pass


def _is_high_scope_prompt(prompt: str, gear: str) -> bool:
    norm_gear = str(gear or "").strip().lower()
    if norm_gear in {"pause_or_ack", "surgical_fix"}:
        return False
    if norm_gear in {
        "deep_build",
        "architecture_audit",
        "architecture_design",
        "planning",
    }:
        return True
    text = prompt or ""
    if norm_gear == "bug_investigation":
        return (
            len(text) >= 80
            or bool(_BROAD_CUE_RE.search(text))
            or len(set(_FILE_MENTION_RE.findall(text))) >= 3
        )
    if len(text) >= 140 and _BROAD_CUE_RE.search(text):
        return True
    return len(set(_FILE_MENTION_RE.findall(text))) >= 3


def _resolve_burst_cap_tokens(
    window_tokens: int, cfg_obj: dict[str, Any] | None
) -> int:
    configured = DEFAULT_BURST_CAP_TOKENS
    if isinstance(cfg_obj, dict):
        raw = cfg_obj.get("elastic_turn1_burst_cap_tokens")
        if isinstance(raw, int) and not isinstance(raw, bool) and raw >= 4_096:
            configured = raw
    window_cap = int(window_tokens * MAX_BURST_WINDOW_FRACTION)
    return max(4_096, min(HARD_MAX_BURST_CAP_TOKENS, window_cap, configured))


def _bounded_file_prefix_sha(root: Path, rel: str) -> str | None:
    candidate = root / rel
    if candidate.is_symlink() or not candidate.is_file():
        return None
    try:
        resolved = candidate.resolve(strict=True)
        resolved.relative_to(root)
        with resolved.open("rb") as fh:
            data = fh.read(262144)
        return hashlib.sha256(data).hexdigest()[:16]
    except (OSError, ValueError):
        return None


def detect_stale_delivered_files(
    repo: Path,
    delivered_hashes: dict[str, str] | None,
    *,
    max_files: int = 24,
) -> list[str]:
    """Compare previously delivered Turn-1 file hashes against live disk state."""
    if not delivered_hashes or max_files <= 0:
        return []
    root = Path(repo).resolve()
    stale: list[str] = []
    for rel, prev_sha in list(delivered_hashes.items())[:max_files]:
        if not rel or not prev_sha:
            continue
        live_sha = _bounded_file_prefix_sha(root, rel)
        if live_sha is None or live_sha != prev_sha:
            stale.append(rel)
    return stale


def format_stale_file_markers(stale_paths: list[str], *, max_bytes: int = 320) -> str:
    """Format compact 1-line stale markers instead of re-injecting full files."""
    if not stale_paths or max_bytes < 64:
        return ""
    lines = ["### Stale Turn-1 Files (changed on disk)"]
    used = len((lines[0] + "\n").encode("utf-8"))
    for rel in stale_paths[:6]:
        line = f"- `[stale]` `{rel}` modified since Turn 1 — re-read before editing."
        need = len((line + "\n").encode("utf-8"))
        if used + need > max_bytes:
            break
        lines.append(line)
        used += need
    return "\n".join(lines) if len(lines) > 1 else ""


def _clamp_turn2_bytes(ratio: float, base_delta_bytes: int) -> tuple[str, int, bool]:
    if ratio >= 0.60:
        return "turn2_hard_clamp", min(base_delta_bytes, TURN2_HARD_CLAMP_BYTES), True
    if ratio >= 0.35:
        return (
            "turn2_surgical_clamp",
            min(base_delta_bytes, TURN2_SURGICAL_CLAMP_BYTES),
            False,
        )
    return "turn2_delta_clamp", min(base_delta_bytes, TURN2_NORMAL_CLAMP_BYTES), False


def evaluate_elastic_turn_budget(
    repo: Path,
    *,
    session_id: str,
    is_turn1: bool,
    cache_epoch: int,
    prompt: str,
    gear: str,
    base_turn1_budget_bytes: int,
    base_delta_budget_bytes: int,
    cfg_obj: dict[str, Any] | None = None,
    delivered_file_hashes: dict[str, str] | None = None,
    window_tokens_override: int | None = None,
    utilization_ratio_override: float | None = None,
) -> dict[str, Any]:
    """Evaluate Turn-1 burst vs. Turn-2+ precision clamp under `off | shadow | on` gate."""
    baseline = base_turn1_budget_bytes if is_turn1 else base_delta_budget_bytes
    mode = resolve_elastic_budget_mode(cfg_obj)
    if mode == "off":
        return {
            "mode": "off",
            "regime": "disabled",
            "applied_budget_bytes": baseline,
            "recommended_budget_bytes": baseline,
            "would_burst": False,
            "compaction_advisory": False,
            "stale_files": [],
        }

    from anisguard.core import token_budget as _tb

    sid = str(session_id or "default")[:80]
    tb = _tb.summarize_token_budget(repo, session_id=sid)
    window_tokens = (
        int(window_tokens_override)
        if isinstance(window_tokens_override, int) and window_tokens_override > 0
        else int(tb.get("window_tokens") or _tb.DEFAULT_MODEL_WINDOW)
    )
    if isinstance(utilization_ratio_override, (int, float)):
        ratio = float(utilization_ratio_override)
    elif (
        is_turn1 and cache_epoch > 0 and tb.get("compaction_phase") == "host_precompact"
    ):
        ratio = 0.0
    else:
        ratio = float(tb.get("ratio") or (float(tb.get("percent") or 0.0) / 100.0))

    import contextlib as _contextlib

    state_path = Path(repo) / ELASTIC_STATE_REL
    stale_cap = 24 if mode == "on" else 6
    stale_files = (
        []
        if is_turn1
        else detect_stale_delivered_files(
            repo, delivered_file_hashes, max_files=stale_cap
        )
    )
    lock_ctx = (
        _contextlib.nullcontext()
        if _is_read_only_env()
        else _tb.advisory_file_lock(state_path.with_name(".elastic-budget-state.lock"))
    )
    with lock_ctx:
        state = _load_elastic_state(repo)
        sess = dict((state.get("sessions") or {}).get(sid) or {})
        prior_burst_epoch = sess.get("burst_used_epoch")

        can_burst = (
            is_turn1
            and prior_burst_epoch != cache_epoch
            and window_tokens >= LARGE_WINDOW_MIN_TOKENS
            and ratio < 0.15
            and _is_high_scope_prompt(prompt, gear)
        )

        compaction_advisory = False
        if can_burst:
            burst_tokens = _resolve_burst_cap_tokens(window_tokens, cfg_obj)
            recommended = max(
                base_turn1_budget_bytes, burst_tokens * BYTES_PER_TOKEN_EST
            )
            regime = "turn1_burst"
            if mode == "on":
                sess["burst_used_epoch"] = cache_epoch
        elif is_turn1:
            regime = "turn1_standard"
            recommended = base_turn1_budget_bytes
        else:
            regime, recommended, compaction_advisory = _clamp_turn2_bytes(
                ratio, base_delta_budget_bytes
            )

        applied = recommended if mode == "on" else baseline
        sess.update(
            {
                "last_regime": regime,
                "cache_epoch": cache_epoch,
                "window_tokens": window_tokens,
                "utilization_ratio": round(ratio, 4),
                "recommended_budget_bytes": recommended,
                "applied_budget_bytes": applied,
                "updated_at": _utc_now(),
            }
        )
        state.setdefault("sessions", {})[sid] = sess
        state["last_regime"] = regime
        state["last_mode"] = mode
        state["updated_at"] = sess["updated_at"]
        _save_elastic_state(repo, state)

    return {
        "mode": mode,
        "regime": regime,
        "window_tokens": window_tokens,
        "utilization_ratio": round(ratio, 4),
        "applied_budget_bytes": applied,
        "recommended_budget_bytes": recommended,
        "would_burst": can_burst,
        "compaction_advisory": compaction_advisory,
        "stale_files": stale_files,
        "saved_bytes_vs_static": max(0, baseline - recommended),
    }
