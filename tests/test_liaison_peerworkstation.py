"""Inert subprocess peer; no Electron, credentials, network or providers."""

import copy
import json
import subprocess
import sys
from contextlib import contextmanager
from datetime import timedelta

import pytest

import liaison
from anisguard.liaison import liaison_peerworkstation as peer
from anisguard.liaison import liaison_station as station
from tests.test_liaison import start, submit, update

FAKE = r"""
import json,sys
from pathlib import Path
root=Path(sys.argv[1]); m=json.load(sys.stdin); p=root/'peer.json'
r=json.loads(p.read_text()) if p.exists() else None
op=m['operation']
if op=='accept':
 if r is None:r={'version':1,'request':m['request'],'state':'accepted'}
 elif r['request']!=m['request']:raise RuntimeError('conflict')
elif op=='run':
 if r['state']!='accepted':raise RuntimeError('no retry')
 marker=root/'calls'
 marker.write_text(marker.read_text()+'x' if marker.exists() else 'x')
 r['state']='completed'
 r['result']={'text':'Offline peer answer.','observedModel':'fake-observed'}
elif op=='cancel':
 if r and r['state']=='accepted':r['state']='cancelled-before-send'
elif op!='get':raise RuntimeError('unsupported')
if r is not None:p.write_text(json.dumps(r))
print(json.dumps({'version':1,'ok':True,'record':r,'executionAvailable':True}))
"""


@pytest.fixture
def prepared(tmp_path):
    (tmp_path / "evidence.txt").write_text("Bounded evidence.\n")
    now = liaison._now()
    start(tmp_path, now=now, coordinator_contract=1)
    submit(tmp_path, now=now, declared_files=["evidence.txt"], coordinator_generation=1)
    update(
        tmp_path,
        "claim_task",
        now=now,
        actor="worker",
        client="peerworkstation",
        task_id="task-a",
    )
    request = {
        "repo_scope": str(tmp_path),
        "session_id": "run-one",
        "task_id": "task-a",
        "request_id": "peer-one",
        "lead": "worker",
        "allowed_paths": ["evidence.txt"],
        "owner_start_ack": peer.START_ACK,
        "model": "deepseek-flash",
        "effort": "none",
        "timeout_seconds": 5,
        "output_max_bytes": 512,
    }
    return tmp_path, peer.prepare(tmp_path, request)


def transfer(repo):
    update(
        repo,
        "transfer_coordinator",
        now=liaison._now(),
        coordinator_generation=1,
        next_actor="planner",
        next_client="peerworkstation",
        handoff_summary="Preserve admitted jobs",
    )


def connect_fixture(repo, monkeypatch, hook=None):
    directory = repo / "inert-peer"
    directory.mkdir()
    calls = []

    class Fake:
        def request(self, message):
            calls.append(message["operation"])
            result = subprocess.run(
                [sys.executable, "-c", FAKE, str(directory)],
                input=json.dumps(message),
                text=True,
                capture_output=True,
                timeout=2,
                env={},
            )
            if result.returncode:
                raise peer.TransportError("fixture reply unavailable")
            response = json.loads(result.stdout)
            if hook:
                hook(message, response)
            return response

    @contextmanager
    def connect(env, **_options):
        yield Fake()

    monkeypatch.setattr(peer, "_connect", connect)
    return directory, calls


def execute(repo, packet):
    return peer.start(repo, packet, packet["preview"]["preview_id"])


def test_peer_success_no_duplicate_and_review(prepared, monkeypatch):
    repo, packet = prepared
    directory, calls = connect_fixture(repo, monkeypatch)
    row = execute(repo, packet)["records"][0]
    assert row["state"] == "completed"
    assert row["result"]["board_reporting_eligible"]
    assert row["model_metadata"] == {
        "requested_model": "deepseek-flash",
        "observed_model": "fake-observed",
    }
    assert (
        peer.result_for_review(repo, "peer-one")["result"]["answer"]
        == "Offline peer answer."
    )
    with pytest.raises(peer.TransportError, match="reserved"):
        execute(repo, packet)
    peer.reconcile(repo, "peer-one")
    assert (directory / "calls").read_text() == "x"
    assert calls == ["accept", "run", "get"]


def test_missing_stale_coordinator_and_unknown_board_lock_refuse(prepared, monkeypatch):
    repo, packet = prepared
    monkeypatch.setattr(peer, "_connect", lambda env: pytest.fail("no peer"))
    missing = copy.deepcopy(packet)
    del missing["envelope"]["coordinator_binding"]
    with pytest.raises(liaison.LiaisonError):
        execute(repo, missing)
    lock = repo / liaison.LOCK_RELATIVE
    lock.write_text("unknown")
    with pytest.raises(liaison.LiaisonError):
        execute(repo, packet)
    assert lock.read_text() == "unknown"
    lock.unlink()  # test-owned marker only
    transfer(repo)
    with pytest.raises(liaison.LiaisonError, match="drifted"):
        execute(repo, packet)
    assert not (repo / peer.JOURNAL_RELATIVE).exists()


def test_transfer_after_admission_preserves_execution(prepared, monkeypatch):
    repo, packet = prepared

    def hook(message, response):
        if message["operation"] == "accept":
            assert peer.inspect(repo, "peer-one")["records"][0]["dispatch_reserved"]
            assert not (repo / liaison.LOCK_RELATIVE).exists()
            transfer(repo)

    directory, _ = connect_fixture(repo, monkeypatch, hook)
    assert execute(repo, packet)["records"][0]["state"] == "completed"
    assert peer.result_for_review(repo, "peer-one")["result"][
        "board_reporting_eligible"
    ]
    assert (directory / "calls").read_text() == "x"


def test_lost_run_reply_recovers_get_only(prepared, monkeypatch):
    repo, packet = prepared
    lost = [False]

    def hook(message, response):
        if message["operation"] == "run" and not lost[0]:
            lost[0] = True
            raise peer.TransportError("lost acknowledgement")

    directory, calls = connect_fixture(repo, monkeypatch, hook)
    assert execute(repo, packet)["records"][0]["state"] == "reconciliation-required"
    assert peer.reconcile(repo, "peer-one")["records"][0]["state"] == "completed"
    assert calls == ["accept", "run", "get"]
    assert (directory / "calls").read_text() == "x"


def test_cancel_after_accept_prevents_send(prepared, monkeypatch):
    repo, packet = prepared

    def hook(message, response):
        if message["operation"] == "accept":
            peer.cancel(repo, "peer-one")

    directory, calls = connect_fixture(repo, monkeypatch, hook)
    assert execute(repo, packet)["records"][0]["state"] == "cancelled"
    assert "run" not in calls
    assert not (directory / "calls").exists()


def test_peer_identity_mismatch_never_replayed(prepared, monkeypatch):
    repo, packet = prepared

    def hook(message, response):
        response["record"]["request"]["requestedModel"] = "wrong"

    _, calls = connect_fixture(repo, monkeypatch, hook)
    assert execute(repo, packet)["records"][0]["state"] == "reconciliation-required"
    assert calls == ["accept"]
    with pytest.raises(peer.TransportError):
        execute(repo, packet)


def test_source_drift_before_reservation_refused(prepared, monkeypatch):
    repo, packet = prepared
    (repo / "evidence.txt").write_text("Changed")
    monkeypatch.setattr(peer, "_connect", lambda env: pytest.fail("no peer"))
    with pytest.raises(liaison.LiaisonError):
        execute(repo, packet)
    assert not (repo / peer.JOURNAL_RELATIVE).exists()


def test_default_transport_remains_unavailable(prepared):
    repo, packet = prepared
    assert execute(repo, packet)["records"][0]["state"] == "reconciliation-required"
    with pytest.raises(peer.TransportError):
        execute(repo, packet)


def test_station_provider_plan_and_dispatch(prepared, monkeypatch):
    repo, packet = prepared
    directory, _ = connect_fixture(repo, monkeypatch)
    objective = {
        "objective_id": "peer-proof",
        "repo_scope": str(repo),
        "title": "Offline peer objective",
        "trigger": {"kind": "event"},
        "expires_at": liaison._stamp(liaison._now() + timedelta(minutes=1)),
        "budget_seconds": 5,
        "budget_output_bytes": 512,
        "workers": [
            {
                "prepared": packet,
                "acknowledge_preview_id": packet["preview"]["preview_id"],
            }
        ],
    }
    plan = station._normalize_plan(repo, objective)
    assert station._provider(plan["workers"][0]) == "peerworkstation"
    station._check_live_plan(repo, plan, liaison._now())
    preview = station.preview(repo, objective)
    station.arm(repo, objective, preview["preview_id"])
    station.control(repo, "peer-proof", "wake")
    work, _ = station._take(repo)
    station._execute(repo, work, 0.02, {})
    result = peer.inspect(repo, "peer-one")
    assert station._host_record(repo, plan["workers"][0]) == result["records"][0]
    assert station.inspect(repo)["objectives"][0]["state"] == "awaiting-review"
    assert (directory / "calls").read_text() == "x"


def test_lost_accept_reply_is_inspect_or_cancel_only(prepared, monkeypatch):
    repo, packet = prepared
    lost = [False]

    def hook(message, response):
        if message["operation"] == "accept" and not lost[0]:
            lost[0] = True
            raise peer.TransportError("lost accept acknowledgement")

    directory, calls = connect_fixture(repo, monkeypatch, hook)
    assert execute(repo, packet)["records"][0]["state"] == "reconciliation-required"
    peer.reconcile(repo, "peer-one")
    assert peer.cancel(repo, "peer-one")["records"][0]["state"] == "cancelled"
    assert calls == ["accept", "get", "cancel"]
    assert not (directory / "calls").exists()


def test_completed_result_cannot_be_replaced(prepared, monkeypatch):
    repo, packet = prepared
    directory, _ = connect_fixture(repo, monkeypatch)
    execute(repo, packet)
    source = directory / "peer.json"
    value = json.loads(source.read_text())
    value["result"]["text"] = "Different answer"
    source.write_text(json.dumps(value))
    row = peer.reconcile(repo, "peer-one")["records"][0]
    assert row["state"] == "completed"
    assert row["result"]["answer"] == "Offline peer answer."


def test_peer_incompatible_job_id_rejected_before_reservation(prepared):
    repo, packet = prepared
    request = {key: packet["envelope"][key] for key in peer.REQUEST_FIELDS}
    request["request_id"] = "peer.one"
    with pytest.raises(peer.TransportError, match="dots"):
        peer.prepare(repo, request)
    assert not (repo / peer.JOURNAL_RELATIVE).exists()


def test_reordered_old_peer_states_cannot_regress_completed_record(
    prepared, monkeypatch
):
    repo, packet = prepared
    directory, _ = connect_fixture(repo, monkeypatch)
    execute(repo, packet)
    record = json.loads((directory / "peer.json").read_text())
    for state in [
        "accepted",
        "send-reserved",
        "reconciliation-required",
        "cancelled-before-send",
    ]:
        stale = {key: value for key, value in record.items() if key != "result"}
        stale["state"] = state
        with pytest.raises(peer.TransportError, match="terminal result drifted"):
            peer._observe(repo, "peer-one", stale)
        assert peer.inspect(repo, "peer-one")["records"][0]["state"] == "completed"


def test_liaison_identity_card_builds_verifies_and_rejects_secrets_or_conflicts():
    card = peer.build_liaison_identity_card(
        card_id="peer-workstation-desktop-private-owner",
        role="owner-workstation-liaison",
        owner_profile="private-owner",
        allowed_avenues=[
            "deepseek_official",
            "runpod_pod",
            "local_gateway",
            "mcp_bridge",
        ],
        domain_pin="coding",
        approval_policy={
            "requireOwnerApprovalForPaidCloud": True,
            "allowWorkspaceWrite": True,
            "allowCommand": False,
            "allowExternalWrite": False,
        },
        transformer_state={
            "schemaVersion": 1,
            "modelId": "deepseek-v4-pro",
            "thinking": "enabled",
            "reasoningEffort": "high",
            "toolSchemaMode": "standard",
        },
        issued_at="2026-11-29T03:00:00.000Z",
    )
    verified = peer.verify_liaison_identity_card(card)
    assert verified["canonicalSha256"] == card["canonicalSha256"]
    assert len(verified["canonicalSha256"]) == 64

    # Tampered digest fails closed
    tampered = copy.deepcopy(card)
    tampered["domainPin"] = "finance"
    with pytest.raises(peer.TransportError, match="digest mismatch"):
        peer.verify_liaison_identity_card(tampered)

    # Secret fields fail closed
    leaked = copy.deepcopy(card)
    leaked["apiKey"] = "sk-never-allowed"
    with pytest.raises(peer.TransportError, match="secret field"):
        peer.verify_liaison_identity_card(leaked)

    # DeepSeek thinking + temperature conflict fails closed
    with pytest.raises(
        peer.TransportError, match="Conflicting DeepSeek thinking state"
    ):
        peer.build_liaison_identity_card(
            card_id="peer-workstation-conflict",
            role="owner-workstation-liaison",
            owner_profile="private-owner",
            allowed_avenues=["deepseek_official"],
            domain_pin="auto",
            approval_policy={
                "requireOwnerApprovalForPaidCloud": True,
                "allowWorkspaceWrite": False,
                "allowCommand": False,
                "allowExternalWrite": False,
            },
            transformer_state={
                "schemaVersion": 1,
                "modelId": "deepseek-v4-pro",
                "thinking": "enabled",
                "reasoningEffort": "high",
                "temperature": 0.7,
                "toolSchemaMode": "standard",
            },
            issued_at="2026-11-29T03:00:00.000Z",
        )
