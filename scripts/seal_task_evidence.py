#!/usr/bin/env python3
"""Stage validated closure receipts backed by exact historical evidence bytes.

The bundle contains the candidate ledger and its exact preimage when migrating
linked receipts. The caller reviews and applies the candidate separately.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import tempfile
from collections.abc import Iterator, Sequence
from pathlib import Path, PurePosixPath
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts.task_close_check import (  # noqa: E402
    LEDGER_NAME,
    ReceiptError,
    find_task,
    sha256_bytes,
    validate_packet,
    validate_task_receipt,
)

RECOVERY = Path(".codex/recovery")


def _scoped_path(root: Path, value: Any) -> Path:
    if not isinstance(value, str) or any(char in value for char in "\\:\0"):
        raise ReceiptError(f"expected a repository-relative POSIX path: {value!r}")
    relative = PurePosixPath(value)
    if not relative.parts or relative.is_absolute() or ".." in relative.parts:
        raise ReceiptError(f"path must stay inside the repository: {value!r}")
    if relative.as_posix() != value:
        raise ReceiptError(f"path must be written in canonical POSIX form: {value!r}")
    candidate = root.joinpath(*relative.parts)
    if candidate.resolve() != candidate:
        raise ReceiptError(f"path must not contain a symbolic link: {value!r}")
    return candidate


def _json_snapshot(path: Path) -> tuple[bytes, dict[str, Any]]:
    if not path.is_file():
        raise ReceiptError(f"expected a regular JSON file: {path}")
    original = path.read_bytes()
    try:
        payload = json.loads(original.decode("utf-8"))
    except (UnicodeError, json.JSONDecodeError) as exc:
        raise ReceiptError(f"cannot read JSON {path}: {exc}") from exc
    if not isinstance(payload, dict):
        raise ReceiptError(f"expected a JSON object in {path}")
    return original, payload


def _json_bytes(value: dict[str, Any]) -> bytes:
    return (json.dumps(value, indent=2, ensure_ascii=False) + "\n").encode("utf-8")


def _references(packet: dict[str, Any]) -> Iterator[dict[str, Any]]:
    """Visit the evidence groups read by the closure validator."""
    checks = packet.get("checks")
    if not isinstance(checks, list):
        raise ReceiptError("checks must be a list")
    groups = [*checks, packet.get("review")]
    owner = packet.get("owner_acceptance")
    if isinstance(owner, dict) and owner.get("disposition") == "accepted":
        groups.append(owner)
    for group in groups:
        if not isinstance(group, dict) or not isinstance(group.get("evidence"), list):
            raise ReceiptError("checks and review must contain evidence lists")
        for reference in group["evidence"]:
            if not isinstance(reference, dict):
                raise ReceiptError(
                    "each evidence reference must contain a path and SHA-256"
                )
            yield reference


def _matching_evidence(
    root: Path, preimages: Sequence[Path], original: Any, digest: Any
) -> tuple[Path, bytes]:
    if not isinstance(digest, str) or re.fullmatch(r"[0-9a-f]{64}", digest) is None:
        raise ReceiptError(f"invalid lowercase SHA-256 for {original!r}")
    source = _scoped_path(root, original)
    for base in (root, *preimages):
        relative = base.relative_to(root) / source.relative_to(root)
        candidate = _scoped_path(root, relative.as_posix())
        if candidate.is_file():
            data = candidate.read_bytes()
            if sha256_bytes(data) == digest:
                return relative, data
    raise ReceiptError(f"no evidence bytes match {original!r} at SHA-256 {digest}")


def _write_staged(root: Path, relative: Path, data: bytes) -> None:
    path = root / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        with path.open("xb") as handle:
            handle.write(data)
    except FileExistsError:
        if path.read_bytes() != data:
            raise ReceiptError(f"staged file collision: {relative}") from None


def stage_bundle(
    root: Path,
    output: str,
    *,
    preimages: Sequence[str] = (),
    receipt: str | None = None,
) -> Path:
    """Validate and publish a private bundle without changing live ledger state."""
    root = root.resolve(strict=True)
    output_dir = _scoped_path(root, output)
    output_relative = output_dir.relative_to(root)
    if RECOVERY not in output_relative.parents or not output_dir.parent.is_dir():
        raise ReceiptError("output must name a new directory under .codex/recovery")
    if output_dir.exists():
        raise ReceiptError(f"output directory already exists: {output}")
    preimage_dirs = tuple(_scoped_path(root, path) for path in preimages)
    if any(not path.is_dir() for path in preimage_dirs):
        raise ReceiptError(
            "each preimage directory must already exist in the repository"
        )

    ledger_path = _scoped_path(root, LEDGER_NAME)
    ledger_bytes, ledger = _json_snapshot(ledger_path)
    inputs = {ledger_path: sha256_bytes(ledger_bytes)}
    sources = _closure_receipt_sources(ledger, receipt)

    bundle = output_relative / "bundle"
    manifest: dict[str, Any] = {
        "schema_version": 1,
        "source_ledger_sha256": inputs[ledger_path],
        "receipts": [],
    }
    # The temporary root mirrors the final repository-relative paths so the
    # unchanged validator checks the same receipt and object paths before publish.
    with tempfile.TemporaryDirectory(dir=output_dir.parent) as scratch:
        staged = Path(scratch)
        for linked_task, original_receipt in sources:
            manifest["receipts"].append(
                _stage_closure_receipt(
                    root,
                    staged,
                    bundle,
                    ledger,
                    linked_task,
                    original_receipt,
                    preimage_dirs,
                    inputs,
                )
            )

        if receipt is None:
            candidate = _json_bytes(ledger)
            _write_staged(staged, bundle / "ledger-preimage.json", ledger_bytes)
            _write_staged(staged, bundle / "candidate-ledger.json", candidate)
            manifest["candidate_ledger_sha256"] = sha256_bytes(candidate)
        _write_staged(staged, bundle / "manifest.json", _json_bytes(manifest))

        for path, digest in inputs.items():
            _scoped_path(root, path.relative_to(root).as_posix())
            if sha256_bytes(path.read_bytes()) != digest:
                raise ReceiptError(f"input changed while preparing bundle: {path}")
        _scoped_path(root, output)
        output_dir.mkdir(mode=0o700)
        (staged / bundle).rename(root / bundle)
    return root / bundle


def _closure_receipt_sources(ledger, receipt):
    if receipt is None:
        tasks = ledger.get("tasks")
        if not isinstance(tasks, list):
            raise ReceiptError("ledger tasks must be a list")
        sources = [
            (task, task["closure_receipt"])
            for task in tasks
            if isinstance(task, dict) and "closure_receipt" in task
        ]
        if not sources:
            raise ReceiptError("the ledger contains no linked closure receipts")
    else:
        sources = [(None, receipt)]
    return sources


def _stage_closure_receipt(
    root,
    staged,
    bundle,
    ledger,
    linked_task,
    original_receipt,
    preimage_dirs,
    inputs,
):
    objects = bundle / "objects" / "sha256"
    path = _scoped_path(root, original_receipt)
    packet_bytes, packet = _json_snapshot(path)
    original_digest = sha256_bytes(packet_bytes)
    inputs[path] = original_digest
    task = find_task(ledger, packet.get("task_id"))
    if linked_task is not None and task is not linked_task:
        raise ReceiptError(f"closure receipt names the wrong task: {original_receipt}")

    relocations = []
    for reference in _references(packet):
        original, digest = reference.get("path"), reference.get("sha256")
        source, data = _matching_evidence(root, preimage_dirs, original, digest)
        sealed = objects / digest / Path(original).name
        _write_staged(staged, sealed, data)
        reference["path"] = sealed.as_posix()
        relocation = {
            "original_path": original,
            "source_path": source.as_posix(),
            "sealed_path": reference["path"],
            "sha256": digest,
        }
        if relocation not in relocations:
            relocations.append(relocation)

    original_copy = bundle / "original-receipts" / f"{original_digest}.json"
    amended = bundle / "receipts" / f"{original_digest}.json"
    amended_bytes = _json_bytes(packet)
    _write_staged(staged, original_copy, packet_bytes)
    _write_staged(staged, amended, amended_bytes)
    if linked_task is None:
        validate_packet(packet, ledger, staged)
    else:
        task["closure_receipt"] = amended.as_posix()
        validate_task_receipt(task, ledger, staged)
    return {
        "task_id": task["id"],
        "closure_source_revision": packet["ledger_revision"],
        "original_receipt": original_receipt,
        "original_receipt_copy": original_copy.as_posix(),
        "original_receipt_sha256": original_digest,
        "sealed_receipt": amended.as_posix(),
        "sealed_receipt_sha256": sha256_bytes(amended_bytes),
        "evidence": relocations,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", required=True, help="new .codex/recovery directory")
    parser.add_argument(
        "--preimages", action="append", default=[], help="mirrored repository preimages"
    )
    parser.add_argument(
        "--receipt",
        help="seal one new receipt instead of migrating linked ledger receipts",
    )
    args = parser.parse_args(argv)
    try:
        bundle = stage_bundle(
            ROOT, args.output, preimages=args.preimages, receipt=args.receipt
        )
    except (OSError, ReceiptError, RuntimeError) as exc:
        parser.exit(1, f"Cannot stage closure evidence: {exc}\n")
    print(f"Verified closure evidence bundle: {bundle}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
