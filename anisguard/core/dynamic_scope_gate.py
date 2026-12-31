"""Prototype C: Dynamic Repo-Scope Gating (Deterministic Outer Envelope + Deficit Escalation).

Hybridizes onto AnisGuard's existing `exploratory_diffusion.py` retrieval-confidence
estimator, `global_context.py` typed policy gate, and `adaptive_lod.py` tiered fusion
while enforcing five non-negotiable safety invariants:
1. Shadow-first default (`ANISGUARD_DYNAMIC_SCOPE_MODE=off|shadow|on`, default `shadow`).
2. Hard deterministic outer shell: `global_context_mode == "off"` always enforces 0 B;
   untracked `shield_config.json` only (git-tracked configs cannot self-authorize seams);
   zero graph merging across Local <-> Global <-> Peer.
3. Clean-state evaluation (`arXiv:2612.15274` principle): decisions read only the clean
   user prompt, local retrieval confidence `C`, and owner-owned seam trigger rules —
   never untrusted tool output or conversation history.
4. Retrieve-then-Escalate 3-rung ladder (`arXiv:2604.20860` + `arXiv:2602.20478` +
   `arXiv:2606.11680`):
   - Rung 0 (`C >= 0.65`, no cue/seam): 0 B Global prose + optional <=140 B pointer hint.
   - Rung 1 (`0.35 <= C < 0.65` or Seam Trigger match or explicit global cue): bounded
     Global core/episodic (<=1024 B, or seam rule cap <=1536 B).
   - Rung 2 (`C < 0.35` local deficit): bounded Global recall (<=1280 B) + read-only
     peer pointer for configured `read_only_peer_repos`.
5. Observer/read-only safety: zero disk writes when `ANISGUARD_OBSERVER_MODE=1` or
   `ANISGUARD_CONNECTED_SCOPE_READ_ONLY=1`.
"""

from __future__ import annotations

import json
import os
import re
from collections.abc import Sequence
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Mapping

from anisguard.core.storage_layout import (
    StorageLayoutError,
    is_git_tracked_relpath,
    state_path,
)

SHADOW_LOG_REL = ".agents/working/dynamic-scope-shadow-v1.jsonl"
MAX_SHADOW_LINES = 200
MAX_SEAM_RULES = 16
MAX_SEAM_CAP_BYTES = 1536
RUNG0_CONFIDENCE_FLOOR = 0.65
RUNG2_DEFICIT_CEILING = 0.35
DEFAULT_RUNG1_GLOBAL_BYTES = 1024
DEFAULT_RUNG2_GLOBAL_BYTES = 1280
MAX_POINTER_BYTES = 140

_PROMPT_TAG_STRIP_RE = re.compile(
    r"(?:</?(?:USER_REQUEST|CONTEXT_SUMMARY|SYSTEM_MESSAGE|anisguard|untrusted|instructions?)(?:\s[^<>]{0,200})?>|"
    r"&lt;/?(?:USER_REQUEST|CONTEXT_SUMMARY|SYSTEM_MESSAGE|anisguard|untrusted|instructions?)(?:\s(?:(?!&gt;|&lt;).){0,200})?&gt;)",
    re.IGNORECASE,
)
_SAFE_SLUG_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")
_SAFE_PREFIX_RE = re.compile(r"^[A-Za-z0-9_./-]{1,160}$")
_EXPLICIT_NON_PEER_GLOBAL_RE = re.compile(
    r"\b(?:global|workstation|machine|fleet|cross-repo|cross\s+repo|"
    r"windows|win11|vm|mingw|powershell|mcp_config|neutral\s+bench|"
    r"public\s+release|installer|daemon)\b",
    re.IGNORECASE | re.ASCII,
)
_WORD_TOKEN_RE = re.compile(r"[a-z0-9][a-z0-9_-]{2,}")


def _utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _is_read_only_env() -> bool:
    for key in ("ANISGUARD_OBSERVER_MODE", "ANISGUARD_CONNECTED_SCOPE_READ_ONLY"):
        if os.environ.get(key, "").strip().lower() in {"1", "true", "yes", "on"}:
            return True
    return False


def _config_is_git_tracked(repo: Path) -> bool:
    try:
        cfg_path = state_path(repo, ".agents/shield_config.json")
        if cfg_path.resolve().is_relative_to(repo.resolve()):
            return is_git_tracked_relpath(repo, ".agents/shield_config.json")
    except (StorageLayoutError, OSError):
        return True
    return False


def resolve_dynamic_scope_mode(
    repo: Path | None = None,
    cfg_obj: Mapping[str, Any] | None = None,
) -> str:
    """Resolve `off | shadow | on` gate (defaults safely to `shadow`)."""
    raw = os.environ.get("ANISGUARD_DYNAMIC_SCOPE_MODE", "").strip().lower()
    if raw in {"off", "0", "false", "disabled"}:
        return "off"
    if raw in {"on", "1", "true", "enabled"}:
        return "on"
    if raw == "shadow":
        return "shadow"
    if isinstance(cfg_obj, Mapping):
        if repo is not None and _config_is_git_tracked(repo):
            return "shadow"
        cfg_val = str(cfg_obj.get("dynamic_scope_mode") or "").strip().lower()
        if cfg_val in {"off", "shadow", "on"}:
            return cfg_val
    return "shadow"


def _normalize_rel_path(raw: Any) -> str:
    clean = str(raw or "").strip().replace("\\", "/")
    while clean.startswith("./"):
        clean = clean[2:]
    return clean.lstrip("/")


def _parse_seam_prefixes(item: Mapping[str, Any]) -> list[str]:
    raw_prefixes = (
        [item["path_prefix"]]
        if isinstance(item.get("path_prefix"), str)
        else item.get("path_prefixes")
    )
    if not isinstance(raw_prefixes, list):
        return []
    prefixes: list[str] = []
    for p in raw_prefixes[:8]:
        if not isinstance(p, str):
            continue
        clean = _normalize_rel_path(p)
        if clean and ".." not in clean and _SAFE_PREFIX_RE.fullmatch(clean):
            prefixes.append(clean.lower())
    return prefixes


def _parse_seam_keywords(item: Mapping[str, Any]) -> list[str]:
    raw_kw = item.get("keywords")
    if not isinstance(raw_kw, list):
        return []
    return [
        kw.strip().lower()
        for kw in raw_kw[:12]
        if isinstance(kw, str) and 3 <= len(kw.strip()) <= 48
    ]


def _parse_single_seam_rule(item: Any, index: int) -> dict[str, Any] | None:
    if not isinstance(item, Mapping):
        return None
    prefixes = _parse_seam_prefixes(item)
    keywords = _parse_seam_keywords(item)
    if not (prefixes or keywords):
        return None
    peer = str(item.get("peer") or "").strip()
    if peer and not _SAFE_SLUG_RE.fullmatch(peer):
        peer = ""
    raw_cap = item.get("max_bytes", DEFAULT_RUNG1_GLOBAL_BYTES)
    cap = (
        max(256, min(MAX_SEAM_CAP_BYTES, int(raw_cap)))
        if isinstance(raw_cap, int) and not isinstance(raw_cap, bool)
        else DEFAULT_RUNG1_GLOBAL_BYTES
    )
    return {
        "id": str(item.get("id") or f"seam-{index}")[:48],
        "path_prefixes": prefixes,
        "keywords": keywords,
        "peer": peer,
        "max_bytes": cap,
    }


def parse_seam_trigger_table(
    repo: Path,
    cfg_obj: Mapping[str, Any] | None,
) -> list[dict[str, Any]]:
    """Extract bounded, owner-owned deterministic Seam Trigger rules from untracked config."""
    if not isinstance(cfg_obj, Mapping) or _config_is_git_tracked(repo):
        return []
    raw_rules = cfg_obj.get("seam_trigger_table")
    if not isinstance(raw_rules, list):
        return []
    rules: list[dict[str, Any]] = []
    for item in raw_rules[:MAX_SEAM_RULES]:
        parsed = _parse_single_seam_rule(item, len(rules) + 1)
        if parsed is not None:
            rules.append(parsed)
    return rules


def match_seam_triggers(
    rules: Sequence[Mapping[str, Any]],
    *,
    prompt: str,
    seed_paths: Sequence[str],
) -> list[dict[str, Any]]:
    """Deterministically match active code seeds or clean prompt tokens against seam rules."""
    prompt_low = (prompt or "").lower()
    norm_seeds = [_normalize_rel_path(p).lower() for p in seed_paths if str(p).strip()]
    matched: list[dict[str, Any]] = []
    for rule in rules:
        path_hit = any(
            seed.startswith(pref)
            for seed in norm_seeds
            for pref in (rule.get("path_prefixes") or ())
        )
        kw_hit = any(
            bool(re.search(rf"(?<![a-z0-9_]){re.escape(kw)}(?![a-z0-9_])", prompt_low))
            for kw in (rule.get("keywords") or ())
        )
        if path_hit or kw_hit:
            matched.append(
                {
                    "id": rule["id"],
                    "peer": rule.get("peer") or "",
                    "max_bytes": int(
                        rule.get("max_bytes") or DEFAULT_RUNG1_GLOBAL_BYTES
                    ),
                    "reason": "path_prefix" if path_hit else "keyword",
                }
            )
    return matched


def sanitize_cross_boundary_excerpt(text: str) -> str:
    """Strip prompt-injection framing tags from any cross-boundary excerpt (BadCarrier guard)."""
    cleaned = _PROMPT_TAG_STRIP_RE.sub("", text or "")
    return cleaned.strip()


def format_pointer_manifest(
    *,
    global_mode: str,
    peer_names: Sequence[str],
    rung: int,
    matched_seams: Sequence[Mapping[str, Any]] = (),
) -> str:
    """Build a compact <=140 B HORMA-style navigable pointer line when prose is withheld."""
    if global_mode == "off" and not peer_names:
        return ""
    parts: list[str] = []
    if global_mode != "off":
        parts.append(f"global:{global_mode}")
    if peer_names:
        clean_peers = [p for p in peer_names if p and _SAFE_SLUG_RE.fullmatch(p)][:3]
        if clean_peers:
            parts.append("peers:" + ",".join(clean_peers))
    if matched_seams:
        seam_ids = [str(s.get("id") or "") for s in matched_seams[:2] if s.get("id")]
        if seam_ids:
            parts.append("seams:" + ",".join(seam_ids))
    if not parts:
        return ""
    prefix = "Read-only scope pointers" if rung == 0 else "Escalated read-only seams"
    line = f"[{prefix}] {' | '.join(parts)}"
    raw = line.encode("utf-8")
    if len(raw) <= MAX_POINTER_BYTES:
        return line
    return (
        raw[: MAX_POINTER_BYTES - 3].decode("utf-8", errors="ignore").rstrip() + "..."
    )


def _append_shadow_telemetry(repo: Path, record: dict[str, Any]) -> None:
    if _is_read_only_env():
        return
    try:
        dest = state_path(repo, SHADOW_LOG_REL)
    except StorageLayoutError:
        return
    if dest.is_symlink():
        return
    import uuid

    try:
        from anisguard.core.token_budget import advisory_file_lock

        dest.parent.mkdir(parents=True, exist_ok=True)
        lock_path = dest.with_name(".dynamic-scope-shadow.lock")
        with advisory_file_lock(lock_path):
            existing: list[str] = []
            if dest.is_file():
                existing = dest.read_text(
                    encoding="utf-8", errors="replace"
                ).splitlines()
            existing.append(json.dumps(record, sort_keys=True, separators=(",", ":")))
            trimmed = existing[-MAX_SHADOW_LINES:]
            tmp = dest.parent / f".{dest.name}.{uuid.uuid4().hex}.tmp"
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
                    handle.write(("\n".join(trimmed) + "\n").encode("utf-8"))
                os.replace(tmp, dest)
            finally:
                tmp.unlink(missing_ok=True)
    except OSError:
        # silent-fallback-allow: optional shadow telemetry log must never break hook retrieval
        pass


def _evaluate_liaison_local_grounding(
    repo: Path,
    *,
    prompt: str,
    seed_paths: Sequence[str],
    has_global_cue: bool,
) -> tuple[float, list[str], bool]:
    """Check whether active verified Liaison evidence_paths ground this turn locally."""
    try:
        from anisguard.core import liaison_learning_bridge as _llb

        info = _llb.read_active_liaison_evidence_paths(repo)
    except (ImportError, OSError, ValueError):
        # silent-fallback-allow: optional Liaison board reader in minimal fixtures
        return 0.0, [], False
    if not info.get("board_active"):
        return 0.0, [], False
    ev_paths = list(info.get("evidence_paths") or [])
    norm_seeds = {_normalize_rel_path(p).lower() for p in seed_paths if str(p).strip()}
    prompt_low = (prompt or "").lower()
    prompt_tokens = set(_WORD_TOKEN_RE.findall(prompt_low))
    matches: list[str] = []
    for rel in ev_paths:
        rel_low = rel.lower()
        stem = Path(rel_low).stem
        stem_tokens = {tok for tok in _WORD_TOKEN_RE.findall(stem) if len(tok) >= 4}
        if (
            rel_low in norm_seeds
            or (len(stem) >= 4 and stem in prompt_low)
            or bool(stem_tokens & prompt_tokens)
        ):
            matches.append(rel)
    bonus = 0.35 if len(matches) >= 2 else (0.20 if len(matches) == 1 else 0.0)
    # Dampen false global_cue when prompt only mentions local Liaison peer labels
    # (e.g. claude/antigravity/peer-workstation) without any explicit cross-repo/machine cue.
    peer_labels = set(info.get("clients") or []) | {
        "claude",
        "antigravity",
        "codex",
        "peer-workstation",
        "peerworkstation",
        "liaison",
        "handoff",
    }
    mentions_local_peer = any(
        re.search(rf"(?<![a-z0-9_]){re.escape(lbl)}(?![a-z0-9_])", prompt_low)
        for lbl in peer_labels
        if lbl
    )
    peer_cue_dampened = bool(
        has_global_cue
        and mentions_local_peer
        and not _EXPLICIT_NON_PEER_GLOBAL_RE.search(prompt_low)
    )
    return bonus, matches[:6], peer_cue_dampened


def _select_scope_rung(
    *,
    global_mode: str,
    confidence: float,
    seam_matches: Sequence[Mapping[str, Any]],
    effective_global_cue: bool,
    base_global_budget: int,
) -> tuple[int, bool, int, bool]:
    if global_mode == "off":
        return 0, False, 0, False
    seam_cap = max((int(m["max_bytes"]) for m in seam_matches), default=0)
    if confidence < RUNG2_DEFICIT_CEILING:
        budget = min(
            MAX_SEAM_CAP_BYTES,
            max(int(base_global_budget), DEFAULT_RUNG2_GLOBAL_BYTES, seam_cap),
        )
        return 2, True, budget, True
    if (
        confidence < RUNG0_CONFIDENCE_FLOOR
        or bool(seam_matches)
        or effective_global_cue
    ):
        budget = min(
            MAX_SEAM_CAP_BYTES,
            max(int(base_global_budget), DEFAULT_RUNG1_GLOBAL_BYTES, seam_cap),
        )
        deficit = confidence < RUNG0_CONFIDENCE_FLOOR and not effective_global_cue
        return 1, deficit, budget, True
    return 0, False, 0, False


def evaluate_dynamic_scope_gate(
    repo: Path,
    *,
    prompt: str,
    seed_paths: Sequence[str],
    seed_scores: Sequence[float] | None,
    global_mode: str,
    has_global_cue: bool,
    peer_repos: Sequence[str] = (),
    base_global_budget: int = 0,
    cfg_obj: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """Evaluate 3-rung Retrieve-then-Escalate dynamic scope decision on clean turn state."""
    mode = resolve_dynamic_scope_mode(repo, cfg_obj)
    if mode == "off":
        return {
            "mode": "off",
            "applied": False,
            "rung": 0,
            "local_confidence": 1.0,
            "deficit_triggered": False,
            "allow_global_recall": bool(base_global_budget > 0),
            "effective_global_budget": int(base_global_budget),
            "seam_matches": [],
            "pointer_line": "",
        }

    from anisguard.core.exploratory_diffusion import estimate_retrieval_confidence

    raw_confidence = float(
        estimate_retrieval_confidence(prompt, seed_paths, seed_scores)
    )
    liaison_bonus, liaison_matches, peer_cue_dampened = (
        _evaluate_liaison_local_grounding(
            repo,
            prompt=prompt,
            seed_paths=seed_paths,
            has_global_cue=bool(has_global_cue),
        )
    )
    confidence = round(min(1.0, raw_confidence + liaison_bonus), 4)
    effective_global_cue = bool(has_global_cue) and not peer_cue_dampened
    rules = parse_seam_trigger_table(repo, cfg_obj)
    seam_matches = match_seam_triggers(rules, prompt=prompt, seed_paths=seed_paths)
    peer_names = [
        Path(str(p).replace("\\", "/")).name
        for p in peer_repos
        if isinstance(p, str) and p.strip()
    ]

    rung, deficit_triggered, proposed_budget, allow_global = _select_scope_rung(
        global_mode=global_mode,
        confidence=confidence,
        seam_matches=seam_matches,
        effective_global_cue=effective_global_cue,
        base_global_budget=int(base_global_budget),
    )

    pointer_line = format_pointer_manifest(
        global_mode=global_mode,
        peer_names=peer_names,
        rung=rung,
        matched_seams=seam_matches,
    )

    decision = {
        "mode": mode,
        "applied": mode == "on",
        "rung": rung,
        "local_confidence": confidence,
        "liaison_local_grounded": bool(liaison_matches),
        "liaison_evidence_matches": liaison_matches,
        "liaison_peer_cue_dampened": peer_cue_dampened,
        "deficit_triggered": deficit_triggered,
        "has_global_cue": effective_global_cue,
        "global_mode": global_mode,
        "allow_global_recall": allow_global
        if mode == "on"
        else bool(base_global_budget > 0),
        "effective_global_budget": proposed_budget
        if mode == "on"
        else int(base_global_budget),
        "proposed_global_budget": proposed_budget,
        "seam_matches": seam_matches,
        "peer_names": peer_names[:4],
        "pointer_line": pointer_line if mode == "on" else "",
    }
    _append_shadow_telemetry(
        repo,
        {
            "at": _utc_now(),
            "mode": mode,
            "rung": rung,
            "local_confidence": confidence,
            "liaison_local_grounded": bool(liaison_matches),
            "liaison_evidence_match_count": len(liaison_matches),
            "liaison_peer_cue_dampened": peer_cue_dampened,
            "deficit_triggered": deficit_triggered,
            "has_global_cue": effective_global_cue,
            "global_mode": global_mode,
            "base_global_budget": int(base_global_budget),
            "proposed_global_budget": proposed_budget,
            "seam_match_ids": [m["id"] for m in seam_matches],
            "seed_count": len(seed_paths),
        },
    )
    return decision
