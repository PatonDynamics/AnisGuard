"""Qualification of the station's actual board, adapter, and stdio entry points."""

from __future__ import annotations

import copy
import json
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from threading import Barrier, Event

import pytest

import liaison
from anisguard.liaison import liaison_adapter as adapter
from anisguard.liaison import liaison_antigravity as antigravity
from anisguard.liaison import liaison_host as host
from anisguard.liaison import liaison_station as station
from anisguard.paths import REPO_ROOT
from tests.test_liaison_adapter import request_for
from tests.test_liaison_host import (
    _inert_recovery_binary,
    _wait_until,
    update,
)
from tests.test_liaison_host import agenda as host_agenda

SCRIPT = REPO_ROOT / "scripts/liaison_station.py"
agenda = host_agenda
INERT_AG_EXECUTABLE = {"path": "/fixture/agy", "sha256": "a" * 64, "version": "1.4.2"}


def _cli(repo, action, *options):
    return [sys.executable, str(SCRIPT), action, "--repo", str(repo), *options]


def _invoke(repo, action, *options):
    completed = subprocess.run(
        _cli(repo, action, *options), capture_output=True, text=True, timeout=8
    )
    assert completed.returncode == 0, completed.stderr
    return json.loads(completed.stdout)


def _serve(repo, executable=None):
    executable = executable or repo / "recovery-inert-codex"
    return subprocess.Popen(
        _cli(repo, "serve", "--codex-path", str(executable)),
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )


def _stop_process(process):
    if process.poll() is None:
        process.kill()
    return process.communicate(timeout=5)


def _wire_binary(repo, behavior, *, managed_edit=None):
    binary = _inert_recovery_binary(repo)
    if behavior == "crash":
        return binary
    text = binary.read_text()
    emit_completion = """
  turn['status']='completed'
  turn['items'].append({'id':'answer-a','type':'agentMessage','text':'Station proof'})
  save(turn)
  emit({'method':'turn/completed','params':{'threadId':'thread-a','turn':turn}})
"""
    emit_interrupt = """
 elif method=='turn/interrupt':
  turn['status']='interrupted'
  save(turn)
  emit({'method':'turn/completed','params':{'threadId':'thread-a','turn':turn}})
  result={}
"""
    if behavior in {"complete", "slow-preflight", "parallel"}:
        if behavior == "parallel":
            emit_completion = (
                "\n  while not Path('release-codex').exists():\n"
                "   __import__('time').sleep(0.01)\n" + emit_completion
            )
        text = text.replace("  if False:os._exit(17)\n", emit_completion)
        if behavior == "slow-preflight":
            text = text.replace(
                " elif method=='thread/start':result=config()",
                " elif method=='thread/start':\n"
                "  __import__('time').sleep(2.2)\n"
                "  result=config()",
            )
    elif behavior == "interrupt":
        text = text.replace(
            " elif method=='thread/read'",
            emit_interrupt + " elif method=='thread/read'",
        )
    elif behavior == "approval":
        text = text.replace(
            "  if False:os._exit(17)\n",
            "  emit({'id':'approval-a','method':"
            "'item/commandExecution/requestApproval','params':{}})\n",
        )
    elif behavior in {"command-approval", "file-approval"}:
        method = (
            host.COMMAND_APPROVAL
            if behavior == "command-approval"
            else host.FILE_APPROVAL
        )
        if behavior == "command-approval":
            details = "  params.update(command='printf fixture', cwd=os.getcwd())\n"
            apply_change = ""
        else:
            path, before, after = managed_edit or (
                "proof.txt",
                "inert source evidence\n",
                "approved inert fixture\n",
            )
            changes = [
                {
                    "path": path,
                    "diff": f"@@ -1 +1 @@\n-{before}+{after}",
                    "kind": {"type": "update", "move_path": None},
                }
            ]
            details = (
                f"  changes={changes!r}\n"
                + """  emit({
   'method':'item/started','params':{**params,'item':{
   'id':'approval-item','type':'fileChange','changes':changes}}})
"""
            )
            apply_change = (
                "  if p['result']['decision'] == 'accept':\n"
                f"   Path({path!r}).write_text({after!r})\n"
                """   emit({'method':'item/completed','params':{**params,'item':{
    'id':'approval-item','type':'fileChange','status':'completed','changes':changes}}})
"""
            )
        text = text.replace(
            "  if False:os._exit(17)\n",
            "  params={'threadId':'thread-a','turnId':'turn-a',"
            "'itemId':'approval-item','reason':'Fixture review'}\n"
            + details
            + f"  emit({{'id':'approval-a','method':{method!r},'params':params}})\n",
        ).replace(
            " p=json.loads(line);method=p['method']\n",
            " p=json.loads(line)\n"
            " if p.get('id') == 'approval-a' and 'result' in p:\n"
            "  Path('approval-response.json').write_text(json.dumps(p))\n"
            + apply_change
            + emit_completion
            + "  continue\n"
            " method=p['method']\n",
        )
    binary.write_text(text)
    return binary


def _objective(
    repo,
    env,
    *,
    behavior="complete",
    schedule=None,
    objective_id="proof",
    managed_edit=None,
):
    binary = _wire_binary(repo, behavior, managed_edit=managed_edit)
    prepared = adapter.prepare(repo, request_for(env), codex_path=str(binary))
    trigger = (
        {"kind": "time", "at": liaison._stamp(schedule)}
        if schedule
        else {"kind": "event"}
    )
    return {
        "objective_id": objective_id,
        "repo_scope": str(repo),
        "title": "Read evidence",
        "trigger": trigger,
        "expires_at": liaison._stamp(liaison._now() + timedelta(minutes=3)),
        "budget_seconds": env["timeout_seconds"],
        "budget_output_bytes": env["output_max_bytes"],
        "workers": [
            {
                "prepared": prepared,
                "acknowledge_preview_id": prepared["preview"]["preview_id"],
            }
        ],
    }


def _arm(repo, objective):
    preview = station.preview(repo, objective)
    return station.arm(repo, objective, preview["preview_id"])


def _antigravity_objective(repo, monkeypatch, suffix=""):
    source = repo / f"ag-proof{suffix}.txt"
    source.write_text("Inert Antigravity source evidence.\n")
    update(
        repo,
        "submit_task",
        task_id=f"ag-task{suffix}",
        title="Independent Antigravity check",
        brief="Read supplied fixture evidence",
        success_condition="Return a short reviewable answer",
        declared_files=[source.name],
        depends_on=[],
    )
    update(
        repo,
        "claim_task",
        actor="ag-worker",
        client="antigravity",
        task_id=f"ag-task{suffix}",
        lease_seconds=600,
        files=[source.name],
    )
    monkeypatch.setattr(antigravity, "_executable", lambda: INERT_AG_EXECUTABLE)
    request = {
        "repo_scope": str(repo),
        "session_id": "session-a",
        "task_id": f"ag-task{suffix}",
        "request_id": f"ag-request{suffix}",
        "lead": "ag-worker",
        "allowed_paths": [source.name],
        "owner_start_ack": antigravity.START_ACK,
        "model": "gemini-3.8-flash-low",
        "effort": "low",
        "timeout_seconds": 10,
        "output_max_bytes": 1024,
    }
    prepared = antigravity.prepare(repo, request)
    return {
        "objective_id": f"proof-ag{suffix}",
        "repo_scope": str(repo),
        "title": "Read Antigravity evidence",
        "trigger": {"kind": "event"},
        "expires_at": liaison._stamp(liaison._now() + timedelta(minutes=3)),
        "budget_seconds": request["timeout_seconds"],
        "budget_output_bytes": request["output_max_bytes"],
        "workers": [
            {
                "prepared": prepared,
                "acknowledge_preview_id": prepared["preview"]["preview_id"],
            }
        ],
    }


def _parallel_fixture_worker(repo, *, worker_failure=False, hold_peerworkstation=False):
    # Exercise the real adapter and reservation code in a killable process.
    # Only the provider subprocess is replaced, so the test cannot start a turn.
    script = """
import sys, time
from pathlib import Path
from anisguard.liaison import liaison_antigravity as ag
from anisguard.liaison import liaison_station as station
from tests.test_liaison_antigravity import _output
from tests.test_liaison_station import INERT_AG_EXECUTABLE

repo = Path(sys.argv[1])
ag._executable = lambda: INERT_AG_EXECUTABLE
def run(envelope, frame, cancelled):
    assert b'Inert Antigravity source evidence' in frame
    assert ag.inspect(repo, envelope['request_id'])['records'][0]['dispatch_reserved']
    with (repo / 'antigravity-invocations').open('a') as calls:
        calls.write(envelope['request_id'] + '\\n')
    while not (repo / 'release-antigravity').exists():
        if cancelled():
            return ag.Execution('cancelled-locally')
        time.sleep(0.01)
    if sys.argv[2] == '1':
        raise RuntimeError('Fixture provider failure after the durable reservation')
    return ag.Execution(
        'exited', _output('Antigravity proof'), 0, hook_started=True, input_written=True
    )
ag._run = run
if sys.argv[3] == '1':
    from pytest import MonkeyPatch
    from tests.test_liaison_peerworkstation import connect_fixture
    def hold_peer(message, response):
        if message['operation'] == 'run':
            while not (repo / 'release-peerworkstation').exists():
                time.sleep(0.01)
    connect_fixture(repo, MonkeyPatch(), hold_peer)
station.serve(repo, codex_path=str(repo / 'recovery-inert-codex'), poll_seconds=0.05)
"""
    return subprocess.Popen(
        [
            sys.executable,
            "-c",
            script,
            str(repo),
            str(int(worker_failure)),
            str(int(hold_peerworkstation)),
        ],
        cwd=SCRIPT.parents[1],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )


def _row(repo, objective_id="proof"):
    return station.inspect(repo, objective_id)["objectives"][0]


def _wire(repo):
    return [
        json.loads(line)["method"]
        for line in (repo / "inert-rpc.jsonl").read_text().splitlines()
    ]


@pytest.mark.parametrize("antigravity_outcome", ["complete", "stop", "failure"])
def test_independent_provider_slots_overlap_and_route_stop_and_review(
    agenda, monkeypatch, antigravity_outcome
):
    repo, env, _ = agenda
    codex = _objective(repo, env, behavior="parallel")
    ag = _antigravity_objective(repo, monkeypatch)
    old_approval = station._approval(codex)
    assert station.preview(repo, codex)["preview_id"] == old_approval["preview_id"]
    assert station.preview(repo, ag)["workers"][0]["provider_network"] is True
    mixed = copy.deepcopy(codex)
    mixed["workers"].extend(ag["workers"])
    with pytest.raises(station.StationError, match="one provider"):
        station.preview(repo, mixed)
    for objective in (codex, ag):
        _arm(repo, objective)
        station.control(repo, objective["objective_id"], "wake")
    worker = _parallel_fixture_worker(
        repo, worker_failure=antigravity_outcome == "failure"
    )
    try:
        _wait_until(
            lambda: (
                "turn/start" in _wire(repo)
                and (repo / "antigravity-invocations").exists()
            ),
            "Both providers must start while the other is held",
        )
        codex_row = _row(repo)
        ag_row = _row(repo, "proof-ag")
        assert codex_row["state"] == ag_row["state"] == "working"
        assert codex_row["workers"][0]["execution_provider"] == "codex"
        assert ag_row["workers"][0]["execution_provider"] == "antigravity"
        if antigravity_outcome == "stop":

            def unavailable(*args):
                raise antigravity.TransportError("Fixture journal read failure")

            with monkeypatch.context() as context:
                context.setattr(antigravity, "inspect", unavailable)
                view = station.inspect(repo)
                assert view["provider_journals"] == {
                    "codex": "available",
                    "antigravity": "unavailable",
                }
                stop = station.control(repo, "proof-ag", "stop")["objectives"][0]
                assert stop["stop_reason"] == "owner"
                assert stop["workers"][0]["host_journal_status"] == "unavailable"
            _wait_until(
                lambda: _row(repo, "proof-ag")["state"] == "stop-unconfirmed",
                "Antigravity should retain unconfirmed remote cancellation",
            )
            assert _row(repo)["state"] == "working"
            assert (
                _row(repo, "proof-ag")["workers"][0]["remote_cancellation_confirmed"]
                is False
            )
            queued = _antigravity_objective(repo, monkeypatch, suffix="-next")
            _arm(repo, queued)
            station.control(repo, "proof-ag-next", "wake")
        elif antigravity_outcome == "failure":
            (repo / "release-antigravity").touch()
            _wait_until(
                lambda: _row(repo, "proof-ag")["state"] == "needs-reconciliation",
                "The failed provider must retain its original reservation",
            )
            assert _row(repo, "proof-ag")["workers"][0]["result_code"] == (
                "station-worker-failed"
            )
            assert _row(repo)["state"] == "working"
        else:
            (repo / "release-antigravity").touch()
            _wait_until(
                lambda: _row(repo, "proof-ag")["state"] == "awaiting-review",
                "Antigravity result was not available while Codex was held",
            )
            review = station.result_for_review(repo, "proof-ag", "ag-request")
            assert review["repo_scope"] == str(repo)
            assert review["objective_id"] == "proof-ag"
            assert review["request_id"] == "ag-request"
            assert review["result"]["answer"] == "Antigravity proof"
            assert not review["result"]["board_result_accepted"]
            assert (
                station.saved_result(repo, "proof-ag", "ag-request")["review_state"]
                == "current"
            )
            inspect_antigravity = antigravity.inspect

            def still_owned(*args):
                status = inspect_antigravity(*args)
                status["records"][0]["owned_process_pid"] = 123
                return status

            with monkeypatch.context() as context:
                context.setattr(antigravity, "inspect", still_owned)
                with pytest.raises(station.StationError, match="unavailable"):
                    station.result_for_review(repo, "proof-ag", "ag-request")
                with pytest.raises(station.StationError, match="unavailable"):
                    station.saved_result(repo, "proof-ag", "ag-request")
            update(
                repo,
                "report_done",
                actor="ag-worker",
                client="antigravity",
                task_id="ag-task",
                summary="Report the bounded Antigravity fixture result",
                evidence_ids=[],
            )
            with pytest.raises(antigravity.TransportError, match="binding drifted"):
                station.result_for_review(repo, "proof-ag", "ag-request")
            saved = station.saved_result(repo, "proof-ag", "ag-request")
            assert saved["review_state"] == "historical"
            assert saved["result"]["answer"] == "Antigravity proof"
            assert saved["result"]["board_reporting_eligible"] is False
            board = repo / liaison.STATE_RELATIVE
            displaced_board = board.rename(board.with_suffix(".fixture-backup"))
            board.symlink_to(displaced_board)
            try:
                with pytest.raises(liaison.LiaisonError, match="Symlink path refused"):
                    station.saved_result(repo, "proof-ag", "ag-request")
            finally:
                board.unlink()
                displaced_board.rename(board)
        (repo / "release-codex").touch()
        _wait_until(
            lambda: _row(repo)["state"] == "awaiting-review",
            "Codex did not independently finish its approved request",
        )
        review = station.result_for_review(repo, "proof", "request-a")
        assert review["repo_scope"] == str(repo)
        assert review["objective_id"] == "proof"
        assert review["request_id"] == "request-a"
        assert review["result"]["answer"] == "Station proof"
        with pytest.raises(station.StationError, match="unavailable"):
            station.result_for_review(repo, "proof", "ag-request")
        assert _wire(repo).count("turn/start") == 1
        assert (repo / "antigravity-invocations").read_text().splitlines() == [
            "ag-request"
        ]
        if antigravity_outcome == "stop":
            assert _row(repo, "proof-ag-next")["state"] == "armed"
            assert _row(repo, "proof-ag-next")["workers"][0]["state"] == "pending"
    finally:
        (repo / "release-codex").touch()
        _stop_process(worker)


def _coordinated_parallel_objective(repo, provider, *, suffix=""):
    label = provider + suffix
    source = f"{label}-proof.txt"
    (repo / source).write_text(f"Inert {provider.capitalize()} source evidence.\n")
    update(
        repo,
        "submit_task",
        coordinator_generation=1,
        task_id=f"{label}-task",
        title=f"Read {label} evidence",
        brief="Read the supplied fixture evidence",
        success_condition="Return a short reviewable answer",
        declared_files=[source],
        depends_on=[],
    )
    lead = {
        "codex": "codex",
        "antigravity": "ag-worker",
        "peerworkstation": "peer-worker",
    }[provider]
    update(
        repo,
        "claim_task",
        actor="worker" if provider == "codex" else lead,
        client=provider,
        task_id=f"{label}-task",
        lease_seconds=600,
        files=[source],
    )
    module = station.ADAPTERS[provider]
    model, effort = {
        "codex": ("requested-model", "high"),
        "antigravity": ("gemini-3.8-flash-low", "low"),
        "peerworkstation": ("deepseek-flash", "none"),
    }[provider]
    request = {
        "repo_scope": str(repo),
        "session_id": "session-a",
        "task_id": f"{label}-task",
        "request_id": f"{label}-request",
        "lead": lead,
        "allowed_paths": [source],
        "owner_start_ack": host.START_ACK if provider == "codex" else module.START_ACK,
        "model": model,
        "effort": effort,
        "timeout_seconds": 20,
        "output_max_bytes": 1024,
    }
    if provider == "codex":
        binary = _wire_binary(repo, "parallel")
        prepared = module.prepare(repo, request, codex_path=str(binary))
    else:
        prepared = module.prepare(repo, request)
    return {
        "objective_id": label,
        "repo_scope": str(repo),
        "title": f"Read {label} evidence",
        "trigger": {"kind": "event"},
        "expires_at": liaison._stamp(liaison._now() + timedelta(minutes=3)),
        "budget_seconds": request["timeout_seconds"],
        "budget_output_bytes": request["output_max_bytes"],
        "review_between_steps": True,
        "workers": [
            {
                "prepared": prepared,
                "acknowledge_preview_id": prepared["preview"]["preview_id"],
            }
        ],
    }


def _start_parallel_session(repo, monkeypatch):
    monkeypatch.setattr(antigravity, "_executable", lambda: INERT_AG_EXECUTABLE)
    update(
        repo,
        "start_session",
        goal="Exercise independent provider dispatch with inert transports",
        owner_start_ack=liaison.START_ATTESTATION,
        ttl_seconds=600,
        coordinator_contract=1,
    )


@pytest.mark.parametrize("provider", ["antigravity", "peerworkstation"])
def test_provider_dispatch_refuses_external_board_writer(
    tmp_path, monkeypatch, provider
):
    repo = tmp_path
    _start_parallel_session(repo, monkeypatch)
    objective = _coordinated_parallel_objective(repo, provider)
    _arm(repo, objective)
    station.control(repo, provider, "wake")
    work, _ = station._take(repo)
    assert work is not None and work.action == "start"

    module = station.ADAPTERS[provider]
    boundary = "_run" if provider == "antigravity" else "_connect"
    monkeypatch.setattr(
        module, boundary, lambda *args, **kwargs: pytest.fail("External board writer")
    )
    marker = repo / liaison.LOCK_RELATIVE
    marker.write_text("Independent board writer marker")
    station._execute(repo, work, 0.05, {})
    assert marker.read_text() == "Independent board writer marker"
    assert module.inspect(repo)["records"] == []
    row = _row(repo, provider)
    assert row["state"] == "failed"
    assert row["workers"][0]["result_code"] == "adapter-start-refused"


def test_slow_antigravity_executable_check_leaves_station_stop_available(
    agenda, monkeypatch, record_property
):
    repo, _env, _ = agenda
    _arm(repo, _antigravity_objective(repo, monkeypatch))
    station.control(repo, "proof-ag", "wake")
    work, _ = station._take(repo)
    assert work is not None and work.action == "start"
    verifying = Event()
    release = Event()

    def slow_executable_check():
        verifying.set()
        assert release.wait(10), "test did not release executable verification"
        return INERT_AG_EXECUTABLE

    monkeypatch.setattr(antigravity, "_executable", slow_executable_check)
    monkeypatch.setattr(
        antigravity, "_run", lambda *args: pytest.fail("Stopped task reached transport")
    )
    with ThreadPoolExecutor(max_workers=1) as pool:
        result = pool.submit(station._execute, repo, work, 0.05, {})
        try:
            assert verifying.wait(5), "adapter did not begin executable verification"
            started = time.monotonic()
            stopped = station.control(repo, "proof-ag", "stop")
            record_property(
                "stop_seconds_during_executable_check", time.monotonic() - started
            )
            assert stopped["objectives"][0]["stop_reason"] == "owner"
        finally:
            release.set()
        result.result(timeout=5)
    assert _row(repo, "proof-ag")["state"] == "stopped"
    assert antigravity.inspect(repo)["records"] == []


def test_three_provider_slots_overlap_and_preserve_dispatch_receipts(
    tmp_path, monkeypatch
):
    repo = tmp_path
    _start_parallel_session(repo, monkeypatch)
    providers = ("codex", "antigravity", "peerworkstation")
    objectives = {
        provider: _coordinated_parallel_objective(repo, provider)
        for provider in providers
    }
    queued = _coordinated_parallel_objective(repo, "antigravity", suffix="-next")
    for objective in (*objectives.values(), queued):
        _arm(repo, objective)
        station.control(repo, objective["objective_id"], "wake")
    duplicate = {**objectives["antigravity"], "objective_id": "duplicate-attempt"}
    with pytest.raises(station.StationError, match="already belongs to an objective"):
        _arm(repo, duplicate)

    codex_marker = repo / "inert-rpc.jsonl"
    peer_marker = repo / "inert-peer" / "calls"
    ag_marker = repo / "antigravity-invocations"

    def wire_starts():
        return {
            "codex": _wire(repo).count("turn/start") if codex_marker.exists() else 0,
            "antigravity": (
                len(ag_marker.read_text().splitlines()) if ag_marker.exists() else 0
            ),
            "peerworkstation": len(peer_marker.read_text())
            if peer_marker.exists()
            else 0,
        }

    worker = _parallel_fixture_worker(repo, hold_peerworkstation=True)
    try:
        try:
            _wait_until(
                lambda: wire_starts() == dict.fromkeys(providers, 1),
                "All three transports must commit a start before any release",
            )
        except pytest.fail.Exception as exc:
            states = {
                row["objective_id"]: row["state"]
                for row in station.inspect(repo)["objectives"]
            }
            pytest.fail(
                f"{exc}. Wire starts: {wire_starts()}. Station states: {states}"
            )
        during = station.inspect(repo)
        rows = {row["objective_id"]: row for row in during["objectives"]}
        assert rows["antigravity-next"]["state"] == "armed"
        assert rows["antigravity-next"]["workers"][0]["state"] == "pending"
        reservations = [
            event for event in during["events"] if event["event"] == "dispatch-reserved"
        ]
        assert {
            (event["objective_id"], event["request_id"]) for event in reservations
        } == {(provider, f"{provider}-request") for provider in providers}
        for provider in providers:
            assert rows[provider]["state"] == "working"
            journal = station.ADAPTERS[provider].inspect(repo, f"{provider}-request")[
                "records"
            ]
            assert len(journal) == 1
            assert journal[0]["dispatch_reserved"] is True
        second = subprocess.run(
            _cli(repo, "serve", "--codex-path", str(repo / "recovery-inert-codex")),
            capture_output=True,
            text=True,
            timeout=5,
        )
        assert second.returncode != 0
        assert "worker already owns this repository" in second.stderr
        station.control(repo, "antigravity-next", "stop")

        answers = {
            "codex": "Station proof",
            "antigravity": "Antigravity proof",
            "peerworkstation": "Offline peer answer.",
        }
        envelope_hashes = set()
        for provider, answer in answers.items():
            (repo / f"release-{provider}").touch()
            _wait_until(
                lambda provider=provider: (
                    _row(repo, provider)["state"] == "awaiting-review"
                ),
                f"{provider} did not finish its original request",
            )
            request_id = f"{provider}-request"
            objective = objectives[provider]
            preview = objective["workers"][0]["prepared"]["preview"]
            saved = station.saved_result(repo, provider, request_id)
            assert saved["repo_scope"] == str(repo)
            assert saved["execution_provider"] == provider
            assert saved["objective_id"] == provider
            assert saved["request_id"] == request_id
            assert saved["envelope_hash"] == preview["envelope_hash"]
            envelope_hashes.add(saved["envelope_hash"])
            assert saved["review_state"] == "current"
            assert saved["result"]["answer"] == answer
            answer_hash = liaison._sha(answer.encode())
            assert saved["result"]["answer_sha256"] == answer_hash
            assert _row(repo, provider)["workers"][0]["result_sha256"] == answer_hash
            with pytest.raises(station.StationError, match="hash differs"):
                station.review(repo, provider, request_id, "0" * 64, "accept")
            with pytest.raises(station.StationError, match="unavailable"):
                other = next(name for name in providers if name != provider)
                station.saved_result(repo, provider, f"{other}-request")
            station.review(repo, provider, request_id, answer_hash, "accept")
            assert _row(repo, provider)["state"] == "completed"
        assert wire_starts() == dict.fromkeys(providers, 1)
        assert _row(repo, "antigravity-next")["state"] == "stopped"
        assert len(envelope_hashes) == len(providers)
    finally:
        for provider in providers:
            (repo / f"release-{provider}").touch()
        _stop_process(worker)


def test_one_objective_retains_the_three_provider_handoffs(tmp_path, monkeypatch):
    repo = tmp_path
    _start_parallel_session(repo, monkeypatch)
    answers = {
        "codex": "Station proof",
        "antigravity": "Antigravity proof",
        "peerworkstation": "Offline peer answer.",
    }
    plans = [_coordinated_parallel_objective(repo, provider) for provider in answers]
    objective = {
        **plans[0],
        "objective_id": "three-role-proof",
        "workers": [plan["workers"][0] for plan in plans],
        "budget_seconds": sum(plan["budget_seconds"] for plan in plans),
        "budget_output_bytes": sum(plan["budget_output_bytes"] for plan in plans),
    }
    armed = _arm(repo, objective)["objectives"][0]
    objective_id = armed["objective_id"]
    objective_hash = armed["plan_sha256"]
    initial = station.dialogue(repo, objective_id, objective_hash)
    assert [entry["provider"] for entry in initial["contributions"]] == list(answers)
    assert {entry["journal_state"] for entry in initial["contributions"]} == {
        "not_dispatched"
    }
    assert {entry["role"] for entry in initial["messages"]} == {"Direction"}
    assert all("request_id" not in entry for entry in initial["messages"])
    assert {entry["task_id"] for entry in initial["messages"]} == {
        entry["task_id"] for entry in initial["contributions"]
    }
    with pytest.raises(station.StationError, match="binding differs"):
        station.dialogue(repo, objective_id, "0" * 64)

    station.control(repo, objective_id, "wake")
    process = _parallel_fixture_worker(repo, hold_peerworkstation=True)
    try:
        for index, (provider, answer) in enumerate(answers.items()):
            (repo / f"release-{provider}").touch()
            step = _wait_until(
                lambda index=index: _row(repo, objective_id)["workers"][index].get(
                    "review_pending"
                ),
                f"{provider} did not reach its original review",
            )
            assert step
            row = _row(repo, objective_id)
            assert all(
                worker["state"] == "pending" for worker in row["workers"][index + 1 :]
            )
            station.review(
                repo,
                objective_id,
                f"{provider}-request",
                liaison._sha(answer.encode()),
                "accept",
            )
        assert _row(repo, objective_id)["state"] == "completed"
        final = station.dialogue(repo, objective_id, objective_hash)
        assert {entry["journal_state"] for entry in final["contributions"]} == {
            "answer_retained"
        }
        assert [
            (entry["client"], entry["text"])
            for entry in final["messages"]
            if entry["role"] == "Worker answer"
        ] == list(answers.items())
        assert [
            entry["text"]
            for entry in final["messages"]
            if entry["role"] == "Station review"
        ] == ["Accepted"] * 3
    finally:
        for provider in answers:
            (repo / f"release-{provider}").touch()
        _stop_process(process)


def test_two_persisted_station_reservations_never_start_again(agenda, monkeypatch):
    repo, env, _ = agenda
    for objective in (_objective(repo, env), _antigravity_objective(repo, monkeypatch)):
        _arm(repo, objective)
        station.control(repo, objective["objective_id"], "wake")
    first, _ = station._take(repo)
    second, _ = station._take(repo, {station._provider(first.worker)})
    assert first.action == second.action == "start"
    assert {station._provider(first.worker), station._provider(second.worker)} == {
        "codex",
        "antigravity",
    }
    worker = _parallel_fixture_worker(repo)
    try:
        _wait_until(
            lambda: all(
                row["state"] == "needs-reconciliation"
                for row in station.inspect(repo)["objectives"]
            ),
            "Restart did not preserve both reservations with missing host journals",
        )
        assert _wire(repo).count("turn/start") == 0
        assert not (repo / "antigravity-invocations").exists()
        assert (
            len(
                [
                    event
                    for event in station.inspect(repo)["events"]
                    if event["event"] == "dispatch-reserved"
                ]
            )
            == 2
        )
    finally:
        _stop_process(worker)


@pytest.mark.skipif(
    not sys.platform.startswith("linux"), reason="Linux process birth proof"
)
def test_worker_loss_after_both_host_commits_reconciles_original_requests(
    agenda, monkeypatch
):
    repo, env, _ = agenda
    for objective in (
        _objective(repo, env, behavior="crash"),
        _antigravity_objective(repo, monkeypatch),
    ):
        _arm(repo, objective)
        station.control(repo, objective["objective_id"], "wake")
    worker = _parallel_fixture_worker(repo)
    try:
        _wait_until(
            lambda: (
                _row(repo)["workers"][0].get("host_state") == "running"
                and (repo / "antigravity-invocations").exists()
            ),
            "Both original provider requests must reach their send commits",
        )
        owned_pid = adapter.inspect(repo, "request-a")["records"][0][
            "owned_process_pid"
        ]
        assert owned_pid
    finally:
        _stop_process(worker)
    _wait_until(
        lambda: not (identity := host._process_snapshot(owned_pid)) or identity[1],
        "Original inert app-server remained live after EOF",
    )
    replacement = _parallel_fixture_worker(repo)
    try:
        _wait_until(
            lambda: (
                _row(repo)["state"] == "awaiting-review"
                and _row(repo, "proof-ag")["state"] == "needs-reconciliation"
            ),
            "Restart must reconcile Codex and retain the uncertain AG request",
        )
        assert _wire(repo).count("turn/start") == _wire(repo).count("thread/read") == 1
        assert (repo / "antigravity-invocations").read_text().splitlines() == [
            "ag-request"
        ]
        assert antigravity.inspect(repo, "ag-request")["records"][0]["state"] == (
            "sent-uncertain"
        )
        assert (
            len(
                [
                    event
                    for event in station.inspect(repo)["events"]
                    if event["event"] == "dispatch-reserved"
                ]
            )
            == 2
        )
    finally:
        _stop_process(replacement)


def test_event_approval_pause_resume_and_idle_stdio_dispatch(agenda):
    repo, env, _ = agenda
    objective = _objective(repo, env)
    exact = repo / "objective.json"
    exact.write_text(json.dumps(objective))
    preview = _invoke(repo, "preview", "--objective", exact.name)
    assert preview["workers"][0]["task"] == {
        "title": "Bounded response",
        "brief": "Reply with a short inert proof",
        "success_condition": "Caller reviews the short answer",
    }
    with pytest.raises(station.StationError, match="acknowledgement"):
        station.arm(repo, objective, "station-invalid")
    assert not (repo / station.STATE_RELATIVE).exists()
    _invoke(
        repo,
        "arm",
        "--objective",
        exact.name,
        "--acknowledge-preview",
        preview["preview_id"],
    )
    board_before = (repo / liaison.STATE_RELATIVE).read_bytes()
    prior_wire = _wire(repo)
    worker = _serve(repo)
    try:
        _wait_until(
            lambda: station.inspect(repo)["worker_active"], "worker lease absent"
        )
        second = subprocess.run(
            _cli(repo, "serve"), capture_output=True, text=True, timeout=5
        )
        assert second.returncode == 2 and "already owns" in second.stderr
        station.control(repo, "proof", "pause")
        station.control(repo, "proof", "wake")
        time.sleep(1.1)
        assert _row(repo)["state"] == "paused"
        assert _wire(repo) == prior_wire
        station.control(repo, "proof", "resume")
        _wait_until(
            lambda: _row(repo)["state"] == "awaiting-review", "event did not dispatch"
        )
        row = _row(repo)
        assert row["workers"][0]["host_state"] == "completed"
        assert row["workers"][0]["review_eligible_at_completion"] is True
        assert (
            adapter.result_for_review(repo, env["request_id"])["result"]["answer"]
            == "Station proof"
        )
        assert "Station proof" not in json.dumps(station.inspect(repo))
        assert "Reply with a short inert proof" not in json.dumps(station.inspect(repo))
        assert _wire(repo).count("turn/start") == 1
        assert (repo / liaison.STATE_RELATIVE).read_bytes() == board_before
        assert [event["event"] for event in station.inspect(repo)["events"]] == [
            "armed",
            "pause",
            "wake",
            "resume",
            "dispatch-reserved",
            "awaiting-review",
        ]
        (repo / "proof.txt").write_text("Evidence drift after worker completion")
        assert _row(repo)["workers"][0]["review_eligible_at_completion"] is True
        with pytest.raises(host.HostError, match="drifted"):
            adapter.result_for_review(repo, env["request_id"])
    finally:
        _stop_process(worker)
    assert station.inspect(repo)["worker_active"] is False


@pytest.mark.parametrize("authority", ["expired", "reported", "source-symlink"])
def test_saved_result_survives_claim_loss_without_reopening_or_writing(
    agenda, monkeypatch, authority
):
    repo, env, _ = agenda
    if authority == "expired":
        update(repo, "renew_session", ttl_seconds=1200)
    _arm(repo, _objective(repo, env))
    station.control(repo, "proof", "wake")
    worker = _serve(repo)
    try:
        _wait_until(
            lambda: _row(repo)["state"] == "awaiting-review",
            "Codex fixture did not complete",
        )
    finally:
        _stop_process(worker)

    current = station.saved_result(repo, "proof", "request-a")
    assert current["review_state"] == "current"
    assert current["result"]["board_reporting_eligible"] is True
    assert current["result"]["answer"] == "Station proof"
    assert current["repo_scope"] == str(repo)
    assert current["objective_id"] == "proof"
    assert current["request_id"] == "request-a"
    assert current["execution_provider"] == "codex"
    if authority == "expired":
        claim = liaison._state(repo)[0]["tasks"]["task-a"]["claim"]
        after_expiry = liaison._time(claim["expires_at"]) + timedelta(seconds=1)
        now = liaison._now
        monkeypatch.setattr(
            liaison, "_now", lambda value=None: now(value or after_expiry)
        )
    elif authority == "reported":
        update(
            repo,
            "report_done",
            actor="worker",
            client="codex",
            task_id="task-a",
            summary="Report the completed Codex fixture result",
            evidence_ids=[],
        )
    else:
        source = repo / "proof.txt"
        moved = source.rename(repo / "proof-moved.txt")
        source.symlink_to(moved)

    journal = repo / host.JOURNAL_RELATIVE / "request-a.json"
    tracked = [repo / liaison.STATE_RELATIVE, repo / station.STATE_RELATIVE, journal]
    before = [path.read_bytes() for path in tracked]
    wire_before = _wire(repo)
    strict_refusal = (
        "Symlink path refused"
        if authority == "source-symlink"
        else "Live task claim required"
    )
    with pytest.raises(liaison.LiaisonError, match=strict_refusal):
        station.result_for_review(repo, "proof", "request-a")
    saved = station.saved_result(repo, "proof", "request-a")
    assert saved == {
        **current,
        "review_state": "historical",
        "result": {**current["result"], "board_reporting_eligible": False},
    }
    assert [path.read_bytes() for path in tracked] == before
    assert _wire(repo) == wire_before
    assert wire_before.count("turn/start") == 1

    with pytest.raises(station.StationError, match="unavailable"):
        station.saved_result(repo, "wrong-objective", "request-a")
    with pytest.raises(station.StationError, match="unavailable"):
        station.saved_result(repo, "proof", "wrong-request")

    def unreadable(*args):
        raise OSError("Fixture live review storage is unavailable")

    with monkeypatch.context() as context:
        context.setattr(adapter, "result_for_review", unreadable)
        with pytest.raises(OSError, match="Fixture live review"):
            station.saved_result(repo, "proof", "request-a")

    tampered = json.loads(journal.read_bytes())
    tampered["result"]["answer"] = "Wrong bytes for this retained hash"
    journal.write_text(json.dumps(tampered))
    with pytest.raises(host.HostError, match="hash/size/safety mismatch"):
        station.saved_result(repo, "proof", "request-a")


def _two_step_objective(repo, env, *, behavior="complete"):
    (repo / "second.txt").write_text("Independent bounded source")
    update(
        repo,
        "submit_task",
        task_id="task-b",
        title="Second task",
        brief="Read second source",
        success_condition="Reply with one line",
        declared_files=["second.txt"],
        depends_on=[],
    )
    update(
        repo,
        "claim_task",
        actor="worker",
        client="codex",
        task_id="task-b",
        lease_seconds=600,
        files=["second.txt"],
    )
    objective = _objective(repo, env, behavior=behavior)
    second = request_for(env)
    second.update(
        task_id="task-b", request_id="request-b", allowed_paths=["second.txt"]
    )
    packet = adapter.prepare(
        repo, second, codex_path=str(repo / "recovery-inert-codex")
    )
    objective["workers"].append(
        {"prepared": packet, "acknowledge_preview_id": packet["preview"]["preview_id"]}
    )
    objective["budget_seconds"] *= 2
    objective["budget_output_bytes"] *= 2
    return objective


def test_scheduled_event_runs_once_in_order_with_no_viewer_or_server(agenda):
    repo, env, _ = agenda
    objective = _two_step_objective(repo, env)
    schedule = liaison._now() + timedelta(seconds=2)
    objective["trigger"] = {"kind": "time", "at": liaison._stamp(schedule)}
    assert _arm(repo, objective)["objectives"][0]["state"] == "armed"
    assert "turn/start" not in _wire(repo)
    worker = _serve(repo)
    try:
        _wait_until(
            lambda: station.inspect(repo)["worker_active"], "worker lease absent"
        )
        # The scheduled delay and both inert transport starts share the CPU.
        # Use the objective's approved worker time budget for this fixture wait.
        deadline = time.monotonic() + objective["budget_seconds"]
        row = _row(repo)
        while row["state"] in {"armed", "working"} and time.monotonic() < deadline:
            time.sleep(0.05)
            row = _row(repo)
        assert row["state"] == "awaiting-review", row
        dispatches = [
            event
            for event in station.inspect(repo)["events"]
            if event["event"] == "dispatch-reserved"
        ]
        assert [event["request_id"] for event in dispatches] == [
            "request-a",
            "request-b",
        ]
        assert all(liaison._time(event["at"]) >= schedule for event in dispatches)
        assert _wire(repo).count("turn/start") == 2
        assert all(
            worker["review_eligible_at_completion"] for worker in _row(repo)["workers"]
        )
    finally:
        _stop_process(worker)


@pytest.mark.parametrize(
    ("operation", "options", "reason"),
    [
        ("renew_session", {"ttl_seconds": 60}, "Session is inactive"),
        (
            "renew_claim",
            {
                "actor": "worker",
                "client": "codex",
                "task_id": "task-a",
                "lease_seconds": 60,
            },
            "Live task claim required",
        ),
    ],
)
def test_scheduled_wake_requires_board_authority_at_wake(
    agenda, operation, options, reason
):
    repo, env, _ = agenda
    now = liaison._now()
    objective = _objective(repo, env, schedule=now + timedelta(seconds=60))
    preview = station.preview(repo, objective)

    # The approval identifier is unchanged after renewal. Arming must check
    # that the live board still authorizes the exact scheduled time.
    update(repo, operation, now=now, **options)
    match = f"scheduled wake.*{reason}"
    with pytest.raises(station.StationError, match=match):
        station.preview(repo, objective)
    with pytest.raises(station.StationError, match=match):
        station.arm(repo, objective, preview["preview_id"])
    assert station.inspect(repo)["objectives"] == []
    assert adapter.inspect(repo)["records"] == []


@pytest.mark.skipif(
    not sys.platform.startswith("linux"), reason="Linux process birth proof"
)
def test_real_station_crash_reconciles_original_request_without_repeat_dispatch(agenda):
    repo, env, _ = agenda
    objective = _objective(repo, env, behavior="crash")
    objective["review_between_steps"] = True
    _arm(repo, objective)
    station.control(repo, "proof", "wake")
    worker = _serve(repo)
    try:
        _wait_until(
            lambda: _row(repo)["workers"][0]["host_state"] == "running",
            "original inert worker did not enter its turn",
        )
        record = adapter.inspect(repo, env["request_id"])["records"][0]
        assert record["owned_process_pid"] and record["turn_id"] == "turn-a"
        _stop_process(worker)
        _wait_until(
            lambda: (
                "Recovered after inert coordinator crash"
                in (repo / "inert-thread.json").read_text()
            ),
            "inert app-server failed to retain its completion",
        )
        _wait_until(
            lambda: (
                not (identity := host._process_snapshot(record["owned_process_pid"]))
                or identity[1]
            ),
            "inert app-server remained live after EOF",
        )
    finally:
        _stop_process(worker)
    replacement = _serve(repo)
    try:
        _wait_until(
            lambda: _row(repo)["state"] == "awaiting-review",
            "station restart did not reconcile",
        )
        recovery = adapter.inspect(repo, env["request_id"])["records"][0]
        assert (recovery["thread_id"], recovery["turn_id"]) == (
            record["thread_id"],
            record["turn_id"],
        )
        assert _wire(repo).count("turn/start") == _wire(repo).count("thread/read") == 1
        assert [event["event"] for event in station.inspect(repo)["events"]].count(
            "dispatch-reserved"
        ) == 1
        result = station.saved_result(repo, "proof", env["request_id"])["result"]
        assert result["answer"] == "Recovered after inert coordinator crash"
        completed = station.review(
            repo, "proof", env["request_id"], result["answer_sha256"], "accept"
        )
        assert completed["objectives"][0]["state"] == "completed"
        assert _wire(repo).count("turn/start") == 1
    finally:
        _stop_process(replacement)


def test_stop_interrupts_original_turn_and_never_runs_another(agenda):
    repo, env, _ = agenda
    _arm(repo, _objective(repo, env, behavior="interrupt"))
    station.control(repo, "proof", "wake")
    worker = _serve(repo)
    try:
        _wait_until(
            lambda: _row(repo)["workers"][0]["host_state"] == "running",
            "original inert worker did not enter its turn",
        )
        assert (
            station.control(repo, "proof", "stop")["objectives"][0]["state"]
            == "stopping"
        )
        _wait_until(
            lambda: _row(repo)["state"] == "stopped", "interrupt was not observed"
        )
        assert _row(repo)["workers"][0]["host_state"] == "cancelled"
        assert (
            _wire(repo).count("turn/start") == _wire(repo).count("turn/interrupt") == 1
        )
        with pytest.raises(station.StationError, match="unavailable"):
            station.control(repo, "proof", "resume")
    finally:
        _stop_process(worker)


def test_closed_approval_requires_recovery_without_live_pending_flag(agenda):
    repo, env, _ = agenda
    _arm(repo, _objective(repo, env, behavior="approval"))
    station.control(repo, "proof", "wake")
    worker = _serve(repo)
    try:
        _wait_until(
            lambda: _row(repo)["state"] == "needs-reconciliation",
            "approval state absent",
        )
        assert _row(repo)["workers"][0]["approval_pending"] is False
        assert _row(repo)["workers"][0]["host_state"] == "reconciliation-required"
        assert "approval" not in _row(repo)["workers"][0]
        assert "reconcile" in _row(repo)["available_actions"]
        time.sleep(1.1)
        assert _wire(repo).count("turn/start") == 1 and "thread/read" not in _wire(repo)
        assert (
            adapter.inspect(repo, env["request_id"])["records"][0]["approval"][
                "handled"
            ]
            is False
        )
    finally:
        _stop_process(worker)


@pytest.mark.parametrize(
    ("kind", "decision"),
    [("command", "accept"), ("file", "decline"), ("file", "accept")],
)
def test_exact_owner_decision_reaches_original_stdio_approval(agenda, kind, decision):
    repo, env, _ = agenda
    objective = _objective(repo, env, behavior=f"{kind}-approval")
    objective["review_between_steps"] = True
    _arm(repo, objective)
    station.control(repo, "proof", "wake")
    process = _serve(repo)
    try:
        approval = _wait_until(
            lambda: _row(repo)["workers"][0].get("approval"), "no live approval"
        )
        assert approval["request_id"] == env["request_id"]
        assert approval["details"]["kind"] == kind
        assert approval["allowed_decisions"] == ["accept", "decline"]
        request_hash = approval["request_sha256"]
        with pytest.raises(station.StationError, match="differs"):
            station.approve(repo, "proof", env["request_id"], "0" * 64, decision)
        with pytest.raises(station.StationError, match="does not match"):
            station.approve(repo, "proof", "different", request_hash, decision)
        assert not (repo / "approval-response.json").exists()
        station.approve(repo, "proof", env["request_id"], request_hash, decision)
        _wait_until(
            lambda: _row(repo)["state"] == "awaiting-review", "turn did not continue"
        )
        assert json.loads((repo / "approval-response.json").read_text()) == {
            "id": "approval-a",
            "result": {"decision": decision},
        }
        assert "approval" not in _row(repo)["workers"][0]
        if kind == "file" and decision == "accept":
            assert (repo / "proof.txt").read_text() == "approved inert fixture\n"
            record = adapter.inspect(repo, env["request_id"])["records"][0]
            assert record["approved_file_hashes"] == {
                "proof.txt": liaison._sha((repo / "proof.txt").read_bytes())
            }
        else:
            assert (repo / "proof.txt").read_text() == "inert source evidence\n"
        result = station.saved_result(repo, "proof", env["request_id"])
        assert result["review_state"] == "current"
        station.review(
            repo,
            "proof",
            env["request_id"],
            result["result"]["answer_sha256"],
            "accept",
        )
        assert _row(repo)["state"] == "completed"
        with pytest.raises(station.StationError, match="does not match"):
            station.approve(repo, "proof", env["request_id"], request_hash, decision)
        assert _wire(repo).count("turn/start") == 1
    finally:
        _stop_process(process)


@pytest.mark.parametrize("decision", ["accept", "needs_work"])
def test_step_review_survives_worker_restart_and_gates_next_dispatch(agenda, decision):
    repo, env, _ = agenda
    objective = _two_step_objective(repo, env)
    objective["review_between_steps"] = True
    _arm(repo, objective)
    station.control(repo, "proof", "wake")
    process = _serve(repo)
    try:
        _wait_until(
            lambda: _row(repo)["workers"][0]["review_pending"], "first review absent"
        )
        assert _row(repo)["workers"][1]["state"] == "pending"
    finally:
        _stop_process(process)
    assert _wire(repo).count("turn/start") == 1

    first = station.saved_result(repo, "proof", "request-a")["result"]
    result_hash = first["answer_sha256"]
    with pytest.raises(station.StationError, match="hash differs"):
        station.review(repo, "proof", "request-a", "0" * 64, decision)
    with pytest.raises(station.StationError, match="does not match"):
        station.review(repo, "proof", "request-b", result_hash, decision)
    assert _row(repo)["workers"][0]["review_pending"]

    process = _serve(repo)
    try:
        _wait_until(lambda: station.inspect(repo)["worker_active"], "worker absent")
        assert _wire(repo).count("turn/start") == 1
        station.review(repo, "proof", "request-a", result_hash, decision)
        assert _row(repo)["workers"][0]["review"]["decision"] == decision
        if decision == "accept":
            _wait_until(
                lambda: _row(repo)["workers"][1]["review_pending"],
                "second review absent",
            )
            second = station.saved_result(repo, "proof", "request-b")["result"]
            station.review(
                repo, "proof", "request-b", second["answer_sha256"], "accept"
            )
            assert _row(repo)["state"] == "completed"
            assert _wire(repo).count("turn/start") == 2
        else:
            assert _row(repo)["state"] == "needs-work"
            assert _row(repo)["workers"][1]["state"] == "pending"
            assert _wire(repo).count("turn/start") == 1
    finally:
        _stop_process(process)


def test_renewal_extends_only_existing_claim_generations_and_preserves_plan(agenda):
    repo, env, _ = agenda
    objective = _two_step_objective(repo, env)
    now = liaison._now()
    for task_id in ("task-a", "task-b"):
        update(
            repo,
            "renew_claim",
            actor="worker",
            client="codex",
            now=now,
            task_id=task_id,
            lease_seconds=45,
        )
    objective["expires_at"] = liaison._stamp(now + timedelta(seconds=40))
    approved = _arm(repo, objective)["objectives"][0]
    board_before = liaison._state(repo)[0]
    with pytest.raises(liaison.LiaisonError, match="lease_seconds"):
        station.renew(repo, "proof", 3601)
    renewed = station.renew(repo, "proof", 3600)["objectives"][0]
    board_after = liaison._state(repo)[0]
    deadline = board_before["sessions"]["session-a"]["expires_at"]
    assert renewed["expires_at"] == deadline
    assert renewed["approved_expires_at"] == approved["expires_at"]
    assert renewed["preview_id"] == approved["preview_id"]
    assert renewed["renewal_receipt"]["status"] == "completed"
    assert board_after["sessions"] == board_before["sessions"]
    for task_id in ("task-a", "task-b"):
        before = board_before["tasks"][task_id]["claim"]
        after = board_after["tasks"][task_id]["claim"]
        assert after["expires_at"] == deadline
        assert host._claim_fingerprint(after) == host._claim_fingerprint(before)
    assert [event["operation"] for event in board_after["events"][-2:]] == [
        "renew_claim",
        "renew_claim",
    ]
    assert _wire(repo).count("turn/start") == 0


def test_renewal_refuses_replaced_claim_before_extending_any_claim(agenda):
    repo, env, _ = agenda
    objective = _two_step_objective(repo, env)
    _arm(repo, objective)
    claim = {"actor": "worker", "client": "codex", "task_id": "task-b"}
    update(repo, "release_claim", **claim)
    update(repo, "claim_task", lease_seconds=30, **claim)
    before = liaison._state(repo)[1]
    with pytest.raises(station.StationError, match="original live board claim"):
        station.renew(repo, "proof", 600)
    assert liaison._state(repo)[1] == before
    assert _row(repo)["expires_at"] == objective["expires_at"]


def _short_claim_objective(repo, env):
    objective = _two_step_objective(repo, env)
    now = liaison._now()
    for task_id in ("task-a", "task-b"):
        update(
            repo,
            "renew_claim",
            actor="worker",
            client="codex",
            now=now,
            task_id=task_id,
            lease_seconds=45,
        )
    objective["expires_at"] = liaison._stamp(now + timedelta(seconds=40))
    _arm(repo, objective)
    return objective


@pytest.mark.parametrize("failure", ["second-apply", "station-commit"])
def test_renewal_preserves_partial_claim_receipts(agenda, monkeypatch, failure):
    repo, env, _ = agenda
    objective = _short_claim_objective(repo, env)
    apply = liaison.apply_preview
    commit = station._commit
    count = 0

    def fail_second_apply(*args, **kwargs):
        nonlocal count
        count += 1
        if count == 2:
            raise liaison.LiaisonError("Fixture second claim refusal")
        return apply(*args, **kwargs)

    def fail_final_commit(repo, state, prior):
        if state["events"][-1]["event"] == "lease-renewed":
            raise OSError("Fixture station commit failure")
        return commit(repo, state, prior)

    with monkeypatch.context() as patch:
        if failure == "second-apply":
            patch.setattr(liaison, "apply_preview", fail_second_apply)
        else:
            patch.setattr(station, "_commit", fail_final_commit)
        with pytest.raises(
            station.StationError, match="Station renewal incomplete"
        ) as error:
            station.renew(repo, "proof", 120)
    row = _row(repo)
    receipt = row["renewal_receipt"]
    assert receipt["receipt_id"] in str(error.value)
    assert receipt["status"] == "partial"
    assert (
        row["expires_at"] == objective["expires_at"] == receipt["previous_expires_at"]
    )
    first, second = receipt["claims"]
    assert (first["task_id"], first["status"]) == ("task-a", "applied")
    assert (second["task_id"], second["status"]) == (
        "task-b",
        "not-applied" if failure == "second-apply" else "applied",
    )
    assert liaison._receipt(repo, first["receipt_id"])["status"] == "applied"
    original = station._renewal_path(repo, receipt["receipt_id"])
    raw = original.read_bytes()
    retried = station.renew(repo, "proof", 180)["objectives"][0]
    assert retried["renewal_receipt"]["status"] == "completed"
    assert retried["renewal_receipt"]["receipt_id"] != receipt["receipt_id"]
    assert original.read_bytes() == raw


def test_renewal_checks_expiry_after_previews_before_first_apply(agenda, monkeypatch):
    repo, env, _ = agenda
    objective = _short_claim_objective(repo, env)
    expiry = liaison._time(objective["expires_at"])
    previews = station._renewal_previews

    def expire_after_preview(*args, **kwargs):
        planned = previews(*args, **kwargs)
        monkeypatch.setattr(liaison, "_now", lambda value=None: value or expiry)
        return planned

    def refuse_apply(*args, **kwargs):
        pytest.fail("Expired renewal attempted a board claim apply")

    monkeypatch.setattr(station, "_renewal_previews", expire_after_preview)
    monkeypatch.setattr(liaison, "apply_preview", refuse_apply)
    before = liaison._state(repo)[1]
    with pytest.raises(
        station.StationError, match="expired before a board claim apply"
    ):
        station.renew(repo, "proof", 120)
    assert liaison._state(repo)[1] == before
    row = _row(repo)
    assert row["expires_at"] == objective["expires_at"]
    assert row["renewal_receipt"]["status"] == "not-applied"
    assert len(row["renewal_receipt"]["claims"]) == 2
    assert {claim["status"] for claim in row["renewal_receipt"]["claims"]} == {
        "not-applied"
    }


def test_stale_step_result_can_stop_but_cannot_authorize_continuation(agenda):
    repo, env, _ = agenda
    objective = _two_step_objective(repo, env)
    objective["review_between_steps"] = True
    _arm(repo, objective)
    station.control(repo, "proof", "wake")
    process = _serve(repo)
    try:
        _wait_until(
            lambda: _row(repo)["workers"][0]["review_pending"], "first review absent"
        )
        saved = station.saved_result(repo, "proof", "request-a")
        original = saved["result"]
        result_hash = original["answer_sha256"]
        changed = b"Changed after completion"
        host._change(
            repo,
            "request-a",
            result={
                **original,
                "answer": changed.decode(),
                "answer_sha256": liaison._sha(changed),
                "answer_bytes": len(changed),
            },
        )
        assert _row(repo)["workers"][0]["host_journal_status"] == "result-mismatch"
        with pytest.raises(
            station.StationError, match="drifted after worker completion"
        ):
            station.review(repo, "proof", "request-a", liaison._sha(changed), "accept")
        host._change(repo, "request-a", result=original)
        update(repo, "release_claim", actor="worker", client="codex", task_id="task-a")
        assert (
            station.saved_result(repo, "proof", "request-a")["review_state"]
            == "historical"
        )
        with pytest.raises(host.HostError, match="Live task claim required"):
            station.review(repo, "proof", "request-a", result_hash, "accept")
        assert _row(repo)["workers"][0]["review_pending"]
        station.review(repo, "proof", "request-a", result_hash, "needs_work")
        assert _row(repo)["state"] == "needs-work"
        assert _wire(repo).count("turn/start") == 1
    finally:
        _stop_process(process)


def test_stop_without_dispatch_stays_stopped_after_restart(agenda):
    repo, env, _ = agenda
    _arm(repo, _objective(repo, env))
    station.control(repo, "proof", "stop")
    worker = _serve(repo)
    try:
        _wait_until(
            lambda: station.inspect(repo)["worker_active"], "worker lease absent"
        )
        assert _row(repo)["state"] == "stopped"
        assert "turn/start" not in _wire(repo)
        assert adapter.inspect(repo)["records"] == []
    finally:
        _stop_process(worker)


def test_stop_after_station_reservation_refuses_before_any_adapter_call(agenda):
    repo, env, _ = agenda
    objective = _objective(repo, env)
    _arm(repo, objective)
    station.control(repo, "proof", "wake")
    before = _wire(repo)
    work, _ = station._take(repo)
    station.control(repo, "proof", "stop")
    executable = host.executable_binding(str(repo / "recovery-inert-codex"))
    station._execute(repo, work, 5, executable)
    assert _row(repo)["state"] == "stopped"
    assert _row(repo)["workers"][0]["result_code"] == "station-stopped-before-turn"
    assert adapter.inspect(repo)["records"] == []
    assert _wire(repo) == before


@pytest.mark.parametrize("reason", ["owner", "expired"])
def test_final_host_guard_blocks_turn_after_stop_or_expiry_during_preflight(
    agenda, reason
):
    repo, env, _ = agenda
    objective = _objective(repo, env, behavior="slow-preflight")
    if reason == "expired":
        objective["expires_at"] = liaison._stamp(liaison._now() + timedelta(seconds=2))
    _arm(repo, objective)
    station.control(repo, "proof", "wake")
    work, _ = station._take(repo)
    executable = host.executable_binding(str(repo / "recovery-inert-codex"))
    with ThreadPoolExecutor(max_workers=1) as pool:
        # The long monitor interval makes the final host guard decisive.
        pending = pool.submit(station._execute, repo, work, 5, executable)
        _wait_until(
            lambda: "thread/start" in _wire(repo), "host preflight did not start"
        )
        if reason == "owner":
            station.control(repo, "proof", "stop")
        pending.result(timeout=8)
    expected = "stopped" if reason == "owner" else "expired"
    assert _row(repo)["state"] == expected
    assert _row(repo)["workers"][0]["result_code"] == "station-stopped-before-turn"
    assert "turn/start" not in _wire(repo)
    record = adapter.inspect(repo, env["request_id"])["records"][0]
    assert record["dispatch_reserved"] is False and record["turn_id"] is None


def test_worker_refuses_approved_packet_for_another_executable(agenda):
    repo, env, _ = agenda
    objective = _objective(repo, env)
    preview = station.preview(repo, objective)
    selected = repo / "recovery-inert-codex"
    assert preview["workers"][0]["codex_executable"] == str(selected)
    assert preview["workers"][0]["codex_executable_sha256"] == liaison._sha(
        selected.read_bytes()
    )
    station.arm(repo, objective, preview["preview_id"])
    station.control(repo, "proof", "wake")
    alternate = repo / "alternate-owner-selected-codex"
    alternate.write_bytes(selected.read_bytes())
    alternate.chmod(0o700)
    before = _wire(repo)
    worker = _serve(repo, alternate)
    try:
        _wait_until(
            lambda: _row(repo)["state"] == "failed", "binding mismatch not visible"
        )
        assert _row(repo)["workers"][0]["result_code"] == "worker-executable-mismatch"
        assert _wire(repo) == before
        assert adapter.inspect(repo)["records"] == []
    finally:
        _stop_process(worker)


def test_expired_authority_refuses_a_wake_and_never_opens_a_turn(agenda, monkeypatch):
    repo, env, _ = agenda
    objective = _objective(repo, env)
    _arm(repo, objective)
    expiry = liaison._time(objective["expires_at"])
    monkeypatch.setattr(liaison, "_now", lambda value=None: value or expiry)
    assert station._take(repo) == (None, None)
    assert _row(repo)["state"] == "expired"
    with pytest.raises(station.StationError, match="unavailable"):
        station.control(repo, "proof", "wake")
    assert "turn/start" not in _wire(repo)
    assert adapter.inspect(repo)["records"] == []


def test_crash_after_station_reservation_without_host_journal_does_not_redispatch(
    agenda,
):
    repo, env, _ = agenda
    _arm(repo, _objective(repo, env))
    station.control(repo, "proof", "wake")
    # This is the persisted commit point before the first adapter invocation.
    work, _ = station._take(repo)
    assert work.action == "start"
    assert adapter.inspect(repo)["records"] == []
    worker = _serve(repo)
    try:
        _wait_until(
            lambda: _row(repo)["state"] == "needs-reconciliation",
            "missing original journal was not surfaced",
        )
        assert _row(repo)["workers"][0]["result_code"] == "host-record-missing"
        assert "turn/start" not in _wire(repo)
        station.control(repo, "proof", "reconcile")
        _wait_until(
            lambda: _row(repo)["state"] == "needs-reconciliation",
            "recovery did not return",
        )
        assert "turn/start" not in _wire(repo)
        assert [event["event"] for event in station.inspect(repo)["events"]].count(
            "dispatch-reserved"
        ) == 1
    finally:
        _stop_process(worker)


def test_drift_before_wake_refuses_worker_without_a_model_or_board_write(agenda):
    repo, env, _ = agenda
    _arm(repo, _objective(repo, env))
    (repo / "proof.txt").write_text("Source drift after station approval")
    before = _wire(repo)
    station.control(repo, "proof", "wake")
    worker = _serve(repo)
    try:
        _wait_until(
            lambda: _row(repo)["state"] == "failed", "source drift was not surfaced"
        )
        assert _row(repo)["workers"][0]["result_code"] == "adapter-start-refused"
        assert _wire(repo) == before
        assert adapter.inspect(repo)["records"] == []
    finally:
        _stop_process(worker)


def test_rejects_objective_authority_drift_duplicate_reservation_and_foreign_scope(
    agenda,
):
    repo, env, _ = agenda
    objective = _objective(repo, env)
    preview = station.preview(repo, objective)
    changed = copy.deepcopy(objective)
    changed["title"] = "Different objective"
    with pytest.raises(station.StationError, match="acknowledgement"):
        station.arm(repo, changed, preview["preview_id"])
    changed = copy.deepcopy(objective)
    changed["repo_scope"] = str(repo.parent)
    with pytest.raises(station.StationError, match="repository"):
        station.preview(repo, changed)
    changed = copy.deepcopy(objective)
    changed["budget_seconds"] = 1
    with pytest.raises(station.StationError, match="budget_seconds"):
        station.preview(repo, changed)
    changed = copy.deepcopy(objective)
    changed["workers"][0]["acknowledge_preview_id"] = "host-different"
    with pytest.raises(station.StationError, match="acknowledgement"):
        station.preview(repo, changed)
    station.arm(repo, objective, preview["preview_id"])
    changed = copy.deepcopy(objective)
    changed["objective_id"] = "duplicate"
    with pytest.raises(station.StationError, match="already belongs"):
        station.preview(repo, changed)
    target = repo / station.STATE_RELATIVE
    state = json.loads(target.read_bytes())
    state["objectives"]["proof"]["objective"]["title"] = "Drift"
    target.write_bytes(liaison._owned_bytes(state, station.OWNER))
    with pytest.raises(station.StationError, match="authority drifted"):
        station.inspect(repo)


def test_concurrent_replay_of_same_approval_is_idempotent(agenda, monkeypatch):
    repo, env, _ = agenda
    objective = _objective(repo, env)
    preview = station.preview(repo, objective)
    ready = Barrier(2)
    original = station._check_live_plan

    def synchronized_validation(*args):
        original(*args)
        ready.wait(timeout=5)

    monkeypatch.setattr(station, "_check_live_plan", synchronized_validation)
    with ThreadPoolExecutor(max_workers=2) as pool:
        concurrent = [
            pool.submit(station.arm, repo, objective, preview["preview_id"])
            for _ in range(2)
        ]
        assert [pending.result(timeout=8)["revision"] for pending in concurrent] == [
            1,
            1,
        ]
    assert [event["event"] for event in station.inspect(repo)["events"]] == ["armed"]


def test_station_records_lead_rl_utility_ledger_across_completion_and_review(agenda):
    repo, env, _ = agenda
    objective = _objective(repo, env)
    objective[station.REVIEW_OPTION] = True
    _arm(repo, objective)
    station.control(repo, "proof", "wake")
    worker = _serve(repo)
    try:
        _wait_until(
            lambda: _row(repo)["state"] == "awaiting-review",
            "station worker did not complete for utility review test",
        )
    finally:
        _stop_process(worker)

    utility_path = repo / station.UTILITY_RELATIVE
    assert utility_path.is_file()
    ledger = json.loads(utility_path.read_text(encoding="utf-8"))
    assert ledger["generated_by"] == station.UTILITY_OWNER
    assert ledger["repo_scope"] == str(repo)
    assert len(ledger["entries"]) == 1
    entry = ledger["entries"][0]
    assert entry["provider"] == "codex"
    assert entry["outcome"] == "completed"
    assert 0.6 <= entry["utility_score"] <= 1.0
    assert ledger["providers"]["codex"]["completed"] == 1
    assert ledger["providers"]["codex"]["runs"] == 1

    saved = station.saved_result(repo, "proof", "request-a")
    station.review(
        repo, "proof", "request-a", saved["result"]["answer_sha256"], "accept"
    )
    updated = json.loads(utility_path.read_text(encoding="utf-8"))
    reviewed_entry = updated["entries"][0]
    assert reviewed_entry["review_decision"] == "accept"
    assert reviewed_entry["utility_score"] >= entry["utility_score"]


def test_pre_dispatch_drift_guard_refuses_antigravity_without_opening_transport(
    agenda, monkeypatch
):
    repo, _env, _ = agenda
    objective = _antigravity_objective(repo, monkeypatch)
    _arm(repo, objective)
    station.control(repo, "proof-ag", "wake")
    work, _due = station._take(repo)
    assert work is not None and work.action == "start"

    (repo / "ag-proof.txt").write_text("Drifted before dispatch\n", encoding="utf-8")
    monkeypatch.setattr(
        antigravity, "_run", lambda *args: pytest.fail("Drifted task reached transport")
    )

    station._execute(repo, work, 0.05, {})
    assert antigravity.inspect(repo)["records"] == []
    row = _row(repo, "proof-ag")
    assert row["state"] == "failed"
    assert row["workers"][0]["result_code"] == "adapter-start-refused"

    ledger = json.loads((repo / station.UTILITY_RELATIVE).read_text(encoding="utf-8"))
    assert ledger["entries"][-1]["provider"] == "antigravity"
    assert ledger["entries"][-1]["outcome"] == "failed"
    assert ledger["entries"][-1]["utility_score"] == -1.0
    assert ledger["providers"]["antigravity"]["failed"] == 1
