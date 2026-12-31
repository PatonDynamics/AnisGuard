"""Prepare, save and verify a curated handoff before a host compaction request.

The caller supplies its normal MCP tool path, including approval handling, and
its supported host compaction method. This module installs no hooks, starts no
native MCP process and makes no model calls. A host acknowledgement proves only
that compaction was requested; completion remains a separate host observation.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import stat
import time
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Callable, Iterator

from scripts import compaction_guard as guard

OWNER_PATH = ".agents/working/compaction-owner-v1.json"
STATE_PATH = ".agents/working/compaction-state-v1.json"
HANDOFF_PATH = ".agents/working/compaction-handoff-v1.json"
JOURNAL_PATH = ".agents/working/compaction-pipeline-v1.json"
JOURNAL_KIND = "anisguard_compaction_pipeline"
LOCK_KIND = "anisguard_compaction_pipeline_lock"
MAX_JOURNAL_BYTES = 128 * 1024
GENESIS_PATH = guard.GENESIS_PATH
LEDGER_PATH = guard.LEDGER_PATH
DISPATCH_STATES = {
    "dispatch_pending",
    "dispatch_uncertain",
    "compaction_requested",
    "compaction_rejected",
}
CompactionRequest = Callable[[dict[str, Any]], dict[str, Any]]


class PipelineError(guard.GuardError):
    """The pipeline must retain current context instead of requesting compaction."""


def _digest(value: Any) -> str:
    return hashlib.sha256(
        json.dumps(value, sort_keys=True, separators=(",", ":")).encode("utf-8")
    ).hexdigest()


def _repository(value: Path | str) -> Path:
    path = Path(value)
    if not path.is_absolute() or any(p.is_symlink() for p in (path, *path.parents)):
        raise PipelineError("an exact unlinked absolute repository is required")
    repo = path.resolve(strict=True)
    guard._scoped_file(repo, guard.FRONTIER_PATH)
    return repo


@contextmanager
def _pipeline_lock(repo: Path) -> Iterator[None]:
    # A process-held lock releases on process loss. The durable journal, rather
    # than a stale PID or automatic retry, decides whether dispatch may resume.
    try:
        import fcntl
    except ImportError as exc:
        raise PipelineError("process-held pipeline locking is unsupported") from exc
    path = repo / (JOURNAL_PATH + ".flow-lock.json")
    flags = os.O_RDWR | os.O_NOFOLLOW
    try:
        descriptor = os.open(path, flags | os.O_CREAT | os.O_EXCL, 0o600)
        created = True
    except FileExistsError:
        descriptor = os.open(path, flags)
        created = False
    try:
        metadata = os.fstat(descriptor)
        if not stat.S_ISREG(metadata.st_mode) or metadata.st_nlink != 1:
            raise PipelineError("pipeline lock must be an unlinked regular file")
        try:
            fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as exc:
            raise PipelineError("another save-first pipeline is active") from exc
        identity = {
            "schema_version": 1,
            "kind": LOCK_KIND,
            "repo_scope": str(repo),
        }
        if created:
            os.write(descriptor, json.dumps(identity, sort_keys=True).encode())
            os.fsync(descriptor)
        elif guard._json(os.read(descriptor, guard.MAX_JSON_BYTES + 1)) != identity:
            raise PipelineError("pipeline lock target is not owned by this guard")
        yield
    finally:
        os.close(descriptor)


def _journal(repo: Path) -> dict[str, Any]:
    path = repo / JOURNAL_PATH
    if not path.exists() and not path.is_symlink():
        return {
            "schema_version": 1,
            "kind": JOURNAL_KIND,
            "repo_scope": str(repo),
            "requests": {},
        }
    journal = guard._json(
        guard._verified_managed_state(
            repo, JOURNAL_PATH, JOURNAL_KIND, limit=MAX_JOURNAL_BYTES
        ),
        MAX_JOURNAL_BYTES,
    )
    if journal.get("schema_version") != 1 or not isinstance(
        journal.get("requests"), dict
    ):
        raise PipelineError("pipeline journal is invalid; retain current context")
    for request_id, entry in journal["requests"].items():
        _validate_journal_entry(request_id, entry)
    return journal


def _validate_journal_entry(request_id: str, entry: Any) -> None:
    if (
        not isinstance(entry, dict)
        or entry.get("request_id") != request_id
        or not re.fullmatch(r"compact-[0-9a-f]{24}", request_id)
        or entry.get("status") not in {"pending", "verified", *DISPATCH_STATES}
    ):
        raise PipelineError("pipeline journal has an invalid request")
    for field in (
        "event_key",
        "checkpoint_sha256",
        "owner_request_sha256",
        "draft_sha256",
    ):
        if not isinstance(entry.get(field), str) or not re.fullmatch(
            r"[0-9a-f]{64}", entry[field]
        ):
            raise PipelineError("pipeline journal has an invalid binding")
    for field in ("session_id", "turn_id"):
        guard._single_line(entry.get(field), field, 200)
    if entry.get("trigger") not in {"manual", "auto"}:
        raise PipelineError("pipeline journal has an invalid trigger")
    if "checkpoint_manifest" in entry:
        _validate_journal_manifest(entry)
    if entry["status"] != "pending" and not re.fullmatch(
        r"\.agents/memory/(episodic|archival)_memory\.md:[1-9][0-9]*",
        entry.get("checkpoint_locator", ""),
    ):
        raise PipelineError("pipeline journal has an invalid checkpoint locator")


def _validate_journal_manifest(entry: dict[str, Any]) -> None:
    manifest = entry["checkpoint_manifest"]
    version = manifest.get("schema_version") if isinstance(manifest, dict) else None
    typed = version == 2
    fields = {"schema_version", "records"} | (
        {"repository_binding"} if typed else set()
    )
    if (
        not isinstance(manifest, dict)
        or set(manifest) != fields
        or type(version) is not int
        or version not in {1, 2}
        or not isinstance(manifest["records"], list)
        or not version <= len(manifest["records"]) <= 8 + version
        or _digest(manifest) != entry["checkpoint_sha256"]
    ):
        raise PipelineError("pipeline journal manifest is invalid")
    checkpoints = manifest["records"]
    for checkpoint in checkpoints:
        guard._checkpoint_fields(checkpoint, marked=True)
        if not re.match(r"^\[handoff:[0-9a-f]{20}\] ", checkpoint["summary"]):
            raise PipelineError("pipeline journal fact marker is invalid")
        guard._single_line(checkpoint["summary"][31:], "complete fact", 300)
        if checkpoint["next_step"] != checkpoints[0]["next_step"]:
            raise PipelineError("pipeline journal next action is inconsistent")
    snapshots = entry.get("source_hashes")
    _validate_journal_source_hashes(snapshots)
    if typed:
        _validate_journal_repository_binding(manifest, snapshots, checkpoints[-1])
    if entry["status"] != "pending":
        _validate_journal_checkpoint_records(entry, checkpoints)


def _validate_journal_source_hashes(snapshots):
    if (
        not isinstance(snapshots, dict)
        or not {guard.FRONTIER_PATH, guard.PROJECT_CONFIG} <= set(snapshots)
        or len(snapshots) > 8
    ):
        raise PipelineError("pipeline journal source bindings are invalid")
    for path, digest in snapshots.items():
        if (
            not isinstance(path, str)
            or Path(path).is_absolute()
            or ".." in Path(path).parts
            or not isinstance(digest, str)
            or not re.fullmatch(r"[0-9a-f]{64}", digest)
        ):
            raise PipelineError("pipeline journal source bindings are invalid")


def _validate_journal_repository_binding(manifest, snapshots, checkpoint):
    binding = manifest["repository_binding"]
    if (
        not isinstance(binding, dict)
        or set(binding) != {"task_id", "next_action_id", "frontier_sha256"}
        or not {GENESIS_PATH, LEDGER_PATH} <= snapshots.keys()
        or binding["frontier_sha256"] != snapshots[guard.FRONTIER_PATH]
        or guard.repository_binding_summary(binding) != checkpoint["summary"][31:]
    ):
        raise PipelineError("pipeline journal repository task binding is invalid")
    guard._single_line(binding["task_id"], "task id", 80)
    guard._single_line(binding["next_action_id"], "next action id", 160)


def _validate_journal_checkpoint_records(
    entry: dict[str, Any], checkpoints: list[dict[str, Any]]
) -> None:
    records = entry.get("checkpoint_records")
    if not isinstance(records, list) or len(records) != len(checkpoints):
        raise PipelineError("pipeline journal checkpoint set is incomplete")
    for row, checkpoint in zip(records, checkpoints):
        if (
            not isinstance(row, dict)
            or set(row) != {"locator", "checkpoint_sha256"}
            or row["checkpoint_sha256"] != _digest(checkpoint)
            or not re.fullmatch(
                r"\.agents/memory/(episodic|archival)_memory\.md:[1-9][0-9]*",
                row["locator"],
            )
        ):
            raise PipelineError("pipeline journal checkpoint binding is invalid")
    if entry.get("checkpoint_locator") != records[0]["locator"]:
        raise PipelineError("pipeline journal primary locator is inconsistent")


def _write_journal(repo: Path, journal: dict[str, Any]) -> None:
    if len(json.dumps(journal, sort_keys=True).encode()) + 1 > MAX_JOURNAL_BYTES:
        raise PipelineError("pipeline journal is full; preserve it for review")
    guard._write_managed_state(repo, JOURNAL_PATH, journal, limit=MAX_JOURNAL_BYTES)


def _selected_native(repo: Path, policy: dict[str, Any]) -> Path:
    configured = guard.tomllib.loads(
        guard._read_bounded(Path(policy["path"]), guard.MAX_REPLY_BYTES).decode("utf-8")
    )
    return guard._scoped_file(repo, configured["mcp_servers"]["anisguard"]["command"])


def _prepare(
    repo: Path,
    owner_event: dict[str, Any],
    draft: dict[str, Any],
    trigger: str,
    policy_path: Path | None,
) -> tuple[dict[str, Any], dict[str, Any], dict[str, Any], bytes, str]:
    if trigger not in {"manual", "auto"}:
        raise PipelineError("manual or auto compaction trigger required")
    guard.observe_owner(repo, owner_event, OWNER_PATH)
    guard.prepare_handoff(
        repo, OWNER_PATH, STATE_PATH, HANDOFF_PATH, draft, policy_path
    )
    raw = guard._verified_managed_state(repo, HANDOFF_PATH, "anisguard_curated_handoff")
    handoff = guard._json(raw)
    event = {
        "hook_event_name": "PreCompact",
        "trigger": trigger,
        "cwd": str(repo),
        "session_id": owner_event.get("session_id"),
        "turn_id": owner_event.get("turn_id"),
    }
    checkpoint = guard.validate_handoff(
        repo,
        event,
        handoff,
        guard._verified_managed_state(
            repo, STATE_PATH, "anisguard_curated_compaction_state"
        ),
        time.time(),
        guard._verified_owner_event(repo, OWNER_PATH),
    )
    policy = guard._selected_client_policy(
        repo, policy_path or repo / guard.PROJECT_CONFIG
    )
    executable = _selected_native(repo, policy)
    return event, handoff, checkpoint, raw, guard._executable_sha(executable)


def _revalidate(
    repo: Path,
    event: dict[str, Any],
    handoff: dict[str, Any],
    checkpoint: dict[str, Any],
    handoff_raw: bytes,
    native_sha: str,
    policy_path: Path | None,
) -> None:
    if (
        guard._verified_managed_state(repo, HANDOFF_PATH, "anisguard_curated_handoff")
        != handoff_raw
    ):
        raise PipelineError("handoff changed during memory save/readback")
    policy = guard._selected_client_policy(
        repo, policy_path or repo / guard.PROJECT_CONFIG
    )
    if policy != handoff["selected_client_policy"]:
        raise PipelineError(
            "selected client policy changed during memory save/readback"
        )
    executable = _selected_native(repo, policy)
    if guard._executable_sha(executable) != native_sha:
        raise PipelineError("selected native executable changed during save/readback")
    fresh = guard.validate_handoff(
        repo,
        event,
        handoff,
        guard._verified_managed_state(
            repo, STATE_PATH, "anisguard_curated_compaction_state"
        ),
        time.time(),
        guard._verified_owner_event(repo, OWNER_PATH),
    )
    if fresh != checkpoint:
        raise PipelineError("current handoff changed during memory save/readback")


def _result(entry: dict[str, Any], *, memory_verified: bool) -> dict[str, Any]:
    status = entry["status"]
    if status == "dispatch_pending":
        status = "dispatch_uncertain"
    return {
        "status": status,
        "request_id": entry["request_id"],
        "memory_verified": memory_verified,
        "checkpoint_locator": entry.get("checkpoint_locator"),
        "checkpoint_sha256": entry["checkpoint_sha256"],
        "compaction_requested": status == "compaction_requested",
        "compaction_completed": False,
        "automatic_replay_allowed": False,
        **(
            {
                "checkpoint_manifest_sha256": entry["checkpoint_sha256"],
                "checkpoint_records": entry.get("checkpoint_records", []),
            }
            if "checkpoint_manifest" in entry
            else {}
        ),
    }


def _dispatch(
    repo: Path,
    journal: dict[str, Any],
    entry: dict[str, Any],
    request_compaction: CompactionRequest,
) -> dict[str, Any]:
    entry["status"] = "dispatch_pending"
    _write_journal(repo, journal)
    request = {
        "schema_version": 1,
        "repo_scope": str(repo),
        **{
            key: entry[key]
            for key in (
                "request_id",
                "session_id",
                "turn_id",
                "trigger",
                "checkpoint_locator",
                "checkpoint_sha256",
            )
        },
    }
    if "checkpoint_manifest" in entry:
        request.update(
            checkpoint_manifest_sha256=entry["checkpoint_sha256"],
            checkpoint_records=json.loads(json.dumps(entry["checkpoint_records"])),
        )
    try:
        receipt = request_compaction(json.loads(json.dumps(request)))
        if (
            not isinstance(receipt, dict)
            or type(receipt.get("accepted")) is not bool
            or any(receipt.get(key) != value for key, value in request.items())
        ):
            raise PipelineError("host compaction receipt is unbound or unavailable")
        entry["status"] = (
            "compaction_requested" if receipt["accepted"] else "compaction_rejected"
        )
    except Exception:
        # The host may already have acted. Persist uncertainty and never replay
        # the request automatically, including with a rotated draft/request ID.
        entry["status"] = "dispatch_uncertain"
    try:
        _write_journal(repo, journal)
    except Exception:
        entry["status"] = "dispatch_uncertain"
    return _result(entry, memory_verified=True)


def _run(
    repo: Path,
    owner_event: dict[str, Any],
    draft: dict[str, Any],
    tool_call: guard.ToolCall,
    request_compaction: CompactionRequest | None,
    trigger: str,
    policy_path: Path | None,
) -> dict[str, Any]:
    journal = _journal(repo)
    event_key = _digest(
        {
            "repo_scope": str(repo),
            "session_id": owner_event.get("session_id"),
            "turn_id": owner_event.get("turn_id"),
        }
    )
    for entry in journal["requests"].values():
        if entry.get("event_key") == event_key and entry["status"] in DISPATCH_STATES:
            previous = _result(entry, memory_verified=False)
            return {
                **previous,
                "status": "replay_refused",
                "previous_status": previous["status"],
                "compaction_requested": False,
                "verified_checkpoint_is_current": False,
            }
    event, handoff, checkpoint, raw, native_sha = _prepare(
        repo, owner_event, draft, trigger, policy_path
    )
    request_id = (
        "compact-"
        + _digest(
            {
                "event": event,
                "checkpoint": checkpoint,
                "owner_request_sha256": guard._json(
                    guard._verified_owner_event(repo, OWNER_PATH)
                )["latest_owner_request_sha256"],
            }
        )[:24]
    )
    entry = journal["requests"].setdefault(
        request_id,
        {
            "request_id": request_id,
            "event_key": event_key,
            "session_id": event["session_id"],
            "turn_id": event["turn_id"],
            "trigger": trigger,
            "status": "pending",
            "checkpoint_sha256": _digest(checkpoint),
            "owner_request_sha256": guard._json(
                guard._verified_owner_event(repo, OWNER_PATH)
            )["latest_owner_request_sha256"],
            "draft_sha256": _digest(draft),
        },
    )
    if "records" in checkpoint:
        entry["checkpoint_manifest"] = checkpoint
        entry["source_hashes"] = handoff["source_hashes"]
    _write_journal(repo, journal)
    # Approval remains on the supplied normal host MCP path. In particular,
    # prompt-mode tools are never replaced with a direct native write here.
    if "records" in checkpoint:
        records = guard.save_manifest_and_verify(repo, checkpoint, tool_call)
        locator = records[0]["locator"]
    else:
        records = None
        locator = guard.save_and_verify(repo, checkpoint, tool_call)
    _revalidate(repo, event, handoff, checkpoint, raw, native_sha, policy_path)
    entry.update(status="verified", checkpoint_locator=locator)
    if records is not None:
        entry["checkpoint_records"] = records
    _write_journal(repo, journal)
    _revalidate(repo, event, handoff, checkpoint, raw, native_sha, policy_path)
    if request_compaction is None:
        return {**_result(entry, memory_verified=True), "status": "checkpoint_verified"}
    return _dispatch(repo, journal, entry, request_compaction)


def recover_verified_handoff(
    repo: Path | str,
    request_id: str,
    tool_call: guard.ToolCall,
) -> dict[str, Any]:
    """Recover a complete historical handoff without trusting transient pointers.

    Every native record is retrieved again through the normal host tool path.
    This readback-only recovery does not attest that historical owner facts or source
    hashes still describe current work, and cannot dispatch or replay compaction.
    """
    try:
        repository = _repository(repo)
        with _pipeline_lock(repository):
            entry = _journal(repository)["requests"].get(request_id)
            if (
                not entry
                or "checkpoint_manifest" not in entry
                or entry["status"] == "pending"
            ):
                raise PipelineError(
                    "a fully verified durable handoff manifest is required"
                )
            records = guard.save_manifest_and_verify(
                repository,
                entry["checkpoint_manifest"],
                tool_call,
                allow_save=False,
            )
            manifest = entry["checkpoint_manifest"]
            facts = _handoff_facts(manifest)
            return {
                **_result(entry, memory_verified=True),
                "status": "handoff_recovered",
                "objective": facts[0],
                "owner_corrections": facts[1:],
                "next_step": entry["checkpoint_manifest"]["records"][0]["next_step"],
                "checkpoint_manifest": entry["checkpoint_manifest"],
                **(
                    {"repository_binding": manifest["repository_binding"]}
                    if "repository_binding" in manifest
                    else {}
                ),
                "checkpoint_records": records,
                "checkpoint_locator": records[0]["locator"],
                "source_hashes": entry["source_hashes"],
                "owner_request_sha256": entry["owner_request_sha256"],
                "current_owner_state_verified": False,
                "compaction_requested": False,
            }
    except Exception as exc:
        return {
            "status": "blocked",
            "memory_verified": False,
            "compaction_requested": False,
            "compaction_completed": False,
            "automatic_replay_allowed": False,
            "reason": str(exc)
            if isinstance(exc, guard.GuardError)
            else "Durable handoff or normal host readback failed.",
        }


def _handoff_facts(manifest):
    records = manifest["records"]
    if "repository_binding" in manifest:
        records = records[:-1]
    return [row["summary"][31:] for row in records]


def _owner_before_resume(
    repo: Path, entry: dict[str, Any], session_id: str, turn_id: str, prompt: str
) -> tuple[bytes, bytes]:
    current_raw = guard._verified_owner_event(repo, OWNER_PATH)
    current = guard._json(current_raw)
    original_identity = (entry["session_id"], entry["turn_id"])
    current_identity = (current.get("session_id"), current.get("turn_id"))
    if current_identity == original_identity:
        before_raw = current_raw
    elif current_identity == (session_id, turn_id) and current.get(
        "latest_owner_request_sha256"
    ) == guard._sha(prompt.encode("utf-8")):
        # Some hosts observe the first new prompt before preparing its context.
        # Require the last observed prompt before it to be the saved owner event.
        path = repo / OWNER_PATH
        before_raw = guard._owned_state(
            repo, path.with_suffix(".json.previous.json"), "anisguard_owner_event"
        )
        receipt = guard._json(
            guard._read_bounded(
                guard._scoped_file(repo, str(path.with_suffix(".json.receipt.json"))),
                guard.MAX_JSON_BYTES,
            )
        )
        if not before_raw or receipt.get("before_sha256") != guard._sha(before_raw):
            raise PipelineError(
                "saved owner event is no longer the immediate predecessor"
            )
    else:
        raise PipelineError("a newer owner event changed the handoff binding")
    before = guard._json(before_raw)
    if (
        before.get("session_id"),
        before.get("turn_id"),
    ) != original_identity or before.get("latest_owner_request_sha256") != entry[
        "owner_request_sha256"
    ]:
        raise PipelineError("verified handoff belongs to a different owner event")
    return before_raw, current_raw


def read_ordinary_handoff(
    repo: Path | str,
    request_id: str | None,
    *,
    session_id: str,
    turn_id: str,
    parent_session_id: str | None,
    prompt: str,
) -> dict[str, Any]:
    """Project current, saved facts for an explicit host-supplied continuation."""
    from working_set import inspect_controller_task_context

    repository = _repository(repo)
    session_id = guard._single_line(session_id, "session_id", 200)
    turn_id = guard._single_line(turn_id, "turn_id", 200)
    curated_raw = guard._verified_managed_state(
        repository, HANDOFF_PATH, "anisguard_curated_handoff"
    )
    curated = guard._json(curated_raw)
    eligible = [
        row
        for row in _journal(repository)["requests"].values()
        if row["status"] in {"verified", "compaction_requested"}
        and "repository_binding" in row.get("checkpoint_manifest", {})
        and row["session_id"] == curated.get("session_id")
        and row["turn_id"] == curated.get("turn_id")
        and (request_id is None or row["request_id"] == request_id)
    ]
    if len(eligible) != 1:
        raise PipelineError("one current verified durable handoff is required")
    entry = eligible[0]
    request_id = entry["request_id"]
    if turn_id == entry["turn_id"] or (
        session_id != entry["session_id"] and parent_session_id != entry["session_id"]
    ):
        raise PipelineError(
            "post-boundary host lineage does not match the saved handoff"
        )
    prior_owner, current_owner = _owner_before_resume(
        repository, entry, session_id, turn_id, prompt
    )
    state_raw = guard._verified_managed_state(
        repository, STATE_PATH, "anisguard_curated_compaction_state"
    )
    event = {
        "hook_event_name": "PreCompact",
        "trigger": entry["trigger"],
        "cwd": str(repository),
        "session_id": entry["session_id"],
        "turn_id": entry["turn_id"],
    }
    checkpoint = guard.validate_handoff(
        repository,
        event,
        curated,
        state_raw,
        guard._timestamp(curated.get("prepared_at")),
        prior_owner,
    )
    sources = entry["source_hashes"]
    if (
        checkpoint != entry["checkpoint_manifest"]
        or sources != curated["source_hashes"]
    ):
        raise PipelineError("verified manifest no longer matches the curated handoff")
    records = checkpoint["records"]
    locators = guard.read_verified_manifest_files(repository, records)
    next_step = records[0]["next_step"]
    binding, frontier = guard.repository_handoff_state(repository, sources, next_step)
    task = inspect_controller_task_context(repository)
    if (
        task.get("status") != "available"
        or task["current_task"].get("task_id") != binding["task_id"]
        or task["current_task"]["source"].get("sha256") != sources[LEDGER_PATH]
        or task["active_next_action"].get("id") != binding["next_action_id"]
        or task["active_next_action"].get("summary") != next_step
        or task["frontier"].get("sha256") != binding["frontier_sha256"]
    ):
        raise PipelineError("current task projection differs from the verified handoff")
    facts = _handoff_facts(checkpoint)
    guard._validate_source_hashes(repository, curated)
    if (
        _journal(repository)["requests"].get(request_id) != entry
        or guard._verified_owner_event(repository, OWNER_PATH) != current_owner
        or guard._verified_managed_state(
            repository, HANDOFF_PATH, "anisguard_curated_handoff"
        )
        != curated_raw
        or guard._verified_managed_state(
            repository, STATE_PATH, "anisguard_curated_compaction_state"
        )
        != state_raw
    ):
        raise PipelineError(
            "handoff or owner state changed during continuation readback"
        )
    return {
        "schema_version": 1,
        "status": "verified",
        "repo_scope": str(repository),
        "request_id": request_id,
        "checkpoint_manifest_sha256": entry["checkpoint_sha256"],
        "source_session_id": entry["session_id"],
        "source_turn_id": entry["turn_id"],
        "current_session_id": session_id,
        "current_turn_id": turn_id,
        "lineage_binding": "same_session"
        if session_id == entry["session_id"]
        else "host_parent",
        "current_task": task["current_task"],
        "next_action": task["active_next_action"],
        "frontier": {**task["frontier"], **frontier},
        "repository_binding": checkpoint["repository_binding"],
        "genesis_sha256": sources[GENESIS_PATH],
        "objective": facts[0],
        "owner_corrections": facts[1:],
        "checkpoint_records": [
            {**record, "locator": locator}
            for record, locator in zip(entry["checkpoint_records"], locators)
        ],
        "compaction_completed": False,
    }


def run_save_first(
    repo: Path | str,
    owner_event: dict[str, Any],
    draft: dict[str, Any],
    tool_call: guard.ToolCall,
    request_compaction: CompactionRequest | None = None,
    *,
    trigger: str = "manual",
    policy_path: Path | None = None,
) -> dict[str, Any]:
    """Run one explicitly supplied owner event through save-first host dispatch.

    ``owner_event`` is the supported UserPromptSubmit event with current exact
    scope/session/turn identity. Its prompt is only hashed; the caller curates
    ``draft`` facts without raw conversation text. A draft may use the legacy
    ``checkpoint`` or ``checkpoint_manifest={schema_version: 1, records: [...]}``.
    Manifest records contain the objective followed by every current correction,
    with exact complete facts as summaries and a shared next_step. Partial saves
    never authorize compaction. The complete set, source hashes and native record
    bindings persist in the existing request journal for verified restart recovery.
    The MCP callback must preserve
    the normal host tool approval policy. The compaction callback must return an
    ``accepted`` boolean and the exact request_id/repo_scope/session_id/turn_id.
    Failed or uncertain dispatch never receives an automatic retry.
    With no compaction callback, return ``checkpoint_verified`` after readback
    and drift checks, without creating dispatch intent or requesting compaction.
    """
    try:
        repository = _repository(repo)
        if not isinstance(owner_event, dict) or not isinstance(draft, dict):
            raise PipelineError("explicit owner event and curated draft required")
        if owner_event.get("hook_event_name") != "UserPromptSubmit" or owner_event.get(
            "cwd"
        ) != str(repository):
            raise PipelineError("exact-scope supported owner event required")
        for field in ("session_id", "turn_id"):
            guard._single_line(owner_event.get(field), field, 200)
        if not isinstance(owner_event.get("prompt"), str) or not owner_event["prompt"]:
            raise PipelineError("current owner prompt required for digest binding")
        with _pipeline_lock(repository):
            return _run(
                repository,
                owner_event,
                draft,
                tool_call,
                request_compaction,
                trigger,
                policy_path,
            )
    except Exception as exc:
        return {
            "status": "blocked",
            "memory_verified": False,
            "compaction_requested": False,
            "compaction_completed": False,
            "automatic_replay_allowed": False,
            "reason": str(exc)
            if isinstance(exc, guard.GuardError)
            else "Save-first input, journal or normal host memory transport failed.",
        }
