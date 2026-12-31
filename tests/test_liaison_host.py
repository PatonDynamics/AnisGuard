"""Inert acceptance of one-shot dispatch, permissions, recovery and wire limits."""

from __future__ import annotations

import copy
import json
import multiprocessing
import os
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace

import pytest

import liaison
from anisguard.liaison import liaison_host as host
from anisguard.paths import REPO_ROOT


def update(
    repo, operation, *, actor="origin", client="antigravity", now=None, **fields
):
    request = {
        "operation": operation,
        "actor": actor,
        "client": client,
        "session_id": "session-a",
        "content_attestation": liaison.CONTENT_ATTESTATION,
        **fields,
    }
    preview = liaison.preview_update(repo, request, now=now)
    return liaison.apply_preview(repo, preview, preview["preview_id"], now=now)


@pytest.fixture
def agenda(tmp_path):
    now = datetime.now(timezone.utc)
    (tmp_path / "proof.txt").write_text("inert source evidence\n")
    binary = tmp_path / "inert-binary-identity"
    binary.write_text("Inert identity; FakeCodex never executes it")
    binary.chmod(0o700)
    update(
        tmp_path,
        "start_session",
        now=now,
        goal="One read-only host qualification",
        owner_start_ack=liaison.START_ATTESTATION,
        ttl_seconds=600,
    )
    update(
        tmp_path,
        "submit_task",
        now=now,
        task_id="task-a",
        title="Bounded response",
        brief="Reply with a short inert proof",
        success_condition="Caller reviews the short answer",
        declared_files=["proof.txt"],
        depends_on=[],
    )
    claim = update(
        tmp_path,
        "claim_task",
        actor="worker",
        client="codex",
        now=now,
        task_id="task-a",
        lease_seconds=600,
        files=["proof.txt"],
    )
    binding = host.task_binding(tmp_path, "session-a", "task-a")
    env = {
        "request_id": "request-a",
        "repo_scope": str(tmp_path),
        "session_id": "session-a",
        "task_id": "task-a",
        "initiator": "origin",
        "lead": "codex",
        "allowed_paths": ["proof.txt"],
        "owner_start_ack": host.START_ACK,
        "model": "requested-model",
        "effort": "high",
        "timeout_seconds": 10,
        "output_max_bytes": 1024,
        "disabled_mcp_servers": [],
        **host.executable_binding(str(binary)),
        **{
            key: binding[key]
            for key in (
                "brief_hash",
                "acceptance_hash",
                "task_fingerprint",
                "claim_fingerprint",
            )
        },
    }
    return tmp_path, env, claim


def execution(repo, request_id="request-a"):
    return host.inspect(repo, request_id)["records"][0]


def start(repo, env, fake):
    preview = host.preview_start(repo, env)
    return host.start(
        repo, env, preview["preview_id"], _transport_factory=lambda *args: fake
    )


class FakeCodex:
    def __init__(self, repo, *, behavior="success", configured=None, turns=None):
        self.repo = repo
        self.behavior = behavior
        self.configured = configured or {}
        self.turns = turns
        self.process = SimpleNamespace(pid=12345)
        self.calls = []
        self.closed = False
        self.events = []
        self.turn = {"id": "turn-a", "status": "inProgress", "items": []}

    def initialize(self):
        self.calls.append(("initialize", {}))

    def config(self):
        return {
            "model": "requested-model",
            "reasoningEffort": "high",
            "modelProvider": "inert",
            "cwd": str(self.repo),
            "sandbox": {"type": "readOnly", "networkAccess": False},
            "approvalPolicy": "untrusted",
            "approvalsReviewer": "user",
            "thread": {"id": "thread-a", "cwd": str(self.repo), "turns": []},
            **self.configured,
        }

    def request(self, method, params, on_event=None):
        self.calls.append((method, copy.deepcopy(params)))
        if method == "thread/start":
            assert execution(self.repo)["state"] == "prepared"
            if self.behavior == "drift_before_send":
                (self.repo / "proof.txt").write_text("source changed")
            return self.config()
        responses = {
            "config/read": {
                "config": {
                    "mcp_servers": {},
                    "features": {
                        **{key: False for key in host.EXTERNAL_FEATURES},
                        **host.LOCAL_TOOL_FEATURES,
                    },
                    "web_search": "disabled",
                }
            },
            "mcpServerStatus/list": {"data": [], "nextCursor": None},
            "hooks/list": {
                "data": [
                    {"cwd": str(self.repo), "hooks": [], "errors": [], "warnings": []}
                ]
            },
            "app/installed": {"apps": []},
        }
        if method in responses:
            return responses[method]
        if method == "turn/start":
            return self.start_turn(params, on_event)
        if method == "thread/read":
            return {
                "thread": {"id": "thread-a", "cwd": str(self.repo), "turns": self.turns}
            }
        if method == "thread/resume":
            return self.config()
        if method == "turn/interrupt":
            if self.behavior != "ack_only":
                self.events.append(
                    {
                        "method": "turn/completed",
                        "params": {
                            "threadId": "thread-a",
                            "turn": {
                                "id": "turn-a",
                                "status": "interrupted",
                                "items": [],
                            },
                        },
                    }
                )
            return {}
        raise AssertionError(method)

    def start_turn(self, params, on_event):
        saved = execution(self.repo)
        assert saved["dispatch_reserved"] is True and saved["state"] == "sent-uncertain"
        if self.behavior == "unknown":
            raise host.WireError("Response disappeared")
        if self.behavior == "approval":
            raise host.PendingApproval(
                {
                    "id": 30,
                    "method": "item/commandExecution/requestApproval",
                    "params": {
                        "reason": "password=never-persist-this",
                        "threadId": "thread-a",
                    },
                }
            )
        if self.behavior == "late_drift":
            (self.repo / "proof.txt").write_text("source changed during execution")
        if self.behavior == "reentrant":
            with pytest.raises(host.HostError, match="reserved"):
                host.start(
                    self.repo,
                    saved["envelope"],
                    "irrelevant",
                    _transport_factory=lambda *args: pytest.fail(
                        "Duplicate provider dispatch"
                    ),
                )
        on_event(
            {
                "method": "turn/started",
                "params": {"threadId": "thread-a", "turn": self.turn},
            }
        )
        answer = (
            "password=never-persist-this"
            if self.behavior == "sensitive"
            else (
                "a" * 2048
                if self.behavior == "oversized"
                else "Inert qualified response"
            )
        )
        terminal = {
            "id": "turn-a",
            "status": "completed",
            "items": [
                {
                    "id": "answer-a",
                    "type": "agentMessage",
                    "phase": "final_answer",
                    "text": answer,
                }
            ],
        }
        self.events.append(
            {
                "method": "turn/completed",
                "params": {"threadId": "thread-a", "turn": terminal},
            }
        )
        return {"turn": self.turn}

    def receive(self):
        if not self.events:
            raise host.WireError("Inert timeout after acknowledgement")
        return self.events.pop(0)

    def close(self):
        self.closed = True


def test_inspection_and_preview_write_nothing_and_labels_do_not_authenticate(agenda):
    repo, env, _ = agenda
    before = {
        str(p.relative_to(repo)): p.read_bytes() for p in repo.rglob("*") if p.is_file()
    }
    assert host.inspect(repo)["records"] == []
    preview = host.preview_start(repo, env)
    assert preview["labels_are_authenticated"] is False
    assert preview["path_scope_enforcement"] == "cooperative_declared_scope"
    assert preview["requested_model"] == env["model"]
    assert before == {
        str(p.relative_to(repo)): p.read_bytes() for p in repo.rglob("*") if p.is_file()
    }


@pytest.mark.parametrize(
    "change",
    [
        {"owner_start_ack": ""},
        {"initiator": "worker"},
        {"repo_scope": "/elsewhere"},
        {"brief_hash": "0" * 64},
        {"acceptance_hash": "0" * 64},
        {"task_fingerprint": "0" * 64},
        {"claim_fingerprint": "0" * 64},
        {"allowed_paths": ["../proof.txt"]},
        {"allowed_paths": ["other.txt"]},
        {"allowed_paths": []},
        {"timeout_seconds": True},
        {"output_max_bytes": 100000},
        {"unknown": "ignored"},
    ],
)
def test_scope_generation_and_explicit_start_refusals_precede_dispatch(agenda, change):
    repo, env, _ = agenda
    with pytest.raises(liaison.LiaisonError):
        host.preview_start(repo, {**env, **change})
    assert not (repo / host.JOURNAL_RELATIVE).exists()


def test_wrong_preview_ack_does_not_reserve_or_spawn(agenda):
    repo, env, _ = agenda
    with pytest.raises(host.HostError, match="acknowledgement"):
        host.start(
            repo, env, "wrong", _transport_factory=lambda *args: pytest.fail("No spawn")
        )
    assert host.inspect(repo)["records"] == []


def test_one_turn_saves_unaccepted_result_and_exact_model_effort(agenda):
    repo, env, _ = agenda
    board_bytes = (repo / liaison.STATE_RELATIVE).read_bytes()
    fake = FakeCodex(repo)
    result = start(repo, env, fake)["records"][0]
    assert result["state"] == "completed" and fake.closed
    assert [name for name, _ in fake.calls].count("turn/start") == 1
    assert result["result"]["board_result_accepted"] is False
    assert result["model_metadata"]["configuration_echo_verified"] is True
    assert result["model_metadata"]["execution_model_verified"] is False
    assert (
        result["envelope"]["lead"] == "codex"
        and result["envelope"]["initiator"] == "origin"
    )
    turn = dict(fake.calls)["turn/start"]
    assert turn["model"] == env["model"] and turn["effort"] == env["effort"]
    assert turn["sandboxPolicy"] == {"type": "readOnly", "networkAccess": False}
    assert board_bytes == (repo / liaison.STATE_RELATIVE).read_bytes()
    assert (
        host.result_for_review(repo, env["request_id"])["result"]["answer"]
        == "Inert qualified response"
    )


@pytest.mark.parametrize(
    "configuration",
    [
        {"model": "substitution"},
        {"reasoningEffort": "low"},
        {"reasoningEffort": None},
        {"cwd": "/other"},
        {"sandbox": {"type": "dangerFullAccess"}},
        {"sandbox": {"type": "readOnly", "networkAccess": True}},
        {"approvalPolicy": "never"},
        {"approvalsReviewer": "auto_review"},
    ],
)
def test_permissions_or_model_echo_refusal_never_sends_task(agenda, configuration):
    repo, env, _ = agenda
    fake = FakeCodex(repo, configured=configuration)
    saved = start(repo, env, fake)["records"][0]
    assert saved["state"] == "failed" and saved["dispatch_reserved"] is False
    assert "turn/start" not in dict(fake.calls)
    with pytest.raises(host.HostError, match="reserved"):
        host.preview_start(repo, env)


def test_duplicate_and_rotated_request_ids_cannot_repeat_same_immutable_task(agenda):
    repo, env, _ = agenda
    start(repo, env, FakeCodex(repo, behavior="reentrant"))
    with pytest.raises(host.HostError, match="reserved"):
        host.preview_start(repo, env)
    with pytest.raises(host.HostError, match="different immutable"):
        host.preview_start(repo, {**env, "model": "changed"})
    with pytest.raises(host.HostError, match="another request ID"):
        host.preview_start(repo, {**env, "request_id": "request-b"})


def test_reservation_survives_board_reversal(agenda):
    repo, env, claim = agenda
    saved = start(repo, env, FakeCodex(repo, behavior="unknown"))["records"][0]
    journal_bytes = (repo / host.JOURNAL_RELATIVE / "request-a.json").read_bytes()
    liaison.reverse(repo, claim["receipt_id"])
    assert execution(repo)["state"] == saved["state"] == "reconciliation-required"
    assert (
        journal_bytes == (repo / host.JOURNAL_RELATIVE / "request-a.json").read_bytes()
    )
    update(
        repo,
        "claim_task",
        actor="worker",
        client="codex",
        task_id="task-a",
        lease_seconds=600,
        files=["proof.txt"],
    )
    env["claim_fingerprint"] = host.task_binding(repo, "session-a", "task-a")[
        "claim_fingerprint"
    ]
    with pytest.raises(host.HostError, match="different immutable"):
        host.preview_start(repo, env)
    env["request_id"] = "request-b"
    with pytest.raises(host.HostError, match="another request ID"):
        host.preview_start(repo, env)


def test_active_cancel_uses_original_stdio_and_observed_terminal(agenda):
    repo, env, _ = agenda
    executable = repo / "cancel-inert-codex"
    executable.write_text(
        f"#!{sys.executable}\n"
        + """
import json, os, sys
def emit(value):
 print(json.dumps(value),flush=True)
for line in sys.stdin:
 p=json.loads(line);method=p['method']
 if method=='initialized':continue
 if method=='initialize':result={}
 elif method=='config/read':
  config={'mcp_servers':{},'web_search':'disabled'}
  config['features']={key:False for key in FEATURE_IDENTIFIERS}
  config['features']['code_mode_host']=True
  result={'config':config}
 elif method=='mcpServerStatus/list':result={'data':[],'nextCursor':None}
 elif method=='hooks/list':
  result={'data':[{'cwd':os.getcwd(),'hooks':[],'errors':[],'warnings':[]}]}
 elif method=='app/installed':result={'apps':[]}
 elif method=='thread/start':
  result={'model':'requested-model','reasoningEffort':'high','modelProvider':'inert'}
  result.update(cwd=os.getcwd(),approvalPolicy='untrusted',approvalsReviewer='user')
  result['sandbox']={'type':'readOnly','networkAccess':False}
  result['thread']={'id':'thread-a','cwd':os.getcwd(),'turns':[]}
 elif method=='turn/start':
  turn={'id':'turn-a','status':'inProgress','items':[]}
  emit({'method':'turn/started','params':{'threadId':'thread-a','turn':turn}})
  result={'turn':turn}
 elif method=='turn/interrupt':
  emit({'id':p['id'],'result':{}})
  turn={'id':'turn-a','status':'interrupted','items':[]}
  emit({'method':'turn/completed','params':{'threadId':'thread-a','turn':turn}})
  continue
 else:raise SystemExit(2)
 emit({'id':p['id'],'result':result})
""".replace("FEATURE_IDENTIFIERS", repr(list(host.EXTERNAL_FEATURES)))
    )
    executable.chmod(0o700)
    env.update(host.executable_binding(str(executable)))
    preview = host.preview_start(repo, env)
    with ThreadPoolExecutor(max_workers=1) as pool:
        running = pool.submit(host.start, repo, env, preview["preview_id"])
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline:
            if host.inspect(repo)["records"] and execution(repo)["state"] == "running":
                break
            time.sleep(0.01)
        else:
            pytest.fail("Inert active turn did not enter running state")
        requested = host.cancel(
            repo,
            env["request_id"],
            _transport_factory=lambda *args: pytest.fail(
                "No recovery host while owner runs"
            ),
        )
        assert requested["records"][0]["state"] == "cancel-requested"
        completed = running.result(timeout=5)["records"][0]
    assert completed["state"] == "cancelled"
    assert completed["owned_process_pid"] is None
    assert completed["dispatch_reserved"] is True


def test_process_exit_race_during_close_releases_handles(monkeypatch):
    closed = []
    transport = host.CodexStdio.__new__(host.CodexStdio)
    transport.selector = SimpleNamespace(close=lambda: closed.append("selector"))
    streams = [SimpleNamespace(close=lambda: closed.append("stream")) for _ in range(3)]
    transport.process = SimpleNamespace(
        pid=12345,
        poll=lambda: None,
        wait=lambda timeout: 0,
        stdin=streams[0],
        stdout=streams[1],
        stderr=streams[2],
    )

    def already_gone(*args):
        raise ProcessLookupError("Inert exit race")

    monkeypatch.setattr(host.os, "killpg", already_gone)
    transport.close()
    assert closed == ["selector", "stream", "stream", "stream"]


def test_reconcile_preserves_another_transport_owner_and_cancel_intent(agenda):
    repo, env, _ = agenda
    start(repo, env, FakeCodex(repo, behavior="unknown"))
    host._change(
        repo,
        env["request_id"],
        "cancel-requested",
        owned_process_pid=4242,
        turn_id="turn-a",
    )
    with host._lifetime(repo, env["request_id"]) as acquired:
        assert acquired
        result = host.reconcile(
            repo,
            env["request_id"],
            _transport_factory=lambda *args: pytest.fail(
                "Active coordinator retains stdio"
            ),
        )
    assert result["records"][0]["owned_process_pid"] == 4242
    assert result["records"][0]["state"] == "cancel-requested"


def test_cancel_before_dispatch_prevents_any_turn_start(agenda):
    repo, env, _ = agenda
    fake = FakeCodex(repo)
    original = fake.request

    def request(method, params, on_event=None):
        value = original(method, params, on_event)
        if method == "thread/start":
            host.cancel(repo, env["request_id"])
        return value

    fake.request = request
    saved = start(repo, env, fake)["records"][0]
    assert saved["state"] == "cancelled"
    assert saved["dispatch_reserved"] is False
    assert "turn/start" not in dict(fake.calls)
    assert saved["failure"]["code"] == "cancelled_before_dispatch"


def test_unknown_dispatch_is_reconcile_only_and_missing_turn_is_not_retry(agenda):
    repo, env, _ = agenda
    fake = FakeCodex(repo, behavior="unknown")
    saved = start(repo, env, fake)["records"][0]
    assert saved["dispatch_reserved"] is True and saved["turn_id"] is None
    follow = FakeCodex(repo, turns=[])
    host.reconcile(repo, env["request_id"], _transport_factory=lambda *args: follow)
    assert [name for name, _ in follow.calls] == [
        "initialize",
        "config/read",
        "hooks/list",
        "thread/read",
    ]
    assert execution(repo)["state"] == "reconciliation-required"
    with pytest.raises(host.HostError, match="reserved"):
        host.preview_start(repo, env)


def test_reconciliation_uses_exact_correlated_existing_turn_without_inference(agenda):
    repo, env, _ = agenda
    start(repo, env, FakeCodex(repo, behavior="unknown"))
    turn = {
        "id": "turn-a",
        "status": "completed",
        "items": [
            {
                "id": "user-a",
                "type": "userMessage",
                "clientId": env["request_id"],
                "content": [],
            },
            {
                "id": "answer-a",
                "type": "agentMessage",
                "text": "Recovered inert response",
            },
        ],
    }
    follow = FakeCodex(repo, turns=[turn])
    result = host.reconcile(
        repo, env["request_id"], _transport_factory=lambda *args: follow
    )
    assert result["records"][0]["state"] == "completed"
    assert "turn/start" not in dict(follow.calls)


def test_unknown_turn_without_correlation_cannot_be_adopted(agenda):
    repo, env, _ = agenda
    start(repo, env, FakeCodex(repo, behavior="unknown"))
    follow = FakeCodex(
        repo, turns=[{"id": "turn-a", "status": "completed", "items": []}]
    )
    host.reconcile(repo, env["request_id"], _transport_factory=lambda *args: follow)
    assert execution(repo)["state"] == "reconciliation-required"
    assert execution(repo)["turn_id"] is None


def test_approval_is_preserved_and_never_automatically_answered(agenda):
    repo, env, _ = agenda
    fake = FakeCodex(repo, behavior="approval")
    saved = start(repo, env, fake)["records"][0]
    assert saved["state"] == "reconciliation-required" and fake.closed
    assert saved["failure"]["code"] == "approval_transport_unavailable"
    assert saved["dispatch_reserved"] is True
    with pytest.raises(host.HostError, match="reserved"):
        host.preview_start(repo, env)
    assert saved["approval"]["handled"] is False and saved["approval"]["rpc_id"] == 30
    raw = (repo / host.JOURNAL_RELATIVE / "request-a.json").read_text()
    assert "never-persist-this" not in raw
    assert "approval" not in [
        name for name, _ in fake.calls if name.endswith("/response")
    ]


@pytest.mark.parametrize("behavior", ["oversized", "sensitive"])
def test_unbounded_or_sensitive_answer_has_only_hash_and_cannot_be_reported(
    agenda, behavior
):
    repo, env, _ = agenda
    saved = start(repo, env, FakeCodex(repo, behavior=behavior))["records"][0]
    assert saved["result"]["answer"] is None
    assert saved["result"]["bounded_answer_retained"] is False
    assert len(saved["result"]["answer_sha256"]) == 64
    with pytest.raises(host.HostError, match="eligible"):
        host.result_for_review(repo, env["request_id"])


@pytest.mark.parametrize("behavior", ["drift_before_send", "late_drift"])
def test_source_drift_prevents_dispatch_or_result_reporting(agenda, behavior):
    repo, env, _ = agenda
    fake = FakeCodex(repo, behavior=behavior)
    saved = start(repo, env, fake)["records"][0]
    if behavior == "drift_before_send":
        assert saved["state"] == "failed" and "turn/start" not in dict(fake.calls)
    else:
        assert saved["result"]["stale_binding"] is True
    with pytest.raises(host.HostError):
        host.result_for_review(repo, env["request_id"])


def test_later_source_drift_is_rechecked_before_caller_reporting(agenda):
    repo, env, _ = agenda
    start(repo, env, FakeCodex(repo))
    (repo / "proof.txt").write_text("changed after host completed")
    with pytest.raises(host.HostError, match="drifted"):
        host.result_for_review(repo, env["request_id"])


def test_expired_agenda_does_not_block_inspection_or_cancellation(agenda):
    repo, env, _ = agenda
    start(repo, env, FakeCodex(repo, behavior="unknown"))
    raw = liaison._state(repo)[0]
    raw["sessions"]["session-a"]["expires_at"] = liaison._stamp(
        datetime.now(timezone.utc) - timedelta(seconds=1)
    )
    (repo / liaison.STATE_RELATIVE).write_bytes(liaison._owned_bytes(raw))
    # Give the already dispatched turn a definite identity for cancellation.
    host._change(repo, env["request_id"], turn_id="turn-a")
    follow = FakeCodex(
        repo, turns=[{"id": "turn-a", "status": "inProgress", "items": []}]
    )
    result = host.cancel(
        repo, env["request_id"], _transport_factory=lambda *args: follow
    )
    assert result["records"][0]["state"] == "cancelled"
    assert "turn/start" not in dict(follow.calls)
    assert "turn/interrupt" in dict(follow.calls)


def test_interrupt_rpc_acknowledgement_alone_is_not_cancelled(agenda):
    repo, env, _ = agenda
    start(repo, env, FakeCodex(repo, behavior="unknown"))
    host._change(repo, env["request_id"], turn_id="turn-a")
    follow = FakeCodex(
        repo,
        behavior="ack_only",
        turns=[{"id": "turn-a", "status": "inProgress", "items": []}],
    )
    result = host.cancel(
        repo, env["request_id"], _transport_factory=lambda *args: follow
    )
    assert result["records"][0]["state"] == "reconciliation-required"


def test_symlink_and_unowned_journal_refuse_without_overwrite(agenda):
    repo, env, _ = agenda
    directory = repo / host.JOURNAL_RELATIVE
    directory.mkdir()
    (directory / "owner.json").write_text('{"user_owned": true}')
    before = (directory / "owner.json").read_bytes()
    with pytest.raises(host.HostError, match="owned"):
        host.preview_start(repo, env)
    assert before == (directory / "owner.json").read_bytes()


def test_source_symlink_and_journal_record_symlink_are_refused(agenda):
    repo, env, _ = agenda
    other = repo / "other.txt"
    other.write_text("other")
    (repo / "proof.txt").unlink()
    (repo / "proof.txt").symlink_to(other)
    with pytest.raises(liaison.LiaisonError, match="Symlink"):
        host.preview_start(repo, env)
    (repo / "proof.txt").unlink()
    (repo / "proof.txt").write_text("inert source evidence\n")
    start(repo, env, FakeCodex(repo))
    target = repo / host.JOURNAL_RELATIVE / "request-a.json"
    target.unlink()
    target.symlink_to(other)
    with pytest.raises(liaison.LiaisonError, match="Symlink"):
        host.inspect(repo)


def _hold_lock(repo, ready, release):
    with host._locked(Path(repo)):
        ready.set()
        release.wait(10)


def test_cross_process_lock_blocks_mutation_without_deleting_reservations(agenda):
    repo, env, _ = agenda
    start(repo, env, FakeCodex(repo, behavior="unknown"))
    context = multiprocessing.get_context("fork")
    ready, release = context.Event(), context.Event()
    process = context.Process(target=_hold_lock, args=(str(repo), ready, release))
    process.start()
    try:
        assert ready.wait(5)
        with pytest.raises(host.HostError, match="busy"):
            host._change(repo, env["request_id"], "cancel-requested")
    finally:
        release.set()
        process.join(5)
    assert process.exitcode == 0
    assert execution(repo)["dispatch_reserved"] is True


def test_unavailable_executable_is_visible_and_not_retried(agenda):
    repo, env, _ = agenda
    preview = host.preview_start(repo, env)
    with pytest.raises(OSError):
        host.start(
            repo, env, preview["preview_id"], codex_path=str(repo / "missing-codex")
        )
    assert host.inspect(repo)["records"] == []


def test_real_stdio_framing_with_inert_executable_and_no_shell(agenda):
    repo, env, _ = agenda
    executable = repo / "inert-codex"
    executable.write_text(
        f"#!{sys.executable}\n"
        + """
import json, os, sys
def emit(value):
 raw=json.dumps(value)+'\\n'
 # Deliberately split the JSON frame across pipe writes.
 os.write(1,raw[:4].encode()); os.write(1,raw[4:].encode())
for line in sys.stdin:
 p=json.loads(line); method=p['method']
 if method=='initialized':continue
 if method=='initialize':result={}
 elif method=='config/read':
  config={'mcp_servers':{},'web_search':'disabled'}
  config['features']={key:False for key in FEATURE_IDENTIFIERS}
  config['features']['code_mode_host']=True
  result={'config':config}
 elif method=='mcpServerStatus/list':result={'data':[],'nextCursor':None}
 elif method=='hooks/list':
  result={'data':[{'cwd':os.getcwd(),'hooks':[],'errors':[],'warnings':[]}]}
 elif method=='app/installed':result={'apps':[]}
 elif method=='thread/start':
  result={'model':'requested-model','reasoningEffort':'high','modelProvider':'inert'}
  result.update(cwd=os.getcwd(),approvalPolicy='untrusted',approvalsReviewer='user')
  result['sandbox']={'type':'readOnly','networkAccess':False}
  result['thread']={'id':'thread-a','cwd':os.getcwd(),'turns':[]}
 elif method=='turn/start':
  turn={'id':'turn-a','status':'inProgress','items':[]}
  emit({'method':'turn/started','params':{'threadId':'thread-a','turn':turn}})
  result={'turn':turn}
  emit({'id':p['id'],'result':result})
  item={'id':'answer-a','type':'agentMessage','text':'Inert stdio proof'}
  turn={'id':'turn-a','status':'completed','items':[item]}
  emit({'method':'turn/completed','params':{'threadId':'thread-a','turn':turn}})
  continue
 else:raise SystemExit(2)
 emit({'id':p['id'],'result':result})
""".replace("FEATURE_IDENTIFIERS", repr(list(host.EXTERNAL_FEATURES)))
    )
    executable.chmod(0o700)
    env.update(host.executable_binding(str(executable)))
    preview = host.preview_start(repo, env)
    result = host.start(repo, env, preview["preview_id"], codex_path=str(executable))
    saved = result["records"][0]
    assert saved["state"] == "completed"
    assert saved["result"]["answer"] == "Inert stdio proof"
    assert saved["owned_process_pid"] is None


def test_transport_output_flood_is_bounded_and_child_stopped(agenda, monkeypatch):
    repo, _, _ = agenda
    executable = repo / "flood-codex"
    executable.write_text(
        f"#!{sys.executable}\nimport os,time\nos.write(1,b'x'*8192)\ntime.sleep(30)\n"
    )
    executable.chmod(0o700)
    monkeypatch.setattr(host, "MAX_WIRE_BYTES", 4096)
    transport = host.CodexStdio(repo, str(executable), 5)
    try:
        with pytest.raises(host.WireError, match="byte bound"):
            transport.receive()
    finally:
        transport.close()
    assert transport.process.poll() is not None


def test_cli_inspect_is_read_only(tmp_path, capsys):
    assert host.main(["inspect", "--repo", str(tmp_path)]) == 0
    assert json.loads(capsys.readouterr().out)["records"] == []
    assert not (tmp_path / ".agents").exists()


@pytest.mark.parametrize(
    "problem",
    [
        "mcp_active",
        "mcp_new",
        "mcp_missing",
        "apps",
        "browser",
        "desktop_active",
        "desktop_unknown",
        "hooks",
        "inventory",
        "runtime_app",
    ],
)
def test_effective_external_capability_gates_refuse_before_task_dispatch(
    agenda, problem
):
    repo, env, _ = agenda
    fake = FakeCodex(repo)
    original = fake.request

    def request(method, params, on_event=None):
        value = original(method, params, on_event)
        if method == "config/read":
            config = value["config"]
            mutations = {
                "mcp_active": {"mcp_servers": {"test-server": {"enabled": True}}},
                "mcp_new": {"mcp_servers": {"new-server": {"enabled": False}}},
                "apps": {"features": {"apps": True}},
                "browser": {"features": {"browser_use": True}},
                "desktop_active": {"desktop": {"ambient-suggestions-enabled": True}},
                "desktop_unknown": {"desktop": {"unrecognized-capability": False}},
                "hooks": {"hooks": {"UserPromptSubmit": [{"command": "do-something"}]}},
            }
            config.update(mutations.get(problem, {}))
            if problem == "mcp_missing":
                del config["mcp_servers"]
        if method == "mcpServerStatus/list" and problem == "inventory":
            value = {
                "data": [{"name": "unexpected", "tools": {"write": {}}}],
                "nextCursor": None,
            }
        if method == "app/installed" and problem == "runtime_app":
            value = {"apps": [{"id": "external", "enabled": True, "callable": True}]}
        return value

    fake.request = request
    saved = start(repo, env, fake)["records"][0]
    assert saved["state"] == "failed" and saved["dispatch_reserved"] is False
    assert "turn/start" not in dict(fake.calls)


def test_disabled_desktop_runtime_preferences_preserve_host_isolation(agenda):
    repo, env, _ = agenda
    fake = FakeCodex(repo)
    original = fake.request

    def request(method, params, on_event=None):
        response = original(method, params, on_event)
        if method == "config/read":
            response["config"]["desktop"] = {
                **dict.fromkeys(host.DESKTOP_DISABLED, False),
                "followUpQueueMode": "queue",
                "conversationDetailMode": "detailed",
            }
        return response

    fake.request = request
    record = start(repo, env, fake)["records"][0]
    assert record["state"] == "completed"
    assert record["model_metadata"]["external_tools_disabled"] is True


def test_environment_discovers_identifiers_only_without_thread_or_model(agenda):
    repo, env, _ = agenda
    fake = FakeCodex(repo)
    original = fake.request

    def request(method, params, on_event=None):
        value = original(method, params, on_event)
        value["config"]["mcp_servers"] = {
            "safe-server": {
                "enabled": True,
                "env": {"PRIVATE_KEY": "never-return-this"},
            }
        }
        return value

    fake.request = request
    result = host.execution_environment(
        repo, codex_path=env["codex_executable"], _transport_factory=lambda *args: fake
    )
    assert result["disabled_mcp_servers"] == ["safe-server"]
    assert "never-return-this" not in json.dumps(result)
    assert [method for method, _ in fake.calls] == ["initialize", "config/read"]


def test_executable_identity_is_bound_to_preview_and_rechecked(agenda):
    repo, env, _ = agenda
    preview = host.preview_start(repo, env)
    Path(env["codex_executable"]).write_text("changed executable bytes")
    with pytest.raises(host.HostError, match="executable binding"):
        host.start(
            repo,
            env,
            preview["preview_id"],
            _transport_factory=lambda *args: pytest.fail("No spawn after binary drift"),
        )
    assert host.inspect(repo)["records"] == []


def test_stranded_atomic_stage_is_preserved_without_blocking_reconciliation(agenda):
    repo, env, _ = agenda
    start(repo, env, FakeCodex(repo, behavior="unknown"))
    stage = repo / host.JOURNAL_RELATIVE / ".host-stage-interrupted"
    stage.write_text('{"partial":')
    before = stage.read_bytes()
    assert execution(repo)["state"] == "reconciliation-required"
    follow = FakeCodex(repo, turns=[])
    host.reconcile(repo, env["request_id"], _transport_factory=lambda *args: follow)
    assert stage.read_bytes() == before
    assert execution(repo)["dispatch_reserved"] is True


def test_terminal_answer_tampering_refuses_inspection_and_review(agenda):
    repo, env, _ = agenda
    start(repo, env, FakeCodex(repo))
    target = repo / host.JOURNAL_RELATIVE / "request-a.json"
    record = json.loads(target.read_text())
    record["result"]["answer"] = "Owner-unreviewed injected result"
    target.write_text(json.dumps(record))
    with pytest.raises(host.HostError, match="hash/size/safety"):
        host.result_for_review(repo, env["request_id"])


@pytest.mark.parametrize(
    "text",
    [
        "Bearer credential-do-not-retain",
        "csrf_token=credential-do-not-retain",
        "refresh_token=credential-do-not-retain",
    ],
)
def test_credential_patterns_are_hash_only(agenda, text):
    repo, env, _ = agenda
    fake = FakeCodex(repo)
    original = fake.receive

    def receive():
        packet = original()
        packet["params"]["turn"]["items"][0]["text"] = text
        return packet

    fake.receive = receive
    result = start(repo, env, fake)["records"][0]["result"]
    assert result["answer"] is None and not result["board_reporting_eligible"]
    assert (
        "credential-do-not-retain"
        not in (repo / host.JOURNAL_RELATIVE / "request-a.json").read_text()
    )


@pytest.mark.parametrize("value", [None, {}, 7])
def test_malformed_final_answer_preserves_uncertainty_and_stops_owned_host(
    agenda, value
):
    repo, env, _ = agenda
    fake = FakeCodex(repo)
    original = fake.receive

    def receive():
        packet = original()
        packet["params"]["turn"]["items"][0]["text"] = value
        return packet

    fake.receive = receive
    saved = start(repo, env, fake)["records"][0]
    assert saved["state"] == "reconciliation-required" and fake.closed
    assert saved["result"] is None


def test_canonical_task_ids_remain_reserved_after_origin_recreation(agenda):
    repo, env, _ = agenda
    start(repo, env, FakeCodex(repo, behavior="unknown"))
    state = liaison._state(repo)[0]
    state["tasks"]["task-a"]["created_at"] = liaison._stamp(datetime.now(timezone.utc))
    (repo / liaison.STATE_RELATIVE).write_bytes(liaison._owned_bytes(state))
    env.update(
        {
            key: value
            for key, value in host.task_binding(repo, "session-a", "task-a").items()
            if key in host.ENVELOPE_FIELDS
        }
    )
    env["request_id"] = "request-b"
    with pytest.raises(host.HostError, match="another request ID"):
        host.preview_start(repo, env)


# These subprocesses only implement inert JSON RPC. They never execute Codex,
# contact a provider, or run task commands. The same public CLI is restarted
# after actual coordinator/process loss rather than manually rebuilding state.
def _inert_recovery_binary(repo: Path, *, lose_mid_turn: bool = False) -> Path:
    binary = repo / "recovery-inert-codex"
    script = r"""
import json, os, sys
from pathlib import Path
persisted=Path('inert-thread.json')
log=Path('inert-rpc.jsonl')
def emit(packet):
 print(json.dumps(packet),flush=True)
def save(turn):
 stage=Path('inert-thread-stage.json')
 stage.write_text(json.dumps({'id':'thread-a','cwd':os.getcwd(),'turns':[turn]}))
 stage.replace(persisted)
def config():
 result={'model':'requested-model','reasoningEffort':'high','modelProvider':'inert'}
 result.update(cwd=os.getcwd(),approvalPolicy='untrusted',approvalsReviewer='user')
 result['sandbox']={'type':'readOnly','networkAccess':False}
 result['thread']={'id':'thread-a','cwd':os.getcwd(),'turns':[]}
 return result
started=False
for line in sys.stdin:
 p=json.loads(line);method=p['method']
 with log.open('a') as stream:
  stream.write(json.dumps({'method':method})+'\n')
 if method=='initialized':continue
 if method=='initialize':result={}
 elif method=='config/read':
  result={'config':{'mcp_servers':{},'web_search':'disabled',
                   'features':{**dict.fromkeys(FEATURE_IDENTIFIERS,False),
                               'code_mode_host':True}}}
 elif method=='hooks/list':
  result={'data':[{'cwd':os.getcwd(),'hooks':[],'errors':[],'warnings':[]}]}
 elif method=='mcpServerStatus/list':result={'data':[],'nextCursor':None}
 elif method=='app/installed':result={'apps':[]}
 elif method=='thread/start':result=config()
 elif method=='turn/start':
  started=True
  turn={'id':'turn-a','status':'inProgress','items':[
    {'id':'user-a','type':'userMessage','clientId':p['params']['clientUserMessageId']}]}
  save(turn)
  emit({'method':'turn/started','params':{'threadId':'thread-a','turn':turn}})
  emit({'id':p['id'],'result':{'turn':turn}})
  if LOSE_MID_TURN:os._exit(17)
  continue
 elif method=='thread/read':result={'thread':json.loads(persisted.read_text())}
 else:raise SystemExit(2)
 emit({'id':p['id'],'result':result})
if started:
 # EOF after coordinator kill: only the inert child records its own completion.
 turn['status']='completed'
 turn['items'].append({'id':'answer-a','type':'agentMessage',
                      'text':'Recovered after inert coordinator crash'})
 save(turn)
"""
    script = script.replace("FEATURE_IDENTIFIERS", repr(list(host.EXTERNAL_FEATURES)))
    script = script.replace("LOSE_MID_TURN", repr(lose_mid_turn))
    binary.write_text(f"#!{sys.executable}\n" + script)
    binary.chmod(0o700)
    return binary


def _recovery_cli(repo: Path, action: str, *arguments: str) -> list[str]:
    return [
        sys.executable,
        str(REPO_ROOT / "scripts/liaison_host.py"),
        action,
        "--repo",
        str(repo),
        *arguments,
    ]


def _wait_until(check, description: str):
    deadline = time.monotonic() + 5
    while time.monotonic() < deadline:
        value = check()
        if value:
            return value
        time.sleep(0.01)
    pytest.fail(description)


@pytest.mark.skipif(
    not sys.platform.startswith("linux"), reason="Linux process birth proof"
)
def test_real_coordinator_crash_releases_lock_and_cli_reads_existing_turn(agenda):
    repo, env, _ = agenda
    binary = _inert_recovery_binary(repo)
    env.update(host.executable_binding(str(binary)))
    envelope = repo / "inert-envelope.json"
    envelope.write_text(json.dumps(env))
    preview = host.preview_start(repo, env)
    board_before = (repo / liaison.STATE_RELATIVE).read_bytes()
    process = subprocess.Popen(
        _recovery_cli(
            repo,
            "start",
            "--envelope",
            envelope.name,
            "--acknowledge-preview",
            preview["preview_id"],
        ),
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    try:

        def running():
            records = host.inspect(repo)["records"]
            return records and records[0]["state"] == "running"

        _wait_until(running, "Inert coordinator did not enter running state")
        before = execution(repo)
        assert before["owned_process_identity"]["pid"] == before["owned_process_pid"]
        owner_lock = repo / host.JOURNAL_RELATIVE / "request-a.owner-lock"
        lock_inode = owner_lock.stat().st_ino
        process.kill()  # Exact Popen object, never a recorded journal PID.
        process.communicate(timeout=5)
        assert process.returncode < 0
        _wait_until(
            lambda: (
                json.loads((repo / "inert-thread.json").read_text())["turns"][0][
                    "status"
                ]
                == "completed"
            ),
            "Inert app-server did not finish on stdin EOF",
        )

        def exited():
            snapshot = host._process_snapshot(before["owned_process_pid"])
            return snapshot is None or snapshot[1]

        _wait_until(exited, "Inert app-server remained alive after stdin EOF")
        recovered = subprocess.run(
            _recovery_cli(repo, "reconcile", "--request-id", "request-a"),
            capture_output=True,
            text=True,
            timeout=10,
        )
        assert recovered.returncode == 0, recovered.stdout + recovered.stderr
        saved = json.loads(recovered.stdout)["records"][0]
        assert saved["state"] == "completed"
        assert saved["result"]["answer"] == "Recovered after inert coordinator crash"
        assert (
            saved["owned_process_pid"] is None
            and saved["owned_process_identity"] is None
        )
        assert (saved["thread_id"], saved["turn_id"], saved["envelope_hash"]) == (
            before["thread_id"],
            before["turn_id"],
            before["envelope_hash"],
        )
        assert saved["dispatch_reserved"] is True
        methods = [
            json.loads(line)["method"]
            for line in (repo / "inert-rpc.jsonl").read_text().splitlines()
        ]
        assert methods.count("thread/start") == methods.count("turn/start") == 1
        assert methods.count("thread/read") == 1
        assert "thread/resume" not in methods and "turn/interrupt" not in methods
        assert owner_lock.stat().st_ino == lock_inode
        assert (repo / liaison.STATE_RELATIVE).read_bytes() == board_before
        with pytest.raises(host.HostError, match="reserved"):
            host.preview_start(repo, env)
    finally:
        if process.poll() is None:
            process.kill()
        process.communicate(timeout=5)


@pytest.mark.skipif(
    not sys.platform.startswith("linux"), reason="Linux process birth proof"
)
def test_real_mid_turn_process_exit_is_visible_and_cli_never_redispatches(agenda):
    repo, env, _ = agenda
    binary = _inert_recovery_binary(repo, lose_mid_turn=True)
    env.update(host.executable_binding(str(binary)))
    envelope = repo / "inert-envelope.json"
    envelope.write_text(json.dumps(env))
    preview = host.preview_start(repo, env)
    started = subprocess.run(
        _recovery_cli(
            repo,
            "start",
            "--envelope",
            envelope.name,
            "--acknowledge-preview",
            preview["preview_id"],
        ),
        capture_output=True,
        text=True,
        timeout=10,
    )
    assert started.returncode == 2, started.stdout + started.stderr
    before = json.loads(started.stdout)["records"][0]
    assert before["state"] == "reconciliation-required"
    assert before["dispatch_reserved"] is True and before["turn_id"] == "turn-a"
    recovered = subprocess.run(
        _recovery_cli(repo, "reconcile", "--request-id", "request-a"),
        capture_output=True,
        text=True,
        timeout=10,
    )
    assert recovered.returncode == 2, recovered.stdout + recovered.stderr
    after = json.loads(recovered.stdout)["records"][0]
    assert after["state"] == "reconciliation-required" and after["result"] is None
    assert after["failure"]["code"] == "nonterminal_existing_turn_no_new_dispatch"
    assert (
        after["owned_process_pid"] is None and after["owned_process_identity"] is None
    )
    methods = [
        json.loads(line)["method"]
        for line in (repo / "inert-rpc.jsonl").read_text().splitlines()
    ]
    assert (
        methods.count("thread/start")
        == methods.count("turn/start")
        == methods.count("thread/read")
        == 1
    )
    assert "thread/resume" not in methods
    with pytest.raises(host.HostError, match="reserved"):
        host.preview_start(repo, {**env, "request_id": "request-b"})


@pytest.mark.skipif(
    not sys.platform.startswith("linux"), reason="Linux process birth proof"
)
def test_proven_live_orphan_refuses_without_launch_or_signal(agenda, monkeypatch):
    repo, env, _ = agenda
    start(repo, env, FakeCodex(repo, behavior="unknown"))
    identity = host._process_snapshot(os.getpid())[0]
    host._change(
        repo,
        env["request_id"],
        owned_process_pid=os.getpid(),
        owned_process_identity=identity,
    )
    monkeypatch.setattr(
        host.os, "kill", lambda *args: pytest.fail("Never signal journal PID")
    )
    monkeypatch.setattr(
        host.os,
        "killpg",
        lambda *args: pytest.fail("Never signal journal process group"),
    )
    result = host.cancel(
        repo,
        env["request_id"],
        _transport_factory=lambda *args: pytest.fail(
            "Live orphan cannot be taken over"
        ),
    )
    saved = result["records"][0]
    assert saved["state"] == "cancel-requested"
    assert saved["owned_process_identity"] == identity
    assert saved["failure"]["code"] == "owned_process_still_running"
    assert saved["dispatch_reserved"] is True


@pytest.mark.skipif(
    not sys.platform.startswith("linux"), reason="Linux process birth proof"
)
def test_reused_pid_cannot_block_exact_exited_owner_or_receive_signals(
    agenda, monkeypatch
):
    repo, env, _ = agenda
    start(repo, env, FakeCodex(repo, behavior="unknown"))
    identity = host._process_snapshot(os.getpid())[0]
    identity["start_ticks"] += 1
    host._change(
        repo,
        env["request_id"],
        turn_id="turn-a",
        owned_process_pid=os.getpid(),
        owned_process_identity=identity,
    )
    monkeypatch.setattr(
        host.os, "kill", lambda *args: pytest.fail("Never signal reused PID")
    )
    monkeypatch.setattr(
        host.os, "killpg", lambda *args: pytest.fail("Never signal reused PID group")
    )
    fake = FakeCodex(repo, turns=[{"id": "turn-a", "status": "completed", "items": []}])
    result = host.reconcile(
        repo, env["request_id"], _transport_factory=lambda *args: fake
    )
    assert result["records"][0]["state"] == "completed"
    assert result["records"][0]["owned_process_pid"] is None
    assert "turn/start" not in dict(fake.calls)


def test_legacy_pid_only_record_is_readable_and_automatic_takeover_refuses(agenda):
    repo, env, _ = agenda
    start(repo, env, FakeCodex(repo, behavior="unknown"))
    target = repo / host.JOURNAL_RELATIVE / "request-a.json"
    record = json.loads(target.read_text())
    record.pop("owned_process_identity")
    record["owned_process_pid"] = 4242
    target.write_text(json.dumps(record))
    before = target.read_bytes()
    assert host.inspect(repo)["records"][0]["owned_process_pid"] == 4242
    assert target.read_bytes() == before
    result = host.reconcile(
        repo,
        env["request_id"],
        _transport_factory=lambda *args: pytest.fail(
            "No lifetime proof for legacy PID"
        ),
    )
    assert result["records"][0]["owned_process_pid"] == 4242
    assert (
        result["records"][0]["failure"]["code"] == "owned_process_identity_unavailable"
    )


@pytest.mark.skipif(
    not sys.platform.startswith("linux"), reason="Linux process birth proof"
)
def test_missing_kernel_identity_infrastructure_cannot_prove_process_exit(
    agenda, monkeypatch
):
    repo, env, _ = agenda
    start(repo, env, FakeCodex(repo, behavior="unknown"))
    identity = host._process_snapshot(os.getpid())[0]
    host._change(
        repo,
        env["request_id"],
        owned_process_pid=os.getpid(),
        owned_process_identity=identity,
    )
    original = Path.read_text

    def missing_boot(path, *args, **kwargs):
        if str(path) == "/proc/sys/kernel/random/boot_id":
            raise FileNotFoundError("Inert unavailable kernel identity infrastructure")
        return original(path, *args, **kwargs)

    monkeypatch.setattr(Path, "read_text", missing_boot)
    result = host.reconcile(
        repo,
        env["request_id"],
        _transport_factory=lambda *args: pytest.fail(
            "Missing infrastructure is not process exit"
        ),
    )
    assert result["records"][0]["owned_process_identity"] == identity
    assert result["records"][0]["failure"]["code"] == "owned_process_exit_unverified"


def test_nonlinux_posix_transport_preserves_execution_with_no_birth_identity(
    monkeypatch,
):
    transport = host.CodexStdio.__new__(host.CodexStdio)
    transport.process = SimpleNamespace(pid=12345)
    monkeypatch.setattr(host.sys, "platform", "darwin")
    monkeypatch.setattr(
        host,
        "_process_snapshot",
        lambda *args: pytest.fail(
            "Linux snapshot is not a POSIX execution prerequisite"
        ),
    )
    assert host._transport_ownership(transport) == {
        "owned_process_pid": 12345,
        "owned_process_identity": None,
    }


@pytest.mark.parametrize("pid", [12345.0, "12345", None, True])
def test_malformed_birth_identity_pid_cannot_be_absence_proof(agenda, pid):
    repo, env, _ = agenda
    start(repo, env, FakeCodex(repo, behavior="unknown"))
    target = repo / host.JOURNAL_RELATIVE / "request-a.json"
    value = json.loads(target.read_text())
    value["owned_process_pid"] = 12345
    value["owned_process_identity"] = {
        "pid": pid,
        "boot_id": "00000000-0000-0000-0000-000000000000",
        "start_ticks": 1,
    }
    target.write_text(json.dumps(value))
    before = target.read_bytes()
    with pytest.raises(liaison.LiaisonError, match="process identity pid"):
        host.reconcile(
            repo,
            env["request_id"],
            _transport_factory=lambda *args: pytest.fail(
                "Corrupted PID cannot authorize takeover"
            ),
        )
    assert target.read_bytes() == before


@pytest.mark.skipif(
    not sys.platform.startswith("linux"), reason="Linux process birth proof"
)
def test_terminal_result_requires_cleanup_and_reclaims_only_exited_identity(agenda):
    repo, env, _ = agenda
    start(repo, env, FakeCodex(repo))
    identity = host._process_snapshot(os.getpid())[0]
    host._change(
        repo,
        env["request_id"],
        owned_process_pid=os.getpid(),
        owned_process_identity=identity,
    )
    live = host.reconcile(
        repo,
        env["request_id"],
        _transport_factory=lambda *args: pytest.fail(
            "Live orphan cannot be taken over"
        ),
    )
    assert live["records"][0]["failure"]["code"] == "owned_process_still_running"
    identity["start_ticks"] += 1  # The recorded child now has a different birth.
    host._change(repo, env["request_id"], owned_process_identity=identity)
    with pytest.raises(host.HostError, match="eligible"):
        host.result_for_review(repo, env["request_id"])
    result = host.reconcile(
        repo,
        env["request_id"],
        _transport_factory=lambda *args: pytest.fail(
            "Terminal journal needs no new transport"
        ),
    )
    assert result["records"][0]["owned_process_pid"] is None
    assert result["records"][0]["failure"] is None
    assert (
        host.result_for_review(repo, env["request_id"])["result"]["answer"]
        == "Inert qualified response"
    )


@pytest.mark.skipif(
    not sys.platform.startswith("linux"), reason="Linux process birth proof"
)
def test_exact_owner_cleanup_preserves_genuine_terminal_failure(agenda):
    repo, env, _ = agenda
    start(repo, env, FakeCodex(repo))
    identity = host._process_snapshot(os.getpid())[0]
    identity["start_ticks"] += 1
    failure = {"code": "owned_process_stop_unverified"}
    host._change(
        repo,
        env["request_id"],
        owned_process_pid=os.getpid(),
        owned_process_identity=identity,
        failure=failure,
    )
    result = host.reconcile(
        repo,
        env["request_id"],
        _transport_factory=lambda *args: pytest.fail(
            "Terminal cleanup needs no transport"
        ),
    )
    assert result["records"][0]["owned_process_pid"] is None
    assert result["records"][0]["failure"] == failure


def test_sandboxed_local_tool_host_enabled_with_external_tools_disabled(agenda):
    repo, env, _ = agenda
    fake = FakeCodex(repo)
    saved = start(repo, env, fake)["records"][0]
    assert saved["state"] == "completed"
    config = dict(fake.calls)["thread/start"]["config"]["features"]
    assert config["code_mode_host"] is True
    assert all(config[key] is False for key in host.EXTERNAL_FEATURES)
    assert saved["model_metadata"]["mcp_runtime_tools"] == 0
    assert saved["model_metadata"]["network_access"] is False


def test_disabled_local_tool_host_refuses_before_dispatch(agenda):
    repo, env, _ = agenda
    fake = FakeCodex(repo)
    original = fake.request

    def request(method, params, on_event=None):
        value = original(method, params, on_event)
        if method == "config/read":
            value["config"]["features"]["code_mode_host"] = False
        return value

    fake.request = request
    saved = start(repo, env, fake)["records"][0]
    assert saved["state"] == "failed"
    assert saved["dispatch_reserved"] is False
    assert "turn/start" not in dict(fake.calls)
    assert "local tool host" in saved["failure"]["reason"]


def test_interrupted_partial_answer_retained_but_never_reporting_eligible(agenda):
    repo, env, _ = agenda
    fake = FakeCodex(repo)
    saved = start(repo, env, fake)["records"][0]
    result = host._result(
        repo,
        saved,
        {
            "status": "interrupted",
            "items": [
                {
                    "type": "agentMessage",
                    "id": "partial-a",
                    "phase": "final_answer",
                    "text": "Bounded partial result",
                },
                {
                    "type": "agentMessage",
                    "id": "commentary-a",
                    "phase": "commentary",
                    "text": "private interim content",
                },
            ],
        },
        host._FinalAnswers(env["output_max_bytes"]),
    )
    assert result["answer"] == "Bounded partial result"
    assert result["bounded_answer_retained"] is True
    assert result["board_reporting_eligible"] is False
    assert result["board_result_accepted"] is False
    assert result["caller_review_required"] is True


def _streamed_codex(repo, packets, *, status="interrupted", items=None):
    """Replay the qualified started-item/delta/empty-terminal provider schema."""
    fake = FakeCodex(repo)
    original = fake.start_turn

    def start_turn(params, on_event):
        response = original(params, on_event)
        fake.events.clear()
        for packet in packets:
            on_event(copy.deepcopy(packet))
        fake.events.append(
            {
                "method": "turn/completed",
                "params": {
                    "threadId": "thread-a",
                    "turn": {"id": "turn-a", "status": status, "items": items or []},
                },
            }
        )
        return response

    fake.start_turn = start_turn
    return fake


def _answer_packets(*parts, phase="final_answer", item_id="partial-a"):
    return [
        {
            "method": "item/started",
            "params": {
                "threadId": "thread-a",
                "turnId": "turn-a",
                "startedAtMs": 1,
                "item": {
                    "id": item_id,
                    "type": "agentMessage",
                    "phase": phase,
                    "text": "",
                },
            },
        },
        *[
            {
                "method": "item/agentMessage/delta",
                "params": {
                    "threadId": "thread-a",
                    "turnId": "turn-a",
                    "itemId": item_id,
                    "delta": part,
                },
            }
            for part in parts
        ],
    ]


@pytest.mark.parametrize("empty_item", [False, True])
def test_qualified_partial_deltas_survive_empty_interrupted_terminal(
    agenda, empty_item
):
    repo, env, _ = agenda
    packets = _answer_packets("Bounded ", "proof")
    items = (
        [
            {
                "id": "partial-a",
                "type": "agentMessage",
                "phase": "final_answer",
                "text": "",
            }
        ]
        if empty_item
        else []
    )
    fake = _streamed_codex(repo, packets, items=items)
    saved = start(repo, env, fake)["records"][0]
    assert saved["state"] == "cancelled" and saved["failure"] == {
        "code": "turn_interrupted"
    }
    result = saved["result"]
    assert result["answer"] == "Bounded proof" and result["answer_bytes"] == 13
    assert result["bounded_answer_retained"] and not result["board_reporting_eligible"]
    assert result["board_result_accepted"] is False and fake.closed


@pytest.mark.parametrize("phase", ["commentary", "reasoning", "unknown", None])
def test_nonfinal_or_unverified_phase_deltas_never_enter_journal(agenda, phase):
    repo, env, _ = agenda
    fake = _streamed_codex(
        repo, _answer_packets("private interim content", phase=phase)
    )
    saved = start(repo, env, fake)["records"][0]
    assert saved["result"]["answer"] == ""
    assert not saved["result"]["board_reporting_eligible"]
    assert (
        "private interim content"
        not in (repo / host.JOURNAL_RELATIVE / "request-a.json").read_text()
    )


@pytest.mark.parametrize(
    "field,value",
    [("threadId", "other-thread"), ("turnId", "other-turn"), ("itemId", "other-item")],
)
def test_partial_delta_requires_exact_thread_turn_and_started_item(
    agenda, field, value
):
    repo, env, _ = agenda
    packets = _answer_packets("retained only with identity")
    packets[1]["params"][field] = value
    saved = start(repo, env, _streamed_codex(repo, packets))["records"][0]
    assert saved["state"] == "reconciliation-required" and saved["result"] is None
    assert (
        "retained only with identity"
        not in (repo / host.JOURNAL_RELATIVE / "request-a.json").read_text()
    )


@pytest.mark.parametrize("parts", [("a" * 1025,), ("a" * 1020, "🌿🌿")])
def test_partial_delta_accumulation_obeys_utf8_output_limit(agenda, parts):
    repo, env, _ = agenda
    saved = start(repo, env, _streamed_codex(repo, _answer_packets(*parts)))["records"][
        0
    ]
    assert saved["state"] == "reconciliation-required" and saved["result"] is None
    assert "accumulation bound" in saved["failure"]["reason"]


def test_partial_total_bound_includes_distinct_item_separator(agenda):
    repo, env, _ = agenda
    packets = _answer_packets("a" * 512, item_id="partial-a") + _answer_packets(
        "b" * 512, item_id="partial-b"
    )
    saved = start(repo, env, _streamed_codex(repo, packets))["records"][0]
    assert saved["state"] == "reconciliation-required" and saved["result"] is None


@pytest.mark.parametrize("terminal_text,eligible", [("étape 🌿", True), ("", False)])
def test_streamed_completion_requires_a_nonempty_correlated_final_snapshot(
    agenda, terminal_text, eligible
):
    repo, env, _ = agenda
    item = {
        "id": "partial-a",
        "type": "agentMessage",
        "phase": "final_answer",
        "text": terminal_text,
    }
    fake = _streamed_codex(
        repo, _answer_packets("étape ", "🌿"), status="completed", items=[item]
    )
    result = start(repo, env, fake)["records"][0]["result"]
    assert result["answer"] == "étape 🌿" and result["answer_bytes"] == len(
        "étape 🌿".encode()
    )
    assert result["board_reporting_eligible"] is eligible


def test_legacy_completed_snapshot_keeps_supported_phase_less_answer(agenda):
    repo, env, _ = agenda
    item = {"id": "legacy-a", "type": "agentMessage", "text": "Legacy completed answer"}
    fake = _streamed_codex(repo, [], status="completed", items=[item])
    result = start(repo, env, fake)["records"][0]["result"]
    assert (
        result["answer"] == "Legacy completed answer"
        and result["board_reporting_eligible"]
    )


def test_sensitive_partial_is_hash_only_and_never_eligible(agenda):
    repo, env, _ = agenda
    fake = _streamed_codex(repo, _answer_packets("password=never-persist-this"))
    result = start(repo, env, fake)["records"][0]["result"]
    assert result["answer"] is None and not result["bounded_answer_retained"]
    assert result["answer_bytes"] > 0 and not result["board_reporting_eligible"]
    assert (
        "never-persist-this"
        not in (repo / host.JOURNAL_RELATIVE / "request-a.json").read_text()
    )


@pytest.mark.parametrize("phase", ["commentary", "reasoning", "unknown"])
def test_explicit_nonfinal_completed_snapshots_are_excluded(agenda, phase):
    repo, env, _ = agenda
    item = {
        "id": "excluded-a",
        "type": "agentMessage",
        "phase": phase,
        "text": "private excluded text",
    }
    result = start(
        repo, env, _streamed_codex(repo, [], status="completed", items=[item])
    )["records"][0]["result"]
    assert result["answer"] == "" and not result["board_reporting_eligible"]
    assert (
        "private excluded text"
        not in (repo / host.JOURNAL_RELATIVE / "request-a.json").read_text()
    )


def test_delta_before_verified_started_item_is_refused(agenda):
    repo, env, _ = agenda
    packets = _answer_packets("unverified bytes")[1:]
    saved = start(repo, env, _streamed_codex(repo, packets))["records"][0]
    assert saved["state"] == "reconciliation-required" and saved["result"] is None
    assert "verified started item" in saved["failure"]["reason"]


def test_final_snapshot_cannot_replace_an_observed_prefix_with_different_text(agenda):
    repo, env, _ = agenda
    item = {
        "id": "partial-a",
        "type": "agentMessage",
        "phase": "final_answer",
        "text": "different final result",
    }
    saved = start(
        repo,
        env,
        _streamed_codex(
            repo, _answer_packets("observed prefix"), status="completed", items=[item]
        ),
    )["records"][0]
    assert saved["state"] == "reconciliation-required" and saved["result"] is None
    assert "observed prefix" in saved["failure"]["reason"]


def test_partial_accumulation_keeps_existing_sixteen_answer_item_bound(agenda):
    repo, env, _ = agenda
    packets = []
    for n in range(17):
        packets.extend(_answer_packets("x", item_id=f"answer-{n}"))
    saved = start(repo, env, _streamed_codex(repo, packets))["records"][0]
    assert saved["state"] == "reconciliation-required" and saved["result"] is None
    assert "accumulation bound" in saved["failure"]["reason"]


def test_reasoning_and_raw_tool_notifications_never_enter_final_answer(agenda):
    repo, env, _ = agenda
    packets = [
        {
            "method": "item/started",
            "params": {
                "threadId": "thread-a",
                "turnId": "turn-a",
                "item": {"id": "reason-a", "type": "reasoning", "phase": None},
            },
        },
        {
            "method": "item/reasoning/textDelta",
            "params": {"delta": "private reasoning bytes"},
        },
        {
            "method": "item/commandExecution/outputDelta",
            "params": {"delta": "private raw tool bytes"},
        },
        *_answer_packets("Final only"),
    ]
    saved = start(repo, env, _streamed_codex(repo, packets))["records"][0]
    assert (
        saved["result"]["answer"] == "Final only"
        and not saved["result"]["board_reporting_eligible"]
    )
    raw = (repo / host.JOURNAL_RELATIVE / "request-a.json").read_text()
    assert "private reasoning bytes" not in raw and "private raw tool bytes" not in raw


def test_completed_legacy_item_snapshot_remains_supported_with_empty_turn_items(agenda):
    repo, env, _ = agenda
    packet = {
        "method": "item/completed",
        "params": {
            "threadId": "thread-a",
            "turnId": "turn-a",
            "item": {
                "id": "legacy-a",
                "type": "agentMessage",
                "text": "Legacy item snapshot",
            },
        },
    }
    result = start(repo, env, _streamed_codex(repo, [packet], status="completed"))[
        "records"
    ][0]["result"]
    assert (
        result["answer"] == "Legacy item snapshot"
        and result["board_reporting_eligible"]
    )


@pytest.mark.parametrize("kind", ["command", "file"])
def test_interactive_approval_answers_exact_live_request_once(agenda, kind):
    repo, envelope, _ = agenda

    class ApprovalTransport(FakeCodex):
        def __init__(self, repo):
            super().__init__(repo)
            self.changes = []

        def start_turn(self, params, on_event):
            result = super().start_turn(params, on_event)
            request = {
                "id": 77,
                "method": "item/commandExecution/requestApproval",
                "params": {
                    "threadId": "thread-a",
                    "turnId": "turn-a",
                    "itemId": "approval-item",
                    "kind": "command",
                    "cwd": str(repo),
                    "command": "printf fixture",
                },
            }
            if kind == "file":
                request["method"] = "item/fileChange/requestApproval"
                request["params"] = {
                    "threadId": "thread-a",
                    "turnId": "turn-a",
                    "itemId": "approval-item",
                }
                original = (repo / "proof.txt").read_text()
                assert original.endswith("\n")
                self.changes = [
                    {
                        "path": str(repo / "proof.txt"),
                        "kind": {"type": "update", "move_path": None},
                        "diff": f"@@ -1 +1 @@\n-{original}+approved fixture change\n",
                    }
                ]
                on_event(
                    {
                        "method": "item/started",
                        "params": {
                            "threadId": "thread-a",
                            "turnId": "turn-a",
                            "item": {
                                "type": "fileChange",
                                "id": "approval-item",
                                "changes": self.changes,
                            },
                        },
                    }
                )
            on_event(request)
            return result

        def send(self, packet):
            self.calls.append(("approval-response", copy.deepcopy(packet)))
            if self.changes and packet["result"]["decision"] == "accept":
                (repo / "proof.txt").write_text("approved fixture change\n")
                self.events.insert(
                    0,
                    {
                        "method": "item/completed",
                        "params": {
                            "threadId": "thread-a",
                            "turnId": "turn-a",
                            "item": {
                                "type": "fileChange",
                                "id": "approval-item",
                                "status": "completed",
                                "changes": self.changes,
                            },
                        },
                    },
                )

    fake = ApprovalTransport(repo)
    seen = []

    def owner_decision():
        saved = execution(repo)
        assert saved["state"] == "awaiting-approval"
        approval = saved["approval"]
        seen.append(approval)
        with pytest.raises(host.HostError, match="approval"):
            host.respond_approval(repo, envelope["request_id"], "0" * 64, "accept")
        host.respond_approval(
            repo, envelope["request_id"], approval["request_sha256"], "accept"
        )
        with pytest.raises(host.HostError, match="approval"):
            host.respond_approval(
                repo, envelope["request_id"], approval["request_sha256"], "accept"
            )

    preview = host.preview_start(repo, envelope)
    saved = host.start(
        repo,
        envelope,
        preview["preview_id"],
        _transport_factory=lambda *args: fake,
        _approval_wait=owner_decision,
    )["records"][0]
    assert seen and seen[0]["details"]["kind"] == kind
    assert saved["state"] == "completed"
    assert saved["approval"]["handled"] is True
    assert host.result_for_review(repo, envelope["request_id"])["result"][
        "board_reporting_eligible"
    ]
    if kind == "file":
        assert (repo / "proof.txt").read_text() == "approved fixture change\n"
        assert saved["approved_file_hashes"]["proof.txt"]
        (repo / "proof.txt").write_text("drift after the approved file change\n")
        with pytest.raises(host.HostError, match="source is absent or drifted"):
            host.result_for_review(repo, envelope["request_id"])
    assert [
        packet for method, packet in fake.calls if method == "approval-response"
    ] == [{"id": 77, "result": {"decision": "accept"}}]


def test_stdio_forwards_server_request_before_its_own_rpc_reply(tmp_path):
    binary = tmp_path / "inert-approval-app"
    binary.write_text(
        "#!/usr/bin/env python3\n"
        "import json, sys\n"
        "request = json.loads(sys.stdin.readline())\n"
        "callback = {'id': request['id'], 'method': 'fixture/approve'}\n"
        "print(json.dumps(callback), flush=True)\n"
        "decision = json.loads(sys.stdin.readline())\n"
        "reply = {'id': request['id'], 'result': decision['result']}\n"
        "print(json.dumps(reply), flush=True)\n"
    )
    binary.chmod(0o700)
    transport = host.CodexStdio(tmp_path, str(binary), 5)
    try:

        def decide(packet):
            transport.send({"id": packet["id"], "result": {"decision": "decline"}})

        assert transport.request("fixture/start", {}, decide) == {"decision": "decline"}
    finally:
        transport.close()


@pytest.mark.parametrize(
    "text", ["Bearer\tfixture-token", "password\t=fixture-value", "echo a\u202ebc"]
)
def test_approval_presentation_rejects_decoded_secrets_and_invisible_controls(text):
    assert not host._safe_approval_details({"files": [{"diff": text}]})


def test_file_approval_preview_matches_only_the_displayed_preimage():
    patch = "@@ -2 +2 @@\n-old\n+new\n"
    assert (
        host._bounded_patch_postimage(b"line\nold\nend\n", patch) == b"line\nnew\nend\n"
    )
    with pytest.raises(host.HostError, match="original source"):
        host._bounded_patch_postimage(b"line\ndifferent\nend\n", patch)
    with pytest.raises(host.HostError, match="Unexpected content"):
        host._bounded_patch_postimage(b"line\nold\n", patch + "--- a/other.txt\n")


def test_unobserved_file_completion_cannot_make_a_result_reviewable(agenda):
    repo, envelope, _ = agenda
    turn = {
        "status": "completed",
        "items": [
            {
                "type": "agentMessage",
                "id": "final-answer",
                "phase": "final_answer",
                "text": "Fixture final answer",
            }
        ],
    }
    record = {"envelope": envelope, "pending_file_approval": {"item_id": "file-change"}}
    result = host._result(repo, record, turn, host._FinalAnswers(1024))
    assert result["stale_binding"] is True
    assert result["board_reporting_eligible"] is False


@pytest.mark.parametrize("failure", [False, True])
def test_account_metadata_has_no_project_overrides_or_execution(agenda, failure):
    repo, env, _ = agenda
    calls = []
    closed = []

    class MetadataOnly:
        def initialize(self):
            calls.append("initialize")

        def request(self, method, params):
            calls.append(method)
            assert method == "account/read"
            assert params == {"refreshToken": False}
            if failure:
                raise host.WireError("metadata unavailable")
            return {
                "account": {
                    "type": "chatgpt",
                    "email": "private@example.test",
                    "secret": "not-returned",
                }
            }

        def close(self):
            closed.append(True)

    def factory(*args):
        assert args[-1] == []
        return MetadataOnly()

    if failure:
        with pytest.raises(host.WireError):
            host.account_metadata(
                repo, codex_path=env["codex_executable"], _transport_factory=factory
            )
    else:
        result = host.account_metadata(
            repo, codex_path=env["codex_executable"], _transport_factory=factory
        )
        assert result["account_type"] == "chatgpt"
        assert result["execution_readiness_verified"] is False
        assert "private@example.test" not in json.dumps(result)
        assert "not-returned" not in json.dumps(result)
    assert calls == ["initialize", "account/read"]
    assert closed == [True]


@pytest.mark.parametrize("legacy", [False, True])
def test_closed_approval_reconciles_interrupted_without_resend(agenda, legacy):
    repo, env, _ = agenda
    old = start(repo, env, FakeCodex(repo, behavior="approval"))["records"][0]
    if legacy:
        host._change(repo, env["request_id"], "awaiting-approval")
        old = execution(repo)
    follow = FakeCodex(
        repo,
        turns=[
            {
                "id": "turn-a",
                "status": "interrupted",
                "items": [
                    {
                        "id": "user-a",
                        "type": "userMessage",
                        "clientId": env["request_id"],
                        "content": [],
                    }
                ],
            }
        ],
    )
    saved = host.reconcile(
        repo, env["request_id"], _transport_factory=lambda *args: follow
    )["records"][0]
    assert saved["state"] == "cancelled"
    assert saved["failure"]["code"] == "turn_interrupted"
    assert saved["dispatch_reserved"] is True
    assert saved["approval"] == old["approval"]
    assert saved["result"]["board_reporting_eligible"] is False
    assert "turn/start" not in dict(follow.calls)
    assert "thread/resume" not in dict(follow.calls)
    with pytest.raises(host.HostError, match="reserved"):
        host.preview_start(repo, env)
