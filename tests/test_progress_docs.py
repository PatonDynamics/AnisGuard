from __future__ import annotations

import copy

import pytest

from scripts import generate_capability_docs
from tests import programme_fixture

portable_ledger = programme_fixture.portable_ledger


def test_work_plan_renders_validated_progress_records_from_the_ledger(portable_ledger):
    ledger = portable_ledger
    programme = ledger["completion_programme"]
    tracker = programme["progress_tracking"]
    tracker["snapshots"][0]["note"] = "Rebuilt from the preserved dated receipt."
    rendered = generate_capability_docs.render_todo(ledger)
    progress = "\n".join(
        generate_capability_docs.render_progress_tracking(programme, ledger["tasks"])
    )

    assert "#### Dated snapshots" in progress
    assert tracker["snapshots"][0]["kind"] in progress
    assert "Rebuilt from the preserved dated receipt." in progress
    assert "Retrospective reconstruction:" in progress
    assert "#### Dated work log" in progress
    assert "Recent verified work" not in progress
    assert tracker["work_log"][-1]["summary"] in progress
    assert tracker["work_log"][-1]["verification"] in progress
    assert tracker["work_log"][-1]["remaining_acceptance"] in progress
    for outcome in tracker["outcomes"]:
        assert outcome["task_id"] in progress
        for evidence in outcome["current_evidence"]:
            assert f"`{evidence}`" in progress
    for interjection in tracker["scope_interjections"]:
        assert interjection["request"] in progress
        assert interjection["denominator_effect"] in progress
    for gate in tracker["separate_gates"]:
        assert gate["task_id"] in progress
        assert gate["reason"] in progress
        assert gate["next_proof"] in progress
    assert tracker["snapshots"][0]["date"] in progress
    assert tracker["snapshots"][-1]["date"] in progress
    assert (
        rendered.count("Task-card inventory (bookkeeping only, not build progress)")
        == 1
    )


@pytest.mark.parametrize(
    ("mutate", "message"),
    [
        (
            lambda tracker: tracker["metric"].update(total=5),
            "fixed T707-T710 outcome denominator",
        ),
        (
            lambda tracker: tracker["snapshots"][0].update(date="not-a-date"),
            "YYYY-MM-DD",
        ),
        (
            lambda tracker: tracker["outcomes"].pop(),
            "must list T707, T708, T709, and T710 in order",
        ),
        (
            lambda tracker: tracker["work_log"][0].update(
                evidence_refs=["docs/progress/nonexistent-evidence.json"]
            ),
            "evidence file is missing",
        ),
    ],
)
def test_work_plan_refuses_malformed_progress_tracking(
    mutate, message, portable_ledger
):
    ledger = portable_ledger
    ledger = copy.deepcopy(ledger)
    mutate(ledger["completion_programme"]["progress_tracking"])

    with pytest.raises(ValueError, match=message):
        generate_capability_docs.render_todo(ledger)


def test_missing_progress_record_remains_explicit(portable_ledger):
    ledger = portable_ledger
    del ledger["completion_programme"]["progress_tracking"]

    rendered = generate_capability_docs.render_todo(ledger)

    assert "No dated progress record is present in the canonical ledger." in rendered


def test_generated_tracking_groups_shared_behavior_and_preserves_qualification(
    portable_ledger,
):
    from tests.test_programme import typed_progress_tracking

    ledger = portable_ledger
    tracker = typed_progress_tracking()
    tracker["outcomes"] = copy.deepcopy(
        ledger["completion_programme"]["progress_tracking"]["outcomes"]
    )
    tracker["metric"] = copy.deepcopy(
        ledger["completion_programme"]["progress_tracking"]["metric"]
    )
    tracker["snapshots"][-1] = copy.deepcopy(
        ledger["completion_programme"]["progress_tracking"]["snapshots"][-1]
    )
    tracker["comparison"] = copy.deepcopy(
        ledger["completion_programme"]["progress_tracking"]["comparison"]
    )
    second = copy.deepcopy(tracker["work_log"][0])
    second.update(entry_id="work-002", record_kind="verification")
    tracker["work_log"].append(second)
    ledger["completion_programme"]["progress_tracking"] = tracker

    rendered = "\n".join(
        generate_capability_docs.render_progress_tracking(
            ledger["completion_programme"], ledger["tasks"]
        )
    )

    assert "#### What changed" in rendered
    assert rendered.count("**Settings recovery**") == 1
    assert tracker["delivery_catalogue"][0]["boundary"] in rendered
    assert "Implementation and repair: 1" in rendered
    assert "Verification only: 1" in rendered
    assert "Distinct behavior groups: 1" in rendered
