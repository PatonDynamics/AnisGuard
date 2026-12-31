"""Portable, synthetic programme scenarios; never copies owner history or receipts.

Only public task definitions and the unchanged closure-policy baseline are used.
All progress and evidence below are test data, not owner acceptance claims.
"""

from __future__ import annotations

import argparse
import copy
import json
from pathlib import Path

import pytest

from scripts import task_close_check

SOURCE_ROOT = Path(__file__).resolve().parents[1]
BASELINE_REVISION = "2026-11-22.v1.6-consolidated-baseline.1"
BASELINE_TASK_IDS = (
    "T001",
    "T002",
    "T003",
    "T101",
    "T102",
    "T103",
    "T104",
    "T105",
    "T106",
    "T107",
    "T108",
    "T109",
    "T201",
    "T202",
    "T203",
    "T204",
    "T205",
    "T206",
    "T301",
    "T302",
    "T303",
    "T304",
    "T305",
    "T306",
    "T401",
    "T402",
    "T403",
    "T404",
    "T405",
    "T501",
    "T503",
    "T507",
    "T601",
    "T602",
    "T603",
    "T604",
    "T605",
    "T607",
    "T609",
    "T701",
    "T702",
    "T703",
    "T704",
    "T706",
    "T705",
    "T713",
    "T502",
    "T504",
    "T506",
    "T606",
    "T608",
    "T707",
    "T708",
    "T709",
    "T710",
    "T711",
    "T712",
    "T714",
    "T715",
)


def valid_progress_tracking():
    task_ids = ("T707", "T708", "T709", "T710")
    return {
        "metric": {
            "id": "owner_accepted_personal_build_stages",
            "label": "Owner-accepted personal-build stages",
            "scope_note": (
                "Owner acceptance only; this does not measure all engineering work."
            ),
            "formula": (
                "Fully accepted T707-T710 outcomes divided by the fixed four outcomes."
            ),
            "accepted": 0,
            "total": 4,
            "percent": 0,
            "as_of": "2026-10-21",
            "private_note": "must not be projected",
        },
        "comparison": {
            "from": "2026-10-18",
            "to": "2026-10-21",
            "accepted_from": 0,
            "accepted_to": 0,
            "percent_from": 0,
            "percent_to": 0,
            "delta_percentage_points": 0,
            "from_register": "capability_ledger.json",
            "to_register": "capability_ledger.json",
        },
        "outcomes": [
            {
                "task_id": task_id,
                "title": f"Owner outcome {task_id}",
                "accepted": False,
                "stage": "in progress" if task_id != "T710" else "not started",
                "work_summary": (
                    "Implementation evidence exists; "
                    "full owner acceptance remains open."
                ),
                "current_evidence": ["capability_ledger.json"],
                "next_proof": "Complete the full actual-path acceptance criteria.",
            }
            for task_id in task_ids
        ],
        "snapshots": [
            {
                "date": "2026-10-18",
                "accepted": 0,
                "total": 4,
                "percent": 0,
                "kind": "retrospective_reconstruction",
                "task_register": "capability_ledger.json",
                "task_inventory": {
                    "total": 64,
                    "done": 46,
                    "in_progress": 11,
                    "todo": 3,
                    "blocked": 0,
                    "deferred": 4,
                },
                "note": (
                    "Reconstructed from preserved records; not logged live that day."
                ),
                "evidence_refs": ["docs/progress/snapshots/2026-10-18.json"],
            },
            {
                "date": "2026-10-21",
                "accepted": 0,
                "total": 4,
                "percent": 0,
                "kind": "first_live_checkpoint",
                "task_register": "capability_ledger.json",
                "task_inventory": {
                    "total": 63,
                    "done": 46,
                    "in_progress": 10,
                    "todo": 3,
                    "blocked": 0,
                    "deferred": 4,
                },
                "note": (
                    "The task-card merge changed bookkeeping only; "
                    "no owner stage was accepted."
                ),
                "evidence_refs": ["docs/progress/snapshots/2026-10-21.json"],
            },
        ],
        "work_log": [
            {
                "date": "2026-10-21",
                "summary": "Connected the real read-only progress projection.",
                "changed_paths": ["guided_journey.py", "tests/test_programme.py"],
                "verification": (
                    "Focused programme tests and the live /api/programme route."
                ),
                "outcome_effect": (
                    "Shows dated work and owner acceptance as separate signals."
                ),
                "evidence_refs": ["capability_ledger.json", "tests/test_programme.py"],
                "remaining_acceptance": "The four complete owner outcomes remain open.",
            }
        ],
        "scope_interjections": [
            {
                "date": "2026-10-21",
                "request": (
                    "Keep whole-build work visible without inflating owner acceptance."
                ),
                "disposition": (
                    "Dated work log is separate from the fixed four-stage score."
                ),
                "denominator_effect": "No change; denominator remains T707-T710.",
            }
        ],
        "separate_gates": [
            {
                "task_id": "T715",
                "status": "open",
                "reason": (
                    "Repository review is outside the four personal-build "
                    "acceptance outcomes."
                ),
                "evidence_refs": ["capability_ledger.json"],
                "next_proof": "Complete the separately tracked repository review gate.",
            }
        ],
        "private_note": "must not be projected",
    }


def typed_progress_tracking():
    tracker = valid_progress_tracking()
    tracker["delivery_catalogue"] = [
        {
            "id": "settings-recovery",
            "title": "Settings recovery",
            "kind": "application",
            "summary": "Receipt-backed settings recovery is implemented.",
            "boundary": (
                "Source and isolated HTTP checks; installed-client acceptance is open."
            ),
            "evidence_refs": ["tests/test_programme.py"],
        }
    ]
    tracker["work_log"][0].update(
        entry_id="work-001",
        record_kind="implementation",
        delivery_ids=["settings-recovery"],
    )
    return tracker


def programme_ledger(
    source_root: Path = SOURCE_ROOT, *, current_task_id: str = "T801"
) -> dict:
    """Build a synthetic plan from public definitions, excluding personal records."""
    catalogue = json.loads((source_root / "capability_ledger.json").read_text())
    task_fields = ("id", "title", "tranche", "acceptance", "capabilities", "depends_on")
    tasks = [
        {key: copy.deepcopy(task[key]) for key in task_fields if key in task}
        for task in catalogue["tasks"]
    ]
    by_id = {task["id"]: task for task in tasks}
    if current_task_id not in by_id or current_task_id in BASELINE_TASK_IDS:
        raise ValueError("Synthetic current task must be a non-baseline public task")
    for task in tasks:
        task_id = task["id"]
        task["state"] = "done" if task_id in BASELINE_TASK_IDS else "deferred"
        if task_id == current_task_id:
            task["state"] = "in_progress"
        elif task_id == "T716":
            task["state"] = "in_progress"
        if task["state"] != "done":
            task["execution"] = {
                "disposition": "next" if task_id == current_task_id else "deferred",
                "next_action": f"Exercise the synthetic {task_id} scenario.",
                "condition": "Synthetic test scenario only; no owner state implied.",
            }
    policy = {
        "schema_version": 1,
        "baseline_revision": BASELINE_REVISION,
        "baseline_completed_task_ids": list(BASELINE_TASK_IDS),
        "baseline_acceptance_sha256_by_task": {
            task_id: task_close_check.acceptance_sha256(by_id[task_id]["acceptance"])
            for task_id in BASELINE_TASK_IDS
        },
        "require_receipt_for_new_completions": True,
    }
    digest = task_close_check.task_closure_baseline_sha256(
        BASELINE_REVISION,
        list(BASELINE_TASK_IDS),
        policy["baseline_acceptance_sha256_by_task"],
    )
    if digest != task_close_check.TASK_CLOSURE_BASELINE_SHA256:
        raise ValueError("Portable fixture differs from the unchanged closure baseline")
    tracker = typed_progress_tracking()
    tracker["metric"].update(accepted=4, total=4, percent=100)
    tracker["comparison"].update(
        accepted_to=4,
        percent_to=100,
        delta_percentage_points=100,
    )
    for outcome in tracker["outcomes"]:
        outcome["accepted"] = True
        outcome["stage"] = "complete"
    tracker["snapshots"][-1].update(accepted=4, total=4, percent=100)
    tracker["work_log"].append(
        {
            **copy.deepcopy(tracker["work_log"][0]),
            "entry_id": "fixture-review",
            "record_kind": "review",
            "delivery_ids": [],
            "summary": "Reviewed synthetic programme behavior.",
        }
    )
    tracker["snapshots"][-1]["task_inventory"] = {
        "total": len(tasks),
        **{
            state: sum(task["state"] == state for task in tasks)
            for state in ("done", "in_progress", "todo", "blocked", "deferred")
        },
    }
    for records, field in (
        (tracker["work_log"], "summary"),
        (tracker["snapshots"], "note"),
    ):
        for record in records:
            record[field] = "Synthetic test scenario. " + record[field]
    programme = {
        "status": "active",
        "owner_outcome": "Exercise the full programme contract with synthetic data.",
        "current_priority_rationale": "Portable isolated test data; not owner history.",
        "current_task": current_task_id,
        "current_next_action_id": f"next-{current_task_id.lower()}",
        "current_task_status": "Synthetic fixture work is in progress.",
        "owner_next_action": by_id[current_task_id]["execution"]["next_action"],
        "task_closure_policy": policy,
        "progress_tracking": tracker,
        "task_register_reconciliation": {
            "current_task_count": len(tasks),
            "baseline_task_count": len(BASELINE_TASK_IDS),
            "baseline_commit": "synthetic-fixture-baseline",
            "added_task_ids": [
                task_id for task_id in by_id if task_id not in BASELINE_TASK_IDS
            ],
            "removed_task_ids": [],
            "summary": "Synthetic fixture retains every public task definition.",
            "evidence_limit": "Synthetic evidence proves test behavior only.",
            "repurposed_task": {
                "id": "T715",
                "previous_title": "Synthetic earlier task title",
                "previous_acceptance": "Synthetic earlier criterion.",
                "surviving_acceptance": "Exercise the explicit test criterion.",
            },
        },
        "critical_path": [
            {
                "phase": "Synthetic programme",
                "tasks": list(dict.fromkeys((current_task_id, "T802"))),
                "outcome": "Strict complete programme behavior remains testable.",
            }
        ],
        "execution_path": [
            {
                "label": "Synthetic sequence",
                "tasks": list(dict.fromkeys((current_task_id, "T802"))),
                "purpose": "Exercise action binding and receipt transitions.",
            }
        ],
        "provisional_timeline": {
            "personal_build": "Not an owner schedule; synthetic fixture only.",
            "public_release": "Not scheduled by this test.",
            "basis": "Test-owned data.",
        },
        "session_bootstrap": ["Read the synthetic fixture."],
        "execution_rules": ["Never interpret this fixture as owner evidence."],
    }
    return {
        "schema_version": 1,
        "ledger_revision": "synthetic-programme-fixture-1",
        "last_reviewed": "2026-10-21",
        "generated_outputs": {"todo": "docs/ANISGUARD_MASTER_TODO.md"},
        "tasks": tasks,
        "completion_programme": programme,
    }


def write_programme_fixture(
    root: Path, source_root: Path = SOURCE_ROOT, *, current_task_id: str = "T801"
) -> dict:
    """Write test-owned evidence into a caller-owned temporary directory."""
    root.mkdir(parents=True, exist_ok=True)
    data = programme_ledger(source_root, current_task_id=current_task_id)
    # Both tracker variants are exercised by the tests that replace this plan.
    for tracker in (
        data["completion_programme"]["progress_tracking"],
        valid_progress_tracking(),
    ):
        for section, field in (
            ("outcomes", "current_evidence"),
            ("snapshots", "evidence_refs"),
            ("work_log", "evidence_refs"),
            ("delivery_catalogue", "evidence_refs"),
            ("separate_gates", "evidence_refs"),
        ):
            for record in tracker.get(section, []):
                for ref in record[field]:
                    if ref == "capability_ledger.json":
                        continue
                    target = root / ref
                    target.parent.mkdir(parents=True, exist_ok=True)
                    target.write_text(
                        f"Synthetic fixture evidence only: {ref}\n", encoding="utf-8"
                    )
    (root / "capability_ledger.json").write_text(
        json.dumps(data, indent=2) + "\n", encoding="utf-8"
    )
    # The browser fixture also serves routes reading these public contracts.
    for source in source_root.glob("*_contract.json"):
        (root / source.name).write_bytes(source.read_bytes())
    return data


def write_programme_frontier(root: Path, ledger: dict) -> dict:
    """Create an actually receipted frontier for the synthetic canonical action."""
    import working_set

    programme = ledger["completion_programme"]
    request = {
        "owner": "synthetic fixture owner",
        "ttl_seconds": 7200,
        "goal": {
            "summary": programme["owner_outcome"],
            "success_condition": "Exercise continuation with test-owned task evidence.",
            "status": "active",
        },
        "next_actions": [
            {
                "id": programme["current_next_action_id"],
                "summary": programme["owner_next_action"],
                "status": "in_progress",
            }
        ],
    }
    preview = working_set.preview_update(root, request)
    return working_set.apply_preview(root, preview, preview["preview_id"])


@pytest.fixture
def portable_ledger(tmp_path, monkeypatch):
    from scripts import generate_capability_docs

    data = write_programme_fixture(tmp_path)
    monkeypatch.setattr(generate_capability_docs, "ROOT", tmp_path)
    monkeypatch.setattr(
        generate_capability_docs, "LEDGER_PATH", tmp_path / "capability_ledger.json"
    )
    return data


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, required=True)
    args = parser.parse_args()
    write_programme_fixture(args.root)


if __name__ == "__main__":
    main()
