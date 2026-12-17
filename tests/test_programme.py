"""Canonical-plan disclosure, drift and GET-only HTTP boundaries."""

import copy
import hashlib
import json
import urllib.error
import urllib.request

import pytest

from anisguard.platform import guided_journey
from scripts import task_close_check
from tests import test_liaison_http as http_fixtures
from tests.programme_fixture import (
    typed_progress_tracking,
    valid_progress_tracking,
    write_programme_fixture,
)
from tests.test_deployment_http import srv as test_server

backend = http_fixtures.backend


def test_work_evidence_groups_repairs_without_inflating_owner_completion():
    tracker = typed_progress_tracking()
    tracker["classification_note"] = "Historical records classified on review day."
    repair = copy.deepcopy(tracker["work_log"][0])
    repair.update(entry_id="work-002", summary="Repaired the same recovery behavior.")
    tracker["work_log"].append(repair)
    review = copy.deepcopy(repair)
    review.update(entry_id="work-003", record_kind="review", delivery_ids=[])
    tracker["work_log"].append(review)

    result = guided_journey.validate_progress_tracking(tracker)

    assert result["work_evidence"]["classification_status"] == "complete"
    assert result["work_evidence"]["provenance_note"] == tracker["classification_note"]
    assert result["work_evidence"]["record_count"] == 3
    assert result["work_evidence"]["record_counts"]["implementation"] == 2
    assert result["work_evidence"]["record_counts"]["review"] == 1
    assert result["work_evidence"]["delivery_count"] == 1
    assert result["delivery_catalogue"][0]["entry_ids"] == ["work-001", "work-002"]
    assert (
        result["delivery_catalogue"][0]["boundary"]
        == tracker["delivery_catalogue"][0]["boundary"]
    )
    assert result["metric"]["accepted"] == 0
    assert result["metric"]["total"] == 4
    assert result["metric"]["percent"] == 0


def test_one_activity_can_link_two_distinct_behaviors():
    tracker = typed_progress_tracking()
    second = copy.deepcopy(tracker["delivery_catalogue"][0])
    second.update(id="native-recovery", title="Native recovery", kind="runtime")
    tracker["delivery_catalogue"].append(second)
    tracker["work_log"][0]["delivery_ids"].append("native-recovery")

    result = guided_journey.validate_progress_tracking(tracker)

    assert result["work_evidence"]["record_count"] == 1
    assert result["work_evidence"]["delivery_count"] == 2
    assert result["work_evidence"]["delivery_counts"]["application"] == 1
    assert result["work_evidence"]["delivery_counts"]["runtime"] == 1


def test_legacy_activity_is_explicitly_unclassified():
    result = guided_journey.validate_progress_tracking(valid_progress_tracking())

    assert result["work_evidence"]["classification_status"] == "legacy_unclassified"
    assert result["work_evidence"]["unclassified_records"] == 1
    assert result["work_evidence"]["delivery_count"] is None
    assert result["delivery_catalogue"] == []


@pytest.mark.parametrize(
    "fault",
    [
        "duplicate_entry",
        "duplicate_delivery",
        "unknown_reference",
        "duplicate_reference",
        "unreferenced_delivery",
        "missing_boundary",
        "unsupported_record_kind",
        "unsupported_delivery_kind",
        "missing_entry_id",
        "missing_reference_list",
        "unsafe_evidence",
        "metadata_without_catalogue",
    ],
)
def test_work_evidence_refuses_inconsistent_or_unqualified_records(fault):
    tracker = typed_progress_tracking()
    entry = tracker["work_log"][0]
    family = tracker["delivery_catalogue"][0]
    replacements = {
        "unknown_reference": (entry, "delivery_ids", ["unknown"]),
        "unreferenced_delivery": (entry, "delivery_ids", []),
        "missing_boundary": (family, "boundary", " "),
        "unsupported_record_kind": (entry, "record_kind", "finished"),
        "unsupported_delivery_kind": (family, "kind", "finished"),
        "unsafe_evidence": (family, "evidence_refs", ["../private.md"]),
    }
    deletions = {
        "missing_entry_id": (entry, "entry_id"),
        "missing_reference_list": (entry, "delivery_ids"),
        "metadata_without_catalogue": (tracker, "delivery_catalogue"),
    }
    if fault in replacements:
        record, key, value = replacements[fault]
        record[key] = value
    elif fault in deletions:
        record, key = deletions[fault]
        del record[key]
    elif fault == "duplicate_entry":
        tracker["work_log"].append(copy.deepcopy(entry))
    elif fault == "duplicate_delivery":
        tracker["delivery_catalogue"].append(copy.deepcopy(family))
    elif fault == "duplicate_reference":
        entry["delivery_ids"].append("settings-recovery")

    with pytest.raises(ValueError):
        guided_journey.validate_progress_tracking(tracker)


@pytest.fixture
def ledger(tmp_path):
    data = write_programme_fixture(tmp_path)
    return tmp_path, tmp_path / "capability_ledger.json", data


def test_portable_fixture_uses_no_owner_records_and_passes_strict_policy(ledger):
    root, _, data = ledger
    assert "source_export" not in data
    assert not (root / ".codex").exists()
    assert all("closure_receipt" not in task for task in data["tasks"])
    task_close_check.validate_task_closure_policy(
        data, {task["id"] for task in data["tasks"]}, root
    )
    assert guided_journey.build_programme(root)["success"] is True


def _closure_evidence(root, relative_path):
    target = root / relative_path
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(f"Closure evidence for {relative_path}.\n", encoding="utf-8")
    return {
        "path": relative_path,
        "sha256": hashlib.sha256(target.read_bytes()).hexdigest(),
    }


def _complete_new_task(root, data, task_id="T801"):
    source_ledger = copy.deepcopy(data)
    task = next(item for item in data["tasks"] if item["id"] == task_id)
    assert task["state"] in {"deferred", "in_progress", "todo"}
    task["state"] = "done"
    task["closure_source_revision"] = source_ledger["ledger_revision"]
    data["ledger_revision"] = f"{source_ledger['ledger_revision']}.close-test"
    task["closure_receipt"] = f"receipts/{task_id}.json"

    next_task = next(item for item in data["tasks"] if item["id"] == "T802")
    next_task["execution"]["disposition"] = "next"
    data["completion_programme"]["current_task"] = "T802"
    data["completion_programme"]["current_next_action_id"] = "next-t802"
    data["completion_programme"]["owner_next_action"] = next_task["execution"][
        "next_action"
    ]
    data["completion_programme"]["progress_tracking"]["snapshots"][-1][
        "task_inventory"
    ] = {
        "total": len(data["tasks"]),
        **{
            state: sum(t["state"] == state for t in data["tasks"])
            for state in ("done", "in_progress", "todo", "blocked", "deferred")
        },
    }

    packet = task_close_check.make_template(source_ledger, task_id)
    for item in packet["checklist"]:
        item["status"] = "complete"
    packet.update(
        {
            "changed_paths": ["guided_journey.py", "tests/test_programme.py"],
            "observed_behavior": (
                "The programme exposes a validated task close receipt."
            ),
            "checks": [
                {
                    "name": "focused programme regression",
                    "result": "passed",
                    "evidence": [_closure_evidence(root, "close-evidence/test.txt")],
                }
            ],
            "review": {
                "disposition": "approved",
                "reviewer": "Independent test reviewer",
                "evidence": [_closure_evidence(root, "close-evidence/review.txt")],
            },
            "owner_acceptance": {
                "disposition": "not_required",
                "reason": "T502 is not one of the fixed owner outcomes.",
                "evidence": [],
            },
            "remaining_acceptance": [],
        }
    )
    receipt_path = root / task["closure_receipt"]
    receipt_path.parent.mkdir(parents=True, exist_ok=True)
    receipt_path.write_text(json.dumps(packet), encoding="utf-8")
    return task


def test_complete_programme_is_current_and_excludes_private_notes(ledger):
    root, path, data = ledger
    data["tasks"][0]["notes"] = "PRIVATE_NOTE_SENTINEL"
    path.write_text(json.dumps(data))
    before = path.read_bytes()
    result = guided_journey.build_programme(root)
    assert result["counts"]["total"] == len(data["tasks"])
    assert result["tasks"][0]["acceptance"] == data["tasks"][0]["acceptance"]
    assert result["counts"]["open"] == sum(t["state"] != "done" for t in data["tasks"])
    assert result["counts"]["in_progress"] == sum(
        t["state"] == "in_progress" for t in data["tasks"]
    )
    assert result["counts"]["deferred"] == sum(
        t["state"] == "deferred" for t in data["tasks"]
    )
    assert result["source_sha256"] == hashlib.sha256(before).hexdigest()
    assert "PRIVATE_NOTE_SENTINEL" not in json.dumps(result)
    assert path.read_bytes() == before
    data["tasks"][0]["title"] = "Changed title"
    path.write_text(json.dumps(data))
    fresh = guided_journey.build_programme(root)
    assert fresh["source_sha256"] != result["source_sha256"]
    assert fresh["tasks"][0]["title"] == "Changed title"


def test_programme_rejects_new_done_task_without_closure_receipt(
    ledger, backend, monkeypatch
):
    platform, _, _, _, _, _ = backend
    if platform != "python":
        status, result = http_fixtures._request(backend, "/api/programme")
        assert status == 501 and result["success"] is False
        return
    root, path, data = ledger
    task = next(item for item in data["tasks"] if item["id"] == "T801")
    task["state"] = "done"
    data["ledger_revision"] = f"{data['ledger_revision']}.close-test"
    next_task = next(item for item in data["tasks"] if item["id"] == "T802")
    next_task["execution"]["disposition"] = "next"
    data["completion_programme"]["current_task"] = "T802"
    data["completion_programme"]["current_next_action_id"] = "next-t802"
    data["completion_programme"]["owner_next_action"] = next_task["execution"][
        "next_action"
    ]
    data["completion_programme"]["progress_tracking"]["snapshots"][-1][
        "task_inventory"
    ] = {
        "total": len(data["tasks"]),
        **{
            state: sum(t["state"] == state for t in data["tasks"])
            for state in ("done", "in_progress", "todo", "blocked", "deferred")
        },
    }
    path.write_text(json.dumps(data))
    monkeypatch.setattr(test_server, "_base_dir", lambda: str(root))

    status, result = http_fixtures._request(backend, "/api/programme")

    assert status == 400
    assert result["success"] is False
    assert "new completed task T801 requires a valid closure receipt" in result["error"]


def test_programme_exposes_valid_new_closure_receipt_at_next_revision(
    ledger, backend, monkeypatch
):
    platform, _, _, _, _, _ = backend
    if platform != "python":
        status, result = http_fixtures._request(backend, "/api/programme")
        assert status == 501 and result["success"] is False
        return
    root, path, data = ledger
    task = _complete_new_task(root, data)
    path.write_text(json.dumps(data))

    result = guided_journey.build_programme(root)

    row = next(item for item in result["tasks"] if item["id"] == task["id"])
    assert row["state"] == "done"
    assert row["closure_receipt"] == task["closure_receipt"]
    assert row["closure_source_revision"] == task["closure_source_revision"]
    assert task["closure_source_revision"] != data["ledger_revision"]

    monkeypatch.setattr(test_server, "_base_dir", lambda: str(root))
    status, api_result = http_fixtures._request(backend, "/api/programme")

    assert status == 200
    api_row = next(item for item in api_result["tasks"] if item["id"] == task["id"])
    assert api_row["closure_receipt"] == task["closure_receipt"]
    assert api_row["closure_source_revision"] == task["closure_source_revision"]


def test_progress_refuses_missing_and_linked_evidence(tmp_path):
    tracker = valid_progress_tracking()
    evidence = tmp_path / "evidence.md"
    evidence.write_text("Explicit unit-test evidence.\n")
    for section, key in (
        ("outcomes", "current_evidence"),
        ("snapshots", "evidence_refs"),
        ("work_log", "evidence_refs"),
        ("separate_gates", "evidence_refs"),
    ):
        for entry in tracker[section]:
            entry[key] = ["evidence.md"]
    guided_journey.validate_progress_tracking(tracker, evidence_root=tmp_path)
    evidence.rename(tmp_path / "preserved.md")
    with pytest.raises(ValueError, match="evidence file is missing"):
        guided_journey.validate_progress_tracking(tracker, evidence_root=tmp_path)
    evidence.symlink_to(tmp_path / "preserved.md")
    with pytest.raises(ValueError, match="must not use linked paths"):
        guided_journey.validate_progress_tracking(tracker, evidence_root=tmp_path)


def _reopen_outcome_tasks_for_zero_acceptance_test(data, monkeypatch):
    reopened_ids = {"T707", "T708", "T709", "T710"}
    for task in data["tasks"]:
        if task["id"] in ("T707", "T708", "T709"):
            task["state"] = "in_progress"
        elif task["id"] == "T710":
            task["state"] = "todo"
    policy = data["completion_programme"]["task_closure_policy"]
    policy["baseline_completed_task_ids"] = [
        tid for tid in policy["baseline_completed_task_ids"] if tid not in reopened_ids
    ]
    for tid in reopened_ids:
        policy["baseline_acceptance_sha256_by_task"].pop(tid, None)
    digest = task_close_check.task_closure_baseline_sha256(
        policy["baseline_revision"],
        policy["baseline_completed_task_ids"],
        policy["baseline_acceptance_sha256_by_task"],
    )
    monkeypatch.setattr(
        guided_journey,
        "validate_task_closure_policy",
        lambda ledger, task_ids, repo_root: (
            task_close_check.validate_task_closure_policy(
                ledger, task_ids, repo_root, expected_baseline_digest=digest
            )
        ),
    )


def test_progress_projection_is_validated_whitelisted_and_read_only(
    ledger, monkeypatch
):
    root, path, data = ledger
    _reopen_outcome_tasks_for_zero_acceptance_test(data, monkeypatch)
    tracker = valid_progress_tracking()
    tracker["snapshots"][-1]["task_inventory"] = {
        "total": len(data["tasks"]),
        **{
            state: sum(task["state"] == state for task in data["tasks"])
            for state in ("done", "in_progress", "todo", "blocked", "deferred")
        },
    }
    data["completion_programme"]["progress_tracking"] = tracker
    path.write_text(json.dumps(data))
    before = path.read_bytes()

    result = guided_journey.build_programme(root)

    progress = result["progress"]
    assert progress["metric"]["accepted"] == 0
    assert progress["metric"]["total"] == 4
    assert progress["metric"]["percent"] == 0
    assert progress["metric"]["as_of"] == "2026-10-21"
    assert progress["comparison"]["delta_percentage_points"] == 0
    assert progress["outcomes"][0]["accepted"] is False
    assert len(progress["outcomes"]) == 4
    assert progress["snapshots"][0]["date"] == "2026-10-18"
    assert progress["snapshots"][0]["task_inventory"]["total"] == 64
    assert progress["work_log"][0]["changed_paths"] == [
        "guided_journey.py",
        "tests/test_programme.py",
    ]
    assert progress["scope_interjections"][0]["denominator_effect"].startswith(
        "No change"
    )
    assert progress["work_log"][0]["remaining_acceptance"].startswith("The four")
    assert progress["separate_gates"][0]["status"] == "open"
    assert "private_note" not in json.dumps(progress)
    assert path.read_bytes() == before


def test_progress_projection_preserves_zero_and_unknown_values(ledger, monkeypatch):
    root, path, data = ledger
    _reopen_outcome_tasks_for_zero_acceptance_test(data, monkeypatch)
    tracker = valid_progress_tracking()
    tracker["snapshots"][0].update(accepted=None, total=4, percent=None)
    tracker["comparison"].update(
        accepted_from=None,
        percent_from=None,
        accepted_to=0,
        percent_to=0,
        delta_percentage_points=None,
    )
    tracker["snapshots"][-1]["task_inventory"] = {
        "total": len(data["tasks"]),
        **{
            state: sum(task["state"] == state for task in data["tasks"])
            for state in ("done", "in_progress", "todo", "blocked", "deferred")
        },
    }
    data["completion_programme"]["progress_tracking"] = tracker
    path.write_text(json.dumps(data))

    progress = guided_journey.build_programme(root)["progress"]

    assert progress["metric"]["accepted"] == 0
    assert progress["metric"]["total"] == 4
    assert progress["metric"]["percent"] == 0
    assert progress["snapshots"][0]["accepted"] is None
    assert progress["snapshots"][0]["total"] == 4
    assert progress["comparison"]["percent_from"] is None


def _malformed_progress_fixture(change):
    tracker = valid_progress_tracking()
    first = tracker["snapshots"][0]
    work = tracker["work_log"][0]
    replacements = {
        "bad_percent": (tracker["metric"], "percent", 21),
        "bad_date": (first, "date", "2026-02-30"),
        "unsafe_evidence": (first, "evidence_refs", ["receipts/../../private.json"]),
        "bad_task_inventory": (first["task_inventory"], "done", 9),
        "bad_denominator": (tracker["metric"], "total", 5),
        "bad_comparison_delta": (tracker["comparison"], "delta_percentage_points", -10),
        "absolute_path": (work, "changed_paths", ["/tmp/private.json"]),
        "empty_work_evidence": (work, "evidence_refs", []),
        "empty_snapshot_evidence": (first, "evidence_refs", []),
        "unknown_snapshot_kind": (first, "kind", "assumed_live"),
        "owner_outcome_as_separate_gate": (
            tracker["separate_gates"][0],
            "task_id",
            "T707",
        ),
        "missing_baseline": (tracker, "snapshots", []),
    }
    deletions = {
        "missing_metric_field": (tracker["metric"], "formula"),
        "missing_count_field": (tracker["metric"], "accepted"),
        "missing_remaining_acceptance": (work, "remaining_acceptance"),
    }
    if change in replacements:
        record, key, value = replacements[change]
        record[key] = value
    elif change in deletions:
        record, key = deletions[change]
        del record[key]
    elif change == "date_order":
        tracker["snapshots"].reverse()
    elif change == "duplicate_outcome":
        tracker["outcomes"].append(copy.deepcopy(tracker["outcomes"][0]))
    elif change == "mismatched_acceptance":
        tracker["metric"].update(accepted=1, percent=25)
        tracker["snapshots"][1].update(accepted=1, percent=25)
        tracker["comparison"].update(
            accepted_to=1, percent_to=25, delta_percentage_points=25
        )
    elif change == "wrong_outcome_order":
        tracker["outcomes"].reverse()
    elif change == "stale_task_inventory":
        inventory = tracker["snapshots"][-1]["task_inventory"]
        inventory["done"] -= 1
        inventory["todo"] += 1
    elif change == "stale_comparison":
        latest = copy.deepcopy(tracker["snapshots"][-1])
        latest["date"] = "2026-10-22"
        tracker["snapshots"].append(latest)
        tracker["metric"]["as_of"] = latest["date"]
    return tracker


@pytest.mark.parametrize(
    "change",
    [
        "missing_metric_field",
        "missing_count_field",
        "bad_percent",
        "bad_date",
        "date_order",
        "duplicate_outcome",
        "unsafe_evidence",
        "absolute_path",
        "bad_comparison_delta",
        "bad_task_inventory",
        "bad_denominator",
        "mismatched_acceptance",
        "wrong_outcome_order",
        "missing_remaining_acceptance",
        "empty_work_evidence",
        "empty_snapshot_evidence",
        "unknown_snapshot_kind",
        "stale_task_inventory",
        "stale_comparison",
        "owner_outcome_as_separate_gate",
        "missing_baseline",
    ],
)
def test_malformed_progress_is_refused(ledger, change):
    root, path, data = ledger
    tracker = _malformed_progress_fixture(change)
    data["completion_programme"]["progress_tracking"] = tracker
    path.write_text(json.dumps(data))

    with pytest.raises(ValueError):
        guided_journey.build_programme(root)


@pytest.mark.parametrize(
    "change", ["duplicate", "current_missing", "bad_state", "bad_deps"]
)
def test_invalid_plan_is_refused_instead_of_showing_empty_or_success(ledger, change):
    root, path, original = ledger
    data = copy.deepcopy(original)
    if change == "duplicate":
        data["tasks"].append(copy.deepcopy(data["tasks"][0]))
    elif change == "current_missing":
        data["completion_programme"]["current_task"] = "UNKNOWN"
    elif change == "bad_state":
        data["tasks"][0]["state"] = "ready"
    else:
        data["tasks"][0]["depends_on"] = "not a list"
    path.write_text(json.dumps(data))
    with pytest.raises(ValueError):
        guided_journey.build_programme(root)


def test_linked_ledger_is_refused(ledger):
    root, path, _ = ledger
    target = root / "other.json"
    path.rename(target)
    path.symlink_to(target)
    with pytest.raises(ValueError, match="Linked"):
        guided_journey.build_programme(root)


def test_programme_http_is_read_only_and_fallback_honest(backend, ledger, monkeypatch):
    platform, url, token, _, _, _ = backend
    monkeypatch.setattr(test_server, "_base_dir", lambda: str(ledger[0]))
    code, result = http_fixtures._request(backend, "/api/programme")
    if platform == "powershell":
        assert code == 501 and result["success"] is False
        return
    assert code == 200 and result["success"] is True
    assert result["read_only"] is True
    assert result["counts"]["total"] == len(result["tasks"])
    assert all("notes" not in task for task in result["tasks"])
    request = urllib.request.Request(
        url + "/api/programme",
        data=b"{}",
        headers={"X-AnisGuard-Token": token, "Content-Type": "application/json"},
    )
    with pytest.raises(urllib.error.HTTPError) as error:
        urllib.request.urlopen(request, timeout=10)
    assert error.value.code == 400
    body = json.loads(error.value.read().decode("utf-8"))
    assert body["success"] is False
