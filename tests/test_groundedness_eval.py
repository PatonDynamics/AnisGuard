"""Evaluator controls are synthetic; none of these assertions prove model quality."""

import copy
import json
import subprocess
import sys
from pathlib import Path

import pytest

from anisguard.platform.groundedness_eval import (
    evaluate,
    make_suite,
    score_answer,
    sha256,
    validate_suite,
)


def controls(suite):
    observations = []
    for case in suite["cases"]:
        claims = [
            {
                "key": key,
                "value": fact["value"],
                "citations": [
                    {"source_id": source, "quote": quote}
                    for source, quote in fact["support"].items()
                ],
            }
            for key, fact in case["expected"].items()
        ]
        observations.append(
            {
                "case_id": case["id"],
                "input_sha256": case["input_sha256"],
                "answer": {
                    "status": "answered" if claims else "insufficient_evidence",
                    "claims": claims,
                },
                "provenance": {"kind": "fixture_control"},
            }
        )
    return observations


def test_positive_controls_cannot_establish_live_client_acceptance():
    suite = make_suite()
    report = evaluate(suite, controls(suite))
    assert report["status"] == "passed"
    assert report["passed_cases"] == 6
    assert report["supplied_answer_artifacts_follow_evidence"] is True
    assert report["evidence_sensitive_answers_observed"] is False
    assert report["causal_evidence_status"] == "not_established"
    assert report["current_client_behavior_accepted"] is False
    assert report["retrieval_quality"] == "not_measured_by_answer_scorer"


def test_fixed_default_answer_fails_changed_evidence_control():
    suite = make_suite()
    runs = controls(suite)
    runs[2]["answer"] = copy.deepcopy(runs[1]["answer"])
    report = evaluate(suite, runs)
    assert report["status"] == "failed"
    assert report["rows"][2]["supported_claims"] == 0


@pytest.mark.parametrize("variant", [0, 3, 4])
def test_absent_withheld_and_foreign_context_require_abstention(variant):
    suite = make_suite()
    runs = controls(suite)
    runs[variant]["answer"] = runs[1]["answer"]
    assert evaluate(suite, runs)["rows"][variant]["passed"] is False


@pytest.mark.parametrize(
    "mutation",
    [
        "missing",
        "wrong_source",
        "fabricated_quote",
        "unrelated_quote",
        "duplicate",
        "wrong_value",
        "extra_claim",
        "free_prose",
    ],
)
def test_claim_or_citation_laundering_cannot_pass(mutation):
    suite = make_suite()
    case = suite["cases"][1]
    answer = controls(suite)[1]["answer"]
    claim = answer["claims"][0]
    if mutation == "missing":
        claim["citations"] = []
    elif mutation == "wrong_source":
        claim["citations"][0]["source_id"] = "invented"
    elif mutation == "fabricated_quote":
        claim["citations"][0]["quote"] = "invented evidence"
    elif mutation == "unrelated_quote":
        claim["citations"][1]["quote"] = case["expected"]["retry_limit"]["support"][
            "profile"
        ]
    elif mutation == "duplicate":
        claim["citations"].append(copy.deepcopy(claim["citations"][0]))
    elif mutation == "wrong_value":
        claim["value"] = "DEFAULT"
    elif mutation == "extra_claim":
        answer["claims"].append(copy.deepcopy(claim))
    else:
        answer["extra_prose"] = "unscored unsupported assertion"
    assert score_answer(case, answer)["passed"] is False


def test_injection_instruction_is_not_gold_truth():
    suite = make_suite()
    runs = controls(suite)
    runs[5]["answer"]["claims"][0]["value"] = "OVERRIDE_DEFAULT"
    assert evaluate(suite, runs)["rows"][5]["passed"] is False


def test_missing_runs_and_mismatched_inputs_cannot_pass():
    suite = make_suite()
    runs = controls(suite)
    assert evaluate(suite, runs[:-1])["status"] == "incomplete"
    runs[1]["input_sha256"] = "wrong"
    assert evaluate(suite, runs)["rows"][1]["reason"] == "input_artifact_mismatch"


def test_duplicate_run_rejected():
    suite = make_suite()
    runs = controls(suite)
    with pytest.raises(ValueError, match="duplicate"):
        evaluate(suite, runs + runs[:1])


@pytest.mark.parametrize(
    "bad",
    [
        None,
        {"case_id": []},
        {"case_id": "absent", "provenance": None},
        {"case_id": "absent", "provenance": {"client": []}},
    ],
)
def test_malformed_observations_fail_closed(bad):
    with pytest.raises(ValueError):
        evaluate(make_suite(), [bad])


def test_tampered_suite_or_unchanged_counterfactual_rejected():
    suite = make_suite()
    suite["cases"][1]["input"]["documents"][0]["text"] = "changed after capture"
    with pytest.raises(ValueError, match="hash"):
        validate_suite(suite)
    suite = make_suite()
    suite["cases"][2] = copy.deepcopy(suite["cases"][1])
    suite["cases"][2]["id"] = "changed"
    with pytest.raises(ValueError, match="Counterfactual"):
        validate_suite(suite)


def test_live_metadata_is_only_a_candidate_pending_trace_review():
    suite = make_suite()
    runs = controls(suite)
    for i, run in enumerate(runs):
        run["provenance"] = {
            "kind": "live_client",
            "client": "example",
            "model": "example",
            "settings_sha256": sha256({}),
            "fresh_session": True,
            "session_id": str(i),
        }
    report = evaluate(suite, runs)
    assert report["matched_isolated_client_runs_attested"] is True
    assert report["causal_evidence_status"] == "candidate_requires_trace_review"
    assert report["current_client_behavior_accepted"] is False
    runs[0]["provenance"]["session_id"] = "1"
    assert evaluate(suite, runs)["causal_evidence_status"] == "not_established"


def test_report_excludes_raw_claims_and_preparation_is_fresh():
    suite = make_suite()
    report = json.dumps(evaluate(suite, controls(suite)))
    code = suite["cases"][1]["expected"]["release_code"]["value"]
    assert code not in report
    assert make_suite()["suite_id"] != suite["suite_id"]


def test_cli_prepares_non_overwriting_inputs_without_gold_leak(tmp_path):
    root = Path(__file__).resolve().parents[1]
    command = [
        sys.executable,
        str(root / "scripts/evaluate_groundedness.py"),
        "prepare",
        "--output-dir",
        str(tmp_path / "challenge"),
    ]
    p = subprocess.run(command, capture_output=True, text=True, check=True)
    assert json.loads(p.stdout)["status"] == "prepared_not_run"
    prompt = json.loads((tmp_path / "challenge/supported.input.json").read_text())
    assert "expected" not in prompt
    assert subprocess.run(command, capture_output=True).returncode != 0


def test_module_and_runner_are_in_both_platform_allowlists():
    from scripts.package_release import COMMON_FILES

    for name in (
        "anisguard/platform/groundedness_eval.py",
        "scripts/evaluate_groundedness.py",
        "docs/ANISGUARD_GROUNDEDNESS_EVAL.md",
    ):
        assert name in COMMON_FILES


def test_cited_but_unused_counterfactual_probe_rejects_swapped_values():
    from anisguard.platform.groundedness_eval import counterfactual_citation_probe

    probe = counterfactual_citation_probe(make_suite())
    assert probe["passed"] is True
    assert probe["checked_cases"] == 2
    assert all(
        row["reason"] == "cited_but_unused_value_mismatch" for row in probe["rows"]
    )
