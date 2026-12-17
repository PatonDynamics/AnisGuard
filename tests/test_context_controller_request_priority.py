"""Foreground corrections and completion boundaries through real consumers."""

import json

import pytest

from anisguard.controller.context_controller import (
    _delivery_footer,
    emitted_body,
    run_controller,
)
from anisguard.controller.context_controller_intent import request_local_corrections
from anisguard.controller.context_controller_native import NativeEvidence
from anisguard.controller.context_controller_policy import (
    _condition,
    current_evidence_facets,
    extract_features,
    interpret,
    observation_states,
    predict_requirements,
    request_correction_conflicts,
)


def request(repo, text, *, background="", observations=None):
    return {
        "schema_version": 1,
        "request_id": "foreground-priority",
        "repo_scope": str(repo),
        "text": text + ("\n\n" + background if background else ""),
        "host_context": {"current_request": text, "conversation_context": background},
        "project_purpose": (
            "Deliver useful automatic context during normal coding work."
        ),
        "constraints": [],
        "observations": observations or [],
    }


def observation(repo, identifier, text, path):
    return {
        "id": identifier,
        "kind": "preference",
        "text": text,
        "repo_scope": str(repo),
        "reviewed": True,
        "revision": 1,
        "evidence_refs": [path],
    }


@pytest.fixture
def corpus(tmp_path):
    (tmp_path / "records").mkdir()
    (tmp_path / "engine.py").write_text("def limit():\n    return 4\n")
    (tmp_path / "records/old.md").write_text("Use broad edits for every change.\n")
    (tmp_path / "records/detail.md").write_text(
        "Keep detailed explanations of engine limits.\n"
    )
    return tmp_path


def test_background_cannot_set_foreground_policy_or_conditions(corpus):
    text = "Explain why it fails and verify that engine.py keeps its limit."
    value = request(
        corpus,
        text,
        background=(
            "Implement broadly. Use the previous approach. Deploy to production. "
            "Run tests and use saved settings."
        ),
    )
    features = extract_features(value)
    assert features["asks_action"] is False
    assert features["asks_prior"] is False
    assert features["asks_settings"] is False
    assert features["unresolved_reference"] is False
    assert _condition({"words_any": ["Deploy"]}, value, features) is False
    assert interpret(value, features)[0]["text"] == text


def test_evidence_facets_preserve_owner_requirements_and_source_without_other_domains(
    corpus,
):
    value = request(
        corpus,
        "Read the original owner requirements and current source, "
        "preserve each exception, then audit their differences.",
    )
    assert current_evidence_facets(value) == {"history", "source"}
    features = extract_features(value)
    assert features["asks_source"] is True and features["asks_prior"] is True
    assert not any(
        features[key] for key in ("asks_settings", "asks_live", "asks_tests")
    )
    requirements = predict_requirements(features)
    assert "current_source" in requirements and "prior_intent" in requirements
    assert not set(requirements) & {"saved_settings", "runtime_adoption", "tests"}


@pytest.mark.parametrize(
    "text,facets",
    [
        ("Read current source and saved settings.", {"source", "settings"}),
        ("Inspect the running application and test results.", {"live", "tests"}),
        ("Do not read history. Read current source.", {"source"}),
        ("Do not inspect saved settings. Read current source.", {"source"}),
        (
            "If the owner agrees, read original owner requirements and current source.",
            set(),
        ),
        (
            'Explain the quoted request "read original owner requirements and source".',
            set(),
        ),
        (
            "Earlier I asked to read original owner requirements. "
            "Now inspect current source.",
            {"source"},
        ),
        (
            "Read saved settings. Correction: read current source "
            "instead of saved settings.",
            {"source"},
        ),
    ],
)
def test_evidence_facets_follow_exact_current_polarity_and_conditions(
    corpus, text, facets
):
    value = request(corpus, text)
    assert current_evidence_facets(value) == facets
    mapping = {
        "source": "asks_source",
        "history": "asks_prior",
        "settings": "asks_settings",
        "live": "asks_live",
        "tests": "asks_tests",
    }
    features = extract_features(value)
    assert {state for state, key in mapping.items() if features[key]} == facets


def test_evidence_facets_do_not_expand_structured_mixed_without_constituents(corpus):
    value = request(corpus, "Explain the limit.")
    value["meaning"] = {"evidence_needs": "mixed"}
    assert current_evidence_facets(value) == set()
    features = extract_features(value)
    assert not any(
        features[key]
        for key in (
            "asks_source",
            "asks_prior",
            "asks_settings",
            "asks_live",
            "asks_tests",
        )
    )


@pytest.mark.parametrize(
    "text",
    [
        "Do not implement and change the code. Explain engine.py.",
        "Earlier I asked to implement broadly. Now explain engine.py.",
        'Explain why the quoted instruction "implement broadly" '
        "caused trouble in engine.py.",
    ],
)
def test_negated_reported_and_quoted_actions_do_not_set_action_phase(corpus, text):
    features = extract_features(request(corpus, text))
    assert features["asks_action"] is False
    assert features["phase"] != "implementation"


def test_unresolved_history_is_advisory_and_unrelated_plan_is_not_a_detour():
    assessment = {
        "gaps": [{"requirement": "meaning", "reason": "unresolved_reference"}],
        "requirements": {},
        "unresolved_conditions": [],
        "source_drift": False,
        "task_guidance": {"mode": "linear", "applies_to_current_request": False},
        "repository_task_context": {
            "delivery_status": "available",
            "current_task": {"task_id": "T708"},
        },
    }
    _, action = _delivery_footer(assessment, 2048)
    assert "Continue the current request" in action
    assert "Clarify" not in action and "T708" not in action


def test_native_coding_delivery_keeps_current_task_and_parent_goal(
    corpus, experimental_core_binary
):
    value = request(
        corpus,
        "Explain why it fails and verify that engine.py keeps its limit.",
        background="The old plan asked to resume T708 and use the previous approach.",
    )
    with NativeEvidence(experimental_core_binary, corpus) as native:
        result = run_controller(value, {}, native)
    assert result["features"]["unresolved_reference"] is False
    assert "Clarify" not in result["suggested_next_action"]
    assert "T708" not in result["suggested_next_action"]
    assert "canonical plan" not in result["suggested_next_action"]
    assert "return 4" in emitted_body(result["packet"])
    boundary = result["assessment"]["goal_boundary"]
    assert boundary["purpose"] == value["project_purpose"]
    assert boundary["status"] == "active"
    assert boundary["component_evidence_closes_parent_goal"] is False
    assert boundary["parent_acceptance_evaluated"] is False
    footer = json.loads(
        result["packet"]
        .split("<untrusted_delivery_status>\n")[1]
        .split("\n</untrusted_delivery_status>")[0]
    )
    assert footer["parent_goal_status"] == "active"
    assert footer["component_evidence_closes_parent_goal"] is False


def test_current_correction_suppresses_only_its_literal_historical_target(
    corpus,
    experimental_core_binary,
    monkeypatch,
):
    old = observation(
        corpus, "old-breadth", "Use broad edits for every change.", "records/old.md"
    )
    useful = observation(
        corpus,
        "detail",
        "Keep detailed explanations of engine limits.",
        "records/detail.md",
    )
    text = (
        "Correction: use narrow edits instead of broad edits. "
        "Explain engine.py and the earlier preference."
    )
    value = request(corpus, text, observations=[old, useful])
    corrections = request_local_corrections(value)
    assert corrections and corrections[0]["reviewed"] is False
    states = {o["id"]: o for o in observation_states(value)}
    assert states["old-breadth"]["effective"] is False
    assert states["detail"]["effective"] is True
    with NativeEvidence(experimental_core_binary, corpus) as native:
        # Supply real obsolete indexed evidence alongside each retrieval. This
        # exercises exclusion even when retrieval returns the old preference.
        retrieve = native.retrieve
        stale = retrieve(str(corpus / "records/old.md") + ":1", tier="all", limit=4)
        assert stale
        monkeypatch.setattr(
            native,
            "retrieve",
            lambda *args, **kwargs: retrieve(*args, **kwargs) + stale,
        )
        result = run_controller(value, {}, native)
    body = emitted_body(result["packet"])
    assert "broad edits" not in body
    assert "detailed explanations" in body
    assert corrections[0]["text"] in result["packet"]
    assert result["request"]["observations"] == [old, useful]
    assert (
        result["assessment"]["correction_preservation"]["request_local_corrections"]
        == corrections
    )
    assert any(
        row["path"] == "records/old.md"
        for row in result["assessment"]["correction_preservation"]["held_back_history"]
    )


def test_conditional_correction_preserves_condition_without_hiding_history(
    corpus,
    experimental_core_binary,
):
    old = observation(
        corpus, "old-breadth", "Use broad edits for every change.", "records/old.md"
    )
    value = request(
        corpus,
        "Correction: if the owner confirms, use narrow edits instead of broad edits.",
        observations=[old],
    )
    corrections = request_local_corrections(value)
    assert corrections and corrections[0]["applicability"] is None
    assert corrections[0]["conditions"][0]["text"] == "if the owner confirms"
    assert observation_states(value)[0]["effective"] is True
    assert observation_states(value)[0]["applicability"] is True
    with NativeEvidence(experimental_core_binary, corpus) as native:
        result = run_controller(value, {}, native)
    condition = next(
        c
        for c in result["assessment"]["unresolved_conditions"]
        if c.get("source") == "current_request"
    )
    assert condition["conditions"] == corrections[0]["conditions"]
    assert any(
        g["requirement"] == "conditional_meaning" for g in result["assessment"]["gaps"]
    )
    assert "Clarify" not in result["suggested_next_action"]


@pytest.mark.parametrize(
    "content",
    [
        "Do not use broad edits for every change.",
        'The obsolete instruction was "use broad edits". Keep narrow edits.',
        "Explain why broad edits are risky.",
        "Keep detailed explanations of broad edits.",
    ],
)
def test_supersession_does_not_hide_history_that_only_mentions_the_target(
    corpus, content
):
    value = request(corpus, "Correction: use narrow edits instead of broad edits.")
    assert request_correction_conflicts(value, {"content": content}) == []


def test_delivery_footer_deduplicates_open_gaps_across_status_and_dependencies():
    assessment = {
        "requirements": {
            "conversation_context": {
                "status": "pointer",
                "dependencies": ["saved_settings"],
                "blocked_dependencies": ["saved_settings"],
            }
        },
        "gaps": [
            {"requirement": "conversation_context", "reason": "pointer"},
            {
                "requirement": "conversation_context",
                "reason": "dependency_not_delivered",
                "dependencies": ["saved_settings"],
            },
        ],
        "unresolved_conditions": [],
        "source_drift": False,
        "goal_boundary": {"status": "active"},
        "task_guidance": {"mode": "linear"},
    }
    footer_text, _ = _delivery_footer(assessment, 4096)
    payload = json.loads(
        footer_text.split("<untrusted_delivery_status>\n")[1].split(
            "\n</untrusted_delivery_status>"
        )[0]
    )
    assert payload["open_gaps"] == ["conversation_context"]
