#!/usr/bin/env python3
"""Preservation-first transactions and review views for auxiliary working state.

The working set is repository-scoped, bounded, expiring coordination state. It
lives outside ``.agents/memory`` and is never promoted by this module.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import subprocess
import tempfile
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable, Iterator, Mapping

from anisguard.core.storage_layout import StorageLayoutError, state_path, storage_layout

ROOT = Path(__file__).resolve().parent
CONTRACT_PATH = ROOT / "working_set_contract.json"
ID_PATTERN = re.compile(r"^[a-z0-9][a-z0-9._-]{0,63}$")
SHA256_PATTERN = re.compile(r"^[0-9a-f]{64}$")
TASK_REFERENCE_PATTERN = re.compile(r"(?i)(?:^|[^a-z0-9])(t\d{3,4})(?=$|[^a-z0-9])")
BRIEF_MAX_BYTES = 4096
ORIENTATION_MAX_BYTES = 4096


class WorkingSetError(ValueError):
    """Raised when working state violates scope, schema, or recovery rules."""


def load_working_set_contract(path: Path | None = None) -> dict[str, Any]:
    contract_path = path or CONTRACT_PATH
    try:
        payload = json.loads(contract_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise WorkingSetError(
            f"Generated working-set contract is unavailable: {contract_path}"
        ) from exc
    if not isinstance(payload, dict) or payload.get("is_memory_tier") is not False:
        raise WorkingSetError("Generated working-set contract is invalid")
    return payload


def _utc_now(now: datetime | None = None) -> datetime:
    value = now or datetime.now(timezone.utc)
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def _timestamp(value: datetime) -> str:
    return value.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


def _parse_timestamp(value: Any, field: str) -> datetime:
    if not isinstance(value, str) or not value.strip():
        raise WorkingSetError(f"{field} must be an RFC3339 timestamp")
    try:
        parsed = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
    except ValueError as exc:
        raise WorkingSetError(f"{field} must be an RFC3339 timestamp") from exc
    if parsed.tzinfo is None:
        raise WorkingSetError(f"{field} must include a timezone")
    return parsed.astimezone(timezone.utc)


def _canonical_json(value: Any) -> bytes:
    return json.dumps(
        value, ensure_ascii=False, sort_keys=True, separators=(",", ":")
    ).encode("utf-8")


def _document_bytes(value: Mapping[str, Any]) -> bytes:
    return (
        json.dumps(value, ensure_ascii=False, sort_keys=True, indent=2) + "\n"
    ).encode("utf-8")


def _sha256(content: bytes) -> str:
    return hashlib.sha256(content).hexdigest()


def _hash_file(path: Path) -> str | None:
    if not path.exists():
        return None
    if path.is_symlink() or not path.is_file():
        raise WorkingSetError(f"Working-set target is not a regular file: {path}")
    return _sha256(path.read_bytes())


def validate_programme_next_action(ledger: Mapping[str, Any]) -> dict[str, str] | None:
    """Resolve the canonical step by identity, never by task names in prose.

    A minimal legacy task-only ledger has no action contract. Once a programme
    supplies next-action guidance, its explicit link and both canonical texts
    must agree. Generic standalone working sets remain independent of this app.
    """
    programme = ledger.get("completion_programme")
    if not isinstance(programme, Mapping):
        raise ValueError("Canonical plan requires a completion_programme object")
    # Preserve the old task-reference-only contract, not malformed full plans.
    legacy_task_only = set(programme) == {"current_task"}
    task_id = programme.get("current_task")
    tasks = ledger.get("tasks")
    matches = (
        [
            task
            for task in tasks
            if isinstance(task, Mapping) and task.get("id") == task_id
        ]
        if isinstance(tasks, list)
        else []
    )
    if not isinstance(task_id, str) or not task_id or len(matches) != 1:
        raise ValueError("Canonical next action requires one current task")
    if matches[0].get("state") not in {
        "todo",
        "in_progress",
        "blocked",
        "deferred",
    }:
        raise ValueError("Canonical next action requires one unfinished current task")
    if legacy_task_only:
        return None
    if programme.get("status") != "active":
        raise ValueError("Canonical next action requires an active programme")
    action_id = programme.get("current_next_action_id")
    if not isinstance(action_id, str) or not ID_PATTERN.fullmatch(action_id):
        raise ValueError(
            "Canonical next action requires a valid current_next_action_id"
        )
    summary = programme.get("owner_next_action")
    execution = matches[0].get("execution")
    if not isinstance(summary, str) or not summary.strip() or len(summary) > 1024:
        raise ValueError("Canonical next action must be bounded nonempty text")
    if (
        not isinstance(execution, Mapping)
        or execution.get("disposition") != "next"
        or execution.get("next_action") != summary
    ):
        raise ValueError(
            "Canonical next action disagrees with current task execution.next_action"
        )
    next_tasks = [
        task.get("id")
        for task in tasks
        if isinstance(task, Mapping)
        and task.get("state") != "done"
        and isinstance(task.get("execution"), Mapping)
        and task["execution"].get("disposition") == "next"
    ]
    if next_tasks != [task_id]:
        raise ValueError("exactly the current task must have the next disposition")
    return {"id": action_id, "task_id": task_id, "summary": summary}


def _bind_programme_next_action(ledger, document, alignment, ledger_hash):
    """Keep the durable action authoritative; inspect its optional mirror."""
    programme = ledger.get("completion_programme")
    result = {**alignment, "alignment_basis": "canonical_ledger_action"}
    try:
        binding = validate_programme_next_action(ledger)
    except ValueError as error:
        result.update(
            state="contradictory_stale"
            if alignment.get("conflicting_completed_tasks")
            else "canonical_plan_invalid",
            canonical_guidance_usable=False,
            frontier_guidance_usable=False,
            next_action_binding={"state": "canonical_invalid", "reason": str(error)},
        )
        return result
    if binding is None:
        return alignment
    index, task = next(
        (i, item)
        for i, item in enumerate(ledger["tasks"])
        if isinstance(item, Mapping) and item.get("id") == binding["task_id"]
    )
    result["canonical_guidance_usable"] = True
    result["canonical_next_action"] = {
        "id": binding["id"],
        "summary": binding["summary"],
        "status": "blocked"
        if task.get("state") == "blocked"
        else "in_progress"
        if task.get("state") == "in_progress"
        else "pending",
        "source": {
            "path": "capability_ledger.json",
            "json_pointer": f"/tasks/{index}/execution/next_action",
            "sha256": ledger_hash,
        },
    }
    goal_text = str(programme.get("owner_outcome", task.get("title", "")))
    result["canonical_goal"] = {
        "status": "active",
        # Leave room for source locators in the complete 4096-byte view.
        "summary": goal_text[:80],
        "summary_truncated": len(goal_text) > 80,
        "source": {
            "path": "capability_ledger.json",
            "json_pointer": "/completion_programme/owner_outcome"
            if "owner_outcome" in programme
            else f"/tasks/{index}/title",
            "sha256": ledger_hash,
        },
    }
    actions = [
        item
        for item in document.get("next_actions", [])
        if isinstance(item, Mapping) and item.get("id") == binding["id"]
    ]
    if not actions:
        state = "missing"
    elif len(actions) != 1:
        state = "ambiguous"
    elif actions[0].get("status") not in {"pending", "in_progress", "blocked"}:
        state = "inactive"
    elif actions[0].get("summary") != binding["summary"]:
        state = "mismatched"
    else:
        state = "matched"
    result.update(
        state="canonical_action_current",
        frontier_guidance_usable=state == "matched"
        and not alignment.get("conflicting_completed_tasks"),
        next_action_binding={"state": state, "id": binding["id"]},
    )
    result.pop("reason", None)
    return result


def _canonical_task_projection(tasks, current_task, ledger_hash):
    """Describe one durable task with a locator bound to the ledger bytes."""
    task_matches = [
        (index, task)
        for index, task in enumerate(tasks)
        if isinstance(task, Mapping) and str(task.get("id")) == current_task
    ]
    if len(task_matches) == 1:
        task_index, task = task_matches[0]
        title = task.get("title")
        acceptance = task.get("acceptance")
        if isinstance(title, str) and isinstance(acceptance, str):
            title = title.strip()
            acceptance = acceptance.strip()
            title_truncated = len(title) > 200
            acceptance_truncated = len(acceptance) > 900
            task_context = {
                "status": "available",
                "task_id": current_task,
                "title": title[:200],
                "task_state": str(task.get("state", "unknown")),
                "acceptance": acceptance[:900],
                "title_truncated": title_truncated,
                "acceptance_truncated": acceptance_truncated,
                "source": {
                    "path": "capability_ledger.json",
                    "json_pointer": f"/tasks/{task_index}",
                    "sha256": ledger_hash,
                },
            }
            if title_truncated or acceptance_truncated:
                task_context["status"] = "bounded_with_omissions"
        else:
            task_context = {
                "status": "incomplete",
                "task_id": current_task,
                "reason": "current task title or acceptance is unavailable",
                "source": {
                    "path": "capability_ledger.json",
                    "json_pointer": f"/tasks/{task_index}",
                    "sha256": ledger_hash,
                },
            }
    else:
        task_context = {
            "status": "incomplete",
            "task_id": current_task,
            "reason": (
                "current task has no matching ledger record"
                if not task_matches
                else "current task has ambiguous ledger records"
            ),
            "source": {
                "path": "capability_ledger.json",
                "json_pointer": "/tasks",
                "sha256": ledger_hash,
            },
        }
    return task_context


def _canonical_programme_alignment(
    repo: Path,
    document: Mapping[str, Any],
    *,
    include_task_context: bool = False,
) -> tuple[dict[str, Any], dict[str, Any] | None]:
    """Compare active frontier guidance with the canonical task ledger.

    The working frontier is deliberately auxiliary, so a ledger mismatch must
    make the frontier visibly unusable without mutating or deleting either
    source. An absent ledger leaves standalone frontiers usable; an invalid present
    ledger cannot provide canonical plan guidance.
    """
    ledger_path = repo / "capability_ledger.json"
    unavailable = {
        "state": "unavailable",
        "checked_against": "capability_ledger.json",
        "alignment_basis": "task_reference_consistency_only",
        "semantic_alignment": "not_evaluated",
        "frontier_guidance_usable": True,
    }

    def invalid_plan(reason):
        return {
            **unavailable,
            "reason": reason,
            "alignment_basis": "canonical_ledger_action",
            "canonical_guidance_usable": False,
            "frontier_guidance_usable": False,
            "next_action_binding": {"state": "canonical_invalid", "reason": reason},
        }, None

    if ledger_path.is_symlink():
        return invalid_plan("canonical task ledger is linked")
    if not ledger_path.is_file():
        if ledger_path.exists():
            return invalid_plan("canonical task ledger is not a regular file")
        return {**unavailable, "reason": "canonical task ledger is unavailable"}, None
    try:
        ledger_bytes = ledger_path.read_bytes()
        ledger = json.loads(ledger_bytes.decode("utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError):
        return invalid_plan("canonical task ledger could not be read")
    if not isinstance(ledger, Mapping):
        return invalid_plan("canonical task ledger is invalid")

    tasks = ledger.get("tasks", [])
    if not isinstance(tasks, list):
        tasks = []
    task_states = {
        str(task.get("id")): str(task.get("state"))
        for task in tasks
        if isinstance(task, Mapping) and task.get("id")
    }
    programme = ledger.get("completion_programme")
    current_task = (
        str(programme.get("current_task"))
        if isinstance(programme, Mapping) and programme.get("current_task")
        else None
    )
    ledger_hash = _sha256(ledger_bytes)
    task_context = (
        _canonical_task_projection(tasks, current_task, ledger_hash)
        if include_task_context and current_task
        else None
    )
    active_guidance = [
        item
        for section, live_statuses in (
            ("next_actions", {"pending", "in_progress", "blocked"}),
            ("pending_decisions", {"pending"}),
        )
        for item in document.get(section, [])
        if isinstance(item, Mapping) and item.get("status") in live_statuses
    ]
    references = sorted(
        {
            match.upper()
            for item in active_guidance
            for field in ("id", "summary", "details")
            for match in TASK_REFERENCE_PATTERN.findall(str(item.get(field, "")))
        }
    )
    completed_conflicts = sorted(
        task_id for task_id in references if task_states.get(task_id) == "done"
    )
    result = {
        "state": "references_aligned",
        "checked_against": "capability_ledger.json",
        "alignment_basis": "task_reference_consistency_only",
        "semantic_alignment": "not_evaluated",
        "ledger_revision": ledger.get("ledger_revision"),
        "current_task": current_task,
        "frontier_task_references": references,
        "conflicting_completed_tasks": completed_conflicts,
        "frontier_guidance_usable": not completed_conflicts,
    }
    if completed_conflicts:
        result.update(
            state="contradictory_stale",
            reason=(
                "Active frontier guidance references task(s) the canonical ledger "
                f"marks done: {', '.join(completed_conflicts)}."
            ),
        )
    elif current_task and active_guidance and current_task not in references:
        result.update(
            state="current_task_unrepresented",
            reason=(
                f"The active frontier does not reference ledger task {current_task}."
            ),
        )
    return _bind_programme_next_action(
        ledger, document, result, ledger_hash
    ), task_context


def _current_orientation(
    document: Mapping[str, Any],
    task_context: Mapping[str, Any] | None,
    *,
    frontier_path: Path,
    frontier_hash: str,
    canonical_alignment: Mapping[str, Any],
) -> dict[str, Any]:
    """Project the durable task, goal and action with optional frontier detail.

    This read-only view derives the application's action from the ledger. Only
    standalone or legacy task-only work lists use the temporary frontier for
    selection. Structural validation does not establish semantic truth.
    """
    actions = [
        item
        for item in document.get("next_actions", [])
        if isinstance(item, Mapping)
        and item.get("status") in {"pending", "in_progress", "blocked"}
    ]
    current_id = task_context.get("task_id") if task_context else None
    references = [
        {
            match.upper()
            for field in ("id", "summary", "details")
            for match in TASK_REFERENCE_PATTERN.findall(str(item.get(field, "")))
        }
        for item in actions
    ]
    exact = [
        item
        for item, refs in zip(actions, references)
        if current_id and refs == {current_id}
    ]
    binding = canonical_alignment.get("next_action_binding")
    if isinstance(binding, Mapping):
        # The ledger defines the action. The frontier is disposable enrichment;
        # its ordering, lifecycle and prose cannot choose or hide the action.
        active_action = canonical_alignment.get("canonical_next_action")
    elif exact:
        # Compatibility for minimal task-only ledgers without action guidance.
        priority = {"in_progress": 0, "pending": 1, "blocked": 2}
        active_action = min(exact, key=lambda item: priority[item["status"]])
    elif current_id and any(references):
        active_action = None
    else:
        active_action = actions[0] if actions else None
    action_pointer: dict[str, Any] | None = None
    if active_action is not None:
        action_pointer = {
            "id": active_action.get("id"),
            "status": active_action.get("status"),
            "section_pointer": "canonical_ledger"
            if isinstance(binding, Mapping)
            else "sections.next_actions",
            "source": active_action.get("source"),
            **(
                {"summary": active_action["summary"]}
                if isinstance(binding, Mapping)
                else {}
            ),
        }
    context = dict(task_context) if isinstance(task_context, Mapping) else None
    task_ready = bool(context and context.get("status") == "available")
    action_ready = action_pointer is not None
    return {
        "schema_version": 1,
        "status": "ready" if task_ready and action_ready else "incomplete",
        "semantic_alignment": "not_evaluated",
        "current_task": context,
        "goal_pointer": "canonical_ledger" if isinstance(binding, Mapping) else "goal",
        "canonical_goal": canonical_alignment.get("canonical_goal"),
        "active_next_action": action_pointer,
        "frontier_source": {
            "path": str(frontier_path),
            "sha256": frontier_hash,
        },
        "details_needed": not (task_ready and action_ready),
    }


def _canonical_repository(value: Any) -> Path:
    if not isinstance(value, (str, os.PathLike)) or not str(value).strip():
        raise WorkingSetError("repo_scope must be an existing directory")
    path = Path(value).expanduser().resolve(strict=True)
    if not path.is_dir():
        raise WorkingSetError("repo_scope must be an existing directory")
    return path


def _paths(repo: Path, contract: Mapping[str, Any]) -> dict[str, Path]:
    try:
        return {
            "target": state_path(repo, str(contract["target_relative_path"])),
            "receipts": state_path(repo, str(contract["receipt_relative_directory"])),
            "lock": state_path(repo, str(contract["lock_relative_path"])),
        }
    except StorageLayoutError as exc:
        raise WorkingSetError(str(exc)) from exc


def _text(value: Any, field: str, maximum: int) -> str:
    if not isinstance(value, str) or not value.strip():
        raise WorkingSetError(f"{field} must be non-empty text")
    normalized = value.strip()
    if "\x00" in normalized or len(normalized) > maximum:
        raise WorkingSetError(f"{field} exceeds its safe text boundary")
    return normalized


def _optional_text(value: Any, field: str, maximum: int) -> str | None:
    if value is None:
        return None
    return _text(value, field, maximum)


def _text_list(
    value: Any, field: str, maximum_items: int, maximum_characters: int
) -> list[str]:
    if not isinstance(value, list):
        raise WorkingSetError(f"{field} must be a JSON array")
    if len(value) > maximum_items:
        raise WorkingSetError(f"{field} exceeds its item capacity")
    normalized = [_text(item, f"{field} item", maximum_characters) for item in value]
    if len(normalized) != len(set(normalized)):
        raise WorkingSetError(f"{field} must not contain duplicate values")
    return normalized


def _check_forbidden_keys(
    value: Any, forbidden: set[str], path: str = "request"
) -> None:
    if isinstance(value, Mapping):
        for key, nested in value.items():
            normalized = str(key).strip().lower().replace("-", "_")
            if normalized in forbidden:
                raise WorkingSetError(f"{path}.{key} is forbidden working-set content")
            _check_forbidden_keys(nested, forbidden, f"{path}.{key}")
    elif isinstance(value, list):
        for index, nested in enumerate(value):
            _check_forbidden_keys(nested, forbidden, f"{path}[{index}]")


def _normalize_source(
    value: Any, contract: Mapping[str, Any], field: str
) -> dict[str, str]:
    if value is None:
        value = {"kind": "owner", "reference": "explicit working-set update"}
    if not isinstance(value, Mapping):
        raise WorkingSetError(f"{field} must be an object")
    unknown = set(value) - {"kind", "reference", "observed_at"}
    if unknown:
        raise WorkingSetError(f"{field} has unknown fields: {sorted(unknown)}")
    kind = _text(value.get("kind"), f"{field}.kind", 64)
    if kind not in contract["source_kinds"]:
        raise WorkingSetError(f"{field}.kind is outside the generated contract")
    result = {
        "kind": kind,
        "reference": _text(value.get("reference"), f"{field}.reference", 1024),
    }
    if value.get("observed_at") is not None:
        result["observed_at"] = _timestamp(
            _parse_timestamp(value["observed_at"], f"{field}.observed_at")
        )
    return result


def _entry_id(section: str, index: int, summary: str, supplied: Any) -> str:
    if supplied is None:
        digest = _sha256(f"{section}\0{index}\0{summary}".encode("utf-8"))[:12]
        return f"{section.rstrip('s')}-{digest}"
    value = _text(supplied, f"{section}.id", 64).lower()
    if not ID_PATTERN.fullmatch(value):
        raise WorkingSetError(f"{section}.id has an invalid identifier")
    return value


def _normalize_entry_optional_fields(
    item: dict[str, Any],
    value: Mapping[str, Any],
    section: str,
    index: int,
    optional: set[str],
    limits: Mapping[str, int],
) -> None:
    string_fields = {
        "parent_id": 64,
        "details": limits["maximum_detail_characters"],
        "reference": limits["maximum_detail_characters"],
        "outcome": limits["maximum_detail_characters"],
        "failure_cause": limits["maximum_detail_characters"],
        "stop_condition": limits["maximum_detail_characters"],
    }
    list_fields = {
        "falsifiers",
        "evidence_requirements",
        "evidence_ids",
        "options",
        "dependencies",
    }
    for field in optional:
        if field not in value:
            continue
        field_name = f"{section}[{index}].{field}"
        if field in string_fields:
            item[field] = _text(value[field], field_name, string_fields[field])
        elif field in list_fields:
            item[field] = _text_list(
                value[field],
                field_name,
                limits["maximum_list_items"],
                limits["maximum_list_item_characters"],
            )
        elif field in {"observed_at", "expires_at"}:
            item[field] = _timestamp(_parse_timestamp(value[field], field_name))
        elif field == "content_hash":
            content_hash = _text(value[field], field_name, 64)
            if not SHA256_PATTERN.fullmatch(content_hash):
                raise WorkingSetError("content_hash must be lowercase SHA-256")
            item[field] = content_hash
        elif field == "retry_count":
            retry_count = value[field]
            if type(retry_count) is not int or not 0 <= retry_count <= 32:
                raise WorkingSetError("retry_count must be an integer from 0 to 32")
            item[field] = retry_count


def _validate_normalized_entry(
    section: str, status: str, item: Mapping[str, Any]
) -> None:
    if section == "evidence_pointers" and "reference" not in item:
        raise WorkingSetError("evidence pointers require a bounded reference")
    if section == "pending_decisions" and not item.get("options"):
        raise WorkingSetError("pending decisions require at least one option")
    if (
        section == "tried_approaches"
        and status == "failed"
        and not item.get("failure_cause")
    ):
        raise WorkingSetError("failed tried approaches require failure_cause")


def _normalize_entry(
    section: str,
    index: int,
    value: Any,
    *,
    contract: Mapping[str, Any],
    now: datetime,
) -> dict[str, Any]:
    if not isinstance(value, Mapping):
        raise WorkingSetError(f"{section}[{index}] must be an object")
    common = set(contract["common_entry_fields"])
    optional = set(contract["section_optional_fields"][section])
    unknown = set(value) - common - optional
    if unknown:
        raise WorkingSetError(
            f"{section}[{index}] has unknown fields: {sorted(unknown)}"
        )
    limits = contract["capacity"]
    summary = _text(
        value.get("summary"),
        f"{section}[{index}].summary",
        limits["maximum_summary_characters"],
    )
    statuses = contract["sections"][section]
    status = value.get("status", statuses[0])
    if status not in statuses:
        raise WorkingSetError(f"{section}[{index}].status is invalid")
    created_at = (
        _parse_timestamp(value["created_at"], f"{section}[{index}].created_at")
        if value.get("created_at") is not None
        else now
    )
    item: dict[str, Any] = {
        "id": _entry_id(section, index, summary, value.get("id")),
        "summary": summary,
        "status": status,
        "source": _normalize_source(
            value.get("source"), contract, f"{section}[{index}].source"
        ),
        "created_at": _timestamp(created_at),
        "updated_at": _timestamp(now),
    }
    _normalize_entry_optional_fields(item, value, section, index, optional, limits)
    _validate_normalized_entry(section, status, item)
    return item


def _read_current(
    repo: Path, contract: Mapping[str, Any]
) -> tuple[dict[str, Any] | None, bytes | None, str | None]:
    target = _paths(repo, contract)["target"]
    if not target.exists():
        return None, None, None
    if target.is_symlink() or not target.is_file():
        raise WorkingSetError("Working-set target must be a regular file")
    content = target.read_bytes()
    if len(content) > contract["capacity"]["maximum_document_bytes"]:
        raise WorkingSetError("Existing working set exceeds the generated byte limit")
    try:
        document = json.loads(content)
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise WorkingSetError("Existing working set is invalid JSON") from exc
    _validate_stored_document(document, repo, contract)
    return document, content, _sha256(content)


def _validate_stored_identity(
    document: Mapping[str, Any], repo: Path, contract: Mapping[str, Any]
) -> None:
    required = {
        "schema_version",
        "working_set_id",
        "repo_scope",
        "lifecycle",
        "is_memory_tier",
        "owner",
        "status",
        "goal",
        "created_at",
        "updated_at",
        "expires_at",
        "ttl_seconds",
        "item_count",
        "recovery",
        *contract["sections"].keys(),
    }
    if set(document) != required:
        raise WorkingSetError("Existing working set has an unexpected root schema")
    if document.get("schema_version") != contract["schema_version"]:
        raise WorkingSetError("Existing working-set schema version is unsupported")
    if document.get("repo_scope") != str(repo):
        raise WorkingSetError("Existing working set belongs to a different repository")
    if document.get("lifecycle") != "auxiliary_working_set":
        raise WorkingSetError("Existing working set has an invalid lifecycle")
    if document.get("is_memory_tier") is not False:
        raise WorkingSetError("Existing working set incorrectly claims a memory tier")
    working_set_id = document.get("working_set_id")
    if not isinstance(working_set_id, str) or not ID_PATTERN.fullmatch(working_set_id):
        raise WorkingSetError("Existing working_set_id is invalid")


def _validate_stored_metadata(
    document: Mapping[str, Any], contract: Mapping[str, Any]
) -> datetime:
    _text(document.get("owner"), "owner", 128)
    _parse_timestamp(document.get("created_at"), "created_at")
    updated_at = _parse_timestamp(document.get("updated_at"), "updated_at")
    _parse_timestamp(document.get("expires_at"), "expires_at")
    ttl = document.get("ttl_seconds")
    ttl_contract = contract["ttl_seconds"]
    if (
        type(ttl) is not int
        or not ttl_contract["minimum"] <= ttl <= ttl_contract["maximum"]
    ):
        raise WorkingSetError("Existing working-set TTL is outside the contract")
    if document.get("status") not in contract["status_values"]:
        raise WorkingSetError("Existing working-set status is invalid")
    return updated_at


def _validate_stored_goal(
    document: Mapping[str, Any], contract: Mapping[str, Any]
) -> None:
    goal = document.get("goal")
    if not isinstance(goal, Mapping) or set(goal) != set(
        contract["goal"]["required_fields"]
    ):
        raise WorkingSetError("Existing working-set goal is invalid")
    _text(
        goal.get("summary"),
        "goal.summary",
        contract["capacity"]["maximum_summary_characters"],
    )
    _text(
        goal.get("success_condition"),
        "goal.success_condition",
        contract["capacity"]["maximum_detail_characters"],
    )
    if goal.get("status") not in contract["goal"]["status_values"]:
        raise WorkingSetError("Existing working-set goal status is invalid")


def _validate_stored_sections(
    document: Mapping[str, Any],
    contract: Mapping[str, Any],
    updated_at: datetime,
) -> int:
    total = 0
    for section, statuses in contract["sections"].items():
        entries = document.get(section)
        if not isinstance(entries, list):
            raise WorkingSetError(f"Existing {section} must be an array")
        if len(entries) > contract["capacity"]["maximum_items_per_section"]:
            raise WorkingSetError(f"Existing {section} exceeds its capacity")
        total += len(entries)
        for index, entry in enumerate(entries):
            if not isinstance(entry, Mapping) or entry.get("status") not in statuses:
                raise WorkingSetError(f"Existing {section} contains an invalid entry")
            entry_updated_at = _parse_timestamp(
                entry.get("updated_at"), f"{section}[{index}].updated_at"
            )
            if entry_updated_at > updated_at:
                raise WorkingSetError(
                    f"Existing {section} entry is newer than the working set"
                )
            normalized = _normalize_entry(
                section,
                index,
                entry,
                contract=contract,
                now=entry_updated_at,
            )
            if normalized != entry:
                raise WorkingSetError(
                    f"Existing {section} entry is not in canonical form"
                )
    return total


def _validate_stored_recovery(
    document: Mapping[str, Any], contract: Mapping[str, Any]
) -> None:
    recovery = document.get("recovery")
    if not isinstance(recovery, Mapping) or set(recovery) != {
        "transaction_id",
        "last_operation",
        "previous_state_hash",
        "receipt_relative_path",
    }:
        raise WorkingSetError("Existing working-set recovery metadata is invalid")
    transaction_id = recovery.get("transaction_id")
    if not isinstance(transaction_id, str) or not ID_PATTERN.fullmatch(transaction_id):
        raise WorkingSetError("Existing recovery transaction_id is invalid")
    if recovery.get("last_operation") not in {"apply_update", "apply_expire"}:
        raise WorkingSetError("Existing recovery operation is invalid")
    previous_hash = recovery.get("previous_state_hash")
    if previous_hash is not None and (
        not isinstance(previous_hash, str)
        or not SHA256_PATTERN.fullmatch(previous_hash)
    ):
        raise WorkingSetError("Existing recovery previous_state_hash is invalid")
    expected_receipt = f"{contract['receipt_relative_directory']}/{transaction_id}.json"
    if recovery.get("receipt_relative_path") != expected_receipt:
        raise WorkingSetError("Existing recovery receipt path is invalid")


def _validate_stored_document(
    document: Any, repo: Path, contract: Mapping[str, Any]
) -> None:
    if not isinstance(document, Mapping):
        raise WorkingSetError("Existing working set must be an object")
    _validate_stored_identity(document, repo, contract)
    updated_at = _validate_stored_metadata(document, contract)
    _validate_stored_goal(document, contract)
    total = _validate_stored_sections(document, contract, updated_at)
    if total != document.get("item_count"):
        raise WorkingSetError("Existing working-set item_count is inconsistent")
    if total > contract["capacity"]["maximum_total_items"]:
        raise WorkingSetError("Existing working set exceeds total item capacity")
    _validate_stored_recovery(document, contract)


def _normalize_goal(
    request: Mapping[str, Any], contract: Mapping[str, Any]
) -> dict[str, str]:
    limits = contract["capacity"]
    goal_input = request.get("goal")
    if not isinstance(goal_input, Mapping):
        raise WorkingSetError("goal must be an object")
    unknown_goal = set(goal_input) - set(contract["goal"]["required_fields"])
    if unknown_goal:
        raise WorkingSetError(f"goal has unknown fields: {sorted(unknown_goal)}")
    goal_status = goal_input.get("status", contract["goal"]["status_values"][0])
    if goal_status not in contract["goal"]["status_values"]:
        raise WorkingSetError("goal.status is invalid")
    goal = {
        "summary": _text(
            goal_input.get("summary"),
            "goal.summary",
            limits["maximum_summary_characters"],
        ),
        "success_condition": _text(
            goal_input.get("success_condition"),
            "goal.success_condition",
            limits["maximum_detail_characters"],
        ),
        "status": goal_status,
    }
    return goal


def _normalize_document_metadata(
    request: Mapping[str, Any],
    contract: Mapping[str, Any],
    current: Mapping[str, Any] | None,
    now: datetime,
) -> tuple[str, int, str, datetime]:
    status = request.get("status", contract["default_status"])
    if status not in contract["status_values"]:
        raise WorkingSetError("status is outside the generated contract")
    ttl = request.get("ttl_seconds", contract["ttl_seconds"]["default"])
    ttl_contract = contract["ttl_seconds"]
    if (
        type(ttl) is not int
        or not ttl_contract["minimum"] <= ttl <= ttl_contract["maximum"]
    ):
        raise WorkingSetError("ttl_seconds is outside the generated contract")
    owner = _text(request.get("owner", "owner"), "owner", 128)
    created_at = (
        _parse_timestamp(current["created_at"], "current.created_at")
        if current is not None
        else now
    )
    return status, ttl, owner, created_at


def _normalize_document_sections(
    request: Mapping[str, Any], contract: Mapping[str, Any], now: datetime
) -> tuple[dict[str, list[dict[str, Any]]], int]:
    limits = contract["capacity"]
    sections: dict[str, list[dict[str, Any]]] = {}
    total = 0
    ids: set[str] = set()
    for section in contract["sections"]:
        values = request.get(section, [])
        if not isinstance(values, list):
            raise WorkingSetError(f"{section} must be an array")
        if len(values) > limits["maximum_items_per_section"]:
            raise WorkingSetError(f"{section} exceeds its item capacity")
        entries = [
            _normalize_entry(section, index, value, contract=contract, now=now)
            for index, value in enumerate(values)
        ]
        for entry in entries:
            if entry["id"] in ids:
                raise WorkingSetError(f"Duplicate working-set entry ID: {entry['id']}")
            ids.add(entry["id"])
        sections[section] = entries
        total += len(entries)
    if total > limits["maximum_total_items"]:
        raise WorkingSetError("Working set exceeds total item capacity")
    return sections, total


def _resolve_working_set_id(
    repo: Path,
    request: Mapping[str, Any],
    current: Mapping[str, Any] | None,
    goal: Mapping[str, str],
    created_at: datetime,
) -> str:
    supplied_id = request.get("working_set_id")
    if supplied_id is None and current is not None:
        supplied_id = current.get("working_set_id")
    if supplied_id is None:
        supplied_id = (
            "work-"
            + _sha256(
                f"{repo}\0{goal['summary']}\0{_timestamp(created_at)}".encode("utf-8")
            )[:20]
        )
    return _entry_id("working_set", 0, goal["summary"], supplied_id)


def _normalize_document(
    repo: Path,
    request: Mapping[str, Any],
    *,
    contract: Mapping[str, Any],
    current: Mapping[str, Any] | None,
    previous_hash: str | None,
    now: datetime,
) -> dict[str, Any]:
    allowed = {
        "working_set_id",
        "owner",
        "status",
        "ttl_seconds",
        "goal",
        *contract["sections"].keys(),
    }
    forbidden = {
        value.lower().replace("-", "_") for value in contract["forbidden_field_names"]
    }
    _check_forbidden_keys(request, forbidden)
    unknown = set(request) - allowed
    if unknown:
        raise WorkingSetError(
            f"Working-set request has unknown fields: {sorted(unknown)}"
        )
    limits = contract["capacity"]
    goal = _normalize_goal(request, contract)
    status, ttl, owner, created_at = _normalize_document_metadata(
        request, contract, current, now
    )
    sections, total = _normalize_document_sections(request, contract, now)
    working_set_id = _resolve_working_set_id(repo, request, current, goal, created_at)
    document: dict[str, Any] = {
        "schema_version": contract["schema_version"],
        "working_set_id": working_set_id,
        "repo_scope": str(repo),
        "lifecycle": "auxiliary_working_set",
        "is_memory_tier": False,
        "owner": owner,
        "status": status,
        "goal": goal,
        **sections,
        "created_at": _timestamp(created_at),
        "updated_at": _timestamp(now),
        "expires_at": _timestamp(now + timedelta(seconds=ttl)),
        "ttl_seconds": ttl,
        "item_count": total,
    }
    transaction_seed = {
        "action": "update",
        "repo_scope": str(repo),
        "previous_hash": previous_hash,
        "document": document,
    }
    transaction_id = "working-" + _sha256(_canonical_json(transaction_seed))[:24]
    document["recovery"] = {
        "transaction_id": transaction_id,
        "last_operation": "apply_update",
        "previous_state_hash": previous_hash,
        "receipt_relative_path": (
            f"{contract['receipt_relative_directory']}/{transaction_id}.json"
        ),
    }
    content = _document_bytes(document)
    if len(content) > limits["maximum_document_bytes"]:
        raise WorkingSetError("Working set exceeds the serialized byte limit")
    return document


def _editable_request(
    document: Mapping[str, Any], contract: Mapping[str, Any]
) -> dict[str, Any]:
    """Project stored state back to the exact safe update-request schema."""
    request: dict[str, Any] = {
        "working_set_id": document["working_set_id"],
        "owner": document["owner"],
        "status": document["status"],
        "ttl_seconds": document["ttl_seconds"],
        "goal": dict(document["goal"]),
    }
    for section in contract["sections"]:
        allowed = {
            "id",
            "summary",
            "status",
            "source",
            "created_at",
            *contract["section_optional_fields"][section],
        }
        request[section] = [
            {key: value for key, value in entry.items() if key in allowed}
            for entry in document[section]
        ]
    return request


def _preview_id(
    action: str,
    repo: Path,
    expected_pre_hash: str | None,
    post_hash: str | None,
    transaction_id: str,
) -> str:
    seed = {
        "action": action,
        "repo_scope": str(repo),
        "expected_pre_hash": expected_pre_hash,
        "post_hash": post_hash,
        "transaction_id": transaction_id,
    }
    return "preview-" + _sha256(_canonical_json(seed))[:24]


def preview_update(
    repo_scope: Any,
    request: Mapping[str, Any],
    *,
    contract: Mapping[str, Any] | None = None,
    now: datetime | None = None,
) -> dict[str, Any]:
    if not isinstance(request, Mapping):
        raise WorkingSetError("Working-set update must be a JSON object")
    resolved_contract = dict(contract or load_working_set_contract())
    repo = _canonical_repository(repo_scope)
    current, _, pre_hash = _read_current(repo, resolved_contract)
    document = _normalize_document(
        repo,
        request,
        contract=resolved_contract,
        current=current,
        previous_hash=pre_hash,
        now=_utc_now(now),
    )
    content = _document_bytes(document)
    post_hash = _sha256(content)
    transaction_id = document["recovery"]["transaction_id"]
    preview_id = _preview_id("update", repo, pre_hash, post_hash, transaction_id)
    return {
        "success": True,
        "action": "update",
        "preview_id": preview_id,
        "transaction_id": transaction_id,
        "repo_scope": str(repo),
        "target": str(_paths(repo, resolved_contract)["target"]),
        "expected_pre_hash": pre_hash,
        "post_hash": post_hash,
        "change_required": post_hash != pre_hash,
        "working_set": document,
        "side_effects": "none_preview_only",
        "repository_state_written": False,
    }


def preview_expire(
    repo_scope: Any,
    *,
    contract: Mapping[str, Any] | None = None,
    now: datetime | None = None,
) -> dict[str, Any]:
    """Preview explicit expiry while preserving the goal and all frontier items."""
    resolved_contract = dict(contract or load_working_set_contract())
    repo = _canonical_repository(repo_scope)
    current, content, pre_hash = _read_current(repo, resolved_contract)
    if current is None or content is None or pre_hash is None:
        raise WorkingSetError("Cannot expire an absent working set")
    observed_at = _utc_now(now)
    already_expired = observed_at >= _parse_timestamp(
        current["expires_at"], "expires_at"
    )
    document = dict(current)
    if already_expired:
        post_content = content
        transaction_id = current["recovery"]["transaction_id"]
    else:
        document["updated_at"] = _timestamp(observed_at)
        document["expires_at"] = _timestamp(observed_at)
        seed = {
            "action": "expire",
            "repo_scope": str(repo),
            "previous_hash": pre_hash,
            "document": {
                key: value for key, value in document.items() if key != "recovery"
            },
        }
        transaction_id = "working-" + _sha256(_canonical_json(seed))[:24]
        document["recovery"] = {
            "transaction_id": transaction_id,
            "last_operation": "apply_expire",
            "previous_state_hash": pre_hash,
            "receipt_relative_path": (
                f"{resolved_contract['receipt_relative_directory']}/"
                f"{transaction_id}.json"
            ),
        }
        _validate_stored_document(document, repo, resolved_contract)
        post_content = _document_bytes(document)
    post_hash = _sha256(post_content)
    return {
        "success": True,
        "action": "expire",
        "preview_id": _preview_id("expire", repo, pre_hash, post_hash, transaction_id),
        "transaction_id": transaction_id,
        "repo_scope": str(repo),
        "target": str(_paths(repo, resolved_contract)["target"]),
        "expected_pre_hash": pre_hash,
        "post_hash": post_hash,
        "change_required": not already_expired,
        "working_set": document,
        "side_effects": "none_preview_only",
        "repository_state_written": False,
    }


def preview_clear(
    repo_scope: Any,
    *,
    contract: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    resolved_contract = dict(contract or load_working_set_contract())
    repo = _canonical_repository(repo_scope)
    current, _, pre_hash = _read_current(repo, resolved_contract)
    transaction_seed = {
        "action": "clear",
        "repo_scope": str(repo),
        "expected_pre_hash": pre_hash,
    }
    transaction_id = "working-" + _sha256(_canonical_json(transaction_seed))[:24]
    return {
        "success": True,
        "action": "clear",
        "preview_id": _preview_id("clear", repo, pre_hash, None, transaction_id),
        "transaction_id": transaction_id,
        "repo_scope": str(repo),
        "target": str(_paths(repo, resolved_contract)["target"]),
        "expected_pre_hash": pre_hash,
        "post_hash": None,
        "change_required": current is not None,
        "confirmation_required": resolved_contract["transactions"][
            "clear_confirmation"
        ],
        "side_effects": "none_preview_only",
        "repository_state_written": False,
    }


def _validate_preview(
    repo: Path,
    preview: Mapping[str, Any],
    action: str,
    contract: Mapping[str, Any],
) -> bytes | None:
    if preview.get("action") != action or preview.get("repo_scope") != str(repo):
        raise WorkingSetError("Preview action or repository scope does not match")
    transaction_id = preview.get("transaction_id")
    if not isinstance(transaction_id, str) or not ID_PATTERN.fullmatch(transaction_id):
        raise WorkingSetError("Preview transaction_id is invalid")
    expected_pre_hash = preview.get("expected_pre_hash")
    post_hash = preview.get("post_hash")
    content: bytes | None = None
    if action in {"update", "expire"}:
        document = preview.get("working_set")
        _validate_stored_document(document, repo, contract)
        content = _document_bytes(document)
        if _sha256(content) != post_hash:
            raise WorkingSetError("Preview working-set post_hash does not match")
        if document["recovery"]["transaction_id"] != transaction_id:
            raise WorkingSetError("Preview recovery transaction_id does not match")
        expected_operation = "apply_update" if action == "update" else "apply_expire"
        if (
            preview.get("change_required")
            and document["recovery"]["last_operation"] != expected_operation
        ):
            raise WorkingSetError("Preview recovery operation does not match action")
    elif post_hash is not None:
        raise WorkingSetError("Clear preview must have an absent post_hash")
    expected_preview_id = _preview_id(
        action, repo, expected_pre_hash, post_hash, transaction_id
    )
    if preview.get("preview_id") != expected_preview_id:
        raise WorkingSetError("Preview ID does not match its exact content")
    return content


def _atomic_write(path: Path, content: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temporary_name = tempfile.mkstemp(prefix=f".{path.name}.", dir=path.parent)
    temporary = Path(temporary_name)
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(content)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, path)
    except Exception:
        temporary.unlink(missing_ok=True)
        raise


def _write_json(path: Path, value: Mapping[str, Any]) -> None:
    _atomic_write(path, _document_bytes(value))


@contextmanager
def _transaction_lock(path: Path, transaction_id: str) -> Iterator[None]:
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        descriptor = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    except FileExistsError as exc:
        raise WorkingSetError(
            "Working-set transaction lock already exists; inspect before "
            f"recovery: {path}"
        ) from exc
    try:
        payload = _document_bytes(
            {
                "transaction_id": transaction_id,
                "created_at": _timestamp(_utc_now()),
                "pid": os.getpid(),
            }
        )
        with os.fdopen(descriptor, "wb") as handle:
            handle.write(payload)
            handle.flush()
            os.fsync(handle.fileno())
        yield
    finally:
        try:
            path.unlink()
        except FileNotFoundError:
            pass


def _receipt_paths(
    paths: Mapping[str, Path], transaction_id: str
) -> tuple[Path, Path, Path]:
    root = paths["receipts"]
    return (
        root / f"{transaction_id}.json",
        root / f"{transaction_id}.preimage",
        root / f"{transaction_id}.displaced",
    )


def _pending_receipt(
    *,
    action: str,
    preview: Mapping[str, Any],
    receipt_path: Path,
    backup_path: Path,
    now: datetime,
) -> dict[str, Any]:
    return {
        "schema_version": 1,
        "receipt_id": preview["transaction_id"],
        "status": "pending",
        "action": action,
        "repo_scope": preview["repo_scope"],
        "target": preview["target"],
        "preview_id": preview["preview_id"],
        "pre_hash": preview["expected_pre_hash"],
        "expected_post_hash": preview["post_hash"],
        "backup_path": str(backup_path) if preview["expected_pre_hash"] else None,
        "receipt_path": str(receipt_path),
        "created_at": _timestamp(now),
    }


def _apply_preview_context(
    repo_scope: Any,
    preview: Mapping[str, Any],
    preview_ack: str,
    clear_confirmation: str | None,
    contract: Mapping[str, Any] | None,
) -> tuple[dict[str, Any], Path, str, bytes | None]:
    if not isinstance(preview, Mapping):
        raise WorkingSetError("preview must be a JSON object")
    resolved_contract = dict(contract or load_working_set_contract())
    repo = _canonical_repository(repo_scope)
    action = preview.get("action")
    if action not in {"update", "expire", "clear"}:
        raise WorkingSetError("Only update, expire, or clear previews can be applied")
    content = _validate_preview(repo, preview, action, resolved_contract)
    if preview_ack != preview.get("preview_id"):
        raise WorkingSetError("Apply requires acknowledgement of the exact preview ID")
    if (
        action == "clear"
        and clear_confirmation
        != resolved_contract["transactions"]["clear_confirmation"]
    ):
        raise WorkingSetError("Clear requires the exact owner confirmation phrase")
    return resolved_contract, repo, action, content


def _apply_target_change(
    paths: Mapping[str, Path],
    preview: Mapping[str, Any],
    action: str,
    content: bytes | None,
    current_hash: str | None,
    backup_path: Path,
) -> str | None:
    if current_hash is not None:
        _atomic_write(backup_path, paths["target"].read_bytes())
        if _hash_file(backup_path) != current_hash:
            raise WorkingSetError("Working-set preimage verification failed")
    if action in {"update", "expire"}:
        if content is None:
            raise WorkingSetError("Update preview has no document bytes")
        _atomic_write(paths["target"], content)
    else:
        paths["target"].unlink()
    observed_post_hash = _hash_file(paths["target"])
    if observed_post_hash != preview.get("post_hash"):
        raise WorkingSetError("Working-set post-state verification failed")
    return observed_post_hash


def _run_apply_transaction(
    paths: Mapping[str, Path],
    preview: Mapping[str, Any],
    action: str,
    content: bytes | None,
) -> str:
    transaction_id = preview["transaction_id"]
    receipt_path, backup_path, _ = _receipt_paths(paths, transaction_id)
    with _transaction_lock(paths["lock"], transaction_id):
        if receipt_path.exists() or backup_path.exists():
            raise WorkingSetError(
                "Transaction receipt already exists; refusing overwrite"
            )
        current_hash = _hash_file(paths["target"])
        if current_hash != preview.get("expected_pre_hash"):
            raise WorkingSetError("Working-set state drifted after preview")
        receipt = _pending_receipt(
            action=action,
            preview=preview,
            receipt_path=receipt_path,
            backup_path=backup_path,
            now=_utc_now(),
        )
        _write_json(receipt_path, receipt)
        try:
            observed_post_hash = _apply_target_change(
                paths, preview, action, content, current_hash, backup_path
            )
            receipt.update(
                {
                    "status": "ready",
                    "post_hash": observed_post_hash,
                    "verified_at": _timestamp(_utc_now()),
                }
            )
            _write_json(receipt_path, receipt)
        except Exception as exc:
            receipt.update(
                {
                    "status": "cancelled",
                    "cancel_reason": str(exc),
                    "observed_post_hash": _hash_file(paths["target"]),
                    "cancelled_at": _timestamp(_utc_now()),
                }
            )
            _write_json(receipt_path, receipt)
            raise
    return transaction_id


def apply_preview(
    repo_scope: Any,
    preview: Mapping[str, Any],
    preview_ack: str,
    *,
    clear_confirmation: str | None = None,
    contract: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    resolved_contract, repo, action, content = _apply_preview_context(
        repo_scope, preview, preview_ack, clear_confirmation, contract
    )
    if not preview.get("change_required"):
        return {
            "success": True,
            "changed": False,
            "action": action,
            "repo_scope": str(repo),
            "target": preview["target"],
            "receipt_id": None,
        }
    paths = _paths(repo, resolved_contract)
    transaction_id = _run_apply_transaction(paths, preview, action, content)
    return {
        "success": True,
        "changed": True,
        "action": action,
        "repo_scope": str(repo),
        "target": str(paths["target"]),
        "receipt_id": transaction_id,
        "post_hash": preview.get("post_hash"),
    }


def inspect_working_set(
    repo_scope: Any,
    *,
    contract: Mapping[str, Any] | None = None,
    now: datetime | None = None,
    expected_hash: str | None = None,
    include_orientation: bool = False,
) -> dict[str, Any]:
    resolved_contract = dict(contract or load_working_set_contract())
    repo = _canonical_repository(repo_scope)
    paths = _paths(repo, resolved_contract)
    _check_inspection_hash(paths["target"], expected_hash)
    lock_present = paths["lock"].exists()
    try:
        document, content, state_hash = _read_current(repo, resolved_contract)
    except WorkingSetError as exc:
        _check_inspection_hash(paths["target"], expected_hash)
        return {
            "success": False,
            "state": "invalid",
            "repo_scope": str(repo),
            "target": str(paths["target"]),
            "lock_present": lock_present,
            "recovery_required": True,
            "error": str(exc),
        }
    if document is None:
        _check_inspection_hash(paths["target"], expected_hash)
        return {
            "success": True,
            "state": "absent",
            "repo_scope": str(repo),
            "target": str(paths["target"]),
            "lock_present": lock_present,
            "recovery_required": lock_present,
            "is_memory_tier": False,
        }
    observed_at = _utc_now(now)
    expired = observed_at >= _parse_timestamp(document["expires_at"], "expires_at")
    canonical_alignment, current_task_context = _canonical_programme_alignment(
        repo, document, include_task_context=include_orientation
    )
    if canonical_alignment.get("canonical_guidance_usable") is not None and (
        expired or document["status"] != "active" or lock_present
    ):
        canonical_alignment["frontier_guidance_usable"] = False
        canonical_alignment["next_action_binding"] = {
            **canonical_alignment["next_action_binding"],
            "frontier_state": "recovery_required"
            if lock_present
            else "expired"
            if expired
            else document["status"],
        }
    orientation = (
        _current_orientation(
            document,
            current_task_context,
            frontier_path=paths["target"],
            frontier_hash=state_hash,
            canonical_alignment=canonical_alignment,
        )
        if include_orientation
        else None
    )
    if expected_hash is not None and state_hash != expected_hash:
        raise WorkingSetError("Working-set source drifted from the expected hash")
    _check_inspection_hash(paths["target"], expected_hash)
    effective_state = document["status"]
    if expired:
        effective_state = "expired"
    elif canonical_alignment["state"] == "contradictory_stale":
        effective_state = "contradictory_stale"
    result = {
        "success": True,
        "state": "recovery_required" if lock_present else effective_state,
        "stored_status": document["status"],
        "effective_expired": expired,
        "automatic_transition_performed": False,
        "repo_scope": str(repo),
        "target": str(paths["target"]),
        "state_hash": state_hash,
        "serialized_bytes": len(content or b""),
        "lock_present": lock_present,
        "recovery_required": lock_present,
        "is_memory_tier": False,
        "canonical_alignment": canonical_alignment,
        "working_set": document,
        "editable_request": _editable_request(document, resolved_contract),
    }
    if orientation is not None:
        result["orientation"] = orientation
    return result


def _canonical_orientation_without_frontier(repo, inspected, expansion):
    alignment, task = _canonical_programme_alignment(
        repo, {}, include_task_context=True
    )
    if "canonical_guidance_usable" not in alignment:
        return None
    action = alignment.get("canonical_next_action")
    state = inspected.get("state", "unavailable")
    alignment["next_action_binding"] = {
        **alignment["next_action_binding"],
        "frontier_state": state,
    }
    return {
        "schema_version": 1,
        "view": "anisguard_current_orientation",
        "success": alignment["canonical_guidance_usable"],
        "status": "ready"
        if action and task and task.get("status") == "available"
        else "incomplete",
        "repo_scope": str(repo),
        "is_memory_tier": False,
        "goal": alignment.get("canonical_goal"),
        "current_task": task,
        "active_next_action": action,
        "frontier_state": state,
        "canonical_alignment": {
            k: v
            for k, v in alignment.items()
            if k not in {"canonical_next_action", "canonical_goal"}
        },
        "frontier_source": {
            "path": inspected.get(
                "target", str(state_path(repo, ".agents/working/working-set-v1.json"))
            ),
            "sha256": None,
        },
        "frontier_inventory": {
            "total_count": None if state == "invalid" else 0,
            "included_count": 0,
            "omitted_counts": {},
        },
        "details_needed": True,
        "full_inspection": {"cwd": str(repo), "command": expansion},
    }


def inspect_working_set_orientation(
    repo_scope: Any,
    *,
    contract: Mapping[str, Any] | None = None,
    now: datetime | None = None,
    expected_hash: str | None = None,
) -> dict[str, Any]:
    """Return a bounded, versioned view of the current task and next action."""
    inspected = inspect_working_set(
        repo_scope,
        contract=contract,
        now=now,
        expected_hash=expected_hash,
        include_orientation=True,
    )
    repo = inspected.get("repo_scope", str(repo_scope))
    expansion = ["python3", "working_set.py", "inspect", "--repo", repo]
    frontier_hash = inspected.get("state_hash")
    if frontier_hash:
        expansion.extend(["--expected-hash", frontier_hash])
    if not inspected.get("success") or "working_set" not in inspected:
        canonical = _canonical_orientation_without_frontier(
            _canonical_repository(repo_scope), inspected, expansion
        )
        if canonical is not None:
            _brief_response_bytes(canonical)
            return canonical
        result = {
            "schema_version": 1,
            "view": "anisguard_current_orientation",
            "success": inspected.get("success", False),
            "status": inspected.get("state", "unavailable"),
            "repo_scope": repo,
            "is_memory_tier": False,
            "details_needed": True,
            "omitted_fields": ["goal", "current_task", "active_next_action"],
            "error": inspected.get("error"),
            "full_inspection": {"cwd": repo, "command": expansion},
        }
        _brief_response_bytes(result)
        return result

    document = inspected["working_set"]
    orientation = inspected["orientation"]
    current_task = orientation.get("current_task")
    action_pointer = orientation.get("active_next_action")
    actions = document.get("next_actions", [])
    canonical_mode = (
        inspected["canonical_alignment"].get("alignment_basis")
        == "canonical_ledger_action"
    )
    active_action = (
        action_pointer
        if canonical_mode
        else next(
            (
                item
                for item in actions
                if isinstance(item, Mapping)
                and action_pointer
                and item.get("id") == action_pointer.get("id")
            ),
            None,
        )
    )
    active_action_view: dict[str, Any] | None = None
    if active_action is not None:
        active_action_view = {
            key: active_action[key]
            for key in ("id", "status", "summary", "source")
            if key in active_action
        }
        omitted_action_fields = [
            key
            for key in ("stop_condition", "evidence_requirements", "dependencies")
            if key in active_action
        ]
        if omitted_action_fields:
            active_action_view["omitted_fields"] = omitted_action_fields

    included_by_section = {
        section: 0 for section in (contract or load_working_set_contract())["sections"]
    }
    if active_action_view is not None and not canonical_mode:
        included_by_section["next_actions"] = 1
    omitted_counts = {
        section: len(document.get(section, [])) - included_by_section[section]
        for section in included_by_section
    }
    task_ready = bool(current_task and current_task.get("status") == "available")
    details_needed = (
        any(omitted_counts.values())
        or not task_ready
        or bool(current_task and current_task.get("acceptance_truncated"))
        or bool(action_pointer and not active_action_view)
        or bool(active_action_view and active_action_view.get("omitted_fields"))
    )
    result = {
        "schema_version": 1,
        "view": "anisguard_current_orientation",
        "success": True,
        "status": orientation.get("status", "incomplete"),
        "repo_scope": repo,
        "is_memory_tier": False,
        "working_set_id": document["working_set_id"],
        "frontier_state": inspected["state"],
        "goal": orientation.get("canonical_goal")
        if canonical_mode
        else document["goal"],
        "current_task": current_task,
        "active_next_action": active_action_view,
        "canonical_alignment": {
            key: inspected["canonical_alignment"][key]
            for key in (
                "state",
                "alignment_basis",
                "semantic_alignment",
                "frontier_guidance_usable",
                "conflicting_completed_tasks",
                "next_action_binding",
                "canonical_guidance_usable",
            )
            if key in inspected["canonical_alignment"]
        },
        "frontier_source": orientation["frontier_source"],
        "frontier_inventory": {
            "total_count": document["item_count"],
            "included_count": sum(included_by_section.values()),
            "omitted_counts": omitted_counts,
        },
        "details_needed": details_needed,
        "full_inspection": {
            "cwd": repo,
            "command": expansion,
        },
    }
    _brief_response_bytes(result)
    if result["response_bytes"] > ORIENTATION_MAX_BYTES:
        unavailable = {
            "schema_version": 1,
            "view": "anisguard_current_orientation",
            "success": False,
            "status": "orientation_unavailable",
            "repo_scope": repo,
            "is_memory_tier": False,
            "brief_error": "Current orientation exceeds 4096 bytes; use full inspection.",
            "omitted_fields": ["goal", "current_task", "active_next_action"],
            "details_needed": True,
            "full_inspection": {
                "cwd": repo,
                "command": expansion,
                "expected_frontier_hash": frontier_hash,
            },
            "max_response_bytes": ORIENTATION_MAX_BYTES,
        }
        _brief_response_bytes(unavailable)
        return unavailable
    return result


def _check_inspection_hash(target: Path, expected_hash: str | None) -> None:
    if expected_hash is None:
        return
    if not isinstance(expected_hash, str) or not SHA256_PATTERN.fullmatch(
        expected_hash
    ):
        raise WorkingSetError("expected_hash must be a SHA-256 digest")
    if _hash_file(target) != expected_hash:
        raise WorkingSetError("Working-set source drifted from the expected hash")


def _brief_response_bytes(result: dict[str, Any]) -> int:
    # Count the complete canonical UTF-8 JSON plus the CLI's final newline,
    # including the byte-count field itself.
    result["response_bytes"] = 0
    while True:
        size = len(_canonical_json(result)) + 1
        if result["response_bytes"] == size:
            return size
        result["response_bytes"] = size


def _brief_capacity_error(result: dict[str, Any]) -> dict[str, Any]:
    result.update(
        success=False,
        inspection_state=result["state"],
        state="brief_unavailable",
        brief_error="Required inspection fields exceed 4096 bytes; inspect in full.",
        details_needed=True,
    )
    # Never cut a goal, warning, error or source locator mid-field. If essential
    # content cannot fit, identify the whole omitted fields and refuse the view.
    for field in (
        "canonical_alignment",
        "goal",
        "error",
        "source",
        "repo_scope",
    ):
        if _brief_response_bytes(result) <= BRIEF_MAX_BYTES:
            break
        if field in result:
            del result[field]
            result["omitted_fields"].append(field)
    if _brief_response_bytes(result) > BRIEF_MAX_BYTES:
        result = {
            "success": False,
            "state": "brief_unavailable",
            "brief_error": "Inspection envelope exceeds 4096 bytes; inspect in full.",
            "omitted_fields": ["inspection"],
            "max_response_bytes": BRIEF_MAX_BYTES,
            "details_needed": True,
        }
        _brief_response_bytes(result)
    return result


def _brief_candidates(
    document: Mapping[str, Any], contract: Mapping[str, Any]
) -> Iterator[tuple[str, dict[str, Any]]]:
    priorities = {
        "next_actions": {"pending", "in_progress", "blocked"},
        # Resolved contradictions can contain the latest owner correction.
        # Status is not a reliable semantic filter for correction evidence.
        "contradictions": None,
        "gaps": {"open"},
        "pending_decisions": {"pending"},
        "questions": {"open", "blocked"},
        "hypotheses": {"active"},
        "evidence_pointers": None,
        "tried_approaches": None,
    }
    deferred = []
    for section in dict.fromkeys((*priorities, *contract["sections"])):
        live = priorities.get(section)
        for item in document.get(section, []):
            if live is None or item["status"] in live:
                yield section, item
            else:
                deferred.append((section, item))
    yield from deferred


def _controller_orientation_matches(repo: Path, source_path, expected_hash) -> bool:
    """Validate state through its own guard while retaining the real source repo."""
    if not isinstance(expected_hash, str) or not SHA256_PATTERN.fullmatch(
        expected_hash
    ):
        return False
    try:
        target = _paths(repo, load_working_set_contract())["target"]
        if source_path in {
            str(target),
            load_working_set_contract()["target_relative_path"],
        }:
            target = storage_layout(repo).path(target, exists=True)
            with target.open("rb") as stream:
                content = stream.read(1024 * 1024 + 1)
            return len(content) <= 1024 * 1024 and _sha256(content) == expected_hash
    except (OSError, ValueError):
        return False
    return _controller_source_matches(repo, source_path, expected_hash)


def _contains_linked_component(repo: Path, path: Path) -> bool:
    current = repo
    for component in path.relative_to(repo).parts:
        current /= component
        if current.is_symlink():
            return True
    return False


def _controller_source_matches(repo: Path, source_path, expected_hash: str) -> bool:
    """Verify an orientation locator still names the exact in-repo bytes."""
    if not isinstance(source_path, str) or not isinstance(expected_hash, str):
        return False
    if not re.fullmatch(r"[0-9a-f]{64}", expected_hash):
        return False
    path = Path(source_path)
    if ".." in path.parts:
        return False
    path = path if path.is_absolute() else repo / path
    try:
        layout = storage_layout(repo)
        if (
            layout.explicit
            and layout.state_root != repo / ".agents"
            and path.is_relative_to(repo / ".agents")
        ):
            return False
        # Check the supplied path before resolution can hide a linked component.
        if _contains_linked_component(repo, path):
            return False
        resolved = path.resolve(strict=True)
        if _contains_linked_component(repo, resolved):
            return False
        if not resolved.is_file():
            return False
        with resolved.open("rb") as stream:
            content = stream.read(1024 * 1024 + 1)
        if len(content) > 1024 * 1024:
            return False
        digest = hashlib.sha256(content).hexdigest()
    except (OSError, RuntimeError, ValueError):
        return False
    return digest == expected_hash


def _controller_task_projection(
    repo, orientation, canonical_mode, task, action, frontier, task_source
):
    """Assemble bounded controller fields after scope and source verification."""
    alignment = orientation.get("canonical_alignment", {})

    def bounded_string(value, maximum):
        return value if isinstance(value, str) and len(value) <= maximum else None

    task_id = bounded_string(task.get("task_id"), 80)
    title = bounded_string(task.get("title"), 200)
    acceptance = bounded_string(task.get("acceptance"), 2000)
    task_state = bounded_string(task.get("task_state"), 80)
    task_status = bounded_string(task.get("status"), 48)
    task_pointer = bounded_string(task_source.get("json_pointer"), 120)
    action_view = None
    if isinstance(action, dict):
        action_id = bounded_string(action.get("id"), 160)
        action_status = bounded_string(action.get("status"), 48)
        summary = bounded_string(action.get("summary"), 1400)
        if action_id and action_status and summary:
            action_view = {
                "id": action_id,
                "status": action_status,
                "summary": summary,
                "omitted_fields": [
                    field
                    for field in action.get("omitted_fields", [])
                    if isinstance(field, str) and len(field) <= 64
                ][:8],
            }
    if action_view is not None and canonical_mode:
        action_view["source"] = action.get("source")
    goal = orientation.get("goal")
    goal_view = None
    if isinstance(goal, dict):
        goal_view = {
            key: value[:600]
            for key in ("status", "summary", "success_condition")
            if isinstance((value := goal.get(key)), str)
        }
    if goal_view is not None and canonical_mode:
        goal_view["source"] = goal.get("source")
        goal_view["summary_truncated"] = goal.get("summary_truncated") is True
    inventory = orientation.get("frontier_inventory")
    omitted = inventory.get("omitted_counts") if isinstance(inventory, dict) else None
    omitted_view = {}
    if isinstance(omitted, dict):
        omitted_view = {
            key: value
            for key, value in list(omitted.items())[:8]
            if isinstance(key, str) and type(value) is int and value >= 0
        }
    complete = bool(task_id and title and task_state and task_status and action_view)
    res = {
        "schema_version": 1,
        "repo_scope": str(repo),
        "status": "available" if complete else "incomplete",
        **(
            {
                "action_origin": "canonical_ledger",
                "next_action_binding": alignment.get("next_action_binding", {}),
            }
            if canonical_mode
            else {}
        ),
        "current_task": {
            key: value
            for key, value in {
                "task_id": task_id,
                "title": title,
                "state": task_state,
                "orientation_status": task_status,
                "acceptance": acceptance,
                "acceptance_truncated": task.get("acceptance_truncated") is True,
                "source": {
                    "path": task_source.get("path"),
                    "json_pointer": task_pointer,
                    "sha256": task_source.get("sha256"),
                },
            }.items()
            if value is not None
        },
        "active_next_action": action_view,
        "goal": goal_view,
        "frontier": {
            "path": str(
                Path(".agents")
                / Path(frontier["path"]).relative_to(storage_layout(repo).state_root)
            ),
            "sha256": frontier["sha256"],
            "omitted_counts": omitted_view,
            "details_needed": orientation.get("details_needed") is True,
        },
        "semantic_alignment": orientation.get("canonical_alignment", {}).get(
            "semantic_alignment", "not_evaluated"
        ),
    }
    # Saved focus belongs to an acknowledged conversation scope. This canonical
    # repository projection has no caller identity, so it must never expose it.
    return res


def _controller_orientation_failure(orientation):
    """Keep invalid canonical guidance distinct from unavailable frontier state."""
    failed_alignment = orientation.get("canonical_alignment", {})
    if failed_alignment.get("canonical_guidance_usable") is False:
        return {
            "status": "unavailable",
            "reason": "canonical_plan_invalid",
            "next_action_binding": failed_alignment.get("next_action_binding", {}),
        }
    status = orientation.get("status")
    if not isinstance(status, str) or not re.fullmatch(r"[a-z_]{1,48}", status):
        status = "orientation_unavailable"
    return {"status": "unavailable", "reason": status}


def inspect_controller_task_context(repo_scope) -> dict:
    """Project current task evidence without copying history or inferring alignment."""
    repo = _canonical_repository(repo_scope)
    try:
        orientation = inspect_working_set_orientation(str(repo))
    except Exception as error:
        return {
            "status": "unavailable",
            "reason": "orientation_read_failed",
            "error_type": type(error).__name__,
        }
    if not isinstance(orientation, dict):
        return {"status": "unavailable", "reason": "malformed_orientation"}
    if orientation.get("repo_scope") != str(repo):
        return {"status": "unavailable", "reason": "scope_mismatch"}
    if orientation.get("success") is not True:
        return _controller_orientation_failure(orientation)

    alignment = orientation.get("canonical_alignment", {})
    canonical_mode = alignment.get("alignment_basis") == "canonical_ledger_action"
    if canonical_mode and alignment.get("canonical_guidance_usable") is not True:
        return {
            "status": "unavailable",
            "reason": "canonical_plan_invalid",
            "next_action_binding": alignment.get("next_action_binding", {}),
        }
    frontier_state = orientation.get("frontier_state")
    if frontier_state != "active" and not canonical_mode:
        return {
            "status": "unavailable",
            "reason": "frontier_not_active",
            "frontier_state": frontier_state,
        }

    task = orientation.get("current_task")
    action = orientation.get("active_next_action")
    frontier = orientation.get("frontier_source")
    if not isinstance(task, dict) or not isinstance(frontier, dict):
        return {"status": "unavailable", "reason": "malformed_orientation"}
    task_source = task.get("source")
    if not isinstance(task_source, dict):
        return {"status": "unavailable", "reason": "missing_task_provenance"}
    if not _controller_orientation_matches(
        repo, task_source.get("path"), task_source.get("sha256")
    ) or (
        not canonical_mode
        and not _controller_orientation_matches(
            repo, frontier.get("path"), frontier.get("sha256")
        )
    ):
        return {"status": "unavailable", "reason": "source_drift"}

    return _controller_task_projection(
        repo, orientation, canonical_mode, task, action, frontier, task_source
    )


def controller_task_context_current(repo_scope, context: Mapping[str, Any]) -> bool:
    """Recheck authoritative sources; a temporary mirror cannot revoke the plan."""
    repo = _canonical_repository(repo_scope)
    task = context.get("current_task")
    frontier = context.get("frontier")
    if context.get("action_origin") == "canonical_ledger":
        source = task.get("source") if isinstance(task, Mapping) else None
        return bool(
            isinstance(source, Mapping)
            and context.get("repo_scope") == str(repo)
            and _controller_orientation_matches(
                repo, source.get("path"), source.get("sha256")
            )
        )
    if not isinstance(task, dict) or not isinstance(frontier, dict):
        return False
    source = task.get("source")
    return bool(
        isinstance(source, dict)
        and context.get("repo_scope") == str(repo)
        and _controller_orientation_matches(
            repo, source.get("path"), source.get("sha256")
        )
        and _controller_orientation_matches(
            repo, frontier.get("path"), frontier.get("sha256")
        )
    )


def inspect_working_set_brief(
    repo_scope: Any,
    *,
    contract: Mapping[str, Any] | None = None,
    now: datetime | None = None,
    expected_hash: str | None = None,
) -> dict[str, Any]:
    """Disclose whole frontier items under a complete 4096-byte response cap.

    The hash binds the working-state source, not the canonical ledger or a later
    clock observation. Alignment and expiry are evaluated at each inspection.
    Omitted entries are not supplied facts; this is not a semantic sufficiency
    judgment, a state write, or a new memory tier.
    """
    resolved_contract = dict(contract or load_working_set_contract())
    repo = _canonical_repository(repo_scope)
    try:
        inspected = inspect_working_set(
            repo, contract=resolved_contract, now=now, expected_hash=expected_hash
        )
        _check_inspection_hash(Path(inspected["target"]), inspected.get("state_hash"))
    except WorkingSetError as exc:
        inspected = {
            "success": False,
            "state": "refused",
            "repo_scope": str(repo),
            "error": str(exc),
        }
    document = inspected.get("working_set", {})
    result = {
        key: value
        for key, value in inspected.items()
        if key not in {"working_set", "editable_request", "target", "serialized_bytes"}
    }
    result.update(
        disclosure="brief_whole_entries",
        max_response_bytes=BRIEF_MAX_BYTES,
        omitted_fields=["editable_request", "working_set_metadata"],
        source={
            "locator": resolved_contract["target_relative_path"],
            "sha256": inspected.get("state_hash"),
            "bytes": inspected.get("serialized_bytes"),
        },
        expansion={
            "operation": "inspect",
            "expected_hash": inspected.get("state_hash"),
            "scope": "same repo_scope",
            "hash_binds": "working_state_only; alignment and expiry are rechecked",
        },
        sections={section: [] for section in resolved_contract["sections"]},
        omitted_counts={
            section: len(document.get(section, []))
            for section in resolved_contract["sections"]
        },
        included_count=0,
        total_count=document.get("item_count", 0),
        details_needed=bool(document.get("item_count")),
        coverage="Included entries are whole; omitted entries are not supplied.",
    )
    if document:
        result.update(
            working_set_id=document["working_set_id"],
            goal=document["goal"],
            expires_at=document["expires_at"],
        )
    if _brief_response_bytes(result) > BRIEF_MAX_BYTES:
        return _brief_capacity_error(result)
    for section, item in _brief_candidates(document, resolved_contract):
        result["sections"][section].append(item)
        result["omitted_counts"][section] -= 1
        result["included_count"] += 1
        result["details_needed"] = any(result["omitted_counts"].values())
        if _brief_response_bytes(result) > BRIEF_MAX_BYTES:
            result["sections"][section].pop()
            result["omitted_counts"][section] += 1
            result["included_count"] -= 1
        result["details_needed"] = True
    _brief_response_bytes(result)
    return result


def _checkpoint_next_step(
    value: Any,
    document: Mapping[str, Any],
    maximum_characters: int,
) -> str | None:
    if value is None:
        pending = next(
            (
                item["summary"]
                for item in document["next_actions"]
                if item["status"] in {"pending", "in_progress", "blocked"}
            ),
            None,
        )
        return (
            _text(pending, "checkpoint.next_step", maximum_characters)
            if pending
            else None
        )
    if value == "":
        return None
    return _text(value, "checkpoint.next_step", maximum_characters)


def propose_memory_checkpoint(
    repo_scope: Any,
    request: Mapping[str, Any] | None = None,
    *,
    contract: Mapping[str, Any] | None = None,
    now: datetime | None = None,
) -> dict[str, Any]:
    """Build a bounded native checkpoint call without writing durable memory."""
    if request is None:
        request = {}
    if not isinstance(request, Mapping):
        raise WorkingSetError("Checkpoint proposal request must be a JSON object")
    allowed = {"kind", "summary", "evidence", "confidence", "next_step"}
    unknown = set(request) - allowed
    if unknown:
        raise WorkingSetError(
            f"Checkpoint proposal has unknown fields: {sorted(unknown)}"
        )
    resolved_contract = dict(contract or load_working_set_contract())
    repo = _canonical_repository(repo_scope)
    inspected = inspect_working_set(repo, contract=resolved_contract, now=now)
    if not inspected.get("success") or inspected.get("working_set") is None:
        raise WorkingSetError(
            "A valid working set is required for a checkpoint proposal"
        )
    if inspected.get("recovery_required"):
        raise WorkingSetError("Working-set recovery must be resolved before proposal")
    document = inspected["working_set"]
    state_hash = inspected["state_hash"]
    proposal_contract = resolved_contract["promotion"]["checkpoint_proposal"]
    kind = request.get("kind", "handoff")
    if kind not in proposal_contract["kind_values"]:
        raise WorkingSetError("Checkpoint kind is outside the native MCP schema")
    confidence = request.get("confidence", "verified")
    if confidence not in proposal_contract["confidence_values"]:
        raise WorkingSetError("Checkpoint confidence is outside the native MCP schema")
    summary = _text(
        request.get("summary", document["goal"]["summary"]),
        "checkpoint.summary",
        proposal_contract["maximum_summary_characters"],
    )
    default_evidence = (
        f"working-set {document['working_set_id']} sha256:{state_hash}; "
        f"state={inspected['state']}; items={document['item_count']}"
    )
    evidence = _text(
        request.get("evidence", default_evidence),
        "checkpoint.evidence",
        proposal_contract["maximum_evidence_characters"],
    )
    next_step = _checkpoint_next_step(
        request.get("next_step"),
        document,
        proposal_contract["maximum_next_step_characters"],
    )
    arguments = {
        "repo_scope": str(repo),
        "kind": kind,
        "summary": summary,
        "evidence": evidence,
        "confidence": confidence,
    }
    if next_step is not None:
        arguments["next_step"] = next_step
    proposal_seed = {
        "source_hash": state_hash,
        "working_set_id": document["working_set_id"],
        "arguments": arguments,
    }
    return {
        "success": True,
        "action": "propose_checkpoint",
        "proposal_id": "checkpoint-proposal-"
        + _sha256(_canonical_json(proposal_seed))[:20],
        "repo_scope": str(repo),
        "source": {
            "kind": "auxiliary_working_set",
            "working_set_id": document["working_set_id"],
            "state_hash": state_hash,
            "state": inspected["state"],
            "updated_at": document["updated_at"],
            "expires_at": document["expires_at"],
            "is_memory_tier": False,
        },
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


def _resolve_native_binary(binary_path: str | os.PathLike[str] | None = None) -> Path:
    if binary_path is not None:
        candidate = Path(binary_path).resolve()
        if candidate.is_file() and os.access(candidate, os.X_OK):
            return candidate
        raise WorkingSetError(f"Configured native binary is unavailable: {binary_path}")
    env_keys = [
        "ANISGUARD_NATIVE_MCP_BINARY",
        "ANISGUARD_EXPERIMENTAL_CORE",
    ]
    for key in env_keys:
        val = os.environ.get(key, "").strip()
        if val:
            candidate = Path(val).resolve()
            if candidate.is_file() and os.access(candidate, os.X_OK):
                return candidate
            raise WorkingSetError(f"Configured native binary is unavailable: {val}")
    conductor_candidate = (
        ROOT
        / ".codex"
        / "recovery"
        / "20261023T-conductor-delivery-programme"
        / "native"
        / "gem-core"
    )
    if conductor_candidate.is_file() and os.access(conductor_candidate, os.X_OK):
        return conductor_candidate
    legacy_candidate = (
        ROOT
        / ".codex"
        / "recovery"
        / "20261023T-controller-library-filter"
        / "native"
        / "gem-core"
    )
    if legacy_candidate.is_file() and os.access(legacy_candidate, os.X_OK):
        return legacy_candidate
    root_binary = ROOT / "gem-core"
    if root_binary.is_file() and os.access(root_binary, os.X_OK):
        return root_binary
    raise WorkingSetError("No executable native gem-core binary found")


def _checkpoint_arguments(repo: Path, arguments: Mapping[str, Any]) -> dict[str, Any]:
    """Keep the acknowledged fields identical to the native single-line record."""
    allowed = {"repo_scope", "kind", "summary", "evidence", "confidence", "next_step"}
    if not isinstance(arguments, Mapping) or set(arguments) - allowed:
        raise WorkingSetError("Checkpoint arguments contain unsupported fields")
    args = dict(arguments)
    if args.get("repo_scope") != str(repo):
        raise WorkingSetError("Checkpoint arguments repo_scope does not match")
    if args.get("kind") not in ("decision", "fix", "handoff", "blocker", "discovery"):
        raise WorkingSetError("Checkpoint kind is outside the native MCP schema")
    if args.get("confidence") not in ("verified", "likely", "uncertain"):
        raise WorkingSetError("Checkpoint confidence is outside the native MCP schema")
    for key, maximum in (("summary", 500), ("evidence", 300), ("next_step", 200)):
        value = args.get(key, "")
        if not isinstance(value, str) or (key != "next_step" and not value):
            raise WorkingSetError(f"Checkpoint {key} must be text")
        if len(value.encode("utf-8")) > maximum:
            raise WorkingSetError(f"Checkpoint {key} exceeds native UTF-8 capacity")
        # Native compactMemoryField collapses ASCII whitespace and removes controls.
        # Refuse an input it would silently change, rather than approving other bytes.
        compact = re.sub(r"[\x09-\x0d ]+", " ", value)
        compact = "".join(c for c in compact if ord(c) >= 32).strip(" ")
        if compact != value:
            raise WorkingSetError(f"Checkpoint {key} cannot be represented losslessly")
    return args


def _checkpoint_directory(repo: Path) -> Path:
    directory = state_path(repo, ".agents/working/receipts")
    return directory


def checkpoint_record_matches(repo_scope, arguments: Mapping[str, Any]) -> bool:
    """Require all approved fields in one current native checkpoint record."""
    repo = _canonical_repository(repo_scope)
    args = _checkpoint_arguments(repo, arguments)
    path = state_path(repo, ".agents/memory/episodic_memory.md")
    if not path.is_file():
        return False
    if path.stat().st_size > 1024 * 1024:
        raise WorkingSetError("Checkpoint readback exceeds its bounded capacity")
    text = path.read_text(encoding="utf-8")
    expected = {
        "Kind": args["kind"],
        "Summary": args["summary"],
        "Evidence": args["evidence"],
        "Confidence": args["confidence"],
        "Next-step": args.get("next_step", ""),
    }
    for block in re.split(r"(?m)(?=^#{1,3} )", text):
        if not block.startswith("### Episode "):
            continue
        fields: dict[str, str] = {}
        ambiguous = False
        for key, value in re.findall(r"(?m)^- ([A-Za-z-]+): ([^\n]*)$", block):
            if key in fields:
                ambiguous = True
            fields[key] = value
        if (
            not ambiguous
            and fields.get("Source") == "mcp:record_memory_checkpoint"
            and fields.get("Temporal-status") == "active"
            and all(fields.get(key, "") == value for key, value in expected.items())
        ):
            return True
    return False


def invoke_native_tool(
    repo_scope,
    tool: str,
    arguments: Mapping[str, Any],
    *,
    binary_path=None,
    home: Path | None = None,
    index_path: Path | None = None,
) -> dict[str, Any]:
    """Run one scoped native call; a protocol envelope alone is never success."""
    repo = _canonical_repository(repo_scope)
    if not isinstance(tool, str) or not re.fullmatch(r"[a-z_]{1,80}", tool):
        raise WorkingSetError("Native tool name is invalid")
    if not isinstance(arguments, Mapping):
        raise WorkingSetError("Native tool arguments must be an object")
    args = dict(arguments)
    if args.get("repo_scope", str(repo)) != str(repo):
        raise WorkingSetError("Native tool arguments repo_scope does not match")
    args["repo_scope"] = str(repo)
    binary = _resolve_native_binary(binary_path)
    env = dict(
        os.environ,
        ANISGUARD_REPO_ROOT=str(repo),
        GEM_CORE_INDEX_PATH=str(index_path or state_path(repo, ".agents/index.bin")),
    )
    if home is not None:
        env.update(HOME=str(home), USERPROFILE=str(home))
    messages = [
        {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "initialize",
            "params": {
                "protocolVersion": "2025-06-18",
                "capabilities": {},
                "clientInfo": {"name": "anisguard-checkpoint-adapter", "version": "2"},
            },
        },
        {"jsonrpc": "2.0", "method": "notifications/initialized", "params": {}},
        {
            "jsonrpc": "2.0",
            "id": 2,
            "method": "tools/call",
            "params": {"name": tool, "arguments": args},
        },
    ]
    try:
        run = subprocess.run(
            [str(binary), "mcp"],
            input="".join(json.dumps(m) + "\n" for m in messages),
            capture_output=True,
            text=True,
            cwd=str(repo),
            env=env,
            timeout=30,
        )
        replies = [json.loads(line) for line in run.stdout.splitlines() if line.strip()]
    except (OSError, subprocess.TimeoutExpired, json.JSONDecodeError) as error:
        raise WorkingSetError(
            f"Native MCP transport failed: {type(error).__name__}"
        ) from error
    initialized = next(
        (r for r in replies if isinstance(r, dict) and r.get("id") == 1), {}
    )
    response = next(
        (r for r in replies if isinstance(r, dict) and r.get("id") == 2), {}
    )
    if (
        run.returncode != 0
        or "capabilities" not in initialized.get("result", {})
        or not response
    ):
        raise WorkingSetError(
            "Native MCP did not complete initialization and tool response"
        )
    result = response.get("result", {})
    if not isinstance(result, dict):
        result = {}
    content = "\n".join(
        item["text"]
        for item in result.get("content", [])
        if isinstance(item, dict)
        and item.get("type") == "text"
        and isinstance(item.get("text"), str)
    )
    meta = result.get("_meta", {})
    ack = meta.get("live_settings", {}) if isinstance(meta, dict) else {}
    if not isinstance(ack, dict):
        ack = {}
    success = (
        not response.get("error")
        and result.get("isError") is False
        and ack.get("operation_success") is True
        and ack.get("repo_scope") == str(repo)
        and ack.get("operation") == tool
    )
    return {
        "success": bool(success),
        "operation": tool,
        "native_ack": ack,
        "content": content,
        "raw_result": content,
        "binary": str(binary),
        "result": result,
        "error": response.get("error"),
    }


def invoke_native_record_checkpoint(
    repo_scope, arguments, *, binary_path=None, home=None, index_path=None
) -> dict[str, Any]:
    repo = _canonical_repository(repo_scope)
    args = _checkpoint_arguments(repo, arguments)
    result = invoke_native_tool(
        repo,
        "record_memory_checkpoint",
        args,
        binary_path=binary_path,
        home=home,
        index_path=index_path,
    )
    content = result["content"]
    status = "refused"
    if result["success"]:
        if content.startswith("Repository checkpoint recorded at "):
            status = "saved"
        elif content.strip() in (
            "Checkpoint already exists; duplicate not written.",
            "Checkpoint already exists; complete payload verified; "
            "duplicate not written.",
        ):
            status = "duplicate"
        if status != "refused" and not checkpoint_record_matches(repo, args):
            status = "refused"
            result["error"] = (
                "Native result does not match one complete active durable record"
            )
    return {
        **result,
        "success": status != "refused",
        "status": status,
        "durable_equivalence": status != "refused",
    }


@contextmanager
def _checkpoint_adapter_lock(directory: Path):
    # Kernel ownership ends on process death; a crashed adapter cannot leave a
    # permanent exclusive-create lock preventing reconciliation.
    if os.name != "posix":
        raise WorkingSetError("Checkpoint adapter transaction locking requires POSIX")
    import fcntl

    directory.mkdir(parents=True, exist_ok=True)
    path = directory / ".checkpoint-adapter.lock"
    if path.is_symlink():
        raise WorkingSetError("Checkpoint adapter lock is a symlink")
    with path.open("a+b") as handle:
        fcntl.flock(handle.fileno(), fcntl.LOCK_EX)
        try:
            yield
        finally:
            fcntl.flock(handle.fileno(), fcntl.LOCK_UN)


def _checkpoint_receipt_result(receipt, *, recovered=False, written=False):
    return {
        "success": receipt.get("state") == "applied",
        "operation": "apply_checkpoint",
        "status": receipt.get("outcome", "pending"),
        "receipt_id": receipt["receipt_id"],
        "proposal_id": receipt["proposal_id"],
        "changed": written,
        "repository_memory_written": written,
        "is_duplicate": not written,
        "durable_equivalence": receipt.get("state") == "applied",
        "recovered": recovered,
        "native_acknowledgement": receipt.get("native_acknowledgement", {}),
        "confirmation": receipt.get("confirmation", "native_acknowledgement"),
    }


def inspect_checkpoint_receipt(repo_scope, receipt_id: str) -> dict[str, Any]:
    repo = _canonical_repository(repo_scope)
    if not isinstance(receipt_id, str) or not re.fullmatch(
        r"checkpoint-[0-9a-f]{20}", receipt_id
    ):
        raise WorkingSetError("Checkpoint receipt ID is invalid")
    path = _checkpoint_directory(repo) / f"{receipt_id}.json"
    if path.is_symlink() or not path.is_file() or path.stat().st_size > 65536:
        raise WorkingSetError("Checkpoint receipt is unavailable or unsafe")
    receipt = _load_receipt(path)
    if (
        receipt.get("repo_scope") != str(repo)
        or receipt.get("receipt_id") != receipt_id
    ):
        raise WorkingSetError("Checkpoint receipt scope or identity mismatch")
    seed = {key: receipt.get(key) for key in ("proposal_id", "source", "native_call")}
    binding = _sha256(_canonical_json(seed))
    if (
        receipt.get("binding_sha256") != binding
        or receipt_id != "checkpoint-" + binding[:20]
    ):
        raise WorkingSetError("Checkpoint receipt binding is invalid")
    present = checkpoint_record_matches(repo, receipt["native_call"]["arguments"])
    return {
        "success": True,
        "receipt": receipt,
        "durable_equivalence": present,
        "reconciliation_available": receipt.get("state") == "pending" and present,
        "retry_requires_original_proposal": receipt.get("state") != "applied"
        and not present,
    }


def reconcile_checkpoint_receipt(
    repo_scope, receipt_id, acknowledgement, *, reviewer="owner"
):
    repo = _canonical_repository(repo_scope)
    if acknowledgement != receipt_id:
        raise WorkingSetError(
            "Reconciliation acknowledgement must match receipt_id exactly"
        )
    reviewer = _text(reviewer, "reviewer", 128)
    directory = _checkpoint_directory(repo)
    with _checkpoint_adapter_lock(directory):
        inspected = inspect_checkpoint_receipt(repo, receipt_id)
        receipt = inspected["receipt"]
        if not inspected["durable_equivalence"]:
            return {
                "success": False,
                "status": "pending",
                "receipt_id": receipt_id,
                "repository_memory_written": False,
                "retry_requires_original_proposal": True,
            }
        if receipt.get("state") != "applied":
            receipt.update(
                state="applied",
                outcome="duplicate",
                recovered=True,
                reconciled_by=reviewer,
                confirmation="durable_record_readback",
            )
            _atomic_write(
                directory / f"{receipt_id}.json", _canonical_json(receipt) + b"\n"
            )
        return _checkpoint_receipt_result(receipt, recovered=True)


def execute_checkpoint_transaction(
    repo_scope,
    arguments,
    *,
    proposal_id,
    acknowledgement,
    source,
    validate_source: Callable[[], None],
    reviewer="owner",
    binary_path=None,
    now=None,
):
    """Shared reviewed writer journal for source-specific checkpoint adapters."""
    repo = _canonical_repository(repo_scope)
    args = _checkpoint_arguments(repo, arguments)
    if (
        not isinstance(proposal_id, str)
        or not re.fullmatch(r"[a-z0-9][a-z0-9._-]{0,127}", proposal_id)
        or acknowledgement != proposal_id
    ):
        raise WorkingSetError("acknowledgement must match proposal_id exactly")
    if not isinstance(source, Mapping) or not callable(validate_source):
        raise WorkingSetError(
            "Checkpoint transaction requires source and current-source validation"
        )
    reviewer = _text(reviewer, "reviewer", 128)
    native_call = {"tool": "record_memory_checkpoint", "arguments": args}
    seed = {
        "proposal_id": proposal_id,
        "source": dict(source),
        "native_call": native_call,
    }
    binding = _sha256(_canonical_json(seed))
    receipt_id = "checkpoint-" + binding[:20]
    directory = _checkpoint_directory(repo)
    # Validation happens before creating even the auxiliary lock or journal.
    validate_source()
    with _checkpoint_adapter_lock(directory):
        validate_source()
        path = directory / f"{receipt_id}.json"
        prior = inspect_checkpoint_receipt(repo, receipt_id) if path.exists() else None
        if prior and prior["durable_equivalence"]:
            receipt = prior["receipt"]
            recovered = receipt.get("state") != "applied"
            if recovered:
                receipt.update(
                    state="applied",
                    outcome="duplicate",
                    recovered=True,
                    confirmation="durable_record_readback",
                )
                _atomic_write(path, _canonical_json(receipt) + b"\n")
            return _checkpoint_receipt_result(receipt, recovered=recovered)
        if prior and prior["receipt"].get("state") == "applied":
            raise WorkingSetError(
                "Applied checkpoint is no longer current; "
                "inspect its lifecycle before retry"
            )
        from anisguard.core import secret_guard as _secret_guard

        _, arg_secret_hits = _secret_guard.redact_object(dict(args))
        if arg_secret_hits:
            raise WorkingSetError(
                "Checkpoint payload appears to contain a credential or secret "
                f"({', '.join(arg_secret_hits[:4])})"
            )
        safe_source, _ = _secret_guard.redact_object(dict(source))
        safe_native_call, _ = _secret_guard.redact_object(native_call)
        receipt = {
            "schema_version": 2,
            "receipt_id": receipt_id,
            "operation": "apply_checkpoint",
            "proposal_id": proposal_id,
            "repo_scope": str(repo),
            "source": safe_source,
            "native_call": safe_native_call,
            "binding_sha256": binding,
            "created_at": _timestamp(_utc_now(now)),
            "reviewer": reviewer,
            "state": "pending",
            "attempts": (prior["receipt"].get("attempts", 0) if prior else 0) + 1,
        }
        _atomic_write(path, _canonical_json(receipt) + b"\n")
        try:
            validate_source()
            result = invoke_native_record_checkpoint(
                repo, args, binary_path=binary_path
            )
        except Exception as error:
            receipt["last_error"] = _secret_guard.redact_text(str(error)[:1000])
            _atomic_write(path, _canonical_json(receipt) + b"\n")
            raise
        ack = result.get("native_ack", {})
        if (
            result.get("success") is not True
            or result.get("status") not in {"saved", "duplicate"}
            or not isinstance(ack, Mapping)
            or ack.get("operation_success") is not True
            or ack.get("repo_scope") != str(repo)
            or ack.get("operation") != "record_memory_checkpoint"
            or not checkpoint_record_matches(repo, args)
        ):
            safe_result, _ = _secret_guard.redact_object(result)
            receipt.update(
                state="refused", outcome="refused", native_result=safe_result
            )
            _atomic_write(path, _canonical_json(receipt) + b"\n")
            raise WorkingSetError(
                "Native checkpoint writer refused or could not confirm "
                "the exact checkpoint"
            )
        receipt.update(
            state="applied",
            outcome=result["status"],
            native_acknowledgement=result.get("native_ack", {}),
            confirmation="native_acknowledgement_and_durable_readback",
        )
        _atomic_write(path, _canonical_json(receipt) + b"\n")
        return _checkpoint_receipt_result(receipt, written=result["status"] == "saved")


def _validate_checkpoint_frontier(
    repo, resolved_contract, now, source, source_hash, working_set_id
):
    """Recheck the exact active frontier bound to a reviewed checkpoint."""
    inspected = inspect_working_set(repo, contract=resolved_contract, now=now)
    if not inspected.get("success") or inspected.get("working_set") is None:
        raise WorkingSetError("A valid working set is required to apply a checkpoint")
    if inspected.get("recovery_required"):
        raise WorkingSetError(
            "Working-set recovery must be resolved before proposal apply"
        )
    if inspected.get("state") != "active":
        raise WorkingSetError(
            "Working set has expired or is inactive; proposal is stale"
        )
    if inspected.get("state_hash") != source_hash:
        raise WorkingSetError(
            "Working set has changed since proposal; proposal is stale"
        )
    if inspected["working_set"].get("working_set_id") != working_set_id:
        raise WorkingSetError("Working set identity mismatch")
    document = inspected["working_set"]
    expected_source = {
        "kind": "auxiliary_working_set",
        "working_set_id": working_set_id,
        "state_hash": inspected["state_hash"],
        "state": inspected["state"],
        "updated_at": document["updated_at"],
        "expires_at": document["expires_at"],
        "is_memory_tier": False,
    }
    if dict(source) != expected_source:
        raise WorkingSetError(
            "Checkpoint proposal source does not match current working set"
        )


def apply_checkpoint_proposal(
    repo_scope,
    proposal,
    acknowledgement,
    *,
    reviewer="owner",
    contract=None,
    now=None,
    binary_path=None,
):
    resolved_contract = dict(contract or load_working_set_contract())
    repo = _canonical_repository(repo_scope)
    if (
        not isinstance(proposal, Mapping)
        or proposal.get("action") != "propose_checkpoint"
    ):
        raise WorkingSetError("proposal action must be propose_checkpoint")
    if proposal.get("repo_scope") != str(repo):
        raise WorkingSetError("proposal repo_scope does not match")
    source = proposal.get("source")
    call = proposal.get("native_call")
    if not isinstance(source, Mapping) or source.get("kind") != "auxiliary_working_set":
        raise WorkingSetError("proposal source must be an auxiliary_working_set")
    if not isinstance(call, Mapping) or call.get("tool") != "record_memory_checkpoint":
        raise WorkingSetError(
            "proposal native_call must invoke record_memory_checkpoint"
        )
    args = _checkpoint_arguments(repo, call.get("arguments"))
    source_hash, working_set_id = source.get("state_hash"), source.get("working_set_id")
    seed = {
        "source_hash": source_hash,
        "working_set_id": working_set_id,
        "arguments": args,
    }
    expected = "checkpoint-proposal-" + _sha256(_canonical_json(seed))[:20]
    if proposal.get("proposal_id") != expected:
        raise WorkingSetError(
            "proposal payload does not match proposal_id; payload was modified"
        )

    def validate_source():
        _validate_checkpoint_frontier(
            repo, resolved_contract, now, source, source_hash, working_set_id
        )

    return execute_checkpoint_transaction(
        repo,
        args,
        proposal_id=expected,
        acknowledgement=acknowledgement,
        source=source,
        reviewer=reviewer,
        validate_source=validate_source,
        binary_path=binary_path,
        now=now,
    )


def _load_receipt(path: Path) -> dict[str, Any]:
    try:
        receipt = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise WorkingSetError(f"Receipt is unavailable or invalid: {path}") from exc
    if not isinstance(receipt, dict):
        raise WorkingSetError("Receipt must be a JSON object")
    return receipt


def _reverse_context(
    repo_scope: Any,
    receipt_id: str,
    contract: Mapping[str, Any] | None,
) -> tuple[
    Path,
    dict[str, Path],
    Path,
    dict[str, Any],
    str,
    Path,
    Path,
]:
    resolved_contract = dict(contract or load_working_set_contract())
    repo = _canonical_repository(repo_scope)
    if not isinstance(receipt_id, str) or not ID_PATTERN.fullmatch(receipt_id):
        raise WorkingSetError("receipt_id is invalid")
    paths = _paths(repo, resolved_contract)
    receipt_path, backup_path, _ = _receipt_paths(paths, receipt_id)
    original = _load_receipt(receipt_path)
    if original.get("status") != "ready":
        raise WorkingSetError("Only a ready receipt can be reversed")
    if original.get("repo_scope") != str(repo) or original.get("target") != str(
        paths["target"]
    ):
        raise WorkingSetError("Receipt scope or target does not match")
    reverse_seed = {
        "action": "reverse",
        "repo_scope": str(repo),
        "original_receipt": receipt_id,
        "expected_pre_hash": original.get("post_hash"),
        "expected_post_hash": original.get("pre_hash"),
    }
    reverse_id = "reverse-" + _sha256(_canonical_json(reverse_seed))[:24]
    reverse_receipt_path, _, displaced_path = _receipt_paths(paths, reverse_id)
    return (
        repo,
        paths,
        backup_path,
        original,
        reverse_id,
        reverse_receipt_path,
        displaced_path,
    )


def _validate_reverse_state(
    paths: Mapping[str, Path],
    original: Mapping[str, Any],
    backup_path: Path,
    reverse_receipt_path: Path,
    displaced_path: Path,
) -> str | None:
    if reverse_receipt_path.exists() or displaced_path.exists():
        raise WorkingSetError("Reverse receipt already exists; refusing overwrite")
    current_hash = _hash_file(paths["target"])
    if current_hash != original.get("post_hash"):
        raise WorkingSetError("Working-set state drifted after the recorded apply")
    if original.get("pre_hash") is not None:
        if not backup_path.is_file() or _hash_file(backup_path) != original.get(
            "pre_hash"
        ):
            raise WorkingSetError("Receipt preimage is missing or drifted")
    return current_hash


def _reverse_target(
    paths: Mapping[str, Path],
    original: Mapping[str, Any],
    backup_path: Path,
    displaced_path: Path,
    current_hash: str | None,
) -> str | None:
    if current_hash is not None:
        _atomic_write(displaced_path, paths["target"].read_bytes())
        if _hash_file(displaced_path) != current_hash:
            raise WorkingSetError("Displaced-byte preservation failed")
    if original.get("pre_hash") is None:
        paths["target"].unlink(missing_ok=True)
    else:
        _atomic_write(paths["target"], backup_path.read_bytes())
    observed_post_hash = _hash_file(paths["target"])
    if observed_post_hash != original.get("pre_hash"):
        raise WorkingSetError("Reversed working-set hash did not verify")
    return observed_post_hash


def _run_reverse_transaction(
    repo: Path,
    paths: Mapping[str, Path],
    receipt_id: str,
    backup_path: Path,
    original: Mapping[str, Any],
    reverse_id: str,
    reverse_receipt_path: Path,
    displaced_path: Path,
) -> None:
    with _transaction_lock(paths["lock"], reverse_id):
        current_hash = _validate_reverse_state(
            paths, original, backup_path, reverse_receipt_path, displaced_path
        )
        reverse_receipt = {
            "schema_version": 1,
            "receipt_id": reverse_id,
            "status": "pending",
            "action": "reverse",
            "repo_scope": str(repo),
            "target": str(paths["target"]),
            "original_receipt_id": receipt_id,
            "pre_hash": current_hash,
            "expected_post_hash": original.get("pre_hash"),
            "displaced_path": str(displaced_path) if current_hash else None,
            "created_at": _timestamp(_utc_now()),
        }
        _write_json(reverse_receipt_path, reverse_receipt)
        try:
            observed_post_hash = _reverse_target(
                paths, original, backup_path, displaced_path, current_hash
            )
            reverse_receipt.update(
                {
                    "status": "ready",
                    "post_hash": observed_post_hash,
                    "verified_at": _timestamp(_utc_now()),
                }
            )
            _write_json(reverse_receipt_path, reverse_receipt)
        except Exception as exc:
            reverse_receipt.update(
                {
                    "status": "cancelled",
                    "cancel_reason": str(exc),
                    "observed_post_hash": _hash_file(paths["target"]),
                    "cancelled_at": _timestamp(_utc_now()),
                }
            )
            _write_json(reverse_receipt_path, reverse_receipt)
            raise


def reverse(
    repo_scope: Any,
    receipt_id: str,
    *,
    contract: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    (
        repo,
        paths,
        backup_path,
        original,
        reverse_id,
        reverse_receipt_path,
        displaced_path,
    ) = _reverse_context(repo_scope, receipt_id, contract)
    _run_reverse_transaction(
        repo,
        paths,
        receipt_id,
        backup_path,
        original,
        reverse_id,
        reverse_receipt_path,
        displaced_path,
    )
    return {
        "success": True,
        "changed": True,
        "action": "reverse",
        "repo_scope": str(repo),
        "target": str(paths["target"]),
        "receipt_id": reverse_id,
        "reversed_receipt_id": receipt_id,
        "post_hash": original.get("pre_hash"),
    }


def _load_json_file(path: str, field: str) -> dict[str, Any]:
    try:
        payload = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise WorkingSetError(f"{field} JSON is unavailable or invalid") from exc
    if not isinstance(payload, dict):
        raise WorkingSetError(f"{field} JSON must be an object")
    return payload


def _inspect_cli(repo: str, *, brief: bool, expected_hash: str | None) -> int:
    inspect = inspect_working_set_brief if brief else inspect_working_set
    result = inspect(repo, expected_hash=expected_hash)
    if brief:
        print(_canonical_json(result).decode("utf-8"))
        return 0 if result["success"] else 1
    print(json.dumps(result, indent=2, ensure_ascii=False, sort_keys=True))
    return 0


def _orientation_cli(repo: str, *, expected_hash: str | None) -> int:
    result = inspect_working_set_orientation(repo, expected_hash=expected_hash)
    print(_canonical_json(result).decode("utf-8"))
    return 0 if result["success"] else 1


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    subparsers = parser.add_subparsers(dest="command", required=True)

    contract_parser = subparsers.add_parser("contract")
    contract_parser.add_argument("--contract", type=Path)

    inspect_parser = subparsers.add_parser("inspect")
    inspect_parser.add_argument("--repo", required=True)
    inspect_parser.add_argument("--brief", action="store_true")
    inspect_parser.add_argument("--expected-hash")

    orientation_parser = subparsers.add_parser("orientation")
    orientation_parser.add_argument("--repo", required=True)
    orientation_parser.add_argument("--expected-hash")

    preview_parser = subparsers.add_parser("preview-update")
    preview_parser.add_argument("--repo", required=True)
    preview_parser.add_argument("--request", required=True)

    apply_parser = subparsers.add_parser("apply-update")
    apply_parser.add_argument("--repo", required=True)
    apply_parser.add_argument("--preview", required=True)
    apply_parser.add_argument("--ack", required=True)

    preview_clear_parser = subparsers.add_parser("preview-clear")
    preview_clear_parser.add_argument("--repo", required=True)

    preview_expire_parser = subparsers.add_parser("preview-expire")
    preview_expire_parser.add_argument("--repo", required=True)

    expire_parser = subparsers.add_parser("expire")
    expire_parser.add_argument("--repo", required=True)
    expire_parser.add_argument("--preview", required=True)
    expire_parser.add_argument("--ack", required=True)

    clear_parser = subparsers.add_parser("clear")
    clear_parser.add_argument("--repo", required=True)
    clear_parser.add_argument("--preview", required=True)
    clear_parser.add_argument("--ack", required=True)
    clear_parser.add_argument("--confirm", required=True)

    reverse_parser = subparsers.add_parser("reverse")
    reverse_parser.add_argument("--repo", required=True)
    reverse_parser.add_argument("--receipt", required=True)

    proposal_parser = subparsers.add_parser("propose-checkpoint")
    proposal_parser.add_argument("--repo", required=True)
    proposal_parser.add_argument("--request")

    apply_cp_parser = subparsers.add_parser("apply-checkpoint")
    apply_cp_parser.add_argument("--repo", required=True)
    apply_cp_parser.add_argument("--proposal", required=True)
    apply_cp_parser.add_argument("--ack", required=True)
    apply_cp_parser.add_argument("--reviewer", default="owner")

    args = parser.parse_args(argv)
    if args.command == "contract":
        result = load_working_set_contract(args.contract)
    elif args.command == "inspect":
        return _inspect_cli(
            args.repo, brief=args.brief, expected_hash=args.expected_hash
        )
    elif args.command == "orientation":
        return _orientation_cli(args.repo, expected_hash=args.expected_hash)
    elif args.command == "preview-update":
        result = preview_update(args.repo, _load_json_file(args.request, "request"))
    elif args.command == "preview-clear":
        result = preview_clear(args.repo)
    elif args.command == "preview-expire":
        result = preview_expire(args.repo)
    elif args.command in {"apply-update", "expire", "clear"}:
        confirmation = (
            {"clear_confirmation": args.confirm} if args.command == "clear" else {}
        )
        result = apply_preview(
            args.repo,
            _load_json_file(args.preview, "preview"),
            args.ack,
            **confirmation,
        )
    elif args.command == "reverse":
        result = reverse(args.repo, args.receipt)
    elif args.command == "apply-checkpoint":
        result = apply_checkpoint_proposal(
            args.repo,
            _load_json_file(args.proposal, "proposal"),
            args.ack,
            reviewer=args.reviewer,
        )
    else:
        result = propose_memory_checkpoint(
            args.repo,
            _load_json_file(args.request, "request") if args.request else None,
        )
    print(json.dumps(result, indent=2, ensure_ascii=False, sort_keys=True))
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except WorkingSetError as exc:
        raise SystemExit(f"Working-set operation refused: {exc}") from exc
