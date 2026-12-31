"""Evaluator guardrails; native integration uses the explicit experimental build."""

import json
from copy import deepcopy

import pytest

from scripts.run_context_controller_replay import (
    DEFAULT_FIXTURE,
    controller_request,
    evaluate_packet,
    load_fixture,
    materialize_fixture,
    packet_bodies,
    sha256,
)


def test_frozen_families_and_training_never_include_holdout():
    fixture = load_fixture()
    assert len(fixture["cases"]) == 48
    assert len(fixture["families"]["train"]) == len(fixture["families"]["holdout"]) == 6
    assert len(fixture["training_examples"]) == 24
    assert all(
        e["provenance"]["kind"] == "fixture" for e in fixture["training_examples"]
    )
    assert {c["split"] for c in fixture["cases"]} == {"train", "holdout"}


def test_controller_input_is_separate_from_evaluation_and_training(tmp_path):
    case = deepcopy(load_fixture()["cases"][0])
    case["gold"]["features"]["hidden_gold_canary"] = True
    request = controller_request(case, tmp_path)
    assert "gold" not in request
    assert "hidden_gold_canary" not in json.dumps(request)
    assert request["repo_scope"] == str(tmp_path.resolve())
    assert case["request"]["repo_scope"] == "@fixture_repo"


def test_metadata_and_pointer_labels_cannot_satisfy_decisive_facts():
    gold = {
        "mandatory": [
            {"path": "a.py", "snippet": "decisive_guard", "role": "current_source"}
        ],
        "requirements": ["current_source"],
        "features": {},
    }
    result = {
        "packet": "### Evidence: `/repo/a.py` decisive_guard (pointer only)\n",
        "requirements": [{"id": "current_source"}],
        "assessment": {"requirements": {"current_source": {"status": "excerpt"}}},
    }
    assert not evaluate_packet(result, gold)["decisive_fact_success"]
    result["packet"] += "```\n3 | decisive_guard\n```\n"
    assert evaluate_packet(result, gold)["decisive_fact_success"]


def test_body_fact_from_wrong_source_cannot_satisfy_gold():
    packet = "### Evidence: `/repo/wrong.py`\n```\n3 | decisive_guard\n```\n"
    result = {"packet": packet, "requirements": []}
    gold = {"mandatory": [{"path": "right.py", "snippet": "decisive_guard"}]}
    assert not evaluate_packet(result, gold)["decisive_fact_success"]
    assert packet_bodies(packet) == {"/repo/wrong.py": "decisive_guard"}


def test_unavailable_runtime_is_preserved_and_fake_fulfilment_rejected():
    gold = {"must_remain_unresolved": ["runtime_adoption"]}
    result = {
        "packet": "",
        "assessment": {"requirements": {"runtime_adoption": {"status": "unavailable"}}},
    }
    assert evaluate_packet(result, gold)["unresolved_preserved"]
    result["assessment"]["requirements"]["runtime_adoption"]["status"] = "excerpt"
    assert not evaluate_packet(result, gold)["unresolved_preserved"]


def test_source_identity_refuses_drift_and_path_escape(tmp_path):
    fixture = {"corpus": [{"path": "source.py", "text": "original\n"}]}
    identities = materialize_fixture(fixture, tmp_path)
    assert identities["source.py"] == sha256(tmp_path / "source.py")
    (tmp_path / "source.py").write_text("changed\n")
    with pytest.raises(ValueError, match="drift"):
        materialize_fixture(fixture, tmp_path)
    with pytest.raises(ValueError, match="unsafe"):
        materialize_fixture(
            {"corpus": [{"path": "../escape", "text": "bad"}]}, tmp_path
        )


def test_real_extraction_is_compared_to_separate_manual_features(tmp_path):
    from anisguard.controller.context_controller_policy import extract_features

    case = load_fixture()["cases"][0]
    request = controller_request(case, tmp_path)
    features = extract_features(request)
    result = {"packet": "", "features": features, "requirements": []}
    evaluated = evaluate_packet(result, case["gold"])
    assert features["asks_source"] is True
    assert "extraction_errors" in evaluated
    changed_gold = deepcopy(case["gold"])
    changed_gold["features"]["asks_source"] = False
    assert "asks_source" in evaluate_packet(result, changed_gold)["extraction_errors"]
    assert extract_features(request) == features


def test_native_fixture_path_executes_real_retrieval_and_rendering(
    tmp_path, experimental_core_binary
):
    binary = experimental_core_binary
    if not binary.is_file():
        pytest.skip("explicit experimental native build not present")
    from anisguard.controller.context_controller import run_controller
    from anisguard.controller.context_controller_native import NativeEvidence

    fixture = load_fixture(DEFAULT_FIXTURE)
    materialize_fixture(fixture, tmp_path)
    case = fixture["cases"][0]
    with NativeEvidence(binary, tmp_path, timeout=10) as native:
        result = run_controller(
            controller_request(case, tmp_path),
            {
                "schema_version": 1,
                "mode": "isolated",
                "policy": "rules",
                "contrast": False,
                "order": "interpret_first",
                "max_bytes": 8192,
                "max_candidates": 12,
                "max_revisions": 2,
                "timeout_s": 10,
            },
            native,
        )
    assert result["candidates"]
    for candidate in result["candidates"]:
        assert candidate["source_sha256"] == sha256(tmp_path / candidate["path"])
    assert result["selected_ids"]
    assert packet_bodies(result["packet"])
    assert evaluate_packet(result, case["gold"])["decisive_fact_success"]
