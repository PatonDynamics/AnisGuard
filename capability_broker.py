#!/usr/bin/env python3
"""Cross-client turn capability broker for AnisGuard.

Recommends a compact subset of relevant tools and skills for the current turn
using early-turn semantic cues and reviewed cross-client tool_trace priors
(Beta reliability p_all and p_1..10, 14-day exponential decay, and bigram
succeededAfter transitions). Never mutates repository or global memory.
"""

from __future__ import annotations

import argparse
import json
import math
import re
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from anisguard.core.global_context import default_global_memory_root
from anisguard.core.storage_layout import StorageLayoutError, storage_layout

SCHEMA_VERSION = 1
HALF_LIFE_DAYS = 14.0
BETA_ALPHA = 1.5
BETA_BETA = 0.5
EARLY_TURN_MAX = 10
MAX_RESPONSE_BYTES = 1536
MAX_FILE_BYTES = 65536
_TOKEN_RE = re.compile(r"[a-z0-9][a-z0-9_.-]{1,40}")

# Lightweight domain cue priors used alongside observed tool_trace history so
# Turn 1 still recommends lean capabilities even before a repo has trace data.
_CUE_TOOL_PRIORS: tuple[tuple[frozenset[str], tuple[str, ...], str], ...] = (
    (
        frozenset(
            {
                "memory",
                "checkpoint",
                "episode",
                "episodic",
                "core",
                "recall",
                "remember",
                "handoff",
                "compaction",
            }
        ),
        (
            "begin_session",
            "query_memory",
            "record_memory_checkpoint",
            "get_memory_status",
        ),
        "memory_continuity_cue",
    ),
    (
        frozenset(
            {
                "hela",
                "consolidation",
                "hub",
                "association",
                "graph",
                "promote",
                "retire",
                "lifecycle",
            }
        ),
        (
            "inspect_hela_lifecycle",
            "inspect_hela_consolidations",
            "propose_hela_consolidation",
            "review_hela_consolidation",
        ),
        "hela_lifecycle_cue",
    ),
    (
        frozenset(
            {
                "global",
                "workstation",
                "peer",
                "peer-workstation",
                "peerworkstation",
                "cross-repo",
                "cross-client",
            }
        ),
        (
            "get_global_context",
            "query_global_memory",
            "propose_global_memory_candidate",
            "begin_session",
        ),
        "global_context_cue",
    ),
    (
        frozenset(
            {"undo", "reverse", "revert", "rollback", "product", "chat_edit", "swarm"}
        ),
        (
            "product_record_checkpoint",
            "product_reverse_checkpoint",
            "get_memory_status",
        ),
        "product_undo_cue",
    ),
    (
        frozenset(
            {
                "source",
                "file",
                "function",
                "caller",
                "import",
                "symbol",
                "dossier",
                "library",
                "architecture",
            }
        ),
        (
            "get_repository_dossier",
            "query_repository_library",
            "read_file_chunk",
            "query_relationships",
            "get_file_skeleton",
        ),
        "source_navigation_cue",
    ),
    (
        frozenset(
            {
                "settings",
                "config",
                "profile",
                "depth",
                "budget",
                "workflow",
                "shield_config",
            }
        ),
        ("get_workflow_profile", "settings_inspect", "settings_preview"),
        "settings_workflow_cue",
    ),
    (
        frozenset({"liaison", "station", "coordinate", "delegate", "agent", "worker"}),
        ("liaison_inspect", "liaison_preview", "begin_session"),
        "liaison_coordination_cue",
    ),
)

_STOP_WORDS = frozenset(
    {
        "the",
        "and",
        "for",
        "that",
        "this",
        "with",
        "from",
        "have",
        "what",
        "when",
        "where",
        "which",
        "about",
        "into",
        "your",
        "just",
        "make",
        "need",
        "want",
        "please",
        "could",
        "would",
        "should",
        "there",
        "here",
    }
)


def _tokenize(text: str) -> set[str]:
    if not text:
        return set()
    return {
        tok
        for tok in _TOKEN_RE.findall(text.lower())
        if len(tok) >= 2 and tok not in _STOP_WORDS
    }


def _parse_iso_timestamp(value: str) -> datetime | None:
    raw = value.strip()
    if not raw:
        return None
    if raw.endswith("Z"):
        raw = raw[:-1] + "+00:00"
    try:
        dt = datetime.fromisoformat(raw)
        return dt if dt.tzinfo is not None else dt.replace(tzinfo=timezone.utc)
    except ValueError:
        return None


def _decay_weight(observed_at: str, now: datetime) -> float:
    dt = _parse_iso_timestamp(observed_at)
    if dt is None:
        return 0.5
    age_days = max(0.0, (now - dt).total_seconds() / 86400.0)
    return math.exp(-math.log(2.0) * age_days / HALF_LIFE_DAYS)


def _parse_json_tool_trace(text: str) -> list[dict[str, Any]] | None:
    try:
        parsed = json.loads(text)
    except json.JSONDecodeError:
        return None
    if not isinstance(parsed, list):
        return None
    events: list[dict[str, Any]] = []
    prev: str | None = None
    for item in parsed[:32]:
        if isinstance(item, dict) and isinstance(item.get("tool"), str):
            tool = item["tool"].strip()[:80]
            if not tool:
                continue
            turn = item.get("turn", 1)
            turn_num = turn if isinstance(turn, int) and turn >= 1 else 1
            ok = bool(item.get("ok", True))
            prev_tool = (
                item.get("prev_tool")
                if isinstance(item.get("prev_tool"), str)
                else prev
            )
            events.append(
                {"tool": tool, "turn": turn_num, "ok": ok, "prev_tool": prev_tool}
            )
            if ok:
                prev = tool
        elif isinstance(item, str) and item.strip():
            tool = item.strip()[:80]
            events.append({"tool": tool, "turn": 1, "ok": True, "prev_tool": prev})
            prev = tool
    return events


def _parse_csv_tool_trace(text: str) -> list[dict[str, Any]]:
    events: list[dict[str, Any]] = []
    prev: str | None = None
    for part in text.split(",")[:32]:
        piece = part.strip()
        if not piece:
            continue
        bits = piece.split(":")
        tool = bits[0].strip()[:80]
        if not tool:
            continue
        turn_num, ok = 1, True
        if len(bits) >= 2:
            try:
                turn_num = max(1, int(bits[1]))
            except ValueError:
                ok = bits[1].strip().lower() not in {"0", "false", "fail", "err"}
        if len(bits) >= 3:
            ok = bits[2].strip().lower() not in {"0", "false", "fail", "err"}
        events.append({"tool": tool, "turn": turn_num, "ok": ok, "prev_tool": prev})
        if ok:
            prev = tool
    return events


def _parse_tool_trace_field(raw: str) -> list[dict[str, Any]]:
    text = raw.strip()
    if not text:
        return []
    if text.startswith("["):
        parsed = _parse_json_tool_trace(text)
        if parsed is not None:
            return parsed
    return _parse_csv_tool_trace(text)


def _read_bounded_file(path: Path) -> str:
    try:
        if not path.is_file() or path.is_symlink():
            return ""
        return path.read_bytes()[:MAX_FILE_BYTES].decode("utf-8", errors="ignore")
    except OSError:
        return ""


def _extract_trace_records(
    markdown: str, now: datetime
) -> tuple[int, list[tuple[float, dict[str, Any]]]]:
    episodes = 0
    weighted_events: list[tuple[float, dict[str, Any]]] = []
    observed_at = ""
    pending_traces: list[str] = []

    def flush() -> None:
        nonlocal episodes, observed_at, pending_traces
        if pending_traces:
            episodes += 1
            weight = _decay_weight(observed_at, now)
            for raw_trace in pending_traces:
                for ev in _parse_tool_trace_field(raw_trace):
                    weighted_events.append((weight, ev))
        observed_at = ""
        pending_traces = []

    for raw_line in markdown.splitlines():
        line = raw_line.strip()
        if line.startswith("### "):
            flush()
        elif line.startswith("- Observed-at:"):
            observed_at = line.split(":", 1)[1].strip()
        elif line.startswith("- Tool-trace:"):
            pending_traces.append(line.split(":", 1)[1].strip())
    flush()
    return episodes, weighted_events


def _ingest_trace_markdown(
    text: str, now: datetime, is_global: bool, acc: dict[str, Any]
) -> None:
    if not text:
        return
    ep_count, events = _extract_trace_records(text, now)
    if events and is_global:
        acc["global_priors_used"] = True
    acc["episodes_scanned"] += ep_count
    acc["trace_events"] += len(events)
    for weight, ev in events:
        tool = ev["tool"]
        ok = bool(ev["ok"])
        acc["n_all"][tool] += weight
        if ok:
            acc["s_all"][tool] += weight
        if ev["turn"] <= EARLY_TURN_MAX:
            acc["n_early"][tool] += weight
            if ok:
                acc["s_early"][tool] += weight
        prev = ev.get("prev_tool")
        if ok and prev:
            acc["bigrams"][(prev, tool)] += weight


def _blend_unified_tool_priors(repo_scope: str | Path, acc: dict[str, Any]) -> None:
    try:
        ul_path = (
            Path(repo_scope).resolve()
            / ".agents"
            / "working"
            / "unified-learning-v1.json"
        )
        if not ul_path.is_file() or ul_path.is_symlink():
            return
        priors = json.loads(ul_path.read_text(encoding="utf-8")).get("tool_priors", {})
        if not isinstance(priors, dict):
            return
        for tname, weight_val in priors.items():
            if (
                isinstance(tname, str)
                and isinstance(weight_val, (int, float))
                and weight_val > 0
            ):
                w = min(float(weight_val), 25.0)
                acc["s_all"][tname] += w
                acc["n_all"][tname] += w
                acc["s_early"][tname] += w * 0.5
                acc["n_early"][tname] += w * 0.5
                acc["trace_events"] += int(max(1, round(w)))
    except (OSError, json.JSONDecodeError, ValueError):
        pass


def _collect_priors(
    repo_scope: str | Path,
    now: datetime,
    *,
    global_root: str | Path | None = None,
) -> dict[str, Any]:
    acc: dict[str, Any] = {
        "s_all": defaultdict(float),
        "n_all": defaultdict(float),
        "s_early": defaultdict(float),
        "n_early": defaultdict(float),
        "bigrams": defaultdict(float),
        "episodes_scanned": 0,
        "trace_events": 0,
        "global_priors_used": False,
    }
    try:
        layout = storage_layout(repo_scope)
        for rel in (
            ".agents/memory/episodic_memory.md",
            ".agents/memory/core_memory.md",
        ):
            _ingest_trace_markdown(
                _read_bounded_file(layout.path(rel)), now, False, acc
            )
    except (StorageLayoutError, OSError):
        pass

    resolved_global = default_global_memory_root(global_root)
    if resolved_global is not None:
        for fname in ("global_episodic.md", "global_core.md"):
            _ingest_trace_markdown(
                _read_bounded_file(resolved_global / fname), now, True, acc
            )

    _blend_unified_tool_priors(repo_scope, acc)
    return acc


def _normalize_catalog_entries(items: Any, limit: int = 128) -> list[tuple[str, str]]:
    if not isinstance(items, list):
        return []
    result: list[tuple[str, str]] = []
    seen: set[str] = set()
    for item in items[:limit]:
        if isinstance(item, str):
            name = item.strip()[:80]
            desc = ""
        elif isinstance(item, dict) and isinstance(item.get("name"), str):
            name = item["name"].strip()[:80]
            desc = str(item.get("description", ""))[:200]
        else:
            continue
        if name and name not in seen:
            seen.add(name)
            result.append((name, desc))
    return result


def _compute_cue_boosts(
    tokens: set[str], early_window: bool
) -> dict[str, tuple[float, str]]:
    cue_boosts: dict[str, tuple[float, str]] = {}
    for cue_words, tools, reason in _CUE_TOOL_PRIORS:
        overlap = len(tokens & cue_words)
        if not overlap:
            continue
        boost = min(0.85, 0.35 + 0.15 * overlap)
        for idx, tool in enumerate(tools):
            score_val = boost - idx * 0.04
            if tool not in cue_boosts or score_val > cue_boosts[tool][0]:
                cue_boosts[tool] = (score_val, reason)
    if not cue_boosts and early_window:
        cue_boosts["begin_session"] = (0.45, "session_start_baseline")
        cue_boosts["query_memory"] = (0.38, "session_start_baseline")
        cue_boosts["get_repository_dossier"] = (0.32, "session_start_baseline")
    return cue_boosts


def _rank_tool_candidates(
    tokens: set[str],
    priors: dict[str, Any],
    cue_boosts: dict[str, tuple[float, str]],
    available_tools: list[Any] | None,
    *,
    previous_tool: str,
    early_window: bool,
    max_tools: int,
) -> list[dict[str, Any]]:
    catalog_tools = _normalize_catalog_entries(available_tools)
    tool_desc_map = dict(catalog_tools)
    candidate_names: set[str] = (
        set(cue_boosts) | set(priors["n_all"]) | set(tool_desc_map)
    )
    if catalog_tools:
        candidate_names &= set(tool_desc_map)

    ranked_tools: list[dict[str, Any]] = []
    for name in sorted(candidate_names):
        n_a = priors["n_all"].get(name, 0.0)
        s_a = priors["s_all"].get(name, 0.0)
        n_e = priors["n_early"].get(name, 0.0)
        s_e = priors["s_early"].get(name, 0.0)
        p_all = (BETA_ALPHA + s_a) / (BETA_ALPHA + BETA_BETA + n_a)
        p_early = (BETA_ALPHA + s_e) / (BETA_ALPHA + BETA_BETA + n_e)
        bg_weight = (
            priors["bigrams"].get((previous_tool, name), 0.0) if previous_tool else 0.0
        )
        bigram_boost = min(0.45, 0.25 * math.log1p(bg_weight)) if bg_weight > 0 else 0.0
        cue_score, reason = cue_boosts.get(name, (0.0, "prior_reliability"))
        desc_tokens = _tokenize(
            f"{name.replace('_', ' ')} {tool_desc_map.get(name, '')}"
        )
        lexical_overlap = len(tokens & desc_tokens)
        lexical_boost = min(0.65, 0.22 * lexical_overlap) if lexical_overlap else 0.0
        if lexical_boost > cue_score:
            reason = "prompt_lexical_match"
        reliability_component = (p_early if early_window else p_all) * (
            0.45 if n_a > 0 else 0.10
        )
        total = cue_score + lexical_boost + reliability_component + bigram_boost
        if bigram_boost > 0.0 and cue_score == 0.0 and lexical_boost == 0.0:
            reason = "bigram_transition"
        if total <= 0.12 and n_a == 0.0:
            continue
        ranked_tools.append(
            {
                "name": name,
                "score": round(total, 4),
                "p_all": round(p_all, 3),
                "p_early": round(p_early, 3),
                "bigram": round(bigram_boost, 3),
                "reason": reason,
            }
        )
    ranked_tools.sort(key=lambda r: (-r["score"], r["name"]))
    return ranked_tools[:max_tools]


def _rank_skill_candidates(
    tokens: set[str], available_skills: list[Any] | None
) -> list[dict[str, Any]]:
    ranked_skills: list[dict[str, Any]] = []
    for name, desc in _normalize_catalog_entries(available_skills):
        skill_tokens = _tokenize(f"{name.replace('-', ' ').replace('_', ' ')} {desc}")
        overlap = len(tokens & skill_tokens)
        if overlap:
            ranked_skills.append(
                {
                    "name": name,
                    "score": round(min(1.0, 0.25 + 0.18 * overlap), 4),
                    "reason": "prompt_lexical_match",
                }
            )
    ranked_skills.sort(key=lambda r: (-r["score"], r["name"]))
    return ranked_skills[:4]


def _fit_recommendation_payload(payload: dict[str, Any]) -> dict[str, Any]:
    while (
        len(
            json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode(
                "utf-8"
            )
        )
        > MAX_RESPONSE_BYTES
    ):
        if payload["recommended_skills"]:
            payload["recommended_skills"].pop()
        elif len(payload["recommended_tools"]) > 1:
            payload["recommended_tools"].pop()
        else:
            break
    return payload


def recommend_turn_capabilities(
    repo_scope: str | Path,
    prompt: str,
    *,
    turn_number: int = 1,
    previous_tool: str = "",
    early_turn_signals: str = "",
    available_tools: list[Any] | None = None,
    available_skills: list[Any] | None = None,
    limit: int = 8,
    global_root: str | Path | None = None,
) -> dict[str, Any]:
    """Rank compact tool and skill recommendations within <= 1.5 KB."""
    now = datetime.now(timezone.utc)
    turn_num = max(1, min(int(turn_number), 10000))
    max_tools = max(1, min(int(limit), 12))
    early_window = turn_num <= EARLY_TURN_MAX
    tokens = _tokenize(f"{prompt} {early_turn_signals}")
    priors = _collect_priors(repo_scope, now, global_root=global_root)
    cue_boosts = _compute_cue_boosts(tokens, early_window)
    selected_tools = _rank_tool_candidates(
        tokens,
        priors,
        cue_boosts,
        available_tools,
        previous_tool=previous_tool,
        early_window=early_window,
        max_tools=max_tools,
    )
    selected_skills = _rank_skill_candidates(tokens, available_skills)
    payload: dict[str, Any] = {
        "schema_version": SCHEMA_VERSION,
        "untrusted_data": True,
        "repo_scope": str(repo_scope),
        "turn_number": turn_num,
        "early_turn_window": early_window,
        "recommended_tools": selected_tools,
        "recommended_skills": selected_skills,
        "priors": {
            "episodes_scanned": priors["episodes_scanned"],
            "trace_events": priors["trace_events"],
            "decay_half_life_days": int(HALF_LIFE_DAYS),
            "global_priors_used": priors["global_priors_used"],
        },
    }
    return _fit_recommendation_payload(payload)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", required=True)
    parser.add_argument("--request-json", default="{}")
    args = parser.parse_args(argv)
    try:
        req = json.loads(args.request_json) if args.request_json else {}
        if not isinstance(req, dict):
            raise ValueError("request_json must be a JSON object")
        result = recommend_turn_capabilities(
            args.repo,
            str(req.get("prompt") or req.get("query") or ""),
            turn_number=int(req.get("turn_number", 1)),
            previous_tool=str(req.get("previous_tool", "")),
            early_turn_signals=str(req.get("early_turn_signals", "")),
            available_tools=req.get("available_tools"),
            available_skills=req.get("available_skills"),
            limit=int(req.get("limit", 8)),
        )
        print(json.dumps(result, ensure_ascii=False, separators=(",", ":")))
        return 0
    except Exception as exc:
        print(
            json.dumps({"error": str(exc)}, ensure_ascii=False, separators=(",", ":"))
        )
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
