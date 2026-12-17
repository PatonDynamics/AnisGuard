"""Regression cases for an explicit canonical step, independent of prose/order."""

import json
from datetime import datetime, timedelta, timezone

import pytest

import working_set
from anisguard.platform import guided_journey
from scripts import generate_capability_docs as generator
from tests.programme_fixture import write_programme_fixture


def _plan(repo, *, binding="library-step", selected_status="in_progress"):
    summary = "Connect the source library to ordinary conversation retrieval."
    request = {
        "goal": {
            "summary": "Useful ordinary context",
            "success_condition": "Deliver the selected work.",
            "status": "active",
        },
        "next_actions": [
            {
                "id": "old-reload",
                "summary": "T708 reload then repeat the old status check.",
                "status": "pending",
            },
            {"id": "library-step", "summary": summary, "status": selected_status},
        ],
    }
    preview = working_set.preview_update(repo, request)
    working_set.apply_preview(repo, preview, preview["preview_id"])
    ledger = {
        "ledger_revision": "binding-regression",
        "completion_programme": {
            "status": "active",
            "current_task": "T708",
            "owner_next_action": summary,
            "current_next_action_id": binding,
        },
        "tasks": [
            {
                "id": "T708",
                "state": "in_progress",
                "title": "Useful context",
                "acceptance": "Real current evidence.",
                "execution": {"disposition": "next", "next_action": summary},
            }
        ],
    }
    (repo / "capability_ledger.json").write_text(json.dumps(ledger))
    return ledger


@pytest.mark.parametrize("reverse", [False, True])
def test_bound_action_beats_old_same_task_prose_and_list_order(tmp_path, reverse):
    _plan(tmp_path)
    if reverse:
        inspected = working_set.inspect_working_set(tmp_path)
        request = inspected["editable_request"]
        request["next_actions"].reverse()
        preview = working_set.preview_update(tmp_path, request)
        working_set.apply_preview(tmp_path, preview, preview["preview_id"])
    before = (tmp_path / ".agents/working/working-set-v1.json").read_bytes()
    view = working_set.inspect_working_set_orientation(tmp_path)
    assert view["active_next_action"]["id"] == "library-step"
    assert view["canonical_alignment"]["frontier_guidance_usable"] is True
    delivered = working_set.inspect_controller_task_context(tmp_path)
    assert delivered["status"] == "available"
    assert delivered["active_next_action"]["id"] == "library-step"
    assert (tmp_path / ".agents/working/working-set-v1.json").read_bytes() == before


@pytest.mark.parametrize(
    "defect", ["missing_id", "invalid_id", "task_text", "completed_task"]
)
def test_invalid_canonical_plan_never_falls_back_to_old_reload(tmp_path, defect):
    ledger = _plan(tmp_path)
    if defect == "missing_id":
        ledger["completion_programme"].pop("current_next_action_id")
    elif defect == "invalid_id":
        ledger["completion_programme"]["current_next_action_id"] = "../not-an-id"
    elif defect == "completed_task":
        ledger["tasks"][0]["state"] = "done"
    else:
        ledger["tasks"][0]["execution"]["next_action"] = "Contradictory task step"
    (tmp_path / "capability_ledger.json").write_text(json.dumps(ledger))
    view = working_set.inspect_working_set_orientation(tmp_path)
    assert view["active_next_action"] is None
    assert view["canonical_alignment"]["canonical_guidance_usable"] is False
    delivered = working_set.inspect_controller_task_context(tmp_path)
    assert delivered["status"] != "available"
    assert delivered.get("active_next_action") is None
    assert delivered["next_action_binding"]["state"] == "canonical_invalid"


@pytest.mark.parametrize(
    "defect",
    [
        "missing_row",
        "inactive_row",
        "old_text",
        "unrelated_done",
        "absent",
        "invalid",
        "duplicate",
        "expired",
        "paused",
        "completed",
    ],
)
def test_disposable_frontier_cannot_hide_or_override_valid_plan(
    tmp_path, monkeypatch, defect
):
    ledger = _plan(
        tmp_path, selected_status="done" if defect == "inactive_row" else "in_progress"
    )
    target = tmp_path / ".agents/working/working-set-v1.json"
    if defect in {"missing_row", "old_text", "unrelated_done", "paused", "completed"}:
        request = working_set.inspect_working_set(tmp_path)["editable_request"]
        if defect == "missing_row":
            request["next_actions"] = request["next_actions"][:1]
        elif defect == "old_text":
            request["next_actions"][1]["summary"] = "Superseded instructions"
        elif defect == "unrelated_done":
            request["next_actions"].append(
                {
                    "id": "old-gate",
                    "summary": "T707 old preserved gate",
                    "status": "pending",
                }
            )
            ledger["tasks"].append({"id": "T707", "state": "done"})
            (tmp_path / "capability_ledger.json").write_text(json.dumps(ledger))
        else:
            request["status"] = defect
        preview = working_set.preview_update(tmp_path, request)
        working_set.apply_preview(tmp_path, preview, preview["preview_id"])
    elif defect == "absent":
        target.unlink()
    elif defect == "invalid":
        target.write_text("not json")
    elif defect == "duplicate":
        document = json.loads(target.read_text())
        document["next_actions"].append(dict(document["next_actions"][1]))
        document["item_count"] += 1
        target.write_text(json.dumps(document))
    elif defect == "expired":
        future = datetime.now(timezone.utc) + timedelta(days=8)
        clock = working_set._utc_now
        monkeypatch.setattr(
            working_set,
            "_utc_now",
            lambda now=None: clock(future if now is None else now),
        )
    before = target.read_bytes() if target.exists() else None
    view = working_set.inspect_working_set_orientation(tmp_path)
    assert view["active_next_action"]["id"] == "library-step"
    assert (
        view["active_next_action"]["summary"]
        == ledger["tasks"][0]["execution"]["next_action"]
    )
    assert view["active_next_action"]["source"]["path"] == "capability_ledger.json"
    assert view["canonical_alignment"]["canonical_guidance_usable"] is True
    if defect == "unrelated_done":
        assert view["canonical_alignment"]["frontier_guidance_usable"] is False
    delivered = working_set.inspect_controller_task_context(tmp_path)
    assert delivered["status"] == "available"
    assert delivered["action_origin"] == "canonical_ledger"
    assert delivered["active_next_action"]["id"] == "library-step"
    assert working_set.controller_task_context_current(tmp_path, delivered)
    assert (target.read_bytes() if target.exists() else None) == before


def test_standalone_frontier_without_ledger_keeps_existing_behavior(tmp_path):
    _plan(tmp_path)
    (tmp_path / "capability_ledger.json").unlink()
    view = working_set.inspect_working_set_orientation(tmp_path)
    assert view["active_next_action"]["id"] == "old-reload"
    assert (
        view["canonical_alignment"]["alignment_basis"]
        == "task_reference_consistency_only"
    )


def test_real_programme_validator_and_api_reject_two_different_next_actions(tmp_path):
    ledger = write_programme_fixture(tmp_path)
    programme = ledger["completion_programme"]
    programme["current_next_action_id"] = "library-step"
    task = next(
        row for row in ledger["tasks"] if row["id"] == programme["current_task"]
    )
    task["execution"]["next_action"] = "Contradictory next action"
    with pytest.raises(ValueError, match="next.action"):
        generator.validate_completion_programme(
            ledger, {row["id"] for row in ledger["tasks"]}
        )
    (tmp_path / "capability_ledger.json").write_text(json.dumps(ledger))
    with pytest.raises(ValueError, match="next.action"):
        guided_journey.build_programme(tmp_path)


def test_invalid_ledger_cannot_promote_an_old_frontier_action(tmp_path):
    _plan(tmp_path)
    (tmp_path / "capability_ledger.json").write_text("invalid json")
    view = working_set.inspect_working_set_orientation(tmp_path)
    assert view["active_next_action"] is None
    delivered = working_set.inspect_controller_task_context(tmp_path)
    assert delivered["status"] == "unavailable"
    assert delivered["reason"] == "canonical_plan_invalid"


def test_real_programme_shape_keeps_canonical_action_inside_orientation_budget(
    tmp_path,
):
    ledger = write_programme_fixture(tmp_path)
    programme = ledger["completion_programme"]
    preview = working_set.preview_update(
        tmp_path,
        {
            "goal": {
                "summary": "Old temporary goal",
                "success_condition": "Not current authority",
                "status": "active",
            },
            "next_actions": [
                {
                    "id": "older-t708",
                    "summary": "T708 reload old check",
                    "status": "pending",
                }
            ],
        },
    )
    working_set.apply_preview(tmp_path, preview, preview["preview_id"])
    (tmp_path / "capability_ledger.json").write_text(json.dumps(ledger))
    view = working_set.inspect_working_set_orientation(tmp_path)
    assert view["active_next_action"]["id"] == programme["current_next_action_id"]
    assert view["active_next_action"]["summary"] == programme["owner_next_action"]
    assert view["goal"]["summary"] != "Old temporary goal"
    assert view["response_bytes"] <= working_set.ORIENTATION_MAX_BYTES


@pytest.mark.parametrize(
    "malformed",
    [
        {},
        {"tasks": []},
        {"completion_programme": None},
        {"completion_programme": {}},
        {"completion_programme": {"current_task": "T999"}, "tasks": []},
    ],
)
def test_present_malformed_plan_cannot_fall_back_to_frontier(tmp_path, malformed):
    _plan(tmp_path)
    (tmp_path / "capability_ledger.json").write_text(json.dumps(malformed))
    view = working_set.inspect_working_set_orientation(tmp_path)
    assert view["active_next_action"] is None
    assert view["canonical_alignment"]["canonical_guidance_usable"] is False
    assert (
        working_set.inspect_controller_task_context(tmp_path)["status"] == "unavailable"
    )


def test_two_next_dispositions_are_rejected_by_all_consumers(tmp_path):
    ledger = write_programme_fixture(tmp_path)
    task = next(
        row
        for row in ledger["tasks"]
        if row["state"] != "done"
        and row["id"] != ledger["completion_programme"]["current_task"]
    )
    task["execution"]["disposition"] = "next"
    with pytest.raises(ValueError, match="exactly the current task"):
        generator.validate_completion_programme(
            ledger, {row["id"] for row in ledger["tasks"]}
        )
    (tmp_path / "capability_ledger.json").write_text(json.dumps(ledger))
    with pytest.raises(ValueError, match="exactly the current task"):
        guided_journey.build_programme(tmp_path)
    assert (
        working_set.inspect_controller_task_context(tmp_path)["status"] == "unavailable"
    )


def test_controller_keeps_canonical_action_and_goal_provenance(tmp_path):
    ledger = _plan(tmp_path)
    ledger["completion_programme"]["owner_outcome"] = (
        "A useful personal context engine."
    )
    (tmp_path / "capability_ledger.json").write_text(json.dumps(ledger))
    view = working_set.inspect_working_set_orientation(tmp_path)
    delivered = working_set.inspect_controller_task_context(tmp_path)
    assert (
        delivered["active_next_action"]["source"]
        == view["active_next_action"]["source"]
    )
    assert delivered["goal"]["source"] == view["goal"]["source"]
    assert (
        delivered["goal"]["source"]["json_pointer"]
        == "/completion_programme/owner_outcome"
    )
    assert delivered["goal"]["summary_truncated"] is False
    delivered["repo_scope"] = "/different/repository"
    assert not working_set.controller_task_context_current(tmp_path, delivered)


@pytest.mark.parametrize("status", [None, "paused", "done"])
def test_inactive_canonical_programme_cannot_supply_current_action(tmp_path, status):
    ledger = write_programme_fixture(tmp_path)
    if status is None:
        ledger["completion_programme"].pop("status")
    else:
        ledger["completion_programme"]["status"] = status
    (tmp_path / "capability_ledger.json").write_text(json.dumps(ledger))
    view = working_set.inspect_working_set_orientation(tmp_path)
    assert view["active_next_action"] is None
    assert (
        working_set.inspect_controller_task_context(tmp_path)["status"] == "unavailable"
    )
    with pytest.raises(ValueError, match="active programme"):
        guided_journey.build_programme(tmp_path)


@pytest.mark.parametrize("state", ["in_progress", "done"])
def test_legacy_task_only_plan_needs_no_execution_but_task_must_be_unfinished(
    tmp_path, state
):
    ledger = _plan(tmp_path)
    ledger["completion_programme"] = {"current_task": "T708"}
    ledger["tasks"][0].pop("execution")
    ledger["tasks"][0]["state"] = state
    (tmp_path / "capability_ledger.json").write_text(json.dumps(ledger))
    view = working_set.inspect_working_set_orientation(tmp_path)
    if state == "done":
        assert view["active_next_action"] is None
        assert view["canonical_alignment"]["canonical_guidance_usable"] is False
    else:
        assert view["active_next_action"]["id"] == "old-reload"
        assert (
            view["canonical_alignment"]["alignment_basis"]
            == "task_reference_consistency_only"
        )


def test_present_nonfile_canonical_ledger_cannot_promote_frontier(tmp_path):
    _plan(tmp_path)
    path = tmp_path / "capability_ledger.json"
    path.unlink()
    path.mkdir()
    view = working_set.inspect_working_set_orientation(tmp_path)
    assert view["active_next_action"] is None
    assert view["canonical_alignment"]["canonical_guidance_usable"] is False
