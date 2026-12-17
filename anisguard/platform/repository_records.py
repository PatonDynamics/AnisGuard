"""Scoped repository-memory records and explicitly reviewed native note filing."""

from __future__ import annotations

import hashlib
import json
import os
import re
import stat
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Mapping

import conversation_insights
import memory_lifecycle
import working_set

TIERS = ("core", "episodic", "archival")
MAX_PAGE_BYTES = 24576
# Read-only inventories must handle retained archives larger than one bounded
# lifecycle mutation. Mutation limits, record grammar and page budgets stay
# independent; no memory is rewritten or truncated to make browsing succeed.
MAX_READ_FILE_BYTES = 4 * 1024 * 1024


def _json(value: Any) -> bytes:
    return json.dumps(
        value, ensure_ascii=False, sort_keys=True, separators=(",", ":")
    ).encode("utf-8")


def _hash(value: bytes) -> str:
    return hashlib.sha256(value).hexdigest()


def _repo(value: Any) -> Path:
    if not isinstance(value, str) or not value or not Path(value).is_absolute():
        raise ValueError("Choose one absolute repository scope.")
    path = Path(value)
    if any(part.is_symlink() for part in (path, *path.parents)):
        raise ValueError("Repository scope must not contain symlinks.")
    resolved = path.resolve(strict=True)
    if not resolved.is_dir() or str(resolved) != value:
        raise ValueError("Repository scope must be its exact canonical directory.")
    return resolved


def _memory_path(repo: Path, tier: str) -> Path:
    if tier not in TIERS:
        raise ValueError("Tier must be core, episodic or archival.")
    name = memory_lifecycle.load_memory_lifecycle_contract()["repository_files"][tier]
    path = repo / ".agents" / "memory" / name
    current = repo
    for part in path.relative_to(repo).parts:
        current /= part
        if current.is_symlink():
            raise ValueError("Repository memory paths must not contain symlinks.")
    return path


def _read_memory_file(path: Path) -> bytes:
    flags = os.O_RDONLY
    for option in ("O_NOFOLLOW", "O_NONBLOCK", "O_CLOEXEC", "O_BINARY"):
        flags |= getattr(os, option, 0)
    if path.is_symlink() or not stat.S_ISREG(path.lstat().st_mode):
        raise ValueError("Repository memory must be a regular non-symlink file.")
    with os.fdopen(os.open(path, flags), "rb") as source:
        before = os.fstat(source.fileno())
        if not stat.S_ISREG(before.st_mode):
            raise ValueError("Repository memory must be a regular file.")
        if before.st_size > MAX_READ_FILE_BYTES:
            raise ValueError("Repository memory exceeds the 4 MiB Records read limit.")
        content = source.read(MAX_READ_FILE_BYTES + 1)
        after = os.fstat(source.fileno())
    if len(content) > MAX_READ_FILE_BYTES:
        raise ValueError("Repository memory exceeds the 4 MiB Records read limit.")

    def identity(info):
        return (
            info.st_dev,
            info.st_ino,
            info.st_size,
            info.st_mtime_ns,
            info.st_ctime_ns,
        )

    current = path.lstat()
    if identity(before) != identity(after) or identity(after) != identity(current):
        raise ValueError(
            "Repository memory changed during the read; refresh the record list."
        )
    try:
        content.decode("utf-8")
    except UnicodeDecodeError as error:
        raise ValueError("Repository memory must be UTF-8.") from error
    return content


def _snapshot(repo: Path) -> dict[str, str | None]:
    result = {}
    for tier in TIERS:
        path = _memory_path(repo, tier)
        if not path.exists():
            result[tier] = None
            continue
        content = _read_memory_file(path)
        result[tier] = _hash(content)
    return result


def _records(repo: Path, tier: str) -> list[dict[str, Any]]:
    selected = TIERS if tier == "all" else (tier,)
    contract = memory_lifecycle.load_memory_lifecycle_contract()
    records = []
    for selected_tier in selected:
        path = _memory_path(repo, selected_tier)
        if not path.exists():
            continue
        content = _read_memory_file(path)
        text = content.decode("utf-8")
        source_hash = _hash(content)
        for record in memory_lifecycle._parse_records(
            content,
            selected_tier,
            global_scope=False,
            maximum_records=contract["limits"]["maximum_records_per_file"],
            inventory_only=True,
        ):
            kind = re.search(r"(?m)^- Kind: ([^\n]+)$", record.content)
            records.append(
                {
                    "record_id": record.record_id,
                    "tier": selected_tier,
                    "kind": kind.group(1) if kind else "reference",
                    "status": record.status,
                    "summary": record.summary,
                    "sha256": record.sha256,
                    "content": record.content,
                    "source": {
                        "path": str(path.relative_to(repo)),
                        "line_start": text.count("\n", 0, record.start) + 1,
                        "line_end": text.count(
                            "\n", 0, max(record.start, record.end - 1)
                        )
                        + 1,
                        "sha256": source_hash,
                    },
                    "durable": True,
                }
            )
    return records


def browse(
    repo_scope: str,
    *,
    tier="all",
    kind="",
    status="",
    offset=0,
    limit=20,
    include_pending=False,
    query="",
) -> dict[str, Any]:
    repo = _repo(repo_scope)
    if tier not in (*TIERS, "all"):
        raise ValueError("Unsupported memory tier.")
    if (
        type(offset) is not int
        or offset < 0
        or type(limit) is not int
        or not 1 <= limit <= 50
    ):
        raise ValueError("Use an offset >= 0 and page size between 1 and 50.")
    if not all(isinstance(x, str) for x in (kind, status, query)) or len(query) > 1000:
        raise ValueError("Record filters and query must be bounded text.")
    terms = query.casefold().split()
    matched = [
        r
        for r in _records(repo, tier)
        if (not kind or r["kind"] == kind)
        and (not status or r["status"] == status)
        and all(term in r["content"].casefold() for term in terms)
    ]
    rows = []
    for record in matched[offset : offset + limit]:
        row = {key: value for key, value in record.items() if key != "content"}
        row["summary"] = record["summary"][:256]
        row["summary_truncated"] = len(record["summary"]) > 256
        if len(_json([*rows, row])) > MAX_PAGE_BYTES:
            break
        rows.append(row)
    pending = []
    pending_total = 0
    if include_pending:
        candidates = [
            item
            for item in conversation_insights.inspect_candidates(repo)["candidates"]
            if item.get("status") != "promoted"
        ]
        pending_total = len(candidates)
        for candidate in candidates[:20]:
            row = {
                "candidate_id": candidate.get("candidate_id"),
                "status": candidate.get("status"),
                "durable": False,
                "promotion": candidate.get("promotion"),
                "sha256": candidate.get("sha256"),
            }
            if (
                len(_json({"records": rows, "pending_candidates": [*pending, row]}))
                > MAX_PAGE_BYTES - 2048
            ):
                break
            pending.append(row)
    snapshots = _snapshot(repo)
    return {
        "success": True,
        "repo_scope": str(repo),
        "memory_enabled": all(x is not None for x in snapshots.values()),
        "records": rows,
        "total_count": len(matched),
        "offset": offset,
        "limit": limit,
        "omitted_count": len(matched) - len(rows),
        "next_offset": offset + len(rows)
        if offset + len(rows) < len(matched)
        else None,
        "pending_candidates": pending,
        "pending_total_count": pending_total,
        "pending_omitted_count": pending_total - len(pending),
        "source_hashes": snapshots,
        "source_library_controls_independent": True,
    }


def detail(
    repo_scope: str,
    *,
    tier="",
    record_id="",
    record_sha256="",
    source_sha256="",
    candidate_id="",
) -> dict[str, Any]:
    repo = _repo(repo_scope)
    if candidate_id:
        if any((tier, record_id, record_sha256, source_sha256)):
            raise ValueError("Select either a candidate or a durable record.")
        return {
            "success": True,
            "durable": False,
            **conversation_insights.inspect_candidate(repo, candidate_id),
        }
    if tier not in TIERS or not record_id or not record_sha256 or not source_sha256:
        raise ValueError(
            "A durable detail requires tier, record identity and both current hashes."
        )
    for record in _records(repo, tier):
        if record["record_id"] == record_id:
            if (
                record["sha256"] != record_sha256
                or record["source"]["sha256"] != source_sha256
            ):
                raise ValueError("Record source changed; refresh the record list.")
            return {"success": True, "repo_scope": str(repo), "record": record}
    raise ValueError(
        "The selected record is no longer present in this repository tier."
    )


def query(
    repo_scope: str, text: str, *, tier="episodic", binary_path: Path
) -> dict[str, Any]:
    repo = _repo(repo_scope)
    if (
        tier not in TIERS
        or not isinstance(text, str)
        or not text.strip()
        or len(text) > 1000
    ):
        raise ValueError("Search needs bounded text and one repository memory tier.")
    native = working_set.invoke_native_tool(
        repo,
        "query_memory",
        {
            "repo_scope": str(repo),
            "query": text,
            "tier": tier,
            "retrieval_mode": "lexical",
        },
        binary_path=binary_path,
    )
    if native.get("success") is not True:
        raise ValueError(
            native.get("error")
            or native.get("content")
            or "Native memory query was refused."
        )
    return {
        **browse(str(repo), tier=tier, query=text),
        "native_result": native["content"],
        "native_acknowledgement": native["native_ack"],
    }


def preview_note(
    repo_scope: str, note: Mapping[str, Any], *, now: datetime | None = None
) -> dict[str, Any]:
    repo = _repo(repo_scope)
    allowed = {"kind", "summary", "evidence", "confidence", "next_step", "reviewer"}
    if not isinstance(note, Mapping) or set(note) - allowed:
        raise ValueError(
            "Note must contain only kind, summary, evidence, confidence, "
            "next_step and reviewer."
        )
    reviewer = note.get("reviewer")
    if (
        not isinstance(reviewer, str)
        or not reviewer.strip()
        or reviewer != reviewer.strip()
        or len(reviewer) > 128
    ):
        raise ValueError(
            "Provide the actual reviewer, without changing their supplied text."
        )
    arguments = {key: value for key, value in note.items() if key != "reviewer"}
    arguments.update(repo_scope=str(repo))
    arguments.setdefault("next_step", "")
    arguments = working_set._checkpoint_arguments(repo, arguments)
    hashes = _snapshot(repo)
    if any(value is None for value in hashes.values()):
        raise ValueError(
            "Repository memory is not enabled; this action does not enable it."
        )
    issued = now or datetime.now(timezone.utc)
    if issued.tzinfo is None:
        raise ValueError("Review time must identify its timezone.")
    material = {
        "schema_version": 1,
        "operation": "repository_note",
        "repo_scope": str(repo),
        "arguments": arguments,
        "reviewer": reviewer,
        "source_hashes": hashes,
        "issued_at": issued.isoformat(),
        "expires_at": (issued + timedelta(minutes=10)).isoformat(),
    }
    return {
        **material,
        "preview_id": "repository-note-" + _hash(_json(material))[:40],
        "review_required": True,
    }


def apply_note(
    repo_scope: str,
    preview: Mapping[str, Any],
    acknowledgement: str,
    *,
    binary_path: Path,
    now: datetime | None = None,
) -> dict[str, Any]:
    repo = _repo(repo_scope)
    fields = {
        "schema_version",
        "operation",
        "repo_scope",
        "arguments",
        "reviewer",
        "source_hashes",
        "issued_at",
        "expires_at",
    }
    if not isinstance(preview, Mapping) or set(preview) != fields | {
        "preview_id",
        "review_required",
    }:
        raise ValueError("The exact reviewed note preview is required.")
    material = {key: preview[key] for key in fields}
    expected = "repository-note-" + _hash(_json(material))[:40]
    if (
        preview["preview_id"] != expected
        or acknowledgement != expected
        or preview["repo_scope"] != str(repo)
    ):
        raise ValueError(
            "Note payload, acknowledgement or repository scope changed after review."
        )
    if (
        preview["schema_version"] != 1
        or preview["operation"] != "repository_note"
        or preview["review_required"] is not True
    ):
        raise ValueError("Unsupported reviewed note preview.")
    arguments = working_set._checkpoint_arguments(repo, preview["arguments"])
    # Reuse the same input checks without replacing the acknowledged bytes.
    rebuilt = preview_note(
        str(repo),
        {key: value for key, value in arguments.items() if key != "repo_scope"}
        | {"reviewer": preview["reviewer"]},
    )
    del rebuilt
    source = {
        "kind": "explicit_reviewed_repository_note",
        "source_hashes": preview["source_hashes"],
        "issued_at": preview["issued_at"],
        "expires_at": preview["expires_at"],
    }
    binding = {
        "proposal_id": expected,
        "source": source,
        "native_call": {"tool": "record_memory_checkpoint", "arguments": arguments},
    }
    receipt_id = "checkpoint-" + _hash(_json(binding))[:20]

    def validate_source() -> None:
        current = _snapshot(repo)
        if current == preview["source_hashes"]:
            instant = now or datetime.now(timezone.utc)
            issued = datetime.fromisoformat(preview["issued_at"])
            expires = datetime.fromisoformat(preview["expires_at"])
            if (
                issued.tzinfo is None
                or expires.tzinfo is None
                or not issued <= instant <= expires
                or expires - issued != timedelta(minutes=10)
            ):
                raise ValueError(
                    "Note preview expired or has invalid review-time binding."
                )
            return
        # An acknowledged save can itself change the previewed source. Recover
        # only this exact shared journal and its complete current durable record.
        receipt_path = repo / ".agents" / "working" / "receipts" / f"{receipt_id}.json"
        prior = (
            working_set.inspect_checkpoint_receipt(repo, receipt_id)
            if receipt_path.exists()
            else None
        )
        if (
            prior
            and prior.get("durable_equivalence")
            and prior["receipt"].get("source") == source
            and prior["receipt"].get("native_call") == binding["native_call"]
        ):
            return
        raise ValueError(
            "Repository memory changed after review; preview the note again."
        )

    return working_set.execute_checkpoint_transaction(
        repo,
        arguments,
        proposal_id=expected,
        acknowledgement=acknowledgement,
        source=source,
        validate_source=validate_source,
        reviewer=preview["reviewer"],
        binary_path=binary_path,
        now=now,
    )
