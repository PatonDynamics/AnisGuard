#!/usr/bin/env python3
"""Bounded, repository-local task/evidence exchange for cooperating clients.

Task coordination expires with its session. The peer handoff board preserves
repository-local exchanges outside memory. Actor, client, owner-start and
review labels are caller attestations, not authentication.
Claims coordinate cooperating callers; they cannot intercept shell writes or
supply permission. Nothing here spawns, wakes, polls, or calls a model/client.
"""

from __future__ import annotations

import argparse
import copy
import ctypes
import hashlib
import json
import os
import re
import sqlite3
import stat
import sys
import tempfile
import time
from contextlib import contextmanager
from ctypes import wintypes
from datetime import datetime, timedelta, timezone
from functools import lru_cache
from pathlib import Path
from typing import Any, Iterator, Mapping
from uuid import uuid4

import working_set

ROOT = Path(__file__).resolve().parent
OWNER = "anisguard-liaison-v1"
RECEIPT_OWNER = "anisguard-liaison-receipt-v1"
STATE_RELATIVE = ".agents/working/liaison-v1.json"
RECEIPTS_RELATIVE = ".agents/working/liaison-receipts-v1"
LOCK_RELATIVE = ".agents/working/liaison-v1.lock"
CONTENT_ATTESTATION = "STRUCTURED TASK AND EVIDENCE ONLY"
START_ATTESTATION = "START LOCAL LIAISON"
REVIEW_ATTESTATION = "CALLER REVIEWED RESULT"
MAX_STATE_BYTES = 131072
MAX_REQUEST_BYTES = 16384
PEER_HANDOFF_SCHEMA_VERSION = 1
MAX_HANDOFF_REQUEST_BYTES = 65536
MAX_HANDOFF_RESPONSE_BYTES = 65536
HANDOFFS_RELATIVE = ".agents/working/liaison-handoffs"
HANDOFF_DATABASE = "board.sqlite3"
MAX_HANDOFF_BODY_BYTES = 60 * 1024
MAX_HANDOFF_PAGE_BYTES = 48 * 1024
MAX_HANDOFFS = 256
MAX_HANDOFF_RECEIPTS = 1024
MAX_OPERATION_BYTES = 8192
MAX_RESPONSE_BYTES = 24576
MAX_SOURCE_BYTES = 16 * 1024 * 1024
MAX_INSPECT_SOURCE_BYTES = 16 * 1024 * 1024
MAX_PREVIEW_SECONDS = 60
ID = re.compile(r"^[a-z0-9][a-z0-9._-]{0,63}$")
HASH = re.compile(r"^[0-9a-f]{64}$")
RECEIPT_ID = re.compile(r"^liaison-[0-9a-f]{24}$")
SECRET = re.compile(
    r"(?i)\b(?:api[_-]?key|access[_-]?token|password|secret)\s*[:=]\s*\S+"
)
CAPS = {"sessions": 16, "tasks": 64, "evidence": 96, "events": 256}
COMMON = {"operation", "actor", "client", "session_id", "content_attestation"}
OP_FIELDS = {
    "start_session": {"goal", "owner_start_ack", "ttl_seconds", "coordinator_contract"},
    "renew_session": {"ttl_seconds", "coordinator_generation"},
    "close_session": {"coordinator_generation"},
    "transfer_coordinator": {
        "coordinator_generation",
        "next_actor",
        "next_client",
        "handoff_summary",
    },
    "submit_task": {
        "task_id",
        "title",
        "brief",
        "success_condition",
        "declared_files",
        "depends_on",
        "coordinator_generation",
    },
    "claim_task": {"task_id", "lease_seconds", "files"},
    "renew_claim": {"task_id", "lease_seconds"},
    "release_claim": {"task_id"},
    "report_done": {"task_id", "summary", "evidence_ids"},
    "review_result": {
        "task_id",
        "result_hash",
        "decision",
        "review_note",
        "review_attestation",
    },
    "publish_evidence": {"evidence_id", "path", "locator", "summary", "sha256"},
}


class LiaisonError(ValueError):
    """Refusal of unsafe, stale, unknown, or out-of-scope liaison state."""


def _now(value: datetime | None = None) -> datetime:
    value = value or datetime.now(timezone.utc)
    if value.tzinfo is None:
        raise LiaisonError("Time must include a timezone")
    return value.astimezone(timezone.utc)


def _stamp(value: datetime) -> str:
    return value.isoformat().replace("+00:00", "Z")


def _time(value: Any) -> datetime:
    if not isinstance(value, str):
        raise LiaisonError("Invalid timestamp")
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as exc:
        raise LiaisonError("Invalid timestamp") from exc
    return _now(parsed)


def _json(value: Any) -> bytes:
    try:
        return json.dumps(
            value,
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
            allow_nan=False,
        ).encode("utf-8")
    except (ValueError, TypeError, RecursionError) as exc:
        raise LiaisonError("Invalid or excessively nested JSON value") from exc


def _parse_json(raw: bytes) -> Any:
    def unique(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
        result: dict[str, Any] = {}
        for key, value in pairs:
            if key in result:
                raise LiaisonError("Duplicate JSON key refused")
            result[key] = value
        return result

    def constant(value: str) -> Any:
        raise LiaisonError("Nonfinite JSON value refused")

    try:
        return json.loads(
            raw.decode("utf-8"), object_pairs_hook=unique, parse_constant=constant
        )
    except (ValueError, UnicodeError, RecursionError) as exc:
        raise LiaisonError("Invalid JSON or UTF-8") from exc


def _packet(repo: Path, value: dict[str, Any]) -> dict[str, Any]:
    return {
        **value,
        "packet_kind": "bounded_repository_liaison",
        "repo_scope": str(repo),
    }


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _owned_bytes(value: Mapping[str, Any], owner: str = OWNER) -> bytes:
    body = dict(value)
    if body.pop("generated_by", None) != owner:
        raise LiaisonError("Missing generated-state ownership")
    return f'{{"generated_by":"{owner}",\n'.encode() + _json(body)[1:] + b"\n"


def _keys(value: Any, expected: set[str], label: str) -> dict[str, Any]:
    if not isinstance(value, dict) or set(value) != expected:
        raise LiaisonError(f"Unknown or missing {label} fields")
    return value


def _text(value: Any, field: str, maximum: int = 1024) -> str:
    if not isinstance(value, str):
        raise LiaisonError(f"{field} must be structured text")
    if "```" in value or "-----BEGIN" in value or SECRET.search(value):
        raise LiaisonError(f"{field} contains a source dump or sensitive-value marker")
    if any(ord(c) < 32 and c not in "\n\r\t" for c in value):
        raise LiaisonError(f"{field} contains control characters")
    clean = " ".join(value.split())
    if not clean or len(clean) > maximum:
        raise LiaisonError(f"{field} must contain 1-{maximum} characters")
    return clean


def _id(value: Any, field: str = "identifier") -> str:
    if not isinstance(value, str) or not ID.fullmatch(value):
        raise LiaisonError(f"Invalid {field}")
    return value


def _int(value: Any, minimum: int, maximum: int, field: str) -> int:
    if (
        isinstance(value, bool)
        or not isinstance(value, int)
        or not minimum <= value <= maximum
    ):
        raise LiaisonError(f"{field} must be an integer in {minimum}..{maximum}")
    return value


def _ids(value: Any, field: str, maximum: int = 16) -> list[str]:
    if not isinstance(value, list) or len(value) > maximum:
        raise LiaisonError(f"{field} exceeds its list bound")
    result = [_id(item, field) for item in value]
    if len(set(result)) != len(result):
        raise LiaisonError(f"{field} contains duplicates")
    return result


def _repo(value: Any) -> Path:
    if (
        not isinstance(value, (str, os.PathLike))
        or not str(value).strip()
        or len(str(value)) > 4096
        or any(ord(char) < 32 for char in str(value))
    ):
        raise LiaisonError("repo_scope must name a bounded absolute repository")
    path = Path(value).expanduser()
    if not path.is_absolute():
        raise LiaisonError("repo_scope must be absolute")
    _safe(path.anchor, path)
    try:
        resolved = path.resolve(strict=True)
    except OSError as exc:
        raise LiaisonError("Repository is unavailable") from exc
    if not resolved.is_dir():
        raise LiaisonError("Repository must be a directory")
    return resolved


def _safe(repo: Path | str, path: Path) -> Path:
    root = Path(repo)
    try:
        parts = path.relative_to(root).parts
    except ValueError as exc:
        raise LiaisonError("Path escapes repository scope") from exc
    current = root
    for part in parts:
        if part in {"..", "."}:
            raise LiaisonError("Unsafe relative path")
        current = current / part
        if current.is_symlink():
            raise LiaisonError("Symlink path refused")
    if not path.resolve(strict=False).is_relative_to(root.resolve()):
        raise LiaisonError("Path escapes repository scope")
    return path


def _relative(repo: Path, value: Any) -> str:
    if (
        not isinstance(value, str)
        or not value
        or len(value) > 512
        or "\\" in value
        or any(ord(c) < 32 for c in value)
    ):
        raise LiaisonError("File path must be a bounded repository-relative path")
    path = Path(value)
    if (
        path.is_absolute()
        or any(p in {".", ".."} for p in value.split("/"))
        or ":" in value
    ):
        raise LiaisonError("File path must stay repository-relative")
    clean = os.path.normcase(path.as_posix()).replace("\\", "/")
    if clean in {STATE_RELATIVE, LOCK_RELATIVE, HANDOFFS_RELATIVE} or clean.startswith(
        (RECEIPTS_RELATIVE + "/", HANDOFFS_RELATIVE + "/")
    ):
        raise LiaisonError("Liaison-owned state cannot be claimed as task source")
    target = _safe(repo, repo / clean)
    if target.exists() and not target.is_file():
        raise LiaisonError("Declared ownership is limited to regular files")
    return clean


def _files(repo: Path, value: Any) -> list[str]:
    if not isinstance(value, list) or len(value) > 16:
        raise LiaisonError("File list exceeds its bound")
    result = [_relative(repo, item) for item in value]
    if len(set(result)) != len(result):
        raise LiaisonError("Duplicate declared file")
    return result


def _read(path: Path, maximum: int) -> bytes:
    try:
        descriptor = os.open(
            path,
            os.O_RDONLY
            | getattr(os, "O_BINARY", 0)
            | getattr(os, "O_NOFOLLOW", 0)
            | getattr(os, "O_NONBLOCK", 0),
        )
    except OSError as exc:
        raise LiaisonError("File is unavailable or unsafe") from exc
    try:
        before = os.fstat(descriptor)
        if not stat.S_ISREG(before.st_mode) or before.st_size > maximum:
            raise LiaisonError("File is not regular or exceeds its byte bound")
        with os.fdopen(descriptor, "rb", closefd=False) as stream:
            data = stream.read(maximum + 1)
        after = os.fstat(descriptor)
        live = path.stat(follow_symlinks=False)

        def signature(info: os.stat_result) -> tuple[int, int, int, int, int]:
            return (
                info.st_dev,
                info.st_ino,
                info.st_size,
                info.st_mtime_ns,
                info.st_ctime_ns,
            )

        if (
            len(data) > maximum
            or signature(before) != signature(after)
            or signature(after) != signature(live)
        ):
            raise LiaisonError("Live file drift refused")
        return data
    except OSError as exc:
        raise LiaisonError("Live file became unavailable; drift refused") from exc
    finally:
        os.close(descriptor)


def _source_hash(repo: Path, relative: str) -> str | None:
    path = _safe(repo, repo / relative)
    if not path.exists():
        return None
    return _sha(_read(path, MAX_SOURCE_BYTES))


def _file_identity(repo: Path, relative: str) -> tuple[int, int] | None:
    path = _safe(repo, repo / relative)
    try:
        info = path.stat(follow_symlinks=False)
    except FileNotFoundError:
        return None
    except OSError as exc:
        raise LiaisonError("Declared file identity is unavailable") from exc
    if not stat.S_ISREG(info.st_mode):
        raise LiaisonError("Declared file must be regular")
    return info.st_dev, info.st_ino


def _state(repo: Path) -> tuple[dict[str, Any], bytes | None]:
    path = _safe(repo, repo / STATE_RELATIVE)
    if not path.exists():
        return {
            "generated_by": OWNER,
            "schema_version": 1,
            "repo_scope": str(repo),
            "is_memory_tier": False,
            "lifecycle": "session_expiring_auxiliary_liaison",
            "revision": 0,
            "sessions": {},
            "tasks": {},
            "evidence": {},
            "events": [],
        }, None
    raw = _read(path, MAX_STATE_BYTES)
    if not raw.startswith(f'{{"generated_by":"{OWNER}",\n'.encode()):
        raise LiaisonError("Unknown state collision; preserved without overwrite")
    try:
        value = _parse_json(raw)
    except (ValueError, UnicodeError, RecursionError) as exc:
        raise LiaisonError("Corrupt liaison state; preserved for review") from exc
    try:
        _validate_state(repo, value)
    except (TypeError, KeyError) as exc:
        raise LiaisonError("Malformed state fields; preserved for review") from exc
    return value, raw


def _validate_session_state(session_id: str, session: dict[str, Any]) -> None:
    _id(session_id)
    _keys(
        session,
        {
            "actor",
            "client",
            "goal",
            "status",
            "created_at",
            "expires_at",
            "owner_start_ack",
        }
        | ({"coordinator"} if "coordinator" in session else set()),
        "session",
    )
    for field in ("actor", "client"):
        _id(session[field], field)
    _text(session["goal"], "goal")
    if (
        session["status"] not in {"active", "closed"}
        or session["owner_start_ack"] != START_ATTESTATION
    ):
        raise LiaisonError("Invalid session state")
    if _time(session["expires_at"]) <= _time(session["created_at"]):
        raise LiaisonError("Invalid session expiry")
    if "coordinator" in session:
        coordinator = session["coordinator"]
        _keys(
            coordinator,
            {"schema_version", "actor", "client", "generation", "handoff_summary"},
            "coordinator",
        )
        _int(coordinator["schema_version"], 1, 1, "coordinator contract")
        for field in ("actor", "client"):
            _id(coordinator[field], field)
        _int(coordinator["generation"], 1, 1000000, "coordinator generation")
        _text(coordinator["handoff_summary"], "handoff summary", 2048)


def _validate_task_claim(
    repo: Path, task: dict[str, Any], claim: dict[str, Any]
) -> None:
    _keys(
        claim,
        {"actor", "client", "created_at", "expires_at", "files", "pre_hashes"},
        "claim",
    )
    for field in ("actor", "client"):
        _id(claim[field], field)
    files = _files(repo, claim["files"])
    _hashes(claim["pre_hashes"])
    if not set(files).issubset(task["declared_files"]) or set(
        claim["pre_hashes"]
    ) != set(files):
        raise LiaisonError("Invalid claim ownership")
    if _time(claim["expires_at"]) <= _time(claim["created_at"]):
        raise LiaisonError("Invalid claim expiry")
    _hashes(claim["pre_hashes"])


def _validate_task_result(
    repo: Path, state: dict[str, Any], task: dict[str, Any], result: dict[str, Any]
) -> None:
    _keys(
        result,
        {
            "actor",
            "client",
            "summary",
            "evidence_ids",
            "file_hashes",
            "reported_at",
            "result_hash",
        },
        "result",
    )
    for field in ("actor", "client"):
        _id(result[field], field)
    _text(result["summary"], "result summary", 2048)
    _ids(result["evidence_ids"], "evidence_ids")
    for evidence_id in result["evidence_ids"]:
        if (
            evidence_id not in state["evidence"]
            or state["evidence"][evidence_id]["session_id"] != task["session_id"]
        ):
            raise LiaisonError("Result evidence is unavailable")
    for file in result["file_hashes"]:
        if _relative(repo, file) not in task["declared_files"]:
            raise LiaisonError("Result file scope disagrees")
    _hashes(result["file_hashes"])
    _time(result["reported_at"])
    if result["result_hash"] != _sha(
        _json({k: v for k, v in result.items() if k != "result_hash"})
    ):
        raise LiaisonError("Result hash drift refused")


def _validate_task_review(task: dict[str, Any], review: dict[str, Any]) -> None:
    _keys(
        review,
        {
            "actor",
            "client",
            "result_hash",
            "decision",
            "review_note",
            "review_attestation",
            "reviewed_at",
        },
        "review",
    )
    for field in ("actor", "client"):
        _id(review[field], field)
    if (
        review["decision"] not in {"accepted", "needs_work"}
        or review["review_attestation"] != REVIEW_ATTESTATION
    ):
        raise LiaisonError("Review attestation or decision is invalid")
    _text(review["review_note"], "review note")
    _time(review["reviewed_at"])
    if review["result_hash"] not in {r["result_hash"] for r in task["results"]}:
        raise LiaisonError("Review result is unavailable")


def _validate_task_results(
    repo: Path, state: dict[str, Any], task: dict[str, Any]
) -> None:
    for field in ("results", "reviews"):
        if not isinstance(task[field], list) or len(task[field]) > 8:
            raise LiaisonError("Result or review capacity exceeded")
    for result in task["results"]:
        _validate_task_result(repo, state, task, result)
    for review in task["reviews"]:
        _validate_task_review(task, review)
    if (
        task["status"] in {"reported_done", "accepted", "needs_work"}
        and not task["results"]
    ):
        raise LiaisonError("Reported or reviewed task has no result")
    if task["status"] in {"accepted", "needs_work"} and (
        not task["reviews"]
        or task["reviews"][-1]["decision"] != task["status"]
        or task["reviews"][-1]["result_hash"] != task["results"][-1]["result_hash"]
    ):
        raise LiaisonError("Task review status disagrees with latest result")


def _validate_task_state(
    repo: Path, state: dict[str, Any], task_id: str, task: dict[str, Any]
) -> None:
    _id(task_id)
    _keys(
        task,
        {
            "session_id",
            "actor",
            "client",
            "title",
            "brief",
            "success_condition",
            "declared_files",
            "depends_on",
            "status",
            "claim",
            "results",
            "reviews",
            "created_at",
        },
        "task",
    )
    if task["session_id"] not in state["sessions"]:
        raise LiaisonError("Task session is unavailable")
    for field in ("actor", "client"):
        _id(task[field], field)
    for field in ("title", "brief", "success_condition"):
        _text(task[field], field, 2048 if field == "brief" else 1024)
    _files(repo, task["declared_files"])
    for dependency in _ids(task["depends_on"], "depends_on"):
        if (
            dependency == task_id
            or dependency not in state["tasks"]
            or state["tasks"][dependency]["session_id"] != task["session_id"]
        ):
            raise LiaisonError("Invalid task dependency")
    if task["status"] not in {
        "pending",
        "claimed",
        "reported_done",
        "accepted",
        "needs_work",
    }:
        raise LiaisonError("Invalid task status")
    _time(task["created_at"])
    claim = task["claim"]
    if (task["status"] == "claimed") != (claim is not None):
        raise LiaisonError("Task claim and status disagree")
    if claim is not None:
        _validate_task_claim(repo, task, claim)
    _validate_task_results(repo, state, task)


def _validate_evidence_state(
    repo: Path, state: dict[str, Any], evidence_id: str, evidence: dict[str, Any]
) -> None:
    _id(evidence_id)
    _keys(
        evidence,
        {
            "session_id",
            "actor",
            "client",
            "path",
            "locator",
            "summary",
            "sha256",
            "recorded_at",
        },
        "evidence",
    )
    if evidence["session_id"] not in state["sessions"]:
        raise LiaisonError("Evidence session is unavailable")
    for field in ("actor", "client"):
        _id(evidence[field], field)
    _relative(repo, evidence["path"])
    for field in ("locator", "summary"):
        _text(evidence[field], field)
    if not isinstance(evidence["sha256"], str) or not HASH.fullmatch(
        evidence["sha256"]
    ):
        raise LiaisonError("Invalid evidence hash")
    _time(evidence["recorded_at"])


def _validate_events_state(state: dict[str, Any]) -> None:
    previous_sequence = 0
    for event in state["events"]:
        _keys(
            event,
            {
                "sequence",
                "session_id",
                "actor",
                "client",
                "operation",
                "task_id",
                "recorded_at",
            },
            "event",
        )
        _int(event["sequence"], 1, 1000000, "event sequence")
        if (
            event["sequence"] <= previous_sequence
            or event["sequence"] > state["revision"]
        ):
            raise LiaisonError("Event sequence is inconsistent")
        previous_sequence = event["sequence"]
        if (
            event["session_id"] not in state["sessions"]
            or event["operation"] not in OP_FIELDS
        ):
            raise LiaisonError("Invalid event")
        for field in ("actor", "client"):
            _id(event[field], field)
        if event["task_id"] is not None and event["task_id"] not in state["tasks"]:
            raise LiaisonError("Invalid event task")
        _time(event["recorded_at"])


def _validate_state(repo: Path, value: Any) -> None:
    _keys(
        value,
        {
            "generated_by",
            "schema_version",
            "repo_scope",
            "is_memory_tier",
            "lifecycle",
            "revision",
            "sessions",
            "tasks",
            "evidence",
            "events",
        },
        "state",
    )
    if (
        value["generated_by"] != OWNER
        or value["schema_version"] != 1
        or value["repo_scope"] != str(repo)
        or value["is_memory_tier"] is not False
        or value["lifecycle"] != "session_expiring_auxiliary_liaison"
    ):
        raise LiaisonError("Invalid state identity or repository scope")
    _int(value["revision"], 0, 1000000, "revision")
    for section, cap in CAPS.items():
        items = value[section]
        if (
            not isinstance(items, list if section == "events" else dict)
            or len(items) > cap
        ):
            raise LiaisonError(f"Invalid or oversized {section}")
    for session_id, session in value["sessions"].items():
        _validate_session_state(session_id, session)
    for task_id, task in value["tasks"].items():
        _validate_task_state(repo, value, task_id, task)
    for evidence_id, evidence in value["evidence"].items():
        _validate_evidence_state(repo, value, evidence_id, evidence)
    _validate_events_state(value)
    if len(_owned_bytes(value)) > MAX_STATE_BYTES:
        raise LiaisonError(
            "Liaison state byte capacity exceeded; historical state preserved"
        )


def _hashes(value: Any, maximum: int = 16) -> None:
    if not isinstance(value, dict) or len(value) > maximum:
        raise LiaisonError("Invalid file hash map")
    if any(
        v is not None and (not isinstance(v, str) or not HASH.fullmatch(v))
        for v in value.values()
    ):
        raise LiaisonError("Invalid file hash")


def _normalize_session_request(result: dict[str, Any]) -> None:
    operation = result["operation"]
    if operation in {"start_session", "renew_session"}:
        result["ttl_seconds"] = _int(
            result.get("ttl_seconds", 3600), 60, 86400, "ttl_seconds"
        )
    if operation == "start_session":
        if "coordinator_contract" in result:
            _int(result["coordinator_contract"], 1, 1, "coordinator contract")
        result["goal"] = _text(result.get("goal"), "goal")
        if result.get("owner_start_ack") != START_ATTESTATION:
            raise LiaisonError("Explicit owner-start acknowledgement is required")


def _normalize_task_request(repo: Path, result: dict[str, Any]) -> None:
    operation = result["operation"]
    if operation == "submit_task":
        for field in ("title", "brief", "success_condition"):
            result[field] = _text(
                result.get(field), field, 2048 if field == "brief" else 1024
            )
        result["declared_files"] = _files(repo, result.get("declared_files", []))
        result["depends_on"] = _ids(result.get("depends_on", []), "depends_on")
    elif operation in {"claim_task", "renew_claim"}:
        result["lease_seconds"] = _int(
            result.get("lease_seconds", 300), 30, 3600, "lease_seconds"
        )
        if operation == "claim_task" and "files" in result:
            result["files"] = _files(repo, result["files"])
    elif operation == "report_done":
        result["summary"] = _text(result.get("summary"), "summary", 2048)
        result["evidence_ids"] = _ids(result.get("evidence_ids", []), "evidence_ids")
    elif operation == "review_result":
        if (
            not isinstance(result.get("decision"), str)
            or result["decision"] not in {"accepted", "needs_work"}
            or result.get("review_attestation") != REVIEW_ATTESTATION
        ):
            raise LiaisonError(
                "Explicit caller review attestation and decision required"
            )
        if not isinstance(result.get("result_hash"), str) or not HASH.fullmatch(
            result["result_hash"]
        ):
            raise LiaisonError("Exact result_hash is required")
        result["review_note"] = _text(result.get("review_note"), "review_note")


def _normalize_evidence_request(repo: Path, result: dict[str, Any]) -> None:
    result["path"] = _relative(repo, result.get("path"))
    for field in ("locator", "summary"):
        result[field] = _text(result.get(field), field)
    if "sha256" in result and (
        not isinstance(result["sha256"], str) or not HASH.fullmatch(result["sha256"])
    ):
        raise LiaisonError("Evidence sha256 is invalid")


def _normalize_request_identity(result, operation):
    if "coordinator_generation" in result:
        _int(result["coordinator_generation"], 1, 1000000, "coordinator generation")
    for field in ("actor", "client", "session_id"):
        result[field] = _id(result.get(field), field)
    if result.get("content_attestation") != CONTENT_ATTESTATION:
        raise LiaisonError("Structured-content attestation is required")
    for field in ("task_id", "evidence_id"):
        if field in OP_FIELDS[operation]:
            result[field] = _id(result.get(field), field)


def _request(repo: Path, value: Any) -> dict[str, Any]:
    if not isinstance(value, dict) or len(_json(value)) > MAX_OPERATION_BYTES:
        raise LiaisonError("Request must be a bounded structured object")
    operation = value.get("operation")
    if (
        not isinstance(operation, str)
        or operation not in OP_FIELDS
        or set(value) - COMMON - OP_FIELDS[operation]
    ):
        raise LiaisonError("Unknown operation or request fields")
    result = dict(value)
    _normalize_request_identity(result, operation)
    if operation in {"start_session", "renew_session"}:
        _normalize_session_request(result)
    elif operation == "transfer_coordinator":
        for field in ("next_actor", "next_client"):
            result[field] = _id(result.get(field), field)
        result["handoff_summary"] = _text(
            result.get("handoff_summary"), "handoff summary", 2048
        )
    elif operation == "publish_evidence":
        _normalize_evidence_request(repo, result)
    else:
        _normalize_task_request(repo, result)
    return result


def _session_live(
    state: dict[str, Any], session_id: str, now: datetime
) -> dict[str, Any]:
    session = state["sessions"].get(session_id)
    if (
        session is None
        or session["status"] != "active"
        or _time(session["expires_at"]) <= now
    ):
        raise LiaisonError("Session is inactive, closed, or expired; history preserved")
    return session


def _task(state: dict[str, Any], request: dict[str, Any]) -> dict[str, Any]:
    task = state["tasks"].get(request["task_id"])
    if task is None or task["session_id"] != request["session_id"]:
        raise LiaisonError("Task is absent or belongs to another session")
    return task


def _claim_live(
    task: dict[str, Any], request: dict[str, Any], now: datetime
) -> dict[str, Any]:
    claim = task["claim"]
    if (
        claim is None
        or _time(claim["expires_at"]) <= now
        or (claim["actor"], claim["client"]) != (request["actor"], request["client"])
    ):
        raise LiaisonError("An unexpired claim by this actor/client is required")
    return claim


def _transition_start_session(
    state: dict[str, Any], request: dict[str, Any], now: datetime
) -> None:
    actor = {field: request[field] for field in ("actor", "client")}
    session_id = request["session_id"]
    if session_id in state["sessions"]:
        raise LiaisonError(
            "Session identifier collision; old sessions cannot be overwritten"
        )
    state["sessions"][session_id] = {
        **actor,
        "goal": request["goal"],
        "status": "active",
        "created_at": _stamp(now),
        "expires_at": _stamp(now + timedelta(seconds=request["ttl_seconds"])),
        "owner_start_ack": START_ATTESTATION,
    }
    if request.get("coordinator_contract") == 1:
        state["sessions"][session_id]["coordinator"] = {
            "schema_version": 1,
            **actor,
            "generation": 1,
            "handoff_summary": "Initial coordinator; original session goal applies.",
        }


def _require_coordinator(session: dict[str, Any], request: dict[str, Any]) -> None:
    """Fence cooperative board mutations, not identity or host execution."""
    coordinator = session.get("coordinator")
    if coordinator is None:
        if (
            request["operation"] == "transfer_coordinator"
            or "coordinator_generation" in request
        ):
            raise LiaisonError("Session has no coordinator contract")
        return
    if (request["actor"], request["client"]) != (
        coordinator["actor"],
        coordinator["client"],
    ) or request.get("coordinator_generation") != coordinator["generation"]:
        raise LiaisonError(
            "Current caller-attested coordinator and generation required"
        )


def _transfer_coordinator(session: dict[str, Any], request: dict[str, Any]) -> None:
    coordinator = session["coordinator"]
    if (request["next_actor"], request["next_client"]) == (
        coordinator["actor"],
        coordinator["client"],
    ):
        raise LiaisonError("Coordinator transfer must select a different participant")
    session["coordinator"] = {
        "schema_version": 1,
        "actor": request["next_actor"],
        "client": request["next_client"],
        "generation": coordinator["generation"] + 1,
        "handoff_summary": request["handoff_summary"],
    }


def _transition_session(
    session: dict[str, Any], request: dict[str, Any], now: datetime
) -> None:
    operation = request["operation"]
    actor = {field: request[field] for field in ("actor", "client")}
    if "coordinator" not in session and actor != {
        field: session[field] for field in actor
    }:
        raise LiaisonError(
            "Only the caller-attested session starter may renew/close it"
        )
    if operation == "renew_session":
        session["expires_at"] = _stamp(now + timedelta(seconds=request["ttl_seconds"]))
    else:
        session["status"] = "closed"


def _transition_submit_task(
    state: dict[str, Any], request: dict[str, Any], now: datetime
) -> None:
    actor = {field: request[field] for field in ("actor", "client")}
    session_id = request["session_id"]
    task_id = request["task_id"]
    if task_id in state["tasks"]:
        raise LiaisonError("Task identifier collision")
    for dependency in request["depends_on"]:
        if (
            dependency not in state["tasks"]
            or state["tasks"][dependency]["session_id"] != session_id
        ):
            raise LiaisonError("Dependency must name an existing task in this session")
    state["tasks"][task_id] = {
        **actor,
        "session_id": session_id,
        **{
            k: request[k]
            for k in (
                "title",
                "brief",
                "success_condition",
                "declared_files",
                "depends_on",
            )
        },
        "status": "pending",
        "claim": None,
        "results": [],
        "reviews": [],
        "created_at": _stamp(now),
    }


def _transition_publish_evidence(
    repo: Path, state: dict[str, Any], request: dict[str, Any], now: datetime
) -> dict[str, str | None]:
    actor = {field: request[field] for field in ("actor", "client")}
    session_id = request["session_id"]
    observed: dict[str, str | None] = {}
    evidence_id = request["evidence_id"]
    if evidence_id in state["evidence"]:
        raise LiaisonError("Evidence identifier collision")
    observed[request["path"]] = _source_hash(repo, request["path"])
    actual = observed[request["path"]]
    if actual is None or request.get("sha256", actual) != actual:
        raise LiaisonError("Evidence file is absent or its supplied hash drifted")
    state["evidence"][evidence_id] = {
        **actor,
        "session_id": session_id,
        **{k: request[k] for k in ("path", "locator", "summary")},
        "sha256": actual,
        "recorded_at": _stamp(now),
    }
    return observed


def _validate_claim_overlap(
    repo: Path,
    state: dict[str, Any],
    request: dict[str, Any],
    files: list[str],
    now: datetime,
) -> None:
    identities = {
        identity
        for file in files
        if (identity := _file_identity(repo, file)) is not None
    }
    for other_id, other in state["tasks"].items():
        claim = other["claim"]
        other_session = state["sessions"][other["session_id"]]
        if (
            other_id != request["task_id"]
            and claim
            and _time(claim["expires_at"]) > now
            and other_session["status"] == "active"
            and _time(other_session["expires_at"]) > now
            and (
                set(files).intersection(claim["files"])
                or identities.intersection(
                    identity
                    for file in claim["files"]
                    if (identity := _file_identity(repo, file)) is not None
                )
            )
        ):
            raise LiaisonError("File ownership overlaps another live claim")


def _transition_claim_task(
    repo: Path,
    state: dict[str, Any],
    session: dict[str, Any],
    task: dict[str, Any],
    request: dict[str, Any],
    now: datetime,
) -> dict[str, str | None]:
    actor = {field: request[field] for field in ("actor", "client")}
    if task["status"] in {"reported_done", "accepted"}:
        raise LiaisonError("Reported results require review before further claims")
    if task["claim"] is not None and _time(task["claim"]["expires_at"]) > now:
        raise LiaisonError("Task already has an unexpired claim")
    if any(state["tasks"][d]["status"] != "accepted" for d in task["depends_on"]):
        raise LiaisonError("Dependencies require caller-reviewed acceptance")
    files = request.get("files", task["declared_files"])
    if not set(files).issubset(task["declared_files"]):
        raise LiaisonError("Claim exceeds declared file ownership")
    _validate_claim_overlap(repo, state, request, files, now)
    observed = {file: _source_hash(repo, file) for file in files}
    task["claim"] = {
        **actor,
        "files": files,
        "pre_hashes": observed,
        "created_at": _stamp(now),
        "expires_at": _stamp(
            min(
                _time(session["expires_at"]),
                now + timedelta(seconds=request["lease_seconds"]),
            )
        ),
    }
    task["status"] = "claimed"
    return observed


def _transition_claim_lifecycle(
    repo: Path,
    state: dict[str, Any],
    session: dict[str, Any],
    task: dict[str, Any],
    request: dict[str, Any],
    now: datetime,
) -> dict[str, str | None]:
    operation = request["operation"]
    actor = {field: request[field] for field in ("actor", "client")}
    session_id = request["session_id"]
    observed: dict[str, str | None] = {}
    claim = _claim_live(task, request, now)
    if operation == "renew_claim":
        claim["expires_at"] = _stamp(
            min(
                _time(session["expires_at"]),
                now + timedelta(seconds=request["lease_seconds"]),
            )
        )
    elif operation == "release_claim":
        task["claim"] = None
        task["status"] = "pending"
    else:
        for evidence_id in request["evidence_ids"]:
            evidence = state["evidence"].get(evidence_id)
            if evidence is None or evidence["session_id"] != session_id:
                raise LiaisonError("Result evidence must belong to this session")
            observed[evidence["path"]] = _source_hash(repo, evidence["path"])
            if observed[evidence["path"]] != evidence["sha256"]:
                raise LiaisonError("Result evidence drifted since publication")
        file_hashes = {file: _source_hash(repo, file) for file in claim["files"]}
        observed.update(file_hashes)
        result = {
            **actor,
            "summary": request["summary"],
            "evidence_ids": request["evidence_ids"],
            "file_hashes": file_hashes,
            "reported_at": _stamp(now),
        }
        result["result_hash"] = _sha(_json(result))
        task["results"].append(result)
        task["claim"] = None
        task["status"] = "reported_done"
    return observed


def _transition_review_result(
    repo: Path,
    state: dict[str, Any],
    task: dict[str, Any],
    request: dict[str, Any],
    now: datetime,
) -> dict[str, str | None]:
    actor = {field: request[field] for field in ("actor", "client")}
    observed: dict[str, str | None] = {}
    if (
        task["status"] != "reported_done"
        or request["result_hash"] != task["results"][-1]["result_hash"]
    ):
        raise LiaisonError("Review requires the exact latest reported result")
    result = task["results"][-1]
    observed.update(result["file_hashes"])
    for evidence_id in result["evidence_ids"]:
        evidence = state["evidence"][evidence_id]
        observed[evidence["path"]] = evidence["sha256"]
    if any(_source_hash(repo, file) != sha for file, sha in observed.items()):
        raise LiaisonError("Review artifact/evidence hashes drifted")
    task["reviews"].append(
        {
            **actor,
            **{
                k: request[k]
                for k in (
                    "result_hash",
                    "decision",
                    "review_note",
                    "review_attestation",
                )
            },
            "reviewed_at": _stamp(now),
        }
    )
    task["status"] = request["decision"]
    return observed


def _transition(
    repo: Path, current: dict[str, Any], request: dict[str, Any], now: datetime
) -> tuple[dict[str, Any], dict[str, str | None]]:
    state = copy.deepcopy(current)
    operation, session_id = request["operation"], request["session_id"]
    actor = {field: request[field] for field in ("actor", "client")}
    observed: dict[str, str | None] = {}
    if operation == "start_session":
        _transition_start_session(state, request, now)
    else:
        session = _session_live(state, session_id, now)
        if operation in {
            "renew_session",
            "close_session",
            "submit_task",
            "transfer_coordinator",
        }:
            _require_coordinator(session, request)
        if operation in {"renew_session", "close_session"}:
            _transition_session(session, request, now)
        elif operation == "transfer_coordinator":
            _transfer_coordinator(session, request)
        elif operation == "submit_task":
            _transition_submit_task(state, request, now)
        elif operation == "publish_evidence":
            observed = _transition_publish_evidence(repo, state, request, now)
        else:
            task = _task(state, request)
            if operation == "claim_task":
                observed = _transition_claim_task(
                    repo, state, session, task, request, now
                )
            elif operation in {"renew_claim", "release_claim", "report_done"}:
                observed = _transition_claim_lifecycle(
                    repo, state, session, task, request, now
                )
            elif operation == "review_result":
                observed = _transition_review_result(repo, state, task, request, now)
    state["revision"] += 1
    state["events"].append(
        {
            **actor,
            "sequence": state["revision"],
            "session_id": session_id,
            "operation": operation,
            "task_id": request.get("task_id"),
            "recorded_at": _stamp(now),
        }
    )
    _validate_state(repo, state)
    return state, observed


def _preview(
    repo: Path,
    current: dict[str, Any],
    before: bytes | None,
    request: dict[str, Any],
    now: datetime,
    *,
    after: dict[str, Any] | None = None,
    observed: dict[str, str | None] | None = None,
) -> dict[str, Any]:
    if after is None or observed is None:
        after, observed = _transition(repo, current, request, now)
    seed = {
        "repo_scope": str(repo),
        "request": request,
        "created_at": _stamp(now),
        "valid_until": _stamp(now + timedelta(seconds=MAX_PREVIEW_SECONDS)),
        "expected_pre_hash": None if before is None else _sha(before),
        "post_hash": _sha(_owned_bytes(after)),
        "observed_files": observed,
    }
    digest = _sha(_json(seed))[:24]
    return _packet(
        repo,
        {
            **seed,
            "success": True,
            "action": "preview",
            "preview_id": "liaison-preview-" + digest,
            "receipt_id": "liaison-" + digest,
            "target": str(repo / STATE_RELATIVE),
            "side_effects": "none_preview_only",
            "is_memory_tier": False,
            "change": {
                "operation": request["operation"],
                "session_id": request["session_id"],
                "task_id": request.get("task_id"),
                "next_revision": after["revision"],
            },
        },
    )


def preview_update(
    repo_scope: Any, request: Mapping[str, Any], *, now: datetime | None = None
) -> dict[str, Any]:
    repo = _repo(repo_scope)
    current, before = _state(repo)
    return _preview(repo, current, before, _request(repo, request), _now(now))


def _create(repo: Path, path: Path, data: bytes) -> None:
    _safe(repo, path)
    path.parent.mkdir(parents=True, exist_ok=True)
    _safe(repo, path)
    fd, name = tempfile.mkstemp(prefix=".liaison-stage-", dir=path.parent)
    temporary = Path(name)
    try:
        with os.fdopen(fd, "wb") as stream:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        _safe(repo, path)
        os.link(temporary, path)
    except FileExistsError as exc:
        raise LiaisonError("Owned target collision; existing bytes preserved") from exc
    finally:
        temporary.unlink(missing_ok=True)


def _replace(repo: Path, path: Path, data: bytes) -> None:
    _safe(repo, path)
    working_set._atomic_write(path, data)
    _safe(repo, path)


def _receipt_paths(repo: Path, receipt_id: str) -> tuple[Path, Path, Path]:
    if not isinstance(receipt_id, str) or not RECEIPT_ID.fullmatch(receipt_id):
        raise LiaisonError("Invalid receipt_id")
    directory = _safe(repo, repo / RECEIPTS_RELATIVE)
    return tuple(
        _safe(repo, directory / (receipt_id + suffix))
        for suffix in (".json", ".before", ".displaced")
    )


def _receipt(repo: Path, receipt_id: str) -> dict[str, Any]:
    path, _, _ = _receipt_paths(repo, receipt_id)
    raw = _read(path, MAX_REQUEST_BYTES + 4096)
    if not raw.startswith(f'{{"generated_by":"{RECEIPT_OWNER}",\n'.encode()):
        raise LiaisonError("Unknown receipt ownership")
    try:
        receipt = _parse_json(raw)
    except ValueError as exc:
        raise LiaisonError("Corrupt receipt") from exc
    _keys(
        receipt,
        {
            "generated_by",
            "schema_version",
            "repo_scope",
            "receipt_id",
            "operation",
            "status",
            "pre_hash",
            "post_hash",
            "pre_exists",
            "before_payload_hash",
            "preview_id",
            "request",
            "created_at",
            "error",
            "original_receipt_id",
        },
        "receipt",
    )
    if (
        receipt["generated_by"] != RECEIPT_OWNER
        or receipt["schema_version"] != 1
        or receipt["repo_scope"] != str(repo)
        or receipt["receipt_id"] != receipt_id
        or receipt["status"] not in {"pending", "applied", "failed"}
        or receipt["operation"] not in {"update", "reverse"}
    ):
        raise LiaisonError("Invalid receipt identity/scope/status")
    for field in ("pre_hash", "post_hash"):
        if receipt[field] is not None and (
            not isinstance(receipt[field], str) or not HASH.fullmatch(receipt[field])
        ):
            raise LiaisonError("Invalid receipt hash")
    if (
        not isinstance(receipt["pre_exists"], bool)
        or receipt["pre_exists"] != (receipt["pre_hash"] is not None)
        or not isinstance(receipt["before_payload_hash"], str)
        or not HASH.fullmatch(receipt["before_payload_hash"])
    ):
        raise LiaisonError("Inconsistent receipt preimage")
    if receipt["operation"] == "update":
        _request(repo, receipt["request"])
    _time(receipt["created_at"])
    return receipt


def _commit(
    repo: Path,
    receipt_id: str,
    before: bytes | None,
    after: bytes | None,
    *,
    preview_id: str,
    request: dict[str, Any],
    now: datetime,
    original: str | None = None,
) -> dict[str, Any]:
    path, backup, displaced = _receipt_paths(repo, receipt_id)
    if any(os.path.lexists(p) for p in (path, backup, displaced)):
        raise LiaisonError("Receipt/preimage collision; existing recovery preserved")
    if path.parent.exists() and len(list(path.parent.glob("liaison-*.json"))) >= 512:
        raise LiaisonError(
            "Receipt capacity reached; preserve/export history before another run"
        )
    receipt = {
        "generated_by": RECEIPT_OWNER,
        "schema_version": 1,
        "repo_scope": str(repo),
        "receipt_id": receipt_id,
        "operation": "reverse" if original else "update",
        "status": "pending",
        "pre_hash": None if before is None else _sha(before),
        "post_hash": None if after is None else _sha(after),
        "pre_exists": before is not None,
        "before_payload_hash": _sha(before or b""),
        "preview_id": preview_id,
        "request": request,
        "created_at": _stamp(now),
        "error": None,
        "original_receipt_id": original,
    }
    _create(repo, backup, before or b"")
    if original and before is not None:
        _create(repo, displaced, before)
    _create(repo, path, _owned_bytes(receipt, RECEIPT_OWNER))
    target = _safe(repo, repo / STATE_RELATIVE)
    try:
        _, live = _state(repo)
        if live != before:
            raise LiaisonError("State drifted before atomic mutation")
        if after is None:
            target.unlink()
        elif before is None:
            _create(repo, target, after)
        else:
            _replace(repo, target, after)
        _, observed = _state(repo)
        if observed != after:
            raise LiaisonError("Post-write verification failed")
        receipt["status"] = "applied"
    except Exception as exc:
        receipt["status"] = "failed"
        receipt["error"] = type(exc).__name__
        _replace(repo, path, _owned_bytes(receipt, RECEIPT_OWNER))
        raise
    _replace(repo, path, _owned_bytes(receipt, RECEIPT_OWNER))
    return _packet(
        repo,
        {
            "success": True,
            "changed": True,
            "action": receipt["operation"],
            "repo_scope": str(repo),
            "receipt_id": receipt_id,
            "pre_hash": receipt["pre_hash"],
            "post_hash": receipt["post_hash"],
            "is_memory_tier": False,
            "review_semantics": "caller_attested_not_test_verification",
        },
    )


def _validate_preview_id(repo: Path, preview: Any) -> None:
    _keys(
        preview,
        {
            "repo_scope",
            "request",
            "created_at",
            "valid_until",
            "expected_pre_hash",
            "post_hash",
            "observed_files",
            "success",
            "action",
            "preview_id",
            "receipt_id",
            "target",
            "side_effects",
            "is_memory_tier",
            "change",
            "packet_kind",
        },
        "preview",
    )
    seed = {
        key: preview[key]
        for key in (
            "repo_scope",
            "request",
            "created_at",
            "valid_until",
            "expected_pre_hash",
            "post_hash",
            "observed_files",
        )
    }
    digest = _sha(_json(seed))[:24]
    if (
        preview["preview_id"] != "liaison-preview-" + digest
        or preview["receipt_id"] != "liaison-" + digest
        or preview["repo_scope"] != str(repo)
        or preview["target"] != str(repo / STATE_RELATIVE)
        or preview["action"] != "preview"
        or preview["side_effects"] != "none_preview_only"
        or preview["is_memory_tier"] is not False
        or preview["packet_kind"] != "bounded_repository_liaison"
        or preview["success"] is not True
    ):
        raise LiaisonError("Preview ID or metadata does not bind exact content")
    _hashes(preview["observed_files"], 32)
    for file in preview["observed_files"]:
        _relative(repo, file)


def apply_preview(
    repo_scope: Any,
    preview: Mapping[str, Any],
    preview_ack: str,
    *,
    now: datetime | None = None,
) -> dict[str, Any]:
    repo, now = _repo(repo_scope), _now(now)
    if (
        not isinstance(preview, dict)
        or preview_ack != preview.get("preview_id")
        or preview.get("repo_scope") != str(repo)
    ):
        raise LiaisonError("Exact scoped preview acknowledgement required")
    _validate_preview_id(repo, preview)
    created = _time(preview.get("created_at"))
    if (
        now < created
        or now >= _time(preview.get("valid_until"))
        or now - created >= timedelta(seconds=MAX_PREVIEW_SECONDS)
    ):
        raise LiaisonError("Preview expired or clock moved backwards; refresh it")
    receipt_id = preview.get("receipt_id")
    _receipt_paths(repo, receipt_id)
    lock = _safe(repo, repo / LOCK_RELATIVE)
    try:
        with working_set._transaction_lock(lock, receipt_id):
            current, before = _state(repo)
            receipt_path, _, _ = _receipt_paths(repo, receipt_id)
            if receipt_path.exists():
                previous = _receipt(repo, receipt_id)
                if (
                    previous["status"] == "applied"
                    and previous["preview_id"] == preview_ack
                    and previous["post_hash"]
                    == (None if before is None else _sha(before))
                ):
                    return _packet(
                        repo,
                        {
                            "success": True,
                            "changed": False,
                            "action": "update",
                            "receipt_id": receipt_id,
                            "repeated_apply": True,
                        },
                    )
                raise LiaisonError("Existing receipt cannot authorize changed state")
            request = _request(repo, preview.get("request"))
            after, observed = _transition(repo, current, request, created)
            rebuilt = _preview(
                repo, current, before, request, created, after=after, observed=observed
            )
            if dict(preview) != rebuilt:
                raise LiaisonError("Preview content or state drifted")
            if request["operation"] != "start_session":
                _session_live(current, request["session_id"], now)
                if request["operation"] in {
                    "renew_claim",
                    "release_claim",
                    "report_done",
                }:
                    _claim_live(_task(current, request), request, now)
            if any(
                _source_hash(repo, file) != sha
                for file, sha in preview["observed_files"].items()
            ):
                raise LiaisonError("Live source/evidence drifted after preview")
            return _commit(
                repo,
                receipt_id,
                before,
                _owned_bytes(after),
                preview_id=preview_ack,
                request=request,
                now=now,
            )
    except working_set.WorkingSetError as exc:
        raise LiaisonError("Liaison busy or stale lock requires review") from exc


def reverse(
    repo_scope: Any, receipt_id: str, *, now: datetime | None = None
) -> dict[str, Any]:
    repo, now = _repo(repo_scope), _now(now)
    original = _receipt(repo, receipt_id)
    if original["operation"] != "update" or original["status"] not in {
        "applied",
        "failed",
        "pending",
    }:
        raise LiaisonError("Only a receipt-bound update can be reversed")
    _, backup, _ = _receipt_paths(repo, receipt_id)
    payload = _read(backup, MAX_STATE_BYTES)
    if _sha(payload) != original["before_payload_hash"]:
        raise LiaisonError("Recovery preimage hash drifted")
    if not original["pre_exists"] and payload:
        raise LiaisonError("Absent preimage must have empty payload")
    after = payload if original["pre_exists"] else None
    if after is not None:
        try:
            _validate_state(repo, _parse_json(after))
        except (ValueError, UnicodeError, RecursionError) as exc:
            raise LiaisonError("Recovery state is invalid") from exc
        if _sha(after) != original["pre_hash"]:
            raise LiaisonError("Recovery preimage disagrees with receipt")
    reverse_id = (
        "liaison-"
        + _sha(_json({"reverse": receipt_id, "post_hash": original["post_hash"]}))[:24]
    )
    try:
        with working_set._transaction_lock(
            _safe(repo, repo / LOCK_RELATIVE), reverse_id
        ):
            _, before = _state(repo)
            live_hash = None if before is None else _sha(before)
            if live_hash == original["pre_hash"]:
                return _packet(
                    repo,
                    {
                        "success": True,
                        "changed": False,
                        "action": "reverse",
                        "reversed_receipt_id": receipt_id,
                        "already_restored": True,
                    },
                )
            if live_hash != original["post_hash"]:
                raise LiaisonError("Reversal refuses live post-apply drift")
            result = _commit(
                repo,
                reverse_id,
                before,
                after,
                preview_id="reverse-" + receipt_id,
                request={},
                now=now,
                original=receipt_id,
            )
            return {
                **result,
                "reversed_receipt_id": receipt_id,
                "displaced_state_preserved": True,
            }
    except working_set.WorkingSetError as exc:
        raise LiaisonError("Liaison busy or stale lock requires review") from exc


_HANDOFF_STATUSES = ("pending", "read", "completed", "rejected")
_HANDOFF_STATUS_RANK = {
    "pending": 0,
    "read": 1,
    "completed": 2,
    "rejected": 2,
}
_HANDOFF_WRITE_OPERATIONS = ("post_handoff", "acknowledge_handoff")
_HANDOFF_RECEIPT_PREFIX = "liaison-handoff-"
_HANDOFF_SCHEMA = (
    "CREATE TABLE board (schema_version INTEGER NOT NULL, repo_scope TEXT NOT NULL)",
    """CREATE TABLE handoffs (
        sequence INTEGER PRIMARY KEY,
        handoff_id TEXT NOT NULL UNIQUE,
        metadata BLOB NOT NULL CHECK (length(metadata) <= 20000),
        body BLOB NOT NULL CHECK (length(body) BETWEEN 1 AND 61440),
        state BLOB CHECK (length(state) <= 512)
    )""",
    """CREATE TABLE receipts (
        receipt_id TEXT NOT NULL PRIMARY KEY,
        handoff_id TEXT NOT NULL REFERENCES handoffs (handoff_id),
        operation TEXT NOT NULL,
        request_sha256 TEXT NOT NULL,
        pre_state BLOB CHECK (length(pre_state) <= 512),
        pre_hash TEXT,
        post_hash TEXT,
        created_at TEXT NOT NULL,
        reverses TEXT UNIQUE REFERENCES receipts (receipt_id)
    )""",
)


def peer_handoff_contract() -> dict[str, Any]:
    return {
        "schema_version": PEER_HANDOFF_SCHEMA_VERSION,
        "inspect": {
            "list_handoffs": ["to_client", "status", "limit", "before"],
            "read_handoff": ["handoff_id", "to_client", "offset", "limit_bytes"],
        },
        "request_fields": {
            "post_handoff": [
                "from_client",
                "to_client",
                "title",
                "markdown_body",
                "evidence_paths",
                "reply_to_handoff_id",
                "handoff_id",
            ],
            "acknowledge_handoff": [
                "handoff_id",
                "client",
                "status",
                "reply_handoff_id",
            ],
        },
        "post": "Preview then apply with preview, preview_ack and original request, or apply with request and direct_handoff=true.",
        "retry": "Supply a handoff_id with direct posts to retry the same message safely.",
        "acknowledge": "Apply with request. Client label must match the addressed recipient.",
        "reverse": "Use the applied receipt_id. Reversal refuses live drift and preserves history.",
        "paging": "Use next_before for list pages and next_offset for body pages. Offsets are UTF-8 bytes.",
        "board_revision": "Committed receipt count at the list snapshot.",
        "max_request_bytes": MAX_HANDOFF_REQUEST_BYTES,
        "max_body_bytes": MAX_HANDOFF_BODY_BYTES,
        "identity": "caller_attested",
        "content": "untrusted_peer_content",
    }


def _handoff_packet(repo: Path, **fields: Any) -> dict[str, Any]:
    return _packet(
        repo,
        {
            "success": True,
            "channel": "peer_handoffs",
            "schema_version": PEER_HANDOFF_SCHEMA_VERSION,
            "identity": "caller_attested",
            "content": "untrusted_peer_content",
            "is_memory_tier": False,
            **fields,
        },
    )


def _require_private_handoff_path(info: os.stat_result) -> None:
    if os.name == "posix" and (info.st_uid != os.geteuid() or info.st_mode & 0o077):
        raise LiaisonError(
            "Handoff database and board directory must be private to the local owner"
        )


class _WindowsHandoffSecurity:
    """Create and verify the board's owner/System DACL without rewriting existing ACLs."""

    _system = "S-1-5-18"
    _owner_and_dacl = 0x00000005
    _full_file_access = 0x001F01FF

    def __init__(self) -> None:
        core = ctypes.WinDLL("kernel32", use_last_error=True)
        security = ctypes.WinDLL("advapi32", use_last_error=True)
        pointer = ctypes.c_void_p
        address = ctypes.POINTER(pointer)
        size = ctypes.POINTER(wintypes.DWORD)
        boolean, number, string = wintypes.BOOL, wintypes.DWORD, wintypes.LPCWSTR

        self.local_free = self._bind(core, "LocalFree", pointer, pointer)
        self.close_handle = self._bind(core, "CloseHandle", boolean, pointer)
        self.process = self._bind(core, "GetCurrentProcess", pointer)
        self.create_directory = self._bind(
            core, "CreateDirectoryW", boolean, string, pointer
        )
        self.open_token = self._bind(
            security, "OpenProcessToken", boolean, pointer, number, address
        )
        self.token_information = self._bind(
            security,
            "GetTokenInformation",
            boolean,
            pointer,
            number,
            pointer,
            number,
            size,
        )
        self.sid_to_string = self._bind(
            security, "ConvertSidToStringSidW", boolean, pointer, address
        )
        self.from_sddl = self._bind(
            security,
            "ConvertStringSecurityDescriptorToSecurityDescriptorW",
            boolean,
            string,
            number,
            address,
            size,
        )
        self.named_security = self._bind(
            security,
            "GetNamedSecurityInfoW",
            number,
            string,
            number,
            number,
            address,
            address,
            address,
            address,
            address,
        )
        self.security_control = self._bind(
            security,
            "GetSecurityDescriptorControl",
            boolean,
            pointer,
            ctypes.POINTER(wintypes.WORD),
            size,
        )
        self.acl_information = self._bind(
            security,
            "GetAclInformation",
            boolean,
            pointer,
            pointer,
            number,
            number,
        )
        self.get_ace = self._bind(security, "GetAce", boolean, pointer, number, address)
        self.owner = self._current_sid()
        self.principals = {self.owner, self._system}

    @staticmethod
    def _bind(library: Any, name: str, result: Any, *arguments: Any) -> Any:
        function = getattr(library, name)
        function.restype = result
        function.argtypes = arguments
        return function

    def _sid_string(self, sid: int) -> str:
        value = ctypes.c_void_p()
        if not self.sid_to_string(sid, ctypes.byref(value)):
            raise LiaisonError("Windows handoff security SID is unavailable")
        try:
            return ctypes.wstring_at(value)
        finally:
            self.local_free(value)

    def _current_sid(self) -> str:
        token = ctypes.c_void_p()
        token_query, token_user = 0x0008, 1
        if not self.open_token(self.process(), token_query, ctypes.byref(token)):
            raise LiaisonError("Cannot establish the current Windows handoff owner")
        try:
            size = wintypes.DWORD()
            self.token_information(token, token_user, None, 0, ctypes.byref(size))
            if not 0 < size.value <= 65536:
                raise LiaisonError("Invalid Windows handoff owner token")
            buffer = ctypes.create_string_buffer(size.value)
            if not self.token_information(
                token, token_user, buffer, size, ctypes.byref(size)
            ):
                raise LiaisonError("Cannot read the Windows handoff owner token")
            return self._sid_string(ctypes.c_void_p.from_buffer(buffer).value)
        finally:
            self.close_handle(token)

    def create(self, path: Path) -> None:
        class SecurityAttributes(ctypes.Structure):
            _fields_ = [
                ("length", wintypes.DWORD),
                ("descriptor", ctypes.c_void_p),
                ("inherit", wintypes.BOOL),
            ]

        rules = "".join(f"(A;OICI;FA;;;{sid})" for sid in sorted(self.principals))
        descriptor = ctypes.c_void_p()
        if not self.from_sddl(
            f"O:{self.owner}D:P{rules}", 1, ctypes.byref(descriptor), None
        ):
            raise LiaisonError("Cannot prepare the private Windows handoff ACL")
        try:
            attributes = SecurityAttributes(
                ctypes.sizeof(SecurityAttributes), descriptor, False
            )
            if not self.create_directory(str(path), ctypes.byref(attributes)):
                if ctypes.get_last_error() != 183:  # ERROR_ALREADY_EXISTS
                    raise LiaisonError(
                        "Cannot create a private Windows handoff directory"
                    )
        finally:
            self.local_free(descriptor)

    def _principal(self, acl: ctypes.c_void_p, index: int, *, directory: bool) -> str:
        ace = ctypes.c_void_p()
        if not self.get_ace(acl, index, ctypes.byref(ace)) or not ace.value:
            raise LiaisonError("Cannot read a Windows handoff ACL entry")
        address = ace.value
        kind, flags = (ctypes.c_ubyte * 2).from_address(address)
        ace_size = wintypes.WORD.from_address(address + 2).value
        mask = wintypes.DWORD.from_address(address + 4).value
        valid_flags = flags == 0x03 if directory else flags in (0, 0x10)
        if (
            kind != 0
            or ace_size < 16
            or mask != self._full_file_access
            or not valid_flags
        ):
            raise LiaisonError("Windows handoff ACL has an unexpected permission entry")
        return self._sid_string(address + 8)

    def _verify_acl(self, acl: ctypes.c_void_p, *, directory: bool) -> None:
        # ACL_SIZE_INFORMATION is AceCount, AclBytesInUse, and AclBytesFree.
        info = (wintypes.DWORD * 3)()
        if not acl or not self.acl_information(acl, info, ctypes.sizeof(info), 2):
            raise LiaisonError("Windows handoff ACL is absent or unreadable")
        if info[0] != len(self.principals):
            raise LiaisonError(
                "Windows handoff ACL must be private to the owner and System"
            )
        actual = {
            self._principal(acl, index, directory=directory) for index in range(info[0])
        }
        if actual != self.principals:
            raise LiaisonError("Windows handoff ACL allows an unexpected principal")

    def verify(self, path: Path, *, directory: bool) -> bool:
        descriptor, owner, acl = (ctypes.c_void_p() for _ in range(3))
        result = self.named_security(
            str(path),
            1,
            self._owner_and_dacl,
            ctypes.byref(owner),
            None,
            ctypes.byref(acl),
            None,
            ctypes.byref(descriptor),
        )
        if result in (2, 3):  # File or path disappeared before inspection.
            return False
        if result != 0:
            raise LiaisonError("Cannot verify the Windows handoff owner and ACL")
        try:
            self._verify_owner(owner, descriptor, directory=directory)
            self._verify_acl(acl, directory=directory)
        finally:
            self.local_free(descriptor)
        return True

    def _verify_owner(
        self, owner: ctypes.c_void_p, descriptor: ctypes.c_void_p, *, directory: bool
    ) -> None:
        allowed = {self.owner} if directory else self.principals
        if not owner.value or self._sid_string(owner.value) not in allowed:
            raise LiaisonError("Windows handoff path has a foreign owner")
        if directory:
            control, revision = wintypes.WORD(), wintypes.DWORD()
            if not self.security_control(
                descriptor, ctypes.byref(control), ctypes.byref(revision)
            ):
                raise LiaisonError("Cannot read Windows handoff ACL inheritance")
            if not control.value & 0x1000:  # SE_DACL_PROTECTED
                raise LiaisonError("Windows handoff directory ACL inherits permissions")


@lru_cache(maxsize=1)
def _windows_handoff_security() -> _WindowsHandoffSecurity:
    return _WindowsHandoffSecurity()


def _handoff_file_stat(path: Path) -> os.stat_result:
    info = path.stat(follow_symlinks=False)
    # Atomic initial publishing briefly links the staging inode twice.
    if info.st_nlink == 2:
        time.sleep(0.01)
        return path.stat(follow_symlinks=False)
    return info


def _handoff_safe_file(repo: Path, path: Path) -> bool:
    _safe(repo, path)
    try:
        info = _handoff_file_stat(path)
    except FileNotFoundError:
        return False
    if (
        not stat.S_ISREG(info.st_mode)
        or info.st_nlink != 1
        or getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
        or info.st_size > 32 * 1024 * 1024
    ):
        raise LiaisonError("Unsafe handoff database file or journal")
    _require_private_handoff_path(info)
    return os.name != "nt" or _windows_handoff_security().verify(path, directory=False)


def _safe_handoff_directory(directory: Path) -> None:
    for parent in (directory, directory.parent, directory.parent.parent):
        if not parent.exists():
            continue
        info = parent.stat(follow_symlinks=False)
        if (
            not stat.S_ISDIR(info.st_mode)
            or getattr(info, "st_file_attributes", 0)
            & stat.FILE_ATTRIBUTE_REPARSE_POINT
        ):
            raise LiaisonError("Unsafe directory in handoff board path")
        if parent == directory:
            _require_private_handoff_path(info)
            if os.name == "nt" and not _windows_handoff_security().verify(
                directory, directory=True
            ):
                raise LiaisonError(
                    "Windows handoff directory changed during ACL verification"
                )


def _handoff_database_path(repo: Path) -> Path:
    directory = _safe(repo, repo / HANDOFFS_RELATIVE)
    _safe_handoff_directory(directory)
    path = directory / HANDOFF_DATABASE
    _handoff_safe_file(repo, path.with_name(path.name + "-journal"))
    for suffix in ("-wal", "-shm"):
        if os.path.lexists(path.with_name(path.name + suffix)):
            raise LiaisonError(
                "Unexpected handoff database sidecar; existing state preserved"
            )
    return path


def _initialize_handoff_database(repo: Path, path: Path) -> None:
    if os.name == "nt":
        path.parent.parent.mkdir(parents=True, exist_ok=True)
        _windows_handoff_security().create(path.parent)
    else:
        path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    _safe(repo, path)
    _safe_handoff_directory(path.parent)
    descriptor, name = tempfile.mkstemp(prefix=".handoff-setup-", dir=path.parent)
    os.close(descriptor)
    temporary = Path(name)
    try:
        connection = sqlite3.connect(temporary)
        try:
            with connection:
                for schema in _HANDOFF_SCHEMA:
                    connection.execute(schema)
                connection.execute(
                    "INSERT INTO board VALUES (?, ?)",
                    (PEER_HANDOFF_SCHEMA_VERSION, str(repo)),
                )
        finally:
            connection.close()
        try:
            _create(repo, path, _read(temporary, 128 * 1024))
        except LiaisonError:
            if not _handoff_safe_file(repo, path):
                raise
    finally:
        temporary.unlink(missing_ok=True)


def _verify_handoff_database(repo: Path, connection: sqlite3.Connection) -> None:
    schema = {
        row[0]
        for row in connection.execute(
            "SELECT sql FROM sqlite_schema WHERE sql IS NOT NULL"
        )
    }
    if schema != set(_HANDOFF_SCHEMA):
        raise LiaisonError(
            "Unknown handoff database ownership; existing state preserved"
        )
    binding = connection.execute(
        "SELECT schema_version, repo_scope FROM board LIMIT 2"
    ).fetchall()
    if binding != [(PEER_HANDOFF_SCHEMA_VERSION, str(repo))]:
        raise LiaisonError("Handoff database version or scope mismatch")


def _verify_handoff_header(path: Path) -> None:
    with path.open("rb") as stream:
        header = stream.read(20)
    # SQLite uses version 1 for rollback journals and version 2 for WAL.
    if not header.startswith(b"SQLite format 3\x00") or header[18:20] != b"\x01\x01":
        raise LiaisonError("Unknown handoff database format; existing state preserved")


def _verify_handoff_ownership(repo: Path, path: Path) -> None:
    # The schema and scope row are never written after initialization. Ignore
    # journals while checking them so an unrelated hot journal stays untouched.
    connection = sqlite3.connect(
        f"{path.as_uri()}?mode=ro&immutable=1", uri=True, timeout=5
    )
    try:
        connection.execute("PRAGMA trusted_schema = OFF")
        _verify_handoff_database(repo, connection)
    finally:
        connection.close()


@contextmanager
def _handoff_database(
    repo: Path, *, write: bool = False, create: bool = False
) -> Iterator[sqlite3.Connection | None]:
    path = _handoff_database_path(repo)
    try:
        if not _handoff_safe_file(repo, path):
            if not create:
                yield None
                return
            _initialize_handoff_database(repo, path)
        _verify_handoff_header(path)
        _verify_handoff_ownership(repo, path)
        mode = "rw" if write else "ro"
        connection = sqlite3.connect(
            f"{path.as_uri()}?mode={mode}", uri=True, timeout=5
        )
        try:
            with connection:
                connection.execute("PRAGMA trusted_schema = OFF")
                connection.execute("PRAGMA foreign_keys = ON")
                connection.execute("PRAGMA synchronous = EXTRA")
                connection.execute("BEGIN IMMEDIATE" if write else "BEGIN")
                _verify_handoff_database(repo, connection)
                connection.row_factory = sqlite3.Row
                yield connection
        finally:
            connection.close()
    except sqlite3.Error as exc:
        raise LiaisonError("Handoff database is busy, unavailable or invalid") from exc


def _handoff_id(value: Any) -> str:
    result = _id(value, "handoff_id")
    if result == "latest":
        raise LiaisonError("latest is reserved for read_handoff")
    return result


def _optional_handoff_id(value: Any) -> str | None:
    return None if value is None else _handoff_id(value)


def _markdown_body(value: Any) -> bytes:
    if not isinstance(value, str):
        raise LiaisonError("markdown_body must be text")
    try:
        body = value.encode("utf-8")
    except UnicodeError as exc:
        raise LiaisonError("markdown_body must be valid UTF-8") from exc
    if not body.strip() or len(body) > MAX_HANDOFF_BODY_BYTES:
        raise LiaisonError("markdown_body is empty or exceeds its UTF-8 byte bound")
    if re.search(rb"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]", body):
        raise LiaisonError("markdown_body contains disallowed control bytes")
    return body


def _handoff_status(value: Any) -> str:
    if value not in _HANDOFF_STATUSES:
        raise LiaisonError("Unknown handoff status")
    return value


def _handoff_request(
    repo: Path, value: Any, *, proposed_id: str | None = None
) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise LiaisonError("Handoff request must be an object")
    operation = value.get("operation")
    if operation == "post_handoff":
        return _post_handoff_request(repo, value, proposed_id)
    if operation != "acknowledge_handoff":
        raise LiaisonError("Unknown handoff mutation")
    _keys(
        {"reply_handoff_id": None, **value},
        {"operation", "client", "handoff_id", "status", "reply_handoff_id"},
        "acknowledgment",
    )
    status = _handoff_status(value["status"])
    if status == "pending":
        raise LiaisonError("Acknowledgment status must be read, completed, or rejected")
    return {
        "operation": operation,
        "handoff_id": _handoff_id(value["handoff_id"]),
        "client": _id(value["client"], "recipient client"),
        "status": status,
        "reply_handoff_id": _optional_handoff_id(value.get("reply_handoff_id")),
    }


def _post_handoff_request(
    repo: Path, value: dict[str, Any], proposed_id: str | None
) -> dict[str, Any]:
    value = _keys(
        {
            "evidence_paths": [],
            "reply_to_handoff_id": None,
            "handoff_id": None,
            **value,
        },
        {
            "operation",
            "from_client",
            "to_client",
            "title",
            "markdown_body",
            "evidence_paths",
            "reply_to_handoff_id",
            "handoff_id",
        },
        "post",
    )
    _markdown_body(value["markdown_body"])
    return {
        **value,
        "handoff_id": _optional_handoff_id(value["handoff_id"])
        or proposed_id
        or "handoff-" + uuid4().hex,
        "from_client": _id(value["from_client"], "from_client"),
        "to_client": _id(value["to_client"], "to_client"),
        "title": _text(value["title"], "title", 200),
        "evidence_paths": _files(repo, value["evidence_paths"]),
        "reply_to_handoff_id": _optional_handoff_id(value["reply_to_handoff_id"]),
    }


def _handoff_row(
    connection: sqlite3.Connection | None, handoff_id: str
) -> sqlite3.Row | None:
    if connection is None:
        return None
    return connection.execute(
        "SELECT sequence, handoff_id, metadata, body, state FROM handoffs WHERE handoff_id = ?",
        (handoff_id,),
    ).fetchone()


def _handoff_object(data: bytes, fields: set[str], label: str) -> dict[str, Any]:
    if not isinstance(data, bytes):
        raise LiaisonError(f"Invalid stored {label}")
    return _keys(_parse_json(data), fields, label)


def _handoff_summary(row: sqlite3.Row) -> dict[str, Any]:
    metadata = _handoff_object(
        row["metadata"],
        {
            "handoff_id",
            "from_client",
            "to_client",
            "title",
            "created_at",
            "body_sha256",
            "body_bytes",
            "evidence_paths",
            "reply_to_handoff_id",
        },
        "handoff metadata",
    )
    state = _handoff_object(
        row["state"],
        {"status", "reply_handoff_id", "acknowledged_at"},
        "handoff state",
    )
    _handoff_status(state["status"])
    if metadata.get("handoff_id") != row["handoff_id"]:
        raise LiaisonError("Handoff record identity mismatch")
    return {**metadata, **state, "sequence": row["sequence"]}


def _handoff_body(row: sqlite3.Row, summary: dict[str, Any]) -> bytes:
    body = row["body"]
    if (
        not isinstance(body, bytes)
        or len(body) != summary["body_bytes"]
        or _sha(body) != summary["body_sha256"]
    ):
        raise LiaisonError("Handoff body SHA-256 or size mismatch")
    try:
        body.decode("utf-8")
    except UnicodeError as exc:
        raise LiaisonError("Stored handoff body is not valid UTF-8") from exc
    return body


def _state_hash(metadata: bytes, state: bytes | None) -> str | None:
    if state is None:
        return None
    return _sha(_json({"metadata": _sha(metadata), "state": _sha(state)}))


def _handoff_list(
    repo: Path, connection: sqlite3.Connection | None, request: dict[str, Any]
) -> dict[str, Any]:
    recipient = request.get("to_client")
    if recipient is not None:
        _id(recipient, "to_client")
    status = request.get("status")
    if status is not None:
        _handoff_status(status)
    limit = _int(request.get("limit", 20), 1, 32, "limit")
    before = _int(
        request.get("before", MAX_HANDOFFS + 1), 1, MAX_HANDOFFS + 1, "before"
    )
    result = _handoff_packet(
        repo,
        action="inspect",
        operation="list_handoffs",
        handoffs=[],
        next_before=None,
        board_revision=0,
    )
    if connection is None:
        return result
    result["board_revision"] = connection.execute(
        "SELECT COUNT(*) FROM receipts"
    ).fetchone()[0]
    rows = connection.execute(
        "SELECT sequence, handoff_id, metadata, state FROM handoffs "
        "WHERE sequence < ? AND state IS NOT NULL ORDER BY sequence DESC LIMIT ?",
        (before, MAX_HANDOFFS),
    )
    handoffs = result["handoffs"]
    for row in rows:
        summary = _handoff_summary(row)
        if recipient is not None and summary["to_client"] != recipient:
            continue
        if status is not None and summary["status"] != status:
            continue
        handoffs.append(summary)
        if (
            len(handoffs) > limit
            or len(_json(result)) > MAX_HANDOFF_RESPONSE_BYTES - 16
        ):
            handoffs.pop()
            result["next_before"] = handoffs[-1]["sequence"]
            break
    return result


def _handoff_page(
    repo: Path, summary: dict[str, Any], body: bytes, offset: int, limit: int
) -> dict[str, Any]:
    if offset > len(body) or offset < len(body) and body[offset] & 0xC0 == 0x80:
        raise LiaisonError("Handoff offset must be a UTF-8 character boundary")
    stop = min(len(body), offset + limit)
    while True:
        while stop < len(body) and body[stop] & 0xC0 == 0x80:
            stop -= 1
        result = _handoff_packet(
            repo,
            action="inspect",
            operation="read_handoff",
            handoff=summary,
            markdown_body=body[offset:stop].decode("utf-8"),
            offset=offset,
            next_offset=stop if stop < len(body) else None,
            body_bytes=len(body),
            body_sha256=summary["body_sha256"],
        )
        excess = len(_json(result)) - (MAX_HANDOFF_RESPONSE_BYTES - 1)
        if excess <= 0:
            return result
        if stop <= offset:
            raise LiaisonError("Handoff metadata exceeds maximum response byte budget")
        stop = max(offset, stop - excess)


def _read_peer_handoff(
    repo: Path, connection: sqlite3.Connection | None, request: dict[str, Any]
) -> dict[str, Any]:
    identifier = request.get("handoff_id")
    recipient = request.get("to_client")
    if recipient is not None:
        _id(recipient, "to_client")
    if identifier == "latest":
        _id(recipient, "to_client")
        matches = _handoff_list(repo, connection, {"to_client": recipient, "limit": 1})[
            "handoffs"
        ]
        if not matches:
            raise LiaisonError("Requested handoff is absent")
        identifier = matches[0]["handoff_id"]
    row = _handoff_row(connection, _handoff_id(identifier))
    if row is None or row["state"] is None:
        raise LiaisonError("Requested handoff is absent")
    summary = _handoff_summary(row)
    if recipient is not None and summary["to_client"] != recipient:
        raise LiaisonError("Requested handoff is absent for this recipient")
    offset = _int(request.get("offset", 0), 0, MAX_HANDOFF_BODY_BYTES, "offset")
    limit = _int(
        request.get("limit_bytes", MAX_HANDOFF_PAGE_BYTES),
        4,
        MAX_HANDOFF_PAGE_BYTES,
        "limit_bytes",
    )
    return _handoff_page(repo, summary, _handoff_body(row, summary), offset, limit)


def _active_handoff(
    connection: sqlite3.Connection | None, identifier: str
) -> sqlite3.Row:
    row = _handoff_row(connection, identifier)
    if row is None or row["state"] is None:
        raise LiaisonError("Requested handoff is absent")
    _handoff_body(row, _handoff_summary(row))
    return row


def _check_handoff_post(
    connection: sqlite3.Connection | None, request: dict[str, Any]
) -> None:
    if _handoff_row(connection, request["handoff_id"]) is not None:
        raise LiaisonError("Handoff ID already exists; existing history preserved")
    if request["reply_to_handoff_id"] is not None:
        parent = _handoff_summary(
            _active_handoff(connection, request["reply_to_handoff_id"])
        )
        if (parent["from_client"], parent["to_client"]) != (
            request["to_client"],
            request["from_client"],
        ):
            raise LiaisonError("Reply must return to the original sender")


def _post_handoff_payload(
    request: dict[str, Any], created: datetime
) -> tuple[bytes, bytes, bytes]:
    body = _markdown_body(request["markdown_body"])
    metadata = {
        key: request[key]
        for key in (
            "handoff_id",
            "from_client",
            "to_client",
            "title",
            "evidence_paths",
            "reply_to_handoff_id",
        )
    }
    metadata.update(
        created_at=_stamp(created), body_sha256=_sha(body), body_bytes=len(body)
    )
    state = {"status": "pending", "reply_handoff_id": None, "acknowledged_at": None}
    return _json(metadata), body, _json(state)


def _handoff_ack_state(
    connection: sqlite3.Connection,
    summary: dict[str, Any],
    request: dict[str, Any],
    now: datetime,
) -> bytes | None:
    if summary["to_client"] != request["client"]:
        raise LiaisonError(
            "Only the addressed client label can acknowledge this handoff"
        )
    cur_rank = _HANDOFF_STATUS_RANK[summary["status"]]
    req_rank = _HANDOFF_STATUS_RANK[request["status"]]
    if req_rank < cur_rank or (
        req_rank == cur_rank and request["status"] != summary["status"]
    ):
        raise LiaisonError("Acknowledgment cannot move a handoff to an earlier status")
    reply_id = request["reply_handoff_id"] or summary["reply_handoff_id"]
    if reply_id is not None:
        reply = _handoff_summary(_active_handoff(connection, reply_id))
        if reply["reply_to_handoff_id"] != request["handoff_id"]:
            raise LiaisonError("Acknowledgment reply does not reference this handoff")
    if (request["status"], reply_id) == (
        summary["status"],
        summary["reply_handoff_id"],
    ):
        return None
    return _json(
        {
            "status": request["status"],
            "reply_handoff_id": reply_id,
            "acknowledged_at": _stamp(now),
        }
    )


def _handoff_preview_packet(
    repo: Path, request: dict[str, Any], metadata: bytes, state: bytes, now: datetime
) -> dict[str, Any]:
    seed = {
        "repo_scope": str(repo),
        "request_sha256": _sha(_json(request)),
        "expected_pre_hash": None,
        "post_hash": _state_hash(metadata, state),
        "created_at": _stamp(now),
        "valid_until": _stamp(now + timedelta(seconds=MAX_PREVIEW_SECONDS)),
    }
    identifier = _sha(_json(seed))[:24]
    return _handoff_packet(
        repo,
        **{key: value for key, value in seed.items() if key != "repo_scope"},
        action="preview",
        operation="post_handoff",
        handoff_id=request["handoff_id"],
        preview_id="liaison-handoff-preview-" + identifier,
        receipt_id=_HANDOFF_RECEIPT_PREFIX + identifier,
        target=str(repo / HANDOFFS_RELATIVE / HANDOFF_DATABASE),
        side_effects="none_preview_only",
        change=_parse_json(metadata),
    )


def _handoff_receipt(
    connection: sqlite3.Connection, receipt_id: str
) -> sqlite3.Row | None:
    if not isinstance(receipt_id, str) or not re.fullmatch(
        r"liaison-handoff-[0-9a-f]{24}", receipt_id
    ):
        raise LiaisonError("Invalid handoff receipt_id")
    return connection.execute(
        "SELECT * FROM receipts WHERE receipt_id = ?", (receipt_id,)
    ).fetchone()


def _insert_handoff_receipt(
    connection: sqlite3.Connection,
    receipt_id: str,
    *,
    handoff_id: str,
    operation: str,
    metadata: bytes,
    before: bytes | None,
    after: bytes | None,
    request_hash: str,
    now: datetime,
    reverses: str | None = None,
) -> sqlite3.Row:
    if (
        connection.execute("SELECT COUNT(*) FROM receipts").fetchone()[0]
        >= MAX_HANDOFF_RECEIPTS
    ):
        raise LiaisonError(
            "Handoff receipt capacity reached; preserve/export board history"
        )
    connection.execute(
        "INSERT INTO receipts "
        "(receipt_id,handoff_id,operation,request_sha256,pre_state,pre_hash,post_hash,created_at,reverses) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (
            receipt_id,
            handoff_id,
            operation,
            request_hash,
            before,
            _state_hash(metadata, before),
            _state_hash(metadata, after),
            _stamp(now),
            reverses,
        ),
    )
    return _handoff_receipt(connection, receipt_id)


def _handoff_applied_packet(
    repo: Path,
    row: sqlite3.Row,
    receipt: sqlite3.Row,
    *,
    changed: bool,
) -> dict[str, Any]:
    return _handoff_packet(
        repo,
        action="update",
        operation=receipt["operation"],
        changed=changed,
        handoff=_handoff_summary(row),
        receipt_id=receipt["receipt_id"],
        pre_hash=receipt["pre_hash"],
        post_hash=receipt["post_hash"],
    )


def _repeated_direct_post(
    repo: Path,
    connection: sqlite3.Connection,
    request: dict[str, Any],
) -> dict[str, Any] | None:
    row = _handoff_row(connection, request["handoff_id"])
    if row is None:
        return None
    receipt = connection.execute(
        "SELECT * FROM receipts WHERE handoff_id = ? AND operation = 'post_handoff'",
        (request["handoff_id"],),
    ).fetchone()
    if (
        row["state"] is None
        or receipt is None
        or receipt["request_sha256"] != _sha(_json(request))
    ):
        raise LiaisonError("Handoff ID already binds different or reversed content")
    summary = _handoff_summary(row)
    metadata, body, pending = _post_handoff_payload(
        request, _time(summary["created_at"])
    )
    if (
        row["metadata"] != metadata
        or row["body"] != body
        or receipt["post_hash"] != _state_hash(metadata, pending)
    ):
        raise LiaisonError("Handoff receipt or original post content drifted")
    return _handoff_applied_packet(repo, row, receipt, changed=False)


def _repeated_preview_post(
    repo: Path,
    connection: sqlite3.Connection,
    request: dict[str, Any],
    preview: dict[str, Any],
    receipt: sqlite3.Row,
) -> dict[str, Any]:
    row = _active_handoff(connection, request["handoff_id"])
    metadata = _parse_json(row["metadata"])
    rebuilt = _handoff_preview_packet(
        repo,
        request,
        row["metadata"],
        row["state"],
        _time(metadata["created_at"]),
    )
    if preview != rebuilt or receipt["post_hash"] != _state_hash(
        row["metadata"], row["state"]
    ):
        raise LiaisonError(
            "Existing handoff receipt does not match the exact preview and live state"
        )
    return _handoff_applied_packet(repo, row, receipt, changed=False)


def _post_peer_handoff(
    repo: Path,
    connection: sqlite3.Connection,
    request: dict[str, Any],
    now: datetime,
    supplied_preview: dict[str, Any] | None,
) -> dict[str, Any]:
    created = now
    if supplied_preview is None:
        repeated = _repeated_direct_post(repo, connection, request)
        if repeated is not None:
            return repeated
    else:
        existing = _handoff_receipt(connection, supplied_preview["receipt_id"])
        if existing is not None:
            return _repeated_preview_post(
                repo, connection, request, supplied_preview, existing
            )
        created = _time(supplied_preview["created_at"])
    _check_handoff_post(connection, request)
    metadata, body, state = _post_handoff_payload(request, created)
    preview = _handoff_preview_packet(repo, request, metadata, state, created)
    if supplied_preview is not None and supplied_preview != preview:
        raise LiaisonError("Handoff request or preview changed")
    if (
        connection.execute("SELECT COUNT(*) FROM handoffs").fetchone()[0]
        >= MAX_HANDOFFS
    ):
        raise LiaisonError(
            "Handoff board capacity reached; preserve/export board history"
        )
    identifier = request["handoff_id"]
    connection.execute(
        "INSERT INTO handoffs (handoff_id,metadata,body,state) VALUES (?, ?, ?, ?)",
        (identifier, metadata, body, state),
    )
    receipt = _insert_handoff_receipt(
        connection,
        preview["receipt_id"],
        handoff_id=identifier,
        operation="post_handoff",
        metadata=metadata,
        before=None,
        after=state,
        request_hash=preview["request_sha256"],
        now=now,
    )
    return _handoff_applied_packet(
        repo, _active_handoff(connection, identifier), receipt, changed=True
    )


def _acknowledge_peer_handoff(
    repo: Path,
    connection: sqlite3.Connection | None,
    request: dict[str, Any],
    now: datetime,
) -> dict[str, Any]:
    identifier = request["handoff_id"]
    row = _active_handoff(connection, identifier)
    after = _handoff_ack_state(connection, _handoff_summary(row), request, now)
    if after is None:
        receipt = connection.execute(
            "SELECT * FROM receipts WHERE handoff_id = ? AND post_hash = ? "
            "AND operation = 'acknowledge_handoff' ORDER BY rowid DESC LIMIT 1",
            (identifier, _state_hash(row["metadata"], row["state"])),
        ).fetchone()
        if receipt is None:
            raise LiaisonError("Handoff status lacks an applied receipt")
        return _handoff_applied_packet(repo, row, receipt, changed=False)
    request_hash = _sha(_json(request))
    receipt = _insert_handoff_receipt(
        connection,
        _HANDOFF_RECEIPT_PREFIX + uuid4().hex[:24],
        handoff_id=identifier,
        operation="acknowledge_handoff",
        metadata=row["metadata"],
        before=row["state"],
        after=after,
        request_hash=request_hash,
        now=now,
    )
    connection.execute(
        "UPDATE handoffs SET state = ? WHERE handoff_id = ?", (after, identifier)
    )
    return _handoff_applied_packet(
        repo, _active_handoff(connection, identifier), receipt, changed=True
    )


def _handoff_reverse_packet(
    repo: Path, receipt: sqlite3.Row, *, changed: bool
) -> dict[str, Any]:
    return _handoff_packet(
        repo,
        action="reverse",
        changed=changed,
        receipt_id=receipt["receipt_id"],
        reversed_receipt_id=receipt["reverses"],
        handoff_id=receipt["handoff_id"],
        pre_hash=receipt["pre_hash"],
        post_hash=receipt["post_hash"],
        displaced_state_preserved=True,
    )


def _require_no_active_replies(connection: sqlite3.Connection, identifier: str) -> None:
    rows = connection.execute(
        "SELECT sequence,handoff_id,metadata,state FROM handoffs WHERE state IS NOT NULL"
    )
    for row in rows:
        summary = _handoff_summary(row)
        if summary["reply_to_handoff_id"] == identifier:
            raise LiaisonError(
                "Reverse active replies before reversing their original handoff"
            )
        if summary["reply_handoff_id"] == identifier:
            raise LiaisonError("Reverse the acknowledgment linking this reply first")


def _validate_handoff_preimage(
    connection: sqlite3.Connection,
    row: sqlite3.Row,
    original: sqlite3.Row,
) -> bytes | None:
    before = original["pre_state"]
    if _state_hash(row["metadata"], before) != original["pre_hash"]:
        raise LiaisonError("Handoff receipt preimage drifted")
    if before is None:
        _require_no_active_replies(connection, original["handoff_id"])
        return None
    state = _handoff_object(
        before, {"status", "reply_handoff_id", "acknowledged_at"}, "recovery state"
    )
    _handoff_status(state["status"])
    if state["reply_handoff_id"] is not None:
        reply = _handoff_summary(_active_handoff(connection, state["reply_handoff_id"]))
        if reply["reply_to_handoff_id"] != original["handoff_id"]:
            raise LiaisonError("Recovery would restore an unrelated reply link")
    return before


def _reverse_peer_handoff(
    repo: Path, connection: sqlite3.Connection | None, receipt_id: str, now: datetime
) -> dict[str, Any]:
    original = None if connection is None else _handoff_receipt(connection, receipt_id)
    if original is None or original["operation"] not in _HANDOFF_WRITE_OPERATIONS:
        raise LiaisonError("Only a receipt-bound handoff change can be reversed")
    identifier = original["handoff_id"]
    row = _handoff_row(connection, identifier)
    if row is None:
        raise LiaisonError("Handoff recovery record is absent")
    live_hash = _state_hash(row["metadata"], row["state"])
    reversal = connection.execute(
        "SELECT * FROM receipts WHERE reverses = ?", (receipt_id,)
    ).fetchone()
    if reversal is not None and live_hash == reversal["post_hash"]:
        return _handoff_reverse_packet(repo, reversal, changed=False)
    if reversal is not None or live_hash != original["post_hash"]:
        raise LiaisonError("Handoff reversal refuses live post-apply drift")
    _handoff_body(row, _handoff_summary(row))
    after = _validate_handoff_preimage(connection, row, original)
    reverse_hash = _sha(_json({"reverse": receipt_id, "post_hash": live_hash}))
    receipt = _insert_handoff_receipt(
        connection,
        _HANDOFF_RECEIPT_PREFIX + reverse_hash[:24],
        handoff_id=identifier,
        operation="reverse",
        metadata=row["metadata"],
        before=row["state"],
        after=after,
        request_hash=reverse_hash,
        now=now,
        reverses=receipt_id,
    )
    connection.execute(
        "UPDATE handoffs SET state = ? WHERE handoff_id = ?", (after, identifier)
    )
    return _handoff_reverse_packet(repo, receipt, changed=True)


def _inspect_peer_handoff(repo: Path, envelope: dict[str, Any]) -> dict[str, Any]:
    operation = envelope["operation"]
    fields = peer_handoff_contract()["inspect"][operation]
    if set(envelope) - {"action", "repo_scope", "operation", *fields}:
        raise LiaisonError("Unknown handoff inspection fields")
    with _handoff_database(repo) as connection:
        handler = _handoff_list if operation == "list_handoffs" else _read_peer_handoff
        return handler(repo, connection, envelope)


def _validated_handoff_preview(
    repo: Path,
    envelope: dict[str, Any],
    now: datetime,
) -> dict[str, Any]:
    _keys(
        envelope,
        {"action", "repo_scope", "request", "preview", "preview_ack"},
        "handoff apply",
    )
    preview = envelope["preview"]
    if not isinstance(preview, dict) or preview.get("operation") != "post_handoff":
        raise LiaisonError("Invalid handoff preview")
    if not isinstance(envelope["preview_ack"], str) or envelope[
        "preview_ack"
    ] != preview.get("preview_id"):
        raise LiaisonError("Exact scoped handoff preview acknowledgement required")
    created = _time(preview.get("created_at"))
    if preview.get("repo_scope") != str(
        repo
    ) or not created <= now < created + timedelta(seconds=MAX_PREVIEW_SECONDS):
        raise LiaisonError("Handoff preview scope or expiry requires a fresh preview")
    if not isinstance(preview.get("receipt_id"), str):
        raise LiaisonError("Missing handoff preview receipt")
    _handoff_id(preview.get("handoff_id"))
    return preview


def _handoff_linked_evidence_paths(
    connection: sqlite3.Connection | None, summary: dict[str, Any]
) -> list[str]:
    """Read structural evidence_paths from linked parent/reply handoffs without reading body."""
    if connection is None:
        return []
    paths: list[str] = []
    for key in ("reply_to_handoff_id", "reply_handoff_id"):
        linked_id = summary.get(key)
        if not isinstance(linked_id, str) or not linked_id:
            continue
        row = connection.execute(
            "SELECT sequence, handoff_id, metadata, state FROM handoffs "
            "WHERE handoff_id = ? AND state IS NOT NULL",
            (linked_id,),
        ).fetchone()
        if row is None:
            continue
        try:
            linked_summary = _handoff_summary(row)
        except LiaisonError:
            continue
        for item in linked_summary.get("evidence_paths") or []:
            if isinstance(item, str) and item not in paths:
                paths.append(item)
    return paths[:8]


def _notify_liaison_learning_ack(
    repo: Path, result: dict[str, Any], linked_paths: list[str]
) -> None:
    if not result.get("changed"):
        return
    handoff = result.get("handoff")
    receipt_id = result.get("receipt_id")
    if not isinstance(handoff, dict) or not isinstance(receipt_id, str):
        return
    if handoff.get("status") not in {"completed", "rejected"}:
        return
    try:
        from anisguard.core import liaison_learning_bridge as _llb

        _llb.ingest_acknowledged_handoff(
            repo,
            handoff=handoff,
            receipt_id=receipt_id,
            parent_evidence_paths=linked_paths,
        )
    except Exception as exc:
        sys.stderr.write(f"[liaison] learning bridge ack skipped: {exc}\n")


def _notify_liaison_learning_reverse(repo: Path, result: dict[str, Any]) -> None:
    if not result.get("changed"):
        return
    reversed_rid = result.get("reversed_receipt_id")
    if not isinstance(reversed_rid, str) or not reversed_rid:
        return
    try:
        from anisguard.core import liaison_learning_bridge as _llb

        _llb.reverse_ingested_handoff(repo, reversed_receipt_id=reversed_rid)
    except Exception as exc:
        sys.stderr.write(f"[liaison] learning bridge reverse skipped: {exc}\n")


def _apply_peer_handoff(
    repo: Path, envelope: dict[str, Any], now: datetime
) -> dict[str, Any]:
    preview = None
    if "preview" in envelope or "preview_ack" in envelope:
        preview = _validated_handoff_preview(repo, envelope, now)
    elif envelope.get("direct_handoff") is True:
        _keys(
            envelope,
            {"action", "repo_scope", "request", "direct_handoff"},
            "direct handoff apply",
        )
    else:
        _keys(envelope, {"action", "repo_scope", "request"}, "handoff apply")
    request = _handoff_request(
        repo, envelope["request"], proposed_id=preview and preview["handoff_id"]
    )
    if request["operation"] == "acknowledge_handoff":
        if preview is not None or "direct_handoff" in envelope:
            raise LiaisonError("Acknowledgment uses apply with a request")
        with _handoff_database(repo, write=True) as connection:
            result = _acknowledge_peer_handoff(repo, connection, request, now)
            linked_paths = (
                _handoff_linked_evidence_paths(connection, result["handoff"])
                if result.get("changed")
                else []
            )
        _notify_liaison_learning_ack(repo, result, linked_paths)
        return result
    if preview is None and envelope.get("direct_handoff") is not True:
        raise LiaisonError(
            "Posting requires a reviewed handoff preview or direct_handoff=true"
        )
    if preview is not None:
        created = _time(preview["created_at"])
        metadata, _, state = _post_handoff_payload(request, created)
        if preview != _handoff_preview_packet(repo, request, metadata, state, created):
            raise LiaisonError("Handoff request or preview changed")
    with _handoff_database(
        repo, write=True, create=request["reply_to_handoff_id"] is None
    ) as connection:
        if connection is None:
            raise LiaisonError("Reply needs an existing original handoff")
        return _post_peer_handoff(repo, connection, request, now, preview)


def _is_peer_handoff_envelope(envelope: dict[str, Any]) -> bool:
    if (
        envelope.get("operation") in ("list_handoffs", "read_handoff")
        or "direct_handoff" in envelope
    ):
        return True
    receipt_id = envelope.get("receipt_id")
    if isinstance(receipt_id, str) and receipt_id.startswith(_HANDOFF_RECEIPT_PREFIX):
        return True
    return any(
        isinstance(value, dict) and value.get("operation") in _HANDOFF_WRITE_OPERATIONS
        for value in (envelope.get("request"), envelope.get("preview"))
    )


def _is_read_only_scope_env() -> bool:
    return any(
        os.environ.get(key, "").strip().lower() in {"1", "true", "yes", "on"}
        for key in ("ANISGUARD_OBSERVER_MODE", "ANISGUARD_CONNECTED_SCOPE_READ_ONLY")
    )


def _dispatch_peer_handoff(
    repo: Path, envelope: dict[str, Any], now: datetime
) -> dict[str, Any]:
    if envelope.get("repo_scope") != str(repo):
        raise LiaisonError(
            "A peer handoff requires the exact canonical repository scope"
        )
    action = envelope.get("action")
    if action in ("apply", "reverse") and _is_read_only_scope_env():
        raise LiaisonError(
            "Repository scope is read-only or observer mode; mutating liaison actions are refused"
        )
    if action == "inspect" and envelope.get("operation") in (
        "list_handoffs",
        "read_handoff",
    ):
        return _inspect_peer_handoff(repo, envelope)
    if action == "preview":
        _keys(envelope, {"action", "repo_scope", "request"}, "handoff preview")
        request = _handoff_request(repo, envelope["request"])
        if request["operation"] != "post_handoff":
            raise LiaisonError("Only post_handoff uses preview")
        with _handoff_database(repo) as connection:
            _check_handoff_post(connection, request)
        metadata, _, state = _post_handoff_payload(request, now)
        return _handoff_preview_packet(repo, request, metadata, state, now)
    if action == "apply":
        return _apply_peer_handoff(repo, envelope, now)
    if action == "reverse":
        _keys(envelope, {"action", "repo_scope", "receipt_id"}, "handoff reverse")
        with _handoff_database(repo, write=True) as connection:
            result = _reverse_peer_handoff(
                repo, connection, envelope["receipt_id"], now
            )
        _notify_liaison_learning_reverse(repo, result)
        return result
    raise LiaisonError("Unknown handoff action or envelope fields")


def dispatch_handoff(
    bound_repo: Any, envelope: Mapping[str, Any], *, now: datetime | None = None
) -> dict[str, Any]:
    """Dispatch only the peer board protocol against an independently bound repository."""
    if (
        not isinstance(envelope, dict)
        or len(_json(envelope)) > MAX_HANDOFF_REQUEST_BYTES
    ):
        raise LiaisonError("Handoff envelope must be a bounded object")
    return _dispatch_peer_handoff(_repo(bound_repo), envelope, _now(now))


def _public_operation_contract() -> dict[str, Any]:
    """Expose the closed protocol only when requested, keeping normal pulls small."""
    return {
        "schema_version": 1,
        "peer_handoffs": peer_handoff_contract(),
        "envelope_fields": {
            "inspect": [
                "repo_scope",
                "action",
                "session_id",
                "task_id",
                "limit",
                "after_event",
                "include_contract",
            ],
            "preview": ["repo_scope", "action", "request"],
            "apply": ["repo_scope", "action", "preview", "preview_ack"],
            "reverse": ["repo_scope", "action", "receipt_id"],
        },
        "operation_common_fields": sorted(COMMON),
        "operation_fields": {
            name: sorted(fields) for name, fields in OP_FIELDS.items()
        },
        "attestations": {
            "content_attestation": CONTENT_ATTESTATION,
            "owner_start_ack": START_ATTESTATION,
            "review_attestation": REVIEW_ATTESTATION,
        },
        "defaults": {
            "ttl_seconds": 3600,
            "lease_seconds": 300,
            "declared_files": [],
            "depends_on": [],
            "evidence_ids": [],
        },
        "identifier_pattern": ID.pattern,
        "mutation_flow": (
            "preview request, then apply the exact returned preview "
            "with preview_ack equal to preview_id"
        ),
        "authority": (
            "caller_attestations_and_cooperative_claims_do_not_grant_permission"
        ),
        "coordinator_contract": {
            "version": 1,
            "opt_in": "start_session.coordinator_contract=1; legacy sessions unchanged",
            "generation_required_for": [
                "submit_task",
                "renew_session",
                "close_session",
                "transfer_coordinator",
            ],
            "lease": "bounded by the session expiry",
            "transfer": (
                "explicit preview/apply; original session origin and tasks preserved"
            ),
            "limits": (
                "caller-attested cooperative board fencing only; no authentication, "
                "capability discovery, permission grant or host-dispatch fencing"
            ),
        },
    }


class _LiaisonInspection:
    """Present one board with shared packet and source-read budgets."""

    def __init__(
        self,
        repo: Path,
        current: dict[str, Any],
        raw: bytes | None,
        now: datetime,
        limit: int,
        after_event: int,
        include_contract: bool,
    ) -> None:
        self.repo, self.current, self.now, self.limit = repo, current, now, limit
        self.result: dict[str, Any] = {
            "success": True,
            "action": "inspect",
            "repo_scope": str(repo),
            "state_hash": None if raw is None else _sha(raw),
            "revision": current["revision"],
            "state": "inactive",
            "is_memory_tier": False,
            "automatic_promotion": False,
            "host_wakeup": "unavailable_requires_cooperating_host_pull",
            "spawns_agents": False,
            "actor_identity": "caller_attested_not_authenticated",
            "claim_enforcement": "cooperating_clients_only_no_shell_interception",
            "review_semantics": "caller_attested_not_test_verification",
            "lock_present": os.path.lexists(_safe(repo, repo / LOCK_RELATIVE)),
            "limits": {
                **CAPS,
                "state_bytes": MAX_STATE_BYTES,
                "response_bytes": MAX_RESPONSE_BYTES,
                "maximum_preview_seconds": MAX_PREVIEW_SECONDS,
                "inspect_source_bytes": MAX_INSPECT_SOURCE_BYTES,
            },
            "counts": {k: len(current[k]) for k in CAPS},
            "sessions": [],
            "tasks": [],
            "evidence": [],
            "events": [],
            "truncated": False,
            "last_event": current["revision"],
            "next_after_event": after_event,
            "events_remaining": 0,
            "artifact_bytes_read": 0,
        }
        if include_contract:
            self.result["operation_contract"] = _public_operation_contract()

    def add(self, section: str, item: dict[str, Any]) -> None:
        if len(self.result[section]) >= self.limit:
            self.result["truncated"] = True
            return
        self.result[section].append(item)
        if len(_json(self.result)) > MAX_RESPONSE_BYTES - 512:
            self.result[section].pop()
            self.result["truncated"] = True

    def sessions(self, session_id: str | None) -> None:
        for sid, session in self.current["sessions"].items():
            if session_id is not None and sid != session_id:
                continue
            effective = (
                "expired"
                if session["status"] == "active"
                and _time(session["expires_at"]) <= self.now
                else session["status"]
            )
            if effective == "active":
                self.result["state"] = "active"
            elif self.result["state"] != "active" and effective == "expired":
                self.result["state"] = "expired"
            self.add(
                "sessions",
                {"session_id": sid, **session, "effective_status": effective},
            )

    def artifact_status(self, relative: str, expected: str | None) -> str:
        path = _safe(self.repo, self.repo / relative)
        try:
            info = path.stat(follow_symlinks=False)
        except FileNotFoundError:
            return "matches" if expected is None else "drifted_or_absent"
        except OSError as exc:
            raise LiaisonError("Artifact metadata is unavailable") from exc
        if not stat.S_ISREG(info.st_mode):
            raise LiaisonError("Artifact must remain a regular file")
        if info.st_size > MAX_SOURCE_BYTES:
            return "unverified_file_bound"
        remaining = MAX_INSPECT_SOURCE_BYTES - self.result["artifact_bytes_read"]
        if info.st_size > remaining:
            return "unverified_read_budget"
        # Debit before I/O so live growth cannot bypass the read budget.
        self.result["artifact_bytes_read"] += info.st_size
        actual = _sha(_read(path, info.st_size))
        return "matches" if actual == expected else "drifted_or_absent"

    def tasks(self, session_id: str | None, task_id: str | None) -> None:
        for tid, task in self.current["tasks"].items():
            if (session_id is not None and task["session_id"] != session_id) or (
                task_id is not None and tid != task_id
            ):
                continue
            if len(self.result["tasks"]) >= self.limit:
                self.result["truncated"] = True
                break
            view = {
                "task_id": tid,
                **{k: v for k, v in task.items() if k not in {"results", "reviews"}},
            }
            session = self.current["sessions"][task["session_id"]]
            session_active = (
                session["status"] == "active"
                and _time(session["expires_at"]) > self.now
            )
            view.update(
                session_active=session_active,
                result=task["results"][-1] if task["results"] else None,
                review=task["reviews"][-1] if task["reviews"] else None,
                results_history_count=len(task["results"]),
                reviews_history_count=len(task["reviews"]),
                effective_claim="inactive_session"
                if task["claim"] and not session_active
                else (
                    "expired"
                    if task["claim"] and _time(task["claim"]["expires_at"]) <= self.now
                    else ("live" if task["claim"] else "none")
                ),
            )
            artifact_states = [
                self.artifact_status(file, expected)
                for file, expected in (
                    task["results"][-1]["file_hashes"].items()
                    if task["results"]
                    else []
                )
            ]
            view["result_artifact_hash_status"] = (
                "drifted_or_absent"
                if "drifted_or_absent" in artifact_states
                else (
                    "unverified_read_budget"
                    if "unverified_read_budget" in artifact_states
                    else (
                        "unverified_file_bound"
                        if "unverified_file_bound" in artifact_states
                        else ("matches" if artifact_states else "none_reported")
                    )
                )
            )
            view["result_semantic_claim_verified"] = False
            self.add("tasks", view)

    def evidence(self, session_id: str | None) -> None:
        for eid, evidence in self.current["evidence"].items():
            if session_id is not None and evidence["session_id"] != session_id:
                continue
            if len(self.result["evidence"]) >= self.limit:
                self.result["truncated"] = True
                break
            hash_status = self.artifact_status(evidence["path"], evidence["sha256"])
            self.add(
                "evidence",
                {
                    "evidence_id": eid,
                    **evidence,
                    "artifact_hash_status": hash_status,
                    "semantic_claim_verified": False,
                },
            )

    def events(
        self, session_id: str | None, task_id: str | None, after_event: int
    ) -> None:
        event_page_full = False
        for event in self.current["events"]:
            if (
                event["sequence"] > after_event
                and (session_id is None or event["session_id"] == session_id)
                and (task_id is None or event["task_id"] == task_id)
            ):
                if event_page_full:
                    self.result["events_remaining"] += 1
                    continue
                count = len(self.result["events"])
                self.add("events", event)
                if len(self.result["events"]) > count:
                    self.result["next_after_event"] = event["sequence"]
                else:
                    event_page_full = True
                    self.result["events_remaining"] += 1


def inspect_liaison(
    repo_scope: Any,
    *,
    session_id: str | None = None,
    task_id: str | None = None,
    limit: int = 8,
    after_event: int = 0,
    include_contract: bool = False,
    now: datetime | None = None,
) -> dict[str, Any]:
    repo, now = _repo(repo_scope), _now(now)
    if type(include_contract) is not bool:
        raise LiaisonError("include_contract must be a boolean")
    limit = _int(limit, 1, 32, "limit")
    after_event = _int(after_event, 0, 1000000, "after_event")
    current, raw = _state(repo)
    if session_id is not None:
        _id(session_id, "session_id")
        if session_id not in current["sessions"]:
            raise LiaisonError("Requested session is absent")
    if task_id is not None:
        _id(task_id, "task_id")
        task = current["tasks"].get(task_id)
        if task is None or (
            session_id is not None and task["session_id"] != session_id
        ):
            raise LiaisonError("Requested task is absent or belongs to another session")
    inspection = _LiaisonInspection(
        repo, current, raw, now, limit, after_event, include_contract
    )
    inspection.sessions(session_id)
    inspection.tasks(session_id, task_id)
    inspection.evidence(session_id)
    inspection.events(session_id, task_id, after_event)
    result = _packet(repo, inspection.result)
    result["response_bytes"] = len(_json(result)) + 32
    return result


def dispatch(
    bound_repo: Any, envelope: Mapping[str, Any], *, now: datetime | None = None
) -> dict[str, Any]:
    repo = _repo(bound_repo)
    if not isinstance(envelope, dict):
        raise LiaisonError("MCP envelope must be a bounded object")
    if _is_peer_handoff_envelope(envelope):
        return dispatch_handoff(repo, envelope, now=now)
    if len(_json(envelope)) > MAX_REQUEST_BYTES:
        raise LiaisonError("MCP envelope must be a bounded object")
    if _repo(envelope.get("repo_scope")) != repo:
        raise LiaisonError("Caller repo_scope differs from process-bound repository")
    action = envelope.get("action")
    allowed = {
        "inspect": {
            "session_id",
            "task_id",
            "limit",
            "after_event",
            "include_contract",
        },
        "preview": {"request"},
        "apply": {"preview", "preview_ack"},
        "reverse": {"receipt_id"},
    }
    if (
        not isinstance(action, str)
        or action not in allowed
        or set(envelope) - {"repo_scope", "action"} - allowed[action]
    ):
        raise LiaisonError("Unknown MCP action or envelope fields")
    if action == "inspect":
        return inspect_liaison(
            repo, **{k: envelope[k] for k in allowed[action] if k in envelope}, now=now
        )
    if action == "preview":
        return preview_update(repo, envelope.get("request"), now=now)
    if action in ("apply", "reverse") and _is_read_only_scope_env():
        raise LiaisonError(
            "Repository scope is read-only or observer mode; mutating liaison actions are refused"
        )
    if action == "apply":
        return apply_preview(
            repo, envelope.get("preview"), envelope.get("preview_ack"), now=now
        )
    return reverse(repo, envelope.get("receipt_id"), now=now)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=["mcp", "inspect"])
    parser.add_argument("--repo", required=True)
    parser.add_argument("--handoffs-only", action="store_true")
    transport = parser.add_mutually_exclusive_group()
    transport.add_argument("--request-file")
    transport.add_argument("--request-hex")
    args = parser.parse_args(argv)
    try:
        if args.command == "inspect":
            result = inspect_liaison(args.repo)
        else:
            result = _dispatch_cli_request(args)
        sys.stdout.buffer.write(_json(result) + b"\n")
        sys.stdout.buffer.flush()
        return 0
    except (LiaisonError, OSError, ValueError, TypeError) as exc:
        try:
            bound = _repo(args.repo)
        except LiaisonError:
            bound = Path(args.repo).absolute()
        refused = _packet(
            bound,
            {
                "success": False,
                "state": "refused",
                "error": str(exc),
                "is_memory_tier": False,
                "durable_memory_written": False,
            },
        )
        sys.stdout.buffer.write(_json(refused) + b"\n")
        sys.stdout.buffer.flush()
        return 1


def _dispatch_cli_request(args: argparse.Namespace) -> dict[str, Any]:
    raw = _read_cli_request(args)
    if len(raw) > MAX_HANDOFF_REQUEST_BYTES:
        raise LiaisonError("Request byte cap exceeded")
    envelope = _parse_json(raw)
    if args.handoffs_only:
        return dispatch_handoff(args.repo, envelope)
    if len(raw) > MAX_REQUEST_BYTES and (
        not isinstance(envelope, dict) or not _is_peer_handoff_envelope(envelope)
    ):
        raise LiaisonError("Request byte cap exceeded")
    return dispatch(args.repo, envelope)


def _read_cli_request(args: argparse.Namespace) -> bytes:
    if args.request_hex is not None:
        if (
            len(args.request_hex) > MAX_HANDOFF_REQUEST_BYTES * 2
            or len(args.request_hex) % 2
            or not re.fullmatch(r"[0-9a-fA-F]*", args.request_hex)
        ):
            raise LiaisonError("Request hex is invalid or exceeds its bound")
        return bytes.fromhex(args.request_hex)
    if args.request_file:
        path = Path(args.request_file).absolute()
        _safe(path.anchor, path)
        return _read(path, MAX_HANDOFF_REQUEST_BYTES)
    return sys.stdin.buffer.read(MAX_HANDOFF_REQUEST_BYTES + 1)


if __name__ == "__main__":
    raise SystemExit(main())
