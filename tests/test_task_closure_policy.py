from __future__ import annotations

import hashlib
import json

import pytest

from scripts import generate_capability_docs, task_close_check


def _ledger() -> dict:
    legacy_acceptance = "Legacy criterion."
    return {
        "ledger_revision": "rev-4",
        "completion_programme": {
            "progress_tracking": {"outcomes": []},
            "task_closure_policy": {
                "schema_version": 1,
                "baseline_revision": "rev-3",
                "baseline_completed_task_ids": ["T001"],
                "baseline_acceptance_sha256_by_task": {
                    "T001": hashlib.sha256(legacy_acceptance.encode()).hexdigest()
                },
                "require_receipt_for_new_completions": True,
            },
        },
        "tasks": [
            {"id": "T001", "state": "done", "acceptance": "Legacy criterion."},
            {"id": "T002", "state": "in_progress", "acceptance": "New criterion."},
        ],
    }


@pytest.fixture(autouse=True)
def pin_test_fixture_baseline(monkeypatch):
    ledger = _ledger()
    policy = ledger["completion_programme"]["task_closure_policy"]
    digest = generate_capability_docs.task_closure_baseline_sha256(
        policy["baseline_revision"],
        policy["baseline_completed_task_ids"],
        policy["baseline_acceptance_sha256_by_task"],
    )
    monkeypatch.setattr(
        generate_capability_docs, "TASK_CLOSURE_BASELINE_SHA256", digest
    )


def _evidence(root, path: str) -> dict:
    target = root / path
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(f"evidence for {path}\n", encoding="utf-8")
    return {
        "path": path,
        "sha256": hashlib.sha256(target.read_bytes()).hexdigest(),
    }


def _receipt(root, ledger: dict) -> dict:
    packet = task_close_check.make_template(ledger, "T002")
    for criterion in packet["checklist"]:
        criterion["status"] = "complete"
    packet.update(
        {
            "changed_paths": ["src/example.py"],
            "observed_behavior": "The documented behavior was observed.",
            "checks": [
                {
                    "name": "focused regression",
                    "result": "passed",
                    "evidence": [_evidence(root, "evidence/test.txt")],
                }
            ],
            "review": {
                "disposition": "approved",
                "reviewer": "Independent reviewer",
                "evidence": [_evidence(root, "evidence/review.txt")],
            },
            "owner_acceptance": {
                "disposition": "not_required",
                "reason": "T002 is not an owner-outcome task.",
                "evidence": [],
            },
            "remaining_acceptance": [],
        }
    )
    return packet


def test_baseline_completed_tasks_are_grandfathered(tmp_path):
    ledger = _ledger()

    generate_capability_docs.validate_task_closure_policy(
        ledger, {"T001", "T002"}, tmp_path
    )


def test_pinned_baseline_matches_canonical_ledger(monkeypatch):
    monkeypatch.undo()
    ledger = json.loads(
        generate_capability_docs.LEDGER_PATH.read_text(encoding="utf-8")
    )
    if "source_export" in ledger:
        from tests.programme_fixture import programme_ledger

        ledger = programme_ledger()
    policy = ledger["completion_programme"]["task_closure_policy"]

    assert (
        generate_capability_docs.task_closure_baseline_sha256(
            policy["baseline_revision"],
            policy["baseline_completed_task_ids"],
            policy["baseline_acceptance_sha256_by_task"],
        )
        == generate_capability_docs.TASK_CLOSURE_BASELINE_SHA256
    )


def test_newly_done_task_without_receipt_blocks_ledger_generation(tmp_path):
    ledger = _ledger()
    ledger["tasks"][1]["state"] = "done"

    with pytest.raises(
        ValueError, match="new completed task T002 requires a valid closure receipt"
    ):
        generate_capability_docs.validate_task_closure_policy(
            ledger, {"T001", "T002"}, tmp_path
        )


def test_newly_done_task_with_valid_receipt_passes_ledger_gate(tmp_path):
    source_ledger = _ledger()
    ledger = _ledger()
    ledger["ledger_revision"] = "rev-5"
    task = ledger["tasks"][1]
    task["state"] = "done"
    task["closure_source_revision"] = source_ledger["ledger_revision"]
    task["closure_receipt"] = "receipts/T002.json"
    receipt_path = tmp_path / task["closure_receipt"]
    receipt_path.parent.mkdir(parents=True)
    receipt_path.write_text(
        json.dumps(_receipt(tmp_path, source_ledger), ensure_ascii=False, indent=2)
        + "\n",
        encoding="utf-8",
    )

    generate_capability_docs.validate_task_closure_policy(
        ledger, {"T001", "T002"}, tmp_path
    )


def test_reopened_legacy_task_must_leave_baseline(tmp_path):
    ledger = _ledger()
    ledger["tasks"][0]["state"] = "in_progress"

    with pytest.raises(ValueError, match="reopened legacy tasks must be removed"):
        generate_capability_docs.validate_task_closure_policy(
            ledger, {"T001", "T002"}, tmp_path
        )


def test_changed_legacy_acceptance_cannot_hide_behind_baseline(tmp_path):
    ledger = _ledger()
    ledger["tasks"][0]["acceptance"] = "Changed without a close receipt."

    with pytest.raises(ValueError, match="baseline task T001 acceptance changed"):
        generate_capability_docs.validate_task_closure_policy(
            ledger, {"T001", "T002"}, tmp_path
        )


def test_new_task_cannot_be_added_to_grandfathered_baseline(tmp_path):
    ledger = _ledger()
    policy = ledger["completion_programme"]["task_closure_policy"]
    task = ledger["tasks"][1]
    task["state"] = "done"
    policy["baseline_completed_task_ids"].append("T002")
    policy["baseline_acceptance_sha256_by_task"]["T002"] = hashlib.sha256(
        task["acceptance"].encode()
    ).hexdigest()

    with pytest.raises(ValueError, match="historical baseline changed"):
        generate_capability_docs.validate_task_closure_policy(
            ledger, {"T001", "T002"}, tmp_path
        )
