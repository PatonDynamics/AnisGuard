"""Permanent pytest gate wrapping the 4-Domain Retrieval & Learning Evaluation Lab."""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts import eval_retrieval_learning_lab as lab  # noqa: E402


def test_four_domain_retrieval_and_learning_lab_passes_all_gates():
    """Run live compiled gem-core across Code, Literature, SME Ops, and Voice Dictation."""
    report = lab.run_lab()
    assert report["passed"] is True, (
        f"Retrieval & Learning Lab failed checks={report['checks']} "
        f"pathology={report['pathology_gates']} "
        f"bootstrap={report['paired_bootstrap_2000']}"
    )
    a1 = report["ablation"]["A1_pure_bm25_cold"]
    a2 = report["ablation"]["A2_hygiene_and_dictation_fuzzy_cold"]
    a3 = report["ablation"]["A3_frozen_learned_hela_and_priors"]

    # Statistical lift from hygiene + dictation fuzzy fallback over pure BM25
    assert a2["mrr"] > a1["mrr"]
    assert a2["dictation_typo_mrr"] > a1["dictation_typo_mrr"]
    assert report["paired_bootstrap_2000"]["A2_vs_A1_overall_mrr"]["p_value"] < 0.05

    # Zero-forgetting / non-degradation after HeLa + Unified Learning training
    assert a3["mrr"] >= a2["mrr"] - 0.01
    assert a3["held_out_mrr"] >= a2["held_out_mrr"] - 0.01

    # All 6 pathology & robustness gates must pass
    for gate_name, gate in report["pathology_gates"].items():
        assert gate["passed"] is True, (
            f"Pathology gate failed: {gate_name} -> {gate['detail']}"
        )
