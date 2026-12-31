"""Inert Codex dispatch admission ordered against explicit lead transfers."""

from __future__ import annotations

import copy

import pytest

import liaison
from anisguard.liaison import liaison_adapter as adapter
from anisguard.liaison import liaison_host as host
from tests.test_liaison_adapter import Transports
from tests.test_liaison_host import FakeCodex, execution, update


@pytest.fixture
def coordinated_agenda(tmp_path):
    (tmp_path / "proof.txt").write_text("inert source evidence\n")
    binary = tmp_path / "inert-binary-identity"
    binary.write_text("FakeCodex does not execute this identity")
    binary.chmod(0o700)
    update(
        tmp_path,
        "start_session",
        goal="Preserve one objective across leads",
        owner_start_ack=liaison.START_ATTESTATION,
        coordinator_contract=1,
    )
    update(
        tmp_path,
        "submit_task",
        task_id="task-a",
        title="Bounded response",
        brief="Reply with a short inert proof",
        success_condition="Review answer",
        declared_files=["proof.txt"],
        depends_on=[],
        coordinator_generation=1,
    )
    update(
        tmp_path,
        "claim_task",
        actor="worker",
        client="codex",
        task_id="task-a",
        lease_seconds=600,
        files=["proof.txt"],
    )
    request = {
        "request_id": "request-a",
        "repo_scope": str(tmp_path),
        "session_id": "session-a",
        "task_id": "task-a",
        "lead": "codex",
        "allowed_paths": ["proof.txt"],
        "owner_start_ack": host.START_ACK,
        "model": "requested-model",
        "effort": "high",
        "timeout_seconds": 10,
        "output_max_bytes": 1024,
    }
    packet = adapter.prepare(
        tmp_path,
        request,
        codex_path=str(binary),
        _transport_factory=Transports(FakeCodex(tmp_path)),
    )
    return tmp_path, packet


def transfer(repo):
    return update(
        repo,
        "transfer_coordinator",
        coordinator_generation=1,
        next_actor="new-lead",
        next_client="peerworkstation",
        handoff_summary="Keep original objective and running worker",
    )


def run(repo, packet, fake):
    return host.start(
        repo,
        packet["envelope"],
        packet["preview"]["preview_id"],
        _transport_factory=lambda *args: fake,
    )


def test_preparation_captures_role_separately_from_model(coordinated_agenda):
    _, packet = coordinated_agenda
    assert packet["envelope"]["coordinator_binding"] == {
        "schema_version": 1,
        "actor": "origin",
        "client": "antigravity",
        "generation": 1,
    }
    assert packet["envelope"]["model"] == "requested-model"


def test_unbound_legacy_envelope_cannot_dispatch_opted_in_session(coordinated_agenda):
    repo, packet = coordinated_agenda
    envelope = copy.deepcopy(packet["envelope"])
    del envelope["coordinator_binding"]
    with pytest.raises(host.HostError, match="Coordinator binding"):
        host.preview_start(repo, envelope)


def test_transfer_refuses_old_prepared_packet_before_transport(coordinated_agenda):
    repo, packet = coordinated_agenda
    transfer(repo)
    fake = FakeCodex(repo)
    with pytest.raises(host.HostError, match="Coordinator binding"):
        run(repo, packet, fake)
    assert fake.calls == []


def test_transfer_during_thread_start_prevents_turn_admission(coordinated_agenda):
    repo, packet = coordinated_agenda

    class TransferBeforeAdmission(FakeCodex):
        def request(self, method, params, on_event=None):
            result = super().request(method, params, on_event)
            if method == "thread/start":
                transfer(repo)
            return result

    fake = TransferBeforeAdmission(repo)
    run(repo, packet, fake)
    assert not any(method == "turn/start" for method, _ in fake.calls)
    assert execution(repo)["dispatch_reserved"] is False


def test_admitted_job_survives_transfer_and_remains_reviewable(coordinated_agenda):
    repo, packet = coordinated_agenda

    class TransferAfterAdmission(FakeCodex):
        def start_turn(self, params, on_event):
            assert execution(repo)["dispatch_reserved"] is True
            transfer(repo)
            return super().start_turn(params, on_event)

    fake = TransferAfterAdmission(repo)
    result = run(repo, packet, fake)
    assert result["records"][0]["state"] == "completed"
    assert sum(method == "turn/start" for method, _ in fake.calls) == 1
    assert host.result_for_review(repo, "request-a")["result"]


def test_reservation_holds_board_lock_and_releases_it(coordinated_agenda, monkeypatch):
    repo, packet = coordinated_agenda
    original = host._change
    observed = []

    def checked_change(*args, **kwargs):
        if kwargs.get("dispatch_reserved") is True:
            assert (repo / liaison.LOCK_RELATIVE).exists()
            with pytest.raises(liaison.LiaisonError, match="busy"):
                transfer(repo)
            observed.append(True)
        return original(*args, **kwargs)

    monkeypatch.setattr(host, "_change", checked_change)
    result = run(repo, packet, FakeCodex(repo))
    assert result["records"][0]["state"] == "completed"
    assert observed == [True]
    assert not (repo / liaison.LOCK_RELATIVE).exists()


def test_lost_result_recovers_original_job_after_transfer(coordinated_agenda):
    repo, packet = coordinated_agenda
    run(repo, packet, FakeCodex(repo, behavior="unknown"))
    transfer(repo)
    turn = {
        "id": "turn-a",
        "status": "completed",
        "items": [
            {
                "id": "user-a",
                "type": "userMessage",
                "clientId": "request-a",
                "content": [],
            },
            {"id": "answer-a", "type": "agentMessage", "text": "Recovered answer"},
        ],
    }
    follow = FakeCodex(repo, turns=[turn])
    result = host.reconcile(repo, "request-a", _transport_factory=lambda *args: follow)
    assert result["records"][0]["state"] == "completed"
    assert "turn/start" not in dict(follow.calls)


def test_unknown_board_lock_refuses_admission_without_removing_it(coordinated_agenda):
    repo, packet = coordinated_agenda

    class StaleLock(FakeCodex):
        def request(self, method, params, on_event=None):
            result = super().request(method, params, on_event)
            if method == "thread/start":
                (repo / liaison.LOCK_RELATIVE).write_bytes(b"unknown owner preserved")
            return result

    fake = StaleLock(repo)
    run(repo, packet, fake)
    assert not execution(repo)["dispatch_reserved"]
    assert "turn/start" not in dict(fake.calls)
    assert (repo / liaison.LOCK_RELATIVE).read_bytes() == b"unknown owner preserved"
