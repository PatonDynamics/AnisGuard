"""CPU-only cooperative coordinator transfers, with legacy boards preserved."""

from __future__ import annotations

import copy
import json
from datetime import timedelta

import pytest

import liaison
from tests.test_liaison import NOW, board, request, start, submit, target, update


def coordinated(repo):
    return start(
        repo, actor="planner", client="peerworkstation", coordinator_contract=1
    )


def transfer_request(**overrides):
    fields = {
        "actor": "planner",
        "client": "peerworkstation",
        "coordinator_generation": 1,
        "next_actor": "reviewer",
        "next_client": "antigravity",
        "handoff_summary": (
            "Continue the same goal; inspect pending tasks and approvals."
        ),
    }
    fields.update(overrides)
    return request("transfer_coordinator", **fields)


def transfer(repo, **overrides):
    preview = liaison.preview_update(repo, transfer_request(**overrides), now=NOW)
    return liaison.apply_preview(repo, preview, preview["preview_id"], now=NOW)


def state(repo):
    return json.loads(target(repo).read_bytes())


def test_opt_in_is_previewed_and_visible_without_changing_origin(tmp_path):
    coordinated(tmp_path)
    before = target(tmp_path).read_bytes()
    preview = liaison.preview_update(tmp_path, transfer_request(), now=NOW)
    assert target(tmp_path).read_bytes() == before
    liaison.apply_preview(tmp_path, preview, preview["preview_id"], now=NOW)
    session = board(tmp_path)["sessions"][0]
    assert (session["actor"], session["client"]) == ("planner", "peerworkstation")
    assert session["coordinator"] == {
        "schema_version": 1,
        "actor": "reviewer",
        "client": "antigravity",
        "generation": 2,
        "handoff_summary": transfer_request()["handoff_summary"],
    }
    assert board(tmp_path)["actor_identity"] == "caller_attested_not_authenticated"
    assert (
        session["expires_at"] == json.loads(before)["sessions"]["run-one"]["expires_at"]
    )


@pytest.mark.parametrize("operation", ["submit_task", "renew_session", "close_session"])
@pytest.mark.parametrize("generation", [None, 1, 2])
def test_old_coordinator_cannot_mutate_control_plane(tmp_path, operation, generation):
    coordinated(tmp_path)
    transfer(tmp_path)
    fields = {"actor": "planner", "client": "peerworkstation"}
    if generation is not None:
        fields["coordinator_generation"] = generation
    before = target(tmp_path).read_bytes()
    with pytest.raises(liaison.LiaisonError, match="coordinator and generation"):
        if operation == "submit_task":
            submit(tmp_path, **fields)
        else:
            update(tmp_path, operation, **fields)
    assert target(tmp_path).read_bytes() == before


def test_new_coordinator_requires_current_generation_and_can_transfer_again(tmp_path):
    coordinated(tmp_path)
    transfer(tmp_path)
    with pytest.raises(liaison.LiaisonError, match="coordinator and generation"):
        submit(
            tmp_path, actor="reviewer", client="antigravity", coordinator_generation=1
        )
    submit(tmp_path, actor="reviewer", client="antigravity", coordinator_generation=2)
    update(
        tmp_path,
        "renew_session",
        actor="reviewer",
        client="antigravity",
        coordinator_generation=2,
        ttl_seconds=180,
    )
    transfer(
        tmp_path,
        actor="reviewer",
        client="antigravity",
        coordinator_generation=2,
        next_actor="coder",
        next_client="codex",
    )
    update(
        tmp_path,
        "close_session",
        actor="coder",
        client="codex",
        coordinator_generation=3,
    )
    assert board(tmp_path)["sessions"][0]["effective_status"] == "closed"


def test_transfer_preserves_inflight_claim_and_reporting(tmp_path):
    coordinated(tmp_path)
    submit(
        tmp_path, actor="planner", client="peerworkstation", coordinator_generation=1
    )
    update(tmp_path, "claim_task", task_id="task-a", actor="worker", client="codex")
    before = copy.deepcopy(state(tmp_path))
    transfer(tmp_path)
    after = state(tmp_path)
    assert after["tasks"] == before["tasks"]
    assert after["evidence"] == before["evidence"]
    assert after["sessions"]["run-one"]["goal"] == before["sessions"]["run-one"]["goal"]
    update(
        tmp_path,
        "report_done",
        task_id="task-a",
        actor="worker",
        client="codex",
        summary="Original job completed",
        evidence_ids=[],
    )
    assert state(tmp_path)["tasks"]["task-a"]["status"] == "reported_done"


def test_competing_transfer_preview_refuses_after_first_commit(tmp_path):
    coordinated(tmp_path)
    first = liaison.preview_update(tmp_path, transfer_request(), now=NOW)
    other = liaison.preview_update(
        tmp_path, transfer_request(next_actor="coder", next_client="codex"), now=NOW
    )
    liaison.apply_preview(tmp_path, first, first["preview_id"], now=NOW)
    before = target(tmp_path).read_bytes()
    with pytest.raises(liaison.LiaisonError):
        liaison.apply_preview(tmp_path, other, other["preview_id"], now=NOW)
    assert target(tmp_path).read_bytes() == before


def test_transfer_is_recoverable_with_existing_receipt(tmp_path):
    coordinated(tmp_path)
    before = target(tmp_path).read_bytes()
    result = transfer(tmp_path)
    liaison.reverse(tmp_path, result["receipt_id"], now=NOW)
    assert target(tmp_path).read_bytes() == before


@pytest.mark.parametrize("generation", [True, 0, -1, "1", 1000001])
def test_invalid_generations_refused(tmp_path, generation):
    coordinated(tmp_path)
    with pytest.raises(liaison.LiaisonError):
        transfer(tmp_path, coordinator_generation=generation)


def test_expired_session_cannot_transfer_and_self_transfer_is_refused(tmp_path):
    coordinated(tmp_path)
    with pytest.raises(liaison.LiaisonError, match="different participant"):
        transfer(tmp_path, next_actor="planner", next_client="peerworkstation")
    with pytest.raises(liaison.LiaisonError, match="expired"):
        liaison.preview_update(
            tmp_path, transfer_request(), now=NOW + timedelta(days=1)
        )


def test_legacy_state_remains_legacy_and_contract_opt_in_is_strict(tmp_path):
    start(tmp_path)
    assert "coordinator" not in state(tmp_path)["sessions"]["run-one"]
    submit(tmp_path, actor="other", client="antigravity")
    with pytest.raises(liaison.LiaisonError, match="no coordinator contract"):
        transfer(tmp_path, actor="lead", client="codex")
    with pytest.raises(liaison.LiaisonError, match="no coordinator contract"):
        update(tmp_path, "close_session", coordinator_generation=1)
    update(tmp_path, "close_session")
    with pytest.raises(liaison.LiaisonError):
        start(tmp_path, session_id="another", coordinator_contract=True)


def test_contract_advertises_boundaries_and_no_model_binding(tmp_path):
    contract = board(tmp_path, include_contract=True)["operation_contract"]
    assert "transfer_coordinator" in contract["operation_fields"]
    assert "no authentication" in contract["coordinator_contract"]["limits"]
    assert "model" not in contract["operation_fields"]["transfer_coordinator"]
