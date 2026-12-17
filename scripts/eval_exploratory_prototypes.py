#!/usr/bin/env python3
"""Read-only offline evaluator for Track 1C (Rank-Space RRF), Prototype A
(Laplacian Heat Diffusion), Prototype B (Elastic Budget), and GraphRAG Zero
Representative Evidence Selection.

Delegates Prototype A and Representative Evidence Selection retrieval scoring
to the non-circular, assertion-based multi-repo benchmark in
`scripts/eval_honest_benchmark.py` (never sampling targets from
`graph-ppr-v1.tsv`). Runs strictly read-only (`ANISGUARD_OBSERVER_MODE=1`).
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from anisguard.core import elastic_budget, rank_fusion  # noqa: E402
from scripts import eval_honest_benchmark  # noqa: E402


def evaluate_rank_space_rrf_invariants() -> dict[str, Any]:
    """Verify scale-invariance and noisy-tail suppression of 1 / (k + rank / d)."""
    strong_channel = ["target_auth.py", "router.py", "config.py"]
    noisy_channel = [f"noise_{i}.py" for i in range(1, 20)] + ["target_auth.py"]
    fused = rank_fusion.rank_space_rrf(
        {"verified": strong_channel, "noisy": noisy_channel},
        weights={"verified": 1.6, "noisy": 0.4},
    )
    top_id = fused[0][0] if fused else ""
    noise1_score = dict(fused).get("noise_1.py", 0.0)
    noise15_score = dict(fused).get("noise_15.py", 0.0)
    return {
        "top_item": top_id,
        "verified_beats_noisy_top1": top_id == "target_auth.py",
        "noisy_tail_decays_monotonically": noise1_score > noise15_score > 0.0,
        "noise1_score": noise1_score,
        "noise15_score": noise15_score,
    }


def evaluate_prototype_b_simulation(repo: Path) -> dict[str, Any]:
    """Simulate a 6-turn 1M-window session + PreCompact epoch bump (Observer-safe)."""
    prev_obs = os.environ.get("ANISGUARD_OBSERVER_MODE")
    prev_mode = os.environ.get("ANISGUARD_ELASTIC_BUDGET")
    os.environ["ANISGUARD_OBSERVER_MODE"] = "1"
    os.environ["ANISGUARD_ELASTIC_BUDGET"] = "on"
    try:
        turns_out: list[dict[str, Any]] = []
        burst_count = 0
        broad_prompt = (
            "Run a full architecture audit and multi-module refactor across "
            "adaptive_lod.py, turn_router.py, and hook_capture.py."
        )
        schedule = [
            (True, 0, 0.02, "architecture_design"),
            (False, 0, 0.12, "architecture_design"),
            (False, 0, 0.24, "surgical_fix"),
            (False, 0, 0.42, "surgical_fix"),
            (False, 0, 0.68, "surgical_fix"),
            (True, 1, 0.03, "architecture_design"),
        ]
        for is_t1, epoch, ratio, gear in schedule:
            res = elastic_budget.evaluate_elastic_turn_budget(
                repo,
                session_id="sim-session",
                is_turn1=is_t1,
                cache_epoch=epoch,
                prompt=broad_prompt,
                gear=gear,
                base_turn1_budget_bytes=16384,
                base_delta_budget_bytes=6144,
                window_tokens_override=1_000_000,
                utilization_ratio_override=ratio,
            )
            if res["regime"] == "turn1_burst":
                burst_count += 1
            turns_out.append(
                {
                    "is_turn1": is_t1,
                    "epoch": epoch,
                    "ratio": ratio,
                    "regime": res["regime"],
                    "applied_bytes": res["applied_budget_bytes"],
                    "compaction_advisory": res["compaction_advisory"],
                }
            )
        return {
            "turns": turns_out,
            "turn1_bursts_observed": burst_count,
            "turn2_never_bursts": all(
                t["regime"] != "turn1_burst" for t in turns_out if not t["is_turn1"]
            ),
            "hard_clamp_at_68pct": turns_out[4]["regime"] == "turn2_hard_clamp"
            and turns_out[4]["applied_bytes"] <= 512
            and turns_out[4]["compaction_advisory"],
            "post_compact_epoch_rearms": turns_out[5]["regime"] == "turn1_burst",
        }
    finally:
        if prev_obs is None:
            os.environ.pop("ANISGUARD_OBSERVER_MODE", None)
        else:
            os.environ["ANISGUARD_OBSERVER_MODE"] = prev_obs
        if prev_mode is None:
            os.environ.pop("ANISGUARD_ELASTIC_BUDGET", None)
        else:
            os.environ["ANISGUARD_ELASTIC_BUDGET"] = prev_mode


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--max-packet-bytes",
        type=int,
        default=eval_honest_benchmark.DEFAULT_PACKET_BUDGET,
    )
    args = parser.parse_args(argv)
    os.environ["ANISGUARD_OBSERVER_MODE"] = "1"
    os.environ["ANISGUARD_CONNECTED_SCOPE_READ_ONLY"] = "1"
    report = {
        "honest_assertion_benchmark": eval_honest_benchmark.run_honest_benchmark(
            max_packet_bytes=args.max_packet_bytes
        ),
        "rank_space_rrf": evaluate_rank_space_rrf_invariants(),
        "prototype_b_simulation": evaluate_prototype_b_simulation(ROOT),
    }
    print(json.dumps(report, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
