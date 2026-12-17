"""Reviewed native checkpoint outcomes, exact readback and interrupted adapters."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

import pytest

import working_set as checkpoint


def arguments(repo):
    return {
        "repo_scope": str(repo),
        "kind": "decision",
        "summary": "Preserve the working Python host.",
        "evidence": (
            "Owner review: use Rust only for a measured hot path; "
            "preserve other modules."
        ),
        "confidence": "uncertain",
        "next_step": "Measure before selecting a port.",
    }


def write_record(repo, args, **overrides):
    fields = {
        "Kind": args["kind"],
        "Summary": args["summary"],
        "Evidence": args["evidence"],
        "Confidence": args["confidence"],
        "Next-step": args.get("next_step", ""),
        "Temporal-status": "active",
        "Source": "mcp:record_memory_checkpoint",
    }
    fields.update(overrides)
    path = repo / ".agents/memory/episodic_memory.md"
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as stream:
        stream.write("\n### Episode 2026-10-23T12:00:00Z\n")
        stream.writelines(f"- {key}: {value}\n" for key, value in fields.items())


def native_saved(repo, args, **kwargs):
    write_record(repo, args)
    return {
        "success": True,
        "status": "saved",
        "native_ack": {
            "repo_scope": str(repo),
            "operation_success": True,
            "operation": "record_memory_checkpoint",
        },
    }


def execute(repo, args, *, validate_source=lambda: None):
    return checkpoint.execute_checkpoint_transaction(
        repo,
        args,
        proposal_id="reviewed-note-1",
        acknowledgement="reviewed-note-1",
        source={"kind": "owner_note", "source_sha256": "a" * 64},
        reviewer="owner",
        validate_source=validate_source,
    )


@pytest.mark.parametrize(
    "changed",
    [
        {"Confidence": "verified"},
        {"Next-step": "Port every module."},
        {"Evidence": "Use Rust unconditionally."},
        {"Temporal-status": "superseded"},
    ],
)
def test_same_summary_with_changed_conditions_is_not_equivalent(tmp_path, changed):
    args = arguments(tmp_path)
    write_record(tmp_path, args, **changed)
    assert not checkpoint.checkpoint_record_matches(tmp_path, args)


def test_fields_from_different_records_cannot_confirm_a_duplicate(tmp_path):
    args = arguments(tmp_path)
    write_record(tmp_path, args, Evidence="A different decision's evidence.")
    write_record(tmp_path, args, Summary="Another summary.")
    assert not checkpoint.checkpoint_record_matches(tmp_path, args)


@pytest.mark.parametrize(
    "field,value",
    [
        ("summary", "a" * 501),
        ("evidence", "é" * 151),
        ("next_step", "x" * 201),
        ("evidence", "keep this\nexcept that"),
    ],
)
def test_unrepresentable_fields_are_refused_before_journal(tmp_path, field, value):
    args = {**arguments(tmp_path), field: value}
    with pytest.raises(checkpoint.WorkingSetError):
        execute(tmp_path, args)
    assert not (tmp_path / ".agents").exists()


@pytest.mark.parametrize(
    "defect", ["error", "scope", "operation", "ack_missing", "unknown_content"]
)
def test_protocol_or_unknown_success_is_refused(monkeypatch, tmp_path, defect):
    args = arguments(tmp_path)
    write_record(tmp_path, args)
    ack = {
        "repo_scope": str(tmp_path),
        "operation_success": True,
        "operation": "record_memory_checkpoint",
    }
    if defect == "scope":
        ack["repo_scope"] = str(tmp_path / "foreign")
    if defect == "operation":
        ack["operation"] = "query_memory"
    if defect == "ack_missing":
        ack = {}
    content = (
        "Unknown optimistic response"
        if defect == "unknown_content"
        else "Repository checkpoint recorded at 2026-10-23T12:00:00Z; {}."
    )
    responses = [
        {"jsonrpc": "2.0", "id": 1, "result": {"capabilities": {}}},
        {
            "jsonrpc": "2.0",
            "id": 2,
            "result": {
                "isError": defect == "error",
                "_meta": {"live_settings": ack},
                "content": [{"type": "text", "text": content}],
            },
        },
    ]
    monkeypatch.setattr(
        checkpoint, "_resolve_native_binary", lambda _: Path("/native-test")
    )
    monkeypatch.setattr(
        checkpoint.subprocess,
        "run",
        lambda *a, **kw: subprocess.CompletedProcess(
            a, 0, "\n".join(json.dumps(r) for r in responses), ""
        ),
    )
    result = checkpoint.invoke_native_record_checkpoint(tmp_path, args)
    assert result["success"] is False
    assert result["status"] == "refused"
    assert result["raw_result"] == content


@pytest.mark.parametrize(
    "ack,recognized",
    [
        ("Checkpoint already exists; duplicate not written.", True),
        (
            "Checkpoint already exists; complete payload verified; "
            "duplicate not written.",
            True,
        ),
        ("Checkpoint already exists; duplicate not written. Error: failure", False),
        (
            "Checkpoint already exists; complete payload verified; "
            "duplicate not written. Error: failure",
            False,
        ),
    ],
)
@pytest.mark.parametrize("matching_record", [True, False])
def test_duplicate_acknowledgement_requires_complete_matching_record(
    monkeypatch, tmp_path, ack, recognized, matching_record
):
    args = arguments(tmp_path)
    changes = {} if matching_record else {"Confidence": "verified"}
    write_record(tmp_path, args, **changes)
    monkeypatch.setattr(
        checkpoint,
        "invoke_native_tool",
        lambda *_args, **_kwargs: {
            "success": True,
            "content": ack,
            "raw_result": ack,
        },
    )
    result = checkpoint.invoke_native_record_checkpoint(tmp_path, args)
    accepted = recognized and matching_record
    assert result["success"] is accepted
    assert result["durable_equivalence"] is accepted
    assert result["status"] == ("duplicate" if accepted else "refused")
    assert result["raw_result"] == ack


def test_real_native_saved_duplicate_and_changed_confidence(
    tmp_path, experimental_core_binary
):
    repo = tmp_path / "repo"
    repo.mkdir()
    home = tmp_path / "home"
    home.mkdir()
    memory = repo / ".agents/memory"
    memory.mkdir(parents=True)
    (memory / "episodic_memory.md").write_text("# Episodic memory\n")
    (memory / "archival_memory.md").write_text("# Archival memory\n")
    args = arguments(repo)

    def call(value):
        return checkpoint.invoke_native_record_checkpoint(
            repo, value, binary_path=experimental_core_binary, home=home
        )

    saved = call(args)
    assert saved["success"] and saved["status"] == "saved"
    assert saved["content"] == saved["raw_result"]
    before = (memory / "episodic_memory.md").read_bytes()
    duplicate = call(args)
    assert duplicate["success"] and duplicate["status"] == "duplicate"
    collision = call({**args, "confidence": "verified"})
    assert collision["success"] is False and collision["status"] == "refused"
    assert (memory / "episodic_memory.md").read_bytes() == before


def test_pending_native_save_is_reconciled_without_replay(monkeypatch, tmp_path):
    args = arguments(tmp_path)
    calls = []

    def writer(repo, value, **kwargs):
        calls.append(value)
        return native_saved(repo, value)

    monkeypatch.setattr(checkpoint, "invoke_native_record_checkpoint", writer)
    atomic = checkpoint._atomic_write
    interrupted = False

    def fail_final_receipt(path, data):
        nonlocal interrupted
        if json.loads(data).get("state") == "applied" and not interrupted:
            interrupted = True
            raise OSError("simulated interruption after durable native save")
        atomic(path, data)

    monkeypatch.setattr(checkpoint, "_atomic_write", fail_final_receipt)
    with pytest.raises(OSError, match="interruption"):
        execute(tmp_path, args)
    result = execute(tmp_path, args)
    assert result["success"] and result["recovered"]
    assert result["repository_memory_written"] is False
    assert result["confirmation"] == "durable_record_readback"
    assert len(calls) == 1
    assert execute(tmp_path, args)["receipt_id"] == result["receipt_id"]
    assert len(calls) == 1


def test_pending_before_save_can_retry_after_current_source_revalidation(
    monkeypatch, tmp_path
):
    args = arguments(tmp_path)
    count = 0

    def writer(repo, value, **kwargs):
        nonlocal count
        count += 1
        if count == 1:
            raise checkpoint.WorkingSetError("transport ended before save")
        return native_saved(repo, value)

    monkeypatch.setattr(checkpoint, "invoke_native_record_checkpoint", writer)
    with pytest.raises(checkpoint.WorkingSetError, match="transport ended"):
        execute(tmp_path, args)
    receipts = list((tmp_path / ".agents/working/receipts").glob("checkpoint-*.json"))
    assert (
        len(receipts) == 1 and json.loads(receipts[0].read_text())["state"] == "pending"
    )

    def stale():
        raise checkpoint.WorkingSetError("owner source changed")

    with pytest.raises(checkpoint.WorkingSetError, match="source changed"):
        execute(tmp_path, args, validate_source=stale)
    assert count == 1
    result = execute(tmp_path, args)
    assert result["status"] == "saved" and count == 2
    assert json.loads(receipts[0].read_text())["attempts"] == 2


def test_explicit_reconciliation_reports_readback_without_inventing_native_ack(
    monkeypatch, tmp_path
):
    args = arguments(tmp_path)

    def uncertain(repo, value, **kwargs):
        write_record(repo, value)
        raise checkpoint.WorkingSetError("native response lost after save")

    monkeypatch.setattr(checkpoint, "invoke_native_record_checkpoint", uncertain)
    with pytest.raises(checkpoint.WorkingSetError, match="response lost"):
        execute(tmp_path, args)
    path = next((tmp_path / ".agents/working/receipts").glob("checkpoint-*.json"))
    inspected = checkpoint.inspect_checkpoint_receipt(tmp_path, path.stem)
    assert inspected["reconciliation_available"]
    with pytest.raises(checkpoint.WorkingSetError, match="acknowledgement"):
        checkpoint.reconcile_checkpoint_receipt(tmp_path, path.stem, "wrong")
    result = checkpoint.reconcile_checkpoint_receipt(tmp_path, path.stem, path.stem)
    assert result["success"] and result["recovered"]
    assert result["native_acknowledgement"] == {}
    assert result["confirmation"] == "durable_record_readback"


def test_source_preflight_failure_does_not_create_receipts(tmp_path):
    def stale():
        raise checkpoint.WorkingSetError("source no longer matches approval")

    with pytest.raises(checkpoint.WorkingSetError, match="source no longer matches"):
        execute(tmp_path, arguments(tmp_path), validate_source=stale)
    assert not (tmp_path / ".agents").exists()


def test_working_set_approval_rejects_changed_source_metadata(monkeypatch, tmp_path):
    from tests.test_working_set import NOW, _request

    preview = checkpoint.preview_update(tmp_path, _request(), now=NOW)
    checkpoint.apply_preview(tmp_path, preview, preview["preview_id"])
    proposal = checkpoint.propose_memory_checkpoint(tmp_path, now=NOW)
    proposal["source"]["updated_at"] = "2026-10-23T00:00:00Z"
    monkeypatch.setattr(
        checkpoint,
        "invoke_native_record_checkpoint",
        lambda *a, **kw: pytest.fail("writer must not run"),
    )
    with pytest.raises(checkpoint.WorkingSetError, match="source does not match"):
        checkpoint.apply_checkpoint_proposal(
            tmp_path, proposal, proposal["proposal_id"], now=NOW
        )


@pytest.mark.parametrize(
    "ack", [{}, {"repo_scope": "foreign", "operation_success": True}]
)
def test_shared_transaction_cannot_accept_an_unbound_writer_ack(
    monkeypatch, tmp_path, ack
):
    args = arguments(tmp_path)

    def writer(repo, value, **kwargs):
        write_record(repo, value)
        return {"success": True, "status": "saved", "native_ack": ack}

    monkeypatch.setattr(checkpoint, "invoke_native_record_checkpoint", writer)
    with pytest.raises(checkpoint.WorkingSetError, match="refused"):
        execute(tmp_path, args)
    receipt = next((tmp_path / ".agents/working/receipts").glob("checkpoint-*.json"))
    assert json.loads(receipt.read_text())["state"] == "refused"
