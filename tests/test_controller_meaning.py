"""Meaning axes preserve independent limits and the explicit authority boundary."""

from pathlib import Path

import pytest

from anisguard.controller.context_controller_meaning import (
    explicit_meaning,
    resolve_meaning,
)
from context_controller_contract import ControllerError, validate_request


def request(tmp_path: Path, text: str, **extra) -> dict:
    return {
        "schema_version": 1,
        "request_id": "meaning-test",
        "repo_scope": str(tmp_path),
        "text": text,
        "project_purpose": "Preserve conditional intent",
        "observations": [],
        "constraints": [],
        **extra,
    }


def test_deep_investigation_narrow_edit_and_brief_response_are_independent(tmp_path):
    state = explicit_meaning(
        request(
            tmp_path,
            "Implement now. Investigate thoroughly, change narrowly; give a brief answer.",
        )
    )
    assert state["axes"] == {
        "investigation_depth": "thorough",
        "edit_breadth": "narrow",
        "response_detail": "brief",
        "evidence_needs": "unknown",
        "action_authority": "execute",
    }
    assert state["authority_is_permission_grant"] is False


def test_surgical_does_not_reduce_investigation_or_grant_execution(tmp_path):
    state = explicit_meaning(request(tmp_path, "Keep it surgical."))
    assert state["axes"]["edit_breadth"] == "narrow"
    assert state["axes"]["investigation_depth"] == "unknown"
    assert state["axes"]["action_authority"] == "unknown"


def test_readonly_instruction_preserved_against_learned_and_saved_preferences(tmp_path):
    state = resolve_meaning(
        request(tmp_path, "Explain only. Investigate thoroughly."),
        preferences=[
            {
                "id": "old",
                "applicability": True,
                "meaning": {"edit_breadth": "broad", "action_authority": "execute"},
            }
        ],
        learned={
            "meaning": {"investigation_depth": "shallow", "action_authority": "execute"}
        },
    )
    assert state["axes"]["investigation_depth"] == "thorough"
    assert state["axes"]["edit_breadth"] == "none"
    assert state["axes"]["action_authority"] == "explain"


def test_conditional_unknown_is_not_an_applicable_preference(tmp_path):
    state = resolve_meaning(
        request(tmp_path, "Use my familiar approach."),
        preferences=[
            {
                "id": "conditional",
                "applicability": None,
                "meaning": {"edit_breadth": "broad"},
            }
        ],
    )
    assert state["axes"]["edit_breadth"] == "unknown"


def test_structured_meaning_and_task_are_validated_and_preserved(tmp_path):
    req = request(
        tmp_path,
        "Investigate the caller.",
        meaning={"investigation_depth": "thorough", "edit_breadth": "narrow"},
        task_id="task-1",
    )
    assert validate_request(req) == req
    assert explicit_meaning(req)["axes"]["investigation_depth"] == "thorough"
    with pytest.raises(ControllerError):
        validate_request({**req, "meaning": {"investigation_depth": "unlimited"}})
    with pytest.raises(ControllerError):
        explicit_meaning(
            {
                **req,
                "text": "Do not implement.",
                "meaning": {"action_authority": "execute"},
            }
        )


def test_structured_meaning_respects_targeted_prohibitions_and_permitted_alternatives(
    tmp_path,
):
    # Permitted alternative accepts matching structured execute authority
    permitted_req = request(
        tmp_path,
        "Do not implement the naive fix. Instead, implement the robust fix.",
        meaning={"action_authority": "execute"},
    )
    result = explicit_meaning(permitted_req)
    assert result["axes"]["action_authority"] == "execute"

    # Targeted prohibition without alternative rejects structured execute authority
    targeted_req = request(
        tmp_path,
        "Do not implement the naive fix.",
        meaning={"action_authority": "execute"},
    )
    with pytest.raises(ControllerError, match="negative instruction"):
        explicit_meaning(targeted_req)

    # Same-target contradiction rejects structured execute authority
    contradiction_req = request(
        tmp_path,
        "Do not implement the fix. Instead, implement the fix.",
        meaning={"action_authority": "execute"},
    )
    with pytest.raises(ControllerError, match="negative instruction"):
        explicit_meaning(contradiction_req)

    # Blanket negative instruction on broad edit rejects structured broad edit
    broad_req = request(
        tmp_path,
        "Do not change broadly. Instead, implement the robust fix.",
        meaning={"edit_breadth": "broad"},
    )
    with pytest.raises(ControllerError, match="negative instruction"):
        explicit_meaning(broad_req)


def test_structured_meaning_rejects_conflicting_targets_and_prohibitions_on_later_objects(
    tmp_path,
):
    # Distinct operation on same object accepts matching structured execute
    distinct_op_req = request(
        tmp_path,
        "Do not remove the config file. Instead, update the config file.",
        meaning={"action_authority": "execute"},
    )
    assert explicit_meaning(distinct_op_req)["axes"]["action_authority"] == "execute"

    # Conflicting subcategory target rejects structured execute
    overlap_req = request(
        tmp_path,
        "Do not remove data. Instead, remove production data.",
        meaning={"action_authority": "execute"},
    )
    with pytest.raises(ControllerError, match="negative instruction"):
        explicit_meaning(overlap_req)

    # Category quantifier prohibition rejects structured execute
    commands_req = request(
        tmp_path,
        "Do not execute any commands. Instead, execute the cleanup command.",
        meaning={"action_authority": "execute"},
    )
    with pytest.raises(ControllerError, match="negative instruction"):
        explicit_meaning(commands_req)

    # Current prohibition mentioning 'later' in object rejects structured execute
    later_obj_req = request(
        tmp_path,
        "Do not implement the later stage.",
        meaning={"action_authority": "execute"},
    )
    with pytest.raises(ControllerError, match="negative instruction"):
        explicit_meaning(later_obj_req)
