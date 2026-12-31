#!/usr/bin/env python3
"""Save and verify a curated handoff before allowing a Codex PreCompact event.

This command is inert until invoked. It installs no hooks, reads no transcripts,
and changes no client configuration. Current-state freshness is host-attested;
the caller must update that state whenever the owner or working frontier changes.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import queue
import re
import shlex
import stat
import subprocess
import sys
import tempfile
import threading
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

import tomllib

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from anisguard.core.storage_layout import (  # noqa: E402
    read_project_genesis,
    storage_layout,
)

MAX_JSON_BYTES = 16 * 1024
MAX_REPLY_BYTES = 32 * 1024
MAX_MEMORY_BYTES = 4 * 1024 * 1024
MAX_EXECUTABLE_BYTES = 32 * 1024 * 1024
MAX_HANDOFF_AGE_SECONDS = 15 * 60
FRONTIER_PATH = ".agents/working/working-set-v1.json"
PROJECT_CONFIG = ".codex/config.toml"
GENESIS_PATH = ".agents/memory/project_genesis.md"
LEDGER_PATH = "capability_ledger.json"
FIELDS = {
    "kind": "Kind",
    "summary": "Summary",
    "evidence": "Evidence",
    "confidence": "Confidence",
    "next_step": "Next-step",
}
ToolCall = Callable[[str, dict[str, Any]], dict[str, Any]]

FAIL_CLOSED_LAUNCHER = """import hashlib,json,os,subprocess,sys
try:
    fd=os.open(sys.argv[1],os.O_RDONLY|os.O_NOFOLLOW)
    data=os.read(fd,1048577)
    os.close(fd)
    assert len(data)<=1048576 and hashlib.sha256(data).hexdigest()==sys.argv[2]
    event=sys.stdin.buffer.read(16385)
    assert len(event)<=16384
    run=subprocess.run(
        ['/usr/bin/python3',sys.argv[1],*sys.argv[3:]],
        input=event,capture_output=True,timeout=15)
    assert run.returncode==0 and len(run.stdout)<=8192
    result=json.loads(run.stdout)
    assert isinstance(result,dict)
    assert '--observe-owner' in sys.argv[3:] or isinstance(result.get('continue'),bool)
    print(json.dumps(result,separators=(',',':')))
except Exception:
    print(json.dumps({'continue':False,'stopReason':
        'AnisGuard compaction controller changed, failed or is unavailable.'}))
"""


def hook_command(controller: Path, controller_sha: str, arguments: list[str]) -> str:
    """Build the exact synchronous dispatcher whose failures explicitly block."""
    return shlex.join(
        [
            "/usr/bin/python3",
            "-c",
            FAIL_CLOSED_LAUNCHER,
            str(controller),
            controller_sha,
            *arguments,
        ]
    )


class GuardError(ValueError):
    """A failure which must produce an explicit compaction denial."""


def _unique_object(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise GuardError("ambiguous duplicate JSON field")
        result[key] = value
    return result


def _json(raw: bytes, limit: int = MAX_JSON_BYTES) -> dict[str, Any]:
    if len(raw) > limit:
        raise GuardError("JSON exceeds the bounded input budget")
    value = json.loads(raw, object_pairs_hook=_unique_object)
    if not isinstance(value, dict):
        raise GuardError("JSON object required")
    return value


def _scoped_file(repo: Path, value: str) -> Path:
    if not isinstance(value, str) or not value:
        raise GuardError("scoped file path required")
    path = repo / value
    if not path.is_absolute() or ".." in path.parts or not path.is_relative_to(repo):
        raise GuardError("file must remain inside the exact repository")
    for component in (path, *path.parents):
        if component.is_symlink():
            raise GuardError("linked path components are not supported")
    metadata = path.stat()
    if not stat.S_ISREG(metadata.st_mode) or metadata.st_nlink != 1:
        raise GuardError("unlinked regular file required")
    return path


def _read_bounded(path: Path, limit: int) -> bytes:
    with path.open("rb") as stream:
        raw = stream.read(limit + 1)
    if len(raw) > limit:
        raise GuardError("file exceeds its bounded read budget")
    return raw


def _sha(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


def _executable_sha(path: Path) -> str:
    if path.stat().st_size > MAX_EXECUTABLE_BYTES:
        raise GuardError("native executable exceeds its bounded hash budget")
    digest = hashlib.sha256()
    total = 0
    with path.open("rb") as stream:
        while chunk := stream.read(64 * 1024):
            total += len(chunk)
            if total > MAX_EXECUTABLE_BYTES:
                raise GuardError("native executable grew beyond its hash budget")
            digest.update(chunk)
    return digest.hexdigest()


def _timestamp(value: Any) -> float:
    if not isinstance(value, str):
        raise GuardError("UTC handoff timestamps required")
    parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if parsed.tzinfo is None or parsed.utcoffset() != timezone.utc.utcoffset(parsed):
        raise GuardError("UTC handoff timestamps required")
    return parsed.timestamp()


def _single_line(value: Any, name: str, limit: int) -> str:
    if (
        not isinstance(value, str)
        or not value
        or value != " ".join(value.split())
        or len(value.encode("utf-8")) > limit
    ):
        raise GuardError(f"invalid bounded single-line {name}")
    return value


def _validate_event_identity(
    repo: Path,
    event: dict[str, Any],
    records: tuple[dict[str, Any], ...],
) -> None:
    if event.get("hook_event_name") != "PreCompact":
        raise GuardError("PreCompact event required")
    if event.get("trigger") not in {"manual", "auto"}:
        raise GuardError("manual or auto compaction trigger required")
    if event.get("cwd") != str(repo):
        raise GuardError("event scope differs from the exact repository")
    for record in records:
        if record.get("schema_version") != 1 or record.get("repo_scope") != str(repo):
            raise GuardError("foreign or unsupported handoff state")
        for field in ("session_id", "turn_id"):
            current = _single_line(event.get(field), field, 200)
            if record.get(field) != current:
                raise GuardError("handoff is from another session or turn")


def _validate_current_owner_state(
    state: dict[str, Any],
    handoff: dict[str, Any],
    state_raw: bytes,
    owner_event: dict[str, Any],
    now: float,
) -> None:
    if handoff.get("current_state_sha256") != _sha(state_raw):
        raise GuardError("current owner state changed after handoff preparation")
    if not re.fullmatch(r"[0-9a-f]{64}", state.get("latest_owner_request_sha256", "")):
        raise GuardError("latest owner-request digest required")
    if (
        owner_event.get("kind") != "anisguard_owner_event"
        or owner_event.get("latest_owner_request_sha256")
        != state["latest_owner_request_sha256"]
    ):
        raise GuardError("curated state differs from the latest observed owner prompt")
    prepared = _timestamp(handoff.get("prepared_at"))
    if _timestamp(owner_event.get("observed_at")) > prepared:
        raise GuardError("a newer owner prompt invalidated this handoff")
    expires = _timestamp(handoff.get("expires_at"))
    if (
        not prepared <= round(now, 6) < expires
        or round(expires - prepared, 6) > MAX_HANDOFF_AGE_SECONDS
    ):
        raise GuardError(
            "handoff is expired, future-dated or exceeds its freshness cap"
        )


def _source_hash(repo: Path, path: Path) -> str:
    if path != repo / GENESIS_PATH:
        return _sha(_read_bounded(path, MAX_MEMORY_BYTES))
    genesis = read_project_genesis(repo)
    if (
        genesis.get("status") != "available"
        or storage_layout(repo).path(GENESIS_PATH) != path
    ):
        raise GuardError("repository Genesis is unavailable for the saved handoff")
    return genesis["sha256"]


def _validate_source_hashes(repo: Path, handoff: dict[str, Any]) -> None:
    snapshots = handoff.get("source_hashes")
    if not isinstance(snapshots, dict) or not {FRONTIER_PATH, PROJECT_CONFIG} <= set(
        snapshots
    ):
        raise GuardError(
            "current repository frontier and local client-config hashes required"
        )
    if not 1 <= len(snapshots) <= 8:
        raise GuardError("one to eight source hashes required")
    for relative, expected in snapshots.items():
        path = _scoped_file(repo, relative)
        if _source_hash(repo, path) != expected:
            raise GuardError("handoff source or frontier has drifted")


def _checkpoint_fields(checkpoint: Any, *, marked: bool = False) -> dict[str, str]:
    if not isinstance(checkpoint, dict) or set(checkpoint) != set(FIELDS):
        raise GuardError("all five checkpoint fields required")
    checked = {
        key: _single_line(checkpoint[key], key, limit)
        for key, limit in (
            ("kind", 20),
            ("summary", 481 if marked else 450),
            ("evidence", 300),
            ("confidence", 20),
            ("next_step", 200),
        )
    }
    if checked["kind"] != "handoff":
        raise GuardError("curated handoff kind required")
    if checked["confidence"] not in {"verified", "likely", "uncertain"}:
        raise GuardError("unsupported checkpoint confidence")
    return checked


def _validate_checkpoint(
    state: dict[str, Any],
    checkpoint: Any,
) -> dict[str, str]:
    checked = _checkpoint_fields(checkpoint)
    objective = _single_line(state.get("objective"), "current objective", 300)
    corrections = state.get("owner_corrections")
    if not isinstance(corrections, list) or len(corrections) > 8:
        raise GuardError("explicit current owner corrections required")
    for fact in (objective, *corrections):
        fact = _single_line(fact, "objective or correction", 300)
        if fact not in checked["summary"]:
            raise GuardError("summary omits the current objective or owner correction")
    if checked["next_step"] != state.get("next_step"):
        raise GuardError("handoff next action differs from current state")
    return checked


def _validate_manifest(state: dict[str, Any], manifest: Any) -> dict[str, Any]:
    if (
        not isinstance(manifest, dict)
        or set(manifest) != {"schema_version", "records"}
        or type(manifest["schema_version"]) is not int
        or manifest["schema_version"] != 1
        or not isinstance(manifest["records"], list)
        or not 1 <= len(manifest["records"]) <= 9
    ):
        raise GuardError("strict bounded checkpoint manifest required")
    objective = _single_line(state.get("objective"), "current objective", 300)
    corrections = state.get("owner_corrections")
    if not isinstance(corrections, list) or len(corrections) > 8:
        raise GuardError("explicit current owner corrections required")
    facts = [objective, *corrections]
    if len(manifest["records"]) != len(facts):
        raise GuardError(
            "manifest must retain the objective and every owner correction"
        )
    records = []
    for fact, record in zip(facts, manifest["records"]):
        fact = _single_line(fact, "objective or correction", 300)
        checked = _checkpoint_fields(record)
        if checked["summary"] != fact:
            raise GuardError(
                "manifest must preserve each complete conditional fact in order"
            )
        if checked["next_step"] != state.get("next_step"):
            raise GuardError("handoff next action differs from current state")
        records.append(checked)
    return {"schema_version": 1, "records": records}


def repository_handoff_state(repo, sources, next_step):
    def read_bound(relative):
        raw = _read_bounded(_scoped_file(repo, relative), MAX_MEMORY_BYTES)
        if _sha(raw) != sources[relative]:
            raise GuardError("handoff state changed during bounded source read")
        return _json(raw, MAX_MEMORY_BYTES)

    ledger = read_bound(LEDGER_PATH)
    programme = ledger.get("completion_programme", {})
    task_id = _single_line(programme.get("current_task"), "current task id", 80)
    action_id = _single_line(
        programme.get("current_next_action_id"), "next action id", 64
    )
    active = [
        row
        for row in ledger.get("tasks", [])
        if isinstance(row, dict)
        and row.get("state") in {"todo", "in_progress", "blocked", "deferred"}
        and isinstance(row.get("execution"), dict)
        and row["execution"].get("disposition") == "next"
    ]
    if (
        programme.get("status") != "active"
        or programme.get("owner_next_action") != next_step
        or len(active) != 1
        or active[0].get("id") != task_id
        or active[0]["execution"].get("next_action") != next_step
    ):
        raise GuardError("canonical task and next action differ from the saved handoff")
    frontier = read_bound(FRONTIER_PATH)
    matches = [
        row
        for row in frontier.get("next_actions", [])
        if isinstance(row, dict)
        and row.get("id") == action_id
        and row.get("summary") == next_step
        and row.get("status") in {"pending", "in_progress", "blocked"}
    ]
    if (
        frontier.get("repo_scope") != str(repo)
        or frontier.get("status") != "active"
        or _timestamp(frontier.get("expires_at")) <= time.time()
        or len(matches) != 1
        or not isinstance(frontier.get("goal"), dict)
    ):
        raise GuardError(
            "verified frontier is unavailable or differs from the saved handoff"
        )
    goal = frontier["goal"]
    return {
        "task_id": task_id,
        "next_action_id": action_id,
        "frontier_sha256": sources[FRONTIER_PATH],
    }, {
        "goal": {
            "status": _single_line(goal.get("status"), "frontier goal status", 48),
            "summary": _single_line(goal.get("summary"), "frontier goal", 1200),
            "success_condition": _single_line(
                goal.get("success_condition"), "frontier finish condition", 1200
            ),
        },
        "next_action": {key: matches[0][key] for key in ("id", "summary", "status")},
    }


def repository_binding_summary(binding):
    return (
        f"Task {binding['task_id']}, action {binding['next_action_id']}, "
        f"frontier SHA-256 {binding['frontier_sha256']}."
    )


def validate_handoff(
    repo: Path,
    event: dict[str, Any],
    handoff: dict[str, Any],
    state_raw: bytes,
    now: float,
    owner_event_raw: bytes,
) -> dict[str, Any]:
    state = _json(state_raw)
    owner_event = _json(owner_event_raw)
    _validate_event_identity(repo, event, (handoff, state, owner_event))
    _validate_current_owner_state(state, handoff, state_raw, owner_event, now)
    _validate_source_hashes(repo, handoff)
    if ("checkpoint" in handoff) == ("checkpoint_manifest" in handoff):
        raise GuardError("exactly one checkpoint or checkpoint manifest required")
    if "checkpoint_manifest" in handoff:
        manifest = _validate_manifest(state, handoff["checkpoint_manifest"])
        sources = handoff["source_hashes"]
        if {LEDGER_PATH, GENESIS_PATH} <= sources.keys():
            binding, _ = repository_handoff_state(repo, sources, state["next_step"])
            checked = _checkpoint_fields(
                {
                    **manifest["records"][0],
                    "summary": repository_binding_summary(binding),
                    "evidence": FRONTIER_PATH,
                }
            )
            manifest = {
                "schema_version": 2,
                "repository_binding": binding,
                "records": [*manifest["records"], checked],
            }
        records = []
        for index, checkpoint in enumerate(manifest["records"]):
            marker = _sha(
                json.dumps(
                    {
                        "state": _sha(state_raw),
                        "manifest": manifest,
                        "source_hashes": handoff["source_hashes"],
                        "index": index,
                    },
                    sort_keys=True,
                    separators=(",", ":"),
                ).encode("utf-8")
            )[:20]
            records.append(
                {**checkpoint, "summary": f"[handoff:{marker}] {checkpoint['summary']}"}
            )
        return {**manifest, "records": records}
    checked = _validate_checkpoint(state, handoff.get("checkpoint"))
    # Native deduplication compares summary alone. Bind its marker to every field
    # and the latest owner state so a changed next action gets a distinct summary.
    marker = _sha(
        json.dumps(
            {"state": _sha(state_raw), "checkpoint": checked},
            sort_keys=True,
            separators=(",", ":"),
        ).encode("utf-8")
    )[:20]
    checked["summary"] = f"[handoff:{marker}] {checked['summary']}"
    return checked


def _tool_text(response: dict[str, Any]) -> str:
    if not isinstance(response, dict) or response.get("isError"):
        raise GuardError("MCP tool reported failure")
    content = response.get("content")
    if not isinstance(content, list) or not content:
        raise GuardError("MCP text acknowledgement is missing")
    texts = []
    for item in content:
        if not isinstance(item, dict) or item.get("type") != "text":
            raise GuardError("unexpected MCP content")
        if not isinstance(item.get("text"), str):
            raise GuardError("MCP text is malformed")
        texts.append(item["text"])
    text = "\n".join(texts)
    if len(text.encode("utf-8")) > MAX_REPLY_BYTES or re.search(r"\bError\s*:", text):
        raise GuardError("MCP text contains an error or exceeds its budget")
    return text


def _record_locations(repo: Path, relative: str, summary: str) -> list[tuple[int, int]]:
    path = _scoped_file(repo, relative)
    lines = _read_bounded(path, MAX_MEMORY_BYTES).decode("utf-8").splitlines()
    return _record_ranges(lines, summary)


def _record_ranges(lines: list[str], summary: str) -> list[tuple[int, int]]:
    headings = [i for i, line in enumerate(lines) if line.startswith("### ")]
    locations = []
    for offset, start in enumerate(headings):
        end = headings[offset + 1] if offset + 1 < len(headings) else len(lines)
        if f"- Summary: {summary}" in lines[start:end]:
            if end - start > 80:
                raise GuardError("checkpoint exceeds bounded record readback")
            locations.append((start + 1, end))
    return locations


def _read_record(text: str, path: Path, start: int, end: int) -> dict[str, str]:
    open_tag = "<untrusted_workspace_data>\n"
    close_tag = "\n</untrusted_workspace_data>"
    if text.startswith(open_tag) and text.endswith(close_tag):
        text = text[len(open_tag) : -len(close_tag)]
    header = f"### File chunk: `{path}` (lines {start}-{end})\n```\n"
    if not text.startswith(header) or not text.endswith("```"):
        raise GuardError("readback is not a provenance-bound file chunk")
    body = text[len(header) : -3].splitlines()
    lines = []
    for number, row in enumerate(body, start):
        prefix = f"{number} | "
        if not row.startswith(prefix):
            raise GuardError("readback contains missing, echoed or truncated lines")
        lines.append(row[len(prefix) :])
    if len(lines) != end - start + 1:
        raise GuardError("complete checkpoint record was not retrieved")
    return _record_fields(lines)


def _record_fields(lines: list[str]) -> dict[str, str]:
    if not lines or not lines[0].startswith(("### Episode ", "### Archived episode ")):
        raise GuardError("complete checkpoint record was not retrieved")
    fields: dict[str, str] = {}
    for line in lines[1:]:
        if line.startswith("- ") and ": " in line:
            field, value = line[2:].split(": ", 1)
            if field in fields:
                raise GuardError("ambiguous checkpoint readback")
            fields[field] = value
    if fields.get("Source") != "mcp:record_memory_checkpoint":
        raise GuardError("readback source is not a native checkpoint")
    if fields.get("Temporal-status") not in {"active", "archived"}:
        raise GuardError("readback checkpoint is inactive")
    _timestamp(fields.get("Observed-at"))
    return fields


def read_verified_manifest_files(
    repo: Path, checkpoints: list[dict[str, str]]
) -> list[str]:
    """Recheck a journal's previously native-verified records without writes."""
    sources = {}
    for tier in ("episodic", "archival"):
        relative = f".agents/memory/{tier}_memory.md"
        path = repo / relative
        if path.exists() or path.is_symlink():
            sources[relative] = _read_bounded(
                _scoped_file(repo, relative), MAX_MEMORY_BYTES
            )
    lines = {path: raw.decode("utf-8").splitlines() for path, raw in sources.items()}
    locators = []
    for checkpoint in checkpoints:
        matches = [
            (path, start, end)
            for path, rows in lines.items()
            for start, end in _record_ranges(rows, checkpoint["summary"])
        ]
        if len(matches) != 1:
            raise GuardError("verified checkpoint is missing or ambiguous")
        path, start, end = matches[0]
        fields = _record_fields(lines[path][start - 1 : end])
        if any(fields.get(label) != checkpoint[key] for key, label in FIELDS.items()):
            raise GuardError("verified checkpoint fields have drifted")
        locators.append(f"{path}:{start}")
    if any(
        _read_bounded(_scoped_file(repo, path), MAX_MEMORY_BYTES) != raw
        for path, raw in sources.items()
    ):
        raise GuardError("checkpoint source changed during handoff readback")
    return locators


def save_and_verify(
    repo: Path,
    checkpoint: dict[str, str],
    call: ToolCall,
    *,
    allow_save: bool = True,
) -> str:
    scope = {"repo_scope": str(repo)}
    status = _json(_tool_text(call("get_memory_status", scope)).encode("utf-8"))
    if status.get("server", {}).get("bound_repository") != str(repo):
        raise GuardError("native MCP process is bound to another repository")
    if status.get("state") not in {"healthy", "recovered"}:
        raise GuardError("repository memory is unavailable or needs recovery")
    if status.get("repository_tier_presence", {}).get("episodic") is not True:
        raise GuardError("repository memory is not enabled; compaction denied")
    existing = _find_verified_record(repo, checkpoint, call)
    if existing is not None:
        return existing
    if not allow_save:
        raise GuardError(
            "current handoff is not saved; use the normal host checkpoint approval path"
        )
    ack = _tool_text(call("record_memory_checkpoint", {**scope, **checkpoint}))
    if not (
        ack.startswith("Repository checkpoint recorded at ")
        or ack
        in (
            "Checkpoint already exists; duplicate not written.",
            "Checkpoint already exists; complete payload verified; "
            "duplicate not written.",
        )
    ):
        raise GuardError("explicit recorded or duplicate acknowledgement required")
    saved = _find_verified_record(repo, checkpoint, call)
    if saved is not None:
        return saved
    raise GuardError(
        "saved checkpoint was not found in bounded episodic or archival readback"
    )


def save_manifest_and_verify(
    repo: Path,
    manifest: dict[str, Any],
    call: ToolCall,
    *,
    allow_save: bool = True,
) -> list[dict[str, str]]:
    """Save complete facts, then verify the entire set after possible rotation.

    Saves are append-only native checkpoints, not a multi-record transaction.
    Partial saves remain recoverable; no manifest is approved until every final
    readback succeeds. An unchanged retry uses native deduplication.
    """
    records = manifest["records"]
    if allow_save:
        for checkpoint in records:
            save_and_verify(repo, checkpoint, call)
    return [
        {
            "locator": save_and_verify(repo, checkpoint, call, allow_save=False),
            "checkpoint_sha256": _sha(
                json.dumps(
                    checkpoint,
                    sort_keys=True,
                    separators=(",", ":"),
                ).encode("utf-8")
            ),
        }
        for checkpoint in records
    ]


def _find_verified_record(
    repo: Path, checkpoint: dict[str, str], call: ToolCall
) -> str | None:
    scope = {"repo_scope": str(repo)}
    for tier in ("episodic", "archival"):
        relative = f".agents/memory/{tier}_memory.md"
        if not (repo / relative).exists():
            continue
        for start, end in _record_locations(repo, relative, checkpoint["summary"]):
            text = _tool_text(
                call(
                    "read_file_chunk",
                    {
                        **scope,
                        "filepath": relative,
                        "start_line": start,
                        "end_line": end,
                    },
                )
            )
            record = _read_record(text, _scoped_file(repo, relative), start, end)
            if any(
                record.get(label) != checkpoint[key] for key, label in FIELDS.items()
            ):
                raise GuardError(
                    "saved handoff is stale; revise factual summary and save again"
                )
            return f"{relative}:{start}"
    return None


def _selected_client_policy(
    repo: Path,
    policy_path: Path,
    executable: Path | None = None,
) -> dict[str, Any]:
    # The exact locator is explicit. Parse locally, retaining only the selected
    # MCP stanza's scope/enablement/tool policy; never emit provider or auth data.
    project_path = _scoped_file(repo, PROJECT_CONFIG)
    project = tomllib.loads(_read_bounded(project_path, MAX_JSON_BYTES).decode("utf-8"))
    if "anisguard" in project.get("mcp_servers", {}):
        policy_path = project_path
    for component in (policy_path, *policy_path.parents):
        if component.is_symlink():
            raise GuardError("linked client-policy locator refused")
    metadata = policy_path.stat()
    if not stat.S_ISREG(metadata.st_mode) or metadata.st_nlink != 1:
        raise GuardError("regular unlinked client-policy file required")
    configured = tomllib.loads(
        _read_bounded(policy_path, MAX_REPLY_BYTES).decode("utf-8")
    )
    entry = configured.get("mcp_servers", {}).get("anisguard")
    if not isinstance(entry, dict) or entry.get("enabled", True) is not True:
        raise GuardError("enabled selected-client AnisGuard MCP binding required")
    _validate_tool_lists(entry)
    selected_executable = _scoped_file(repo, entry.get("command"))
    if (
        (executable is not None and selected_executable != executable)
        or entry.get("args") != ["mcp"]
        or entry.get("cwd") != str(repo)
        or entry.get("env", {}).get("ANISGUARD_REPO_ROOT") != str(repo)
    ):
        raise GuardError("selected MCP binding differs from the reviewed native scope")
    tool_policy = {}
    for tool in ("get_memory_status", "record_memory_checkpoint", "read_file_chunk"):
        settings = entry.get("tools", {}).get(tool, {})
        approval = settings.get(
            "approval_mode", entry.get("default_tools_approval_mode")
        )
        enabled = (
            tool not in entry.get("disabled_tools", [])
            and ("enabled_tools" not in entry or tool in entry["enabled_tools"])
            and settings.get("enabled", True) is True
        )
        permitted = approval in {None, "approve"} or (
            tool == "record_memory_checkpoint" and approval == "prompt"
        )
        if not enabled or not permitted:
            raise GuardError(
                "required memory tool is disabled or denied by selected-client policy"
            )
        tool_policy[tool] = {"enabled": enabled, "approval_mode": approval}
    selected = {
        "enabled": True,
        "command": str(selected_executable),
        "args": ["mcp"],
        "cwd": str(repo),
        "repo_scope": str(repo),
        "tools": tool_policy,
    }
    digest = _sha(json.dumps(selected, sort_keys=True, separators=(",", ":")).encode())
    return {
        "path": str(policy_path),
        "server": "anisguard",
        "sha256": digest,
        "checkpoint_write_allowed": tool_policy["record_memory_checkpoint"][
            "approval_mode"
        ]
        != "prompt",
    }


def _validate_tool_lists(entry: dict[str, Any]) -> None:
    for key in ("enabled_tools", "disabled_tools"):
        if key in entry and (
            not isinstance(entry[key], list)
            or any(not isinstance(tool, str) for tool in entry[key])
        ):
            raise GuardError("selected-client tool lists are malformed")


def _require_automation_authority(
    repo: Path,
    relative: str,
    expected_sha: str,
    native_sha: str,
    policy: dict[str, Any],
) -> None:
    raw = _read_bounded(_scoped_file(repo, relative), MAX_JSON_BYTES)
    if _sha(raw) != expected_sha:
        raise GuardError("scoped automation authority has drifted")
    authority = _json(raw)
    if (
        authority.get("kind") != "anisguard_compaction_authority"
        or authority.get("schema_version") != 1
        or authority.get("repo_scope") != str(repo)
        or authority.get("status") != "active"
        or authority.get("operations")
        != ["get_memory_status", "record_memory_checkpoint", "read_file_chunk"]
        or authority.get("native_sha256") != native_sha
        or authority.get("controller_sha256") != _executable_sha(Path(__file__))
        or authority.get("selected_client_policy") != policy
        or not isinstance(authority.get("owner_request_locator"), str)
        or not authority["owner_request_locator"].strip()
    ):
        raise GuardError("exact-scope save/readback automation authority required")


class NativeMCP:
    """A bounded, short-lived native stdio connection with no model calls."""

    def __init__(self, repo: Path, executable: Path, timeout: float = 8.0):
        self.repo = repo
        self.executable = executable
        self.deadline = time.monotonic() + timeout
        self.request_id = 0
        self.responses: queue.Queue[bytes] = queue.Queue(maxsize=2)

    def __enter__(self) -> NativeMCP:
        env = dict(os.environ)
        env.update(
            {
                "ANISGUARD_REPO_ROOT": str(self.repo),
                "ANISGUARD_GLOBAL_MEMORY_ROOT": "",
                "ANISGUARD_HELA_MODE": "off",
            }
        )
        self.process = subprocess.Popen(
            [str(self.executable), "mcp"],
            cwd=self.repo,
            env=env,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
        )
        threading.Thread(target=self._read, daemon=True).start()
        try:
            self.request(
                "initialize",
                {
                    "protocolVersion": "2025-06-18",
                    "capabilities": {},
                    "clientInfo": {
                        "name": "anisguard-compaction-guard",
                        "version": "1",
                    },
                },
            )
            self._send({"jsonrpc": "2.0", "method": "notifications/initialized"})
        except Exception:
            self.__exit__(None, None, None)
            raise
        return self

    def _read(self) -> None:
        assert self.process.stdout is not None
        while True:
            raw = self.process.stdout.readline(MAX_REPLY_BYTES + 1)
            self.responses.put(raw)
            if not raw or len(raw) > MAX_REPLY_BYTES:
                return

    def _send(self, value: dict[str, Any]) -> None:
        assert self.process.stdin is not None
        self.process.stdin.write(json.dumps(value).encode("utf-8") + b"\n")
        self.process.stdin.flush()

    def request(self, method: str, params: dict[str, Any]) -> dict[str, Any]:
        self.request_id += 1
        self._send(
            {
                "jsonrpc": "2.0",
                "id": self.request_id,
                "method": method,
                "params": params,
            }
        )
        remaining = self.deadline - time.monotonic()
        if remaining <= 0:
            raise GuardError("native MCP deadline exceeded")
        try:
            raw = self.responses.get(timeout=remaining)
        except queue.Empty as exc:
            raise GuardError("native MCP deadline exceeded") from exc
        reply = _json(raw, MAX_REPLY_BYTES)
        if (
            reply.get("id") != self.request_id
            or reply.get("jsonrpc") != "2.0"
            or "error" in reply
            or not isinstance(reply.get("result"), dict)
        ):
            raise GuardError("native MCP protocol response failed")
        return reply["result"]

    def call(self, tool: str, arguments: dict[str, Any]) -> dict[str, Any]:
        return self.request("tools/call", {"name": tool, "arguments": arguments})

    def __exit__(self, *_: Any) -> None:
        self.process.terminate()
        try:
            self.process.wait(timeout=1)
        except subprocess.TimeoutExpired:
            self.process.kill()
            self.process.wait(timeout=1)
        for stream in (self.process.stdin, self.process.stdout):
            if stream:
                stream.close()


def observe_owner(repo: Path, event: dict[str, Any], relative: str) -> None:
    """Invalidate old handoffs from a supported owner-prompt hook, without text."""
    if event.get("hook_event_name") != "UserPromptSubmit" or event.get("cwd") != str(
        repo
    ):
        raise GuardError("exact-scope UserPromptSubmit event required")
    prompt = event.get("prompt")
    if not isinstance(prompt, str) or not prompt:
        raise GuardError("owner prompt is missing")
    output = {
        "schema_version": 1,
        "kind": "anisguard_owner_event",
        "repo_scope": str(repo),
        "session_id": _single_line(event.get("session_id"), "session_id", 200),
        "turn_id": _single_line(event.get("turn_id"), "turn_id", 200),
        "latest_owner_request_sha256": _sha(prompt.encode("utf-8")),
        "observed_at": datetime.now(timezone.utc).isoformat(),
    }
    _write_managed_state(repo, relative, output)


def _owned_state(
    repo: Path, path: Path, kind: str, *, limit: int = MAX_JSON_BYTES
) -> bytes | None:
    if not path.exists() and not path.is_symlink():
        return None
    raw = _read_bounded(_scoped_file(repo, str(path)), limit)
    record = _json(raw, limit)
    if record.get("kind") != kind or record.get("repo_scope") != str(repo):
        raise GuardError("transient state target is not guard-owned")
    return raw


def _write_managed_state(
    repo: Path, relative: str, output: dict[str, Any], *, limit: int = MAX_JSON_BYTES
) -> None:
    # No directory installation, memory enablement or unrelated-file replacement.
    path = repo / relative
    frontier = _scoped_file(repo, FRONTIER_PATH)
    if path.parent != frontier.parent or path.suffix != ".json":
        raise GuardError(
            "transient JSON target requires the existing working directory"
        )
    lock = path.with_suffix(".json.lock")
    descriptor = os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    os.close(descriptor)
    try:
        before = _owned_state(repo, path, output["kind"], limit=limit)
        payload = json.dumps(output, sort_keys=True).encode("utf-8") + b"\n"
        if len(payload) > limit:
            raise GuardError("managed state exceeds its bounded write budget")
        receipt_path = path.with_suffix(".json.receipt.json")
        receipt_kind = output["kind"] + "_receipt"
        _owned_state(repo, receipt_path, receipt_kind)
        previous_path = path.with_suffix(".json.previous.json")
        _owned_state(repo, previous_path, output["kind"], limit=limit)
        receipt = {
            "kind": receipt_kind,
            "repo_scope": str(repo),
            "state": "pending",
            "before_sha256": _sha(before) if before else None,
            "after_sha256": _sha(payload),
        }
        _atomic_state(receipt_path, json.dumps(receipt).encode("utf-8"))
        if before is not None:
            _atomic_state(previous_path, before)
        current = _owned_state(repo, path, output["kind"], limit=limit)
        if current != before:
            raise GuardError("transient state drifted before atomic apply")
        _atomic_state(path, payload)
        receipt["state"] = "complete"
        _atomic_state(receipt_path, json.dumps(receipt).encode("utf-8"))
    finally:
        os.unlink(lock)


def prepare_handoff(
    repo: Path,
    owner_relative: str,
    state_relative: str,
    handoff_relative: str,
    draft: dict[str, Any],
    policy_path: Path | None = None,
) -> dict[str, Any]:
    """Prepare explicitly curated facts; never generate a transcript summary."""
    if set(draft) - {
        "objective",
        "owner_corrections",
        "checkpoint",
        "checkpoint_manifest",
        "source_paths",
    }:
        raise GuardError("unexpected fields in factual handoff draft")
    if ("checkpoint" in draft) == ("checkpoint_manifest" in draft):
        raise GuardError("exactly one checkpoint or checkpoint manifest required")
    payload_key = (
        "checkpoint_manifest" if "checkpoint_manifest" in draft else "checkpoint"
    )
    payload = draft[payload_key]
    if payload_key == "checkpoint_manifest":
        # Validate shape before consulting the first record or writing state.
        if (
            not isinstance(payload, dict)
            or not isinstance(payload.get("records"), list)
            or not payload["records"]
        ):
            raise GuardError("strict bounded checkpoint manifest required")
        first = payload["records"][0]
    else:
        first = payload
    if not isinstance(first, dict):
        raise GuardError("checkpoint fields required")
    owner_raw = _verified_owner_event(repo, owner_relative)
    owner = _json(owner_raw)
    policy = _selected_client_policy(repo, policy_path or repo / PROJECT_CONFIG)
    state = {
        "schema_version": 1,
        "kind": "anisguard_curated_compaction_state",
        "repo_scope": str(repo),
        "session_id": owner["session_id"],
        "turn_id": owner["turn_id"],
        "latest_owner_request_sha256": owner["latest_owner_request_sha256"],
        "objective": draft.get("objective"),
        "owner_corrections": draft.get("owner_corrections"),
        "next_step": first.get("next_step"),
    }
    state_raw = json.dumps(state, sort_keys=True).encode("utf-8") + b"\n"
    sources = draft.get("source_paths", [])
    if (
        not isinstance(sources, list)
        or len(sources) > 6
        or any(not isinstance(value, str) for value in sources)
    ):
        raise GuardError("at most six additional source paths allowed")
    sources = list(dict.fromkeys([FRONTIER_PATH, PROJECT_CONFIG, *sources]))
    if payload_key == "checkpoint_manifest" and all(
        (repo / name).exists() or (repo / name).is_symlink()
        for name in (LEDGER_PATH, GENESIS_PATH)
    ):
        sources = list(dict.fromkeys([*sources, LEDGER_PATH, GENESIS_PATH]))
    snapshots = {
        str(path.relative_to(repo)): _source_hash(repo, path)
        for path in (_scoped_file(repo, value) for value in sources)
    }
    now = time.time()
    handoff = {
        "schema_version": 1,
        "kind": "anisguard_curated_handoff",
        "repo_scope": str(repo),
        "session_id": owner["session_id"],
        "turn_id": owner["turn_id"],
        "current_state_sha256": _sha(state_raw),
        "prepared_at": datetime.fromtimestamp(now, timezone.utc).isoformat(),
        "expires_at": datetime.fromtimestamp(
            now + MAX_HANDOFF_AGE_SECONDS,
            timezone.utc,
        ).isoformat(),
        "source_hashes": snapshots,
        "selected_client_policy": policy,
        payload_key: payload,
    }
    event = {
        "hook_event_name": "PreCompact",
        "trigger": "manual",
        "cwd": str(repo),
        "session_id": owner["session_id"],
        "turn_id": owner["turn_id"],
    }
    checkpoint = validate_handoff(repo, event, handoff, state_raw, now, owner_raw)
    _write_managed_state(repo, state_relative, state)
    if _verified_owner_event(repo, owner_relative) != owner_raw:
        raise GuardError("owner prompt changed during handoff preparation")
    _write_managed_state(repo, handoff_relative, handoff)
    return {
        "current_state_sha256": _sha(state_raw),
        "status": "prepared",
        (
            "checkpoint_manifest_request"
            if payload_key == "checkpoint_manifest"
            else "checkpoint_request"
        ): {"repo_scope": str(repo), **checkpoint},
    }


def _atomic_state(path: Path, payload: bytes) -> None:
    if path.is_symlink() or (path.exists() and path.stat().st_nlink != 1):
        raise GuardError("linked transient state target refused")
    descriptor, temporary = tempfile.mkstemp(
        prefix=".compaction-owner-", dir=path.parent
    )
    try:
        with os.fdopen(descriptor, "wb") as stream:
            stream.write(payload)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
        directory_fd = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY)
        try:
            os.fsync(directory_fd)
        finally:
            os.close(directory_fd)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


def _verified_owner_event(repo: Path, relative: str) -> bytes:
    return _verified_managed_state(repo, relative, "anisguard_owner_event")


def _verified_managed_state(
    repo: Path, relative: str, kind: str, *, limit: int = MAX_JSON_BYTES
) -> bytes:
    path = _scoped_file(repo, relative)
    _require_unlocked(path)
    raw = _read_bounded(path, limit)
    receipt = _json(
        _read_bounded(
            _scoped_file(repo, str(path.with_suffix(".json.receipt.json"))),
            MAX_JSON_BYTES,
        )
    )
    if (
        receipt.get("kind") != kind + "_receipt"
        or receipt.get("repo_scope") != str(repo)
        or receipt.get("state") != "complete"
        or receipt.get("after_sha256") != _sha(raw)
    ):
        raise GuardError("transient update is pending or has drifted")
    _require_unlocked(path)
    return raw


def _require_unlocked(path: Path) -> None:
    lock = path.with_suffix(".json.lock")
    if lock.exists() or lock.is_symlink():
        raise GuardError("transient state has an unfinished update; retain context")


def main(argv: list[str] | None = None) -> int:
    # A nonzero exit can be only a hook failure, which may not block the host.
    # Return explicit supported JSON even when arguments or transport fail.
    result: dict[str, Any] = {
        "continue": False,
        "stopReason": "Save-first guard failed.",
    }
    try:
        parser = argparse.ArgumentParser(description=__doc__)
        parser.add_argument("--repo", required=True)
        parser.add_argument("--owner-event", required=True)
        modes = parser.add_mutually_exclusive_group()
        modes.add_argument("--observe-owner", action="store_true")
        modes.add_argument("--prepare", action="store_true")
        parser.add_argument("--handoff")
        parser.add_argument("--current-state")
        parser.add_argument("--native")
        parser.add_argument("--native-sha256")
        parser.add_argument("--codex-config")
        parser.add_argument("--automation-authority")
        parser.add_argument("--authority-sha256")
        args = parser.parse_args(argv)
        repo = Path(args.repo).resolve(strict=True)
        event = _json(sys.stdin.buffer.read(MAX_JSON_BYTES + 1))
        if args.observe_owner:
            observe_owner(repo, event, args.owner_event)
            print("{}")
            return 0
        if args.prepare:
            prepared = prepare_handoff(
                repo,
                args.owner_event,
                args.current_state,
                args.handoff,
                event,
                Path(args.codex_config).absolute() if args.codex_config else None,
            )
            print(json.dumps(prepared))
            return 0
        handoff_raw = _verified_managed_state(
            repo, args.handoff, "anisguard_curated_handoff"
        )
        handoff = _json(handoff_raw)
        state_raw = _verified_managed_state(
            repo, args.current_state, "anisguard_curated_compaction_state"
        )
        owner_raw = _verified_owner_event(repo, args.owner_event)
        checkpoint = validate_handoff(
            repo, event, handoff, state_raw, time.time(), owner_raw
        )
        executable = _scoped_file(repo, args.native)
        policy_path = (
            Path(args.codex_config).absolute()
            if args.codex_config
            else repo / PROJECT_CONFIG
        )
        policy = _selected_client_policy(repo, policy_path, executable)
        if handoff.get("selected_client_policy") != policy:
            raise GuardError("selected client policy changed after handoff preparation")
        if _executable_sha(executable) != args.native_sha256:
            raise GuardError("native executable differs from the reviewed binding")
        _require_automation_authority(
            repo,
            args.automation_authority,
            args.authority_sha256,
            args.native_sha256,
            policy,
        )
        with NativeMCP(repo, executable) as native:
            if "records" in checkpoint:
                verified = save_manifest_and_verify(
                    repo,
                    checkpoint,
                    native.call,
                    allow_save=policy["checkpoint_write_allowed"],
                )
                locator = ", ".join(row["locator"] for row in verified)
            else:
                locator = save_and_verify(
                    repo,
                    checkpoint,
                    native.call,
                    allow_save=policy["checkpoint_write_allowed"],
                )
        # Recheck owner state and sources after saving so concurrent corrections
        # deny this compaction even though the prior handoff remains preserved.
        fresh_state = _verified_managed_state(
            repo, args.current_state, "anisguard_curated_compaction_state"
        )
        if (
            _verified_managed_state(repo, args.handoff, "anisguard_curated_handoff")
            != handoff_raw
        ):
            raise GuardError("curated handoff changed during save/readback")
        fresh_owner = _verified_owner_event(repo, args.owner_event)
        if _selected_client_policy(repo, policy_path, executable) != policy:
            raise GuardError("selected client policy changed during save/readback")
        _require_automation_authority(
            repo,
            args.automation_authority,
            args.authority_sha256,
            args.native_sha256,
            policy,
        )
        _require_unlocked(_scoped_file(repo, args.current_state))
        _require_unlocked(_scoped_file(repo, args.handoff))
        if (
            validate_handoff(
                repo, event, handoff, fresh_state, time.time(), fresh_owner
            )
            != checkpoint
        ):
            raise GuardError("handoff changed during save/readback")
        result = {
            "continue": True,
            "systemMessage": f"AnisGuard handoff saved and verified at {locator}.",
        }
    except (Exception, SystemExit) as exc:
        # Never put raw tool output, prompts, path contents or credentials into
        # hook output. Known guard errors are deliberately content-free messages.
        reason = (
            str(exc)
            if isinstance(exc, GuardError)
            else "Invalid input or unavailable save/readback transport."
        )
        result["stopReason"] = f"AnisGuard compaction denied: {reason}"
        result["systemMessage"] = (
            "Keep current context; refresh the handoff or resolve memory verification."
        )
    print(json.dumps(result, separators=(",", ":")))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
