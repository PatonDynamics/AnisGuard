"""Focused tests for the T301/T305 auxiliary working-frontier contract."""

from __future__ import annotations

import hashlib
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

import working_set

NOW = datetime(2026, 8, 31, 8, 0, tzinfo=timezone.utc)


def _request(**overrides):
    request = {
        "owner": "repository owner",
        "ttl_seconds": 7200,
        "goal": {
            "summary": "Implement the bounded working-state transaction.",
            "success_condition": "Preview, apply, inspect, clear, and reverse verify.",
            "status": "active",
        },
        "questions": [
            {
                "summary": "Does the target remain repository-scoped?",
                "status": "open",
            }
        ],
        "hypotheses": [
            {
                "summary": "An exact preview acknowledgement prevents stale apply.",
                "status": "active",
                "falsifiers": ["A changed target still applies"],
            }
        ],
        "evidence_pointers": [
            {
                "summary": "Canonical task acceptance",
                "status": "supports",
                "reference": "capability_ledger.json:T301",
            }
        ],
        "gaps": [
            {
                "summary": "Fresh-client behavior remains untested.",
                "status": "open",
                "evidence_requirements": ["Fresh client observation"],
            }
        ],
        "contradictions": [
            {
                "summary": "A legacy document calls working state memory.",
                "status": "open",
                "evidence_ids": ["evidence_pointer-a"],
            }
        ],
        "pending_decisions": [
            {
                "summary": "Choose the later UI transaction surface.",
                "status": "pending",
                "options": ["Python HTTP", "PowerShell parity"],
            }
        ],
        "tried_approaches": [
            {
                "summary": "Persist the frontier inside durable memory.",
                "status": "failed",
                "failure_cause": "It would create a fourth memory tier.",
            }
        ],
        "next_actions": [
            {
                "summary": "Run focused recovery tests.",
                "status": "pending",
                "dependencies": ["schema-generated"],
                "retry_count": 0,
                "stop_condition": "All preservation checks pass.",
            }
        ],
    }
    request.update(overrides)
    return request


def _target(repo: Path) -> Path:
    return repo / ".agents" / "working" / "working-set-v1.json"


def _hash(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def test_preview_is_scoped_typed_and_side_effect_free(tmp_path):
    preview = working_set.preview_update(tmp_path, _request(), now=NOW)
    document = preview["working_set"]

    assert preview["repository_state_written"] is False
    assert preview["side_effects"] == "none_preview_only"
    assert preview["target"] == str(_target(tmp_path))
    assert preview["expected_pre_hash"] is None
    assert not (tmp_path / ".agents").exists()
    assert document["repo_scope"] == str(tmp_path.resolve())
    assert document["lifecycle"] == "auxiliary_working_set"
    assert document["is_memory_tier"] is False
    assert document["ttl_seconds"] == 7200
    assert document["item_count"] == 8
    assert document["expires_at"] == "2026-08-31T10:00:00Z"
    assert document["recovery"]["previous_state_hash"] is None
    for section in working_set.load_working_set_contract()["sections"]:
        assert len(document[section]) == 1
        assert document[section][0]["source"]["kind"] == "owner"


def test_apply_requires_exact_preview_ack_and_writes_ready_receipt(tmp_path):
    preview = working_set.preview_update(tmp_path, _request(), now=NOW)
    with pytest.raises(working_set.WorkingSetError, match="exact preview ID"):
        working_set.apply_preview(tmp_path, preview, "preview-wrong")

    result = working_set.apply_preview(tmp_path, preview, preview["preview_id"])
    target = _target(tmp_path)
    receipt = (
        tmp_path / ".agents" / "working" / "receipts" / f"{result['receipt_id']}.json"
    )

    assert result["changed"] is True
    assert target.is_file()
    assert _hash(target) == preview["post_hash"]
    receipt_payload = json.loads(receipt.read_text(encoding="utf-8"))
    assert receipt_payload["status"] == "ready"
    assert receipt_payload["pre_hash"] is None
    assert receipt_payload["post_hash"] == preview["post_hash"]
    assert not (tmp_path / ".agents" / "working" / "transaction.lock").exists()


def test_inspect_reports_expiry_without_mutating_state(tmp_path):
    preview = working_set.preview_update(tmp_path, _request(), now=NOW)
    working_set.apply_preview(tmp_path, preview, preview["preview_id"])
    target = _target(tmp_path)
    before = _hash(target)

    status = working_set.inspect_working_set(
        tmp_path, now=NOW + timedelta(seconds=7201)
    )

    assert status["state"] == "expired"
    assert status["effective_expired"] is True
    assert status["automatic_transition_performed"] is False
    assert status["is_memory_tier"] is False
    assert _hash(target) == before


def test_inspect_returns_only_the_safe_editable_request_projection(tmp_path):
    preview = working_set.preview_update(tmp_path, _request(), now=NOW)
    working_set.apply_preview(tmp_path, preview, preview["preview_id"])

    inspected = working_set.inspect_working_set(tmp_path, now=NOW)
    editable = inspected["editable_request"]

    assert editable["working_set_id"] == inspected["working_set"]["working_set_id"]
    assert "repo_scope" not in editable
    assert "recovery" not in editable
    assert "updated_at" not in editable["questions"][0]
    edit_preview = working_set.preview_update(
        tmp_path,
        {**editable, "status": "paused"},
        now=NOW + timedelta(minutes=5),
    )
    assert edit_preview["working_set"]["status"] == "paused"
    assert edit_preview["expected_pre_hash"] == inspected["state_hash"]


def test_inspect_refuses_active_guidance_for_a_task_the_ledger_marks_done(tmp_path):
    request = _request()
    request["next_actions"][0].update(
        id="next-action-t704-reviewable-commits",
        summary="Finish T704 reviewable commits.",
    )
    preview = working_set.preview_update(tmp_path, request, now=NOW)
    working_set.apply_preview(tmp_path, preview, preview["preview_id"])
    ledger = {
        "ledger_revision": "test.t705",
        "completion_programme": {"current_task": "T705"},
        "tasks": [
            {"id": "T704", "state": "done"},
            {"id": "T705", "state": "todo"},
        ],
    }
    (tmp_path / "capability_ledger.json").write_text(json.dumps(ledger))
    before = _hash(_target(tmp_path))

    inspected = working_set.inspect_working_set(tmp_path, now=NOW)

    assert inspected["state"] == "contradictory_stale"
    assert inspected["canonical_alignment"] == {
        "state": "contradictory_stale",
        "checked_against": "capability_ledger.json",
        "alignment_basis": "task_reference_consistency_only",
        "semantic_alignment": "not_evaluated",
        "ledger_revision": "test.t705",
        "current_task": "T705",
        "frontier_task_references": ["T704"],
        "conflicting_completed_tasks": ["T704"],
        "frontier_guidance_usable": False,
        "reason": (
            "Active frontier guidance references task(s) the canonical ledger "
            "marks done: T704."
        ),
    }
    assert _hash(_target(tmp_path)) == before


def test_orientation_joins_canonical_acceptance_to_hash_bound_frontier_action(
    tmp_path, capsys
):
    preview = working_set.preview_update(tmp_path, _request(), now=NOW)
    working_set.apply_preview(tmp_path, preview, preview["preview_id"])
    ledger = {
        "ledger_revision": "test.t705",
        "completion_programme": {"current_task": "T705"},
        "tasks": [
            {
                "id": "T705",
                "title": "Keep the active task visible.",
                "state": "in_progress",
                "acceptance": "Trace the current task acceptance without editing its ledger.",
            }
        ],
    }
    ledger_path = tmp_path / "capability_ledger.json"
    ledger_path.write_text(json.dumps(ledger), encoding="utf-8")
    ledger_before = ledger_path.read_bytes()
    frontier_before = _target(tmp_path).read_bytes()

    inspected = working_set.inspect_working_set(
        tmp_path, now=NOW, include_orientation=True
    )
    orientation_view = working_set.inspect_working_set_orientation(tmp_path, now=NOW)

    orientation = inspected["orientation"]
    action = inspected["working_set"]["next_actions"][0]
    assert orientation["schema_version"] == 1
    assert orientation["status"] == "ready"
    assert orientation["semantic_alignment"] == "not_evaluated"
    assert orientation["goal_pointer"] == "goal"
    assert orientation["current_task"]["task_id"] == "T705"
    assert orientation["current_task"]["title"] == "Keep the active task visible."
    assert orientation["current_task"]["task_state"] == "in_progress"
    assert orientation["current_task"]["acceptance"] == ledger["tasks"][0]["acceptance"]
    assert orientation["current_task"]["source"] == {
        "path": "capability_ledger.json",
        "json_pointer": "/tasks/0",
        "sha256": _hash(ledger_path),
    }
    assert orientation["active_next_action"] == {
        "id": action["id"],
        "status": action["status"],
        "section_pointer": "sections.next_actions",
        "source": action["source"],
    }
    assert orientation_view["schema_version"] == 1
    assert orientation_view["view"] == "anisguard_current_orientation"
    assert orientation_view["status"] == "ready"
    assert orientation_view["current_task"] == orientation["current_task"]
    assert orientation_view["goal"] == inspected["working_set"]["goal"]
    assert orientation_view["active_next_action"]["id"] == action["id"]
    assert orientation_view["active_next_action"]["summary"] == action["summary"]
    assert orientation_view["active_next_action"]["source"] == action["source"]
    assert orientation_view["frontier_inventory"]["included_count"] == 1
    assert (
        orientation_view["frontier_inventory"]["included_count"]
        + sum(orientation_view["frontier_inventory"]["omitted_counts"].values())
        == inspected["working_set"]["item_count"]
    )
    assert orientation_view["response_bytes"] <= working_set.ORIENTATION_MAX_BYTES
    assert orientation_view["full_inspection"]["command"] == [
        "python3",
        "working_set.py",
        "inspect",
        "--repo",
        str(tmp_path.resolve()),
        "--expected-hash",
        inspected["state_hash"],
    ]

    assert working_set.main(["orientation", "--repo", str(tmp_path)]) == 0
    cli_output = capsys.readouterr().out
    cli_view = json.loads(cli_output)
    assert cli_view["response_bytes"] == len(cli_output.encode("utf-8"))
    assert cli_view["response_bytes"] <= working_set.ORIENTATION_MAX_BYTES
    assert cli_view["active_next_action"]["id"] == action["id"]
    assert _target(tmp_path).read_bytes() == frontier_before
    assert ledger_path.read_bytes() == ledger_before


@pytest.mark.parametrize("old_status", ["blocked", "pending", "in_progress"])
@pytest.mark.parametrize("task_field", ["id", "summary", "details"])
def test_orientation_selects_canonical_task_instead_of_first_preserved_action(
    tmp_path, old_status, task_field
):
    request = _request()
    request["next_actions"] = [
        {
            "id": "next-t707-old",
            "summary": "T707 owner acceptance remains open.",
            "status": old_status,
        },
        {
            "id": "next-t708-live",
            "summary": "T708 fix useful current-task delivery.",
            "status": "in_progress",
        },
    ]
    if task_field != "id":
        for index, item in enumerate(request["next_actions"]):
            item["id"] = f"generic-action-{index}"
            if task_field == "details":
                item["details"] = item["summary"]
                item["summary"] = "Preserved action with an explicit task in details."
    preview = working_set.preview_update(tmp_path, request, now=NOW)
    working_set.apply_preview(tmp_path, preview, preview["preview_id"])
    ledger = {
        "completion_programme": {"current_task": "T708"},
        "tasks": [
            {
                "id": "T708",
                "state": "in_progress",
                "title": "Context delivery",
                "acceptance": "Use actual canonical context.",
            }
        ],
    }
    (tmp_path / "capability_ledger.json").write_text(json.dumps(ledger))
    before = _target(tmp_path).read_bytes()
    view = working_set.inspect_working_set_orientation(tmp_path, now=NOW)
    assert view["active_next_action"]["id"] == request["next_actions"][1]["id"]
    assert view["current_task"]["task_id"] == "T708"
    assert view["canonical_alignment"]["semantic_alignment"] == "not_evaluated"
    assert _target(tmp_path).read_bytes() == before


@pytest.mark.parametrize(
    "summary", ["T707 old task only.", "T707 and T708 need reconciliation."]
)
def test_orientation_abstains_when_action_does_not_identify_one_current_task(
    tmp_path, summary
):
    request = _request(
        next_actions=[{"id": "generic-action", "status": "pending", "summary": summary}]
    )
    preview = working_set.preview_update(tmp_path, request, now=NOW)
    working_set.apply_preview(tmp_path, preview, preview["preview_id"])
    (tmp_path / "capability_ledger.json").write_text(
        json.dumps(
            {
                "completion_programme": {"current_task": "T708"},
                "tasks": [
                    {
                        "id": "T708",
                        "state": "in_progress",
                        "title": "Context delivery",
                        "acceptance": "Use canonical context.",
                    }
                ],
            }
        )
    )
    view = working_set.inspect_working_set_orientation(tmp_path, now=NOW)
    assert view["active_next_action"] is None
    assert view["status"] == "incomplete"


@pytest.mark.parametrize(
    "state", ["expired", "paused", "completed", "recovery_required"]
)
def test_controller_task_context_refuses_nonactive_frontier(
    tmp_path, monkeypatch, state
):
    request = _request()
    if state in {"paused", "completed"}:
        request["status"] = state
    preview = working_set.preview_update(tmp_path, request, now=NOW)
    working_set.apply_preview(tmp_path, preview, preview["preview_id"])
    if state == "recovery_required":
        lock = tmp_path / working_set.load_working_set_contract()["lock_relative_path"]
        lock.write_text("Interrupted transaction")
    when = NOW + timedelta(hours=3) if state == "expired" else NOW
    clock = working_set._utc_now
    monkeypatch.setattr(
        working_set, "_utc_now", lambda now=None: clock(when if now is None else now)
    )
    result = working_set.inspect_controller_task_context(tmp_path)
    assert result == {
        "status": "unavailable",
        "reason": "frontier_not_active",
        "frontier_state": state,
    }
    assert "active_next_action" not in result


def test_expire_is_explicit_receipted_and_reversible(tmp_path):
    update = working_set.preview_update(tmp_path, _request(), now=NOW)
    working_set.apply_preview(tmp_path, update, update["preview_id"])
    target = _target(tmp_path)
    original = target.read_bytes()

    preview = working_set.preview_expire(tmp_path, now=NOW + timedelta(minutes=30))

    assert preview["action"] == "expire"
    assert preview["repository_state_written"] is False
    assert target.read_bytes() == original
    with pytest.raises(working_set.WorkingSetError, match="exact preview ID"):
        working_set.apply_preview(tmp_path, preview, "preview-wrong")
    applied = working_set.apply_preview(tmp_path, preview, preview["preview_id"])
    inspected = working_set.inspect_working_set(
        tmp_path, now=NOW + timedelta(minutes=30)
    )

    assert applied["changed"] is True
    assert inspected["state"] == "expired"
    assert inspected["stored_status"] == "active"
    assert inspected["automatic_transition_performed"] is False
    assert inspected["working_set"]["recovery"]["last_operation"] == ("apply_expire")
    reversed_expiry = working_set.reverse(tmp_path, applied["receipt_id"])
    assert reversed_expiry["post_hash"] == hashlib.sha256(original).hexdigest()
    assert target.read_bytes() == original


def test_expire_refuses_drift_after_preview(tmp_path):
    update = working_set.preview_update(tmp_path, _request(), now=NOW)
    working_set.apply_preview(tmp_path, update, update["preview_id"])
    preview = working_set.preview_expire(tmp_path, now=NOW + timedelta(minutes=30))
    _target(tmp_path).write_text("owner drift\n", encoding="utf-8")

    with pytest.raises(working_set.WorkingSetError, match="drifted after preview"):
        working_set.apply_preview(tmp_path, preview, preview["preview_id"])


def test_checkpoint_proposal_binds_scope_hash_and_native_schema_without_writing(
    tmp_path,
):
    memory = tmp_path / ".agents" / "memory"
    memory.mkdir(parents=True)
    episodic = memory / "episodic_memory.md"
    episodic.write_text("preserve durable memory\n", encoding="utf-8")
    update = working_set.preview_update(tmp_path, _request(), now=NOW)
    working_set.apply_preview(tmp_path, update, update["preview_id"])
    before = _hash(episodic)

    proposal = working_set.propose_memory_checkpoint(
        tmp_path, {"kind": "handoff", "confidence": "verified"}, now=NOW
    )

    assert proposal["side_effects"] == "none_proposal_only"
    assert proposal["repository_state_written"] is False
    assert proposal["source"]["state_hash"] == _hash(_target(tmp_path))
    assert proposal["source"]["working_set_id"].startswith("work-")
    assert proposal["source"]["is_memory_tier"] is False
    assert proposal["native_call"]["tool"] == "record_memory_checkpoint"
    arguments = proposal["native_call"]["arguments"]
    assert arguments["repo_scope"] == str(tmp_path.resolve())
    assert arguments["kind"] == "handoff"
    assert set(arguments) == {
        "repo_scope",
        "kind",
        "summary",
        "evidence",
        "confidence",
        "next_step",
    }
    assert proposal["boundaries"]["owner_review_required"] is True
    assert proposal["boundaries"]["automatic_promotion"] is False
    assert proposal["boundaries"]["host_invocation"] == "instruction_guided"
    assert _hash(episodic) == before


def test_update_refuses_drift_after_preview(tmp_path):
    initial = working_set.preview_update(tmp_path, _request(), now=NOW)
    working_set.apply_preview(tmp_path, initial, initial["preview_id"])
    update = working_set.preview_update(
        tmp_path,
        _request(status="paused"),
        now=NOW + timedelta(minutes=5),
    )
    target = _target(tmp_path)
    target.write_text(target.read_text(encoding="utf-8") + "\n", encoding="utf-8")

    with pytest.raises(working_set.WorkingSetError, match="drifted after preview"):
        working_set.apply_preview(tmp_path, update, update["preview_id"])


def test_clear_requires_preview_ack_and_confirmation_then_is_reversible(tmp_path):
    update = working_set.preview_update(tmp_path, _request(), now=NOW)
    applied = working_set.apply_preview(tmp_path, update, update["preview_id"])
    original_hash = _hash(_target(tmp_path))
    clear = working_set.preview_clear(tmp_path)

    with pytest.raises(working_set.WorkingSetError, match="confirmation phrase"):
        working_set.apply_preview(tmp_path, clear, clear["preview_id"])
    cleared = working_set.apply_preview(
        tmp_path,
        clear,
        clear["preview_id"],
        clear_confirmation="CLEAR AUXILIARY WORKING SET",
    )

    assert cleared["changed"] is True
    assert not _target(tmp_path).exists()
    reversed_clear = working_set.reverse(tmp_path, cleared["receipt_id"])
    assert reversed_clear["post_hash"] == original_hash
    assert _hash(_target(tmp_path)) == original_hash

    reversed_create = working_set.reverse(tmp_path, applied["receipt_id"])
    assert reversed_create["post_hash"] is None
    assert not _target(tmp_path).exists()
    displaced = list(
        (tmp_path / ".agents" / "working" / "receipts").glob(
            f"{reversed_create['receipt_id']}.displaced"
        )
    )
    assert len(displaced) == 1
    assert _hash(displaced[0]) == original_hash


def test_reverse_refuses_post_apply_drift_and_preserves_target(tmp_path):
    preview = working_set.preview_update(tmp_path, _request(), now=NOW)
    applied = working_set.apply_preview(tmp_path, preview, preview["preview_id"])
    target = _target(tmp_path)
    target.write_text("owner drift\n", encoding="utf-8")

    with pytest.raises(working_set.WorkingSetError, match="drifted"):
        working_set.reverse(tmp_path, applied["receipt_id"])

    assert target.read_text(encoding="utf-8") == "owner drift\n"


def test_modify_receipt_restores_the_exact_previous_working_set(tmp_path):
    first_preview = working_set.preview_update(tmp_path, _request(), now=NOW)
    working_set.apply_preview(tmp_path, first_preview, first_preview["preview_id"])
    target = _target(tmp_path)
    first_bytes = target.read_bytes()
    update_preview = working_set.preview_update(
        tmp_path,
        _request(status="paused"),
        now=NOW + timedelta(minutes=15),
    )

    updated = working_set.apply_preview(
        tmp_path, update_preview, update_preview["preview_id"]
    )
    assert json.loads(target.read_text(encoding="utf-8"))["status"] == "paused"
    reversed_update = working_set.reverse(tmp_path, updated["receipt_id"])

    assert reversed_update["post_hash"] == hashlib.sha256(first_bytes).hexdigest()
    assert target.read_bytes() == first_bytes


def test_invalid_existing_entry_is_reported_without_repair(tmp_path):
    preview = working_set.preview_update(tmp_path, _request(), now=NOW)
    working_set.apply_preview(tmp_path, preview, preview["preview_id"])
    target = _target(tmp_path)
    payload = json.loads(target.read_text(encoding="utf-8"))
    payload["questions"][0]["source_dump"] = "must not be accepted"
    target.write_text(json.dumps(payload), encoding="utf-8")
    before = target.read_bytes()

    status = working_set.inspect_working_set(tmp_path)
    assert status["state"] == "invalid"
    assert status["recovery_required"] is True
    assert target.read_bytes() == before
    with pytest.raises(working_set.WorkingSetError, match="unknown fields"):
        working_set.preview_update(tmp_path, _request(), now=NOW)


@pytest.mark.parametrize(
    "overrides, message",
    [
        ({"prompt": "raw prompt"}, "forbidden"),
        ({"ttl_seconds": 3599}, "ttl_seconds"),
        ({"questions": "not a list"}, "questions must be an array"),
        (
            {"pending_decisions": [{"summary": "No options", "status": "pending"}]},
            "at least one option",
        ),
        (
            {"evidence_pointers": [{"summary": "No pointer", "status": "supports"}]},
            "require a bounded reference",
        ),
    ],
)
def test_invalid_or_forbidden_state_fails_closed(tmp_path, overrides, message):
    with pytest.raises(working_set.WorkingSetError, match=message):
        working_set.preview_update(tmp_path, _request(**overrides), now=NOW)
    assert not (tmp_path / ".agents").exists()


def test_per_section_and_total_capacity_are_enforced(tmp_path):
    questions = [{"summary": f"Question {index}"} for index in range(33)]
    with pytest.raises(working_set.WorkingSetError, match="item capacity"):
        working_set.preview_update(tmp_path, _request(questions=questions), now=NOW)


def test_symlinked_auxiliary_container_is_refused(tmp_path):
    outside = tmp_path / "outside"
    outside.mkdir()
    (tmp_path / ".agents").symlink_to(outside, target_is_directory=True)

    with pytest.raises(working_set.WorkingSetError, match="symlink"):
        working_set.preview_update(tmp_path, _request(), now=NOW)

    assert list(outside.iterdir()) == []


def test_stale_lock_fails_closed_and_inspect_reports_recovery(tmp_path):
    lock = tmp_path / ".agents" / "working" / "transaction.lock"
    lock.parent.mkdir(parents=True)
    lock.write_text('{"transaction_id":"interrupted"}\n', encoding="utf-8")
    preview = working_set.preview_update(tmp_path, _request(), now=NOW)

    with pytest.raises(working_set.WorkingSetError, match="lock already exists"):
        working_set.apply_preview(tmp_path, preview, preview["preview_id"])

    status = working_set.inspect_working_set(tmp_path)
    assert status["state"] == "absent"
    assert status["lock_present"] is True
    assert status["recovery_required"] is True


def test_interrupted_apply_cancels_receipt_and_retains_recovery_evidence(
    tmp_path, monkeypatch
):
    preview = working_set.preview_update(tmp_path, _request(), now=NOW)
    target = _target(tmp_path)
    original_atomic = working_set._atomic_write

    def fail_target(path, content):
        if path == target:
            raise OSError("synthetic interrupted target write")
        original_atomic(path, content)

    monkeypatch.setattr(working_set, "_atomic_write", fail_target)
    with pytest.raises(OSError, match="synthetic interrupted"):
        working_set.apply_preview(tmp_path, preview, preview["preview_id"])

    receipt = (
        tmp_path
        / ".agents"
        / "working"
        / "receipts"
        / f"{preview['transaction_id']}.json"
    )
    payload = json.loads(receipt.read_text(encoding="utf-8"))
    assert payload["status"] == "cancelled"
    assert "synthetic interrupted" in payload["cancel_reason"]
    assert not target.exists()
    assert not (tmp_path / ".agents" / "working" / "transaction.lock").exists()


def test_working_set_transactions_never_touch_durable_memory_files(tmp_path):
    memory = tmp_path / ".agents" / "memory"
    memory.mkdir(parents=True)
    tiers = {}
    for name in ("core_memory.md", "episodic_memory.md", "archival_memory.md"):
        path = memory / name
        path.write_text(f"preserve {name}\n", encoding="utf-8")
        tiers[path] = _hash(path)

    preview = working_set.preview_update(tmp_path, _request(), now=NOW)
    applied = working_set.apply_preview(tmp_path, preview, preview["preview_id"])
    expire = working_set.preview_expire(tmp_path, now=NOW + timedelta(minutes=30))
    expired = working_set.apply_preview(tmp_path, expire, expire["preview_id"])
    working_set.propose_memory_checkpoint(tmp_path, now=NOW + timedelta(minutes=30))
    working_set.reverse(tmp_path, expired["receipt_id"])
    clear = working_set.preview_clear(tmp_path)
    cleared = working_set.apply_preview(
        tmp_path,
        clear,
        clear["preview_id"],
        clear_confirmation="CLEAR AUXILIARY WORKING SET",
    )
    working_set.reverse(tmp_path, cleared["receipt_id"])
    working_set.reverse(tmp_path, applied["receipt_id"])

    assert {path: _hash(path) for path in tiers} == tiers


def test_brief_binds_source_preserves_whole_items_and_counts_all_omissions(tmp_path):
    preview = working_set.preview_update(tmp_path, _request(), now=NOW)
    working_set.apply_preview(tmp_path, preview, preview["preview_id"])
    before = _target(tmp_path).read_bytes()
    full = working_set.inspect_working_set(tmp_path, now=NOW)

    brief = working_set.inspect_working_set_brief(tmp_path, now=NOW)

    assert brief["success"] is True
    assert brief["repo_scope"] == str(tmp_path)
    assert brief["source"]["sha256"] == _hash(_target(tmp_path))
    assert brief["source"]["locator"] == ".agents/working/working-set-v1.json"
    assert brief["working_set_id"] == full["working_set"]["working_set_id"]
    assert brief["goal"] == full["working_set"]["goal"]
    assert brief["expansion"]["expected_hash"] == full["state_hash"]
    assert brief["included_count"] + sum(brief["omitted_counts"].values()) == 8
    assert brief["response_bytes"] <= 4096
    assert brief["response_bytes"] == len(working_set._canonical_json(brief)) + 1
    for section, selected in brief["sections"].items():
        assert all(item in full["working_set"][section] for item in selected)
        assert len(selected) + brief["omitted_counts"][section] == len(
            full["working_set"][section]
        )
    assert _target(tmp_path).read_bytes() == before


def test_brief_retains_resolved_owner_correction_and_action_constraints(tmp_path):
    request = _request()
    request["contradictions"][0].update(
        summary="Owner correction: preserve the earlier verified behavior.",
        status="resolved",
        details="The old instruction to remove it has been superseded.",
    )
    request["next_actions"][0]["stop_condition"] = "Do not change global config."
    preview = working_set.preview_update(tmp_path, request, now=NOW)
    working_set.apply_preview(tmp_path, preview, preview["preview_id"])

    brief = working_set.inspect_working_set_brief(tmp_path, now=NOW)

    assert (
        brief["sections"]["contradictions"] == preview["working_set"]["contradictions"]
    )
    assert brief["sections"]["next_actions"][0]["stop_condition"] == (
        "Do not change global config."
    )


def test_brief_omits_oversized_whole_entry_without_truncating_utf8(tmp_path):
    request = _request()
    request["next_actions"][0]["details"] = "界" * 2000
    preview = working_set.preview_update(tmp_path, request, now=NOW)
    working_set.apply_preview(tmp_path, preview, preview["preview_id"])

    brief = working_set.inspect_working_set_brief(tmp_path, now=NOW)

    assert brief["sections"]["next_actions"] == []
    assert brief["omitted_counts"]["next_actions"] == 1
    assert brief["details_needed"] is True
    assert brief["response_bytes"] <= 4096
    assert "界" not in working_set._canonical_json(brief).decode("utf-8")
    full = working_set.inspect_working_set(
        tmp_path, now=NOW, expected_hash=brief["source"]["sha256"]
    )
    assert full["working_set"]["next_actions"][0]["details"] == "界" * 2000


def test_brief_refuses_oversized_goal_with_explicit_whole_field_omission(tmp_path):
    request = _request()
    request["goal"]["success_condition"] = "界" * 2000
    preview = working_set.preview_update(tmp_path, request, now=NOW)
    working_set.apply_preview(tmp_path, preview, preview["preview_id"])

    brief = working_set.inspect_working_set_brief(tmp_path, now=NOW)

    assert brief["success"] is False
    assert brief["state"] == "brief_unavailable"
    assert "goal" in brief["omitted_fields"]
    assert "goal" not in brief
    assert "inspect in full" in brief["brief_error"]
    assert brief["response_bytes"] <= 4096


def test_brief_preserves_full_validation_error_without_repair(tmp_path):
    preview = working_set.preview_update(tmp_path, _request(), now=NOW)
    working_set.apply_preview(tmp_path, preview, preview["preview_id"])
    target = _target(tmp_path)
    payload = json.loads(target.read_bytes())
    payload["repo_scope"] = str(tmp_path / "foreign")
    target.write_text(json.dumps(payload), encoding="utf-8")
    before = target.read_bytes()
    full = working_set.inspect_working_set(tmp_path, now=NOW)

    brief = working_set.inspect_working_set_brief(tmp_path, now=NOW)

    assert brief["success"] is False
    assert brief["state"] == "invalid"
    assert brief["error"] == full["error"]
    assert brief["recovery_required"] is True
    assert target.read_bytes() == before


def test_brief_keeps_canonical_stale_warning_complete(tmp_path):
    request = _request()
    request["next_actions"][0]["summary"] = "Finish T704."
    preview = working_set.preview_update(tmp_path, request, now=NOW)
    working_set.apply_preview(tmp_path, preview, preview["preview_id"])
    (tmp_path / "capability_ledger.json").write_text(
        json.dumps({"tasks": [{"id": "T704", "state": "done"}]}), encoding="utf-8"
    )

    brief = working_set.inspect_working_set_brief(tmp_path, now=NOW)
    full = working_set.inspect_working_set(tmp_path, now=NOW)

    assert brief["state"] == "contradictory_stale"
    assert brief["canonical_alignment"] == full["canonical_alignment"]
    assert brief["canonical_alignment"]["frontier_guidance_usable"] is False
    assert brief["canonical_alignment"]["semantic_alignment"] == "not_evaluated"


def test_expected_hash_preserves_default_full_shape_and_refuses_drift(tmp_path):
    preview = working_set.preview_update(tmp_path, _request(), now=NOW)
    working_set.apply_preview(tmp_path, preview, preview["preview_id"])
    default = working_set.inspect_working_set(tmp_path, now=NOW)
    expected = default["state_hash"]

    assert (
        working_set.inspect_working_set(tmp_path, now=NOW, expected_hash=expected)
        == default
    )
    target = _target(tmp_path)
    target.write_bytes(target.read_bytes() + b"\n")
    with pytest.raises(working_set.WorkingSetError, match="drifted"):
        working_set.inspect_working_set(tmp_path, now=NOW, expected_hash=expected)
    brief = working_set.inspect_working_set_brief(
        tmp_path, now=NOW, expected_hash=expected
    )
    assert brief["success"] is False
    assert brief["state"] == "refused"
    assert "drifted" in brief["error"]


def test_expected_hash_refuses_drift_during_inspection(tmp_path, monkeypatch):
    preview = working_set.preview_update(tmp_path, _request(), now=NOW)
    working_set.apply_preview(tmp_path, preview, preview["preview_id"])
    target = _target(tmp_path)
    expected = _hash(target)
    original = working_set._canonical_programme_alignment

    def concurrent_update(repo, document, **kwargs):
        target.write_bytes(target.read_bytes() + b"\n")
        return original(repo, document, **kwargs)

    monkeypatch.setattr(
        working_set, "_canonical_programme_alignment", concurrent_update
    )
    with pytest.raises(working_set.WorkingSetError, match="drifted"):
        working_set.inspect_working_set(tmp_path, now=NOW, expected_hash=expected)


def test_brief_reports_absence_expiry_and_recovery_without_mutation(tmp_path):
    absent = working_set.inspect_working_set_brief(tmp_path, now=NOW)
    assert absent["state"] == "absent"
    assert absent["source"]["sha256"] is None
    assert absent["included_count"] == absent["total_count"] == 0
    assert not (tmp_path / ".agents").exists()
    preview = working_set.preview_update(tmp_path, _request(), now=NOW)
    working_set.apply_preview(tmp_path, preview, preview["preview_id"])
    before = _target(tmp_path).read_bytes()
    expired = working_set.inspect_working_set_brief(
        tmp_path, now=NOW + timedelta(seconds=7201)
    )
    assert expired["state"] == "expired"
    assert expired["effective_expired"] is True
    lock = tmp_path / ".agents/working/transaction.lock"
    lock.write_text('{"transaction_id":"interrupted"}\n')
    recovering = working_set.inspect_working_set_brief(tmp_path, now=NOW)
    assert recovering["state"] == "recovery_required"
    assert recovering["lock_present"] is recovering["recovery_required"] is True
    assert _target(tmp_path).read_bytes() == before


def test_cli_brief_counts_actual_complete_utf8_output(tmp_path, capsys):
    request = _request()
    request["goal"]["summary"] = "Preserve Queensland work — 界."
    preview = working_set.preview_update(tmp_path, request, now=NOW)
    working_set.apply_preview(tmp_path, preview, preview["preview_id"])

    assert working_set.main(["inspect", "--repo", str(tmp_path), "--brief"]) == 0

    output = capsys.readouterr().out
    brief = json.loads(output)
    assert brief["response_bytes"] == len(output.encode("utf-8")) <= 4096
    assert brief["goal"]["summary"] == "Preserve Queensland work — 界."


@pytest.mark.parametrize("digest", ["bad", "f" * 64])
def test_cli_brief_refuses_invalid_or_missing_expected_source(tmp_path, capsys, digest):
    assert (
        working_set.main(
            ["inspect", "--repo", str(tmp_path), "--brief", "--expected-hash", digest]
        )
        == 1
    )
    result = json.loads(capsys.readouterr().out)
    assert result["success"] is False
    assert result["state"] == "refused"
    assert result["response_bytes"] <= 4096


def test_brief_refuses_symlinked_container_without_following_foreign_state(tmp_path):
    outside = tmp_path / "outside"
    outside.mkdir()
    (tmp_path / ".agents").symlink_to(outside, target_is_directory=True)

    result = working_set.inspect_working_set_brief(tmp_path, now=NOW)

    assert result["success"] is False
    assert result["state"] == "refused"
    assert "symlink" in result["error"]
    assert list(outside.iterdir()) == []


def test_brief_explicitly_omits_oversized_error_without_shortening_it(
    tmp_path, monkeypatch
):
    error = "Whole diagnostic: " + "界" * 2000
    monkeypatch.setattr(
        working_set,
        "inspect_working_set",
        lambda *args, **kwargs: {
            "success": False,
            "state": "invalid",
            "repo_scope": str(tmp_path),
            "target": str(_target(tmp_path)),
            "error": error,
            "recovery_required": True,
        },
    )

    brief = working_set.inspect_working_set_brief(tmp_path, now=NOW)

    assert brief["success"] is False
    assert brief["state"] == "brief_unavailable"
    assert brief["inspection_state"] == "invalid"
    assert "error" in brief["omitted_fields"]
    assert "error" not in brief
    assert brief["recovery_required"] is True
    assert brief["response_bytes"] == len(working_set._canonical_json(brief)) + 1
    assert brief["response_bytes"] <= 4096


def test_brief_capacity_includes_metadata_at_maximum_item_count(tmp_path):
    request = _request()
    for section in working_set.load_working_set_contract()["sections"]:
        seed = request[section][0]
        request[section] = [
            {**seed, "summary": f"Whole {section} item {index}: {seed['summary']}"}
            for index in range(16)
        ]
    preview = working_set.preview_update(tmp_path, request, now=NOW)
    working_set.apply_preview(tmp_path, preview, preview["preview_id"])

    brief = working_set.inspect_working_set_brief(tmp_path, now=NOW)

    assert brief["total_count"] == 128
    assert brief["included_count"] + sum(brief["omitted_counts"].values()) == 128
    assert brief["details_needed"] is True
    assert brief["response_bytes"] == len(working_set._canonical_json(brief)) + 1
    assert brief["response_bytes"] <= 4096
