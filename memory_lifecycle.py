#!/usr/bin/env python3
"""Reviewed AnisGuard memory lifecycle transactions.

The transaction surface moves one exact active record into an existing archive
surface. It never creates a memory tier, promotes memory, or mutates a record
automatically. Repository and shared-global operations are intentionally
separate, and shared-global operations require an explicit root and owner scope
attestation.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import tempfile
import textwrap
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Mapping

ROOT = Path(__file__).resolve().parent
CONTRACT_PATH = ROOT / "memory_lifecycle_contract.json"
SHA256_PATTERN = re.compile(r"^[0-9a-f]{64}$")
ID_PATTERN = re.compile(r"^[a-z0-9][a-z0-9._-]{0,95}$")
TIMESTAMP_PATTERN = re.compile(
    r"^[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}(?:\.[0-9]{1,6})?Z$"
)


class MemoryLifecycleError(ValueError):
    """Raised when a lifecycle operation violates scope or recovery policy."""


@dataclass(frozen=True)
class MemoryRecord:
    record_id: str
    tier: str
    heading: str
    status: str
    summary: str
    content: str
    start: int
    end: int
    sha256: str
    fields: dict[str, str]


@dataclass(frozen=True)
class TransitionBuild:
    public: dict[str, Any]
    source_before: bytes
    source_after: bytes
    archive_before: bytes
    archive_after: bytes
    recovery_root: Path


def load_memory_lifecycle_contract(
    contract_path: str | os.PathLike[str] | None = None,
) -> dict[str, Any]:
    path = Path(contract_path) if contract_path is not None else CONTRACT_PATH
    try:
        contract = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise MemoryLifecycleError(
            f"Generated memory-lifecycle contract is unavailable: {path}"
        ) from exc
    if not isinstance(contract, dict) or contract.get("is_memory_tier") is not False:
        raise MemoryLifecycleError("Generated memory-lifecycle contract is invalid")
    if contract.get("transitions") != [
        "contradict",
        "supersede",
        "expire",
        "stale",
        "archive",
    ]:
        raise MemoryLifecycleError("Generated lifecycle transitions are invalid")
    return contract


def _canonical_repository(repo_scope: str | os.PathLike[str]) -> Path:
    if not isinstance(repo_scope, (str, os.PathLike)) or not str(repo_scope).strip():
        raise MemoryLifecycleError("repo_scope is required")
    raw = Path(repo_scope).expanduser()
    if not raw.is_absolute():
        raise MemoryLifecycleError("repo_scope must be absolute")
    try:
        repo = raw.resolve(strict=True)
    except OSError as exc:
        raise MemoryLifecycleError("repo_scope is unavailable") from exc
    if not repo.is_dir():
        raise MemoryLifecycleError("repo_scope must be a directory")
    return repo


def _canonical_global_root(global_root: str | os.PathLike[str] | None) -> Path:
    if global_root is None or not str(global_root).strip():
        raise MemoryLifecycleError(
            "global_memory_root is required for global lifecycle operations"
        )
    raw = Path(global_root).expanduser()
    if not raw.is_absolute():
        raise MemoryLifecycleError("global_memory_root must be absolute")
    if raw.is_symlink():
        raise MemoryLifecycleError(
            "global_memory_root must be a real, non-symlink directory"
        )
    try:
        root = raw.resolve(strict=True)
    except OSError as exc:
        raise MemoryLifecycleError("global_memory_root is unavailable") from exc
    if not root.is_dir():
        raise MemoryLifecycleError(
            "global_memory_root must be a real, non-symlink directory"
        )
    return root


def _utc_now(value: datetime | None = None) -> datetime:
    current = value or datetime.now(timezone.utc)
    if current.tzinfo is None:
        raise MemoryLifecycleError("Lifecycle timestamps must be timezone-aware")
    return current.astimezone(timezone.utc)


def _timestamp(value: datetime) -> str:
    return (
        value.astimezone(timezone.utc)
        .isoformat(timespec="microseconds")
        .replace("+00:00", "Z")
    )


def _parse_timestamp(value: Any, field: str) -> str:
    if not isinstance(value, str) or not TIMESTAMP_PATTERN.fullmatch(value):
        raise MemoryLifecycleError(f"{field} must be an RFC3339 UTC timestamp")
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as exc:
        raise MemoryLifecycleError(f"{field} is invalid") from exc
    return _timestamp(parsed)


def _text(value: Any, field: str, maximum: int) -> str:
    if not isinstance(value, str):
        raise MemoryLifecycleError(f"{field} must be text")
    normalized = " ".join(value.split())
    if not normalized or len(normalized) > maximum:
        raise MemoryLifecycleError(f"{field} must contain 1-{maximum} characters")
    return normalized


def _sha256(content: bytes) -> str:
    return hashlib.sha256(content).hexdigest()


def _canonical_json(value: Any) -> bytes:
    return json.dumps(
        value, ensure_ascii=False, sort_keys=True, separators=(",", ":")
    ).encode("utf-8")


def _atomic_replace(path: Path, content: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    descriptor, temporary_name = tempfile.mkstemp(
        prefix=f".{path.name}.", dir=path.parent
    )
    temporary = Path(temporary_name)
    try:
        with os.fdopen(descriptor, "wb") as handle:
            handle.write(content)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, path)
    except Exception:
        temporary.unlink(missing_ok=True)
        raise


def _read_regular(path: Path, maximum: int, field: str) -> bytes:
    if path.is_symlink() or not path.is_file():
        raise MemoryLifecycleError(f"{field} must be a regular file: {path}")
    try:
        content = path.read_bytes()
    except OSError as exc:
        raise MemoryLifecycleError(f"{field} is unreadable: {path}") from exc
    if len(content) > maximum:
        raise MemoryLifecycleError(f"{field} exceeds the generated size cap")
    try:
        content.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise MemoryLifecycleError(f"{field} must be UTF-8") from exc
    return content


def _field(block: str, name: str) -> str:
    match = re.search(
        rf"(?im)^-\s*{re.escape(name)}:\s*(.*?)\s*$",
        block,
    )
    return " ".join(match.group(1).split()) if match else ""


def _first_summary(block: str, heading: str) -> str:
    summary = _field(block, "Summary")
    if summary:
        return summary[:1000]
    for line in block.splitlines()[1:]:
        value = line.strip(" -*\t")
        if value and not value.startswith("#"):
            return " ".join(value.split())[:1000]
    return heading[:1000]


def _record_id(tier: str, heading: str, block: str, *, global_scope: bool) -> str:
    explicit = _field(block, "Memory-id") or _field(block, "Record-id")
    if explicit and ID_PATTERN.fullmatch(explicit.lower()):
        return explicit.lower()
    if global_scope:
        prefix = "### global context "
        if heading.lower().startswith(prefix):
            candidate = heading[len(prefix) :].strip().lower()
            if ID_PATTERN.fullmatch(candidate):
                return candidate
    if "reviewed hela" in heading.lower():
        candidate = heading.rsplit(" ", 1)[-1].strip().lower()
        if ID_PATTERN.fullmatch(candidate):
            return candidate
    digest = _sha256(f"{tier}\0{heading}".encode("utf-8"))[:20]
    return f"record-{digest}"


def _heading_pattern(
    tier: str, *, global_scope: bool, inventory_only: bool = False
) -> re.Pattern[str]:
    if global_scope:
        return re.compile(r"(?im)^###\s+global context\s+[^\r\n]+$")
    if inventory_only:
        # Inventory follows the native reader's legacy sections. Mutation keeps
        # its established reviewed-record grammar and explicit tier routes.
        return re.compile(r"(?m)^#{1,3}\s+[^#\r\n][^\r\n]*$")
    patterns = {
        "core": (
            r"(?m)^(?:##\s+[^#\r\n][^\r\n]*|"
            r"###\s+Reviewed HeLa semantic\s+[^\r\n]+)$"
        ),
        "episodic": (
            r"(?m)^(?:#\s+Episodic Memory:\s+[^\r\n]+|"
            r"###\s+Episode\s+(?!Compacted\b)[^\r\n]+)$"
        ),
        "project_pattern": r"(?m)^###\s+Reviewed HeLa pattern\s+[^\r\n]+$",
        "archival": r"(?m)^###\s+Lifecycle archive\s+[^\r\n]+$",
        "pattern_archive": r"(?m)^###\s+Lifecycle archive\s+[^\r\n]+$",
    }
    try:
        return re.compile(patterns[tier])
    except KeyError as exc:
        raise MemoryLifecycleError(f"Unsupported memory tier: {tier}") from exc


def _record_provenance(block: str, heading: str) -> tuple[str, str]:
    """Read factual provenance without inheriting archived active state."""
    observed_at = _field(block, "Observed-at")
    source = _field(block, "Source")
    _, marker, preserved = block.partition("\n- Preserved-record:\n")
    if marker and (not observed_at or not source):
        original = textwrap.dedent(preserved)
        # Preserve factual provenance without inheriting the old active
        # status or relationship fields from the archived body.
        observed_at = observed_at or _field(original, "Observed-at")
        source = source or _field(original, "Source")
    if not observed_at:
        dated_heading = _field(block, "Original-heading") or heading
        date = re.search(r"\d{4}-\d{2}-\d{2}(?:T[\d:.]+Z)?", dated_heading)
        observed_at = date.group(0) if date else ""
    return observed_at, source


def _parse_records(
    content: bytes,
    tier: str,
    *,
    global_scope: bool,
    maximum_records: int,
    inventory_only: bool = False,
) -> list[MemoryRecord]:
    text = content.decode("utf-8")
    matches = list(
        _heading_pattern(
            tier, global_scope=global_scope, inventory_only=inventory_only
        ).finditer(text)
    )
    if len(matches) > maximum_records:
        raise MemoryLifecycleError("Memory file exceeds the generated record cap")
    records: list[MemoryRecord] = []
    blocks: list[tuple[int, int, str, str, str]] = []
    for match in matches:
        start = match.start()
        next_heading = re.search(r"(?m)^#{1,3}\s+", text[match.end() :])
        end = (
            match.end() + next_heading.start()
            if next_heading is not None
            else len(text)
        )
        block = text[start:end]
        heading = match.group(0).strip()
        # A grouping heading without an evidence body is not a lifecycle record.
        if not block[len(match.group(0)) :].strip():
            continue
        record_id = _record_id(tier, heading, block, global_scope=global_scope)
        blocks.append((start, end, heading, block, record_id))
    id_counts: dict[str, int] = {}
    for _, _, _, _, record_id in blocks:
        id_counts[record_id] = id_counts.get(record_id, 0) + 1
    ids: set[str] = set()
    duplicate_occurrences: dict[str, int] = {}
    for start, end, heading, block, record_id in blocks:
        if id_counts[record_id] > 1:
            explicit = _field(block, "Memory-id") or _field(block, "Record-id")
            if explicit or global_scope or "reviewed hela" in heading.lower():
                raise MemoryLifecycleError(f"Duplicate memory record ID: {record_id}")
            # Legacy rotations may reuse a heading. Preserve existing IDs for
            # unique headings; bind collisions to exact content and occurrence.
            key = f"{tier}\0{heading}\0{block}"
            occurrence = duplicate_occurrences.get(key, 0)
            duplicate_occurrences[key] = occurrence + 1
            record_id = "record-" + _sha256(f"{key}\0{occurrence}".encode("utf-8"))[:20]
        if record_id in ids:
            raise MemoryLifecycleError(f"Duplicate memory record ID: {record_id}")
        ids.add(record_id)
        status_field = "Status" if global_scope else "Temporal-status"
        observed_at, source = _record_provenance(block, heading)
        records.append(
            MemoryRecord(
                record_id=record_id,
                tier=tier,
                heading=heading,
                status=_field(block, status_field)
                or (
                    "archived"
                    if tier in {"archival", "pattern_archive", "global_archival"}
                    else "active"
                ),
                summary=_first_summary(block, heading),
                content=block,
                start=start,
                end=end,
                sha256=_sha256(block.encode("utf-8")),
                fields={
                    **{
                        name: _field(block, name)
                        for name in (
                            "Context-Type",
                            "Scope",
                            "Status",
                            "Summary",
                            "Observed-at",
                            "Source",
                            "Confidence",
                            "Temporal-status",
                            "Lifecycle-transition",
                            "Superseded-by",
                            "Contradicted-by",
                            "Supersedes",
                            "Contradicts",
                            "Replacement-id",
                        )
                    },
                    "Observed-at": observed_at,
                    "Source": source,
                },
            )
        )
    return records


def _paths(
    repo: Path,
    scope: str,
    source_tier: str,
    contract: Mapping[str, Any],
    global_root: Path | None,
) -> tuple[Path, Path, Path, str]:
    if scope == "repository":
        routes = contract["repository_tier_routes"]
        files = contract["repository_files"]
        if source_tier not in routes:
            raise MemoryLifecycleError("source_tier is not an active repository route")
        root = repo / ".agents" / "memory"
        archive_tier = routes[source_tier]
    elif scope == "global_system_workflow":
        routes = contract["global_tier_routes"]
        files = contract["global_files"]
        if source_tier not in routes:
            raise MemoryLifecycleError("source_tier is not an active global route")
        root = global_root or _canonical_global_root(None)
        archive_tier = routes[source_tier]
    else:
        raise MemoryLifecycleError("scope is unsupported")
    if root.is_symlink() or not root.is_dir():
        raise MemoryLifecycleError("Memory root must be a real directory")
    source = root / files[source_tier]
    archive = root / files[archive_tier]
    recovery = root / ".memory-lifecycle-recovery"
    return source, archive, recovery, archive_tier


def _reject_unknown_request_fields(request: Mapping[str, Any]) -> None:
    allowed = {
        "scope",
        "source_tier",
        "record_id",
        "record_sha256",
        "transition",
        "replacement_tier",
        "replacement_id",
        "replacement_sha256",
        "reason",
        "reviewer",
        "reviewed_at",
        "global_scope_attestation",
    }
    unknown = set(request) - allowed
    if unknown:
        raise MemoryLifecycleError(
            f"Unknown lifecycle request fields: {sorted(unknown)}"
        )


def _normalize_replacement(
    request: Mapping[str, Any],
    transition: str,
    contract: Mapping[str, Any],
) -> dict[str, str]:
    fields = (
        request.get("replacement_tier"),
        request.get("replacement_id"),
        request.get("replacement_sha256"),
    )
    supplied = tuple(value is not None for value in fields)
    if transition in contract["replacement_required_for"] and not all(supplied):
        raise MemoryLifecycleError(
            f"{transition} requires replacement_tier, replacement_id, "
            "and replacement_sha256"
        )
    if not any(supplied):
        return {}
    if not all(supplied):
        raise MemoryLifecycleError("Replacement fields must be supplied together")
    replacement_id = _text(fields[1], "replacement_id", 96).lower()
    replacement_sha256 = _text(fields[2], "replacement_sha256", 64)
    if not ID_PATTERN.fullmatch(replacement_id):
        raise MemoryLifecycleError("replacement_id is invalid")
    if not SHA256_PATTERN.fullmatch(replacement_sha256):
        raise MemoryLifecycleError("replacement_sha256 must be lowercase SHA-256")
    return {
        "replacement_tier": _text(fields[0], "replacement_tier", 64),
        "replacement_id": replacement_id,
        "replacement_sha256": replacement_sha256,
    }


def _normalize_global_attestation(
    request: Mapping[str, Any], scope: str, contract: Mapping[str, Any]
) -> str | None:
    attestation = request.get("global_scope_attestation")
    if scope != "global_system_workflow":
        if attestation is not None:
            raise MemoryLifecycleError(
                "global_scope_attestation is valid only for global transitions"
            )
        return None
    expected = contract["record_contract"]["global_scope_attestation"]
    if attestation != expected:
        raise MemoryLifecycleError(
            "Global lifecycle transition requires the exact owner scope attestation"
        )
    return expected


def _normalize_request(
    request: Mapping[str, Any], contract: Mapping[str, Any]
) -> dict[str, Any]:
    if not isinstance(request, Mapping):
        raise MemoryLifecycleError("Lifecycle request must be an object")
    _reject_unknown_request_fields(request)
    limits = contract["limits"]
    scope = request.get("scope")
    if scope not in contract["scopes"]:
        raise MemoryLifecycleError("scope is unsupported")
    transition = request.get("transition")
    if transition not in contract["transitions"]:
        raise MemoryLifecycleError("transition is unsupported")
    source_tier = _text(request.get("source_tier"), "source_tier", 64)
    record_id = _text(request.get("record_id"), "record_id", 96).lower()
    if not ID_PATTERN.fullmatch(record_id):
        raise MemoryLifecycleError("record_id is invalid")
    record_sha256 = _text(request.get("record_sha256"), "record_sha256", 64)
    if not SHA256_PATTERN.fullmatch(record_sha256):
        raise MemoryLifecycleError("record_sha256 must be lowercase SHA-256")
    normalized: dict[str, Any] = {
        "scope": scope,
        "source_tier": source_tier,
        "record_id": record_id,
        "record_sha256": record_sha256,
        "transition": transition,
        "reason": _text(
            request.get("reason"),
            "reason",
            limits["maximum_reason_characters"],
        ),
        "reviewer": _text(
            request.get("reviewer"),
            "reviewer",
            limits["maximum_reviewer_characters"],
        ),
        "reviewed_at": _parse_timestamp(request.get("reviewed_at"), "reviewed_at"),
    }
    normalized.update(_normalize_replacement(request, transition, contract))
    attestation = _normalize_global_attestation(request, scope, contract)
    if attestation is not None:
        normalized["global_scope_attestation"] = attestation
    return normalized


def _find_record(
    records: list[MemoryRecord], record_id: str, field: str
) -> MemoryRecord:
    found = [record for record in records if record.record_id == record_id]
    if len(found) != 1:
        raise MemoryLifecycleError(f"{field} was not found exactly once")
    return found[0]


def _validate_global_record(record: MemoryRecord) -> None:
    required = (
        "Context-Type",
        "Scope",
        "Status",
        "Summary",
        "Observed-at",
        "Source",
        "Confidence",
    )
    if any(not record.fields[name] for name in required):
        raise MemoryLifecycleError("Global record is untyped or incomplete")
    if record.fields["Scope"] != "system_workflow":
        raise MemoryLifecycleError("Global record contains repository scope")
    if record.fields["Status"] != "active":
        raise MemoryLifecycleError("Global source record is not active")


def _active_tiers(scope: str, contract: Mapping[str, Any]) -> list[str]:
    routes = (
        contract["repository_tier_routes"]
        if scope == "repository"
        else contract["global_tier_routes"]
    )
    return list(routes)


def _find_replacement(
    root: Path,
    scope: str,
    request: Mapping[str, Any],
    contract: Mapping[str, Any],
) -> MemoryRecord | None:
    replacement_id = request.get("replacement_id")
    if replacement_id is None:
        return None
    tier = request["replacement_tier"]
    if tier not in _active_tiers(scope, contract):
        raise MemoryLifecycleError("replacement_tier is not an active tier")
    files = (
        contract["repository_files"]
        if scope == "repository"
        else contract["global_files"]
    )
    path = root / files[tier]
    content = _read_regular(
        path, contract["limits"]["maximum_file_bytes"], "replacement file"
    )
    records = _parse_records(
        content,
        tier,
        global_scope=scope == "global_system_workflow",
        maximum_records=contract["limits"]["maximum_records_per_file"],
    )
    replacement = _find_record(records, replacement_id, "replacement record")
    if replacement.sha256 != request["replacement_sha256"]:
        raise MemoryLifecycleError("Replacement record drifted after review")
    if replacement.status != "active":
        raise MemoryLifecycleError("Replacement record must be active")
    if scope == "global_system_workflow":
        _validate_global_record(replacement)
    return replacement


def _indent_preserved_record(block: str) -> str:
    return "\n".join("    " + line for line in block.rstrip("\n").splitlines())


def _archive_block(
    record: MemoryRecord,
    replacement: MemoryRecord | None,
    request: Mapping[str, Any],
    receipt_id: str,
) -> str:
    transition = request["transition"]
    relationship = {
        "contradict": "Contradicted-by",
        "supersede": "Superseded-by",
        "expire": "Replacement-id",
        "stale": "Replacement-id",
        "archive": "Replacement-id",
    }[transition]
    if request["scope"] == "global_system_workflow":
        heading = f"### Global Context {record.record_id}"
        status = (
            "superseded" if transition in {"contradict", "supersede"} else "retired"
        )
        lines = [
            heading,
            f"- Context-Type: {record.fields['Context-Type']}",
            "- Scope: system_workflow",
            f"- Status: {status}",
            f"- Summary: {record.summary}",
            f"- Observed-at: {record.fields['Observed-at']}",
            f"- Source: {record.fields['Source']}",
            f"- Confidence: {record.fields['Confidence']}",
        ]
    else:
        status = {
            "contradict": "contradicted",
            "supersede": "superseded",
            "expire": "expired",
            "stale": "stale",
            "archive": "archived",
        }[transition]
        lines = [
            f"### Lifecycle archive {record.record_id}",
            f"- Memory-id: {record.record_id}",
            f"- Temporal-status: {status}",
            f"- Summary: {record.summary}",
        ]
    lines.extend(
        [
            f"- Lifecycle-transition: {transition}",
            f"- Lifecycle-at: {request['reviewed_at']}",
            f"- Lifecycle-reviewer: {request['reviewer']}",
            f"- Lifecycle-reason: {request['reason']}",
            f"- Original-tier: {record.tier}",
            f"- Original-heading: {record.heading}",
            f"- Preserved-record-sha256: {record.sha256}",
            f"- Lifecycle-receipt: {receipt_id}",
        ]
    )
    if replacement is not None:
        lines.extend(
            [
                f"- {relationship}: {replacement.record_id}",
                f"- Replacement-tier: {replacement.tier}",
                f"- Replacement-sha256: {replacement.sha256}",
            ]
        )
    lines.extend(["- Preserved-record:", _indent_preserved_record(record.content)])
    return "\n".join(lines).rstrip() + "\n"


def _remove_and_stabilize_collision_survivors(
    content: bytes, records: list[MemoryRecord], removed: MemoryRecord
) -> bytes:
    """Keep pre-transition IDs on records sharing the removed heading."""
    group = [record for record in records if record.heading == removed.heading]
    text = content.decode("utf-8")
    removed_length = removed.end - removed.start
    updated = text[: removed.start] + text[removed.end :]
    if len(group) < 2:
        return updated.encode("utf-8")
    insertions: list[tuple[int, str]] = []
    for record in group:
        if record.start == removed.start:
            continue
        if _field(record.content, "Memory-id") or _field(record.content, "Record-id"):
            continue
        newline_at = record.content.find("\n")
        if newline_at < 0:
            continue
        position = record.start + newline_at + 1
        if position > removed.start:
            position -= removed_length
        newline = (
            "\r\n"
            if newline_at > 0 and record.content[newline_at - 1] == "\r"
            else "\n"
        )
        insertions.append((position, f"- Memory-id: {record.record_id}{newline}"))
    for position, value in sorted(insertions, reverse=True):
        updated = updated[:position] + value + updated[position:]
    return updated.encode("utf-8")


def _remove_record(content: bytes, record: MemoryRecord) -> bytes:
    text = content.decode("utf-8")
    updated = text[: record.start] + text[record.end :]
    return updated.encode("utf-8")


def _append_archive(content: bytes, block: str, record_id: str) -> bytes:
    text = content.decode("utf-8")
    heading_pattern = (
        rf"(?im)^###\s+(?:Lifecycle archive|Global Context)\s+"
        rf"{re.escape(record_id)}\s*$"
    )
    if re.search(heading_pattern, text):
        raise MemoryLifecycleError("Archive already contains this lifecycle record")
    return (text.rstrip() + "\n\n" + block).encode("utf-8")


def _receipt_id(request: Mapping[str, Any], source_hash: str, archive_hash: str) -> str:
    seed = {
        "request": request,
        "source_pre_hash": source_hash,
        "archive_pre_hash": archive_hash,
    }
    compact_time = (
        request["reviewed_at"]
        .replace("-", "")
        .replace(":", "")
        .replace(".", "")
        .lower()
    )
    digest = _sha256(_canonical_json(seed))[:12]
    return f"memory-lifecycle-{compact_time}-{digest}"


def _build_transition(
    repo_scope: str | os.PathLike[str],
    request: Mapping[str, Any],
    *,
    global_memory_root: str | os.PathLike[str] | None = None,
    contract: Mapping[str, Any] | None = None,
) -> TransitionBuild:
    resolved_contract = dict(contract or load_memory_lifecycle_contract())
    repo = _canonical_repository(repo_scope)
    normalized = _normalize_request(request, resolved_contract)
    scope = normalized["scope"]
    global_root = (
        _canonical_global_root(global_memory_root)
        if scope == "global_system_workflow"
        else None
    )
    source, archive, recovery_root, archive_tier = _paths(
        repo,
        scope,
        normalized["source_tier"],
        resolved_contract,
        global_root,
    )
    maximum = resolved_contract["limits"]["maximum_file_bytes"]
    source_before = _read_regular(source, maximum, "source memory file")
    archive_before = _read_regular(archive, maximum, "archive memory file")
    records = _parse_records(
        source_before,
        normalized["source_tier"],
        global_scope=scope == "global_system_workflow",
        maximum_records=resolved_contract["limits"]["maximum_records_per_file"],
    )
    record = _find_record(records, normalized["record_id"], "source record")
    if record.sha256 != normalized["record_sha256"]:
        raise MemoryLifecycleError("Source record drifted after review")
    if record.status != "active":
        raise MemoryLifecycleError("Source record is not active")
    if scope == "global_system_workflow":
        _validate_global_record(record)
        active_root = global_root or _canonical_global_root(None)
    else:
        active_root = repo / ".agents" / "memory"
    replacement = _find_replacement(active_root, scope, normalized, resolved_contract)
    if replacement is not None and replacement.record_id == record.record_id:
        raise MemoryLifecycleError("A record cannot replace itself")
    if (
        scope == "global_system_workflow"
        and replacement is not None
        and replacement.fields["Context-Type"] != record.fields["Context-Type"]
    ):
        raise MemoryLifecycleError("Global replacement context type must match")
    source_pre_hash = _sha256(source_before)
    archive_pre_hash = _sha256(archive_before)
    receipt_id = _receipt_id(normalized, source_pre_hash, archive_pre_hash)
    archived = _archive_block(record, replacement, normalized, receipt_id)
    source_after = _remove_and_stabilize_collision_survivors(
        source_before, records, record
    )
    archive_after = _append_archive(archive_before, archived, record.record_id)
    if len(source_after) > maximum or len(archive_after) > maximum:
        raise MemoryLifecycleError("Transition would exceed the generated file cap")
    hashes = {
        "source_pre": source_pre_hash,
        "source_post": _sha256(source_after),
        "archive_pre": archive_pre_hash,
        "archive_post": _sha256(archive_after),
        "record": record.sha256,
    }
    preview_seed = {
        "repo_scope": str(repo),
        "memory_root": str(active_root),
        "request": normalized,
        "source": str(source),
        "archive": str(archive),
        "hashes": hashes,
        "receipt_id": receipt_id,
    }
    preview_id = (
        "memory-lifecycle-preview-" + _sha256(_canonical_json(preview_seed))[:24]
    )
    public = {
        "success": True,
        "action": "transition",
        "preview_id": preview_id,
        "receipt_id": receipt_id,
        "repo_scope": str(repo),
        "scope": scope,
        "memory_root": str(active_root),
        "source": str(source),
        "archive": str(archive),
        "archive_tier": archive_tier,
        "request": normalized,
        "record": {
            "record_id": record.record_id,
            "tier": record.tier,
            "heading": record.heading,
            "summary": record.summary,
            "sha256": record.sha256,
        },
        "replacement": (
            {
                "record_id": replacement.record_id,
                "tier": replacement.tier,
                "heading": replacement.heading,
                "summary": replacement.summary,
                "sha256": replacement.sha256,
            }
            if replacement is not None
            else None
        ),
        "hashes": hashes,
        "evidence_deleted": False,
        "archive_written_before_source_removal": True,
        "side_effects": "none_preview_only",
        "state_written": False,
    }
    return TransitionBuild(
        public=public,
        source_before=source_before,
        source_after=source_after,
        archive_before=archive_before,
        archive_after=archive_after,
        recovery_root=recovery_root,
    )


def preview_transition(
    repo_scope: str | os.PathLike[str],
    request: Mapping[str, Any],
    *,
    global_memory_root: str | os.PathLike[str] | None = None,
    contract: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    return _build_transition(
        repo_scope,
        request,
        global_memory_root=global_memory_root,
        contract=contract,
    ).public


def _receipt_payload(build: TransitionBuild, *, operation: str) -> dict[str, Any]:
    public = build.public
    return {
        "schema_version": 1,
        "receipt_id": public["receipt_id"],
        "state": "pending",
        "operation": operation,
        "created_at": public["request"]["reviewed_at"],
        "repo_scope": public["repo_scope"],
        "scope": public["scope"],
        "memory_root": public["memory_root"],
        "source": public["source"],
        "archive": public["archive"],
        "request": public["request"],
        "hashes": public["hashes"],
        "preview_id": public["preview_id"],
        "payloads": {
            "source_before": _sha256(build.source_before),
            "source_after": _sha256(build.source_after),
            "archive_before": _sha256(build.archive_before),
            "archive_after": _sha256(build.archive_after),
        },
        "archive_written_before_source_removal": operation == "transition",
        "evidence_deleted": False,
    }


def _receipt_directory(build: TransitionBuild) -> Path:
    return build.recovery_root / build.public["receipt_id"]


def _write_pending_receipt(build: TransitionBuild, *, operation: str) -> dict[str, Any]:
    directory = _receipt_directory(build)
    if directory.exists():
        receipt = _load_receipt(directory)
        if receipt.get("preview_id") != build.public["preview_id"]:
            raise MemoryLifecycleError("Receipt ID collision or drift")
        return receipt
    try:
        directory.mkdir(parents=True, exist_ok=False)
    except OSError as exc:
        raise MemoryLifecycleError("Recovery directory could not be created") from exc
    receipt = _receipt_payload(build, operation=operation)
    payloads = {
        "source.before": build.source_before,
        "source.after": build.source_after,
        "archive.before": build.archive_before,
        "archive.after": build.archive_after,
    }
    try:
        for name, content in payloads.items():
            _atomic_replace(directory / name, content)
        _atomic_replace(directory / "receipt.json", _canonical_json(receipt) + b"\n")
    except Exception as exc:
        raise MemoryLifecycleError(
            "Pending recovery payloads could not be staged; target files were "
            "not changed"
        ) from exc
    return receipt


def _load_receipt(directory: Path) -> dict[str, Any]:
    path = directory / "receipt.json"
    if path.is_symlink() or not path.is_file():
        raise MemoryLifecycleError("Lifecycle receipt is missing or unsafe")
    try:
        receipt = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise MemoryLifecycleError("Lifecycle receipt is invalid") from exc
    if not isinstance(receipt, dict) or receipt.get("schema_version") != 1:
        raise MemoryLifecycleError("Lifecycle receipt schema is invalid")
    return receipt


def _verify_payloads(directory: Path, receipt: Mapping[str, Any]) -> dict[str, bytes]:
    payloads: dict[str, bytes] = {}
    for name, expected in receipt["payloads"].items():
        path = directory / name.replace("_", ".")
        content = _read_regular(path, 1024 * 1024, f"recovery payload {name}")
        if _sha256(content) != expected:
            raise MemoryLifecycleError("Recovery payload hash mismatch")
        payloads[name] = content
    return payloads


def _replace_and_verify(path: Path, content: bytes, expected_hash: str) -> None:
    _atomic_replace(path, content)
    if _sha256(path.read_bytes()) != expected_hash:
        raise MemoryLifecycleError(f"Post-hash verification failed: {path}")


def _finish_receipted_operation(
    build: TransitionBuild, receipt: dict[str, Any]
) -> dict[str, Any]:
    directory = _receipt_directory(build)
    payloads = _verify_payloads(directory, receipt)
    source = Path(receipt["source"])
    archive = Path(receipt["archive"])
    hashes = receipt["hashes"]
    source_hash = _sha256(_read_regular(source, 1024 * 1024, "source memory file"))
    archive_hash = _sha256(_read_regular(archive, 1024 * 1024, "archive memory file"))
    source_valid = source_hash in {hashes["source_pre"], hashes["source_post"]}
    archive_valid = archive_hash in {hashes["archive_pre"], hashes["archive_post"]}
    if not source_valid or not archive_valid:
        raise MemoryLifecycleError(
            "Lifecycle target drifted; pending recovery receipt was preserved"
        )
    operation = receipt["operation"]
    try:
        if operation == "transition":
            if archive_hash == hashes["archive_pre"]:
                _replace_and_verify(
                    archive, payloads["archive_after"], hashes["archive_post"]
                )
            if source_hash == hashes["source_pre"]:
                _replace_and_verify(
                    source, payloads["source_after"], hashes["source_post"]
                )
        elif operation == "reverse":
            if source_hash == hashes["source_pre"]:
                _replace_and_verify(
                    source, payloads["source_after"], hashes["source_post"]
                )
            if archive_hash == hashes["archive_pre"]:
                _replace_and_verify(
                    archive, payloads["archive_after"], hashes["archive_post"]
                )
        else:
            raise MemoryLifecycleError("Receipt operation is unsupported")
    except Exception as exc:
        receipt["last_error"] = str(exc)
        _atomic_replace(directory / "receipt.json", _canonical_json(receipt) + b"\n")
        raise
    final_source = _sha256(source.read_bytes())
    final_archive = _sha256(archive.read_bytes())
    if final_source != hashes["source_post"] or final_archive != hashes["archive_post"]:
        raise MemoryLifecycleError("Lifecycle transaction did not reach its postimage")
    receipt["state"] = "applied"
    receipt["applied_at"] = _timestamp(_utc_now())
    receipt.pop("last_error", None)
    _atomic_replace(directory / "receipt.json", _canonical_json(receipt) + b"\n")
    return {
        "success": True,
        "action": operation,
        "changed": True,
        "receipt_id": receipt["receipt_id"],
        "repo_scope": receipt["repo_scope"],
        "scope": receipt["scope"],
        "source_post_hash": final_source,
        "archive_post_hash": final_archive,
        "evidence_deleted": False,
        "reverse_available": operation == "transition",
    }


class _DirectoryLock:
    def __init__(self, path: Path):
        self.path = path
        self.locked = False

    def __enter__(self) -> "_DirectoryLock":
        try:
            self.path.mkdir(parents=False, exist_ok=False)
            self.locked = True
        except FileExistsError as exc:
            raise MemoryLifecycleError(
                "Memory lifecycle is busy or a stale lock requires review"
            ) from exc
        return self

    def __exit__(self, exc_type: Any, exc: Any, traceback: Any) -> None:
        if self.locked:
            try:
                self.path.rmdir()
            except OSError:
                pass


def _validated_apply_paths(
    repo_scope: str | os.PathLike[str],
    preview: Mapping[str, Any],
    acknowledgement: str,
    global_memory_root: str | os.PathLike[str] | None,
) -> tuple[Path, Path, Path]:
    if not isinstance(preview, Mapping) or preview.get("action") != "transition":
        raise MemoryLifecycleError("Lifecycle preview is invalid")
    if acknowledgement != preview.get("preview_id"):
        raise MemoryLifecycleError(
            "Exact lifecycle preview acknowledgement is required"
        )
    repo = _canonical_repository(repo_scope)
    if preview.get("repo_scope") != str(repo):
        raise MemoryLifecycleError("Lifecycle preview repository scope drifted")
    expected_root = (
        repo / ".agents" / "memory"
        if preview.get("scope") == "repository"
        else _canonical_global_root(global_memory_root)
    )
    if preview.get("memory_root") != str(expected_root):
        raise MemoryLifecycleError("Lifecycle preview memory root drifted")
    receipt_id = str(preview.get("receipt_id", ""))
    if not ID_PATTERN.fullmatch(receipt_id):
        raise MemoryLifecycleError("Lifecycle preview receipt ID is invalid")
    return (
        repo,
        expected_root,
        expected_root / ".memory-lifecycle-recovery" / receipt_id,
    )


def _build_for_apply(
    repo: Path,
    preview: Mapping[str, Any],
    pending_directory: Path,
    recovery_root: Path,
    global_memory_root: str | os.PathLike[str] | None,
    contract: Mapping[str, Any] | None,
) -> TransitionBuild:
    if pending_directory.is_dir() and not pending_directory.is_symlink():
        receipt = _load_receipt(pending_directory)
        if receipt.get("preview_id") != preview.get("preview_id"):
            raise MemoryLifecycleError(
                "Pending lifecycle receipt does not match preview"
            )
        payloads = _verify_payloads(pending_directory, receipt)
        return TransitionBuild(
            public=dict(preview),
            source_before=payloads["source_before"],
            source_after=payloads["source_after"],
            archive_before=payloads["archive_before"],
            archive_after=payloads["archive_after"],
            recovery_root=recovery_root,
        )
    build = _build_transition(
        repo,
        preview.get("request", {}),
        global_memory_root=global_memory_root,
        contract=contract,
    )
    if build.public != dict(preview):
        raise MemoryLifecycleError("Lifecycle preview drifted before apply")
    return build


def _apply_transition_build(build: TransitionBuild) -> dict[str, Any]:
    lock_path = Path(build.public["memory_root"]) / ".memory-lifecycle.lock"
    with _DirectoryLock(lock_path):
        receipt = _write_pending_receipt(build, operation="transition")
        if receipt.get("state") == "applied":
            return {
                "success": True,
                "action": "transition",
                "changed": False,
                "receipt_id": receipt["receipt_id"],
                "already_applied": True,
                "evidence_deleted": False,
            }
        if receipt.get("state") != "pending":
            raise MemoryLifecycleError("Lifecycle receipt is not applicable")
        return _finish_receipted_operation(build, receipt)


def apply_transition(
    repo_scope: str | os.PathLike[str],
    preview: Mapping[str, Any],
    acknowledgement: str,
    *,
    global_memory_root: str | os.PathLike[str] | None = None,
    contract: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    repo, expected_root, pending_directory = _validated_apply_paths(
        repo_scope, preview, acknowledgement, global_memory_root
    )
    recovery_root = expected_root / ".memory-lifecycle-recovery"
    build = _build_for_apply(
        repo,
        preview,
        pending_directory,
        recovery_root,
        global_memory_root,
        contract,
    )
    return _apply_transition_build(build)


def _find_receipt_directory(root: Path, receipt_id: str) -> Path:
    if not ID_PATTERN.fullmatch(receipt_id):
        raise MemoryLifecycleError("receipt_id is invalid")
    directory = root / ".memory-lifecycle-recovery" / receipt_id
    if directory.is_symlink() or not directory.is_dir():
        raise MemoryLifecycleError("Lifecycle receipt was not found")
    return directory


def _reverse_build(
    repo: Path,
    source_receipt: Mapping[str, Any],
    directory: Path,
    now: datetime,
) -> TransitionBuild:
    source = Path(source_receipt["source"])
    archive = Path(source_receipt["archive"])
    current_source = _read_regular(source, 1024 * 1024, "source memory file")
    current_archive = _read_regular(archive, 1024 * 1024, "archive memory file")
    hashes = source_receipt["hashes"]
    if (
        _sha256(current_source) != hashes["source_post"]
        or _sha256(current_archive) != hashes["archive_post"]
    ):
        raise MemoryLifecycleError("Lifecycle reverse refused target drift")
    payloads = _verify_payloads(directory, source_receipt)
    reverse_at = _timestamp(_utc_now(now))
    reverse_id = (
        "memory-lifecycle-reverse-"
        + reverse_at.replace("-", "").replace(":", "").replace(".", "").lower()
        + "-"
        + _sha256(source_receipt["receipt_id"].encode("utf-8"))[:12]
    )
    reverse_hashes = {
        "source_pre": hashes["source_post"],
        "source_post": hashes["source_pre"],
        "archive_pre": hashes["archive_post"],
        "archive_post": hashes["archive_pre"],
        "record": hashes["record"],
    }
    public = {
        "success": True,
        "action": "reverse",
        "preview_id": "memory-lifecycle-preview-"
        + _sha256(
            _canonical_json(
                {
                    "source_receipt": source_receipt["receipt_id"],
                    "reverse_at": reverse_at,
                    "hashes": reverse_hashes,
                }
            )
        )[:24],
        "receipt_id": reverse_id,
        "source_receipt": source_receipt["receipt_id"],
        "repo_scope": str(repo),
        "scope": source_receipt["scope"],
        "memory_root": source_receipt["memory_root"],
        "source": str(source),
        "archive": str(archive),
        "archive_tier": "restore_original",
        "request": {
            "reviewed_at": reverse_at,
            "source_receipt": source_receipt["receipt_id"],
        },
        "record": None,
        "replacement": None,
        "hashes": reverse_hashes,
        "evidence_deleted": False,
        "archive_written_before_source_removal": False,
        "side_effects": "receipted_reverse",
        "state_written": True,
    }
    return TransitionBuild(
        public=public,
        source_before=current_source,
        source_after=payloads["source_before"],
        archive_before=current_archive,
        archive_after=payloads["archive_before"],
        recovery_root=Path(source_receipt["memory_root"])
        / ".memory-lifecycle-recovery",
    )


def _load_source_transition(
    repo: Path, root: Path, scope: str, receipt_id: str
) -> tuple[Path, dict[str, Any]]:
    directory = _find_receipt_directory(root, receipt_id)
    receipt = _load_receipt(directory)
    if receipt.get("state") != "applied" or receipt.get("operation") != "transition":
        raise MemoryLifecycleError("Only an applied transition can be reversed")
    if receipt.get("repo_scope") != str(repo) or receipt.get("scope") != scope:
        raise MemoryLifecycleError("Lifecycle receipt scope does not match")
    return directory, receipt


def _find_pending_reverse(
    recovery_root: Path, source_receipt_id: str
) -> tuple[Path, dict[str, Any]] | None:
    pending: tuple[Path, dict[str, Any]] | None = None
    for candidate in recovery_root.glob("memory-lifecycle-reverse-*/receipt.json"):
        receipt = _load_receipt(candidate.parent)
        if receipt.get("source_receipt") != source_receipt_id:
            continue
        if receipt.get("state") == "applied":
            raise MemoryLifecycleError("Lifecycle transition is already reversed")
        if receipt.get("state") != "pending":
            continue
        if pending is not None:
            raise MemoryLifecycleError(
                "Multiple pending reverse receipts require manual recovery"
            )
        pending = (candidate.parent, receipt)
    return pending


def _reverse_result(result: dict[str, Any], source_receipt_id: str) -> dict[str, Any]:
    result["reversed_receipt_id"] = source_receipt_id
    result["displaced_bytes_preserved"] = True
    result["reverse_available"] = False
    return result


def _resume_pending_reverse(
    repo: Path,
    root: Path,
    scope: str,
    recovery_root: Path,
    pending: tuple[Path, dict[str, Any]],
    source_receipt_id: str,
) -> dict[str, Any]:
    reverse_dir, receipt = pending
    if (
        receipt.get("repo_scope") != str(repo)
        or receipt.get("scope") != scope
        or Path(receipt.get("memory_root", "")) != root
    ):
        raise MemoryLifecycleError("Pending reverse receipt scope drifted")
    payloads = _verify_payloads(reverse_dir, receipt)
    build = TransitionBuild(
        public={"receipt_id": receipt["receipt_id"], "memory_root": str(root)},
        source_before=payloads["source_before"],
        source_after=payloads["source_after"],
        archive_before=payloads["archive_before"],
        archive_after=payloads["archive_after"],
        recovery_root=recovery_root,
    )
    with _DirectoryLock(root / ".memory-lifecycle.lock"):
        result = _finish_receipted_operation(build, receipt)
    return _reverse_result(result, source_receipt_id)


def _apply_new_reverse(
    repo: Path,
    root: Path,
    source_receipt: Mapping[str, Any],
    source_directory: Path,
    source_receipt_id: str,
    now: datetime | None,
) -> dict[str, Any]:
    build = _reverse_build(repo, source_receipt, source_directory, _utc_now(now))
    with _DirectoryLock(root / ".memory-lifecycle.lock"):
        reverse_dir = _receipt_directory(build)
        if reverse_dir.exists():
            receipt = _load_receipt(reverse_dir)
        else:
            receipt = _write_pending_receipt(build, operation="reverse")
            receipt["source_receipt"] = source_receipt_id
            _atomic_replace(
                reverse_dir / "receipt.json", _canonical_json(receipt) + b"\n"
            )
        result = _finish_receipted_operation(build, receipt)
    return _reverse_result(result, source_receipt_id)


def reverse_transition(
    repo_scope: str | os.PathLike[str],
    receipt_id: str,
    *,
    scope: str = "repository",
    global_memory_root: str | os.PathLike[str] | None = None,
    now: datetime | None = None,
) -> dict[str, Any]:
    repo = _canonical_repository(repo_scope)
    root = (
        repo / ".agents" / "memory"
        if scope == "repository"
        else _canonical_global_root(global_memory_root)
    )
    directory, source_receipt = _load_source_transition(repo, root, scope, receipt_id)
    recovery_root = root / ".memory-lifecycle-recovery"
    pending_reverse = _find_pending_reverse(recovery_root, receipt_id)
    if pending_reverse is not None:
        return _resume_pending_reverse(
            repo,
            root,
            scope,
            recovery_root,
            pending_reverse,
            receipt_id,
        )
    return _apply_new_reverse(
        repo,
        root,
        source_receipt,
        directory,
        receipt_id,
        now,
    )


def _receipt_inventory(root: Path) -> tuple[list[dict[str, Any]], bool]:
    recovery = root / ".memory-lifecycle-recovery"
    if not recovery.exists():
        return [], False
    if recovery.is_symlink() or not recovery.is_dir():
        return [], True
    receipts: list[dict[str, Any]] = []
    recovery_required = False
    for directory in sorted(recovery.iterdir()):
        if not directory.is_dir() or directory.is_symlink():
            recovery_required = True
            continue
        try:
            receipt = _load_receipt(directory)
        except MemoryLifecycleError:
            recovery_required = True
            continue
        receipts.append(
            {
                "receipt_id": receipt.get("receipt_id"),
                "state": receipt.get("state"),
                "operation": receipt.get("operation"),
                "source_receipt": receipt.get("source_receipt"),
                "transition": receipt.get("request", {}).get("transition"),
            }
        )
        if receipt.get("state") == "pending":
            recovery_required = True
    return receipts, recovery_required


def inspect_lifecycle(
    repo_scope: str | os.PathLike[str],
    *,
    scope: str = "repository",
    global_memory_root: str | os.PathLike[str] | None = None,
    contract: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    resolved_contract = dict(contract or load_memory_lifecycle_contract())
    repo = _canonical_repository(repo_scope)
    if scope not in resolved_contract["scopes"]:
        raise MemoryLifecycleError("scope is unsupported")
    root = (
        repo / ".agents" / "memory"
        if scope == "repository"
        else _canonical_global_root(global_memory_root)
    )
    files = (
        resolved_contract["repository_files"]
        if scope == "repository"
        else resolved_contract["global_files"]
    )
    active_tiers = _active_tiers(scope, resolved_contract)
    archive_tiers = sorted(set(files) - set(active_tiers))
    inventory: dict[str, Any] = {}
    for tier in [*active_tiers, *archive_tiers]:
        path = root / files[tier]
        content = _read_regular(
            path,
            resolved_contract["limits"]["maximum_file_bytes"],
            f"{tier} memory file",
        )
        records = _parse_records(
            content,
            tier,
            global_scope=scope == "global_system_workflow",
            maximum_records=resolved_contract["limits"]["maximum_records_per_file"],
            inventory_only=True,
        )
        inventory[tier] = {
            "file": files[tier],
            "sha256": _sha256(content),
            "records": [
                {
                    "record_id": record.record_id,
                    "heading": record.heading,
                    "status": record.status,
                    "summary": record.summary,
                    "sha256": record.sha256,
                    "observed_at": record.fields["Observed-at"],
                    "source": record.fields["Source"],
                    "superseded_by": record.fields["Superseded-by"],
                    "contradicted_by": record.fields["Contradicted-by"],
                    "supersedes": record.fields["Supersedes"],
                    "contradicts": record.fields["Contradicts"],
                    "replacement_id": record.fields["Replacement-id"],
                    "transition_supported": tier in active_tiers
                    and bool(
                        _heading_pattern(
                            tier, global_scope=scope == "global_system_workflow"
                        ).fullmatch(record.heading)
                    ),
                }
                for record in records
            ],
        }
    receipts, recovery_required = _receipt_inventory(root)
    working_set_state: dict[str, Any] | None = None
    if scope == "repository":
        try:
            import working_set

            inspected = working_set.inspect_working_set(repo)
            working_set_state = {
                key: inspected.get(key)
                for key in (
                    "state",
                    "stored_status",
                    "effective_expired",
                    "automatic_transition_performed",
                    "recovery_required",
                )
                if key in inspected
            }
        except (ImportError, ValueError):
            working_set_state = {"state": "unavailable"}
    return {
        "success": True,
        "schema_version": resolved_contract["schema_version"],
        "repo_scope": str(repo),
        "scope": scope,
        "memory_root": str(root),
        "is_memory_tier": False,
        "automatic_transition": False,
        "automatic_promotion": False,
        "librarian_mode": resolved_contract["librarian"]["mode"],
        "inventory": inventory,
        "receipts": receipts,
        "recovery_required": recovery_required,
        "working_set": working_set_state,
    }


def _load_json(path: str, field: str) -> dict[str, Any]:
    try:
        payload = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise MemoryLifecycleError(f"{field} JSON is unavailable or invalid") from exc
    if not isinstance(payload, dict):
        raise MemoryLifecycleError(f"{field} JSON must contain an object")
    return payload


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    subparsers = parser.add_subparsers(dest="command", required=True)

    subparsers.add_parser("contract")

    inspect_parser = subparsers.add_parser("inspect")
    inspect_parser.add_argument("--repo-scope", required=True)
    inspect_parser.add_argument(
        "--scope",
        choices=("repository", "global_system_workflow"),
        default="repository",
    )
    inspect_parser.add_argument("--global-memory-root")

    preview_parser = subparsers.add_parser("preview")
    preview_parser.add_argument("--repo-scope", required=True)
    preview_parser.add_argument("--request", required=True)
    preview_parser.add_argument("--global-memory-root")

    apply_parser = subparsers.add_parser("apply")
    apply_parser.add_argument("--repo-scope", required=True)
    apply_parser.add_argument("--preview", required=True)
    apply_parser.add_argument("--ack", required=True)
    apply_parser.add_argument("--global-memory-root")

    reverse_parser = subparsers.add_parser("reverse")
    reverse_parser.add_argument("--repo-scope", required=True)
    reverse_parser.add_argument("--receipt-id", required=True)
    reverse_parser.add_argument(
        "--scope",
        choices=("repository", "global_system_workflow"),
        default="repository",
    )
    reverse_parser.add_argument("--global-memory-root")

    args = parser.parse_args(argv)
    if args.command == "contract":
        result = load_memory_lifecycle_contract()
    elif args.command == "inspect":
        result = inspect_lifecycle(
            args.repo_scope,
            scope=args.scope,
            global_memory_root=args.global_memory_root,
        )
    elif args.command == "preview":
        result = preview_transition(
            args.repo_scope,
            _load_json(args.request, "request"),
            global_memory_root=args.global_memory_root,
        )
    elif args.command == "apply":
        result = apply_transition(
            args.repo_scope,
            _load_json(args.preview, "preview"),
            args.ack,
            global_memory_root=args.global_memory_root,
        )
    else:
        result = reverse_transition(
            args.repo_scope,
            args.receipt_id,
            scope=args.scope,
            global_memory_root=args.global_memory_root,
        )
    print(json.dumps(result, indent=2, ensure_ascii=False, sort_keys=True))
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except MemoryLifecycleError as exc:
        raise SystemExit(f"Memory lifecycle operation refused: {exc}") from exc
