from __future__ import annotations

import hashlib
import importlib.util
import json
from pathlib import Path

import pytest

_SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "task_close_check.py"
_SPEC = importlib.util.spec_from_file_location("task_close_check", _SCRIPT)
assert _SPEC is not None and _SPEC.loader is not None
_MODULE = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(_MODULE)
ReceiptError = _MODULE.ReceiptError
make_template = _MODULE.make_template
validate_packet = _MODULE.validate_packet
validate_task_receipt = _MODULE.validate_task_receipt
propose_task_close_checkpoint = _MODULE.propose_task_close_checkpoint
apply_task_close_checkpoint = _MODULE.apply_task_close_checkpoint


def sample_ledger() -> dict:
    return {
        "ledger_revision": "rev-4",
        "completion_programme": {
            "progress_tracking": {"outcomes": [{"task_id": "T707", "accepted": False}]}
        },
        "tasks": [
            {"id": "T001", "acceptance": "First criterion. Second criterion."},
            {"id": "T707", "acceptance": "Owner-facing criterion."},
        ],
    }


def evidence_ref(root, name: str = "evidence.txt") -> dict:
    path = root / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(f"evidence for {name}\n", encoding="utf-8")
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    return {"path": name, "sha256": digest}


def ready_packet(root, task_id: str = "T001") -> dict:
    ledger = sample_ledger()
    packet = make_template(ledger, task_id)
    for item in packet["checklist"]:
        item["status"] = "complete"
    packet["changed_paths"] = ["src/example.py"]
    packet["observed_behavior"] = (
        "The documented behavior was observed in the target path."
    )
    packet["checks"] = [
        {"name": "focused check", "result": "passed", "evidence": [evidence_ref(root)]}
    ]
    packet["review"] = {
        "disposition": "approved",
        "reviewer": "Independent reviewer",
        "evidence": [evidence_ref(root, "review.txt")],
    }
    packet["owner_acceptance"] = {
        "disposition": "not_required",
        "reason": "This task is not one of the fixed owner outcomes.",
        "evidence": [],
    }
    packet["remaining_acceptance"] = []
    return packet


def test_template_checklist_reconstructs_exact_acceptance_text():
    packet = make_template(sample_ledger(), "T001")

    assert (
        "".join(item["text"] for item in packet["checklist"])
        == packet["acceptance_text"]
    )
    assert [item["id"] for item in packet["checklist"]] == ["A001", "A002"]
    assert all(item["status"] == "open" for item in packet["checklist"])


def test_complete_packet_passes_as_preflight(tmp_path):
    validate_packet(ready_packet(tmp_path), sample_ledger(), tmp_path)


@pytest.mark.parametrize(
    ("change", "message"),
    [
        (
            lambda packet: packet.update(ledger_revision="older"),
            "stale ledger_revision",
        ),
        (
            lambda packet: packet.update(acceptance_sha256="0" * 64),
            "stale acceptance_sha256",
        ),
    ],
)
def test_stale_ledger_binding_fails_closed(tmp_path, change, message):
    packet = ready_packet(tmp_path)
    change(packet)

    with pytest.raises(ReceiptError, match=message):
        validate_packet(packet, sample_ledger(), tmp_path)


def test_changed_current_acceptance_fails_closed(tmp_path):
    packet = ready_packet(tmp_path)
    ledger = sample_ledger()
    ledger["tasks"][0]["acceptance"] += " New criterion."

    with pytest.raises(ReceiptError, match="stale acceptance_sha256"):
        validate_packet(packet, ledger, tmp_path)


def test_open_acceptance_item_fails_closed(tmp_path):
    packet = ready_packet(tmp_path)
    packet["checklist"][0]["status"] = "open"

    with pytest.raises(ReceiptError, match="still open"):
        validate_packet(packet, sample_ledger(), tmp_path)


def test_changed_evidence_hash_fails_closed(tmp_path):
    packet = ready_packet(tmp_path)
    (tmp_path / "evidence.txt").write_text("replacement evidence\n", encoding="utf-8")

    with pytest.raises(ReceiptError, match="SHA-256 changed"):
        validate_packet(packet, sample_ledger(), tmp_path)


def test_missing_evidence_fails_closed(tmp_path):
    packet = ready_packet(tmp_path)
    packet["checks"][0]["evidence"] = [{"path": "missing.txt", "sha256": "0" * 64}]

    with pytest.raises(ReceiptError, match="missing or outside"):
        validate_packet(packet, sample_ledger(), tmp_path)


def test_out_of_repository_evidence_fails_closed(tmp_path):
    packet = ready_packet(tmp_path)
    packet["checks"][0]["evidence"] = [{"path": "../outside.txt", "sha256": "0" * 64}]

    with pytest.raises(ReceiptError, match="stay inside the repository"):
        validate_packet(packet, sample_ledger(), tmp_path)


@pytest.mark.parametrize(
    "remaining", [["Owner-window acceptance remains."], [""], [" "]]
)
def test_remaining_acceptance_fails_closed(tmp_path, remaining):
    packet = ready_packet(tmp_path)
    packet["remaining_acceptance"] = remaining

    with pytest.raises(ReceiptError, match="must be empty"):
        validate_packet(packet, sample_ledger(), tmp_path)


def test_owner_outcome_requires_owner_acceptance_evidence(tmp_path):
    packet = ready_packet(tmp_path, "T707")
    packet["owner_acceptance"] = {
        "disposition": "not_required",
        "reason": "Temporarily waived.",
        "evidence": [],
    }

    with pytest.raises(ReceiptError, match="owner acceptance evidence is required"):
        validate_packet(packet, sample_ledger(), tmp_path)


def test_owner_outcome_can_pass_with_current_acceptance_evidence(tmp_path):
    ledger = sample_ledger()
    ledger["completion_programme"]["progress_tracking"]["outcomes"][0]["accepted"] = (
        True
    )
    packet = ready_packet(tmp_path, "T707")
    packet["owner_acceptance"] = {
        "disposition": "accepted",
        "reason": "Owner accepted the outcome.",
        "evidence": [evidence_ref(tmp_path, "owner-acceptance.txt")],
    }

    validate_packet(packet, ledger, tmp_path)


def test_owner_outcome_still_open_cannot_be_bypassed_by_receipt_claim(tmp_path):
    packet = ready_packet(tmp_path, "T707")
    packet["owner_acceptance"] = {
        "disposition": "accepted",
        "reason": "The receipt claims acceptance.",
        "evidence": [evidence_ref(tmp_path, "owner-acceptance.txt")],
    }

    with pytest.raises(ReceiptError, match="canonical owner outcome.*still open"):
        validate_packet(packet, sample_ledger(), tmp_path)


def test_preclose_receipt_remains_valid_after_ledger_revision_advances(tmp_path):
    packet = ready_packet(tmp_path)
    final_ledger = sample_ledger()
    final_ledger["ledger_revision"] = "rev-5"
    task = final_ledger["tasks"][0]
    task.update(
        state="done",
        closure_source_revision="rev-4",
        closure_receipt="receipts/T001.json",
    )
    receipt = tmp_path / task["closure_receipt"]
    receipt.parent.mkdir(parents=True)
    receipt.write_text(json.dumps(packet), encoding="utf-8")

    validate_task_receipt(task, final_ledger, tmp_path)


def test_closed_task_receipt_requires_a_distinct_source_revision(tmp_path):
    ledger = sample_ledger()
    task = ledger["tasks"][0]
    task.update(state="done", closure_source_revision="rev-4", closure_receipt="r.json")
    receipt = tmp_path / "r.json"
    receipt.write_text(json.dumps(ready_packet(tmp_path)), encoding="utf-8")

    with pytest.raises(ReceiptError, match="must precede the ledger revision"):
        validate_task_receipt(task, ledger, tmp_path)


def test_propose_task_close_checkpoint_creates_bounded_proposal(tmp_path):
    ledger_path = tmp_path / "capability_ledger.json"
    ledger_path.write_text(json.dumps(sample_ledger()), encoding="utf-8")
    packet = ready_packet(tmp_path)
    packet_path = tmp_path / "packet.json"
    packet_path.write_text(json.dumps(packet), encoding="utf-8")

    proposal = propose_task_close_checkpoint(tmp_path, packet_path)

    assert proposal["success"] is True
    assert proposal["action"] == "propose_checkpoint"
    assert proposal["proposal_id"].startswith("checkpoint-proposal-")
    assert proposal["repo_scope"] == str(tmp_path.resolve())
    assert proposal["source"]["kind"] == "task_closure_outcome"
    assert proposal["source"]["task_id"] == "T001"
    assert proposal["source"]["packet_path"] == str(packet_path.resolve())
    assert proposal["boundaries"]["owner_review_required"] is True
    assert proposal["boundaries"]["repository_memory_written"] is False
    assert proposal["native_call"]["tool"] == "record_memory_checkpoint"
    args = proposal["native_call"]["arguments"]
    assert args["repo_scope"] == str(tmp_path.resolve())
    assert args["kind"] == "decision"
    assert "T001 completed" in args["summary"]
    assert args["confidence"] == "verified"


def test_task_close_hashes_the_same_packet_and_ledger_bytes_it_validates(
    monkeypatch, tmp_path
):
    packet_path = tmp_path / "packet.json"
    ledger_path = tmp_path / "capability_ledger.json"
    packet_path.write_text(json.dumps(ready_packet(tmp_path)), encoding="utf-8")
    ledger_path.write_text(json.dumps(sample_ledger()), encoding="utf-8")
    source_paths = {packet_path, ledger_path}
    original_read_bytes = Path.read_bytes
    original_read_text = Path.read_text
    reads = []

    def first_read(path):
        if path in source_paths:
            assert path not in reads, f"read source twice in one validation: {path}"
            reads.append(path)
        return original_read_bytes(path)

    def no_second_reader(path, *args, **kwargs):
        assert path not in source_paths, f"parsed {path} through a separate read"
        return original_read_text(path, *args, **kwargs)

    monkeypatch.setattr(Path, "read_bytes", first_read)
    monkeypatch.setattr(Path, "read_text", no_second_reader)
    proposal = propose_task_close_checkpoint(tmp_path, packet_path)
    assert reads == [packet_path, ledger_path]
    reads.clear()
    _MODULE._verify_task_close_source(tmp_path, proposal["source"])
    assert reads == [packet_path, ledger_path]


def test_propose_task_close_checkpoint_validates_kind_and_confidence(tmp_path):
    ledger_path = tmp_path / "capability_ledger.json"
    ledger_path.write_text(json.dumps(sample_ledger()), encoding="utf-8")
    packet_path = tmp_path / "packet.json"
    packet_path.write_text(json.dumps(ready_packet(tmp_path)), encoding="utf-8")

    with pytest.raises(ReceiptError, match="checkpoint kind must be one of"):
        propose_task_close_checkpoint(tmp_path, packet_path, kind="unsupported")

    with pytest.raises(ReceiptError, match="checkpoint confidence must be one of"):
        propose_task_close_checkpoint(tmp_path, packet_path, confidence="unsupported")


def test_apply_task_close_checkpoint_verifies_source_and_invokes_writer(
    monkeypatch, tmp_path
):
    ledger_path = tmp_path / "capability_ledger.json"
    ledger_path.write_text(json.dumps(sample_ledger()), encoding="utf-8")
    packet = ready_packet(tmp_path)
    packet_path = tmp_path / "packet.json"
    packet_path.write_text(json.dumps(packet), encoding="utf-8")

    proposal = propose_task_close_checkpoint(tmp_path, packet_path)
    called = []

    import working_set

    def native_write(repo, args, binary_path=None):
        called.append((repo, args, binary_path))
        memory = repo / ".agents" / "memory" / "episodic_memory.md"
        memory.parent.mkdir(parents=True, exist_ok=True)
        fields = {
            "Kind": args["kind"],
            "Summary": args["summary"],
            "Evidence": args["evidence"],
            "Confidence": args["confidence"],
            "Next-step": args.get("next_step", ""),
            "Temporal-status": "active",
            "Source": "mcp:record_memory_checkpoint",
        }
        memory.write_text(
            "### Episode 2026-10-23T12:00:00Z\n"
            + "".join(f"- {key}: {value}\n" for key, value in fields.items()),
            encoding="utf-8",
        )
        return {
            "success": True,
            "status": "saved",
            "native_ack": {
                "operation_success": True,
                "repo_scope": str(repo),
                "operation": "record_memory_checkpoint",
            },
        }

    monkeypatch.setattr(working_set, "invoke_native_record_checkpoint", native_write)

    res = apply_task_close_checkpoint(
        tmp_path, proposal, proposal["proposal_id"], reviewer="test-owner"
    )
    assert res["success"] is True
    assert res["repository_memory_written"] is True
    assert len(called) == 1
    assert called[0][0] == tmp_path.resolve()

    # Changing summary with old ack must fail closed
    tampered_proposal = json.loads(json.dumps(proposal))
    tampered_proposal["native_call"]["arguments"]["summary"] = (
        "Tampered summary without new ack"
    )
    with pytest.raises(
        ReceiptError, match="proposal payload does not match proposal_id"
    ):
        apply_task_close_checkpoint(
            tmp_path, tampered_proposal, proposal["proposal_id"], reviewer="test-owner"
        )


@pytest.mark.parametrize("change", ["ledger", "evidence", "source_identity"])
def test_task_close_checkpoint_revalidates_approval_source_before_journal(
    monkeypatch, tmp_path, change
):
    import working_set

    ledger = sample_ledger()
    (tmp_path / "capability_ledger.json").write_text(json.dumps(ledger))
    packet_path = tmp_path / "packet.json"
    packet_path.write_text(json.dumps(ready_packet(tmp_path)))
    proposal = propose_task_close_checkpoint(tmp_path, packet_path)
    if change == "ledger":
        ledger["unrelated_state"] = "changed after review"
        (tmp_path / "capability_ledger.json").write_text(json.dumps(ledger))
    elif change == "evidence":
        (tmp_path / "evidence.txt").write_text("Changed source evidence after review")
    else:
        proposal["source"]["task_id"] = "T707"
        proposal["proposal_id"] = (
            "checkpoint-proposal-"
            + hashlib.sha256(
                working_set._canonical_json(
                    {
                        "source": proposal["source"],
                        "arguments": proposal["native_call"]["arguments"],
                    }
                )
            ).hexdigest()[:20]
        )
    monkeypatch.setattr(
        working_set,
        "invoke_native_record_checkpoint",
        lambda *a, **kw: pytest.fail("writer must not run"),
    )
    with pytest.raises(ReceiptError):
        apply_task_close_checkpoint(tmp_path, proposal, proposal["proposal_id"])
    assert not (tmp_path / ".agents/working/receipts").exists()


@pytest.mark.parametrize(
    "field,value", [("summary", "x" * 501), ("next_step", "x" * 201)]
)
def test_task_close_checkpoint_never_slices_reviewed_meaning(tmp_path, field, value):
    (tmp_path / "capability_ledger.json").write_text(json.dumps(sample_ledger()))
    packet_path = tmp_path / "packet.json"
    packet_path.write_text(json.dumps(ready_packet(tmp_path)))
    with pytest.raises(ReceiptError, match="capacity"):
        propose_task_close_checkpoint(tmp_path, packet_path, **{field: value})
