"""Safe activity projection and visibility; no provider or desktop sessions."""

import json
from pathlib import Path

import pytest

from anisguard.liaison import liaison_activity_viewer as viewer


def packet_reader(root, station=None, records=None):
    def read(module, repo):
        assert Path(repo) == root
        if module == "liaison_station":
            return {
                "repo_scope": str(root),
                "objectives": [],
                "events": [],
                "worker_active": False,
                **(station or {}),
            }
        return {"repo_scope": str(root), "records": (records or {}).get(module, [])}

    return read


def record(state="completed"):
    return {
        "state": state,
        "updated_at": "2026-11-13T01:02:03Z",
        "envelope": {
            "request_id": "request-a",
            "task_id": "task-a",
            "lead": "codex",
            "model": "gpt-test",
            "brief": "SECRET_BRIEF",
            "token": "SECRET_KEY",
        },
        "result": {"answer": "SECRET_ANSWER"},
        "approval": {"details": {"command": "SECRET_COMMAND"}},
    }


def test_projection_omits_private_content(tmp_path):
    snapshot = viewer.collect_snapshot(
        tmp_path, packet_reader(tmp_path, records={"liaison_host": [record()]})
    )
    encoded = json.dumps(snapshot)
    assert "SECRET" not in encoded
    assert snapshot["rows"][0]["source"] == "Direct journal"
    assert snapshot["rows"][0]["state"] == "completed"
    assert snapshot["station_active"] is False


def test_station_and_direct_job_deduplicate(tmp_path):
    station = {
        "worker_active": True,
        "objectives": [
            {
                "objective_id": "objective-a",
                "workers": [
                    {
                        "execution_provider": "codex",
                        "request_id": "request-a",
                        "task_id": "task-a",
                        "state": "reserved",
                        "host_state": "running",
                    }
                ],
            }
        ],
    }
    value = viewer.collect_snapshot(
        tmp_path,
        packet_reader(tmp_path, station, {"liaison_host": [record("running")]}),
    )
    assert len(value["rows"]) == 1
    assert value["rows"][0]["source"] == "Station"
    assert value["station_active"]


@pytest.mark.parametrize("objective_state", ["paused", "stopped", "expired", "armed"])
def test_undispatched_steps_follow_station_controls(tmp_path, objective_state):
    workers = [
        {"request_id": "pending", "state": "pending", "execution_provider": "codex"},
        {
            "request_id": "finished",
            "state": "completed",
            "host_state": "completed",
            "execution_provider": "codex",
        },
    ]
    station = {
        "worker_active": True,
        "objectives": [
            {"objective_id": "objective", "state": objective_state, "workers": workers}
        ],
    }
    value = viewer.collect_snapshot(tmp_path, packet_reader(tmp_path, station))
    states = {row["request"]: row["state"] for row in value["rows"]}
    assert states == {
        "pending": "pending" if objective_state == "armed" else objective_state,
        "finished": "completed",
    }


def test_error_details_not_leaked_and_other_sources_continue(tmp_path):
    safe = packet_reader(tmp_path, records={"liaison_host": [record()]})

    def read(module, repo):
        if module == "liaison_station":
            raise ValueError("secret-token and confidential path")
        return safe(module, repo)

    value = viewer.collect_snapshot(tmp_path, read)
    assert value["errors"] == ["Station unavailable; activity cannot be verified"]
    assert len(value["rows"]) == 1
    assert "secret-token" not in json.dumps(value)


def test_wrong_scope_refused(tmp_path):
    value = viewer.collect_snapshot(tmp_path, lambda *_: {"repo_scope": "/different"})
    assert len(value["errors"]) == 4
    assert not value["rows"]


def test_untrusted_labels_are_plain_and_bounded(tmp_path):
    row = record()
    row["envelope"]["model"] = "<img src='remote'>"
    row["envelope"]["lead"] = "x" * 1000
    row["state"] = "made-up-success"
    value = viewer.collect_snapshot(
        tmp_path, packet_reader(tmp_path, records={"liaison_host": [row]})
    )
    assert value["rows"][0]["model"] == "unverified"
    assert value["rows"][0]["lead"] == "unverified"
    assert value["rows"][0]["state"] == "unknown"


def test_bounded_projection_reports_omissions(tmp_path):
    value = viewer.collect_snapshot(
        tmp_path,
        packet_reader(
            tmp_path, records={"liaison_host": [record() for _ in range(50)]}
        ),
    )
    assert len(value["rows"]) == viewer.MAX_ROWS
    assert value["omitted"] == 26


def test_visibility_requires_station_transition_and_respects_hide():
    state = viewer.AutoVisibility(True)
    assert state.observe({"project": ["first"]})
    assert not state.observe({"project": None})
    assert not state.observe({"project": ["first"]})
    assert state.observe({"project": ["first", "second"]})
    assert not state.observe({"project": []})
    assert state.observe({"project": ["first"]})
    state.enabled = False
    assert not state.observe({"project": []})
    assert not state.observe({"project": ["first"]})


def test_observer_tracks_work_and_public_requests_without_approval_details(tmp_path):
    station = {
        "worker_active": True,
        "objectives": [
            {
                "objective_id": "objective-a",
                "state": "armed",
                "workers": [
                    {
                        "execution_provider": "codex",
                        "request_id": "request-a",
                        "state": "completed",
                        "approval": {"command": "SECRET_COMMAND"},
                        "review_pending": True,
                    }
                ],
            }
        ],
        "events": [
            {
                "event": "dispatch-reserved",
                "objective_id": "objective-a",
                "request_id": "request-a",
            }
        ],
    }
    read = packet_reader(tmp_path, station)
    visibility = viewer.AutoVisibility(True)
    idle = viewer.collect_snapshot(tmp_path, read)
    assert idle["station_active"] and not idle["working_objectives"]
    assert not visibility.observe({str(tmp_path): idle["working_objectives"]})

    station["objectives"][0]["state"] = "awaiting-review"
    station["objectives"].append(
        {"objective_id": "objective-b", "state": "working", "workers": []}
    )
    busy = viewer.collect_snapshot(tmp_path, read)
    assert busy["working_objectives"] == ["objective-b"]
    assert visibility.observe({str(tmp_path): busy["working_objectives"]})
    assert busy["rows"][0]["review_pending"]
    assert busy["rows"][0]["approval_available"]
    assert busy["events"][0]["request"] == "request-a"
    assert "SECRET" not in json.dumps(busy)

    station["objectives"][1].update(state="paused", execution_state="working")
    paused = viewer.collect_snapshot(tmp_path, read)
    assert not visibility.observe({str(tmp_path): paused["working_objectives"]})
    del station["objectives"][1]["execution_state"]
    station["objectives"][1]["state"] = "completed"
    idle = viewer.collect_snapshot(tmp_path, read)
    assert not visibility.observe({str(tmp_path): idle["working_objectives"]})
    station["objectives"][1]["state"] = "working"
    busy = viewer.collect_snapshot(tmp_path, read)
    assert visibility.observe({str(tmp_path): busy["working_objectives"]})


def test_empty_repo_snapshot_does_not_create_files(tmp_path):
    before = sorted(str(p) for p in tmp_path.rglob("*"))
    value = viewer.collect_snapshot(tmp_path)
    assert value["rows"] == []
    assert sorted(str(p) for p in tmp_path.rglob("*")) == before


def test_invalid_directory_refused(tmp_path):
    with pytest.raises((ValueError, FileNotFoundError)):
        viewer.collect_snapshot(tmp_path / "missing")


def test_live_station_row_not_displaced_by_old_history(tmp_path):
    station = {
        "worker_active": True,
        "objectives": [
            {
                "objective_id": "objective-a",
                "workers": [
                    {
                        "execution_provider": "codex",
                        "request_id": "live-request",
                        "task_id": "live-task",
                        "state": "reserved",
                        "host_state": "running",
                    }
                ],
            }
        ],
    }
    value = viewer.collect_snapshot(
        tmp_path,
        packet_reader(
            tmp_path, station, {"liaison_antigravity": [record() for _ in range(40)]}
        ),
    )
    assert len(value["rows"]) == viewer.MAX_ROWS
    assert value["rows"][0]["request"] == "live-request"
    assert value["omitted"] == 17


def test_review_request_survives_a_full_viewer(tmp_path):
    workers = [
        {
            "request_id": f"running-{i}",
            "state": "running",
            "execution_provider": "codex",
        }
        for i in range(viewer.MAX_ROWS)
    ]
    workers.append(
        {"request_id": "review-me", "state": "completed", "review_pending": True}
    )
    station = {
        "worker_active": True,
        "objectives": [{"objective_id": "objective", "workers": workers}],
    }
    value = viewer.collect_snapshot(tmp_path, packet_reader(tmp_path, station))
    assert value["rows"][0]["request"] == "review-me"
    assert value["omitted"] == 1


def test_main_watch_argument_dispatches_terminal_watch(tmp_path, monkeypatch):
    called = {}

    def fake_watch(repo_path, interval=2.0):
        called["repo_path"] = repo_path
        called["interval"] = interval
        return 0

    monkeypatch.setattr(viewer, "run_terminal_watch", fake_watch)
    ret = viewer.main(["--repo", str(tmp_path), "--watch", "--interval", "1.5"])
    assert ret == 0
    assert called["repo_path"] == str(tmp_path.resolve())
    assert called["interval"] == 1.5


def test_run_terminal_watch_handles_keyboard_interrupt(tmp_path, monkeypatch):
    # Simulate single cycle then KeyboardInterrupt
    calls = []

    def fake_collect(repo):
        calls.append(repo)
        raise KeyboardInterrupt()

    monkeypatch.setattr(viewer, "collect_snapshot", fake_collect)
    ret = viewer.run_terminal_watch(str(tmp_path), interval=0.01)
    assert ret == 0
    assert len(calls) == 1


def test_terminal_activity_shows_observed_station_counts(tmp_path, monkeypatch, capsys):
    snapshot = {
        "station_active": True,
        "working_objectives": ["one"],
        "rows": [
            {"state": "running", "task": "one", "model": "test", "provider": "codex"},
            {"state": "awaiting-approval", "task": "two", "approval_available": True},
            {"state": "awaiting-review", "task": "three", "review_pending": True},
        ],
    }
    observed = iter([snapshot])

    def collect(_repo):
        try:
            return next(observed)
        except StopIteration:
            raise KeyboardInterrupt from None

    monkeypatch.setattr(viewer, "collect_snapshot", collect)
    assert viewer.run_terminal_watch(tmp_path, interval=0) == 0
    output = capsys.readouterr().out
    assert "Active" in output
    assert all(label in output for label in ("WORKING:", "APPROVALS:", "REVIEWS:"))
    assert "VU-LOAD" not in output and "PASS" not in output
