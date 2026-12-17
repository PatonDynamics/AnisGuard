from __future__ import annotations

import json
from copy import deepcopy
from pathlib import Path

import pytest

from scripts import seal_task_evidence as seal
from scripts.task_close_check import (
    ReceiptError,
    make_template,
    sha256_bytes,
    validate_packet,
    validate_task_receipt,
)

OUTPUT = ".codex/recovery/seal"
LEDGER = "capability_ledger.json"
RECEIPT = "closure.json"
EVIDENCE = "tests/example.py"
PREIMAGES = ".codex/recovery/preimages"


def write(root: Path, name: str, content: bytes) -> Path:
    path = root / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(content)
    return path


def write_json(root: Path, name: str, content: dict) -> Path:
    return write(root, name, json.dumps(content, ensure_ascii=False).encode("utf-8"))


def read_json(path: Path) -> dict:
    return json.loads(path.read_bytes())


@pytest.fixture
def closure(tmp_path: Path) -> tuple[dict, dict]:
    ledger = {
        "ledger_revision": "before-close",
        "completion_programme": {
            "progress_tracking": {"outcomes": [{"task_id": "T707", "accepted": True}]}
        },
        "tasks": [{"id": "T707", "acceptance": "Verify this. Review it."}],
    }
    historical = b"evidence at closure\n"
    write(tmp_path, EVIDENCE, historical)
    write(tmp_path, "review.txt", b"independent review\n")
    write(tmp_path, "owner.txt", b"owner accepted\n")
    (tmp_path / ".codex/recovery").mkdir(parents=True)

    def evidence(name: str) -> dict:
        return {"path": name, "sha256": sha256_bytes((tmp_path / name).read_bytes())}

    packet = make_template(ledger, "T707")
    for item in packet["checklist"]:
        item["status"] = "complete"
    packet.update(
        {
            "changed_paths": [EVIDENCE],
            "observed_behavior": "Observed behavior in the original environment.",
            "checks": [
                {
                    "name": "observed check",
                    "result": "passed",
                    "evidence": [evidence(EVIDENCE)],
                }
            ],
            "review": {
                "disposition": "approved",
                "reviewer": "independent reviewer",
                "evidence": [evidence("review.txt"), evidence(EVIDENCE)],
            },
            "owner_acceptance": {
                "disposition": "accepted",
                "reason": "The owner accepted the demonstrated outcome.",
                "evidence": [evidence("owner.txt")],
            },
            "remaining_acceptance": [],
            "amendment": {"historical_note": "Preserve the exact prior decision."},
        }
    )
    ledger["ledger_revision"] = "after-close"
    ledger["tasks"][0].update(
        state="done", closure_receipt=RECEIPT, closure_source_revision="before-close"
    )
    write_json(tmp_path, LEDGER, ledger)
    write_json(tmp_path, RECEIPT, packet)
    return ledger, packet


def test_relocates_exact_bytes_and_preserves_acceptance(
    tmp_path: Path, closure
) -> None:
    ledger, packet = closure
    original_receipt = (tmp_path / RECEIPT).read_bytes()
    original_ledger = (tmp_path / LEDGER).read_bytes()
    preimage = write(
        tmp_path, f"{PREIMAGES}/{EVIDENCE}", (tmp_path / EVIDENCE).read_bytes()
    )
    write(tmp_path, EVIDENCE, b"new implementation\n")
    with pytest.raises(ReceiptError, match="SHA-256 changed"):
        validate_task_receipt(ledger["tasks"][0], ledger, tmp_path)

    bundle = seal.stage_bundle(tmp_path, OUTPUT, preimages=[PREIMAGES])

    candidate = read_json(bundle / "candidate-ledger.json")
    manifest = read_json(bundle / "manifest.json")
    item = manifest["receipts"][0]
    sealed = read_json(tmp_path / item["sealed_receipt"])
    expected_ledger = deepcopy(ledger)
    expected_ledger["tasks"][0]["closure_receipt"] = item["sealed_receipt"]
    assert candidate == expected_ledger
    assert item["closure_source_revision"] == "before-close"
    assert manifest["source_ledger_sha256"] == sha256_bytes(original_ledger)
    assert manifest["candidate_ledger_sha256"] == sha256_bytes(
        (bundle / "candidate-ledger.json").read_bytes()
    )
    assert item["original_receipt_sha256"] == sha256_bytes(original_receipt)
    assert (tmp_path / item["original_receipt_copy"]).read_bytes() == original_receipt
    assert (tmp_path / RECEIPT).read_bytes() == original_receipt
    assert (bundle / "ledger-preimage.json").read_bytes() == original_ledger
    assert (tmp_path / LEDGER).read_bytes() == original_ledger
    assert (tmp_path / EVIDENCE).read_bytes() == b"new implementation\n"
    by_sealed_path = {entry["sealed_path"]: entry for entry in item["evidence"]}
    references = list(seal._references(sealed))
    assert len(references) == 4
    assert len(by_sealed_path) == 3
    for reference in references:
        mapping = by_sealed_path[reference["path"]]
        sealed_file = tmp_path / reference["path"]
        assert sha256_bytes(sealed_file.read_bytes()) == reference["sha256"]
        assert sealed_file.parent.name == reference["sha256"]
        assert mapping["sha256"] == reference["sha256"]
        if mapping["original_path"] == EVIDENCE:
            assert tmp_path / mapping["source_path"] == preimage
        reference["path"] = mapping["original_path"]
    assert sealed == packet

    preimage.unlink()
    write(tmp_path, EVIDENCE, b"another source edit\n")
    validate_task_receipt(candidate["tasks"][0], candidate, tmp_path)
    sealed_file = tmp_path / item["evidence"][0]["sealed_path"]
    sealed_file.write_bytes(b"tampered snapshot\n")
    with pytest.raises(ReceiptError, match="SHA-256 changed"):
        validate_task_receipt(candidate["tasks"][0], candidate, tmp_path)


def test_seals_new_receipt_for_standard_preflight(tmp_path: Path, closure) -> None:
    ledger, packet = closure
    ledger["ledger_revision"] = packet["ledger_revision"]
    ledger["tasks"][0] = {"id": "T707", "acceptance": packet["acceptance_text"]}
    live = write_json(tmp_path, LEDGER, ledger)
    before = live.read_bytes()

    bundle = seal.stage_bundle(tmp_path, OUTPUT, receipt=RECEIPT)

    manifest = read_json(bundle / "manifest.json")
    sealed = tmp_path / manifest["receipts"][0]["sealed_receipt"]
    write(tmp_path, EVIDENCE, b"changed since receipt preparation\n")
    validate_packet(read_json(sealed), ledger, tmp_path)
    assert live.read_bytes() == before
    assert not (bundle / "candidate-ledger.json").exists()


@pytest.mark.parametrize("candidate", [None, b"wrong historical bytes"])
def test_refuses_missing_exact_evidence(
    tmp_path: Path, closure, candidate: bytes | None
):
    (tmp_path / EVIDENCE).unlink()
    if candidate is not None:
        write(tmp_path, f"{PREIMAGES}/{EVIDENCE}", candidate)
    preimages = [PREIMAGES] if candidate is not None else []
    with pytest.raises(ReceiptError, match="no evidence bytes match"):
        seal.stage_bundle(tmp_path, OUTPUT, preimages=preimages)
    assert not (tmp_path / OUTPUT).exists()


@pytest.mark.parametrize(
    ("field", "value", "message"),
    [
        ("ledger_revision", "wrong-closure-revision", "stale ledger_revision"),
        (
            "acceptance_text",
            "new acceptance text",
            "acceptance_text does not exactly match",
        ),
        ("remaining_acceptance", ["still awaiting review"], "must be empty"),
    ],
)
def test_refuses_to_stage_invalid_closure(
    tmp_path: Path, closure, field: str, value, message: str
) -> None:
    _, packet = closure
    packet[field] = value
    write_json(tmp_path, RECEIPT, packet)
    with pytest.raises(ReceiptError, match=message):
        seal.stage_bundle(tmp_path, OUTPUT)
    assert not (tmp_path / OUTPUT).exists()


def test_refuses_evidence_path_escape(tmp_path: Path, closure) -> None:
    _, packet = closure
    packet["checks"][0]["evidence"][0]["path"] = "../outside.py"
    write_json(tmp_path, RECEIPT, packet)
    with pytest.raises(ReceiptError, match="stay inside the repository"):
        seal.stage_bundle(tmp_path, OUTPUT)
    assert not (tmp_path / OUTPUT).exists()


def test_refuses_evidence_symlinks(tmp_path: Path, closure) -> None:
    path = tmp_path / EVIDENCE
    mirror = write(tmp_path, f"{PREIMAGES}/{EVIDENCE}", path.read_bytes())
    path.unlink()
    try:
        path.symlink_to(mirror)
    except (OSError, NotImplementedError):
        pytest.skip("filesystem does not support symlinks")
    with pytest.raises(ReceiptError, match="symbolic link"):
        seal.stage_bundle(tmp_path, OUTPUT, preimages=[PREIMAGES])
    assert not (tmp_path / OUTPUT).exists()


def test_refuses_to_overwrite_bundle(tmp_path: Path, closure) -> None:
    bundle = seal.stage_bundle(tmp_path, OUTPUT)
    manifest = (bundle / "manifest.json").read_bytes()
    with pytest.raises(ReceiptError, match="already exists"):
        seal.stage_bundle(tmp_path, OUTPUT)
    assert (bundle / "manifest.json").read_bytes() == manifest


def test_refuses_ledger_drift_during_staging(
    tmp_path: Path, closure, monkeypatch
) -> None:
    write_staged = seal._write_staged

    def mutate_ledger(root: Path, path: Path, data: bytes) -> None:
        write_staged(root, path, data)
        if path.name == "manifest.json":
            write(tmp_path, LEDGER, b"changed during staging")

    monkeypatch.setattr(seal, "_write_staged", mutate_ledger)
    with pytest.raises(ReceiptError, match="input changed while preparing bundle"):
        seal.stage_bundle(tmp_path, OUTPUT)
    assert (tmp_path / LEDGER).read_bytes() == b"changed during staging"
    assert not (tmp_path / OUTPUT).exists()
