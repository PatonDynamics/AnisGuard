"""Inert Antigravity admission and recovery across coordinator transfers."""

import copy

import pytest

import liaison
from anisguard.liaison import liaison_antigravity as ag
from tests.test_liaison import start, submit, update
from tests.test_liaison_antigravity import _output


@pytest.fixture
def coordinated(tmp_path, monkeypatch):
    (tmp_path / "evidence.txt").write_text("Bounded fixture evidence.\n")
    now = liaison._now()
    start(tmp_path, now=now, coordinator_contract=1)
    submit(tmp_path, now=now, declared_files=["evidence.txt"], coordinator_generation=1)
    update(
        tmp_path,
        "claim_task",
        now=now,
        actor="worker",
        client="antigravity",
        task_id="task-a",
    )
    monkeypatch.setattr(
        ag,
        "_executable",
        lambda: {"path": "/fixture/agy", "sha256": "a" * 64, "version": "1.4.2"},
    )
    request = {
        "repo_scope": str(tmp_path),
        "session_id": "run-one",
        "task_id": "task-a",
        "request_id": "ag-request",
        "lead": "worker",
        "allowed_paths": ["evidence.txt"],
        "owner_start_ack": ag.START_ACK,
        "model": "gemini-3.8-flash-low",
        "effort": "low",
        "timeout_seconds": 30,
        "output_max_bytes": 512,
    }
    return tmp_path, ag.prepare(tmp_path, request)


def transfer(repo):
    return update(
        repo,
        "transfer_coordinator",
        now=liaison._now(),
        coordinator_generation=1,
        next_actor="planner",
        next_client="peerworkstation",
        handoff_summary="Preserve the admitted worker and original objective",
    )


def execute(repo, packet):
    return ag.start(repo, packet, packet["preview"]["preview_id"])


def test_stale_or_missing_binding_cannot_admit(coordinated, monkeypatch):
    repo, packet = coordinated
    monkeypatch.setattr(ag, "_run", lambda *args: pytest.fail("Unexpected provider"))
    missing = copy.deepcopy(packet)
    del missing["envelope"]["coordinator_binding"]
    missing["preview"] = ag._preview(missing["envelope"])
    with pytest.raises(ag.TransportError, match="drifted"):
        execute(repo, missing)
    transfer(repo)
    with pytest.raises(ag.TransportError, match="drifted"):
        execute(repo, packet)
    assert not (repo / ag.JOURNAL_RELATIVE).exists()


def test_admitted_work_can_complete_and_be_reviewed_after_transfer(
    coordinated, monkeypatch
):
    repo, packet = coordinated
    calls = []

    def run(envelope, frame, cancelled):
        calls.append(envelope["request_id"])
        assert ag.inspect(repo, "ag-request")["records"][0]["dispatch_reserved"]
        assert not (repo / liaison.LOCK_RELATIVE).exists()
        transfer(repo)
        assert not cancelled()
        return ag.Execution("exited", _output(), 0, True, False, True)

    monkeypatch.setattr(ag, "_run", run)
    result = execute(repo, packet)["records"][0]
    assert result["state"] == "completed"
    assert result["result"]["board_reporting_eligible"]
    assert (
        ag.result_for_review(repo, "ag-request")["result"]["answer"] == "Exact result."
    )
    assert calls == ["ag-request"]


def test_reservation_excludes_transfer_and_unknown_lock_is_preserved(
    coordinated, monkeypatch
):
    repo, packet = coordinated
    store = ag._store
    observed = []

    def checked_store(repo, records, prior):
        if prior is None:
            assert (repo / liaison.LOCK_RELATIVE).exists()
            with pytest.raises(liaison.LiaisonError, match="busy"):
                transfer(repo)
            observed.append(True)
        return store(repo, records, prior)

    monkeypatch.setattr(ag, "_store", checked_store)
    monkeypatch.setattr(ag, "_run", lambda *args: ag.Execution("timed-out"))
    execute(repo, packet)
    assert observed == [True]
    assert not (repo / liaison.LOCK_RELATIVE).exists()


def test_unknown_lock_refuses_new_admission(coordinated, monkeypatch):
    repo, packet = coordinated
    marker = repo / liaison.LOCK_RELATIVE
    marker.write_bytes(b"unknown owner")
    monkeypatch.setattr(ag, "_run", lambda *args: pytest.fail("Unexpected provider"))
    with pytest.raises(ag.TransportError, match="Board busy"):
        execute(repo, packet)
    assert marker.read_bytes() == b"unknown owner"
    assert not (repo / ag.JOURNAL_RELATIVE).exists()


def test_source_drift_still_refused_after_admission(coordinated, monkeypatch):
    repo, packet = coordinated

    def run(envelope, frame, cancelled):
        transfer(repo)
        (repo / "evidence.txt").write_text("Changed source")
        cancelled()
        pytest.fail("Source drift allowed launch")

    monkeypatch.setattr(ag, "_run", run)
    result = execute(repo, packet)["records"][0]
    assert result["state"] == "failed"
    assert result["failure"]["code"] == "board-drift-before-provider-start"


def test_uncertain_admitted_job_is_not_retried_after_transfer(coordinated, monkeypatch):
    repo, packet = coordinated
    monkeypatch.setattr(ag, "_run", lambda *args: ag.Execution("timed-out"))
    execute(repo, packet)
    transfer(repo)
    with pytest.raises(ag.TransportError, match="reserved"):
        execute(repo, packet)
    assert (
        ag.inspect(repo, "ag-request")["records"][0]["state"]
        == "reconciliation-required"
    )


def test_admitted_validation_ignores_transfer_writer_marker(coordinated, monkeypatch):
    repo, packet = coordinated

    def run(envelope, frame, cancelled):
        with liaison.working_set._transaction_lock(
            repo / liaison.LOCK_RELATIVE, "in-flight-transfer"
        ):
            assert not cancelled()
        return ag.Execution("exited", _output(), 0, True, False, True)

    monkeypatch.setattr(ag, "_run", run)
    assert execute(repo, packet)["records"][0]["state"] == "completed"


def test_transfer_between_admitted_snapshots_preserves_job(coordinated, monkeypatch):
    repo, packet = coordinated
    original = ag._authorization
    calls = []

    def authorization(*args, **kwargs):
        result = original(*args, **kwargs)
        if calls == ["armed"]:
            calls.append("transferred")
            transfer(repo)
        return result

    def run(envelope, frame, cancelled):
        calls.append("armed")
        assert not cancelled()
        return ag.Execution("exited", _output(), 0, True, False, True)

    monkeypatch.setattr(ag, "_authorization", authorization)
    monkeypatch.setattr(ag, "_run", run)
    record = execute(repo, packet)["records"][0]
    assert record["state"] == "completed"
    assert record["result"]["board_reporting_eligible"]
    assert calls == ["armed", "transferred"]
