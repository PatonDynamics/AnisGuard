"""Integrated end-to-end tests for T708: Durable Library Lifecycle.

Covers the complete connected milestone:
1. Reviewed candidates and unreviewed failure-closed gates.
2. Candidate promotion -> native save acknowledgement.
3. Working-set checkpoint proposals and application -> native save acknowledgement.
4. Task-closure completion outcome filing -> native save acknowledgement.
5. Scoped episodic recall via native MCP query_memory(tier="episodic").
6. Memory lifecycle transitions (archive/supersede) to archival_memory.md.
7. Archival recall via native MCP query_memory(tier="archival"), removing episodic.
8. Reversal of lifecycle transitions -> restore to episodic memory and recall.
"""

from __future__ import annotations

import hashlib
import json
import os
import select
import subprocess
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import pytest

import conversation_insights as insights
import memory_lifecycle as lifecycle
import working_set
from scripts import task_close_check

NOW = datetime(2026, 10, 23, 12, 0, tzinfo=timezone.utc)


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _request_json(
    process: subprocess.Popen[bytes], req: dict[str, Any]
) -> dict[str, Any]:
    process.stdin.write((json.dumps(req, separators=(",", ":")) + "\n").encode())
    process.stdin.flush()
    response_buffer = getattr(process, "_response_buffer", bytearray())
    deadline = time.monotonic() + 10
    while b"\n" not in response_buffer:
        remaining = deadline - time.monotonic()
        if remaining <= 0 or not select.select([process.stdout], [], [], remaining)[0]:
            raise TimeoutError("Timed out waiting for native MCP JSON response")
        chunk = os.read(process.stdout.fileno(), 4096)
        if not chunk:
            raise AssertionError(
                "Native MCP process closed stdout before a JSON response"
            )
        response_buffer.extend(chunk)
    line, _, remainder = response_buffer.partition(b"\n")
    process._response_buffer = bytearray(remainder)
    return json.loads(line)


def _start_native_mcp(
    repo: Path, home: Path, native_binary: Path
) -> subprocess.Popen[bytes]:
    index_path = repo / ".agents" / "cache" / "index.bin"
    index_path.parent.mkdir(parents=True, exist_ok=True)
    env = dict(
        os.environ,
        HOME=str(home),
        USERPROFILE=str(home),
        ANISGUARD_REPO_ROOT=str(repo),
        GEM_CORE_INDEX_PATH=str(index_path),
    )
    process = subprocess.Popen(
        [str(native_binary), "mcp"],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        bufsize=0,
        cwd=str(repo),
        env=env,
    )
    init_res = _request_json(
        process,
        {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "initialize",
            "params": {
                "protocolVersion": "2024-11-05",
                "capabilities": {},
                "clientInfo": {"name": "test-t708", "version": "1.0"},
            },
        },
    )
    assert "capabilities" in init_res.get("result", {})
    process.stdin.write(
        json.dumps(
            {"jsonrpc": "2.0", "method": "notifications/initialized", "params": {}}
        ).encode()
        + b"\n"
    )
    process.stdin.flush()
    return process


def _call_tool(
    process: subprocess.Popen[bytes], repo: Path, name: str, **arguments: Any
) -> dict[str, Any]:
    req = {
        "jsonrpc": "2.0",
        "id": 100,
        "method": "tools/call",
        "params": {
            "name": name,
            "arguments": {"repo_scope": str(repo), **arguments},
        },
    }
    return _request_json(process, req)


def _scoped_memory_evidence(response_text: str) -> str:
    if response_text.strip().startswith("{"):
        packet = json.loads(response_text).get("packet", response_text)
    else:
        packet = response_text
    scoped = packet.split("## Scoped Repository Evidence", 1)[-1].split(
        "</untrusted_workspace_data>", 1
    )[0]
    blocks = scoped.split("### Evidence: ")
    return "\n".join(
        block for block in blocks[1:] if "/.agents/memory/" in block.splitlines()[0]
    )


def test_t708_same_second_collision_survivor_keeps_record_id():
    heading = "### Episode 2026-10-24T06:07:00Z"
    source = (
        f"{heading}\n- Summary: Old decision.\n- Temporal-status: active\n\n"
        f"{heading}\n- Summary: Current decision.\n- Temporal-status: active\n\n"
        "### Episode 2026-10-24T06:07:01Z\n- Summary: Unrelated record.\n"
    ).encode()
    maximum = lifecycle.load_memory_lifecycle_contract()["limits"][
        "maximum_records_per_file"
    ]
    before = lifecycle._parse_records(
        source, "episodic", global_scope=False, maximum_records=maximum
    )
    old = next(record for record in before if record.summary == "Old decision.")
    current = next(record for record in before if record.summary == "Current decision.")
    unrelated = next(
        record for record in before if record.summary == "Unrelated record."
    )
    assert old.record_id != current.record_id

    after_bytes = lifecycle._remove_and_stabilize_collision_survivors(
        source, before, old
    )
    after = lifecycle._parse_records(
        after_bytes, "episodic", global_scope=False, maximum_records=maximum
    )
    current_after = next(
        record for record in after if record.summary == "Current decision."
    )
    unrelated_after = next(
        record for record in after if record.summary == "Unrelated record."
    )
    assert current_after.record_id == current.record_id
    assert f"- Memory-id: {current.record_id}" in current_after.content
    assert (
        current_after.content.replace(f"- Memory-id: {current.record_id}\n", "")
        == current.content
    )
    assert unrelated_after.content == unrelated.content
    assert all(record.summary != "Old decision." for record in after)


def _seed_same_second_collision(repo: Path) -> tuple[Path, bytes, Any, Any]:
    memory = repo / ".agents" / "memory"
    memory.mkdir(parents=True, exist_ok=True)
    archival_path = memory / "archival_memory.md"
    if not archival_path.exists():
        archival_path.write_bytes(b"# Archival Memory\n")
    source_path = memory / "episodic_memory.md"
    heading = "### Episode 2026-10-24T06:07:00Z"
    source = (
        f"{heading}\n- Summary: Old decision.\n- Temporal-status: active\n\n"
        f"{heading}\n- Summary: Current decision.\n- Temporal-status: active\n"
    ).encode()
    source_path.write_bytes(source)
    maximum = lifecycle.load_memory_lifecycle_contract()["limits"][
        "maximum_records_per_file"
    ]
    records = lifecycle._parse_records(
        source, "episodic", global_scope=False, maximum_records=maximum
    )
    old = next(record for record in records if record.summary == "Old decision.")
    current = next(
        record for record in records if record.summary == "Current decision."
    )
    return source_path, source, old, current


def test_t708_archive_without_replacement_stabilizes_collision_and_reverses(tmp_path):
    repo = tmp_path / "repo"
    repo.mkdir()
    source_path, source_before, old, current = _seed_same_second_collision(repo)
    archive_path = repo / ".agents" / "memory" / "archival_memory.md"
    archive_before = archive_path.read_bytes()
    request = {
        "scope": "repository",
        "transition": "archive",
        "source_tier": "episodic",
        "record_id": old.record_id,
        "record_sha256": old.sha256,
        "reason": "Archive the older colliding episode.",
        "reviewer": "owner",
        "reviewed_at": "2026-10-24T06:07:02Z",
    }

    preview = lifecycle.preview_transition(repo, request)
    assert preview["replacement"] is None
    applied = lifecycle.apply_transition(repo, preview, preview["preview_id"])
    assert applied["success"] is True

    maximum = lifecycle.load_memory_lifecycle_contract()["limits"][
        "maximum_records_per_file"
    ]
    remaining = lifecycle._parse_records(
        source_path.read_bytes(),
        "episodic",
        global_scope=False,
        maximum_records=maximum,
    )
    survivor = next(
        record for record in remaining if record.summary == "Current decision."
    )
    assert survivor.record_id == current.record_id
    assert f"- Memory-id: {current.record_id}" in survivor.content

    reversed_transition = lifecycle.reverse_transition(
        repo, applied["receipt_id"], now=NOW
    )
    assert reversed_transition["success"] is True
    assert source_path.read_bytes() == source_before
    assert archive_path.read_bytes() == archive_before


def test_t708_cross_tier_supersession_stabilizes_collision_and_reverses(tmp_path):
    repo = tmp_path / "repo"
    repo.mkdir()
    source_path, source_before, old, current = _seed_same_second_collision(repo)
    archive_path = repo / ".agents" / "memory" / "archival_memory.md"
    archive_before = archive_path.read_bytes()
    core_path = repo / ".agents" / "memory" / "core_memory.md"
    core_path.write_text(
        "## Current core decision\n- Summary: Current core replacement.\n"
        "- Temporal-status: active\n",
        encoding="utf-8",
    )
    core_records = lifecycle._parse_records(
        core_path.read_bytes(), "core", global_scope=False, maximum_records=64
    )
    replacement = core_records[0]
    request = {
        "scope": "repository",
        "transition": "supersede",
        "source_tier": "episodic",
        "record_id": old.record_id,
        "record_sha256": old.sha256,
        "replacement_tier": "core",
        "replacement_id": replacement.record_id,
        "replacement_sha256": replacement.sha256,
        "reason": "Supersede the episode with a reviewed core record.",
        "reviewer": "owner",
        "reviewed_at": "2026-10-24T06:07:03Z",
    }

    preview = lifecycle.preview_transition(repo, request)
    assert preview["replacement"]["tier"] == "core"
    applied = lifecycle.apply_transition(repo, preview, preview["preview_id"])
    assert applied["success"] is True

    maximum = lifecycle.load_memory_lifecycle_contract()["limits"][
        "maximum_records_per_file"
    ]
    remaining = lifecycle._parse_records(
        source_path.read_bytes(),
        "episodic",
        global_scope=False,
        maximum_records=maximum,
    )
    survivor = next(
        record for record in remaining if record.summary == "Current decision."
    )
    assert survivor.record_id == current.record_id
    assert f"- Memory-id: {current.record_id}" in survivor.content

    reversed_transition = lifecycle.reverse_transition(
        repo, applied["receipt_id"], now=NOW
    )
    assert reversed_transition["success"] is True
    assert source_path.read_bytes() == source_before
    assert archive_path.read_bytes() == archive_before


@pytest.fixture
def repo_env(tmp_path: Path, experimental_core_binary: Path):

    repo = tmp_path / "repo"
    repo.mkdir(parents=True)
    home = tmp_path / "home"
    home.mkdir(parents=True)

    # Initialize repository memory directories and baseline files
    mem_dir = repo / ".agents" / "memory"
    mem_dir.mkdir(parents=True)
    (mem_dir / "core_memory.md").write_text(
        "# Core Memory\n- Project: Test\n", encoding="utf-8"
    )
    (mem_dir / "episodic_memory.md").write_text(
        "### Compacted Episodes (auto-summarised by Librarian)\n\n"
        "- Episode 0:: Baseline\n",
        encoding="utf-8",
    )
    (mem_dir / "archival_memory.md").write_text("# Archival Memory\n", encoding="utf-8")
    (mem_dir / "project_patterns.md").write_text(
        "# Project Patterns\n", encoding="utf-8"
    )
    (mem_dir / "pattern_archive.md").write_text("# Pattern Archive\n", encoding="utf-8")

    # Shield config
    (repo / ".agents" / "shield_config.json").write_text(
        json.dumps(
            {
                "workflow_depth": 20,
                "context_limit_percent": 20,
                "live_settings_revision": 1,
            }
        ),
        encoding="utf-8",
    )

    # Repository code file for indexing
    (repo / "solution.py").write_text(
        "def run_solution():\n    return 'durable library active'\n",
        encoding="utf-8",
    )

    # Ledger
    ledger = {
        "ledger_revision": "rev-1",
        "completion_programme": {
            "progress_tracking": {"outcomes": [{"task_id": "T708", "accepted": False}]}
        },
        "tasks": [
            {
                "id": "T708",
                "title": "Prove useful context and teach local effort controls",
                "acceptance": (
                    "Durable library lifecycle passes. Native recall verified."
                ),
                "state": "open",
            },
            {
                "id": "T709",
                "title": "Subsystem durable library lifecycle",
                "acceptance": (
                    "Durable library lifecycle passes. Native recall verified."
                ),
                "state": "open",
            },
        ],
    }
    (repo / "capability_ledger.json").write_text(
        json.dumps(ledger, indent=2), encoding="utf-8"
    )

    # Working set document
    ws_req = {
        "owner": "repository owner",
        "ttl_seconds": 7200,
        "goal": {
            "summary": "Advance T708 durable library lifecycle.",
            "success_condition": "Lifecycle verified end-to-end.",
            "status": "active",
        },
        "questions": [
            {"summary": "Is native memory saving acknowledged?", "status": "open"}
        ],
        "hypotheses": [
            {
                "summary": "Native memory updates refresh index immediately.",
                "status": "active",
            }
        ],
        "evidence_pointers": [
            {
                "summary": "Native MCP receipt",
                "status": "supports",
                "reference": "capability_ledger.json:T708",
            }
        ],
        "gaps": [
            {
                "summary": "Verify live MCP stdio recall.",
                "status": "open",
                "evidence_requirements": ["stdio test"],
            }
        ],
        "contradictions": [{"summary": "None", "status": "open"}],
        "pending_decisions": [
            {
                "summary": "Archive or supersede?",
                "status": "pending",
                "options": ["archive", "supersede"],
            }
        ],
        "tried_approaches": [
            {
                "summary": "Direct append without native lock",
                "status": "failed",
                "failure_cause": "violates single-writer invariant",
            }
        ],
        "next_actions": [
            {"summary": "Run integrated lifecycle test.", "status": "pending"}
        ],
    }
    preview = working_set.preview_update(repo, ws_req, now=NOW)
    working_set.apply_preview(repo, preview, preview["preview_id"])

    return repo, home, experimental_core_binary


def _make_candidate(
    repo: Path,
    tag: str,
    items: list[dict[str, Any]] | None = None,
    *,
    owner_reviewed: bool = True,
    apply: bool = True,
    source_file: Path | None = None,
) -> tuple[Path, str]:
    if source_file is None:
        source_file = repo / f"source_{tag}.jsonl"
        if not source_file.is_file():
            source_file.write_text(
                json.dumps(
                    {"event": "chat", "tag": tag, "text": "Owner approved instructions"}
                )
                + "\n",
                encoding="utf-8",
            )
    has_global = any(
        isinstance(item, dict) and item.get("scope") == "system_workflow"
        for item in (items or [])
    )
    request = {
        "source": {
            "path": str(source_file),
            "kind": "chat_export",
            "observed_at": "2026-10-23T10:00:00Z",
            "locators": [f"owner:{tag}"],
        },
        "review": {
            "owner_reviewed": True,
            "reviewer": "owner",
            "reviewed_at": "2026-10-23T11:00:00Z",
            "global_scope_attested": True if has_global else None,
        },
        "insights": items
        or [
            {
                "id": "insight-01",
                "scope": "repository",
                "type": "decision",
                "summary": "T708 milestone decision: durable library integration.",
                "details": (
                    "Native checkpoint adapter preserves atomic locking and receipting."
                ),
            }
        ],
    }
    if not has_global:
        request["review"].pop("global_scope_attested", None)

    preview = insights.preview_import(repo, request)
    candidate_id = preview["candidate_id"]
    cand_path = repo / preview["target_relative_path"]

    if owner_reviewed and apply:
        insights.apply_import(repo, preview, preview["preview_id"], now=NOW)
    else:
        # Unreviewed/unapplied candidate has no authentic import receipt.
        cand_path.parent.mkdir(parents=True, exist_ok=True)
        cand_doc = dict(preview["candidate"])
        if not owner_reviewed:
            cand_doc["review"]["owner_reviewed"] = False
        cand_path.write_bytes(insights._document_bytes(cand_doc))

    return cand_path, candidate_id


def _make_task_close_packet(repo: Path, task_id: str = "T709") -> Path:
    evidence_file = repo / "evidence.txt"
    evidence_file.write_text("All checks passed and verified.\n", encoding="utf-8")
    evidence_sha = _sha256(evidence_file.read_bytes())

    packet = {
        "schema_version": 1,
        "task_id": task_id,
        "ledger_revision": "rev-1",
        "acceptance_sha256": task_close_check.acceptance_sha256(
            "Durable library lifecycle passes. Native recall verified."
        ),
        "acceptance_text": "Durable library lifecycle passes. Native recall verified.",
        "checklist": [
            {
                "id": "A001",
                "text": "Durable library lifecycle passes. ",
                "status": "complete",
            },
            {"id": "A002", "text": "Native recall verified.", "status": "complete"},
        ],
        "changed_paths": ["solution.py"],
        "observed_behavior": (
            "Complete durable library lifecycle verified under native MCP."
        ),
        "checks": [
            {
                "name": "integrated suite",
                "result": "passed",
                "evidence": [{"path": "evidence.txt", "sha256": evidence_sha}],
            }
        ],
        "review": {
            "disposition": "approved",
            "reviewer": "independent auditor",
            "evidence": [{"path": "evidence.txt", "sha256": evidence_sha}],
        },
        "owner_acceptance": {
            "disposition": "not_required",
            "reason": "Internal subsystem verification.",
            "evidence": [],
        },
        "remaining_acceptance": [],
    }
    packet_path = repo / "task_close_packet.json"
    packet_path.write_text(json.dumps(packet, indent=2), encoding="utf-8")
    return packet_path


def test_t708_candidate_unreviewed_promotion_fails_closed(repo_env):
    repo, _, native_binary = repo_env
    cand_path, cand_id = _make_candidate(repo, "cand-unrev", owner_reviewed=False)

    with pytest.raises(
        insights.ConversationInsightError, match="authentic applied reviewed import"
    ):
        insights.promote_candidate(
            repo,
            cand_id,
            reviewer="owner",
            native_binary=native_binary,
        )


def test_t708_complete_durable_lifecycle_and_recall_loop(repo_env):
    repo, home, native_binary = repo_env

    # -------------------------------------------------------------------------
    # Stage 1: Promote Reviewed Candidate -> Native Save Acknowledgement
    # -------------------------------------------------------------------------
    cand_path, cand_id = _make_candidate(repo, "cand-rev", owner_reviewed=True)
    promote_res = insights.promote_candidate(
        repo,
        cand_id,
        reviewer="owner",
        native_binary=native_binary,
        now=NOW,
    )
    assert promote_res["success"] is True
    assert promote_res["operation"] == "promote_candidate"
    assert promote_res["repository_memory_written"] is True
    assert promote_res["candidate_id"] == cand_id
    assert promote_res["promoted_insights"] == ["insight-01"]
    assert promote_res["native_acknowledgement"]["operation_success"] is True

    # Candidate file status transitioned to "promoted"
    cand_data = json.loads(cand_path.read_text(encoding="utf-8"))
    assert cand_data["status"] == "promoted"
    assert cand_data["memory_boundary"]["repository_memory_written"] is True

    # Receipt exists on disk
    receipt_path = (
        repo
        / ".agents"
        / "working"
        / "conversation-insight-receipts"
        / f"{promote_res['receipt_id']}.json"
    )
    assert receipt_path.is_file()

    # Episodic memory updated
    episodic_text = (repo / ".agents" / "memory" / "episodic_memory.md").read_text(
        encoding="utf-8"
    )
    assert "T708 milestone decision: durable library integration." in episodic_text

    # -------------------------------------------------------------------------
    # Stage 2: Normal Ongoing Working-Set Checkpoint -> Native Save Acknowledgement
    # -------------------------------------------------------------------------
    ws_prop = working_set.propose_memory_checkpoint(
        repo,
        {
            "kind": "discovery",
            "summary": "Working set ongoing progress: verified adaptive retrieval.",
            "evidence": "Observed via unit test suite.",
            "confidence": "verified",
        },
        now=NOW,
    )
    assert ws_prop["success"] is True
    assert ws_prop["action"] == "propose_checkpoint"
    assert ws_prop["boundaries"]["owner_review_required"] is True

    # Mismatched acknowledgement fails closed
    with pytest.raises(working_set.WorkingSetError, match="acknowledgement must match"):
        working_set.apply_checkpoint_proposal(
            repo,
            ws_prop,
            "wrong-ack",
            reviewer="owner",
            binary_path=native_binary,
            now=NOW,
        )

    # Valid acknowledgement applies
    ws_apply = working_set.apply_checkpoint_proposal(
        repo,
        ws_prop,
        ws_prop["proposal_id"],
        reviewer="owner",
        binary_path=native_binary,
        now=NOW,
    )
    assert ws_apply["success"] is True
    assert ws_apply["repository_memory_written"] is True
    assert ws_apply["native_acknowledgement"]["operation_success"] is True

    # Episodic memory updated
    episodic_text = (repo / ".agents" / "memory" / "episodic_memory.md").read_text(
        encoding="utf-8"
    )
    assert "verified adaptive retrieval" in episodic_text

    # -------------------------------------------------------------------------
    # Stage 3: Task-Close Outcome Filing -> Native Save Acknowledgement
    # -------------------------------------------------------------------------
    packet_path = _make_task_close_packet(repo, "T709")
    tc_prop = task_close_check.propose_task_close_checkpoint(
        repo, packet_path, kind="fix"
    )
    assert tc_prop["success"] is True
    assert tc_prop["source"]["task_id"] == "T709"
    assert tc_prop["native_call"]["arguments"]["kind"] == "fix"

    tc_apply = task_close_check.apply_task_close_checkpoint(
        repo,
        tc_prop,
        tc_prop["proposal_id"],
        reviewer="owner",
        binary_path=native_binary,
    )
    assert tc_apply["success"] is True
    assert tc_apply["repository_memory_written"] is True

    # Episodic memory updated
    episodic_text = (repo / ".agents" / "memory" / "episodic_memory.md").read_text(
        encoding="utf-8"
    )
    assert "Task T709 completed" in episodic_text

    # -------------------------------------------------------------------------
    # Stage 4: Live Stdio MCP Recall from Episodic Memory
    # -------------------------------------------------------------------------
    proc = _start_native_mcp(repo, home, native_binary)
    try:
        resp = _call_tool(
            proc,
            repo,
            "query_memory",
            query="T708 milestone decision",
            tier="episodic",
            retrieval_mode="lexical",
        )
        assert resp["result"]["isError"] is False
        payload = resp["result"]["content"][0]["text"]
        assert "T708 milestone decision: durable library integration." in payload
    finally:
        proc.terminate()
        proc.wait(timeout=5)

    # -------------------------------------------------------------------------
    # Stage 5: Memory Lifecycle Transition (Archive)
    # -------------------------------------------------------------------------
    inspected = lifecycle.inspect_lifecycle(repo)
    episodic_records = inspected["inventory"]["episodic"]["records"]
    assert len(episodic_records) >= 3

    # Find the candidate insight record to archive
    target_rec = next(
        r for r in episodic_records if "T708 milestone decision" in r["summary"]
    )

    req = {
        "scope": "repository",
        "transition": "archive",
        "source_tier": "episodic",
        "record_id": target_rec["record_id"],
        "record_sha256": target_rec["sha256"],
        "reason": "Milestone completed; archiving for historical recall.",
        "reviewer": "owner",
        "reviewed_at": "2026-10-23T12:00:00Z",
    }
    prev = lifecycle.preview_transition(repo, req)
    assert prev["action"] == "transition"
    assert prev["request"]["transition"] == "archive"

    applied_trans = lifecycle.apply_transition(repo, prev, prev["preview_id"])
    assert applied_trans["success"] is True

    # Verify disk files
    episodic_after = (repo / ".agents" / "memory" / "episodic_memory.md").read_text(
        encoding="utf-8"
    )
    archival_after = (repo / ".agents" / "memory" / "archival_memory.md").read_text(
        encoding="utf-8"
    )
    assert "T708 milestone decision: durable library integration." not in episodic_after
    assert "T708 milestone decision: durable library integration." in archival_after

    # -------------------------------------------------------------------------
    # Stage 6: Live Stdio MCP Recall from Archival Memory (and omission from episodic)
    # -------------------------------------------------------------------------
    proc2 = _start_native_mcp(repo, home, native_binary)
    try:
        # Check episodic tier: record MUST NOT be recalled
        resp_ep = _call_tool(
            proc2,
            repo,
            "query_memory",
            query="T708 milestone decision",
            tier="episodic",
            retrieval_mode="lexical",
        )
        payload_ep = resp_ep["result"]["content"][0]["text"]
        assert "T708 milestone decision: durable library integration." not in payload_ep

        # Check archival tier: record MUST be recalled
        resp_arch = _call_tool(
            proc2,
            repo,
            "query_memory",
            query="T708 milestone decision",
            tier="archival",
            retrieval_mode="lexical",
        )
        payload_arch = resp_arch["result"]["content"][0]["text"]
        assert "T708 milestone decision: durable library integration." in payload_arch
    finally:
        proc2.terminate()
        proc2.wait(timeout=5)

    # -------------------------------------------------------------------------
    # Stage 7: Lifecycle Reversal -> Restore to Episodic Memory
    # -------------------------------------------------------------------------
    rev_res = lifecycle.reverse_transition(repo, applied_trans["receipt_id"])
    assert rev_res["success"] is True

    # Verify disk files after reversal
    episodic_restored = (repo / ".agents" / "memory" / "episodic_memory.md").read_text(
        encoding="utf-8"
    )
    archival_restored = (repo / ".agents" / "memory" / "archival_memory.md").read_text(
        encoding="utf-8"
    )
    assert "T708 milestone decision: durable library integration." in episodic_restored
    assert (
        "T708 milestone decision: durable library integration." not in archival_restored
    )

    # -------------------------------------------------------------------------
    # Stage 8: Live Stdio MCP Recall Restored to Episodic Memory
    # -------------------------------------------------------------------------
    proc3 = _start_native_mcp(repo, home, native_binary)
    try:
        resp_restored = _call_tool(
            proc3,
            repo,
            "query_memory",
            query="T708 milestone decision",
            tier="episodic",
            retrieval_mode="lexical",
        )
        payload_restored = resp_restored["result"]["content"][0]["text"]
        assert (
            "T708 milestone decision: durable library integration." in payload_restored
        )
    finally:
        proc3.terminate()
        proc3.wait(timeout=5)


def test_t708_double_promotion_refused(repo_env):
    repo, _, native_binary = repo_env
    cand_path, cand_id = _make_candidate(repo, "cand-twice", owner_reviewed=True)
    first = insights.promote_candidate(
        repo,
        cand_id,
        reviewer="owner",
        native_binary=native_binary,
        now=NOW,
    )
    assert first["success"] is True
    assert first["repository_memory_written"] is True

    # Promoting again is idempotent: reports success but writes no duplicate memory
    second = insights.promote_candidate(
        repo,
        cand_id,
        reviewer="owner",
        native_binary=native_binary,
        now=NOW,
    )
    assert second["success"] is True
    assert second["changed"] is False
    assert second["repository_memory_written"] is False


def test_t708_foreign_scope_refused(repo_env, tmp_path):
    repo, _, native_binary = repo_env
    foreign_repo = tmp_path / "foreign"
    foreign_repo.mkdir()

    # Working set proposal for foreign repo
    ws_prop = working_set.propose_memory_checkpoint(
        repo,
        {
            "kind": "discovery",
            "summary": "Foreign proposal",
            "evidence": "ev",
            "confidence": "verified",
        },
        now=NOW,
    )
    with pytest.raises(
        working_set.WorkingSetError, match="proposal repo_scope does not match"
    ):
        working_set.apply_checkpoint_proposal(
            foreign_repo,
            ws_prop,
            ws_prop["proposal_id"],
            reviewer="owner",
            binary_path=native_binary,
        )


def test_t708_lifecycle_supersession_and_recall(repo_env):
    repo, home, native_binary = repo_env

    # 1. Promote initial candidate (old decision)
    cand_path, cand_id = _make_candidate(repo, "cand-old", owner_reviewed=True)
    insights.promote_candidate(
        repo,
        cand_id,
        reviewer="owner",
        native_binary=native_binary,
        now=NOW,
    )

    # 2. Record replacement outcome (new decision) via task-close
    packet_path = _make_task_close_packet(repo, "T709")
    tc_prop = task_close_check.propose_task_close_checkpoint(
        repo,
        packet_path,
        kind="decision",
        summary="Superseding decision: newer verified algorithm deployed.",
    )
    task_close_check.apply_task_close_checkpoint(
        repo,
        tc_prop,
        tc_prop["proposal_id"],
        reviewer="owner",
        binary_path=native_binary,
    )

    # 3. Inspect lifecycle
    inspected = lifecycle.inspect_lifecycle(repo)
    records = inspected["inventory"]["episodic"]["records"]
    old_rec = next(r for r in records if "T708 milestone decision" in r["summary"])
    new_rec = next(r for r in records if "Superseding decision" in r["summary"])

    # 4. Preview and apply supersession
    req = {
        "scope": "repository",
        "source_tier": "episodic",
        "record_id": old_rec["record_id"],
        "record_sha256": old_rec["sha256"],
        "transition": "supersede",
        "replacement_tier": "episodic",
        "replacement_id": new_rec["record_id"],
        "replacement_sha256": new_rec["sha256"],
        "reason": "Superseded by verified newer algorithm.",
        "reviewer": "owner",
        "reviewed_at": "2026-10-23T12:00:00Z",
    }
    prev = lifecycle.preview_transition(repo, req)
    assert prev["action"] == "transition"
    assert prev["request"]["transition"] == "supersede"

    episodic_before_transition = (
        repo / ".agents" / "memory" / "episodic_memory.md"
    ).read_bytes()
    archival_before_transition = (
        repo / ".agents" / "memory" / "archival_memory.md"
    ).read_bytes()
    applied = lifecycle.apply_transition(repo, prev, prev["preview_id"])
    assert applied["success"] is True

    # 5. Check archival content: has status superseded and Superseded-by link
    archival_text = (repo / ".agents" / "memory" / "archival_memory.md").read_text(
        encoding="utf-8"
    )
    assert "- Temporal-status: superseded" in archival_text
    assert f"- Superseded-by: {new_rec['record_id']}" in archival_text

    # 6. Recall the superseded archive and the current episodic correction.
    proc = _start_native_mcp(repo, home, native_binary)
    try:
        # Query episodic: new decision returned, old decision absent
        ep_res = _call_tool(
            proc,
            repo,
            "query_memory",
            query="Superseding decision",
            tier="episodic",
            retrieval_mode="lexical",
        )
        ep_text = ep_res["result"]["content"][0]["text"]
        assert "Superseding decision: newer verified algorithm deployed." in ep_text

        old_res = _call_tool(
            proc,
            repo,
            "query_memory",
            query="durable library integration",
            tier="episodic",
            retrieval_mode="lexical",
        )
        old_text = old_res["result"]["content"][0]["text"]
        # The episodic tier should NOT return the superseded record evidence
        if "## Scoped Repository Evidence" in old_text:
            old_evidence = old_text.split("## Scoped Repository Evidence", 1)[1]
            assert "durable library integration" not in old_evidence

        # Archival recall detects supersession while the correction lives
        # is outside the selected tier, honestly reporting the safeguard notice.
        arch_res = _call_tool(
            proc,
            repo,
            "query_memory",
            query="durable library integration",
            tier="archival",
            retrieval_mode="lexical",
        )
        arch_text = arch_res["result"]["content"][0]["text"]
        omission_notice = (
            "Obsolete or ambiguous memory omitted: its current correction is "
            "unresolved or outside the selected tier."
        )
        old_body = "T708 milestone decision: durable library integration."
        current_body = "Superseding decision: newer verified algorithm deployed."
        archival_memory_evidence = _scoped_memory_evidence(arch_text)
        if omission_notice in arch_text:
            assert old_body not in archival_memory_evidence
        else:
            assert old_body in archival_memory_evidence
            assert "Temporal-status: superseded" in archival_memory_evidence
            assert f"Superseded-by: {new_rec['record_id']}" in archival_memory_evidence
            assert current_body in archival_memory_evidence

        # An old cue must resolve to the current replacement in emitted evidence.
        all_res = _call_tool(
            proc,
            repo,
            "query_memory",
            query=old_body,
            tier="all",
            retrieval_mode="lexical",
        )
        all_text = all_res["result"]["content"][0]["text"]
        assert "## Scoped Repository Evidence" in all_text
        all_memory_evidence = _scoped_memory_evidence(all_text)
        assert current_body in all_memory_evidence
        post_transition = lifecycle.inspect_lifecycle(repo)["inventory"]["episodic"][
            "records"
        ]
        current_record = next(
            record for record in post_transition if record["summary"] == current_body
        )
        assert current_record["record_id"] == new_rec["record_id"], (
            "The archived Superseded-by identity must still identify the "
            "current episode after "
            "the old same-heading episode is moved to archival memory."
        )
        if old_body in all_memory_evidence:
            assert "Temporal-status: superseded" in all_memory_evidence
            assert f"Superseded-by: {new_rec['record_id']}" in all_memory_evidence
            assert current_body in all_memory_evidence
    finally:
        proc.terminate()
        proc.wait(timeout=5)

    reversed_transition = lifecycle.reverse_transition(repo, applied["receipt_id"])
    assert reversed_transition["success"] is True
    assert (
        repo / ".agents" / "memory" / "episodic_memory.md"
    ).read_bytes() == episodic_before_transition
    assert (
        repo / ".agents" / "memory" / "archival_memory.md"
    ).read_bytes() == archival_before_transition


def test_t708_defect_a_working_set_proposal_tampered_fails_closed(repo_env):
    repo, _, native_binary = repo_env
    ws_prop = working_set.propose_memory_checkpoint(
        repo,
        {
            "kind": "discovery",
            "summary": "Original summary",
            "evidence": "ev",
            "confidence": "verified",
        },
        now=NOW,
    )
    tampered_prop = dict(ws_prop)
    tampered_prop["native_call"] = {
        "tool": "record_memory_checkpoint",
        "arguments": {
            **ws_prop["native_call"]["arguments"],
            "summary": "Tampered summary",
        },
    }
    with pytest.raises(
        working_set.WorkingSetError, match="proposal payload does not match proposal_id"
    ):
        working_set.apply_checkpoint_proposal(
            repo,
            tampered_prop,
            ws_prop["proposal_id"],
            reviewer="owner",
            binary_path=native_binary,
        )


def test_t708_defect_b_foreign_candidate_copy_refused(repo_env, tmp_path):
    repo_a, _, native_binary = repo_env
    repo_b = tmp_path / "repo_b"
    repo_b.mkdir()
    (repo_b / ".agents" / "memory").mkdir(parents=True)
    (repo_b / ".agents" / "working" / "conversation-insights").mkdir(parents=True)

    cand_path_a, cand_id_a = _make_candidate(
        repo_a, "cand-foreign", owner_reviewed=True
    )
    cand_path_b = (
        repo_b / ".agents" / "working" / "conversation-insights" / f"{cand_id_a}.json"
    )
    cand_path_b.write_text(cand_path_a.read_text(encoding="utf-8"), encoding="utf-8")

    with pytest.raises(
        insights.ConversationInsightError,
        match="Candidate identity or repository scope does not match",
    ):
        insights.promote_candidate(
            repo_b,
            cand_id_a,
            reviewer="owner",
            native_binary=native_binary,
        )


def test_t708_defect_b_source_drift_refused(repo_env):
    repo, _, native_binary = repo_env
    src_file = repo / "source_chat.jsonl"
    src_file.write_text(
        '{"event": "chat", "text": "initial content"}\n', encoding="utf-8"
    )

    cand_path, cand_id = _make_candidate(
        repo,
        "cand-drift",
        owner_reviewed=True,
        source_file=src_file,
    )

    src_file.write_text(
        '{"event": "chat", "text": "tampered content"}\n', encoding="utf-8"
    )

    with pytest.raises(
        insights.ConversationInsightError, match="Conversation source has changed"
    ):
        insights.promote_candidate(
            repo,
            cand_id,
            reviewer="owner",
            native_binary=native_binary,
        )


def test_t708_defect_c_lossless_representation_and_meaning_preservation(repo_env):
    repo, _, native_binary = repo_env

    prefix = "Hypothesis on speculative caching behavior: "
    body = (
        "under concurrent access patterns, pipeline stage transitions may "
        "experience subtle boundary reorderings " * 6
    )
    conditions = (
        "ONLY IF synchronous barrier coordination is bypassed EXCEPTION WHEN "
        "transaction isolation level is serializable."
    )
    full_hypothesis = (prefix + body)[: 693 - len(conditions)] + conditions
    assert len(full_hypothesis) == 693
    assert full_hypothesis.endswith("serializable.")

    items = [
        {
            "id": "insight-hypothesis",
            "scope": "repository",
            "type": "hypothesis",
            "summary": full_hypothesis,
            "details": "Observed in stress test runs.",
        },
        {
            "id": "insight-global",
            "scope": "system_workflow",
            "global_context_type": "workflow_preference",
            "type": "decision",
            "summary": "Shared machine operating preference.",
            "details": "Applies across workspaces.",
        },
        {
            "id": "insight-decision",
            "scope": "repository",
            "type": "decision",
            "summary": "Verified discrete algorithm configuration.",
            "details": "Bounded within 500 chars.",
        },
    ]

    cand_path, cand_id = _make_candidate(
        repo,
        "cand-lossless",
        items=items,
        owner_reviewed=True,
    )

    res = insights.promote_candidate(
        repo,
        cand_id,
        reviewer="owner",
        native_binary=native_binary,
        now=NOW,
    )
    assert res["success"] is False
    assert res["changed"] is True
    assert res["all_promoted"] is False
    assert res["promoted_insights"] == ["insight-decision"]
    assert len(res["pending_insights"]) == 2
    pending_ids = {p["id"] for p in res["pending_insights"]}
    assert pending_ids == {"insight-hypothesis", "insight-global"}

    updated = json.loads(cand_path.read_text(encoding="utf-8"))
    assert updated["status"] == "partially_promoted"
    assert updated["memory_boundary"]["partial_promotion"] is True

    episodic_text = (repo / ".agents" / "memory" / "episodic_memory.md").read_text(
        encoding="utf-8"
    )
    assert "Verified discrete algorithm configuration." in episodic_text
    assert "Hypothesis on speculative caching behavior" not in episodic_text


def test_t708_defect_d_duplicate_summary_with_changed_evidence(repo_env):
    repo, _, native_binary = repo_env
    items1 = [
        {
            "id": "ins-1",
            "scope": "repository",
            "type": "decision",
            "summary": "Unique decision summary for duplicate probe",
            "details": "Evidence detail version 1",
        }
    ]
    cand_path1, cand_id1 = _make_candidate(
        repo, "cand-dup1", items=items1, owner_reviewed=True
    )
    r1 = insights.promote_candidate(
        repo, cand_id1, reviewer="owner", native_binary=native_binary, now=NOW
    )
    assert r1["success"] is True
    assert "ins-1" in r1["promoted_insights"]

    items2 = [
        {
            "id": "ins-2",
            "scope": "repository",
            "type": "decision",
            "summary": "Unique decision summary for duplicate probe",
            "details": "DIFFERENT evidence detail version 2 with changed conditions",
        }
    ]
    cand_path2, cand_id2 = _make_candidate(
        repo, "cand-dup2", items=items2, owner_reviewed=True
    )
    r2 = insights.promote_candidate(
        repo, cand_id2, reviewer="owner", native_binary=native_binary, now=NOW
    )
    assert r2["all_promoted"] is False
    assert "ins-2" not in r2["promoted_insights"]
    assert any(
        "refused" in p.get("reason", "").lower()
        or "differ" in p.get("reason", "").lower()
        for p in r2["pending_insights"]
    )


def test_t708_defect_e_unicode_compact_sampler_serialization(repo_env, capsys):
    repo, _, native_binary = repo_env
    codex_root = repo / "codex-sessions"
    codex_root.mkdir(parents=True)
    session_file = codex_root / "2026/10/23/rollout-2026-10-23T12-00-00-unicode.jsonl"
    session_file.parent.mkdir(parents=True)
    unicode_summary = (
        "🔧 信頼性の高いコンテキストフローの検証: verified outcome for continuity 🚀 🎯"
    )
    session_records = [
        {
            "timestamp": "2026-10-23T12:00:00Z",
            "type": "session_meta",
            "payload": {"id": "unicode-session", "cwd": str(repo)},
        },
        {
            "timestamp": "2026-10-23T12:01:00Z",
            "type": "response_item",
            "payload": {
                "type": "message",
                "role": "user",
                "content": [
                    {
                        "text": (
                            "日本のテスト質問: query for continuity? "
                            "信頼性の高いコンテキストフローの検証 🚀 🎯"
                        )
                    }
                ],
            },
        },
        {
            "timestamp": "2026-10-23T12:02:00Z",
            "type": "response_item",
            "payload": {
                "type": "message",
                "role": "assistant",
                "content": [{"text": unicode_summary}],
            },
        },
    ]
    session_file.write_text(
        "\n".join(json.dumps(r, ensure_ascii=False) for r in session_records) + "\n",
        encoding="utf-8",
    )

    exit_code = insights.main(
        [
            "sample",
            "--repo-scope",
            str(repo),
            "--query",
            "continuity",
            "--compact",
            "--maximum-packet-bytes",
            "8192",
            "--codex-sessions-root",
            str(codex_root),
            "--antigravity-root",
            str(repo / "no-antigravity"),
        ]
    )
    assert exit_code == 0
    captured = capsys.readouterr()
    stdout_bytes = captured.out.encode("utf-8")
    packet = json.loads(captured.out)
    assert len(stdout_bytes) == packet["packet_bytes"]
    assert packet["packet_bytes"] <= 8192
    assert "\\u" not in captured.out
    assert "日本のテスト質問" in captured.out
    assert "信頼性の高いコンテキストフロー" in captured.out
