"""Inert acceptance of reusable task preparation and existing host recovery."""

from __future__ import annotations

import copy
import json
import os
import subprocess
import sys
from datetime import datetime, timedelta, timezone

import pytest

import liaison
from anisguard.liaison import liaison_adapter as adapter
from anisguard.liaison import liaison_host as host
from anisguard.paths import REPO_ROOT
from tests.test_liaison_host import FakeCodex
from tests.test_liaison_host import agenda as agenda


def request_for(env):
    return {key: copy.deepcopy(env[key]) for key in adapter.REQUEST_FIELDS}


def file_snapshot(repo):
    return {
        str(path.relative_to(repo)): path.read_bytes()
        for path in repo.rglob("*")
        if path.is_file()
    }


class EnvironmentCodex(FakeCodex):
    def __init__(self, repo, servers):
        super().__init__(repo)
        self.servers = servers

    def request(self, method, params, on_event=None):
        result = super().request(method, params, on_event)
        if method == "config/read":
            result["config"]["mcp_servers"] = self.servers
        return result


class Transports:
    def __init__(self, *transports):
        self.remaining = list(transports)
        self.arguments = []

    def __call__(self, *args):
        self.arguments.append(args)
        assert self.remaining, "Unexpected transport or automatic retry"
        return self.remaining.pop(0)


@pytest.fixture
def prepared(agenda):
    repo, env, _ = agenda
    return adapter.prepare(
        repo,
        request_for(env),
        codex_path=env["codex_executable"],
        _transport_factory=Transports(FakeCodex(repo)),
    )


def dispatch(repo, packet, worker):
    factory = Transports(FakeCodex(repo), worker)
    value = adapter.start(
        repo,
        packet,
        packet["preview"]["preview_id"],
        _transport_factory=factory,
    )
    assert not factory.remaining
    return value


def test_prepare_derives_frozen_host_inputs_without_board_or_journal_writes(agenda):
    repo, env, _ = agenda
    request = request_for(env)
    before = file_snapshot(repo)
    transport = EnvironmentCodex(repo, {"disabled-row": {"enabled": False}})
    value = adapter.prepare(
        repo,
        request,
        codex_path=env["codex_executable"],
        _transport_factory=Transports(transport),
    )
    assert file_snapshot(repo) == before
    assert value["envelope"]["initiator"] == "origin"
    assert value["envelope"]["disabled_mcp_servers"] == ["disabled-row"]
    assert value["preview"] == host.preview_start(repo, value["envelope"])
    assert value["preview"]["labels_are_authenticated"] is False
    assert value["preview"]["board_result_accepted"] is False
    assert [name for name, _ in transport.calls] == ["initialize", "config/read"]
    assert transport.closed
    value["envelope"]["allowed_paths"].append("unclaimed.txt")
    assert request == request_for(env)


def test_prepare_discovers_codex_on_path_and_has_no_fixed_repository(
    agenda, monkeypatch
):
    repo, env, _ = agenda
    selected = repo / "codex"
    selected.write_bytes((repo / "inert-binary-identity").read_bytes())
    selected.chmod(0o700)
    monkeypatch.setenv("PATH", str(repo))
    packet = adapter.prepare(
        str(repo), request_for(env), _transport_factory=Transports(FakeCodex(repo))
    )
    assert packet["repo_scope"] == str(repo)
    assert packet["envelope"]["codex_executable"] == str(selected)


@pytest.mark.parametrize(
    "field,value",
    [
        ("initiator", "forged-origin"),
        ("codex_executable", "/forged/codex"),
        ("disabled_mcp_servers", []),
        ("brief_hash", "a" * 64),
        ("repo_scope", "/foreign/repository"),
        ("model", "two tokens"),
        ("effort", "\ninvalid"),
        ("timeout_seconds", True),
        ("output_max_bytes", 8193),
        ("owner_start_ack", "implicitly-start"),
        ("allowed_paths", ["../outside"]),
    ],
)
def test_invalid_or_caller_forged_derived_request_refuses_before_transport(
    agenda, field, value
):
    repo, env, _ = agenda
    request = request_for(env)
    request[field] = value
    before = file_snapshot(repo)
    with pytest.raises(liaison.LiaisonError):
        adapter.prepare(repo, request, _transport_factory=Transports())
    assert file_snapshot(repo) == before


def test_missing_or_non_codex_claim_refuses_before_transport(agenda):
    repo, env, _ = agenda
    state, _ = liaison._state(repo)
    state["tasks"]["task-a"]["claim"]["client"] = "antigravity"
    (repo / liaison.STATE_RELATIVE).write_bytes(liaison._owned_bytes(state))
    with pytest.raises(host.HostError, match="Codex task claim"):
        adapter.prepare(repo, request_for(env), _transport_factory=Transports())


def test_start_uses_host_review_and_one_shot_reservation(agenda, prepared):
    repo, _, _ = agenda
    worker = FakeCodex(repo)
    saved = dispatch(repo, prepared, worker)["records"][0]
    assert saved["state"] == "completed"
    assert saved["dispatch_reserved"] is True
    assert len([name for name, _ in worker.calls if name == "turn/start"]) == 1
    reviewed = adapter.result_for_review(repo, saved["request_id"])
    assert reviewed["result"]["answer"] == "Inert qualified response"
    assert reviewed["board_result_accepted"] is False
    assert liaison._state(repo)[0]["tasks"]["task-a"]["status"] == "claimed"
    with pytest.raises(host.HostError, match="reserved"):
        adapter.start(
            repo,
            prepared,
            prepared["preview"]["preview_id"],
            _transport_factory=Transports(),
        )


@pytest.mark.parametrize(
    "change",
    ["owner", "schema", "scope", "extra", "preview", "preview_bool", "envelope"],
)
def test_packet_tampering_refuses_without_transport_or_journal(
    agenda, prepared, change
):
    repo, _, _ = agenda
    packet = copy.deepcopy(prepared)
    if change == "owner":
        packet["generated_by"] = "caller"
    elif change == "schema":
        packet["schema_version"] = True
    elif change == "scope":
        packet["repo_scope"] = "/elsewhere"
    elif change == "extra":
        packet["automatic_accept"] = True
    elif change == "preview":
        packet["preview"]["output_max_bytes"] += 1
    elif change == "preview_bool":
        packet["preview"]["network_access"] = 0
    else:
        packet["envelope"]["model"] = "different-model"
    before = file_snapshot(repo)
    with pytest.raises(liaison.LiaisonError):
        adapter.start(
            repo,
            packet,
            prepared["preview"]["preview_id"],
            _transport_factory=Transports(),
        )
    assert file_snapshot(repo) == before


def test_wrong_acknowledgement_refuses_before_environment_preflight(agenda, prepared):
    repo, _, _ = agenda
    with pytest.raises(host.HostError, match="acknowledgement"):
        adapter.start(repo, prepared, "wrong-preview", _transport_factory=Transports())
    assert adapter.inspect(repo)["records"] == []


@pytest.mark.parametrize("drift", ["source", "brief", "claim", "executable"])
def test_live_input_drift_refuses_before_transport(agenda, prepared, drift):
    repo, env, _ = agenda
    if drift == "source":
        (repo / "proof.txt").write_text("changed source")
    elif drift == "executable":
        (repo / "inert-binary-identity").write_text("changed executable")
    else:
        state, _ = liaison._state(repo)
        task = state["tasks"]["task-a"]
        if drift == "brief":
            task["brief"] = "Changed task instruction"
        else:
            task["claim"]["actor"] = "replacement-worker"
        (repo / liaison.STATE_RELATIVE).write_bytes(liaison._owned_bytes(state))
    with pytest.raises(host.HostError, match="drift|binding"):
        adapter.start(
            repo,
            prepared,
            prepared["preview"]["preview_id"],
            _transport_factory=Transports(),
        )
    assert adapter.inspect(repo, None)["records"] == []
    assert env["request_id"] == "request-a"


def test_executable_override_refuses_before_launch(agenda, prepared):
    repo, _, _ = agenda
    binary = repo / "different-codex"
    binary.write_text("different binary")
    binary.chmod(0o700)
    with pytest.raises(host.HostError, match="executable differs"):
        adapter.start(
            repo,
            prepared,
            prepared["preview"]["preview_id"],
            codex_path=str(binary),
            _transport_factory=Transports(),
        )


def test_mcp_identifier_drift_closes_preflight_and_refuses_turn(agenda, prepared):
    repo, _, _ = agenda
    preflight = EnvironmentCodex(repo, {"new-server": {"enabled": True}})
    before = file_snapshot(repo)
    with pytest.raises(host.HostError, match="environment drifted"):
        adapter.start(
            repo,
            prepared,
            prepared["preview"]["preview_id"],
            _transport_factory=Transports(preflight),
        )
    assert preflight.closed
    assert [name for name, _ in preflight.calls] == ["initialize", "config/read"]
    assert file_snapshot(repo) == before


def test_unknown_dispatch_reconciles_existing_turn_without_another_start(
    agenda, prepared
):
    repo, env, _ = agenda
    worker = FakeCodex(repo, behavior="unknown")
    saved = dispatch(repo, prepared, worker)["records"][0]
    assert saved["dispatch_reserved"] is True and saved["turn_id"] is None
    with pytest.raises(host.HostError, match="reserved"):
        adapter.start(
            repo,
            prepared,
            prepared["preview"]["preview_id"],
            _transport_factory=Transports(),
        )
    terminal = {
        "id": "turn-a",
        "status": "completed",
        "items": [
            {"id": "user-a", "type": "userMessage", "clientId": env["request_id"]},
            {"id": "answer-a", "type": "agentMessage", "text": "Recovered answer"},
        ],
    }
    recovery = FakeCodex(repo, turns=[terminal])
    value = adapter.reconcile(
        repo, env["request_id"], _transport_factory=Transports(recovery)
    )
    assert value["records"][0]["state"] == "completed"
    assert "turn/start" not in dict(recovery.calls)
    assert adapter.result_for_review(repo, env["request_id"])["result"]["answer"] == (
        "Recovered answer"
    )


def test_expired_board_keeps_cancellation_and_inspection_available(agenda, prepared):
    repo, env, _ = agenda
    dispatch(repo, prepared, FakeCodex(repo, behavior="unknown"))
    state, _ = liaison._state(repo)
    state["sessions"]["session-a"]["expires_at"] = liaison._stamp(
        datetime.now(timezone.utc) - timedelta(seconds=1)
    )
    (repo / liaison.STATE_RELATIVE).write_bytes(liaison._owned_bytes(state))
    host._change(repo, env["request_id"], turn_id="turn-a")
    assert adapter.inspect(repo, env["request_id"])["records"][0]["dispatch_reserved"]
    recovery = FakeCodex(
        repo, turns=[{"id": "turn-a", "status": "inProgress", "items": []}]
    )
    value = adapter.cancel(
        repo, env["request_id"], _transport_factory=Transports(recovery)
    )
    assert value["records"][0]["state"] == "cancelled"
    assert "turn/interrupt" in dict(recovery.calls)
    assert "turn/start" not in dict(recovery.calls)


def test_approval_is_not_automatically_answered_or_accepted(agenda, prepared):
    repo, env, _ = agenda
    worker = FakeCodex(repo, behavior="approval")
    value = dispatch(repo, prepared, worker)
    assert value["records"][0]["state"] == "reconciliation-required"
    assert value["records"][0]["approval"]["handled"] is False
    with pytest.raises(host.HostError, match="eligible"):
        adapter.result_for_review(repo, env["request_id"])
    assert not any(name.endswith("/response") for name, _ in worker.calls)


@pytest.mark.parametrize(
    "kind", ["outside", "symlink", "parent_symlink", "oversized", "duplicate", "fifo"]
)
def test_cli_inputs_refuse_unscoped_unsafe_or_non_strict_json(agenda, capsys, kind):
    repo, env, _ = agenda
    source = repo / "request.json"
    source.write_text(json.dumps(request_for(env)))
    if kind == "outside":
        source = repo.parent / "outside.json"
        source.write_text(json.dumps(request_for(env)))
    elif kind == "symlink":
        linked = repo / "linked-request.json"
        linked.symlink_to(source)
        source = linked
    elif kind == "parent_symlink":
        linked = repo / "linked-directory"
        linked.symlink_to(repo, target_is_directory=True)
        source = linked / "request.json"
    elif kind == "oversized":
        source.write_bytes(b" " * (adapter.MAX_REQUEST_BYTES + 1))
    elif kind == "duplicate":
        source.write_text('{"repo_scope":"first","repo_scope":"second"}')
    else:
        source = repo / "pipe"
        os.mkfifo(source)
    assert adapter.main(["prepare", "--repo", str(repo), "--request", str(source)]) == 2
    value = json.loads(capsys.readouterr().out)
    assert value["error"] and value["automatic_retry"] is False
    assert adapter.inspect(repo)["records"] == []


def test_cli_prepare_and_start_read_retained_scoped_packet(
    agenda, prepared, monkeypatch, capsys
):
    repo, env, _ = agenda
    source = repo / "request.json"
    source.write_text(json.dumps(request_for(env)))
    preflight = FakeCodex(repo)
    monkeypatch.setattr(host, "_transport", lambda *args: preflight)
    assert (
        adapter.main(
            [
                "prepare",
                "--repo",
                str(repo),
                "--request",
                source.name,
                "--codex-path",
                env["codex_executable"],
            ]
        )
        == 0
    )
    packet = json.loads(capsys.readouterr().out)
    assert packet == prepared
    retained = repo / "prepared.json"
    retained.write_text(json.dumps(packet))
    factory = Transports(FakeCodex(repo), FakeCodex(repo))
    monkeypatch.setattr(host, "_transport", factory)
    assert (
        adapter.main(
            [
                "start",
                "--repo",
                str(repo),
                "--prepared",
                retained.name,
                "--acknowledge-preview",
                packet["preview"]["preview_id"],
            ]
        )
        == 0
    )
    assert json.loads(capsys.readouterr().out)["records"][0]["state"] == "completed"


@pytest.mark.parametrize(
    "state,expected",
    [
        ("completed", 0),
        ("cancelled", 0),
        ("failed", 2),
        ("reconciliation-required", 2),
        ("awaiting-approval", 2),
    ],
)
def test_cli_recovery_retains_host_exit_semantics(
    tmp_path, monkeypatch, capsys, state, expected
):
    monkeypatch.setattr(
        adapter, "reconcile", lambda *args, **kwargs: {"records": [{"state": state}]}
    )
    assert (
        adapter.main(["reconcile", "--repo", str(tmp_path), "--request-id", "inert"])
        == expected
    )
    assert json.loads(capsys.readouterr().out)["records"][0]["state"] == state


def test_cli_wrapper_runs_with_explicit_repository_from_another_cwd(tmp_path):
    script = REPO_ROOT / "scripts/liaison_adapter.py"
    result = subprocess.run(
        [sys.executable, str(script), "inspect", "--repo", str(tmp_path)],
        cwd=tmp_path,
        capture_output=True,
        text=True,
        timeout=5,
        check=False,
    )
    assert result.returncode == 0
    assert json.loads(result.stdout)["repo_scope"] == str(tmp_path)
    assert json.loads(result.stdout)["records"] == []
