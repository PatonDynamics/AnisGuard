"""Liaison scope, concurrency, temporal state, evidence and recovery acceptance."""

from __future__ import annotations

import copy
import hashlib
import json
import multiprocessing
import os
import sqlite3
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from threading import Barrier

import pytest

import liaison

NOW = datetime(2026, 10, 6, 8, 0, tzinfo=timezone.utc)


def peer_call(repo, action, *, now=NOW, **fields):
    return liaison.dispatch(
        repo, {"repo_scope": str(repo), "action": action, **fields}, now=now
    )


def peer_post(body="A complete handoff.", **fields):
    return {
        "operation": "post_handoff",
        "handoff_id": "initial-handoff",
        "from_client": "antigravity",
        "to_client": "codex",
        "title": "Transfer the verified report",
        "markdown_body": body,
        **fields,
    }


def post_direct(repo, body="A complete handoff.", **fields):
    return peer_call(
        repo, "apply", direct_handoff=True, request=peer_post(body, **fields)
    )


def acknowledge(repo, status, **fields):
    return peer_call(
        repo,
        "apply",
        request={
            "operation": "acknowledge_handoff",
            "handoff_id": "initial-handoff",
            "client": "codex",
            "status": status,
            **fields,
        },
    )


def test_peer_preview_scope_exact_content_and_status(tmp_path):
    source = peer_post("## Complete report\n\nOriginal bytes.\n")
    preview = peer_call(tmp_path, "preview", request=source)
    assert (
        preview["change"]["body_sha256"]
        == hashlib.sha256(source["markdown_body"].encode()).hexdigest()
    )
    assert not (tmp_path / liaison.HANDOFFS_RELATIVE).exists()
    fields = {"preview": preview, "preview_ack": preview["preview_id"]}
    with pytest.raises(liaison.LiaisonError, match="Acknowledgment status"):
        acknowledge(tmp_path, "pending")
    with pytest.raises(liaison.LiaisonError, match="expiry"):
        peer_call(
            tmp_path, "apply", now=NOW + timedelta(seconds=60), request=source, **fields
        )
    with pytest.raises(liaison.LiaisonError, match="request or preview"):
        peer_call(
            tmp_path,
            "apply",
            request={**source, "markdown_body": "Different bytes"},
            **fields,
        )
    assert not (tmp_path / liaison.HANDOFFS_RELATIVE).exists()
    result = peer_call(tmp_path, "apply", request=source, **fields)
    assert result["handoff"]["status"] == "pending"
    assert (
        result["identity"] == "caller_attested"
        and result["content"] == "untrusted_peer_content"
    )
    assert peer_call(tmp_path, "apply", request=source, **fields)["changed"] is False
    assert not (tmp_path / liaison.STATE_RELATIVE).exists()
    with pytest.raises(liaison.LiaisonError, match="exact canonical"):
        liaison.dispatch(
            tmp_path,
            {
                "repo_scope": str(tmp_path / "unknown"),
                "action": "inspect",
                "operation": "list_handoffs",
            },
        )
    with pytest.raises(liaison.LiaisonError, match="Unknown handoff"):
        liaison.dispatch_handoff(
            tmp_path, {"repo_scope": str(tmp_path), "action": "inspect"}
        )


@pytest.mark.parametrize("body", ["x" * (48 * 1024 - 1) + "🌿" * 2700, '"' * 32500])
def test_peer_pages_preserve_body_and_full_hash_with_wire_cap(tmp_path, body):
    expected = body.encode()
    post_direct(tmp_path, body)
    result = peer_call(
        tmp_path,
        "inspect",
        operation="read_handoff",
        handoff_id="latest",
        to_client="codex",
    )
    assert result["next_offset"] is not None
    received = b""
    while True:
        assert result["offset"] == len(received)
        assert len(liaison._json(result)) <= liaison.MAX_HANDOFF_RESPONSE_BYTES
        assert result["body_bytes"] == len(expected)
        assert result["body_sha256"] == hashlib.sha256(expected).hexdigest()
        received += result["markdown_body"].encode()
        if result["next_offset"] is None:
            break
        result = peer_call(
            tmp_path,
            "inspect",
            operation="read_handoff",
            handoff_id="initial-handoff",
            offset=result["next_offset"],
        )
    assert received == expected
    assert result["handoff"]["status"] == "pending"


def test_reply_and_acknowledgment_reverse_through_exact_receipts(tmp_path):
    posted = post_direct(tmp_path)
    with pytest.raises(liaison.LiaisonError, match="addressed client"):
        acknowledge(tmp_path, "read", client="peer-workstation")
    with pytest.raises(liaison.LiaisonError, match="original sender"):
        post_direct(
            tmp_path, handoff_id="bad-reply", reply_to_handoff_id="initial-handoff"
        )
    reply = post_direct(
        tmp_path,
        handoff_id="reply",
        from_client="codex",
        to_client="antigravity",
        reply_to_handoff_id="initial-handoff",
    )
    read = acknowledge(tmp_path, "read")
    done = acknowledge(tmp_path, "completed", reply_handoff_id="reply")
    assert done["handoff"]["reply_handoff_id"] == "reply"
    assert (
        acknowledge(tmp_path, "completed", reply_handoff_id="reply")["changed"] is False
    )
    with pytest.raises(liaison.LiaisonError, match="earlier status"):
        acknowledge(tmp_path, "read")
    with pytest.raises(liaison.LiaisonError, match="post-apply drift"):
        peer_call(tmp_path, "reverse", receipt_id=read["receipt_id"])
    with pytest.raises(liaison.LiaisonError, match="acknowledgment linking"):
        peer_call(tmp_path, "reverse", receipt_id=reply["receipt_id"])
    for receipt in (done, read, reply, posted):
        reverse = peer_call(tmp_path, "reverse", receipt_id=receipt["receipt_id"])
        assert reverse["changed"] and reverse["displaced_state_preserved"]
        assert (
            peer_call(tmp_path, "reverse", receipt_id=receipt["receipt_id"])["changed"]
            is False
        )
    assert peer_call(tmp_path, "inspect", operation="list_handoffs")["handoffs"] == []
    with pytest.raises(liaison.LiaisonError, match="reversed content"):
        post_direct(tmp_path)


def test_peer_list_order_scope_filters_and_cursor(tmp_path):
    empty = peer_call(tmp_path, "inspect", operation="list_handoffs")
    assert empty["board_revision"] == 0
    post_direct(tmp_path)
    acknowledge(tmp_path, "read")
    post_direct(tmp_path, handoff_id="second", to_client="peer-workstation")
    post_direct(tmp_path, handoff_id="third")
    page = peer_call(
        tmp_path, "inspect", operation="list_handoffs", to_client="codex", limit=1
    )
    assert [message["handoff_id"] for message in page["handoffs"]] == ["third"]
    next_page = peer_call(
        tmp_path,
        "inspect",
        operation="list_handoffs",
        to_client="codex",
        limit=1,
        before=page["next_before"],
    )
    assert [message["handoff_id"] for message in next_page["handoffs"]] == [
        "initial-handoff"
    ]
    assert next_page["next_before"] is None
    assert page["board_revision"] == next_page["board_revision"] == 4
    reads = peer_call(tmp_path, "inspect", operation="list_handoffs", status="read")
    assert [message["handoff_id"] for message in reads["handoffs"]] == [
        "initial-handoff"
    ]
    assert all("markdown_body" not in message for message in page["handoffs"])
    with pytest.raises(liaison.LiaisonError, match="absent for this recipient"):
        peer_call(
            tmp_path,
            "inspect",
            operation="read_handoff",
            handoff_id="second",
            to_client="codex",
        )


def test_peer_direct_retries_serialize_even_when_board_is_new(tmp_path):
    start_both = Barrier(2, timeout=5)

    def send_same():
        start_both.wait()
        return post_direct(tmp_path)

    with ThreadPoolExecutor(max_workers=2) as executor:
        results = [executor.submit(send_same) for _ in range(2)]
        posts = [result.result(timeout=10) for result in results]
    assert sum(result["changed"] for result in posts) == 1
    assert len({result["receipt_id"] for result in posts}) == 1
    assert (
        len(peer_call(tmp_path, "inspect", operation="list_handoffs")["handoffs"]) == 1
    )


def test_peer_refuses_collision_and_symlink_and_verifies_stored_body(tmp_path):
    board = tmp_path / liaison.HANDOFFS_RELATIVE
    board.parent.mkdir(parents=True)
    elsewhere = tmp_path / "foreign"
    elsewhere.mkdir()
    try:
        board.symlink_to(elsewhere, target_is_directory=True)
    except OSError:
        if os.name != "nt":
            raise
    else:
        with pytest.raises(liaison.LiaisonError, match="Symlink"):
            post_direct(tmp_path)
        assert list(elsewhere.iterdir()) == []
        board.unlink()
    if os.name == "nt":
        liaison._windows_handoff_security().create(board)
    else:
        board.mkdir(mode=0o700)
    store = board / liaison.HANDOFF_DATABASE
    store.write_bytes(b"User-owned bytes")
    store.chmod(0o600)
    with pytest.raises(liaison.LiaisonError, match="database"):
        post_direct(tmp_path)
    assert store.read_bytes() == b"User-owned bytes"
    store.unlink()
    post_direct(tmp_path)
    with sqlite3.connect(store) as database:
        database.execute("UPDATE handoffs SET body = ?", (b"Substituted body",))
    with pytest.raises(liaison.LiaisonError, match="SHA-256"):
        peer_call(
            tmp_path, "inspect", operation="read_handoff", handoff_id="initial-handoff"
        )


def test_foreign_hot_journal_is_preserved_without_recovery(tmp_path):
    board = tmp_path / liaison.HANDOFFS_RELATIVE
    board.parent.mkdir(parents=True)
    if os.name == "nt":
        liaison._windows_handoff_security().create(board)
    else:
        board.mkdir(mode=0o700)
    database = board / liaison.HANDOFF_DATABASE
    setup = """
import os, sqlite3, sys
connection = sqlite3.connect(sys.argv[1])
connection.execute('CREATE TABLE foreign_data (value BLOB)')
connection.executemany('INSERT INTO foreign_data VALUES (?)', [(bytes(4096),)] * 256)
connection.commit()
os.chmod(sys.argv[1], 0o600)
connection.execute('PRAGMA cache_size = 8')
connection.execute('BEGIN IMMEDIATE')
connection.execute('UPDATE foreign_data SET value = randomblob(4096)')
os._exit(0)
"""
    subprocess.run([sys.executable, "-c", setup, str(database)], timeout=10, check=True)
    journal = database.with_name(database.name + "-journal")
    baseline = database.read_bytes(), journal.read_bytes()
    assert baseline[1].startswith(bytes.fromhex("d9d505f920a163d7"))
    with pytest.raises(
        liaison.LiaisonError, match="Unknown handoff database ownership"
    ):
        post_direct(tmp_path)
    assert (database.read_bytes(), journal.read_bytes()) == baseline


@pytest.mark.skipif(os.name != "nt", reason="Requires Windows DACLs")
def test_peer_windows_refuses_existing_inherited_acl_without_rewriting(tmp_path):
    board = tmp_path / liaison.HANDOFFS_RELATIVE
    board.mkdir(parents=True)
    with pytest.raises(
        liaison.LiaisonError, match="Windows handoff directory ACL inherits"
    ):
        post_direct(tmp_path)
    assert list(board.iterdir()) == []


@pytest.mark.skipif(os.name != "posix", reason="POSIX mode and UID checks")
def test_peer_refuses_insecure_store_permissions(tmp_path):
    post_direct(tmp_path)
    board = tmp_path / liaison.HANDOFFS_RELATIVE
    store = board / liaison.HANDOFF_DATABASE
    assert board.stat().st_mode & 0o777 == 0o700
    assert store.stat().st_mode & 0o777 == 0o600
    store.chmod(0o640)
    with pytest.raises(liaison.LiaisonError, match="private to the local owner"):
        peer_call(tmp_path, "inspect", operation="list_handoffs")
    store.chmod(0o600)
    board.chmod(0o770)
    with pytest.raises(liaison.LiaisonError, match="private to the local owner"):
        post_direct(tmp_path, handoff_id="other")


def test_peer_connected_scope_remains_read_only(tmp_path, monkeypatch):
    posted = post_direct(tmp_path)
    monkeypatch.setenv("ANISGUARD_CONNECTED_SCOPE_READ_ONLY", "1")
    assert peer_call(tmp_path, "inspect", operation="list_handoffs")["handoffs"]
    with pytest.raises(liaison.LiaisonError, match="read-only"):
        acknowledge(tmp_path, "read")
    with pytest.raises(liaison.LiaisonError, match="read-only"):
        peer_call(tmp_path, "reverse", receipt_id=posted["receipt_id"])
    with pytest.raises(liaison.LiaisonError, match="read-only"):
        post_direct(tmp_path, handoff_id="other")


def test_peer_receipt_failure_rolls_back_message_atomically(tmp_path, monkeypatch):
    post_direct(tmp_path)

    def fail_receipt(*args, **kwargs):
        raise liaison.LiaisonError("Fixture interrupted receipt")

    monkeypatch.setattr(liaison, "_insert_handoff_receipt", fail_receipt)
    with pytest.raises(liaison.LiaisonError, match="interrupted receipt"):
        post_direct(tmp_path, handoff_id="failed")
    listing = peer_call(tmp_path, "inspect", operation="list_handoffs")
    assert [message["handoff_id"] for message in listing["handoffs"]] == [
        "initial-handoff"
    ]


def test_board_cli_stdin_accepts_large_exact_handoff(tmp_path):
    source = peer_post("🌱" * 13000)
    envelope = {
        "repo_scope": str(tmp_path),
        "action": "apply",
        "direct_handoff": True,
        "request": source,
    }
    process = subprocess.run(
        [
            sys.executable,
            str(liaison.ROOT / "liaison.py"),
            "mcp",
            "--repo",
            str(tmp_path),
            "--handoffs-only",
        ],
        input=liaison._json(envelope),
        capture_output=True,
        timeout=10,
        check=True,
    )
    assert (
        json.loads(process.stdout)["handoff"]["body_sha256"]
        == hashlib.sha256(source["markdown_body"].encode()).hexdigest()
    )


def request(operation, actor="lead", client="codex", session_id="run-one", **fields):
    return {
        "operation": operation,
        "actor": actor,
        "client": client,
        "session_id": session_id,
        "content_attestation": liaison.CONTENT_ATTESTATION,
        **fields,
    }


def update(repo, operation, *, now=NOW, **fields):
    preview = liaison.preview_update(repo, request(operation, **fields), now=now)
    result = liaison.apply_preview(repo, preview, preview["preview_id"], now=now)
    return result


def start(repo, **fields):
    return update(
        repo,
        "start_session",
        goal="Coordinate one bounded source tranche",
        owner_start_ack=liaison.START_ATTESTATION,
        **fields,
    )


def submit(repo, task_id="task-a", **fields):
    return update(
        repo,
        "submit_task",
        task_id=task_id,
        title="Implement the bounded task",
        brief="Preserve existing work and collect exact evidence",
        success_condition="Caller reviews the result against its evidence",
        **fields,
    )


def target(repo):
    return repo / liaison.STATE_RELATIVE


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def board(repo, **fields):
    return liaison.inspect_liaison(repo, now=NOW, **fields)


def test_default_inactive_inspection_writes_nothing(tmp_path):
    value = board(tmp_path)
    assert value["state"] == "inactive"
    assert value["packet_kind"] == "bounded_repository_liaison"
    assert value["actor_identity"] == "caller_attested_not_authenticated"
    assert value["host_wakeup"].startswith("unavailable")
    assert value["spawns_agents"] is False
    assert value["automatic_promotion"] is False
    assert not (tmp_path / ".agents").exists()


def test_start_preview_is_read_only_and_requires_explicit_ack(tmp_path):
    req = request(
        "start_session",
        goal="Bounded coordination",
        owner_start_ack=liaison.START_ATTESTATION,
    )
    preview = liaison.preview_update(tmp_path, req, now=NOW)
    assert preview["expected_pre_hash"] is None
    assert preview["is_memory_tier"] is False
    assert not (tmp_path / ".agents").exists()
    with pytest.raises(liaison.LiaisonError, match="acknowledgement"):
        liaison.apply_preview(tmp_path, preview, "wrong", now=NOW)
    liaison.apply_preview(tmp_path, preview, preview["preview_id"], now=NOW)
    assert sha(target(tmp_path)) == preview["post_hash"]
    assert board(tmp_path)["state"] == "active"
    assert not (tmp_path / liaison.LOCK_RELATIVE).exists()


@pytest.mark.parametrize(
    "change",
    [
        {"owner_start_ack": ""},
        {"content_attestation": ""},
        {"ttl_seconds": True},
        {"ttl_seconds": 59},
        {"ttl_seconds": 86401},
    ],
)
def test_start_refuses_invalid_control_fields(tmp_path, change):
    req = request(
        "start_session",
        goal="Bounded coordination",
        owner_start_ack=liaison.START_ATTESTATION,
    )
    req.update(change)
    with pytest.raises(liaison.LiaisonError):
        liaison.preview_update(tmp_path, req, now=NOW)
    assert not target(tmp_path).exists()


def test_complete_lifecycle_preserves_report_review_distinction(tmp_path):
    source = tmp_path / "feature.py"
    source.write_text("verified artifact bytes")
    start(tmp_path)
    submit(tmp_path, declared_files=["feature.py"])
    submit(tmp_path, task_id="task-b", depends_on=["task-a"])
    update(
        tmp_path, "claim_task", actor="worker", client="antigravity", task_id="task-a"
    )
    update(
        tmp_path,
        "publish_evidence",
        actor="worker",
        client="antigravity",
        evidence_id="proof-a",
        path="feature.py",
        locator="verification note",
        summary="Artifact bytes exist; tests remain caller-reported",
        sha256=sha(source),
    )
    update(
        tmp_path,
        "report_done",
        actor="worker",
        client="antigravity",
        task_id="task-a",
        summary="Implementation reported complete",
        evidence_ids=["proof-a"],
    )
    view = board(tmp_path, task_id="task-a")["tasks"][0]
    assert view["status"] == "reported_done"
    assert view["claim"] is None
    assert board(tmp_path)["evidence"][0]["semantic_claim_verified"] is False
    with pytest.raises(liaison.LiaisonError, match="acceptance"):
        update(tmp_path, "claim_task", task_id="task-b")
    update(
        tmp_path,
        "review_result",
        task_id="task-a",
        result_hash=view["result"]["result_hash"],
        decision="accepted",
        review_note="Reviewed the supplied artifact; model/host behavior unverified",
        review_attestation=liaison.REVIEW_ATTESTATION,
    )
    accepted = board(tmp_path, task_id="task-a")["tasks"][0]
    assert accepted["status"] == "accepted"
    assert accepted["review"]["actor"] == "lead"
    assert accepted["review"]["client"] == "codex"
    assert accepted["review"]["review_attestation"] == liaison.REVIEW_ATTESTATION
    update(tmp_path, "claim_task", task_id="task-b")
    assert board(tmp_path, task_id="task-b")["tasks"][0]["status"] == "claimed"


def test_rejected_result_can_be_reworked_without_losing_previous_result(tmp_path):
    start(tmp_path)
    submit(tmp_path)
    update(tmp_path, "claim_task", task_id="task-a")
    update(tmp_path, "report_done", task_id="task-a", summary="First result")
    view = board(tmp_path)["tasks"][0]
    update(
        tmp_path,
        "review_result",
        task_id="task-a",
        result_hash=view["result"]["result_hash"],
        decision="needs_work",
        review_note="The observed runtime boundary remains untested",
        review_attestation=liaison.REVIEW_ATTESTATION,
    )
    update(tmp_path, "claim_task", task_id="task-a")
    update(tmp_path, "report_done", task_id="task-a", summary="Second result")
    value = board(tmp_path)["tasks"][0]
    assert value["results_history_count"] == 2
    assert value["reviews_history_count"] == 1
    assert value["status"] == "reported_done"


def test_file_claim_conflicts_and_disjoint_claims(tmp_path):
    start(tmp_path)
    submit(tmp_path, declared_files=["one.py"])
    submit(tmp_path, task_id="task-b", declared_files=["one.py", "two.py"])
    update(tmp_path, "claim_task", task_id="task-a")
    with pytest.raises(liaison.LiaisonError, match="overlaps"):
        update(
            tmp_path, "claim_task", task_id="task-b", actor="worker", files=["one.py"]
        )
    update(tmp_path, "claim_task", task_id="task-b", actor="worker", files=["two.py"])
    assert len([t for t in board(tmp_path)["tasks"] if t["status"] == "claimed"]) == 2


def _concurrent_apply(repo, preview, output):
    try:
        result = liaison.apply_preview(repo, preview, preview["preview_id"], now=NOW)
        output.put((True, result["receipt_id"]))
    except liaison.LiaisonError as exc:
        output.put((False, str(exc)))


def test_concurrent_claims_have_one_atomic_winner(tmp_path):
    start(tmp_path)
    submit(tmp_path, declared_files=["same.py"])
    submit(tmp_path, task_id="task-b", declared_files=["same.py"])
    previews = [
        liaison.preview_update(
            tmp_path, request("claim_task", task_id=tid, actor=tid), now=NOW
        )
        for tid in ("task-a", "task-b")
    ]
    ctx = multiprocessing.get_context("fork")
    output = ctx.Queue()
    processes = [
        ctx.Process(target=_concurrent_apply, args=(str(tmp_path), preview, output))
        for preview in previews
    ]
    for process in processes:
        process.start()
    for process in processes:
        process.join(10)
        assert process.exitcode == 0
    results = [output.get(timeout=2) for _ in processes]
    assert sum(success for success, _ in results) == 1
    assert sum(task["status"] == "claimed" for task in board(tmp_path)["tasks"]) == 1


def test_actor_client_must_match_live_claim_for_renewal_and_report(tmp_path):
    start(tmp_path)
    submit(tmp_path)
    update(
        tmp_path, "claim_task", actor="worker", client="antigravity", task_id="task-a"
    )
    for operation in ("renew_claim", "release_claim", "report_done"):
        fields = (
            {"summary": "Another client cannot report this claim"}
            if operation == "report_done"
            else {}
        )
        with pytest.raises(liaison.LiaisonError, match="actor/client"):
            update(tmp_path, operation, task_id="task-a", **fields)
    update(
        tmp_path,
        "renew_claim",
        actor="worker",
        client="antigravity",
        task_id="task-a",
        now=NOW + timedelta(seconds=10),
    )
    update(
        tmp_path,
        "release_claim",
        actor="worker",
        client="antigravity",
        task_id="task-a",
        now=NOW + timedelta(seconds=11),
    )
    assert board(tmp_path)["tasks"][0]["status"] == "pending"


def test_lease_expiry_allows_reclaim_but_not_late_report(tmp_path):
    start(tmp_path)
    submit(tmp_path)
    update(tmp_path, "claim_task", task_id="task-a", lease_seconds=30)
    later = NOW + timedelta(seconds=31)
    with pytest.raises(liaison.LiaisonError, match="unexpired"):
        update(
            tmp_path, "report_done", task_id="task-a", summary="Late result", now=later
        )
    assert (
        liaison.inspect_liaison(tmp_path, now=later)["tasks"][0]["effective_claim"]
        == "expired"
    )
    update(tmp_path, "claim_task", actor="replacement", task_id="task-a", now=later)
    assert (
        liaison.inspect_liaison(tmp_path, now=later)["tasks"][0]["claim"]["actor"]
        == "replacement"
    )


def test_session_expiry_never_deletes_history_or_reactivates(tmp_path):
    start(tmp_path, ttl_seconds=60)
    submit(tmp_path)
    update(tmp_path, "claim_task", task_id="task-a")
    before = target(tmp_path).read_bytes()
    expired = NOW + timedelta(seconds=61)
    value = liaison.inspect_liaison(tmp_path, now=expired)
    assert value["state"] == "expired"
    assert value["tasks"][0]["effective_claim"] == "inactive_session"
    assert target(tmp_path).read_bytes() == before
    with pytest.raises(liaison.LiaisonError, match="expired"):
        update(tmp_path, "renew_session", now=expired)
    with pytest.raises(liaison.LiaisonError, match="collision"):
        start(tmp_path, now=expired)
    start(tmp_path, session_id="run-two", now=expired)
    assert len(liaison.inspect_liaison(tmp_path, now=expired)["sessions"]) == 2


def test_close_and_renew_require_session_starter_attestation(tmp_path):
    start(tmp_path)
    with pytest.raises(liaison.LiaisonError, match="starter"):
        update(tmp_path, "close_session", actor="other")
    update(tmp_path, "renew_session", ttl_seconds=7200)
    update(tmp_path, "close_session")
    assert board(tmp_path)["state"] == "inactive"
    assert board(tmp_path)["sessions"][0]["status"] == "closed"


def test_stale_and_tampered_previews_refuse_without_writes(tmp_path):
    req = request(
        "start_session", goal="First run", owner_start_ack=liaison.START_ATTESTATION
    )
    preview = liaison.preview_update(tmp_path, req, now=NOW)
    with pytest.raises(liaison.LiaisonError, match="expired"):
        liaison.apply_preview(
            tmp_path, preview, preview["preview_id"], now=NOW + timedelta(seconds=60)
        )
    tampered = copy.deepcopy(preview)
    tampered["request"]["goal"] = "Unreviewed replacement"
    with pytest.raises(liaison.LiaisonError, match="content"):
        liaison.apply_preview(tmp_path, tampered, tampered["preview_id"], now=NOW)
    liaison.apply_preview(tmp_path, preview, preview["preview_id"], now=NOW)
    with pytest.raises(liaison.LiaisonError, match="content"):
        liaison.apply_preview(tmp_path, tampered, tampered["preview_id"], now=NOW)
    assert (
        liaison.apply_preview(tmp_path, preview, preview["preview_id"], now=NOW)[
            "changed"
        ]
        is False
    )


def test_two_previews_cannot_overwrite_new_state(tmp_path):
    start(tmp_path)
    a = liaison.preview_update(
        tmp_path,
        request(
            "submit_task",
            task_id="task-a",
            title="A",
            brief="A",
            success_condition="Reviewed",
        ),
        now=NOW,
    )
    b = liaison.preview_update(
        tmp_path,
        request(
            "submit_task",
            task_id="task-b",
            title="B",
            brief="B",
            success_condition="Reviewed",
        ),
        now=NOW,
    )
    liaison.apply_preview(tmp_path, a, a["preview_id"], now=NOW)
    before = target(tmp_path).read_bytes()
    with pytest.raises(liaison.LiaisonError, match="drifted"):
        liaison.apply_preview(tmp_path, b, b["preview_id"], now=NOW)
    assert target(tmp_path).read_bytes() == before


def test_file_live_drift_after_preview_refuses_even_same_size(tmp_path):
    source = tmp_path / "owned.py"
    source.write_text("a")
    start(tmp_path)
    submit(tmp_path, declared_files=["owned.py"])
    preview = liaison.preview_update(
        tmp_path, request("claim_task", task_id="task-a"), now=NOW
    )
    source.write_text("b")
    before = target(tmp_path).read_bytes()
    with pytest.raises(liaison.LiaisonError, match="drifted"):
        liaison.apply_preview(tmp_path, preview, preview["preview_id"], now=NOW)
    assert target(tmp_path).read_bytes() == before


def test_cached_evidence_drift_is_visible_and_blocks_report_and_review(tmp_path):
    source = tmp_path / "proof.txt"
    source.write_text("before")
    start(tmp_path)
    submit(tmp_path, declared_files=["proof.txt"])
    update(
        tmp_path,
        "publish_evidence",
        evidence_id="proof",
        path="proof.txt",
        locator="line:1",
        summary="Evidence bytes",
    )
    update(tmp_path, "claim_task", task_id="task-a")
    source.write_text("after")
    assert board(tmp_path)["evidence"][0]["artifact_hash_status"] == "drifted_or_absent"
    with pytest.raises(liaison.LiaisonError, match="drifted"):
        update(
            tmp_path,
            "report_done",
            task_id="task-a",
            summary="Reported",
            evidence_ids=["proof"],
        )
    update(
        tmp_path,
        "report_done",
        task_id="task-a",
        summary="Reported current artifact without stale evidence",
    )
    view = board(tmp_path)["tasks"][0]
    source.write_text("third")
    with pytest.raises(liaison.LiaisonError, match="drifted"):
        update(
            tmp_path,
            "review_result",
            task_id="task-a",
            result_hash=view["result"]["result_hash"],
            decision="accepted",
            review_note="Cannot accept different artifact",
            review_attestation=liaison.REVIEW_ATTESTATION,
        )


@pytest.mark.parametrize(
    "relative",
    [
        "../foreign.py",
        "/tmp/foreign.py",
        "https://example.com/a",
        "dir/../a",
        "a\\b",
        ".agents/working/liaison-v1.json",
        "x\x00y",
    ],
)
def test_paths_cannot_escape_or_claim_managed_state(tmp_path, relative):
    start(tmp_path)
    with pytest.raises(liaison.LiaisonError):
        submit(tmp_path, declared_files=[relative])


def test_symlink_and_unknown_state_collisions_preserve_bytes(tmp_path):
    foreign = tmp_path / "foreign"
    foreign.mkdir()
    (tmp_path / ".agents").symlink_to(foreign, target_is_directory=True)
    with pytest.raises(liaison.LiaisonError, match="Symlink"):
        start(tmp_path)
    assert list(foreign.iterdir()) == []
    (tmp_path / ".agents").unlink()
    target(tmp_path).parent.mkdir(parents=True)
    target(tmp_path).write_text('{"user_owned":true}')
    original = target(tmp_path).read_bytes()
    with pytest.raises(liaison.LiaisonError, match="Unknown state"):
        start(tmp_path)
    assert target(tmp_path).read_bytes() == original


def test_broken_symlink_state_and_declared_file_refuse(tmp_path):
    target(tmp_path).parent.mkdir(parents=True)
    target(tmp_path).symlink_to(tmp_path / "missing")
    with pytest.raises(liaison.LiaisonError, match="Symlink"):
        board(tmp_path)
    target(tmp_path).unlink()
    (tmp_path / "source.py").symlink_to(tmp_path / "missing")
    start(tmp_path)
    with pytest.raises(liaison.LiaisonError, match="Symlink"):
        submit(tmp_path, declared_files=["source.py"])


def test_fifo_collision_does_not_block(tmp_path):
    target(tmp_path).parent.mkdir(parents=True)
    os.mkfifo(target(tmp_path))
    with pytest.raises(liaison.LiaisonError, match="regular"):
        board(tmp_path)


def test_exact_repository_and_session_isolation(tmp_path):
    one, two = tmp_path / "one", tmp_path / "two"
    one.mkdir()
    two.mkdir()
    with pytest.raises(liaison.LiaisonError, match="process-bound"):
        liaison.dispatch(one, {"repo_scope": str(two), "action": "inspect"}, now=NOW)
    start(one)
    start(two)
    submit(one)
    assert board(two)["tasks"] == []
    start(one, session_id="run-two")
    with pytest.raises(liaison.LiaisonError, match="another session"):
        update(one, "claim_task", task_id="task-a", session_id="run-two")
    with pytest.raises(liaison.LiaisonError, match="another session"):
        board(one, task_id="task-a", session_id="run-two")


def test_unknown_owned_schema_and_result_hash_drift_refuse(tmp_path):
    start(tmp_path)
    state = json.loads(target(tmp_path).read_bytes())
    state["unexpected"] = "preserved"
    target(tmp_path).write_bytes(liaison._owned_bytes(state))
    original = target(tmp_path).read_bytes()
    with pytest.raises(liaison.LiaisonError, match="Unknown"):
        board(tmp_path)
    assert target(tmp_path).read_bytes() == original


def test_source_dumps_secrets_unknown_fields_and_oversize_refuse(tmp_path):
    start(tmp_path)
    for fields in (
        {"brief": "```source dump```"},
        {"brief": "password=abc"},
        {"transcript": "raw history"},
    ):
        req = request(
            "submit_task",
            task_id="task-a",
            title="A",
            brief="Bounded task",
            success_condition="Reviewed",
        )
        req.update(fields)
        with pytest.raises(liaison.LiaisonError):
            liaison.preview_update(tmp_path, req, now=NOW)
    with pytest.raises(liaison.LiaisonError, match="bounded"):
        liaison.dispatch(
            tmp_path,
            {
                "repo_scope": str(tmp_path),
                "action": "inspect",
                "raw": "x" * liaison.MAX_REQUEST_BYTES,
            },
            now=NOW,
        )


def test_capacity_refusal_preserves_history_and_bounded_pull(tmp_path, monkeypatch):
    monkeypatch.setitem(liaison.CAPS, "tasks", 12)
    start(tmp_path)
    for number in range(12):
        update(
            tmp_path,
            "submit_task",
            task_id=f"task-{number}",
            title="Task",
            brief="Evidence " * 220,
            success_condition="Reviewed",
        )
    before = target(tmp_path).read_bytes()
    with pytest.raises(liaison.LiaisonError, match="oversized"):
        submit(tmp_path, task_id="too-many")
    assert target(tmp_path).read_bytes() == before
    value = board(tmp_path, limit=32)
    assert value["counts"]["tasks"] == 12
    assert len(liaison._json(value)) <= liaison.MAX_RESPONSE_BYTES
    assert value["truncated"] is True


def test_receipt_reverse_preserves_displaced_bytes_and_refuses_later_drift(tmp_path):
    initial = start(tmp_path)
    before = target(tmp_path).read_bytes()
    change = submit(tmp_path)
    displaced = target(tmp_path).read_bytes()
    result = liaison.reverse(tmp_path, change["receipt_id"], now=NOW)
    assert result["displaced_state_preserved"] is True
    assert target(tmp_path).read_bytes() == before
    _, _, recovery = liaison._receipt_paths(tmp_path, result["receipt_id"])
    assert recovery.read_bytes() == displaced
    assert liaison.reverse(tmp_path, change["receipt_id"], now=NOW)["changed"] is False
    submit(tmp_path, task_id="different")
    with pytest.raises(liaison.LiaisonError, match="drift"):
        liaison.reverse(tmp_path, initial["receipt_id"], now=NOW)


def test_creation_reverse_restores_absence_with_preserved_history(tmp_path):
    change = start(tmp_path)
    history = target(tmp_path).read_bytes()
    result = liaison.reverse(tmp_path, change["receipt_id"], now=NOW)
    assert not target(tmp_path).exists()
    assert board(tmp_path)["state"] == "inactive"
    _, _, recovery = liaison._receipt_paths(tmp_path, result["receipt_id"])
    assert recovery.read_bytes() == history


def test_reversal_refuses_corrupt_preimage_or_receipt(tmp_path):
    start(tmp_path)
    change = submit(tmp_path)
    before = target(tmp_path).read_bytes()
    receipt, backup, _ = liaison._receipt_paths(tmp_path, change["receipt_id"])
    backup.write_text("corrupt")
    with pytest.raises(liaison.LiaisonError, match="preimage"):
        liaison.reverse(tmp_path, change["receipt_id"], now=NOW)
    assert target(tmp_path).read_bytes() == before
    receipt.write_text('{"user_owned":true}')
    with pytest.raises(liaison.LiaisonError, match="ownership"):
        liaison.reverse(tmp_path, change["receipt_id"], now=NOW)


def test_busy_lock_and_receipt_collision_never_overwrite(tmp_path):
    preview = liaison.preview_update(
        tmp_path,
        request(
            "start_session", goal="Bounded", owner_start_ack=liaison.START_ATTESTATION
        ),
        now=NOW,
    )
    lock = tmp_path / liaison.LOCK_RELATIVE
    lock.parent.mkdir(parents=True)
    lock.write_text("user/process lock")
    with pytest.raises(liaison.LiaisonError, match="busy"):
        liaison.apply_preview(tmp_path, preview, preview["preview_id"], now=NOW)
    assert lock.read_text() == "user/process lock"
    assert board(tmp_path)["lock_present"] is True
    lock.unlink()
    _, backup, _ = liaison._receipt_paths(tmp_path, preview["receipt_id"])
    backup.parent.mkdir()
    backup.write_text("unknown recovery")
    with pytest.raises(liaison.LiaisonError, match="collision"):
        liaison.apply_preview(tmp_path, preview, preview["preview_id"], now=NOW)
    assert backup.read_text() == "unknown recovery"
    assert not target(tmp_path).exists()


def test_failed_atomic_apply_preserves_preimage_and_failure_receipt(
    tmp_path, monkeypatch
):
    start(tmp_path)
    before = target(tmp_path).read_bytes()
    preview = liaison.preview_update(
        tmp_path,
        request(
            "submit_task",
            task_id="task-a",
            title="A",
            brief="A",
            success_condition="Reviewed",
        ),
        now=NOW,
    )
    original_replace = liaison._replace

    def fail_state(repo, path, data):
        if path == target(tmp_path):
            raise OSError("simulated atomic write failure")
        original_replace(repo, path, data)

    monkeypatch.setattr(liaison, "_replace", fail_state)
    with pytest.raises(OSError, match="simulated"):
        liaison.apply_preview(tmp_path, preview, preview["preview_id"], now=NOW)
    assert target(tmp_path).read_bytes() == before
    receipt, backup, _ = liaison._receipt_paths(tmp_path, preview["receipt_id"])
    assert json.loads(receipt.read_bytes())["status"] == "failed"
    assert backup.read_bytes() == before
    assert (
        liaison.reverse(tmp_path, preview["receipt_id"], now=NOW)["already_restored"]
        is True
    )


def test_pending_receipt_after_interruption_can_be_reversed(tmp_path):
    start(tmp_path)
    before = target(tmp_path).read_bytes()
    change = submit(tmp_path)
    path, _, _ = liaison._receipt_paths(tmp_path, change["receipt_id"])
    receipt = json.loads(path.read_bytes())
    receipt["status"] = "pending"
    path.write_bytes(liaison._owned_bytes(receipt, liaison.RECEIPT_OWNER))
    liaison.reverse(tmp_path, change["receipt_id"], now=NOW)
    assert target(tmp_path).read_bytes() == before


def _cli(repo, raw=None, *extra):
    args = [
        sys.executable,
        str(liaison.ROOT / "liaison.py"),
        "mcp",
        "--repo",
        str(repo),
        *extra,
    ]
    if raw is not None:
        args += ["--request-hex", raw.hex()]
    return subprocess.run(args, capture_output=True, text=True, timeout=10)


def test_cli_hex_inspection_and_refused_scope_keep_packet_identity(tmp_path):
    value = _cli(
        tmp_path,
        json.dumps({"repo_scope": str(tmp_path), "action": "inspect"}).encode(),
    )
    assert value.returncode == 0
    assert json.loads(value.stdout)["state"] == "inactive"
    foreign = tmp_path / "foreign"
    foreign.mkdir()
    refusal = _cli(
        tmp_path, json.dumps({"repo_scope": str(foreign), "action": "inspect"}).encode()
    )
    packet = json.loads(refusal.stdout)
    assert refusal.returncode == 1
    assert packet["packet_kind"] == "bounded_repository_liaison"
    assert packet["repo_scope"] == str(tmp_path)
    assert packet["state"] == "refused"
    assert not target(tmp_path).exists()


@pytest.mark.parametrize(
    "raw",
    [
        b'{"action":"inspect","action":"preview"}',
        b'{"x":NaN}',
        b"\xff",
        b"[]",
        b"x" * 16385,
    ],
)
def test_cli_rejects_duplicate_nonfinite_invalid_or_oversize_json(tmp_path, raw):
    value = _cli(tmp_path, raw)
    assert value.returncode == 1
    assert json.loads(value.stdout)["state"] == "refused"
    assert not target(tmp_path).exists()


@pytest.mark.parametrize("hex_value", ["f", "zz", "00 gg"])
def test_cli_rejects_odd_or_nonhex(tmp_path, hex_value):
    value = _cli(tmp_path, None, "--request-hex", hex_value)
    assert value.returncode == 1
    assert json.loads(value.stdout)["state"] == "refused"


def test_request_file_and_stdin_use_same_scoped_dispatch(tmp_path):
    payload = json.dumps({"repo_scope": str(tmp_path), "action": "inspect"})
    path = tmp_path / "request.json"
    path.write_text(payload)
    value = _cli(tmp_path, None, "--request-file", str(path))
    assert value.returncode == 0
    assert json.loads(value.stdout)["state"] == "inactive"
    args = [
        sys.executable,
        str(liaison.ROOT / "liaison.py"),
        "mcp",
        "--repo",
        str(tmp_path),
    ]
    value = subprocess.run(
        args, input=payload, capture_output=True, text=True, timeout=10
    )
    assert value.returncode == 0
    linked = tmp_path / "linked.json"
    linked.symlink_to(path)
    value = _cli(tmp_path, None, "--request-file", str(linked))
    assert value.returncode == 1
    assert (
        "Symlink" in json.loads(value.stdout)["error"]
        or "symlink" in json.loads(value.stdout)["error"]
    )


def test_hardlinked_files_cannot_receive_disjoint_live_claims(tmp_path):
    first = tmp_path / "first.py"
    first.write_text("shared inode")
    os.link(first, tmp_path / "second.py")
    start(tmp_path)
    submit(tmp_path, declared_files=["first.py"])
    submit(tmp_path, task_id="task-b", declared_files=["second.py"])
    update(tmp_path, "claim_task", task_id="task-a")
    with pytest.raises(liaison.LiaisonError, match="overlaps"):
        update(tmp_path, "claim_task", task_id="task-b", actor="worker")


def test_excessively_nested_json_is_a_bounded_cli_refusal(tmp_path):
    raw = b"[" * 1100 + b"0" + b"]" * 1100
    value = _cli(tmp_path, raw)
    assert value.returncode == 1
    packet = json.loads(value.stdout)
    assert packet["packet_kind"] == "bounded_repository_liaison"
    assert packet["repo_scope"] == str(tmp_path)
    assert packet["state"] == "refused"
    assert len(value.stdout.encode()) < 1024


def test_request_file_rejects_symlinked_parent_directory(tmp_path):
    directory = tmp_path / "transport"
    directory.mkdir()
    payload = directory / "request.json"
    payload.write_text(json.dumps({"repo_scope": str(tmp_path), "action": "inspect"}))
    linked = tmp_path / "linked-transport"
    linked.symlink_to(directory, target_is_directory=True)
    value = _cli(tmp_path, None, "--request-file", str(linked / payload.name))
    assert value.returncode == 1
    assert json.loads(value.stdout)["state"] == "refused"
    assert not target(tmp_path).exists()


def test_finite_event_pages_do_not_skip_unreturned_deltas(tmp_path):
    start(tmp_path)
    submit(tmp_path)
    submit(tmp_path, task_id="task-b")
    first = board(tmp_path, limit=1)
    assert len(first["events"]) == 1
    assert first["last_event"] == 3
    assert first["next_after_event"] == 1
    assert first["events_remaining"] == 2
    second = board(tmp_path, limit=1, after_event=first["next_after_event"])
    third = board(tmp_path, limit=1, after_event=second["next_after_event"])
    assert [page["events"][0]["sequence"] for page in (first, second, third)] == [
        1,
        2,
        3,
    ]
    assert third["events_remaining"] == 0
    empty = board(tmp_path, after_event=third["next_after_event"])
    assert empty["events"] == []
    assert empty["next_after_event"] == 3


def test_accepted_result_keeps_review_history_but_reports_live_artifact_drift(tmp_path):
    source = tmp_path / "feature.py"
    source.write_text("reported bytes")
    start(tmp_path)
    submit(tmp_path, declared_files=[source.name])
    update(tmp_path, "claim_task", task_id="task-a")
    update(tmp_path, "report_done", task_id="task-a", summary="Caller reports complete")
    view = board(tmp_path)["tasks"][0]
    update(
        tmp_path,
        "review_result",
        task_id="task-a",
        result_hash=view["result"]["result_hash"],
        decision="accepted",
        review_note="Caller reviewed these bytes",
        review_attestation=liaison.REVIEW_ATTESTATION,
    )
    accepted = board(tmp_path)["tasks"][0]
    assert accepted["result_artifact_hash_status"] == "matches"
    assert accepted["result_semantic_claim_verified"] is False
    source.write_text("different bytes")
    drifted = board(tmp_path)["tasks"][0]
    assert drifted["status"] == "accepted"
    assert drifted["result_artifact_hash_status"] == "drifted_or_absent"
    assert drifted["review"] == accepted["review"]


def test_inspection_artifact_read_budget_is_explicit(tmp_path, monkeypatch):
    source = tmp_path / "proof.txt"
    source.write_text("ten bytes!")
    start(tmp_path)
    update(
        tmp_path,
        "publish_evidence",
        evidence_id="proof-a",
        path=source.name,
        locator="bounded proof",
        summary="Only artifact bytes are checked",
    )
    monkeypatch.setattr(liaison, "MAX_INSPECT_SOURCE_BYTES", 5)
    value = board(tmp_path)
    assert value["evidence"][0]["artifact_hash_status"] == "unverified_read_budget"
    assert value["artifact_bytes_read"] == 0
    monkeypatch.setattr(liaison, "MAX_INSPECT_SOURCE_BYTES", 10)
    value = board(tmp_path)
    assert value["evidence"][0]["artifact_hash_status"] == "matches"
    assert value["artifact_bytes_read"] == 10


@pytest.mark.parametrize("action", [[], {}, None, 1])
def test_direct_dispatch_malformed_action_is_public_refusal(tmp_path, action):
    with pytest.raises(liaison.LiaisonError):
        liaison.dispatch(tmp_path, {"repo_scope": str(tmp_path), "action": action})


@pytest.mark.parametrize("operation", [[], {}, None, 1])
def test_direct_dispatch_malformed_operation_is_public_refusal(tmp_path, operation):
    with pytest.raises(liaison.LiaisonError):
        liaison.dispatch(
            tmp_path,
            {
                "repo_scope": str(tmp_path),
                "action": "preview",
                "request": request(operation),
            },
        )


def test_scope_control_characters_are_public_refusal(tmp_path):
    with pytest.raises(liaison.LiaisonError):
        liaison.dispatch(
            tmp_path, {"repo_scope": "/null\x00scope", "action": "inspect"}
        )


def test_malformed_owned_state_is_preserved_with_public_refusal(tmp_path):
    start(tmp_path)
    value = json.loads(target(tmp_path).read_bytes())
    value["sessions"]["run-one"]["status"] = []
    target(tmp_path).write_bytes(liaison._owned_bytes(value))
    corrupt = target(tmp_path).read_bytes()
    with pytest.raises(liaison.LiaisonError):
        liaison.dispatch(tmp_path, {"repo_scope": str(tmp_path), "action": "inspect"})
    assert target(tmp_path).read_bytes() == corrupt


def test_cli_utf8_bytes_do_not_depend_on_stdout_locale(tmp_path):
    repo = tmp_path / "scope-\U0001f9a6"
    repo.mkdir()
    envelope = json.dumps({"repo_scope": str(repo), "action": "inspect"}).encode()
    environment = {**os.environ, "PYTHONIOENCODING": "ascii:strict"}
    value = subprocess.run(
        [
            sys.executable,
            str(liaison.ROOT / "liaison.py"),
            "mcp",
            "--repo",
            str(repo),
            "--request-hex",
            envelope.hex(),
        ],
        capture_output=True,
        env=environment,
        timeout=10,
    )
    assert value.returncode == 0
    packet = json.loads(value.stdout.decode("utf-8"))
    assert packet["repo_scope"] == str(repo)
    assert packet["success"] is True


def test_operation_contract_is_optional_bounded_and_supports_a_real_preview(tmp_path):
    repo = tmp_path / "repo"
    repo.mkdir()
    basic = liaison.dispatch(repo, {"repo_scope": str(repo), "action": "inspect"})
    assert "operation_contract" not in basic
    report = liaison.dispatch(
        repo, {"repo_scope": str(repo), "action": "inspect", "include_contract": True}
    )
    contract = report["operation_contract"]
    assert report["state"] == "inactive"
    assert len(json.dumps(report).encode()) < liaison.MAX_RESPONSE_BYTES
    request = {
        "operation": "start_session",
        "actor": "codex",
        "client": "codex",
        "session_id": "contract-demo",
        "goal": "A scoped, caller-started test",
        "content_attestation": contract["attestations"]["content_attestation"],
        "owner_start_ack": contract["attestations"]["owner_start_ack"],
        "ttl_seconds": contract["defaults"]["ttl_seconds"],
    }
    preview = liaison.dispatch(
        repo, {"repo_scope": str(repo), "action": "preview", "request": request}
    )
    assert preview["success"] is True
    assert not (repo / liaison.STATE_RELATIVE).exists()
    with pytest.raises(liaison.LiaisonError, match="boolean"):
        liaison.dispatch(
            repo, {"repo_scope": str(repo), "action": "inspect", "include_contract": 1}
        )


def test_inspection_bounds_many_valid_unicode_sessions_even_with_contract(tmp_path):
    for index in range(liaison.CAPS["sessions"]):
        update(
            tmp_path,
            "start_session",
            session_id=f"wide-{index}",
            goal="🐙" * 1000,
            owner_start_ack=liaison.START_ATTESTATION,
        )
    before = target(tmp_path).read_bytes()
    report = board(tmp_path, include_contract=True)
    assert report["state"] == "active"
    assert report["counts"]["sessions"] == liaison.CAPS["sessions"]
    assert len(report["sessions"]) <= 8
    assert report["truncated"] is True
    assert len(liaison._json(report)) <= liaison.MAX_RESPONSE_BYTES
    assert target(tmp_path).read_bytes() == before
