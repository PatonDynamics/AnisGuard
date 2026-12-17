"""Bounded Antigravity transport, reservation and caller review."""

import json
import multiprocessing
import os
import shutil
import subprocess
import sys
import threading
from pathlib import Path

import pytest

import liaison
import working_set
from anisguard.liaison import liaison_antigravity as ag
from tests.test_liaison import start as board_start
from tests.test_liaison import submit, update


@pytest.fixture
def claimed(tmp_path, monkeypatch):
    source = tmp_path / "evidence.txt"
    source.write_text("Authored fixture evidence.\n")
    now = liaison._now()
    board_start(tmp_path, now=now)
    submit(tmp_path, now=now, declared_files=[source.name])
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
    return tmp_path, {
        "repo_scope": str(tmp_path),
        "session_id": "run-one",
        "task_id": "task-a",
        "request_id": "ag-request",
        "lead": "worker",
        "allowed_paths": [source.name],
        "owner_start_ack": ag.START_ACK,
        "model": "gemini-3.8-flash-low",
        "effort": "low",
        "timeout_seconds": 30,
        "output_max_bytes": 512,
    }


def _output(answer="Exact result.", *, turns=1):
    cid = "c36c707f-ff07-407a-9180-c3e4a2da52dd"
    return (
        b"\n".join(
            json.dumps(item).encode()
            for item in [
                {"event": "init", "conversation_id": cid},
                {
                    "event": "step_update",
                    "step_update": {
                        "conversation_id": cid,
                        "step_type": "user_input",
                        "state": "DONE",
                    },
                },
                {
                    "event": "result",
                    "result": {
                        "conversation_id": cid,
                        "status": "SUCCESS",
                        "response": answer,
                        "num_turns": turns,
                    },
                },
            ]
        )
        + b"\n"
    )


def test_prepare_binds_source_and_approval_without_writing_journal(claimed):
    repo, request = claimed
    prepared = ag.prepare(repo, request)
    assert prepared["envelope"]["artifacts"] == [
        {
            "kind": "source_text",
            "path": "evidence.txt",
            "sha256": liaison._source_hash(repo, "evidence.txt"),
            "bytes": len((repo / "evidence.txt").read_bytes()),
        }
    ]
    assert "Authored fixture evidence" not in json.dumps(prepared)
    assert not (repo / ag.JOURNAL_RELATIVE).exists()
    assert prepared["preview"]["provider_network"] is True
    assert prepared["preview"]["automatic_retry"] is False


def test_start_keeps_one_shot_and_offers_result_for_review(claimed, monkeypatch):
    repo, request = claimed
    prepared = ag.prepare(repo, request)
    calls = []

    def run(envelope, prompt, cancelled):
        calls.append(prompt)
        assert b"Authored fixture evidence" in prompt
        assert ag.inspect(repo, request["request_id"])["records"][0][
            "dispatch_reserved"
        ]
        return ag.Execution("exited", _output(), 0, True, False, True)

    monkeypatch.setattr(ag, "_run", run)
    record = ag.start(repo, prepared, prepared["preview"]["preview_id"])["records"][0]
    assert record["state"] == "completed"
    assert not record["result"]["board_result_accepted"]
    assert ag.result_for_review(repo, request["request_id"])["result"]["answer"] == (
        "Exact result."
    )
    with pytest.raises(liaison.LiaisonError, match="reserved"):
        ag.start(repo, prepared, prepared["preview"]["preview_id"])
    with pytest.raises(liaison.LiaisonError, match="reserved"):
        ag.prepare(repo, {**request, "request_id": "rotated"})
    assert len(calls) == 1


def test_refuses_wrong_preview_and_changed_source(claimed, monkeypatch):
    repo, request = claimed
    prepared = ag.prepare(repo, request)
    monkeypatch.setattr(ag, "_run", lambda *args: pytest.fail("Unapproved dispatch"))
    with pytest.raises(liaison.LiaisonError, match="acknowledgement"):
        ag.start(repo, prepared, "wrong")
    (repo / "evidence.txt").write_text("changed after preview")
    with pytest.raises(liaison.LiaisonError, match="drift"):
        ag.start(repo, prepared, prepared["preview"]["preview_id"])
    assert ag.inspect(repo)["records"] == []


@pytest.mark.parametrize("unsafe", ["symlink", "sensitive", "too_large"])
def test_source_packet_refuses_unapproved_bytes(claimed, unsafe):
    repo, request = claimed
    source = repo / "evidence.txt"
    if unsafe == "symlink":
        original = source.rename(repo / "unclaimed.txt")
        source.symlink_to(original)
    elif unsafe == "sensitive":
        source.write_text("-----BEGIN PRIVATE KEY-----\nfixture")
    else:
        source.write_text("x" * (ag.MAX_ARTIFACT_BYTES + 1))
    with pytest.raises(liaison.LiaisonError):
        ag.prepare(repo, request)


@pytest.mark.parametrize(
    "execution, expected",
    [
        (ag.Execution("timed-out"), "reconciliation-required"),
        (
            ag.Execution("exited", _output(turns=2), 0, True, False, True),
            "reconciliation-required",
        ),
        (ag.Execution("exited", _output(), 0, True, True, True), "failed"),
        (ag.Execution("exited", _output(), 0, False), "reconciliation-required"),
    ],
)
def test_unverified_outcome_is_retained_without_retry(
    claimed, monkeypatch, execution, expected
):
    repo, request = claimed
    prepared = ag.prepare(repo, request)
    monkeypatch.setattr(ag, "_run", lambda *args: execution)
    record = ag.start(repo, prepared, prepared["preview"]["preview_id"])["records"][0]
    assert record["state"] == expected
    assert record["result"] is None
    assert ag.reconcile(repo, request["request_id"])["records"][0] == record
    with pytest.raises(liaison.LiaisonError):
        ag.result_for_review(repo, request["request_id"])


def test_live_owner_observes_cancel_without_remote_claim(claimed, monkeypatch):
    repo, request = claimed
    prepared = ag.prepare(repo, request)

    def run(envelope, prompt, cancelled):
        record = ag.cancel(repo, request["request_id"])["records"][0]
        assert record["state"] == "cancel-requested"
        assert cancelled()
        return ag.Execution("cancelled-locally")

    monkeypatch.setattr(ag, "_run", run)
    record = ag.start(repo, prepared, prepared["preview"]["preview_id"])["records"][0]
    assert record["state"] == "reconciliation-required"
    assert record["failure"]["code"] == "cancelled-locally"
    assert not record["remote_cancellation_confirmed"]


def test_exchange_writes_one_frame_and_times_out_without_another_call():
    command = [sys.executable, "-c", "import time; time.sleep(10)"]
    result = ag._exchange(command, b"one frame\n", {}, 0.05, lambda: False)
    assert result.state == "timed-out"


def test_corrupt_task_reservation_cannot_enable_new_request(claimed, monkeypatch):
    repo, request = claimed
    prepared = ag.prepare(repo, request)
    monkeypatch.setattr(ag, "_run", lambda *args: ag.Execution("timed-out"))
    ag.start(repo, prepared, prepared["preview"]["preview_id"])
    path = repo / ag.JOURNAL_RELATIVE
    data = json.loads(path.read_bytes())
    data["records"][request["request_id"]]["task_binding_hash"] = "0" * 64
    path.write_text(json.dumps(data))
    with pytest.raises(liaison.LiaisonError, match="binding drifted"):
        ag.prepare(repo, {**request, "request_id": "rotated"})


@pytest.mark.parametrize("change", ["session", "source"])
def test_board_drift_at_durable_reservation_refuses_provider(
    claimed, monkeypatch, change
):
    repo, request = claimed
    prepared = ag.prepare(repo, request)
    store = ag._store

    def mutate(repo, records, prior):
        store(repo, records, prior)
        if prior is None:
            assert not (repo / liaison.LOCK_RELATIVE).exists()
            if change == "session":
                update(repo, "close_session", now=liaison._now())
            else:
                (repo / "evidence.txt").write_text("Changed after reservation.\n")

    monkeypatch.setattr(ag, "_store", mutate)
    monkeypatch.setattr(
        ag, "_run", lambda *args: pytest.fail("Board drift sent a turn")
    )
    record = ag.start(repo, prepared, prepared["preview"]["preview_id"])["records"][0]
    assert record["state"] == "failed"
    assert record["failure"]["code"] == "board-drift-before-provider-start"
    assert not (repo / liaison.LOCK_RELATIVE).exists()


def test_unrelated_board_submission_at_reservation_allows_exact_turn(
    claimed, monkeypatch
):
    repo, request = claimed
    prepared = ag.prepare(repo, request)
    store = ag._store
    dispatched = []

    def add_task(repo, records, prior):
        store(repo, records, prior)
        if prior is None:
            submit(repo, task_id="unrelated", now=liaison._now())

    def run(envelope, frame, cancelled):
        dispatched.append(envelope["input_sha256"])
        assert not cancelled()
        return ag.Execution("exited", _output(), 0, True, False, True)

    monkeypatch.setattr(ag, "_store", add_task)
    monkeypatch.setattr(ag, "_run", run)
    record = ag.start(repo, prepared, prepared["preview"]["preview_id"])["records"][0]
    assert record["state"] == "completed"
    assert record["result"]["board_reporting_eligible"]
    assert dispatched == [prepared["envelope"]["input_sha256"]]


def test_own_claim_drift_during_local_setup_refuses_launch(claimed, monkeypatch):
    repo, request = claimed
    prepared = ag.prepare(repo, request)

    def run(envelope, frame, cancelled):
        update(
            repo,
            "release_claim",
            actor="worker",
            client="antigravity",
            task_id=request["task_id"],
            now=liaison._now(),
        )
        cancelled()
        pytest.fail("Revoked claim allowed provider launch")

    monkeypatch.setattr(ag, "_run", run)
    record = ag.start(repo, prepared, prepared["preview"]["preview_id"])["records"][0]
    assert record["state"] == "failed"
    assert record["failure"]["code"] == "board-drift-before-provider-start"


def test_changed_accepted_dependency_cannot_authorize_launch(claimed, monkeypatch):
    repo, request = claimed

    def board(operation, **fields):
        return update(repo, operation, now=liaison._now(), **fields)

    board("release_claim", task_id="task-a", actor="worker", client="antigravity")
    submit(repo, task_id="upstream", now=liaison._now())
    worker = {
        "actor": "dependency-worker",
        "client": "antigravity",
        "task_id": "upstream",
    }
    board("claim_task", **worker)
    board("report_done", **worker, evidence_ids=[], summary="Upstream result.")
    result = liaison._state(repo)[0]["tasks"]["upstream"]["results"][-1]
    board(
        "review_result",
        task_id="upstream",
        result_hash=result["result_hash"],
        decision="accepted",
        review_note="Approved upstream review.",
        review_attestation=liaison.REVIEW_ATTESTATION,
    )
    submit(
        repo,
        task_id="dependent",
        now=liaison._now(),
        declared_files=["evidence.txt"],
        depends_on=["upstream"],
    )
    board("claim_task", task_id="dependent", actor="worker", client="antigravity")
    prepared = ag.prepare(repo, {**request, "task_id": "dependent"})
    store = ag._store

    def change_dependency(repo, records, prior):
        store(repo, records, prior)
        if prior is None:
            state, _ = liaison._state(repo)
            state["tasks"]["upstream"]["reviews"][-1]["review_note"] = "Changed review."
            liaison._replace(
                repo, repo / liaison.STATE_RELATIVE, liaison._owned_bytes(state)
            )
            assert liaison._state(repo)[0]["tasks"]["upstream"]["status"] == "accepted"

    monkeypatch.setattr(ag, "_store", change_dependency)
    monkeypatch.setattr(
        ag, "_run", lambda *args: pytest.fail("Changed dependency sent")
    )
    record = ag.start(repo, prepared, prepared["preview"]["preview_id"])["records"][0]
    assert record["failure"]["code"] == "board-drift-before-provider-start"


def test_concurrent_board_writer_refuses_send_without_touching_its_marker(
    claimed, monkeypatch
):
    repo, request = claimed
    prepared = ag.prepare(repo, request)
    marker = repo / liaison.LOCK_RELATIVE
    ready, release = threading.Event(), threading.Event()

    def write_board():
        with working_set._transaction_lock(marker, "inert-concurrent-writer"):
            ready.set()
            release.wait(10)

    writer = threading.Thread(target=write_board, daemon=True)
    store = ag._store

    def reserve(repo, records, prior):
        store(repo, records, prior)
        if prior is None:
            writer.start()
            assert ready.wait(3)

    monkeypatch.setattr(ag, "_store", reserve)
    monkeypatch.setattr(
        ag, "_run", lambda *args: pytest.fail("Active writer allowed send")
    )
    try:
        record = ag.start(repo, prepared, prepared["preview"]["preview_id"])["records"][
            0
        ]
        assert record["failure"]["code"] == "board-drift-before-provider-start"
        assert marker.exists()
    finally:
        release.set()
        if writer.ident is not None:
            writer.join(timeout=3)
    assert not marker.exists()


@pytest.mark.skipif(not sys.platform.startswith("linux"), reason="Linux crash boundary")
def test_kill_at_durable_reservation_leaves_board_writable_and_refuses_redispatch(
    claimed, monkeypatch
):
    repo, request = claimed
    prepared = ag.prepare(repo, request)
    ctx = multiprocessing.get_context("fork")
    durable, release = ctx.Event(), ctx.Event()
    store = ag._store

    def pause_after_reserve(repo, records, prior):
        store(repo, records, prior)
        if prior is None:
            durable.set()
            release.wait(10)

    monkeypatch.setattr(ag, "_store", pause_after_reserve)
    monkeypatch.setattr(ag, "_run", lambda *args: pytest.fail("Crashed worker sent"))
    process = ctx.Process(
        target=ag.start, args=(repo, prepared, prepared["preview"]["preview_id"])
    )
    process.start()
    try:
        assert durable.wait(5)
        assert not (repo / liaison.LOCK_RELATIVE).exists()
    finally:
        if process.is_alive():
            process.kill()
        process.join(timeout=5)
    assert process.exitcode is not None and process.exitcode < 0
    submit(repo, task_id="after-crash", now=liaison._now())
    assert (
        ag.inspect(repo, request["request_id"])["records"][0]["state"]
        == "sent-uncertain"
    )
    with pytest.raises(liaison.LiaisonError, match="reserved"):
        ag.prepare(repo, {**request, "request_id": "rotated"})


def test_cancellation_before_terminal_commit_prevents_review(claimed, monkeypatch):
    repo, request = claimed
    prepared = ag.prepare(repo, request)

    def run(*args):
        ag.cancel(repo, request["request_id"])
        return ag.Execution("exited", _output(), 0, True, False, True)

    monkeypatch.setattr(ag, "_run", run)
    record = ag.start(repo, prepared, prepared["preview"]["preview_id"])["records"][0]
    assert record["state"] == "reconciliation-required"
    assert record["failure"]["code"] == "cancel-requested-before-result-commit"
    assert record["result"] is None


def test_partial_frame_cannot_qualify_as_successful_delivery():
    command = [
        sys.executable,
        "-c",
        f"import os; os.close(0); os.write(1, {_output()!r})",
    ]
    result = ag._exchange(command, b"x" * (4 * 1024 * 1024), {}, 3, lambda: False)
    assert result.state == "exited" and not result.input_written
    with pytest.raises(liaison.LiaisonError, match="verified terminal"):
        ag._terminal(result._replace(hook_started=True))


@pytest.mark.skipif(
    not sys.platform.startswith("linux") or shutil.which("bwrap") is None,
    reason="Linux bubblewrap filesystem boundary",
)
def test_minimal_sandbox_hides_unapproved_repository_and_original_bus(tmp_path):
    folder = tmp_path / "transport"
    for name in ("workspace", "profile", "config", "auth", "status"):
        (folder / name).mkdir(parents=True)
    (folder / "passwd").write_text("")
    (folder / "guard.py").write_text("")
    unapproved = tmp_path / "unapproved.txt"
    unapproved.write_text("Private sentinel.")
    python = str(Path("/usr/bin/python3").resolve(strict=True))
    with Path(python).open("rb") as executable:
        command = ag._sandbox(folder, Path.home(), executable.fileno(), python)
        command[-1:] = [
            "/bin/sh",
            "-c",
            'test ! -e "$1" && test ! -e "$2"',
            "fixture",
            str(unapproved),
            f"/run/user/{os.geteuid()}/bus",
        ]
        result = subprocess.run(
            command,
            pass_fds=(executable.fileno(),),
            capture_output=True,
            timeout=5,
            check=False,
        )
    assert result.returncode == 0, result.stderr.decode()
