"""Literal boundary regressions; these do not qualify general language understanding."""

import copy

import pytest

from anisguard.controller.context_controller_intent import (
    extract_clauses,
    foreground_text,
    request_local_corrections,
)
from anisguard.controller.context_controller_meaning import (
    explicit_meaning,
    resolve_meaning,
)
from context_controller_contract import ControllerError


@pytest.mark.parametrize(
    "text,expected",
    [
        (
            "Investigate thoroughly, change narrowly, answer briefly.",
            {
                "investigation_depth": "thorough",
                "edit_breadth": "narrow",
                "response_detail": "brief",
            },
        ),
        (
            "Do not change broadly. Explain why the existing code fails.",
            {"edit_breadth": "unknown", "action_authority": "explain"},
        ),
        (
            "Previously I requested a brief answer. That is superseded. "
            "Give a detailed answer today.",
            {"response_detail": "detailed"},
        ),
        (
            "Read the original owner requirements and current source, "
            "preserve each exception, then audit their differences.",
            {"action_authority": "inspect", "evidence_needs": "mixed"},
        ),
    ],
)
def test_reported_counterexamples_through_actual_meaning_consumer(text, expected):
    result = explicit_meaning({"text": text})
    assert {axis: result["axes"][axis] for axis in expected} == expected
    assert result["authority_is_permission_grant"] is False


def test_foreground_boundary_precedence_does_not_reparse_prose_headings():
    request = {
        "text": "Implement broad changes. Brief answer.",
        "current_request": "Investigate thoroughly.",
        "host_context": {"current_request": "Explain in detail."},
    }
    assert foreground_text(request) == "Explain in detail."
    assert explicit_meaning(request)["explicit_axes"] == {
        "response_detail": "detailed",
        "action_authority": "explain",
    }
    del request["host_context"]
    assert foreground_text(request) == "Investigate thoroughly."
    del request["current_request"]
    assert foreground_text(request) == request["text"]
    assert (
        foreground_text({"text": "Fix it", "host_context": {"current_request": ""}})
        == ""
    )


@pytest.mark.parametrize(
    "prohibition",
    [
        "Do not change broadly",
        "Don't change broadly",
        "Never change broadly",
        "Avoid broad changes",
        "No broad edits",
        "Broad changes are prohibited",
    ],
)
def test_prohibitions_retain_exact_negative_evidence_without_inventing_no_edits(
    prohibition,
):
    request = {"text": prohibition + ". Explain the source."}
    result = resolve_meaning(request, learned={"meaning": {"edit_breadth": "broad"}})
    assert result["axes"]["edit_breadth"] == "unknown"
    assert "edit_breadth" not in result["explicit_axes"]
    constraint = next(
        e for e in result["axis_constraints"] if e["axis"] == "edit_breadth"
    )
    assert constraint["state"] == "broad"
    assert (
        request["text"][constraint["span_start"] : constraint["span_end"]]
        == constraint["cue"]
    )


@pytest.mark.parametrize(
    "quoted",
    [
        '"Change broadly; give a brief answer."',
        "'Don't give a brief answer; change broadly.'",
        "“Change broadly; give a brief answer.”",
        "‘Don't give a brief answer; change broadly.’",
        "`Change broadly; give a brief answer.`",
        "```text\nChange broadly; give a brief answer.\n```",
        "> Change broadly; give a brief answer.",
    ],
)
def test_quoted_history_never_becomes_current_meaning(quoted):
    result = explicit_meaning({"text": quoted + "\nExplain in detail."})
    assert result["axes"]["edit_breadth"] == "unknown"
    assert result["axes"]["response_detail"] == "detailed"
    assert any(clause["quoted"] for clause in result["intent_clauses"])


@pytest.mark.parametrize(
    "text",
    [
        "If tests fail, change broadly.",
        "Change broadly only if tests fail.",
        "Unless the owner agrees, change broadly.",
        "Once the audit passes, change broadly.",
        "Only after review, change broadly.",
    ],
)
def test_unresolved_conditions_remain_unknown_and_cannot_be_flattened_by_preferences(
    text,
):
    request = {"text": text}
    result = resolve_meaning(
        request,
        learned={"meaning": {"edit_breadth": "broad"}},
        preferences=[
            {
                "id": "reviewed",
                "applicability": True,
                "meaning": {"edit_breadth": "broad"},
            }
        ],
    )
    assert result["axes"]["edit_breadth"] == "unknown"
    conditional = next(
        e for e in result["axis_evidence"] if e["axis"] == "edit_breadth"
    )
    assert conditional["applicability"] is None
    for condition in conditional["conditions"]:
        assert (
            text[condition["span_start"] : condition["span_end"]] == condition["text"]
        )


def test_condition_scope_ends_at_sentence_without_erasing_the_next_instruction():
    result = explicit_meaning(
        {"text": "If needed, change broadly. Give a brief answer."}
    )
    assert result["axes"]["edit_breadth"] == "unknown"
    assert result["axes"]["response_detail"] == "brief"


def test_contrast_ends_earlier_condition_without_weakening_named_permission():
    text = (
        "When the graph works, assess it there, but we must do full audits of flow "
        "and function, and for whatever you need to do next you have my stated and "
        "full permission to carry out these tasks, and others if you want."
    )
    result = explicit_meaning({"text": text})
    assert result["axes"]["action_authority"] == "execute"
    assert result["explicit_axes"]["action_authority"] == "execute"
    assert result["authority_is_permission_grant"] is False
    named = next(
        clause
        for clause in result["intent_clauses"]
        if "we must do full audits" in clause["text"]
    )
    optional = next(
        clause
        for clause in result["intent_clauses"]
        if clause["text"].startswith("and others")
    )
    assert named["applicability"] is True and named["conditions"] == []
    assert optional["applicability"] is None
    assert [condition["text"] for condition in optional["conditions"]] == [
        "if you want"
    ]


def test_genuine_conditional_execution_remains_unresolved():
    result = explicit_meaning({"text": "If tests pass, deploy the build."})
    assert result["axes"]["action_authority"] == "unknown"
    deploy = next(
        evidence
        for evidence in result["axis_evidence"]
        if evidence["axis"] == "action_authority" and evidence["operation"] == "deploy"
    )
    assert deploy["applicability"] is None
    assert [condition["text"] for condition in deploy["conditions"]] == [
        "If tests pass"
    ]


@pytest.mark.parametrize(
    "text",
    [
        "Give a brief answer. Give a detailed answer.",
        "Do not avoid broad edits.",
        "Do not always give a brief answer.",
    ],
)
def test_ambiguous_or_conflicting_claims_are_not_frozen_or_filled_by_learning(text):
    result = resolve_meaning(
        {"text": text},
        learned={"meaning": {"response_detail": "brief", "edit_breadth": "broad"}},
    )
    target = "edit_breadth" if "edits" in text else "response_detail"
    assert result["axes"][target] == "unknown"
    assert target not in result["explicit_axes"]


def test_explicit_supersession_and_replacement_override_the_old_axis():
    for text in (
        "Give a brief answer. Correction: give a detailed answer.",
        "Previously I wanted a brief answer, now give a detailed answer.",
        "Give a detailed answer instead of a brief answer.",
    ):
        assert explicit_meaning({"text": text})["axes"]["response_detail"] == "detailed"


def test_read_only_is_unconditional_and_does_not_match_narrower_prohibitions():
    for text in ("Do not implement", "No code changes", "Research only"):
        result = explicit_meaning({"text": text})
        assert result["axes"]["edit_breadth"] == "none"
        with pytest.raises(ControllerError, match="read-only"):
            explicit_meaning({"text": text, "meaning": {"action_authority": "execute"}})
    for text in (
        "Do not implement broadly",
        "Do not change defaults",
        "If unsure, do not implement",
    ):
        assert explicit_meaning({"text": text})["axes"]["edit_breadth"] == "unknown"


def test_read_only_feature_name_does_not_override_request_to_repair_it():
    result = explicit_meaning({"text": "Fix the read-only toggle."})
    assert result["axes"]["action_authority"] == "execute"
    assert result["axes"]["edit_breadth"] == "unknown"


def test_structured_meaning_and_label_guards_remain_effective():
    with pytest.raises(ControllerError, match="negative"):
        explicit_meaning(
            {"text": "Do not change broadly", "meaning": {"edit_breadth": "broad"}}
        )
    for request in (
        {"text": "hello", "meaning": {"edit_breadth": "unbounded"}},
        {"text": "hello", "host_context": {"current_request": "hello", "labels": {}}},
    ):
        with pytest.raises(ControllerError):
            explicit_meaning(request)
    assert explicit_meaning({"text": "hello", "meaning": {"response_detail": "brief"}})[
        "explicit_axes"
    ] == {"response_detail": "brief"}


def test_constraints_are_separate_exact_sources_and_inputs_are_not_mutated():
    request = {"text": "Explain the source.", "constraints": ["Read-only."]}
    original = copy.deepcopy(request)
    result = explicit_meaning(request)
    assert request == original
    origin = result["axis_sources"]["edit_breadth"]
    assert origin["source"] == "constraints[0]"
    assert (
        request["constraints"][0][origin["span_start"] : origin["span_end"]]
        == origin["cue"]
    )
    assert result["axes"]["edit_breadth"] == "none"


def test_current_corrections_are_exact_transient_evidence_with_explicit_targets():
    text = "Correction: use narrow edits instead of broad edits."
    request = {"text": text}
    result = request_local_corrections(request)
    assert len(result) == 1
    correction = result[0]
    assert (
        correction["id"] == request_local_corrections(copy.deepcopy(request))[0]["id"]
    )
    assert correction["reviewed"] is False
    assert correction["applicability"] is True
    assert correction["text"] == text[correction["span_start"] : correction["span_end"]]
    assert correction["superseded_clauses"][0]["text"] == "broad edits"
    assert correction["superseded_clauses"][0]["id"] in correction["supersedes"]
    assert request == {"text": text}


def test_negative_and_conditional_corrections_survive_without_review_promotion():
    negative = request_local_corrections({"text": "Correction: do not repeat tests."})
    conditional = request_local_corrections(
        {"text": "Correction: if the audit passes, use narrow edits."}
    )
    assert len(negative) == len(conditional) == 1
    assert conditional[0]["applicability"] is None
    assert conditional[0]["conditions"][0]["text"] == "if the audit passes"
    assert negative[0]["reviewed"] is conditional[0]["reviewed"] is False


def test_background_quoted_and_historical_corrections_do_not_become_active():
    request = {
        "text": "Correction: change broadly.",
        "host_context": {
            "current_request": "Earlier I said correction: change broadly.\n"
            '"Correction: change broadly."'
        },
    }
    assert request_local_corrections(request) == []
    for clause in extract_clauses(request):
        assert (
            request["host_context"]["current_request"][
                clause["span_start"] : clause["span_end"]
            ]
            == clause["text"]
        )


def test_unsupported_wording_abstains_without_fabricated_understanding():
    result = explicit_meaning({"text": "Flurn the zebbles with the old familiar care."})
    assert all(state == "unknown" for state in result["axes"].values())
    assert result["explicit_axes"] == {}


def test_targeted_prohibition_permits_different_robust_fix_retaining_provenance():
    text = "Do not implement the naive fix. Instead, implement the robust fix."
    result = explicit_meaning({"text": text})
    assert result["axes"]["action_authority"] == "execute"
    assert result["explicit_axes"]["action_authority"] == "execute"
    assert result["authority_is_permission_grant"] is False

    # Check that the prohibition on the naive fix is retained in axis_constraints
    naive_constraints = [
        c
        for c in result["axis_constraints"]
        if c["axis"] == "action_authority" and c["target"] == "naive fix"
    ]
    assert naive_constraints
    first = naive_constraints[0]
    assert first["state"] == "execute"
    assert first["polarity"] == "negative"
    assert first["is_blanket"] is False
    assert first["raw_target"] == "the naive fix"
    assert text[first["span_start"] : first["span_end"]] == first["cue"]
    assert (
        text[first["target_span_start"] : first["target_span_end"]] == "the naive fix"
    )

    # Check origin of permitted execution
    origin = result["axis_sources"]["action_authority"]
    assert origin["target"] == "robust fix"
    assert origin["raw_target"] == "the robust fix"
    assert (
        text[origin["target_span_start"] : origin["target_span_end"]]
        == "the robust fix"
    )


@pytest.mark.parametrize(
    "prohibition_phrase,verb",
    [
        ("Do not remove data", "remove"),
        ("Do not delete data", "delete"),
    ],
)
def test_data_removal_restriction_permits_validation(prohibition_phrase, verb):
    text = f"{prohibition_phrase}. Instead, add validation."
    result = explicit_meaning({"text": text})
    assert result["axes"]["action_authority"] == "execute"
    assert result["explicit_axes"]["action_authority"] == "execute"

    # Negative constraint on data is retained
    data_constraints = [
        c
        for c in result["axis_constraints"]
        if c["axis"] == "action_authority" and c["target"] == "data"
    ]
    assert data_constraints
    assert data_constraints[0]["state"] == "execute"
    assert data_constraints[0]["polarity"] == "negative"
    assert data_constraints[0]["is_blanket"] is False
    assert (
        text[
            data_constraints[0]["target_span_start"] : data_constraints[0][
                "target_span_end"
            ]
        ]
        == "data"
    )

    # Positive authority on validation
    origin = result["axis_sources"]["action_authority"]
    assert origin["target"] == "validation"


def test_broad_change_restriction_retained_with_robust_fix():
    text = "Do not change broadly. Instead, implement the robust fix."
    result = explicit_meaning({"text": text})
    assert result["axes"]["action_authority"] == "execute"
    assert result["axes"]["edit_breadth"] == "unknown"
    assert any(
        c["axis"] == "edit_breadth" and c["state"] == "broad"
        for c in result["axis_constraints"]
    )


def test_blanket_implement_restriction_stays_inspection_only():
    text = "Do not implement anything. Instead, inspect the code."
    result = explicit_meaning({"text": text})
    assert result["axes"]["action_authority"] == "inspect"
    assert result["axes"]["edit_breadth"] == "none"
    assert any(
        c["axis"] == "action_authority"
        and c["state"] == "execute"
        and c.get("is_blanket")
        for c in result["axis_constraints"]
    )


@pytest.mark.parametrize(
    "text",
    [
        "Do not implement the fix. Instead, implement the fix.",
        "Do not implement the naive fix. Implement the naive fix.",
        "Do not remove data. Remove data.",
    ],
)
def test_same_target_contradiction_without_retraction_stays_unresolved(text):
    result = explicit_meaning({"text": text})
    assert result["axes"]["action_authority"] == "unknown"
    assert "action_authority" not in result["explicit_axes"]


def test_quoted_alternative_never_acquires_execution():
    text = 'Do not implement the naive fix. Instead, "implement the robust fix."'
    result = explicit_meaning({"text": text})
    assert result["axes"]["action_authority"] == "unknown"
    assert "action_authority" not in result["explicit_axes"]


@pytest.mark.parametrize(
    "text",
    [
        "Do not implement the naive fix. Later, implement the robust fix.",
        "Do not implement the naive fix. If approved later, implement the robust fix.",
        "Do not implement the naive fix. In the future, implement the robust fix.",
    ],
)
def test_deferred_or_conditional_alternative_cannot_acquire_present_execution(text):
    result = explicit_meaning({"text": text})
    assert result["axes"]["action_authority"] == "unknown"
    assert "action_authority" not in result["explicit_axes"]
    conditional = next(
        e
        for e in result["axis_evidence"]
        if e["axis"] == "action_authority" and e.get("target") == "robust fix"
    )
    assert conditional["applicability"] is None
    assert conditional["conditions"]


@pytest.mark.parametrize(
    "text",
    [
        "Do not remove data. Instead, remove production data.",
        "Do not remove production data. Instead, remove the production data now.",
        "Do not execute any commands. Instead, execute the cleanup command.",
        "Do not remove data. Instead, add validation and remove data.",
    ],
)
def test_semantic_target_conflicts_stay_unresolved(text):
    result = explicit_meaning({"text": text})
    assert result["axes"]["action_authority"] == "unknown"
    assert "action_authority" not in result["explicit_axes"]


def test_distinct_operation_on_same_object_permits_execution():
    text = "Do not remove the config file. Instead, update the config file."
    result = explicit_meaning({"text": text})
    assert result["axes"]["action_authority"] == "execute"
    assert result["explicit_axes"]["action_authority"] == "execute"
    removal_constraint = [
        c
        for c in result["axis_constraints"]
        if c["axis"] == "action_authority"
        and c.get("target") == "config file"
        and c.get("operation") == "remove"
    ]
    assert removal_constraint
    assert removal_constraint[0]["polarity"] == "negative"


@pytest.mark.parametrize(
    "text",
    [
        "Do not implement the naive fix. Instead, inspect the robust fix options.",
        "Do not implement the naive fix. Instead, inspect the delete options.",
    ],
)
def test_inspection_noun_in_target_does_not_become_execute_cue(text):
    result = explicit_meaning({"text": text})
    assert result["axes"]["action_authority"] == "inspect"
    assert result["explicit_axes"]["action_authority"] == "inspect"


def test_temporal_words_in_present_instructions_do_not_mark_them_deferred():
    insp_res = explicit_meaning(
        {"text": "Inspect the code for bugs that may cause crashes later."}
    )
    assert insp_res["axes"]["action_authority"] == "inspect"
    assert insp_res["axes"]["evidence_needs"] == "source"

    impl_res = explicit_meaning({"text": "Implement a reminder to retry later."})
    assert impl_res["axes"]["action_authority"] == "execute"

    clauses = extract_clauses({"text": "Do not implement the later stage."})
    assert len(clauses) == 1
    assert clauses[0]["applicability"] is True
