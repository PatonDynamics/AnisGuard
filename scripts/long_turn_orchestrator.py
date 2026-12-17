#!/usr/bin/env python3
"""Inspect continuity evidence and report measured controller activity."""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parent.parent
if __package__ in (None, ""):
    sys.path.insert(0, str(REPO_ROOT))

from anisguard.core.storage_layout import read_project_genesis  # noqa: E402


def compute_hallucination_risk_index(
    turn_count: int,
    omitted_sections: int | None,
    total_scanned: int | None,
    unverified_claims: float | None = None,
) -> dict[str, Any]:
    """Keep the legacy entry point while exposing measured inputs only."""
    omission_ratio = None
    if (
        type(omitted_sections) is int
        and type(total_scanned) is int
        and 0 <= omitted_sections <= total_scanned
        and total_scanned > 0
    ):
        omission_ratio = omitted_sections / total_scanned
    return {
        "hri_score": None,
        "status": "unmeasured",
        "metrics": {
            "turn_count": turn_count,
            "omitted_sections": omitted_sections,
            "total_scanned": total_scanned,
            "omission_ratio": omission_ratio,
            "caller_estimate_unverified_claims": unverified_claims,
        },
    }


def controller_retention_status(result: dict) -> dict:
    """Project the completed controller's own counters and capture state."""
    capture = result.get("learning_capture") or {}
    return {
        "engine_request_count": result.get("engine_request_count"),
        "counter_scope": "current_engine_process",
        "episode_captured": capture.get("captured") is True,
        "episode_id": capture.get("episode_id"),
        "review_status": "unreviewed" if capture.get("captured") else "not_applicable",
        "compaction": "requires_explicit_save_first_request",
    }


def orchestrate_200_turn_packet(
    turn_count: int,
    current_focus_file: str,
    target_budget_bytes: int = 65536,
    omitted_sections: int | None = None,
    total_scanned: int | None = None,
    *,
    repo_scope: str | Path = REPO_ROOT,
) -> dict[str, Any]:
    """Read the current foundation and static impact for the requested path."""
    from scripts.check_call_invariants import check_file_invariants

    started = time.perf_counter()
    genesis = read_project_genesis(repo_scope)
    impact = check_file_invariants(current_focus_file, repo_scope=repo_scope)
    return {
        "status": "inspected",
        "turn_count": turn_count,
        "turn_count_source": "caller",
        "target_ceiling_bytes": target_budget_bytes,
        "latency_ms": round((time.perf_counter() - started) * 1000, 3),
        "hallucination_risk": compute_hallucination_risk_index(
            turn_count, omitted_sections, total_scanned
        ),
        "active_focus_file": current_focus_file,
        "call_graph_invariants": impact,
        "genesis_anchor_loaded": genesis["status"] == "available",
        "genesis_anchor_bytes": genesis.get("utf8_bytes", 0),
        "genesis_anchor_sha256": genesis.get("sha256"),
        "compaction_requested": False,
        "compaction_completed": False,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", type=Path, default=REPO_ROOT)
    parser.add_argument("--turns", type=int, required=True, help="Observed turn count")
    parser.add_argument("--focus", default="server.py", help="Active focus file")
    parser.add_argument("--budget", type=int, default=65536, help="Target byte budget")
    args = parser.parse_args()
    if args.turns < 0 or args.budget <= 0:
        parser.error("Need a nonnegative turn count and positive byte budget")
    print(
        json.dumps(
            orchestrate_200_turn_packet(
                args.turns,
                args.focus,
                args.budget,
                repo_scope=args.repo,
            ),
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
