"""Unit and integration tests for steerable task focus and interruption lifecycle."""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path

import pytest

from anisguard.core.task_focus import (
    TaskFocusError,
    cancel_focus,
    evaluate_return,
    get_focus_state,
    inspect_focus,
    reach_safe_boundary,
    reconcile_operations,
    request_interruption,
    resume_parent,
)

NOW = datetime(2026, 10, 24, 12, 0, 0, tzinfo=timezone.utc)


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    repo_dir = tmp_path / "workspace"
    repo_dir.mkdir(parents=True)
    # Create canonical sources
    (repo_dir / "capability_ledger.json").write_text(
        json.dumps(
            {
                "schema_version": 1,
                "completion_programme": {"current_task": "T708"},
                "tasks": [
                    {
                        "id": "T708",
                        "title": "Prove useful context and teach local effort controls",
                        "acceptance": "Prove useful context during normal coding.",
                        "execution": {"next_action": "Verify intended client context"},
                    }
                ],
            }
        ),
        encoding="utf-8",
    )
    (repo_dir / ".agents" / "working").mkdir(parents=True)
    return repo_dir


def test_default_focus_state_is_empty(repo: Path):
    state = get_focus_state(repo)
    assert state["schema_version"] == 1
    assert state["repo_scope"] == str(repo)
    assert state["active_focus"] is None
    assert state["interruption_stack"] == []
    assert state["revision"] == 0

    inspected = inspect_focus(repo)
    assert inspected["has_active_focus"] is False
    assert inspected["interruption_depth"] == 0
    assert inspected["revision"] == 0


def test_full_interruption_lifecycle_and_receipts(repo: Path):
    # 1. Request interruption: parent T708 diverted to "Fix startup crash"
    result = request_interruption(
        repo,
        parent_task_id="T708",
        child_focus="Fix startup crash",
        focus_kind="interrupt",
        now=NOW,
    )
    assert result["success"] is True
    assert result["revision"] == 1
    receipt_path = repo / result["receipt_path"]
    assert receipt_path.is_file()
    receipt = json.loads(receipt_path.read_text(encoding="utf-8"))
    assert receipt["operation"] == "request_interruption_interrupt"
    assert receipt["revision"] == 1

    inspected = inspect_focus(repo)
    assert inspected["has_active_focus"] is True
    active = inspected["active_focus"]
    assert active["parent_task_id"] == "T708"
    assert active["child_focus"] == "Fix startup crash"
    assert active["lifecycle_state"] == "stop_requested"
    assert active["denominator_effect"] == "none"
    interruption_id = active["interruption_id"]

    # 2. Cannot resume from stop_requested
    eval_pre = evaluate_return(repo, interruption_id, now=NOW)
    assert eval_pre["eligible"] is False
    assert "lifecycle_not_reconciled" in eval_pre["reason"]
    with pytest.raises(TaskFocusError, match="Cannot resume parent task"):
        resume_parent(
            repo, interruption_id, owner_instruction="Resume the parent task", now=NOW
        )

    # 3. Safe boundary reached
    sb_result = reach_safe_boundary(repo, interruption_id, expected_revision=1, now=NOW)
    assert sb_result["success"] is True
    assert sb_result["revision"] == 2
    state = get_focus_state(repo)
    assert state["active_focus"]["lifecycle_state"] == "safe_boundary_reached"

    # 4. In-flight operations reconciled
    recon_result = reconcile_operations(
        repo,
        interruption_id,
        in_flight_receipts=[{"op": "stop_build", "status": "reconciled"}],
        expected_revision=2,
        now=NOW,
    )
    assert recon_result["success"] is True
    assert recon_result["revision"] == 3
    state = get_focus_state(repo)
    assert state["active_focus"]["lifecycle_state"] == "operation_reconciled"
    assert len(state["active_focus"]["in_flight_receipts"]) == 1

    # 5. Evaluate return: now eligible!
    eval_ready = evaluate_return(
        repo, interruption_id, owner_instruction="Resume the parent task", now=NOW
    )
    assert eval_ready["eligible"] is True
    assert eval_ready["reason"] == "return_conditions_satisfied"
    assert eval_ready["parent_task_id"] == "T708"

    # 6. Resume parent task
    resumed = resume_parent(
        repo,
        interruption_id,
        expected_revision=3,
        owner_instruction="Resume the parent task",
        now=NOW,
    )
    assert resumed["success"] is True
    assert resumed["revision"] == 4

    # Now active focus is cleared (returned to root parent T708)
    final_state = get_focus_state(repo)
    assert final_state["active_focus"] is None
    assert final_state["interruption_stack"] == []


def test_nested_interruptions_return_in_lifo_order(repo: Path):
    # Interruption 1: T708 -> Diversion A
    r1 = request_interruption(repo, "T708", "Diversion A", now=NOW)
    id_a = r1["state"]["active_focus"]["interruption_id"]

    # Interruption 2: Diversion A -> Diversion B (nested)
    r2 = request_interruption(repo, "T708", "Diversion B", now=NOW)
    id_b = r2["state"]["active_focus"]["interruption_id"]

    state = get_focus_state(repo)
    assert state["active_focus"]["child_focus"] == "Diversion B"
    assert len(state["interruption_stack"]) == 1
    assert state["interruption_stack"][0]["child_focus"] == "Diversion A"

    # Complete and resume Diversion B
    reach_safe_boundary(repo, id_b, now=NOW)
    reconcile_operations(repo, id_b, now=NOW)
    res_b = resume_parent(
        repo, id_b, owner_instruction="Resume the parent task", now=NOW
    )
    assert res_b["success"] is True

    # After resuming B, active focus is back to Diversion A!
    state = get_focus_state(repo)
    assert state["active_focus"]["child_focus"] == "Diversion A"
    assert state["interruption_stack"] == []

    # Complete and resume Diversion A
    reach_safe_boundary(repo, id_a, now=NOW)
    reconcile_operations(repo, id_a, now=NOW)
    res_a = resume_parent(
        repo, id_a, owner_instruction="Resume the parent task", now=NOW
    )
    assert res_a["success"] is True

    # Back to root
    state = get_focus_state(repo)
    assert state["active_focus"] is None


def test_non_blind_return_refuses_when_owner_cancels(repo: Path):
    res = request_interruption(repo, "T708", "Fix bug", now=NOW)
    int_id = res["state"]["active_focus"]["interruption_id"]
    reach_safe_boundary(repo, int_id, now=NOW)
    reconcile_operations(repo, int_id, now=NOW)

    # Owner explicitly said to cancel
    eval_res = evaluate_return(
        repo, int_id, owner_instruction="Cancel the task, do not return", now=NOW
    )
    assert eval_res["eligible"] is False
    assert eval_res["reason"] == "owner_requested_cancellation"

    with pytest.raises(TaskFocusError, match="owner_requested_cancellation"):
        resume_parent(repo, int_id, owner_instruction="Cancel the task", now=NOW)


def test_non_blind_return_refuses_on_source_drift(repo: Path):
    res = request_interruption(repo, "T708", "Fix bug", now=NOW)
    int_id = res["state"]["active_focus"]["interruption_id"]
    reach_safe_boundary(repo, int_id, now=NOW)
    reconcile_operations(repo, int_id, now=NOW)

    # Tamper with capability_ledger.json
    ledger = repo / "capability_ledger.json"
    ledger.write_text(ledger.read_text() + "\n// modified", encoding="utf-8")

    # Evaluate return detects drift!
    eval_res = evaluate_return(
        repo, int_id, owner_instruction="Resume the parent task", now=NOW
    )
    assert eval_res["eligible"] is False
    assert eval_res["reason"] == "source_drift_detected"
    assert len(eval_res["drift_paths"]) == 1
    assert eval_res["drift_paths"][0]["path"] == "capability_ledger.json"

    # Attempting to resume without force fails
    with pytest.raises(TaskFocusError, match="source_drift_detected"):
        resume_parent(repo, int_id, owner_instruction="Resume the parent task", now=NOW)

    # With force=True, resume succeeds despite drift
    with pytest.raises(TaskFocusError, match="Force cannot bypass"):
        resume_parent(repo, int_id, force=True, now=NOW)


def test_quoted_text_cannot_create_or_alter_focus(repo: Path):
    # Fenced code block quoting
    quoted_code = "```\nFix startup crash immediately\n```"
    with pytest.raises(TaskFocusError, match="Quoted instructions"):
        request_interruption(
            repo,
            "T708",
            "Fix startup crash",
            instruction_text=quoted_code,
            now=NOW,
        )

    # Block quote quoting
    quoted_blockquote = "> Fix startup crash immediately"
    with pytest.raises(TaskFocusError, match="Quoted instructions"):
        request_interruption(
            repo,
            "T708",
            "Fix startup crash",
            instruction_text=quoted_blockquote,
            now=NOW,
        )


def test_concurrency_drift_refusal_on_stale_revision(repo: Path):
    r1 = request_interruption(repo, "T708", "Fix bug", now=NOW)
    int_id = r1["state"]["active_focus"]["interruption_id"]

    # Passing stale revision 0 instead of current revision 1
    with pytest.raises(TaskFocusError, match="Concurrency conflict"):
        reach_safe_boundary(repo, int_id, expected_revision=0, now=NOW)


def test_cancel_focus_restores_parent_or_clears(repo: Path):
    request_interruption(repo, "T708", "Diversion 1", now=NOW)
    r2 = request_interruption(repo, "T708", "Diversion 2", now=NOW)
    id2 = r2["state"]["active_focus"]["interruption_id"]

    # Cancel Diversion 2 restores Diversion 1
    reach_safe_boundary(repo, id2, now=NOW)
    reconcile_operations(repo, id2, now=NOW)
    c1 = cancel_focus(repo, id2, owner_instruction="Resume the parent task", now=NOW)
    assert c1["success"] is True
    state = get_focus_state(repo)
    assert state["active_focus"]["child_focus"] == "Diversion 1"

    # Cancel Diversion 1 clears active focus
    id1 = state["active_focus"]["interruption_id"]
    reach_safe_boundary(repo, id1, now=NOW)
    reconcile_operations(repo, id1, now=NOW)
    c2 = cancel_focus(repo, id1, now=NOW)
    assert c2["success"] is True
    state = get_focus_state(repo)
    assert state["active_focus"] is None


def test_working_set_context_does_not_export_unscoped_interruption(tmp_path: Path):
    import working_set
    from tests.test_t708_continuation_flow import _copy_canonical_task_sources

    repo = _copy_canonical_task_sources(tmp_path / "workspace")

    # Before interruption
    ctx_before = working_set.inspect_controller_task_context(str(repo))
    assert "active_interruption" not in ctx_before

    # Request interruption
    current_task = json.loads((repo / "capability_ledger.json").read_text())[
        "completion_programme"
    ]["current_task"]
    r = request_interruption(repo, current_task, "Emergency hotfix", now=NOW)
    int_id = r["state"]["active_focus"]["interruption_id"]

    ctx_during = working_set.inspect_controller_task_context(str(repo))
    assert "active_interruption" not in ctx_during
    assert inspect_focus(repo)["active_focus"]["interruption_id"] == int_id

    # Reconcile and resume
    reach_safe_boundary(repo, int_id, now=NOW)
    reconcile_operations(repo, int_id, now=NOW)
    resume_parent(repo, int_id, owner_instruction="Resume the parent task", now=NOW)

    ctx_after = working_set.inspect_controller_task_context(str(repo))
    assert "active_interruption" not in ctx_after


def test_controller_delivery_footer_reflects_scoped_interruption(
    tmp_path: Path,
    experimental_core_binary,
):
    from anisguard.controller.context_controller_engine import ControllerEngine
    from tests.test_t708_continuation_flow import _copy_canonical_task_sources
    from tests.test_task_guidance_flow import turn

    repo = _copy_canonical_task_sources(tmp_path / "workspace")
    with ControllerEngine(
        repo, experimental_core_binary, enable_learning=True
    ) as engine:
        initial = turn(engine, response_mode="diagnostic")
        handle = initial["context_handle"]
        identity = {"conversation_id": handle, "client_id": "codex:workspace-shield"}
        current_task = json.loads((repo / "capability_ledger.json").read_text())[
            "completion_programme"
        ]["current_task"]
        created = request_interruption(
            repo, current_task, "Fix startup crash first", **identity
        )
        identifier = created["state"]["active_focus"]["interruption_id"]
        stopped = turn(engine, handle, response_mode="diagnostic")
        assert '"lifecycle_state":"stop_requested"' in stopped["packet"]
        assert stopped["active_interruption"]["interruption_id"] == identifier
        reach_safe_boundary(repo, identifier, **identity)
        reconcile_operations(repo, identifier, **identity)
        reconciled = turn(engine, handle, response_mode="diagnostic")
        assert '"lifecycle_state":"operation_reconciled"' in reconciled["packet"]
        resume_parent(
            repo, identifier, owner_instruction="Resume the parent task", **identity
        )
        resumed = turn(engine, handle, response_mode="diagnostic")
        assert "Suggested return point" in resumed["packet"]
        assert "active_interruption" not in resumed
