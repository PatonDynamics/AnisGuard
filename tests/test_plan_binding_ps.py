"""Canonical plan binding in the extracted PowerShell frontier inspector.

These fixtures execute the production inspector functions under pwsh without
starting the HTTP server, deployer, browser, or native runtime.
"""

import json
import os
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
PWSH = shutil.which("pwsh")
pytestmark = pytest.mark.skipif(PWSH is None, reason="pwsh unavailable")

SUMMARY = "Connect the qualified source library to ordinary controller retrieval."
ACTION_ID = "next-library-step"
TASK_ID = "T708"

DRIVER = r"""
param([string]$Repo,[string]$Fixture)
$ErrorActionPreference='Stop'
$tokens=$null;$errors=$null
$ast=[Management.Automation.Language.Parser]::ParseFile(
    (Join-Path $Repo 'server.ps1'),[ref]$tokens,[ref]$errors)
if($errors.Count){throw ($errors | Out-String)}
$wanted=@(
    'Test-AnisGuardJsonObject',
    'Resolve-AnisGuardJourneyRepository',
    'Get-AnisGuardFileHash',
    'Get-AnisGuardProgrammeNextActionBinding',
    'Get-AnisGuardWorkingSetInspection'
)
$definitions=$ast.FindAll({param($node)
    $node -is [Management.Automation.Language.FunctionDefinitionAst]},$false)
foreach($name in $wanted) {
    $definition=$definitions | Where-Object Name -CEQ $name | Select-Object -First 1
    if(-not $definition){throw "required production function missing: $name"}
    . ([scriptblock]::Create($definition.Extent.Text))
}
$result=Get-AnisGuardWorkingSetInspection $Fixture
$result | ConvertTo-Json -Depth 100 -Compress
"""


def _apply_programme_defect(ledger, defect):
    if defect == "wrong_text":
        ledger["completion_programme"]["owner_next_action"] = (
            "Different durable action."
        )
    elif defect == "wrong_id":
        ledger["completion_programme"]["current_next_action_id"] = "../unsafe"
    elif defect == "missing_id":
        ledger["completion_programme"].pop("current_next_action_id")
    elif defect == "empty_programme":
        ledger["completion_programme"] = {}
    elif defect == "extra_legacy_field":
        ledger["completion_programme"] = {"current_task": TASK_ID, "status": "active"}
    elif defect == "paused_programme":
        ledger["completion_programme"]["status"] = "paused"
    elif defect == "done_programme":
        ledger["completion_programme"]["status"] = "done"
    elif defect == "missing_status":
        ledger["completion_programme"].pop("status")
    elif defect == "empty_task_id":
        ledger["completion_programme"]["current_task"] = ""


def _apply_task_defect(ledger, defect):
    if defect in ("completed_task", "legacy_done"):
        ledger["tasks"][0]["state"] = "done"
    elif defect == "duplicate_task":
        ledger["tasks"].append(dict(ledger["tasks"][0]))
    elif defect == "multiple_next_tasks":
        ledger["tasks"].append(
            {
                "id": "T704",
                "state": "todo",
                "execution": {
                    "disposition": "next",
                    "next_action": "Wrong extra next.",
                },
            }
        )
    elif defect == "unknown_state_next":
        ledger["tasks"][1]["state"] = "mystery"
        ledger["tasks"][1]["execution"] = {
            "disposition": "next",
            "next_action": "Unexpected next from an unknown state.",
        }


def _ledger(*, contract=True, defect=None):
    programme = {"current_task": TASK_ID}
    task = {"id": TASK_ID, "state": "in_progress"}
    if contract:
        programme.update(
            owner_next_action=SUMMARY,
            current_next_action_id=ACTION_ID,
            status="active",
        )
        task["execution"] = {"disposition": "next", "next_action": SUMMARY}
    ledger = {
        "ledger_revision": "ps-binding-fixture",
        "completion_programme": programme,
        "tasks": [
            task,
            {"id": "T704", "state": "done"},
        ],
    }
    if defect == "empty_ledger":
        return {}
    elif defect == "tasks_only_ledger":
        return {"tasks": ledger["tasks"]}
    _apply_programme_defect(ledger, defect)
    _apply_task_defect(ledger, defect)
    return ledger


def _frontier(repo, *, defects=(), expired=False, status="active"):
    rows = [
        {
            "id": "older-reload",
            "summary": "T708 repeat the older status check.",
            "status": "pending",
        },
        {"id": ACTION_ID, "summary": SUMMARY, "status": "in_progress"},
    ]
    if "missing" in defects:
        rows = rows[:1]
    elif "completed" in defects:
        rows[1]["status"] = "done"
    elif "mismatched" in defects:
        rows[1]["summary"] = "Different frontier wording."
    elif "duplicate" in defects:
        rows.append(dict(rows[1]))
    if "unrelated_done" in defects:
        rows.append(
            {
                "id": "old-completed-task-card",
                "summary": "T704 preserve the completed task reference for review.",
                "status": "pending",
            }
        )
    return {
        "schema_version": 1,
        "repo_scope": str(repo),
        "status": status,
        "expires_at": "2000-01-01T00:00:00Z" if expired else "2099-01-01T00:00:00Z",
        "is_memory_tier": False,
        "item_count": len(rows),
        "next_actions": rows,
        "pending_decisions": [],
    }


def _inspect(
    tmp_path,
    *,
    ledger=None,
    frontier=None,
    ledger_directory=False,
    ledger_symlink=False,
    transaction_lock=False,
):
    repo = tmp_path / "fixture-repo"
    working = repo / ".agents" / "working"
    working.mkdir(parents=True, exist_ok=True)
    if transaction_lock:
        (working / "transaction.lock").write_text("in-progress", encoding="utf-8")
    if ledger is not None:
        ledger_path = repo / "capability_ledger.json"
        if ledger_symlink:
            linked_target = tmp_path / "linked-capability-ledger.json"
            linked_target.write_text(json.dumps(ledger), encoding="utf-8")
            ledger_path.symlink_to(linked_target)
        else:
            ledger_path.write_text(json.dumps(ledger), encoding="utf-8")
    elif ledger_directory:
        (repo / "capability_ledger.json").mkdir()
    if frontier is not None:
        (working / "working-set-v1.json").write_text(
            json.dumps(frontier), encoding="utf-8"
        )
    driver = tmp_path / "plan-binding-driver.ps1"
    driver.write_text(DRIVER, encoding="utf-8")
    completed = subprocess.run(
        [
            PWSH,
            "-NoProfile",
            "-NonInteractive",
            "-File",
            str(driver),
            str(ROOT),
            str(repo),
        ],
        cwd=ROOT,
        env=os.environ.copy(),
        text=True,
        capture_output=True,
        timeout=60,
    )
    assert completed.returncode == 0, completed.stdout + completed.stderr
    return json.loads(completed.stdout.strip().splitlines()[-1])


@pytest.mark.parametrize("reverse", [False, True])
def test_canonical_binding_is_independent_of_frontier_order(tmp_path, reverse):
    ledger = _ledger()
    frontier = _frontier(tmp_path / "fixture-repo")
    if reverse:
        frontier["next_actions"].reverse()
    result = _inspect(tmp_path, ledger=ledger, frontier=frontier)
    alignment = result["canonical_alignment"]
    assert alignment["canonical_guidance_usable"] is True
    assert alignment["frontier_guidance_usable"] is True
    assert alignment["next_action_binding"] == {"state": "matched", "id": ACTION_ID}


@pytest.mark.parametrize(
    ("defect", "reason"),
    [
        ("wrong_text", "disagrees with current task execution.next_action"),
        ("wrong_id", "valid current_next_action_id"),
        ("completed_task", "one unfinished current task"),
        ("duplicate_task", "one unfinished current task"),
        ("missing_id", "valid current_next_action_id"),
        ("empty_programme", "no current task"),
        ("extra_legacy_field", "valid current_next_action_id"),
        ("multiple_next_tasks", "exactly the current task"),
        ("unknown_state_next", "exactly the current task"),
        ("paused_programme", "status active"),
        ("done_programme", "status active"),
        ("missing_status", "status active"),
        ("empty_task_id", "no current task"),
        ("empty_ledger", "lacks completion_programme"),
        ("tasks_only_ledger", "lacks completion_programme"),
        ("legacy_done", "one unfinished current task"),
    ],
)
def test_invalid_canonical_ledger_is_not_rescued_by_frontier(tmp_path, defect, reason):
    result = _inspect(
        tmp_path,
        ledger=_ledger(defect=defect),
        frontier=_frontier(tmp_path / "fixture-repo"),
    )
    alignment = result["canonical_alignment"]
    assert alignment["canonical_guidance_usable"] is False
    assert alignment["frontier_guidance_usable"] is False
    assert alignment["next_action_binding"]["state"] == "canonical_invalid"
    assert reason in alignment["reason"]


@pytest.mark.parametrize(
    ("defect", "binding_state"),
    [
        (("missing",), "missing"),
        (("completed",), "inactive"),
        (("mismatched",), "mismatched"),
        (("duplicate",), "ambiguous"),
    ],
)
def test_optional_frontier_link_defects_do_not_invalidate_durable_action(
    tmp_path, defect, binding_state
):
    result = _inspect(
        tmp_path,
        ledger=_ledger(),
        frontier=_frontier(tmp_path / "fixture-repo", defects=defect),
    )
    alignment = result["canonical_alignment"]
    assert alignment["canonical_guidance_usable"] is True
    assert alignment["frontier_guidance_usable"] is False
    assert alignment["next_action_binding"]["state"] == binding_state


def test_expired_frontier_keeps_canonical_action_but_not_frontier_guidance(tmp_path):
    result = _inspect(
        tmp_path,
        ledger=_ledger(),
        frontier=_frontier(tmp_path / "fixture-repo", expired=True),
    )
    alignment = result["canonical_alignment"]
    assert result["state"] == "expired"
    assert alignment["canonical_guidance_usable"] is True
    assert alignment["frontier_guidance_usable"] is False
    assert alignment["next_action_binding"] == {"state": "matched", "id": ACTION_ID}


def test_unrelated_completed_task_reference_warns_without_invalidating_canonical_action(
    tmp_path,
):
    result = _inspect(
        tmp_path,
        ledger=_ledger(),
        frontier=_frontier(tmp_path / "fixture-repo", defects=("unrelated_done",)),
    )
    alignment = result["canonical_alignment"]
    assert alignment["canonical_guidance_usable"] is True
    assert alignment["frontier_guidance_usable"] is False
    assert alignment["next_action_binding"] == {"state": "matched", "id": ACTION_ID}
    assert (
        alignment["legacy_task_reference_warning"]["state"]
        == "completed_task_reference"
    )
    assert result["state"] == "contradictory_stale"


def test_invalid_canonical_plan_keeps_completed_task_warning_visible(tmp_path):
    result = _inspect(
        tmp_path,
        ledger=_ledger(defect="wrong_id"),
        frontier=_frontier(tmp_path / "fixture-repo", defects=("unrelated_done",)),
    )
    alignment = result["canonical_alignment"]
    assert alignment["canonical_guidance_usable"] is False
    assert alignment["frontier_guidance_usable"] is False
    assert alignment["state"] == "contradictory_stale"
    assert alignment["next_action_binding"]["state"] == "canonical_invalid"
    assert (
        alignment["legacy_task_reference_warning"]["state"]
        == "completed_task_reference"
    )


def test_missing_frontier_keeps_valid_canonical_action_usable(tmp_path):
    result = _inspect(tmp_path, ledger=_ledger())
    alignment = result["canonical_alignment"]
    assert result["state"] == "absent"
    assert alignment["canonical_guidance_usable"] is True
    assert alignment["frontier_guidance_usable"] is False
    assert alignment["next_action_binding"] == {"state": "missing", "id": ACTION_ID}


@pytest.mark.parametrize("status", ["paused", "completed"])
def test_inactive_frontier_status_disables_only_frontier_guidance(tmp_path, status):
    result = _inspect(
        tmp_path,
        ledger=_ledger(),
        frontier=_frontier(tmp_path / "fixture-repo", status=status),
    )
    alignment = result["canonical_alignment"]
    assert result["state"] == status
    assert result["stored_status"] == status
    assert alignment["canonical_guidance_usable"] is True
    assert alignment["frontier_guidance_usable"] is False
    assert alignment["next_action_binding"] == {"state": "matched", "id": ACTION_ID}


def test_transaction_lock_requires_recovery_without_disabling_canonical_plan(tmp_path):
    result = _inspect(
        tmp_path,
        ledger=_ledger(),
        frontier=_frontier(tmp_path / "fixture-repo"),
        transaction_lock=True,
    )
    alignment = result["canonical_alignment"]
    assert result["state"] == "recovery_required"
    assert result["lock_present"] is True
    assert result["recovery_required"] is True
    assert alignment["canonical_guidance_usable"] is True
    assert alignment["frontier_guidance_usable"] is False
    assert alignment["next_action_binding"] == {"state": "matched", "id": ACTION_ID}


def test_linked_canonical_ledger_is_invalid_not_standalone(tmp_path):
    try:
        result = _inspect(
            tmp_path,
            ledger=_ledger(),
            frontier=_frontier(tmp_path / "fixture-repo"),
            ledger_symlink=True,
        )
    except OSError as exc:
        pytest.skip(f"symlink creation is unavailable: {exc}")
    alignment = result["canonical_alignment"]
    assert alignment["canonical_guidance_usable"] is False
    assert alignment["frontier_guidance_usable"] is False
    assert alignment["reason"] == "canonical task ledger is linked"


def test_present_ledger_directory_is_invalid_not_standalone(tmp_path):
    result = _inspect(
        tmp_path,
        frontier=_frontier(tmp_path / "fixture-repo"),
        ledger_directory=True,
    )
    alignment = result["canonical_alignment"]
    assert alignment["canonical_guidance_usable"] is False
    assert alignment["frontier_guidance_usable"] is False
    assert alignment["reason"] == "canonical task ledger is not a regular file"


def test_minimal_task_only_ledger_and_no_ledger_keep_legacy_inspector_behavior(
    tmp_path,
):
    minimal = _ledger(contract=False)
    assert "execution" not in minimal["tasks"][0]
    minimal_result = _inspect(
        tmp_path / "minimal",
        ledger=minimal,
        frontier=_frontier(tmp_path / "minimal" / "fixture-repo"),
    )
    minimal_alignment = minimal_result["canonical_alignment"]
    assert minimal_alignment["alignment_basis"] == "task_reference_consistency_only"
    assert minimal_alignment["canonical_guidance_usable"] is None
    assert minimal_alignment["frontier_guidance_usable"] is True

    no_ledger_result = _inspect(
        tmp_path / "no-ledger",
        frontier=_frontier(tmp_path / "no-ledger" / "fixture-repo"),
    )
    no_ledger_alignment = no_ledger_result["canonical_alignment"]
    assert no_ledger_alignment["state"] == "unavailable"
    assert no_ledger_alignment["canonical_guidance_usable"] is None
    assert no_ledger_alignment["frontier_guidance_usable"] is True

    absent_result = _inspect(tmp_path / "no-files")
    assert absent_result["state"] == "absent"
    assert "canonical_alignment" not in absent_result
