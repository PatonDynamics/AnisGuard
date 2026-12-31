#!/usr/bin/env python3
"""Build and check evidence-bound task-closure packets.

This CLI checks packet completeness and evidence identity, not semantic truth.
READY_FOR_LEDGER_CLOSE is a preflight result only: it never edits the ledger,
marks a task done, or changes the owner score. Receipt contents are data; this
program never executes commands from a receipt.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from pathlib import Path, PurePosixPath, PureWindowsPath
from typing import Any

SCHEMA_VERSION = 1
LEDGER_NAME = "capability_ledger.json"
TASK_CLOSURE_BASELINE_SHA256 = (
    "07c3249178fe84108954d4e87fdf22008da28326867a18565a0cff616a970072"
)


class ReceiptError(ValueError):
    """Raised when the packet is incomplete, stale, or unbound to evidence."""


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def acceptance_sha256(text: str) -> str:
    return sha256_bytes(text.encode("utf-8"))


def _read_json_snapshot(path: Path) -> tuple[bytes, dict[str, Any]]:
    try:
        raw = path.read_bytes()
        value = json.loads(raw.decode("utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise ReceiptError(f"cannot read JSON {path}: {exc}") from exc
    if not isinstance(value, dict):
        raise ReceiptError(f"expected a JSON object in {path}")
    return raw, value


def load_json(path: Path) -> dict[str, Any]:
    return _read_json_snapshot(path)[1]


def find_task(ledger: dict[str, Any], task_id: str) -> dict[str, Any]:
    tasks = ledger.get("tasks")
    if not isinstance(tasks, list):
        raise ReceiptError("ledger tasks must be a list")
    matches = [
        task for task in tasks if isinstance(task, dict) and task.get("id") == task_id
    ]
    if len(matches) != 1:
        raise ReceiptError(
            f"expected exactly one ledger task {task_id}; found {len(matches)}"
        )
    task = matches[0]
    if not isinstance(task.get("acceptance"), str) or not task["acceptance"].strip():
        raise ReceiptError(f"task {task_id} has no acceptance text")
    return task


def current_ledger_revision(ledger: dict[str, Any]) -> str | int:
    revision = ledger.get("ledger_revision")
    invalid_type = isinstance(revision, bool) or not isinstance(revision, (str, int))
    blank_string = isinstance(revision, str) and not revision.strip()
    if invalid_type or blank_string:
        raise ReceiptError(
            "ledger ledger_revision must be a non-empty string or integer"
        )
    return revision


def acceptance_chunks(text: str) -> list[str]:
    """Split on sentence-ending punctuation while preserving every source byte.

    Whitespace after a sentence stays with that sentence. Concatenating the
    returned chunks reproduces the exact acceptance string used for its hash.
    """
    chunks: list[str] = []
    start = 0
    for match in re.finditer(r"[.!?]+(?=\s|$)", text):
        end = match.end()
        if end == len(text):
            chunks.append(text[start:end])
            start = end
        else:
            whitespace = re.match(r"\s+", text[end:])
            if whitespace:
                end += whitespace.end()
                chunks.append(text[start:end])
                start = end
    if start < len(text):
        chunks.append(text[start:])
    if not chunks and text:
        chunks.append(text)
    return chunks


def checklist_for(acceptance: str) -> list[dict[str, Any]]:
    return [
        {"id": f"A{index:03d}", "text": chunk, "status": "open"}
        for index, chunk in enumerate(acceptance_chunks(acceptance), start=1)
    ]


def make_template(ledger: dict[str, Any], task_id: str) -> dict[str, Any]:
    task = find_task(ledger, task_id)
    acceptance = task["acceptance"]
    return {
        "schema_version": SCHEMA_VERSION,
        "task_id": task_id,
        "ledger_revision": current_ledger_revision(ledger),
        "acceptance_sha256": acceptance_sha256(acceptance),
        "acceptance_text": acceptance,
        "checklist": checklist_for(acceptance),
        "changed_paths": [],
        "observed_behavior": "",
        "checks": [],
        "review": {"disposition": "pending", "reviewer": "", "evidence": []},
        "owner_acceptance": {"disposition": "pending", "reason": "", "evidence": []},
        "remaining_acceptance": ["Not assessed"],
    }


def _nonempty_text(value: Any, label: str) -> None:
    if not isinstance(value, str) or not value.strip():
        raise ReceiptError(f"{label} must be non-empty text")


def _safe_repo_path(root: Path, raw_path: Any, label: str) -> Path:
    if not isinstance(raw_path, str) or not raw_path.strip():
        raise ReceiptError(f"{label} path must be non-empty text")
    if "\\" in raw_path or PureWindowsPath(raw_path).is_absolute():
        raise ReceiptError(
            f"{label} path must be repo-relative POSIX text: {raw_path!r}"
        )
    relative = PurePosixPath(raw_path)
    if relative.is_absolute() or any(
        part in ("", ".", "..") for part in relative.parts
    ):
        raise ReceiptError(
            f"{label} path must stay inside the repository: {raw_path!r}"
        )
    candidate = root / Path(*relative.parts)
    try:
        resolved = candidate.resolve(strict=True)
        resolved.relative_to(root.resolve())
    except (OSError, ValueError) as exc:
        raise ReceiptError(
            f"{label} evidence is missing or outside the repository: {raw_path}"
        ) from exc
    if not resolved.is_file():
        raise ReceiptError(f"{label} evidence is not a regular file: {raw_path}")
    return resolved


def _validate_evidence(root: Path, evidence: Any, label: str) -> None:
    if not isinstance(evidence, list) or not evidence:
        raise ReceiptError(f"{label} must include at least one evidence reference")
    for index, reference in enumerate(evidence, start=1):
        name = f"{label}[{index}]"
        if not isinstance(reference, dict):
            raise ReceiptError(f"{name} must be an object with path and sha256")
        path = _safe_repo_path(root, reference.get("path"), name)
        expected = reference.get("sha256")
        if not isinstance(expected, str) or not re.fullmatch(r"[0-9a-f]{64}", expected):
            raise ReceiptError(f"{name}.sha256 must be a lowercase SHA-256 hex digest")
        try:
            actual = sha256_bytes(path.read_bytes())
        except OSError as exc:
            raise ReceiptError(f"{name} evidence cannot be read: {path}") from exc
        if actual != expected:
            raise ReceiptError(
                f"{name} SHA-256 changed: expected {expected}, found {actual}"
            )


def owner_outcomes_by_id(ledger: dict[str, Any]) -> dict[str, dict[str, Any]]:
    programme = ledger.get("completion_programme")
    tracking = (
        programme.get("progress_tracking") if isinstance(programme, dict) else None
    )
    outcomes = tracking.get("outcomes") if isinstance(tracking, dict) else None
    if not isinstance(outcomes, list):
        raise ReceiptError(
            "ledger completion_programme.progress_tracking.outcomes must be a list"
        )
    ids = [item.get("task_id") for item in outcomes if isinstance(item, dict)]
    if any(not isinstance(task_id, str) or not task_id for task_id in ids) or len(
        ids
    ) != len(outcomes):
        raise ReceiptError("progress outcome task IDs must be non-empty strings")
    if len(set(ids)) != len(ids):
        raise ReceiptError("progress outcome task IDs must be unique")
    return {item["task_id"]: item for item in outcomes}


def task_closure_baseline_sha256(
    baseline_revision: str, baseline_ids: list[str], baseline_hashes: dict[str, Any]
) -> str:
    """Hash the immutable pre-gate baseline manifest in a stable order."""
    ordered_ids = sorted(baseline_ids)
    payload = {
        "baseline_revision": baseline_revision,
        "baseline_completed_task_ids": ordered_ids,
        "baseline_acceptance_sha256_by_task": {
            task_id: baseline_hashes[task_id] for task_id in ordered_ids
        },
    }
    canonical = json.dumps(
        payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")
    ).encode("utf-8")
    return sha256_bytes(canonical)


def _validate_completed_checklist(checklist: Any, acceptance: str) -> None:
    expected_checklist = checklist_for(acceptance)
    if not isinstance(checklist, list) or len(checklist) != len(expected_checklist):
        raise ReceiptError("checklist must contain every generated acceptance item")
    for index, (actual, expected) in enumerate(
        zip(checklist, expected_checklist), start=1
    ):
        if (
            not isinstance(actual, dict)
            or actual.get("id") != expected["id"]
            or actual.get("text") != expected["text"]
        ):
            raise ReceiptError(
                f"checklist item {index} does not match current acceptance text"
            )
        if actual.get("status") != "complete":
            raise ReceiptError(f"checklist item {expected['id']} is still open")


def _validate_changed_paths(changed_paths: Any) -> None:
    if not isinstance(changed_paths, list) or not changed_paths:
        raise ReceiptError("changed_paths must name at least one changed path")
    for index, changed_path in enumerate(changed_paths, start=1):
        if not isinstance(changed_path, str) or not changed_path.strip():
            raise ReceiptError(f"changed_paths[{index}] must be non-empty text")
        if "\\" in changed_path or PureWindowsPath(changed_path).is_absolute():
            raise ReceiptError(
                f"changed_paths[{index}] must be repo-relative POSIX text"
            )
        relative = PurePosixPath(changed_path)
        if relative.is_absolute() or any(
            part in ("", ".", "..") for part in relative.parts
        ):
            raise ReceiptError(
                f"changed_paths[{index}] must stay inside the repository"
            )


def _validate_check_and_review_evidence(
    packet: dict[str, Any], repo_root: Path
) -> None:
    checks = packet.get("checks")
    if not isinstance(checks, list) or not checks:
        raise ReceiptError("checks must contain at least one named check")
    for index, check in enumerate(checks, start=1):
        label = f"checks[{index}]"
        if not isinstance(check, dict):
            raise ReceiptError(f"{label} must be an object")
        _nonempty_text(check.get("name"), f"{label}.name")
        if check.get("result") != "passed":
            raise ReceiptError(f"{label}.result must be 'passed'")
        _validate_evidence(repo_root, check.get("evidence"), f"{label}.evidence")

    review = packet.get("review")
    if not isinstance(review, dict) or review.get("disposition") != "approved":
        raise ReceiptError("review.disposition must be 'approved'")
    _nonempty_text(review.get("reviewer"), "review.reviewer")
    _validate_evidence(repo_root, review.get("evidence"), "review.evidence")


def _validate_owner_evidence(
    owner: Any, task_id: str, ledger: dict[str, Any], repo_root: Path
) -> None:
    if not isinstance(owner, dict):
        raise ReceiptError("owner_acceptance must be an object")
    disposition = owner.get("disposition")
    owner_outcomes = owner_outcomes_by_id(ledger)
    if task_id in owner_outcomes:
        if disposition != "accepted":
            raise ReceiptError(
                f"owner acceptance evidence is required for outcome task {task_id}"
            )
        if owner_outcomes[task_id].get("accepted") is not True:
            raise ReceiptError(
                f"canonical owner outcome for {task_id} is still open; update it only after acceptance evidence is reviewed"
            )
        _validate_evidence(
            repo_root, owner.get("evidence"), "owner_acceptance.evidence"
        )
    elif disposition == "not_required":
        _nonempty_text(owner.get("reason"), "owner_acceptance.reason")
    elif disposition == "accepted":
        _validate_evidence(
            repo_root, owner.get("evidence"), "owner_acceptance.evidence"
        )
    else:
        raise ReceiptError(
            "owner_acceptance must be 'accepted' or 'not_required' with a reason"
        )


def validate_packet(
    packet: Any,
    ledger: dict[str, Any],
    repo_root: Path,
    *,
    expected_ledger_revision: str | int | None = None,
) -> None:
    if not isinstance(packet, dict):
        raise ReceiptError("receipt must be a JSON object")
    if packet.get("schema_version") != SCHEMA_VERSION:
        raise ReceiptError(f"schema_version must be {SCHEMA_VERSION}")

    task_id = packet.get("task_id")
    _nonempty_text(task_id, "task_id")
    task = find_task(ledger, task_id)
    expected_revision = (
        current_ledger_revision(ledger)
        if expected_ledger_revision is None
        else expected_ledger_revision
    )
    if packet.get("ledger_revision") != expected_revision:
        raise ReceiptError(
            "stale ledger_revision; regenerate the template from the current ledger"
        )
    expected_hash = acceptance_sha256(task["acceptance"])
    if packet.get("acceptance_sha256") != expected_hash:
        raise ReceiptError(
            "stale acceptance_sha256; regenerate the template from the current ledger"
        )
    if packet.get("acceptance_text") != task["acceptance"]:
        raise ReceiptError("acceptance_text does not exactly match the current ledger")

    _validate_completed_checklist(packet.get("checklist"), task["acceptance"])
    _validate_changed_paths(packet.get("changed_paths"))
    _nonempty_text(packet.get("observed_behavior"), "observed_behavior")

    _validate_check_and_review_evidence(packet, repo_root)
    _validate_owner_evidence(packet.get("owner_acceptance"), task_id, ledger, repo_root)

    remaining = packet.get("remaining_acceptance")
    if not isinstance(remaining, list):
        raise ReceiptError("remaining_acceptance must be a list")
    if remaining:
        raise ReceiptError(
            "remaining_acceptance must be empty before preflight can pass"
        )


def validate_task_receipt(
    task: dict[str, Any], ledger: dict[str, Any], repo_root: Path
) -> None:
    """Validate the closure receipt attached to a newly completed task."""
    task_id = task.get("id")
    _nonempty_text(task_id, "task.id")
    if task.get("state") != "done":
        raise ReceiptError(
            f"{task_id} closure receipt is attached to a task that is not done"
        )
    source_revision = task.get("closure_source_revision")
    invalid_source_revision = isinstance(source_revision, bool) or not isinstance(
        source_revision, (str, int)
    )
    blank_source_revision = (
        isinstance(source_revision, str) and not source_revision.strip()
    )
    if invalid_source_revision or blank_source_revision:
        raise ReceiptError(
            f"{task_id}.closure_source_revision must identify the pre-close ledger"
        )
    if source_revision == current_ledger_revision(ledger):
        raise ReceiptError(
            f"{task_id}.closure_source_revision must precede the ledger revision that records completion"
        )
    receipt_path = _safe_repo_path(
        repo_root, task.get("closure_receipt"), f"{task_id}.closure_receipt"
    )
    packet = load_json(receipt_path)
    if packet.get("task_id") != task_id:
        raise ReceiptError(
            f"{task_id}.closure_receipt names task {packet.get('task_id')!r}"
        )
    validate_packet(
        packet,
        ledger,
        repo_root,
        expected_ledger_revision=source_revision,
    )


def validate_task_closure_policy(
    ledger: dict[str, Any],
    task_ids: set[str],
    repo_root: Path,
    *,
    expected_baseline_digest: str = TASK_CLOSURE_BASELINE_SHA256,
) -> None:
    """Validate the pinned historical baseline and receipts for later closures."""
    programme = ledger.get("completion_programme")
    policy = (
        programme.get("task_closure_policy") if isinstance(programme, dict) else None
    )
    if not isinstance(policy, dict) or policy.get("schema_version") != 1:
        raise ValueError(
            "completion_programme.task_closure_policy schema_version 1 is required"
        )

    baseline, baseline_hashes = _validated_closure_baseline(
        policy, task_ids, expected_baseline_digest
    )

    tasks = ledger.get("tasks")
    if not isinstance(tasks, list):
        raise ValueError("ledger tasks must be a list")
    task_by_id = {task["id"]: task for task in tasks}
    reopened = [
        task_id for task_id in baseline if task_by_id[task_id]["state"] != "done"
    ]
    if reopened:
        raise ValueError(
            "reopened legacy tasks must be removed from the closure baseline by a "
            "reviewed pin update and closed with a receipt: " + ", ".join(reopened)
        )
    for task_id in baseline:
        expected_hash = baseline_hashes[task_id]
        if not isinstance(expected_hash, str) or not re.fullmatch(
            r"[0-9a-f]{64}", expected_hash
        ):
            raise ValueError(
                f"task_closure_policy baseline acceptance hash is invalid for {task_id}"
            )
        actual_hash = acceptance_sha256(task_by_id[task_id]["acceptance"])
        if actual_hash != expected_hash:
            raise ValueError(
                f"baseline task {task_id} acceptance changed; update the pinned "
                "baseline deliberately and close it with a receipt"
            )

    baseline_ids = set(baseline)
    for task in tasks:
        if task["state"] != "done" or task["id"] in baseline_ids:
            continue
        try:
            validate_task_receipt(task, ledger, repo_root)
        except ReceiptError as exc:
            raise ValueError(
                f"new completed task {task['id']} requires a valid closure receipt: {exc}"
            ) from exc


def _validated_closure_baseline(policy, task_ids, expected_baseline_digest):
    baseline_revision = policy.get("baseline_revision")
    if not isinstance(baseline_revision, str) or not baseline_revision.strip():
        raise ValueError("task_closure_policy.baseline_revision must be non-empty text")
    if policy.get("require_receipt_for_new_completions") is not True:
        raise ValueError(
            "task_closure_policy must require receipts for new completions"
        )

    baseline = policy.get("baseline_completed_task_ids")
    if (
        not isinstance(baseline, list)
        or any(
            not isinstance(task_id, str) or not task_id.strip() for task_id in baseline
        )
        or len(set(baseline)) != len(baseline)
    ):
        raise ValueError(
            "task_closure_policy.baseline_completed_task_ids must be unique non-empty text"
        )
    baseline_hashes = policy.get("baseline_acceptance_sha256_by_task")
    if not isinstance(baseline_hashes, dict) or set(baseline_hashes) != set(baseline):
        raise ValueError(
            "task_closure_policy.baseline_acceptance_sha256_by_task must contain "
            "exactly the baseline task IDs"
        )
    if (
        task_closure_baseline_sha256(baseline_revision, baseline, baseline_hashes)
        != expected_baseline_digest
    ):
        raise ValueError(
            "task_closure_policy historical baseline changed; updating it requires "
            "an explicit reviewed change to the pinned validator and regression tests"
        )
    unknown = set(baseline) - task_ids
    if unknown:
        raise ValueError(
            "task_closure_policy baseline references unknown tasks: "
            + ", ".join(sorted(unknown))
        )
    return baseline, baseline_hashes


def _default_root() -> Path:
    return Path(__file__).resolve().parents[1]


def _checkpoint_adapter():
    # Resolve the shared adapter from this application's source, never from
    # a user-selected repository containing a different working_set.py.
    source_root = str(_default_root())
    if source_root not in sys.path:
        sys.path.insert(0, source_root)
    import working_set

    return working_set


def propose_task_close_checkpoint(
    repo_root: Path,
    packet_path: Path,
    *,
    kind: str = "decision",
    confidence: str = "verified",
    summary: str | None = None,
    next_step: str | None = None,
) -> dict[str, Any]:
    """Validate task closure packet and build a bounded native checkpoint proposal."""
    working_set = _checkpoint_adapter()
    resolved_root = Path(repo_root).resolve()
    resolved_packet = Path(packet_path).resolve()
    packet_bytes, packet = _read_json_snapshot(resolved_packet)
    ledger_bytes, ledger = _read_json_snapshot(resolved_root / LEDGER_NAME)
    validate_packet(packet, ledger, resolved_root)

    valid_kinds = {"decision", "fix", "handoff", "blocker", "discovery"}
    if kind not in valid_kinds:
        raise ReceiptError(f"checkpoint kind must be one of {sorted(valid_kinds)}")
    valid_confidences = {"verified", "likely", "uncertain"}
    if confidence not in valid_confidences:
        raise ReceiptError(
            f"checkpoint confidence must be one of {sorted(valid_confidences)}"
        )

    task_id = packet["task_id"]
    if summary is None:
        observed = packet.get("observed_behavior", "").strip()
        summary = (
            f"Task {task_id} completed: {observed}"
            if observed
            else f"Task {task_id} completed"
        )
    packet_digest = sha256_bytes(packet_bytes)
    evidence = (
        f"task-close packet {resolved_packet.name} sha256:{packet_digest[:16]} "
        f"task {task_id} rev {packet['ledger_revision']}"
    )
    if next_step is None:
        next_step = "Proceed with next capability ledger action."
    arguments = {
        "repo_scope": str(resolved_root),
        "kind": kind,
        "summary": summary,
        "evidence": evidence,
        "confidence": confidence,
        "next_step": next_step,
    }
    try:
        arguments = working_set._checkpoint_arguments(resolved_root, arguments)
    except working_set.WorkingSetError as error:
        raise ReceiptError(str(error)) from error
    source = {
        "kind": "task_closure_outcome",
        "task_id": task_id,
        "ledger_revision": packet["ledger_revision"],
        "acceptance_sha256": packet["acceptance_sha256"],
        "ledger_sha256": sha256_bytes(ledger_bytes),
        "packet_path": str(resolved_packet),
        "packet_sha256": packet_digest,
        "is_memory_tier": False,
    }
    proposal_seed = {"source": source, "arguments": arguments}
    proposal_id = (
        "checkpoint-proposal-"
        + sha256_bytes(working_set._canonical_json(proposal_seed))[:20]
    )

    return {
        "success": True,
        "action": "propose_checkpoint",
        "proposal_id": proposal_id,
        "repo_scope": str(resolved_root),
        "source": source,
        "native_call": {
            "tool": "record_memory_checkpoint",
            "arguments": arguments,
        },
        "boundaries": {
            "owner_review_required": True,
            "automatic_promotion": False,
            "repository_memory_written": False,
            "global_memory_written": False,
            "host_invocation": "instruction_guided",
            "native_validation_after_call": "backend_enforced",
        },
        "side_effects": "none_proposal_only",
        "repository_state_written": False,
    }


def apply_task_close_checkpoint(
    repo_root: Path,
    proposal: dict[str, Any],
    acknowledgement: str,
    *,
    reviewer: str = "owner",
    binary_path: str | Path | None = None,
) -> dict[str, Any]:
    """Validate task-specific evidence and use the shared recoverable native writer."""
    working_set = _checkpoint_adapter()
    resolved_root = Path(repo_root).resolve()
    if not isinstance(proposal, dict) or proposal.get("action") != "propose_checkpoint":
        raise ReceiptError("proposal action must be propose_checkpoint")
    if proposal.get("repo_scope") != str(resolved_root):
        raise ReceiptError("proposal repo_scope does not match")
    source = proposal.get("source")
    if not isinstance(source, dict) or source.get("kind") != "task_closure_outcome":
        raise ReceiptError("proposal source must be a task_closure_outcome")
    call = proposal.get("native_call")
    if not isinstance(call, dict) or call.get("tool") != "record_memory_checkpoint":
        raise ReceiptError("proposal native_call must invoke record_memory_checkpoint")
    try:
        args = working_set._checkpoint_arguments(resolved_root, call.get("arguments"))
    except working_set.WorkingSetError as error:
        raise ReceiptError(str(error)) from error
    expected = (
        "checkpoint-proposal-"
        + sha256_bytes(
            working_set._canonical_json({"source": source, "arguments": args})
        )[:20]
    )
    if proposal.get("proposal_id") != expected:
        raise ReceiptError(
            "proposal payload does not match proposal_id; payload was modified"
        )
    if acknowledgement != expected:
        raise ReceiptError("acknowledgement must match proposal_id exactly")

    def validate_source():
        _verify_task_close_source(resolved_root, source)

    try:
        return working_set.execute_checkpoint_transaction(
            resolved_root,
            args,
            proposal_id=expected,
            acknowledgement=acknowledgement,
            source=source,
            reviewer=reviewer,
            validate_source=validate_source,
            binary_path=binary_path,
        )
    except working_set.WorkingSetError as error:
        raise ReceiptError(str(error)) from error


def _verify_task_close_source(resolved_root, source):
    packet_raw = source.get("packet_path")
    if not isinstance(packet_raw, str) or not packet_raw:
        raise ReceiptError("proposal source packet_path is required")
    packet_path = Path(packet_raw)
    if not packet_path.is_absolute() or packet_path.resolve() != packet_path:
        raise ReceiptError("task-close packet path must be exact and canonical")
    # External packet locations are allowed, but linked files are never read.
    current = Path(packet_path.anchor)
    for part in packet_path.parts[1:]:
        current /= part
        if current.is_symlink():
            raise ReceiptError("task-close packet path contains a symlink")
    packet_bytes, packet = _read_json_snapshot(packet_path)
    if sha256_bytes(packet_bytes) != source.get("packet_sha256"):
        raise ReceiptError("task-close packet has changed since proposal")
    ledger_bytes, ledger = _read_json_snapshot(resolved_root / LEDGER_NAME)
    if sha256_bytes(ledger_bytes) != source.get("ledger_sha256"):
        raise ReceiptError("task-close ledger has changed since proposal")
    validate_packet(packet, ledger, resolved_root)
    if (
        packet.get("task_id") != source.get("task_id")
        or packet.get("ledger_revision") != source.get("ledger_revision")
        or packet.get("acceptance_sha256") != source.get("acceptance_sha256")
    ):
        raise ReceiptError(
            "task-close proposal source identity does not match current packet"
        )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Create or check a read-only, evidence-bound task-close preflight packet."
    )
    subparsers = parser.add_subparsers(dest="command", required=True)
    template_parser = subparsers.add_parser(
        "template", help="print a draft packet for a task"
    )
    template_parser.add_argument("task_id")
    check_parser = subparsers.add_parser("check", help="check a completed packet")
    check_parser.add_argument("receipt", type=Path)
    propose_cp_parser = subparsers.add_parser(
        "propose-checkpoint",
        help="create a checkpoint proposal from a validated task-close packet",
    )
    propose_cp_parser.add_argument("receipt", type=Path)
    propose_cp_parser.add_argument("--kind", default="decision")
    propose_cp_parser.add_argument("--confidence", default="verified")
    propose_cp_parser.add_argument("--summary")
    propose_cp_parser.add_argument("--next-step")
    apply_cp_parser = subparsers.add_parser(
        "apply-checkpoint", help="apply an acknowledged checkpoint proposal"
    )
    apply_cp_parser.add_argument("proposal", type=Path)
    apply_cp_parser.add_argument("--ack", required=True)
    apply_cp_parser.add_argument("--reviewer", default="owner")
    apply_cp_parser.add_argument("--binary-path")
    args = parser.parse_args(argv)

    root = _default_root()
    ledger_path = root / LEDGER_NAME
    try:
        ledger = load_json(ledger_path)
        if args.command == "template":
            print(
                json.dumps(
                    make_template(ledger, args.task_id), ensure_ascii=False, indent=2
                )
            )
            return 0
        elif args.command == "check":
            packet = load_json(args.receipt)
            validate_packet(packet, ledger, root)
            print(
                "READY_FOR_LEDGER_CLOSE: packet completeness and evidence identity passed."
            )
            print(
                "This is a preflight only; it does not mark the task done or change owner scoring."
            )
            return 0
        elif args.command == "propose-checkpoint":
            proposal = propose_task_close_checkpoint(
                root,
                args.receipt,
                kind=args.kind,
                confidence=args.confidence,
                summary=args.summary,
                next_step=args.next_step,
            )
            print(json.dumps(proposal, ensure_ascii=False, indent=2))
            return 0
        elif args.command == "apply-checkpoint":
            prop = load_json(args.proposal)
            result = apply_task_close_checkpoint(
                root,
                prop,
                args.ack,
                reviewer=args.reviewer,
                binary_path=args.binary_path,
            )
            print(json.dumps(result, ensure_ascii=False, indent=2))
            return 0
        else:
            parser.error(f"Unknown command: {args.command}")
            return 1
    except (ReceiptError, Exception) as exc:
        print(f"FAILED: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
