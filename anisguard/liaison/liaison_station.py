"""Run explicitly approved liaison objectives independently of a chat or viewer.

The station schedules already prepared board tasks. It retains approval and
dispatch receipts, while the selected host journal owns execution and recovery.
Neither a wake signal nor a worker restart can approve a new task.
"""

from __future__ import annotations

import argparse
import atexit
import base64
import math
import os
import re
import secrets
import stat
import subprocess
import sys
import time
from concurrent.futures import Future, ThreadPoolExecutor
from contextlib import contextmanager
from datetime import datetime, timedelta
from pathlib import Path
from threading import Event, Lock, Thread
from typing import Any, Callable, NamedTuple

if __package__ in (None, ""):
    import sys as _sys
    from pathlib import Path as _Path

    _sys.path.insert(0, str(_Path(__file__).resolve().parents[2]))

import liaison  # noqa: E402
from anisguard.liaison import liaison_adapter as adapter  # noqa: E402
from anisguard.liaison import liaison_antigravity as antigravity  # noqa: E402
from anisguard.liaison import liaison_host as host  # noqa: E402
from anisguard.liaison import liaison_peerworkstation as peerworkstation  # noqa: E402

OWNER = "anisguard-liaison-station-v1"
STATE_RELATIVE = ".agents/working/liaison-station-v1.json"
STATE_LOCK = STATE_RELATIVE + ".lock"
WORKER_LOCK = STATE_RELATIVE + ".worker-lock"
AUDIT_WORKER_LOCK = STATE_RELATIVE + ".audit-worker-lock"
AUDIT_LOCK = STATE_RELATIVE + ".audit-lock"
UTILITY_RELATIVE = ".agents/working/liaison-utility-v1.json"
UTILITY_LOCK = UTILITY_RELATIVE + ".lock"
UTILITY_OWNER = "anisguard-liaison-utility-v1"
MAX_UTILITY_BYTES = 16384
MAX_UTILITY_RECORDS = 32
RENEWAL_DIR = ".agents/working/liaison-station-renewals"
MAX_RENEWAL_RECEIPTS = 512
MAX_RENEWAL_RECEIPT_BYTES = 4096
RENEWAL_ID = re.compile(r"station-renewal-[0-9a-f]{32}")
MAX_OBJECTIVES = 16
MAX_WORKERS = 4
ADAPTERS = {
    "codex": adapter,
    "antigravity": antigravity,
    "peerworkstation": peerworkstation,
}
MAX_EVENTS = 128
MAX_PLAN_BYTES = MAX_WORKERS * adapter.MAX_PREPARED_BYTES + 4096
MAX_CIRCUIT_AUDIT_BYTES = 8192
MAX_STATE_BYTES = (
    MAX_OBJECTIVES * (MAX_PLAN_BYTES + 4096 + MAX_WORKERS * MAX_CIRCUIT_AUDIT_BYTES)
    + 32768
)
PLAN_FIELDS = {
    "objective_id",
    "repo_scope",
    "title",
    "trigger",
    "expires_at",
    "budget_seconds",
    "budget_output_bytes",
    "workers",
}
REVIEW_OPTION = "review_between_steps"
REVIEW_DECISIONS = {"accept", "needs_work"}
_CIRCUIT_REVIEW_FIELDS = {
    "objective_sha256",
    "request_sha256",
    "candidate_manifest_sha256",
    "report_sha256",
    "managed_inputs_sha256",
}
_CIRCUIT_TEST_PATHS = "circuit_test_paths"
_AUDIT_GATE_NAMES = ("Syntax", "Call Invariants", "6 Shields", "Tests")
_AUDIT_GATE_STATES = {"pass", "fail", "unknown"}
_AUDIT_DECISIONS = {"PASS": "accept", "TRIPPED": "needs_work", "UNKNOWN": None}
_AUDIT_IDENTITIES = {
    "repo_scope",
    "objective_id",
    "objective_sha256",
    "task_id",
    "request_id",
    "request_sha256",
    "result_sha256",
}
_AUDIT_RECEIPT_FIELDS = {
    "candidate_manifest_sha256",
    "report_sha256",
    "receipt_path",
    "status",
    "gates",
}
MIN_LEASE_SECONDS = 30
MAX_LEASE_SECONDS = 3600
STATES = {
    "armed",
    "working",
    "needs-reconciliation",
    "reconciling",
    "awaiting-review",
    "completed",
    "needs-work",
    "failed",
    "stopping",
    "stop-unconfirmed",
    "stopped",
    "expired",
}
OPEN = {"armed", "working", "needs-reconciliation", "reconciling"}
ACTIVE = {"reserved", "uncertain"}
ATTEMPT_STATES = ACTIVE | {"completed", "failed", "cancelled"}
CONTROLS = {"wake", "pause", "resume", "stop", "reconcile"}
RESERVATIONS = {
    "working": {"reserved"},
    "stopping": ACTIVE,
    "reconciling": {"uncertain"},
    "needs-reconciliation": {"uncertain"},
    "stop-unconfirmed": {"uncertain"},
}


class StationError(liaison.LiaisonError):
    """Station input, ownership, or state refusal."""


class _DispatchStopped(StationError):
    """The station stopped this objective before the host dispatch commit."""


class _StationBusy(StationError):
    """A competing state transaction can be polled again without dispatch."""


def _digest(value: Any) -> str:
    return liaison._sha(liaison._json(value))


def _validate_hash(value: Any, label: str) -> None:
    if not isinstance(value, str) or not liaison.HASH.fullmatch(value):
        raise StationError(f"Invalid {label}")


def _safe_title(value: Any) -> str:
    title = liaison._text(value, "objective title", 160)
    if host._sensitive(title):
        raise StationError("Objective title contains a sensitive-value marker")
    return title


def _provider(worker: dict[str, Any]) -> str:
    packet = worker["prepared"]
    owner = packet.get("generated_by") if isinstance(packet, dict) else None
    if owner == adapter.OWNER:
        return "codex"
    if owner == antigravity.OWNER:
        return "antigravity"
    if owner == peerworkstation.OWNER:
        return "peerworkstation"
    raise StationError("Unknown station worker provider")


def _worker_adapter(worker: dict[str, Any]):
    return ADAPTERS[_provider(worker)]


def _worker_executable(worker: dict[str, Any]) -> tuple[str, str] | dict[str, str]:
    env = worker["prepared"]["envelope"]
    if _provider(worker) == "codex":
        return env["codex_executable"], env["codex_executable_sha256"]
    return env["executable"]


def _station_plan_fields(value):
    fields = PLAN_FIELDS
    if isinstance(value, dict) and REVIEW_OPTION in value:
        fields = fields | {REVIEW_OPTION}
        if type(value[REVIEW_OPTION]) is not bool:
            raise StationError("Review between steps must be true or false")
    return fields


def _normalize_trigger(trigger: Any, deadline: datetime) -> dict[str, Any]:
    if trigger == {"kind": "event"}:
        return trigger
    if isinstance(trigger, dict) and trigger.get("kind") == "time":
        liaison._keys(trigger, {"kind", "at"}, "time trigger")
        at = liaison._time(trigger["at"])
        if at >= deadline:
            raise StationError("Scheduled wake must precede the objective expiry")
        return {"kind": "time", "at": liaison._stamp(at)}
    raise StationError("Trigger must be an explicit event or scheduled time")


def _normalize_plan(repo: Path, value: Any) -> dict[str, Any]:
    fields = _station_plan_fields(value)
    plan = dict(liaison._keys(value, fields, "station objective"))
    if plan["repo_scope"] != str(repo):
        raise StationError("Objective repository scope differs")
    if len(liaison._json(plan)) > MAX_PLAN_BYTES:
        raise StationError("Objective exceeds its byte bound")
    liaison._id(plan["objective_id"], "objective_id")
    plan["title"] = _safe_title(plan["title"])
    deadline = liaison._time(plan["expires_at"])
    plan["expires_at"] = liaison._stamp(deadline)
    plan["trigger"] = _normalize_trigger(plan["trigger"], deadline)
    workers = plan["workers"]
    if not isinstance(workers, list) or not 1 <= len(workers) <= MAX_WORKERS:
        raise StationError(f"An objective requires 1-{MAX_WORKERS} prepared workers")
    plan["workers"] = [_normalize_worker(repo, item) for item in workers]
    executables = {}
    for worker in plan["workers"]:
        provider = _provider(worker)
        executable = _worker_executable(worker)
        if executables.setdefault(provider, executable) != executable:
            raise StationError("Workers for one provider must use the same executable")
    if len(executables) > 1 and not plan.get(REVIEW_OPTION):
        raise StationError(
            "An objective must use one provider or require review between steps"
        )
    envelopes = [worker["prepared"]["envelope"] for worker in plan["workers"]]
    liaison._ids([env["request_id"] for env in envelopes], "worker request IDs")
    liaison._ids([env["task_id"] for env in envelopes], "worker task IDs")
    for field, cap in (("timeout_seconds", 600), ("output_max_bytes", 8192)):
        budget_field = {
            "timeout_seconds": "budget_seconds",
            "output_max_bytes": "budget_output_bytes",
        }[field]
        budget = liaison._int(plan[budget_field], 1, MAX_WORKERS * cap, budget_field)
        if sum(env[field] for env in envelopes) > budget:
            raise StationError(f"Prepared workers exceed the approved {budget_field}")
    return plan


def _circuit_test_paths(value, envelope):
    host._validate_allowed_paths(value)
    if not set(value) <= set(envelope["allowed_paths"]) or not all(
        not path.startswith("-")
        and "::" not in path
        and Path(path).name.startswith("test_")
        and Path(path).suffix == ".py"
        for path in value
    ):
        raise StationError(
            "Circuit test files must be explicit reserved test_*.py paths"
        )
    return sorted(value)


def _normalize_worker(repo: Path, value: Any) -> dict[str, Any]:
    fields = {"prepared", "acknowledge_preview_id"}
    if isinstance(value, dict) and _CIRCUIT_TEST_PATHS in value:
        fields.add(_CIRCUIT_TEST_PATHS)
    liaison._keys(value, fields, "station worker")
    provider = _provider(value)
    try:
        packet = _worker_adapter(value)._prepared(repo, value["prepared"])
    except TypeError as exc:
        raise StationError("Malformed prepared worker packet") from exc
    env = packet["envelope"]
    if any(
        path
        in {
            STATE_RELATIVE,
            STATE_LOCK,
            WORKER_LOCK,
            AUDIT_LOCK,
            AUDIT_WORKER_LOCK,
            RENEWAL_DIR,
        }
        or path.startswith(RENEWAL_DIR + "/")
        for path in env["allowed_paths"]
    ):
        raise StationError("Station state cannot be worker task source")
    ack = value["acknowledge_preview_id"]
    retained_ack = packet["preview"].get("preview_id")
    expected_ack = retained_ack
    if provider == "codex":
        task_hash = _digest(
            {
                "repo": str(repo),
                "session_id": env["session_id"],
                "task_id": env["task_id"],
            }
        )
        expected_ack = (
            "host-" + _digest({"envelope": env, "task_binding_hash": task_hash})[:32]
        )
    if ack != expected_ack or ack != retained_ack:
        raise StationError(
            "Each worker requires its exact host preview acknowledgement"
        )
    normalized = {"prepared": packet, "acknowledge_preview_id": ack}
    if _CIRCUIT_TEST_PATHS in value:
        normalized[_CIRCUIT_TEST_PATHS] = _circuit_test_paths(
            value[_CIRCUIT_TEST_PATHS], env
        )
    return normalized


def _approval(plan: dict[str, Any]) -> dict[str, str]:
    digest = _digest({"owner": OWNER, "action": "arm", "objective": plan})
    return {"plan_sha256": digest, "preview_id": "station-" + digest[:32]}


def _deadline(row: dict[str, Any]) -> datetime:
    return liaison._time(row.get("renewal", row["objective"])["expires_at"])


def _awaits_step_review(row: dict[str, Any]) -> bool:
    return row["state"] == "awaiting-review" and row["objective"].get(
        REVIEW_OPTION, False
    )


def _lease_is_open(row: dict[str, Any]) -> bool:
    return row["state"] in OPEN or _awaits_step_review(row)


def _check_live_plan(
    repo: Path, plan: dict[str, Any], now: datetime
) -> list[dict[str, str]]:
    deadline = liaison._time(plan["expires_at"])
    if not now < deadline <= now + timedelta(days=1):
        raise StationError("Objective expiry must be within the next 24 hours")
    trigger = plan["trigger"]
    wake_at = (
        max(now, liaison._time(trigger["at"])) if trigger["kind"] == "time" else now
    )
    tasks = []
    for worker in plan["workers"]:
        packet = worker["prepared"]
        provider_host = (
            host if _provider(worker) == "codex" else _worker_adapter(worker)
        )
        try:
            current, task = provider_host._preview_start_bound(
                repo, packet["envelope"], wake_at
            )
        except liaison.LiaisonError as exc:
            if wake_at == now:
                raise
            raise StationError(
                f"Prepared worker refused for scheduled wake. {exc}"
            ) from exc
        if liaison._json(packet["preview"]) != liaison._json(current):
            raise StationError("Prepared host preview drifted")
        tasks.append(
            {key: task[key] for key in ("title", "brief", "success_condition")}
        )
    return tasks


def _new_state(repo: Path) -> dict[str, Any]:
    return {
        "generated_by": OWNER,
        "schema_version": 1,
        "repo_scope": str(repo),
        "revision": 0,
        "objectives": {},
        "events": [],
    }


def _load(repo: Path) -> tuple[dict[str, Any], bytes | None]:
    path = liaison._safe(repo, repo / STATE_RELATIVE)
    if not path.exists():
        return _new_state(repo), None
    raw = liaison._read(path, MAX_STATE_BYTES)
    state = liaison._parse_json(raw)
    liaison._keys(state, set(_new_state(repo)), "station state")
    if (
        any(
            state[key] != value
            for key, value in _new_state(repo).items()
            if key in {"generated_by", "schema_version", "repo_scope"}
        )
        or type(state["schema_version"]) is not int
    ):
        raise StationError("Station state ownership or repository scope differs")
    revision = liaison._int(state["revision"], 0, 2**53 - 1, "station revision")
    objectives = state["objectives"]
    if not isinstance(objectives, dict) or len(objectives) > MAX_OBJECTIVES:
        raise StationError("Invalid retained station objectives")
    for objective_id, row in objectives.items():
        _validate_row(repo, objective_id, row)
    events = state["events"]
    if not isinstance(events, list) or len(events) != min(revision, MAX_EVENTS):
        raise StationError("Invalid retained station events")
    for sequence, event in enumerate(events, revision - len(events) + 1):
        liaison._keys(
            event,
            {"sequence", "at", "objective_id", "event", "request_id"},
            "station event",
        )
        if (
            type(event["sequence"]) is not int
            or event["sequence"] != sequence
            or event["objective_id"] not in objectives
        ):
            raise StationError("Station event identity differs")
        liaison._id(event["event"], "event")
        liaison._time(event["at"])
        if event["request_id"] is not None:
            liaison._id(event["request_id"], "event request ID")
    return state, raw


def _validate_retained_renewal(
    row: dict[str, Any], plan: dict[str, Any], approved_at: datetime
) -> None:
    if "renewal_receipt" in row:
        receipt = liaison._keys(
            row["renewal_receipt"],
            {"receipt_id", "completed"},
            "renewal receipt reference",
        )
        if (
            not isinstance(receipt["receipt_id"], str)
            or not RENEWAL_ID.fullmatch(receipt["receipt_id"])
            or type(receipt["completed"]) is not bool
        ):
            raise StationError("Invalid retained renewal receipt status")
    if "renewal" in row:
        renewal = liaison._keys(
            row["renewal"], {"expires_at", "renewed_at"}, "objective renewal"
        )
        renewed_at = liaison._time(renewal["renewed_at"])
        deadline = _deadline(row)
        if (
            renewed_at < approved_at
            or deadline <= max(renewed_at, liaison._time(plan["expires_at"]))
            or deadline > renewed_at + timedelta(seconds=MAX_LEASE_SECONDS)
        ):
            raise StationError("Retained objective renewal is outside its lease bound")


def _validate_retained_attempt(
    repo: Path,
    row: dict[str, Any],
    plan: dict[str, Any],
    attempt: dict[str, Any],
    index: int,
    last_index: int,
) -> None:
    liaison._keys(
        {
            key: value
            for key, value in attempt.items()
            if key not in {"review", "result_sha256", "circuit_audit"}
        }
        if isinstance(attempt, dict)
        else attempt,
        {
            "request_id",
            "reserved_at",
            "state",
            "host_state",
            "result_code",
        },
        "dispatch reservation",
    )
    worker = plan["workers"][index]
    expected = worker["prepared"]["envelope"]["request_id"]
    states = (
        host.STATES if _provider(worker) == "codex" else _worker_adapter(worker).STATES
    )
    if (
        attempt["request_id"] != expected
        or attempt["state"] not in ATTEMPT_STATES
        or attempt["host_state"] not in (states | {None})
        or (index < last_index and attempt["state"] != "completed")
    ):
        raise StationError("Dispatch reservation identity or ordering differs")
    liaison._time(attempt["reserved_at"])
    if attempt["result_code"] is not None:
        liaison._id(attempt["result_code"], "reservation result code")
    requires_result = bool(plan.get(REVIEW_OPTION)) and attempt["state"] == "completed"
    if requires_result != ("result_sha256" in attempt):
        raise StationError("Dispatch reservation result binding differs")
    if requires_result:
        _validate_hash(attempt["result_sha256"], "retained result hash")
    reviewed = attempt.get("review")
    if "review" in attempt:
        _validate_retained_review(row, worker, attempt, reviewed)
    if "circuit_audit" in attempt:
        _validate_retained_audit(repo, row, worker, attempt)
    if (
        plan.get(REVIEW_OPTION)
        and index < last_index
        and (reviewed or {}).get("decision") != "accept"
    ):
        raise StationError("Dispatch followed a worker without an accepted review")


def _validate_retained_stage(
    row: dict[str, Any], plan: dict[str, Any], attempts: list
) -> None:
    stage = row["state"]
    last = attempts[-1]["state"] if attempts else None
    if stage in RESERVATIONS:
        if last not in RESERVATIONS[stage]:
            raise StationError("Unresolved objective lacks its dispatch reservation")
    elif last in ACTIVE:
        raise StationError(
            "Unresolved dispatch reservation conflicts with objective state"
        )
    last_review = (
        (attempts[-1].get("review") or {}).get("decision") if attempts else None
    )
    if stage == "armed" and (
        len(attempts) == len(plan["workers"])
        or last not in {None, "completed"}
        or (plan.get(REVIEW_OPTION) and attempts and last_review != "accept")
    ):
        raise StationError("Armed objective has no undispatched worker")
    if stage == "awaiting-review" and (
        last != "completed"
        or last_review is not None
        or (not plan.get(REVIEW_OPTION) and len(attempts) != len(plan["workers"]))
    ):
        raise StationError("Objective review lacks complete worker records")
    if (
        stage == "completed"
        and (last_review != "accept" or len(attempts) != len(plan["workers"]))
    ) or (stage == "needs-work" and last_review != "needs_work"):
        raise StationError("Objective disposition lacks its exact step review")
    if (stage in {"stopping", "stop-unconfirmed", "stopped", "expired"}) != bool(
        row["stop_reason"]
    ):
        raise StationError("Stop intent conflicts with objective state")


def _validate_row(repo: Path, objective_id: str, row: dict[str, Any]) -> None:
    liaison._keys(
        {
            key: value
            for key, value in row.items()
            if key not in {"renewal", "renewal_receipt"}
        }
        if isinstance(row, dict)
        else row,
        {
            "objective",
            "approval",
            "approved_at",
            "state",
            "paused",
            "woken_at",
            "attempts",
            "stop_reason",
        },
        "retained objective",
    )
    plan = _normalize_plan(repo, row["objective"])
    if (
        plan["objective_id"] != objective_id
        or plan != row["objective"]
        or row["approval"] != _approval(plan)
    ):
        raise StationError("Retained objective authority drifted")
    if (
        row["state"] not in STATES
        or type(row["paused"]) is not bool
        or row["stop_reason"] not in {None, "owner", "expired"}
    ):
        raise StationError("Invalid retained objective status")
    approved_at = liaison._time(row["approved_at"])
    _validate_retained_renewal(row, plan, approved_at)
    if row["woken_at"] is not None:
        if plan["trigger"]["kind"] != "event":
            raise StationError("Unexpected event wake")
        liaison._time(row["woken_at"])
    attempts = row["attempts"]
    if not isinstance(attempts, list) or len(attempts) > len(plan["workers"]):
        raise StationError("Invalid retained dispatch reservations")
    for index, attempt in enumerate(attempts):
        _validate_retained_attempt(repo, row, plan, attempt, index, len(attempts) - 1)
    _validate_retained_stage(row, plan, attempts)


@contextmanager
def _lock(repo: Path, relative: str, *, create: bool, wait_seconds: float = 0):
    if os.name != "posix":
        raise StationError("Local Liaison station locking requires a POSIX host")
    path = liaison._safe(repo, repo / relative)
    marker = liaison._json(
        {"generated_by": OWNER, "repo_scope": str(repo), "lock": relative}
    )
    if create:
        path.parent.mkdir(parents=True, exist_ok=True)
        if not path.exists():
            try:
                liaison._create(repo, path, marker)
            except liaison.LiaisonError:
                if not path.exists():
                    raise
    try:
        descriptor = os.open(
            path,
            os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0),
        )
    except FileNotFoundError:
        yield None
        return
    try:
        info = os.fstat(descriptor)
        live = path.stat(follow_symlinks=False)
        if (
            not stat.S_ISREG(info.st_mode)
            or info.st_uid != os.getuid()
            or (info.st_dev, info.st_ino) != (live.st_dev, live.st_ino)
            or os.read(descriptor, len(marker) + 1) != marker
        ):
            raise StationError("Unknown station lock preserved")
        try:
            host._acquire_lock(descriptor, wait_seconds)
        except host.HostError:
            yield False
        else:
            yield True
    finally:
        os.close(descriptor)


def _commit(repo: Path, state: dict[str, Any], prior: bytes | None) -> None:
    path = liaison._safe(repo, repo / STATE_RELATIVE)
    raw = liaison._owned_bytes(state, OWNER)
    if len(raw) > MAX_STATE_BYTES:
        raise StationError("Station state exceeds its byte bound")
    if prior is None:
        liaison._create(repo, path, raw)
    else:
        if liaison._read(path, MAX_STATE_BYTES) != prior:
            raise StationError("Station state changed during update")
        liaison._replace(repo, path, raw)
    host._sync_directory(path.parent)
    if liaison._read(path, MAX_STATE_BYTES) != raw:
        raise StationError("Station state post-write verification failed")


def _event(
    state: dict[str, Any],
    row: dict[str, Any],
    event: str,
    now: datetime,
    request_id: str | None = None,
) -> None:
    state["revision"] += 1
    state["events"].append(
        {
            "sequence": state["revision"],
            "at": liaison._stamp(now),
            "objective_id": row["objective"]["objective_id"],
            "event": event,
            "request_id": request_id,
        }
    )
    state["events"] = state["events"][-MAX_EVENTS:]


def _check_new(state: dict[str, Any], plan: dict[str, Any]) -> None:
    if plan["objective_id"] in state["objectives"]:
        raise StationError("Objective ID already has a durable approval")
    if len(state["objectives"]) >= MAX_OBJECTIVES:
        raise StationError(
            "Station objective capacity reached; retain approval receipts"
        )
    wanted = [worker["prepared"]["envelope"] for worker in plan["workers"]]
    for row in state["objectives"].values():
        for index, worker in enumerate(row["objective"]["workers"]):
            used = worker["prepared"]["envelope"]
            task_bound = index < len(row["attempts"]) or _lease_is_open(row)
            if any(
                env["request_id"] == used["request_id"]
                or (
                    task_bound
                    and (env["session_id"], env["task_id"])
                    == (used["session_id"], used["task_id"])
                )
                for env in wanted
            ):
                raise StationError(
                    "Worker request or board task already belongs to an objective"
                )


def _existing_approval(
    state: dict[str, Any], objective_id: str, approval: dict[str, str]
) -> bool:
    row = state["objectives"].get(objective_id)
    if row is None:
        return False
    if row["approval"] != approval:
        raise StationError("Objective ID already has a different durable approval")
    return True


def preview(repo_scope: str | Path, objective: dict[str, Any]) -> dict[str, Any]:
    """Produce a digest of the exact authority; does not arm or start any task."""
    repo = liaison._repo(repo_scope)
    plan = _normalize_plan(repo, objective)
    _check_new(_load(repo)[0], plan)
    tasks = _check_live_plan(repo, plan, liaison._now())
    return {
        **_approval(plan),
        "repo_scope": str(repo),
        **{key: plan[key] for key in PLAN_FIELDS - {"workers", "repo_scope"}},
        REVIEW_OPTION: plan.get(REVIEW_OPTION, False),
        "interactive_approvals": any(
            _provider(worker) == "codex" for worker in plan["workers"]
        ),
        "target": STATE_RELATIVE,
        "action": "arm",
        "sandbox": "read-only",
        "automatic_retry": False,
        "board_result_accepted": False,
        "workers": [
            {
                **_worker_summary(worker),
                "allowed_paths": worker["prepared"]["envelope"]["allowed_paths"],
                "host_preview_id": worker["acknowledge_preview_id"],
                "task": tasks[index],
            }
            for index, worker in enumerate(plan["workers"])
        ],
    }


def arm(
    repo_scope: str | Path, objective: dict[str, Any], acknowledge_preview_id: str
) -> dict[str, Any]:
    """Persist exact owner-approved authority; only a separate worker dispatches."""
    repo = liaison._repo(repo_scope)
    plan = _normalize_plan(repo, objective)
    approval = _approval(plan)
    if acknowledge_preview_id != approval["preview_id"]:
        raise StationError("Exact station preview acknowledgement required")
    objective_id = plan["objective_id"]
    current, _ = _load(repo)
    if _existing_approval(current, objective_id, approval):
        return inspect(repo, objective_id)
    _check_live_plan(repo, plan, liaison._now())
    with _lock(repo, STATE_LOCK, create=True, wait_seconds=2) as held:
        if not held:
            raise StationError("Station state is busy")
        state, raw = _load(repo)
        if not _existing_approval(state, objective_id, approval):
            _check_new(state, plan)
            now = liaison._now()
            if liaison._time(plan["expires_at"]) <= now:
                raise StationError("Objective expired before arming")
            row = {
                "objective": plan,
                "approval": approval,
                "approved_at": liaison._stamp(now),
                "state": "armed",
                "paused": False,
                "woken_at": None,
                "attempts": [],
                "stop_reason": None,
            }
            state["objectives"][objective_id] = row
            _event(state, row, "armed", now)
            _commit(repo, state, raw)
    return inspect(repo, objective_id)


def _worker_summary(worker: dict[str, Any]) -> dict[str, Any]:
    packet = worker["prepared"]
    env = packet["envelope"]
    provider = _provider(worker)
    summary = {
        key: env[key]
        for key in (
            "request_id",
            "session_id",
            "task_id",
            "initiator",
            "lead",
            "model",
            "effort",
            "timeout_seconds",
            "output_max_bytes",
        )
    }
    summary["execution_provider"] = provider
    summary["request_sha256"] = _digest(env)
    if _CIRCUIT_TEST_PATHS in worker:
        summary[_CIRCUIT_TEST_PATHS] = list(worker[_CIRCUIT_TEST_PATHS])
    if provider == "codex":
        summary.update(
            {key: env[key] for key in ("codex_executable", "codex_executable_sha256")}
        )
    else:
        summary.update(
            executable=env["executable"],
            artifacts=env["artifacts"],
            provider_network=packet["preview"]["provider_network"],
            tool_execution=packet["preview"]["tool_execution"],
        )
    return summary


def _actions(row: dict[str, Any], now: datetime) -> list[str]:
    state = row["state"]
    actions = []
    if _lease_is_open(row):
        actions.append("stop")
        if now < _deadline(row):
            actions.append("renew")
            if _awaits_step_review(row):
                actions.append("review")
            else:
                actions.append("resume" if row["paused"] else "pause")
            if (
                state == "armed"
                and row["objective"]["trigger"]["kind"] == "event"
                and row["woken_at"] is None
            ):
                actions.append("wake")
    if state in {"needs-reconciliation", "stop-unconfirmed"}:
        actions.append("reconcile")
    return actions


def _pending_attempt(row: dict[str, Any]) -> dict[str, Any] | None:
    attempts = row["attempts"]
    if attempts and attempts[-1]["state"] in ACTIVE:
        return attempts[-1]
    return None


def inspect(repo_scope: str | Path, objective_id: str | None = None) -> dict[str, Any]:
    """Return bounded public state and lifecycle events, with no brief or answer."""
    repo = liaison._repo(repo_scope)
    if objective_id is not None:
        liaison._id(objective_id, "objective_id")
    if os.name == "posix":
        with _lock(repo, STATE_LOCK, create=False, wait_seconds=2) as held:
            if held is False:
                raise StationError("Station state is busy")
            state, _ = _load(repo)
        with _lock(repo, WORKER_LOCK, create=False) as free:
            worker_active = free is False
    else:
        state, _ = _load(repo)
        worker_active = False
    rows = state["objectives"]
    if objective_id is not None:
        if objective_id not in rows:
            raise StationError("Station objective is absent")
        rows = {objective_id: rows[objective_id]}
    now = liaison._now()
    providers = {
        _provider(worker)
        for row in rows.values()
        for worker in row["objective"]["workers"][: len(row["attempts"])]
    }
    records = {}
    journal_status = {}
    for provider in sorted(providers):
        try:
            observed = ADAPTERS[provider].inspect(repo)["records"]
        except (liaison.LiaisonError, OSError):
            journal_status[provider] = "unavailable"
        else:
            journal_status[provider] = "available"
            records.update({(provider, row["request_id"]): row for row in observed})
    managed_pid = _managed_worker_pid(repo)
    return {
        "repo_scope": str(repo),
        "worker_active": worker_active,
        "worker_managed": managed_pid is not None,
        "worker_pid": managed_pid,
        "revision": state["revision"],
        "objectives": [
            _public_row(repo, row, records, journal_status, now, worker_active)
            for row in rows.values()
        ],
        "provider_journals": journal_status,
        "events": [
            event
            for event in state["events"]
            if objective_id in {None, event["objective_id"]}
        ],
        "events_omitted": state["revision"] - len(state["events"]),
    }


def _add_worker_review_evidence(row, summary, worker, record):
    if summary["review_eligible_at_completion"]:
        summary["circuit_readiness"] = _circuit_readiness(worker, record)
    if _is_rejected_candidate(row, summary, worker, record):
        summary["candidate_recovery_receipts"] = sorted(
            record["file_recovery_receipts"]
        )


def _public_row(
    repo: Path,
    row: dict[str, Any],
    records: dict[tuple[str, str], dict[str, Any]],
    journal_status: dict[str, str],
    now: datetime,
    worker_active: bool,
) -> dict[str, Any]:
    plan = row["objective"]
    state = row["state"]
    workers = []
    for index, worker in enumerate(plan["workers"]):
        summary = _worker_summary(worker)
        provider = summary["execution_provider"]
        record = records.get((provider, summary["request_id"]))
        matched = _matches(worker, record)
        if index < len(row["attempts"]):
            summary.update(row["attempts"][index])
            summary["host_journal_status"] = journal_status[provider]
            if journal_status[provider] == "available" and not matched:
                summary["host_journal_status"] = (
                    "binding-mismatch" if record else "missing"
                )
        else:
            summary.update(
                state="pending", host_state=None, result_code=None, reserved_at=None
            )
        if index < len(row["attempts"]) and matched:
            summary["host_state"] = record["state"]
            recorded_hash = (record["result"] or {}).get("answer_sha256")
            if summary.get("result_sha256", recorded_hash) != recorded_hash:
                summary["host_journal_status"] = "result-mismatch"
            else:
                summary["result_sha256"] = recorded_hash
            summary["review_eligible_at_completion"] = (
                summary["state"] == "completed"
                and _reviewable(record)
                and (summary["host_journal_status"] != "result-mismatch")
            )
            summary["approval_pending"] = record["state"] == "awaiting-approval"
            _add_worker_review_evidence(row, summary, worker, record)
            if worker_active:
                approval = _live_approval(row, worker, record, now)
                if approval is not None:
                    summary["approval"] = approval
            if "remote_cancellation_confirmed" in record:
                summary["remote_cancellation_confirmed"] = record[
                    "remote_cancellation_confirmed"
                ]
            metadata = record.get("model_metadata")
            if (
                isinstance(metadata, dict)
                and metadata.get("configuration_echo_verified") is True
            ):
                summary["model_configuration"] = {
                    "model": host._token(
                        metadata.get("configured_model"), "configured model"
                    ),
                    "effort": host._token(
                        metadata.get("configured_effort"), "configured effort", 32
                    ),
                    "provider": host._token(
                        metadata.get("provider"), "configured provider"
                    ),
                    "execution_model_verified": False,
                }
        summary["review_pending"] = (
            _awaits_step_review(row)
            and index == len(row["attempts"]) - 1
            and now < _deadline(row)
        )
        workers.append(summary)
    return {
        **{key: plan[key] for key in PLAN_FIELDS - {"workers", "repo_scope"}},
        REVIEW_OPTION: plan.get(REVIEW_OPTION, False),
        "approved_expires_at": plan["expires_at"],
        "expires_at": liaison._stamp(_deadline(row)),
        **{
            key: row[key]
            for key in ("approved_at", "woken_at", "stop_reason", "paused")
        },
        "state": "paused" if row["paused"] and state in {"armed", "working"} else state,
        "execution_state": state,
        "preview_id": row["approval"]["preview_id"],
        "plan_sha256": row["approval"]["plan_sha256"],
        **(
            {"renewal_receipt": _renewal_readback(repo, row)}
            if "renewal_receipt" in row
            else {}
        ),
        "workers": workers,
        "available_actions": _actions(row, now),
    }


def _circuit_readiness(worker, record):
    if _provider(worker) != "codex":
        return "provider_has_no_managed_edit_proof"
    if not worker.get(_CIRCUIT_TEST_PATHS):
        return "focused_tests_unselected"
    if not record.get("approved_file_hashes") or not record.get(
        "file_recovery_receipts"
    ):
        return "managed_edit_proof_missing"
    return "ready_for_exact_binding_check"


def _stop(row: dict[str, Any], reason: str) -> None:
    row["stop_reason"] = reason
    if _pending_attempt(row):
        row["state"] = "stopping"
    else:
        row["state"] = "expired" if reason == "expired" else "stopped"


def control(repo_scope: str | Path, objective_id: str, action: str) -> dict[str, Any]:
    """Persist an explicit wake, pause, resume, stop, or recovery request."""
    repo = liaison._repo(repo_scope)
    liaison._id(objective_id, "objective_id")
    if not isinstance(action, str) or action not in CONTROLS:
        raise StationError("Unknown station control")
    with _lock(repo, STATE_LOCK, create=False, wait_seconds=2) as held:
        if held is None:
            raise StationError("Station objective is absent")
        if not held:
            raise StationError("Station state is busy")
        state, raw = _load(repo)
        row = state["objectives"].get(objective_id)
        if row is None:
            raise StationError("Station objective is absent")
        now = liaison._now()
        if action not in _actions(row, now):
            raise StationError("Station control is unavailable in this objective state")
        if action == "wake":
            row["woken_at"] = liaison._stamp(now)
        elif action in {"pause", "resume"}:
            row["paused"] = action == "pause"
        elif action == "stop":
            _stop(row, "owner")
        else:
            row["state"] = "stopping" if row["stop_reason"] else "reconciling"
        _event(state, row, action, now)
        _commit(repo, state, raw)
    return inspect(repo, objective_id)


def _renewal_previews(
    repo: Path, row: dict[str, Any], now: datetime, lease_seconds: int
) -> tuple[datetime, list[dict[str, Any]]]:
    board, raw = liaison._state(repo)
    requested = now + timedelta(seconds=lease_seconds)
    deadline = requested
    previews = []
    for index, worker in enumerate(row["objective"]["workers"]):
        if (
            index < len(row["attempts"])
            and row["attempts"][index]["state"] == "completed"
            and not (_awaits_step_review(row) and index == len(row["attempts"]) - 1)
        ):
            continue
        env = worker["prepared"]["envelope"]
        session = liaison._session_live(board, env["session_id"], now)
        task = liaison._task(board, env)
        claim = task["claim"]
        if (
            not claim
            or task["status"] != "claimed"
            or liaison._time(claim["expires_at"]) <= now
            or host._claim_fingerprint(claim) != env["claim_fingerprint"]
        ):
            raise StationError(
                "Renewal requires the original live board claim generation"
            )
        claim_deadline = min(requested, liaison._time(session["expires_at"]))
        deadline = min(deadline, claim_deadline)
        if claim_deadline <= liaison._time(claim["expires_at"]):
            continue
        request = liaison._request(
            repo,
            {
                "operation": "renew_claim",
                "actor": claim["actor"],
                "client": claim["client"],
                "session_id": env["session_id"],
                "task_id": env["task_id"],
                "lease_seconds": lease_seconds,
                "content_attestation": liaison.CONTENT_ATTESTATION,
            },
        )
        # Build the complete chain before any write. Each apply refuses a board
        # revision change, including a concurrent claim release or replacement.
        after, observed = liaison._transition(repo, board, request, now)
        previews.append(
            liaison._preview(
                repo, board, raw, request, now, after=after, observed=observed
            )
        )
        board, raw = after, liaison._owned_bytes(after)
    return deadline, previews


def _renewal_id(receipt: dict[str, Any]) -> str:
    return "station-renewal-" + _digest(receipt)[:32]


def _renewal_path(repo: Path, receipt_id: str) -> Path:
    return liaison._safe(repo, repo / RENEWAL_DIR / f"{receipt_id}.json")


def _record_renewal(
    repo: Path,
    state: dict[str, Any],
    row: dict[str, Any],
    prior: bytes | None,
    requested_at: datetime,
    deadline: datetime,
    previews: list[dict[str, Any]],
) -> tuple[str, bytes]:
    receipt = {
        "generated_by": OWNER,
        "repo_scope": str(repo),
        "objective_id": row["objective"]["objective_id"],
        "station_revision": state["revision"],
        "requested_at": liaison._stamp(requested_at),
        "previous_expires_at": liaison._stamp(_deadline(row)),
        "target_expires_at": liaison._stamp(max(deadline, _deadline(row))),
        "claims": [
            {
                "task_id": preview["request"]["task_id"],
                "board_receipt_id": preview["receipt_id"],
                "preview_id": preview["preview_id"],
                "pre_hash": preview["expected_pre_hash"],
                "post_hash": preview["post_hash"],
            }
            for preview in previews
        ],
    }
    receipt_id = _renewal_id(receipt)
    path = _renewal_path(repo, receipt_id)
    path.parent.mkdir(mode=0o700, exist_ok=True)
    if len(list(path.parent.glob("station-renewal-*.json"))) >= MAX_RENEWAL_RECEIPTS:
        raise StationError("Station renewal receipt capacity reached")
    content = liaison._owned_bytes(receipt, OWNER)
    liaison._create(repo, path, content)
    host._sync_directory(path.parent)
    if liaison._read(path, MAX_RENEWAL_RECEIPT_BYTES) != content:
        raise StationError("Station renewal receipt verification failed")
    row["renewal_receipt"] = {"receipt_id": receipt_id, "completed": False}
    _event(state, row, "renewal-started", requested_at, receipt_id)
    _commit(repo, state, prior)
    return receipt_id, liaison._owned_bytes(state, OWNER)


def _renewal_readback(repo: Path, row: dict[str, Any]) -> dict[str, Any]:
    ref = row["renewal_receipt"]
    receipt_id = ref["receipt_id"]
    try:
        path = _renewal_path(repo, receipt_id)
        receipt = liaison._parse_json(liaison._read(path, MAX_RENEWAL_RECEIPT_BYTES))
        if (
            not isinstance(receipt, dict)
            or receipt_id != _renewal_id(receipt)
            or receipt.get("generated_by") != OWNER
            or receipt.get("repo_scope") != str(repo)
            or receipt.get("objective_id") != row["objective"]["objective_id"]
            or not isinstance(receipt.get("claims"), list)
            or len(receipt["claims"]) > MAX_WORKERS
        ):
            raise StationError("Station renewal receipt identity differs")
        claims = []
        for claim in receipt["claims"]:
            board_receipt_id = claim["board_receipt_id"]
            board_path, backup_path, _ = liaison._receipt_paths(repo, board_receipt_id)
            status = "not-applied"
            if board_path.exists():
                observed = liaison._receipt(repo, board_receipt_id)
                if (
                    observed["operation"] != "update"
                    or observed["preview_id"] != claim["preview_id"]
                    or observed["pre_hash"] != claim["pre_hash"]
                    or observed["post_hash"] != claim["post_hash"]
                    or observed["request"]["operation"] != "renew_claim"
                    or observed["request"]["task_id"] != claim["task_id"]
                ):
                    raise StationError("Board renewal receipt binding differs")
                status = observed["status"]
            elif backup_path.exists():
                status = "unverified"
            claims.append(
                {
                    "task_id": claim["task_id"],
                    "receipt_id": board_receipt_id,
                    "status": status,
                }
            )
    except (liaison.LiaisonError, OSError, KeyError, TypeError):
        return {"receipt_id": receipt_id, "status": "unverified"}
    if ref["completed"] and all(claim["status"] == "applied" for claim in claims):
        status = "completed"
    elif any(claim["status"] == "applied" for claim in claims):
        status = "partial"
    elif ref["completed"] or any(claim["status"] != "not-applied" for claim in claims):
        status = "unverified"
    else:
        status = "not-applied"
    return {
        "receipt_id": receipt_id,
        "status": status,
        "previous_expires_at": receipt["previous_expires_at"],
        "target_expires_at": receipt["target_expires_at"],
        "claims": claims,
    }


def renew(
    repo_scope: str | Path, objective_id: str, lease_seconds: int
) -> dict[str, Any]:
    """Extend the objective and its existing claims without granting a new claim."""
    repo = liaison._repo(repo_scope)
    liaison._id(objective_id, "objective_id")
    liaison._int(lease_seconds, MIN_LEASE_SECONDS, MAX_LEASE_SECONDS, "lease_seconds")
    with _lock(repo, STATE_LOCK, create=False, wait_seconds=2) as held:
        if not held:
            raise StationError("Station state is unavailable for renewal")
        state, raw = _load(repo)
        row = state["objectives"].get(objective_id)
        now = liaison._now()
        if not row or "renew" not in _actions(row, now):
            raise StationError("Station objective lease is unavailable for renewal")
        deadline, previews = _renewal_previews(repo, row, now, lease_seconds)
        previous_deadline = _deadline(row)
        if deadline <= previous_deadline and not previews:
            raise StationError(
                "Requested lease does not extend the objective or claims"
            )
        receipt_id, pending = _record_renewal(
            repo, state, row, raw, now, deadline, previews
        )
        try:
            for prepared in previews:
                apply_at = liaison._now()
                if apply_at >= previous_deadline:
                    raise StationError(
                        "Station objective expired before a board claim apply"
                    )
                liaison.apply_preview(
                    repo, prepared, prepared["preview_id"], now=apply_at
                )
            finished_at = liaison._now()
            if finished_at >= previous_deadline:
                raise StationError(
                    "Station objective expired before its renewal commit"
                )
            if deadline > previous_deadline:
                row["renewal"] = {
                    "expires_at": liaison._stamp(deadline),
                    "renewed_at": liaison._stamp(now),
                }
            row["renewal_receipt"]["completed"] = True
            _event(state, row, "lease-renewed", finished_at, receipt_id)
            _commit(repo, state, pending)
        except (liaison.LiaisonError, OSError) as exc:
            raise StationError(
                f"Station renewal incomplete ({receipt_id}). {exc}"
            ) from exc
    return inspect(repo, objective_id)


class _Work(NamedTuple):
    objective_id: str
    worker: dict[str, Any]
    action: str


def _eligible_at(row: dict[str, Any]) -> datetime | None:
    trigger = row["objective"]["trigger"]
    if trigger["kind"] == "time":
        return liaison._time(trigger["at"])
    if row["woken_at"] is not None:
        return liaison._time(row["woken_at"])
    return None


def _expire_or_due(
    state: dict, row: dict, now: datetime, request_id: str | None = None
) -> datetime | None:
    """Enforce expiry and return the deadline for a lease that remains open."""
    if not _lease_is_open(row):
        return None
    deadline = _deadline(row)
    if deadline <= now:
        _stop(row, "expired")
        _event(state, row, "expiry", now, request_id)
        return None
    return deadline


def _choose(
    state: dict[str, Any], now: datetime, active_providers: set[str] | None = None
) -> tuple[_Work | None, datetime | None]:
    # An unresolved reservation still owns its provider after the worker exits.
    # Only reconciliation or cancellation can remove that reservation.
    active_providers = active_providers or set()
    blocked_providers = set(active_providers)
    recoveries = []
    candidates = []
    deadlines = []
    for objective_id, row in state["objectives"].items():
        workers = row["objective"]["workers"]
        deadline = _expire_or_due(state, row, now)
        if deadline is not None:
            deadlines.append(deadline)
        stage = row["state"]
        if _pending_attempt(row):
            worker = workers[len(row["attempts"]) - 1]
            provider = _provider(worker)
            blocked_providers.add(provider)
            if (
                stage in {"working", "stopping", "reconciling"}
                and provider not in active_providers
            ):
                action = "cancel" if stage == "stopping" else "reconcile"
                recoveries.append(_Work(objective_id, worker, action))
        if stage == "armed" and not row["paused"]:
            eligible = _eligible_at(row)
            if eligible is not None:
                if eligible <= now:
                    provider = _provider(workers[len(row["attempts"])])
                    candidates.append((eligible, objective_id, provider, row))
                else:
                    deadlines.append(eligible)
    if recoveries:
        return recoveries[0], min(deadlines, default=None)
    available = [
        candidate for candidate in candidates if candidate[2] not in blocked_providers
    ]
    if not available:
        return None, min(deadlines, default=None)
    _, objective_id, _, row = min(available)
    worker = row["objective"]["workers"][len(row["attempts"])]
    request_id = worker["prepared"]["envelope"]["request_id"]
    row["state"] = "working"
    row["attempts"].append(
        {
            "request_id": request_id,
            "reserved_at": liaison._stamp(now),
            "state": "reserved",
            "host_state": None,
            "result_code": None,
        }
    )
    _event(state, row, "dispatch-reserved", now, request_id)
    return _Work(objective_id, worker, "start"), None


def _take(
    repo: Path, active_providers: set[str] | None = None
) -> tuple[_Work | None, datetime | None]:
    with _lock(repo, STATE_LOCK, create=False, wait_seconds=2) as held:
        if held is None:
            return None, None
        if not held:
            raise _StationBusy("Station state is busy")
        state, raw = _load(repo)
        revision = state["revision"]
        work, due = _choose(state, liaison._now(), active_providers)
        if state["revision"] != revision:
            _commit(repo, state, raw)
        return work, due


def _matches(worker: dict[str, Any], record: dict[str, Any] | None) -> bool:
    envelope = worker["prepared"]["envelope"]
    return (
        record is not None
        and record.get("request_id") == envelope["request_id"]
        and record.get("envelope_hash") == _digest(envelope)
        and record.get("task_binding_hash")
        == worker["prepared"]["preview"]["task_binding_hash"]
    )


def _host_record(repo: Path, worker: dict[str, Any]) -> dict[str, Any] | None:
    request_id = worker["prepared"]["envelope"]["request_id"]
    try:
        records = _worker_adapter(worker).inspect(repo, request_id)["records"]
    except host.HostError as exc:
        if str(exc) == "Host request is absent":
            return None
        raise
    if not records:
        return None
    if len(records) != 1:
        raise StationError("Host journal returned multiple records for one request")
    record = records[0]
    if not _matches(worker, record):
        raise StationError("Host journal envelope differs from station reservation")
    return record


def _exact_objective(repo_scope, objective_id, objective_sha256):
    repo = liaison._repo(repo_scope)
    if str(repo_scope) != str(repo):
        raise StationError("Station requires the exact repository scope")
    liaison._id(objective_id, "objective_id")
    _validate_hash(objective_sha256, "objective hash")
    with _lock(repo, STATE_LOCK, create=False, wait_seconds=2) as held:
        if not held:
            raise StationError("Station objective is absent or busy")
        state, _ = _load(repo)
    row = state["objectives"].get(objective_id)
    if row is None or row["approval"]["plan_sha256"] != objective_sha256:
        raise StationError("Station objective binding differs")
    return (
        repo,
        row,
        [event for event in state["events"] if event["objective_id"] == objective_id],
    )


def _dialogue_task(board, worker, env):
    task = board["tasks"].get(env["task_id"])
    if (
        not task
        or task["session_id"] != env["session_id"]
        or task["actor"] != env["initiator"]
    ):
        return None
    fingerprint = host._task_fingerprint(task)
    if _provider(worker) != "codex":
        # Reproduce the retained peer task identity without its live claim or
        # source reads, so completed details can still be read after expiry.
        session = board["sessions"][env["session_id"]]
        dependencies = {key: board["tasks"][key] for key in task["depends_on"]}
        fingerprint = _digest(
            {
                "session": {
                    **{
                        k: v
                        for k, v in session.items()
                        if k not in {"expires_at", "coordinator"}
                    },
                    "status": "active",
                },
                "task": fingerprint,
                "dependencies": dependencies,
                "dependency_evidence": {
                    key: board["evidence"][key]
                    for dependency in dependencies.values()
                    for result in dependency["results"]
                    for key in result["evidence_ids"]
                },
            }
        )
    return task if fingerprint == env["task_fingerprint"] else None


def _dialogue_message(role, actor, client, source, at, text, **details):
    if (
        not isinstance(text, str)
        or not text.strip()
        or host._sensitive(text)
        or any(ord(char) < 32 and char not in "\r\n\t" for char in text)
    ):
        return None
    return {
        "role": role,
        "actor": actor,
        "client": client,
        "source": source,
        "at": at,
        "text": text,
        **details,
    }


def _dialogue_board_messages(task, env, provider):
    acceptance = task["success_condition"]
    messages = [
        _dialogue_message(
            "Direction",
            task["actor"],
            task["client"],
            "liaison-board",
            task["created_at"],
            task["brief"],
            acceptance=None if host._sensitive(acceptance) else acceptance,
        )
    ]
    results = {
        result["result_hash"]: result
        for result in task["results"]
        if result["client"] == provider
        and (provider == "codex" or result["actor"] == env["lead"])
    }
    messages.extend(
        _dialogue_message(
            "Board report",
            result["actor"],
            result["client"],
            "liaison-board",
            result["reported_at"],
            result["summary"],
            result_sha256=result["result_hash"],
        )
        for result in results.values()
    )
    messages.extend(
        _dialogue_message(
            "Board review",
            review["actor"],
            review["client"],
            "liaison-board",
            review["reviewed_at"],
            review["review_note"],
            decision=review["decision"],
            result_sha256=review["result_hash"],
        )
        for review in task["reviews"]
        if review["result_hash"] in results
    )
    return messages


def _dialogue_attempt(repo, worker, attempt, events):
    messages = []
    if review := attempt.get("review"):
        audit = attempt.get("circuit_audit")
        messages.append(
            _dialogue_message(
                "Circuit decision" if audit else "Station review",
                None,
                None,
                "circuit-receipt" if audit else "station-journal",
                review["reviewed_at"],
                "Accepted" if review["decision"] == "accept" else "Needs work",
                result_sha256=review["result_sha256"],
            )
        )
    try:
        record = _host_record(repo, worker)
    except StationError:
        return "binding_mismatch", messages
    except (liaison.LiaisonError, OSError):
        return "journal_unavailable", messages
    if record is None:
        return "journal_missing", messages
    env = worker["prepared"]["envelope"]
    provider = _provider(worker)
    result = record["result"] or {}
    if attempt.get("result_sha256", result.get("answer_sha256")) != result.get(
        "answer_sha256"
    ):
        return "binding_mismatch", messages
    completion_event = next(
        (
            event["at"]
            for event in reversed(events)
            if (
                event["request_id"] == record["request_id"]
                and event["event"]
                in {
                    "armed",
                    "awaiting-review",
                    "stopped",
                    "expired",
                    "needs-reconciliation",
                    "failed",
                }
            )
        ),
        None,
    )
    answer = (
        _dialogue_message(
            "Worker answer",
            env["lead"],
            provider,
            "provider-journal",
            completion_event or record.get("updated_at"),
            result.get("answer"),
            result_sha256=result.get("answer_sha256"),
        )
        if record["state"] == "completed" and record["dispatch_reserved"]
        else None
    )
    if answer:
        messages.insert(0, answer)
    return (
        "answer_retained" if answer else record["state"].replace("-", "_")
    ), messages


def dialogue(repo_scope, objective_id, objective_sha256):
    """Read attributed, bounded local dialogue without opening any provider session."""
    repo, row, events = _exact_objective(repo_scope, objective_id, objective_sha256)
    try:
        board, _ = liaison._state(repo)
    except (liaison.LiaisonError, OSError):
        board = None
    contributions, messages = [], []
    for index, worker in enumerate(row["objective"]["workers"]):
        env = worker["prepared"]["envelope"]
        provider = _provider(worker)
        task = _dialogue_task(board, worker, env) if board is not None else None
        worker_messages = _dialogue_board_messages(task, env, provider) if task else []
        journal_state = "not_dispatched"
        if index < len(row["attempts"]):
            journal_state, journal_messages = _dialogue_attempt(
                repo, worker, row["attempts"][index], events
            )
            worker_messages.extend(journal_messages)
        identity = {key: env[key] for key in ("task_id", "request_id", "session_id")}
        contributions.append(
            {
                **identity,
                "provider": provider,
                "lead": env["lead"],
                "board_state": "bound"
                if task
                else "unavailable"
                if board is None
                else "unbound",
                "journal_state": journal_state,
            }
        )
        for message in worker_messages:
            if message is None:
                continue
            binding = dict(identity)
            if message["source"] == "liaison-board":
                binding.pop("request_id")
            messages.append({**binding, **message})
    messages.sort(
        key=lambda item: (
            liaison._time(item["at"]).timestamp() if item["at"] else math.inf
        )
    )
    return {
        "repo_scope": str(repo),
        "objective_id": objective_id,
        "objective_sha256": objective_sha256,
        "contributions": contributions,
        "messages": messages,
    }


def _is_rejected_candidate(row, attempt, worker, record):
    return (
        row["state"] == "needs-work"
        and row["attempts"][-1]["request_id"] == attempt["request_id"]
        and (attempt.get("review") or {}).get("decision") == "needs_work"
        and _provider(worker) == "codex"
        and _reviewable(record)
        and bool(record.get("approved_file_hashes"))
        and bool(record.get("file_recovery_receipts"))
    )


def _candidate_recovery(
    repo_scope, objective_id, objective_sha256, request_id, request_sha256, receipt_id
):
    repo, row, _ = _exact_objective(repo_scope, objective_id, objective_sha256)
    liaison._id(request_id, "request_id")
    _validate_hash(request_sha256, "request hash")
    if row["state"] != "needs-work" or row["attempts"][-1]["request_id"] != request_id:
        raise StationError(
            "Candidate recovery requires the exact rejected Station step"
        )
    attempt = row["attempts"][-1]
    worker = row["objective"]["workers"][len(row["attempts"]) - 1]
    if _provider(worker) != "codex":
        raise StationError("This provider has no journaled managed source changes")
    completion = _completion(repo, worker, objective_id, attempt)
    record = completion.record
    if (
        not _is_rejected_candidate(row, attempt, worker, record)
        or record["envelope_hash"] != request_sha256
        or not isinstance(receipt_id, str)
        or receipt_id not in record["file_recovery_receipts"]
    ):
        raise StationError(
            "Candidate recovery receipt differs from the rejected request"
        )
    identity = {
        "objective_id": objective_id,
        "objective_sha256": objective_sha256,
        "request_id": request_id,
        "request_sha256": request_sha256,
    }
    return repo, identity


def preview_candidate_reverse(
    repo_scope, objective_id, objective_sha256, request_id, request_sha256, receipt_id
):
    repo, identity = _candidate_recovery(
        repo_scope,
        objective_id,
        objective_sha256,
        request_id,
        request_sha256,
        receipt_id,
    )
    return {**host.preview_file_reverse(repo, receipt_id), **identity}


def reverse_candidate(
    repo_scope,
    objective_id,
    objective_sha256,
    request_id,
    request_sha256,
    receipt_id,
    acknowledge_preview_id,
):
    repo, identity = _candidate_recovery(
        repo_scope,
        objective_id,
        objective_sha256,
        request_id,
        request_sha256,
        receipt_id,
    )
    result = host.reverse_files(repo, receipt_id, acknowledge_preview_id)
    restored = host.preview_file_reverse(repo, receipt_id)
    if (
        not restored["already_restored"]
        or restored["receipt_sha256"] != result["receipt_sha256"]
    ):
        raise StationError("Candidate preimage verification failed after reversal")
    journal = _verified_reversal_journal(
        repo, result, restored["files"], acknowledge_preview_id
    )
    return {**result, **identity, **journal, "preimages_verified": True}


def _verified_reversal_journal(repo, result, files, preview_id):
    relative = result.get("reversal_receipt")
    if relative is None and result["already_restored"]:
        return {}
    receipt_id = result["receipt_id"]
    expected = (
        Path(host.APPROVAL_RECOVERY_RELATIVE)
        / f"{receipt_id}.reverse-{preview_id}.json"
    )
    if relative != str(expected):
        raise StationError("Candidate reversal journal path differs")
    path = _checked_reversal_journal_path(repo, expected)
    raw = liaison._read(path, 2 * 1024 * 1024)
    journal = liaison._parse_json(raw)
    expected_fields = {
        "generated_by": host.OWNER,
        "schema_version": 1,
        "repo_scope": str(repo),
        "receipt_id": receipt_id,
        "receipt_sha256": result["receipt_sha256"],
        "preview_id": preview_id,
        "status": "applied",
        "error": None,
    }
    if not isinstance(journal, dict) or any(
        journal.get(key) != expected for key, expected in expected_fields.items()
    ):
        raise StationError("Candidate reversal journal identity differs")
    entries = journal.get("files")
    if not isinstance(entries, dict) or set(entries) != {
        file["path"] for file in files
    }:
        raise StationError("Candidate reversal journal file scope differs")
    before = {file["path"]: file["current"]["sha256"] for file in result["files"]}
    for file in files:
        entry = entries[file["path"]]
        if (
            not isinstance(entry, dict)
            or entry.get("status") != "verified"
            or entry.get("restore_sha256") != file["restore_sha256"]
        ):
            raise StationError("Candidate reversal journal preimage differs")
        try:
            displaced = base64.b64decode(entry["before_bytes_b64"], validate=True)
        except (KeyError, TypeError, ValueError) as exc:
            raise StationError(
                "Candidate reversal journal has invalid displaced bytes"
            ) from exc
        if liaison._sha(displaced) != entry.get("before_sha256") or (
            not result["already_restored"]
            and entry["before_sha256"] != before[file["path"]]
        ):
            raise StationError("Candidate reversal journal displaced bytes differ")
    return {"reversal_receipt_sha256": liaison._sha(raw)}


def _checked_reversal_journal_path(repo, expected):
    if os.name != "posix":
        raise StationError("Candidate reversal journals require POSIX ownership checks")
    path = liaison._safe(repo, repo / expected)
    info = path.stat(follow_symlinks=False)
    if (
        info.st_uid != os.geteuid()
        or info.st_nlink != 1
        or info.st_mode & (stat.S_IWGRP | stat.S_IWOTH)
    ):
        raise StationError("Candidate reversal journal ownership differs")
    return path


def _live_approval(
    row: dict[str, Any],
    worker: dict[str, Any],
    record: dict[str, Any] | None,
    now: datetime,
) -> dict[str, Any] | None:
    if (
        row["state"] != "working"
        or now >= _deadline(row)
        or _provider(worker) != "codex"
        or record is None
        or record["state"] != "awaiting-approval"
        or record["owned_process_pid"] is None
        or not record["dispatch_reserved"]
    ):
        return None
    approval = record["approval"]
    if (
        not isinstance(approval, dict)
        or approval.get("handled") is not False
        or approval.get("decision") is not None
        or approval.get("method") not in (host.COMMAND_APPROVAL, host.FILE_APPROVAL)
        or not isinstance(approval.get("request_sha256"), str)
        or not liaison.HASH.fullmatch(approval["request_sha256"])
        or not isinstance(approval.get("details"), dict)
        or approval.get("allowed_decisions") not in (["decline"], ["accept", "decline"])
        or not approval.get("expires_at")
    ):
        return None
    expires = liaison._time(approval["expires_at"])
    if (
        expires <= now
        or len(liaison._json(approval["details"])) > host.MAX_APPROVAL_DETAIL_BYTES
        or not host._safe_approval_details(approval["details"])
    ):
        return None
    return {
        "request_id": record["request_id"],
        **{
            key: approval[key]
            for key in ("request_sha256", "method", "details", "allowed_decisions")
        },
        "validation": approval.get("validation"),
        "expires_at": liaison._stamp(min(_deadline(row), expires)),
    }


def approve(
    repo_scope: str | Path,
    objective_id: str,
    request_id: str,
    request_sha256: str,
    decision: str,
) -> dict[str, Any]:
    """Send one owner decision through the exact reserved Codex transport."""
    repo = liaison._repo(repo_scope)
    liaison._id(objective_id, "objective_id")
    liaison._id(request_id, "request_id")
    _validate_hash(request_sha256, "approval request hash")
    if not isinstance(decision, str) or decision not in host.APPROVAL_DECISIONS:
        raise StationError("Unsupported approval decision")
    with _lock(repo, STATE_LOCK, create=False, wait_seconds=2) as held:
        if not held:
            raise StationError("Station state is unavailable for approval")
        with _lock(repo, WORKER_LOCK, create=False) as free:
            if free is not False:
                raise StationError("Station worker is unavailable for approval")
        state, _ = _load(repo)
        row = state["objectives"].get(objective_id)
        attempt = _pending_attempt(row) if row else None
        if row is None or not attempt or attempt["request_id"] != request_id:
            raise StationError("Approval request does not match this objective")
        worker = row["objective"]["workers"][len(row["attempts"]) - 1]
        if _provider(worker) != "codex":
            raise StationError("Interactive approval requires a Codex request")
        approval = _live_approval(
            row, worker, _host_record(repo, worker), liaison._now()
        )
        if (
            not approval
            or approval["request_sha256"] != request_sha256
            or decision not in approval["allowed_decisions"]
        ):
            raise StationError(
                "Live approval is unavailable or differs from the owner decision"
            )
        adapter.respond_approval(repo, request_id, request_sha256, decision)
    return inspect(repo, objective_id)


def _reviewable(record: dict[str, Any] | None) -> bool:
    return bool(
        record
        and record["state"] == "completed"
        and record["owned_process_pid"] is None
        and (record["result"] or {}).get("board_reporting_eligible") is True
    )


class _Completion(NamedTuple):
    repo: Path
    worker: dict[str, Any]
    record: dict[str, Any]
    identity: dict[str, str]


def _completion(
    repo: Path, worker: dict[str, Any], objective_id: str, attempt: dict[str, Any]
) -> _Completion:
    record = _host_record(repo, worker)
    if record is None or not _reviewable(record):
        raise StationError("Station result is unavailable for caller review")
    result_hash = record["result"]["answer_sha256"]
    if attempt.get("result_sha256", result_hash) != result_hash:
        raise StationError("Station result drifted after worker completion")
    return _Completion(
        repo,
        worker,
        record,
        {
            "repo_scope": str(repo),
            "objective_id": objective_id,
            "request_id": record["request_id"],
            "execution_provider": _provider(worker),
        },
    )


def _completed_result(
    repo_scope: str | Path, objective_id: str, request_id: str
) -> _Completion:
    repo = liaison._repo(repo_scope)
    liaison._id(objective_id, "objective_id")
    liaison._id(request_id, "request_id")
    with _lock(repo, STATE_LOCK, create=False, wait_seconds=2) as held:
        if not held:
            raise StationError("Station state is unavailable for review")
        state, _ = _load(repo)
    row = state["objectives"].get(objective_id)
    if row:
        for worker, attempt in zip(row["objective"]["workers"], row["attempts"]):
            if attempt["request_id"] == request_id and attempt["state"] == "completed":
                return _completion(repo, worker, objective_id, attempt)
    raise StationError("Station result is unavailable for caller review")


def _live_review(completion: _Completion) -> dict[str, Any]:
    identity = completion.identity
    request_id = identity["request_id"]
    result = _worker_adapter(completion.worker).result_for_review(
        completion.repo, request_id
    )
    envelope = completion.worker["prepared"]["envelope"]
    expected = {
        **identity,
        "session_id": envelope["session_id"],
        "task_id": envelope["task_id"],
        "envelope_hash": completion.record["envelope_hash"],
    }
    if result.get("request_id") != request_id or any(
        result.get(key, value) != value for key, value in expected.items()
    ):
        raise StationError("Station result response identity differs")
    return {**result, **expected, "allowed_paths": list(envelope["allowed_paths"])}


def result_for_review(
    repo_scope: str | Path, objective_id: str, request_id: str
) -> dict[str, Any]:
    """Require the live board authority needed to report this result."""
    return _live_review(_completed_result(repo_scope, objective_id, request_id))


def _managed_receipts(completion):
    record = completion.record
    receipts = {}
    for receipt_id, expected in record.get("file_recovery_receipts", {}).items():
        _, receipt, raw = host._file_recovery(completion.repo, receipt_id)
        if (
            liaison._sha(raw) != expected
            or receipt["request_id"] != record["request_id"]
        ):
            raise StationError("Managed source recovery receipt binding drifted")
        receipts[receipt_id] = (expected, receipt["files"])
    return receipts


def _managed_preimage(path, before_sha, after_sha, receipts):
    cursor, used = after_sha, {}
    payload = None
    while not used or cursor != before_sha:
        options = [
            (receipt_id, digest, files[path])
            for receipt_id, (digest, files) in receipts.items()
            if receipt_id not in used
            and path in files
            and files[path]["after_sha256"] == cursor
        ]
        if len(options) != 1:
            raise StationError(
                f"Managed source recovery chain is missing or ambiguous for {path}"
            )
        receipt_id, digest, entry = options[0]
        used[receipt_id] = digest
        cursor = entry["sha256"]
        payload = base64.b64decode(entry["bytes_b64"], validate=True)
    if payload is None or liaison._sha(payload) != before_sha:
        raise StationError(f"Managed source preimage differs for {path}")
    return payload, used


def _circuit_inputs(completion):
    if _provider(completion.worker) != "codex":
        raise StationError(
            "This provider has no managed source proof for automatic review"
        )
    record = completion.record
    approved = record.get("approved_file_hashes", {})
    selected_tests = completion.worker.get(_CIRCUIT_TEST_PATHS, [])
    if not approved or not selected_tests or set(selected_tests).intersection(approved):
        raise StationError(
            "Circuit review requires managed edits and separate owner-selected tests"
        )
    task, _ = host._binding(
        completion.repo, record["envelope"], liaison._now(), approved
    )
    baseline = task["claim"]["pre_hashes"]
    receipts = _managed_receipts(completion)
    rows, preimages = [], {}
    for path, after in sorted(approved.items()):
        content, bindings = _managed_preimage(path, baseline[path], after, receipts)
        rows.append(
            {
                "path": path,
                "before_state": "present",
                "before_sha256": baseline[path],
                "candidate_sha256": after,
                "recovery_receipts": bindings,
            }
        )
        preimages[path] = content
    inputs = {
        "request_sha256": record["envelope_hash"],
        "candidate_files": rows,
        "test_files": {path: baseline[path] for path in selected_tests},
    }
    return {**inputs, "managed_inputs_sha256": _digest(inputs)}, preimages


def circuit_inputs_for_review(repo_scope, objective_id, request_id):
    """Resolve the exact managed Codex changes for the pending station result."""
    return _circuit_inputs(_completed_result(repo_scope, objective_id, request_id))


def _validate_retained_review(row, worker, attempt, reviewed):
    plan = row["objective"]
    liaison._keys(
        {key: value for key, value in reviewed.items() if key != "circuit"}
        if isinstance(reviewed, dict)
        else reviewed,
        {"decision", "result_sha256", "reviewed_at"},
        "step review",
    )
    if (
        not plan.get(REVIEW_OPTION)
        or attempt["state"] != "completed"
        or not isinstance(reviewed["decision"], str)
        or reviewed["decision"] not in REVIEW_DECISIONS
        or reviewed["result_sha256"] != attempt["result_sha256"]
    ):
        raise StationError("Invalid retained station review")
    _validate_hash(reviewed["result_sha256"], "result hash")
    if "circuit" in reviewed:
        _validate_circuit_review(reviewed["circuit"], row, worker, reviewed["decision"])
    liaison._time(reviewed["reviewed_at"])


def _validate_circuit_review(evidence, row, worker, decision):
    liaison._keys(evidence, _CIRCUIT_REVIEW_FIELDS, "circuit review receipt")
    for key in _CIRCUIT_REVIEW_FIELDS:
        _validate_hash(evidence[key], key)
    if decision != "accept" or (
        evidence["objective_sha256"] != row["approval"]["plan_sha256"]
        or evidence["request_sha256"] != _digest(worker["prepared"]["envelope"])
    ):
        raise StationError("Circuit receipt differs from the pending station review")


def _validate_retained_audit(repo, row, worker, attempt):
    audit = liaison._keys(
        attempt["circuit_audit"],
        _AUDIT_IDENTITIES | _AUDIT_RECEIPT_FIELDS,
        "retained circuit audit",
    )
    envelope = worker["prepared"]["envelope"]
    expected = {
        "repo_scope": str(repo),
        "objective_id": row["objective"]["objective_id"],
        "objective_sha256": row["approval"]["plan_sha256"],
        "task_id": envelope["task_id"],
        "request_id": attempt["request_id"],
        "request_sha256": _digest(envelope),
        "result_sha256": attempt.get("result_sha256"),
    }
    if (
        any(audit[key] != value for key, value in expected.items())
        or _provider(worker) != "codex"
        or not worker.get(_CIRCUIT_TEST_PATHS)
        or attempt["state"] != "completed"
        or len(liaison._json(audit)) > MAX_CIRCUIT_AUDIT_BYTES
    ):
        raise StationError("Retained circuit audit identity differs")
    for key in ("candidate_manifest_sha256", "report_sha256", "result_sha256"):
        _validate_hash(audit[key], key)
    receipt_path = audit["receipt_path"]
    if (
        not isinstance(receipt_path, str)
        or not re.fullmatch(r"[0-9a-f]{32}\.json", Path(receipt_path).name)
        or Path(receipt_path).parent != repo / ".codex/recovery/circuit_breaker_runs"
    ):
        raise StationError("Retained circuit audit receipt path differs")
    _validate_audit_gates(audit)
    decision = _AUDIT_DECISIONS[audit["status"]]
    if (
        decision is not None
        and (attempt.get("review") or {}).get("decision") != decision
    ):
        raise StationError("Retained circuit audit and review decision differ")


def _validate_audit_gates(audit):
    gates = audit["gates"]
    if not isinstance(gates, list) or len(gates) != len(_AUDIT_GATE_NAMES):
        raise StationError("Circuit audit must report four gates")
    for number, (gate, name) in enumerate(zip(gates, _AUDIT_GATE_NAMES), 1):
        liaison._keys(
            gate, {"gate", "name", "status", "findings"}, "circuit audit gate"
        )
        findings = gate["findings"]
        if (
            type(gate["gate"]) is not int
            or gate["gate"] != number
            or gate["name"] != name
            or not isinstance(gate["status"], str)
            or gate["status"] not in _AUDIT_GATE_STATES
            or not isinstance(findings, list)
            or len(findings) > 3
            or any(not isinstance(item, str) or len(item) > 320 for item in findings)
        ):
            raise StationError("Invalid circuit audit gate")
    statuses = {gate["status"] for gate in gates}
    expected = (
        "TRIPPED"
        if "fail" in statuses
        else "PASS"
        if statuses == {"pass"}
        else "UNKNOWN"
    )
    if audit["status"] != expected:
        raise StationError("Circuit audit status differs from its gate findings")


def _retained_accepted_result(completion, row, circuit_evidence):
    retained = completion.record["result"]
    if _live_review(completion)["result"] != retained:
        raise StationError("Retained result changed during station review")
    if circuit_evidence is not None:
        _validate_circuit_review(circuit_evidence, row, completion.worker, "accept")
        inputs, _ = _circuit_inputs(completion)
        if inputs["managed_inputs_sha256"] != circuit_evidence["managed_inputs_sha256"]:
            raise StationError("Managed edits, preimages, or approved tests drifted")


def review(
    repo_scope: str | Path,
    objective_id: str,
    request_id: str,
    result_sha256: str,
    decision: str,
    *,
    circuit_evidence: dict[str, str] | None = None,
) -> dict[str, Any]:
    """Bind continuation to the owner's review of this exact completed answer."""
    repo = liaison._repo(repo_scope)
    liaison._id(objective_id, "objective_id")
    liaison._id(request_id, "request_id")
    _validate_hash(result_sha256, "result hash")
    if not isinstance(decision, str) or decision not in REVIEW_DECISIONS:
        raise StationError("Unsupported station review decision")
    return _review_step(
        repo, objective_id, request_id, result_sha256, decision, circuit_evidence
    )


def _review_step(
    repo,
    objective_id,
    request_id,
    result_sha256,
    decision,
    circuit_evidence,
    *,
    audit=None,
):
    with _lock(repo, STATE_LOCK, create=False, wait_seconds=2) as held:
        if not held:
            raise StationError("Station state is unavailable for review")
        state, raw = _load(repo)
        row = state["objectives"].get(objective_id)
        now = liaison._now()
        if not row or "review" not in _actions(row, now):
            raise StationError("Station step review is unavailable")
        attempt = row["attempts"][-1]
        if attempt["request_id"] != request_id:
            raise StationError("Review does not match the pending station request")
        workers = row["objective"]["workers"]
        worker = workers[len(row["attempts"]) - 1]
        completion = _completion(repo, worker, objective_id, attempt)
        _verify_step_review(
            completion, row, result_sha256, decision, circuit_evidence, audit
        )
        now = _store_step_review(
            repo, completion, row, result_sha256, decision, circuit_evidence, audit
        )
        event = {
            "accept": "review-accepted",
            "needs_work": "review-needs-work",
            None: "review-audit-unknown",
        }[decision]
        _event(state, row, event, now, request_id)
        _commit(repo, state, raw)
        if decision is not None:
            _record_review_utility(repo, request_id, decision, now)
    return inspect(repo, objective_id)


def _verify_step_review(
    completion, row, result_sha256, decision, circuit_evidence, audit
):
    worker = completion.worker
    retained = completion.record["result"]
    if retained["answer_sha256"] != result_sha256:
        raise StationError("Station result hash differs from the owner decision")
    if (
        decision == "accept"
        and _provider(worker) == "codex"
        and worker.get(_CIRCUIT_TEST_PATHS)
        and circuit_evidence is None
    ):
        raise StationError("Run the objective's four-gate audit to approve this result")
    if decision == "accept" or audit is not None:
        _retained_accepted_result(completion, row, circuit_evidence)


def _store_step_review(
    repo, completion, row, result_sha256, decision, circuit_evidence, audit
):
    attempt, worker = row["attempts"][-1], completion.worker
    workers = row["objective"]["workers"]
    if decision == "accept":
        row["state"] = "completed" if len(row["attempts"]) == len(workers) else "armed"
    elif decision == "needs_work":
        row["state"] = "needs-work"
    now = liaison._now()
    if now >= _deadline(row):
        raise StationError("Station objective expired during review")
    if decision is not None:
        attempt["review"] = {
            "decision": decision,
            "result_sha256": result_sha256,
            "reviewed_at": liaison._stamp(now),
        }
        if decision == "accept" and circuit_evidence is not None:
            attempt["review"]["circuit"] = dict(circuit_evidence)
        _validate_retained_review(row, worker, attempt, attempt["review"])
    if audit is not None:
        attempt["circuit_audit"] = audit
        _validate_retained_audit(repo, row, worker, attempt)
    return now


def _audit_gate_findings(gate, candidate_validation):
    number = gate["gate"]
    if number == 1:
        return gate.get("errors", [])
    if number == 2:
        return [
            f"{row['path']}: {finding}"
            for row in gate.get("files", [])
            for finding in row["violations"] + row["limitations"]
        ]
    if number == 3:
        findings = [
            f"{row['path']}: {finding['shield']} / {finding['rule']} "
            f"({finding['introduced_count']} introduced)"
            for row in (candidate_validation or {}).get("candidate_files", [])
            for finding in row["findings"]
        ]
        return findings or [gate.get("reason")]
    runner = gate.get("runner")
    if runner and gate["status"] != "pass":
        return [gate.get("reason") or f"Focused test runner: {runner['status']}"]
    return [gate.get("reason")]


def _audit_summary(report, binding):
    gates = [
        {
            "gate": gate["gate"],
            "name": name,
            "status": gate["status"],
            "findings": [
                " ".join(finding.split())[:320]
                for finding in _audit_gate_findings(
                    gate, report["candidate_validation"]
                )
                if finding
            ][:3],
        }
        for gate, name in zip(report["gates"], _AUDIT_GATE_NAMES)
    ]
    summary = {
        **{key: binding[key] for key in _AUDIT_IDENTITIES},
        "candidate_manifest_sha256": report["candidate_manifest"]["manifest_sha256"],
        "report_sha256": report["report_sha256"],
        "receipt_path": report["receipt_path"],
        "status": report["status"],
        "gates": gates,
    }
    _validate_audit_gates(summary)
    return summary


def _verify_objective_audit(circuit, repo, report, binding):
    if report.get("receipt_error"):
        raise OSError("Circuit audit receipt could not be verified on disk")
    if circuit._load_review_receipt(repo, report["receipt_path"]) != report:
        raise StationError("Circuit audit receipt differs from the saved run")
    manifest = report["candidate_manifest"]
    proof = binding["managed_inputs"]
    if (
        report["task_binding"] != binding
        or manifest["task_binding"] != binding
        or not manifest["candidate_set_complete"]
        or not circuit._proof_covers_candidates(proof, manifest["candidate_files"])
        or manifest["test_files"] != proof["test_files"]
        or report["gates"][3].get("runner", {}).get("status")
        in {"source_drift", "candidate_drift", "invalid_manifest"}
    ):
        raise StationError(
            "The managed edits or tests drifted during the objective audit"
        )
    candidate_error = circuit._current_review_candidates(repo, manifest)
    if candidate_error:
        raise StationError(candidate_error)
    summary = _audit_summary(report, binding)
    if summary["status"] == "PASS":
        review_action = {
            **{key: summary[key] for key in circuit._REVIEW_FIELDS - {"decision"}},
            "decision": "accept",
        }
        verified = circuit._review_report_binding(
            repo, report, review_action, binding["objective_id"]
        )
        if isinstance(verified, str):
            raise StationError(verified)
    return summary


def audit_and_apply_objective(
    repo_scope: str | Path,
    objective_id: str,
    objective_sha256: str,
    request_id: str,
    result_sha256: str,
) -> dict[str, Any]:
    """Run and apply the four-gate audit authorized by an exact objective decision."""
    from scripts import run_liaison_circuit_breaker as circuit

    repo = liaison._repo(repo_scope)
    if str(repo_scope) != str(repo):
        raise StationError("Circuit audit requires the exact repository scope")
    liaison._id(objective_id, "objective_id")
    liaison._id(request_id, "request_id")
    _validate_hash(objective_sha256, "objective hash")
    _validate_hash(result_sha256, "result hash")
    binding, _ = _objective_audit_binding(circuit, repo, objective_id)
    if (
        binding["objective_sha256"],
        binding["request_id"],
        binding["result_sha256"],
    ) != (objective_sha256, request_id, result_sha256):
        raise StationError("Circuit audit does not match this exact objective result")
    if "managed_inputs" not in binding:
        raise StationError(
            binding.get(
                "managed_inputs_error", "Managed edit and test proof is unavailable"
            )
        )
    with _lock(repo, AUDIT_LOCK, create=True) as held:
        if not held:
            raise StationError("Another circuit audit is running in this repository")
        with _lock(repo, WORKER_LOCK, create=True) as worker_free:
            if not worker_free:
                with _lock(repo, AUDIT_WORKER_LOCK, create=False) as audit_worker_free:
                    if audit_worker_free is not False:
                        raise StationError(
                            "The running Station worker needs the updated audit support"
                        )
            return _run_objective_audit(circuit, repo, objective_id, binding)


def _objective_audit_binding(circuit, repo, objective_id):
    try:
        return circuit._station_binding(repo, objective_id)
    except ValueError as exc:
        raise StationError(str(exc)) from exc


def _run_objective_audit(circuit, repo, objective_id, binding):
    try:
        report = circuit.evaluate_circuit(
            repo, objective_id=objective_id, expected_binding=binding
        )
        summary = _verify_objective_audit(circuit, repo, report, binding)
    except ValueError as exc:
        raise StationError(str(exc)) from exc
    evidence = {
        **{
            key: summary[key]
            for key in _CIRCUIT_REVIEW_FIELDS - {"managed_inputs_sha256"}
        },
        "managed_inputs_sha256": binding["managed_inputs"]["managed_inputs_sha256"],
    }
    decision = _AUDIT_DECISIONS[summary["status"]]
    request_id = binding["request_id"]
    view = _review_step(
        repo,
        objective_id,
        request_id,
        binding["result_sha256"],
        decision,
        evidence,
        audit=summary,
    )
    objective = view["objectives"][0]
    worker = next(
        item for item in objective["workers"] if item["request_id"] == request_id
    )
    if worker.get("circuit_audit") != summary or (
        decision is not None
        and (worker.get("review") or {}).get("decision") != decision
    ):
        raise StationError("Station audit decision failed readback")
    return {
        **summary,
        "station_decision_applied": decision is not None,
        "decision": decision,
        "new_state": objective["state"],
    }


_REVIEW_SOURCE_REFUSALS = frozenset(
    {"Symlink path refused", "Declared ownership is limited to regular files"}
)
# Only expected live authority refusals can make a verified answer historical.
_REVIEW_AUTHORITY_REFUSALS = _REVIEW_SOURCE_REFUSALS | frozenset(
    {
        "Session is inactive, closed, or expired; history preserved",
        "Task is absent or belongs to another session",
        "Live task claim required; expiry does not prove a host stopped",
        "Task origin or Codex claim differs from envelope",
        "Task dependencies require caller acceptance",
        "Task brief or acceptance condition drifted",
        "Task or claim generation drifted",
        "Allowed read scope exceeds claimed paths",
        "Claimed source is absent or drifted",
    }
)
_ANTIGRAVITY_BINDING_REFUSAL = "Antigravity result binding drifted before caller review"


def _historical_review_refusal(
    completion: _Completion, exc: liaison.LiaisonError
) -> bool:
    reason = str(exc)
    adapter_binding_drift = (
        reason == _ANTIGRAVITY_BINDING_REFUSAL
        and isinstance(exc, antigravity.TransportError)
    ) or (
        reason == "Peer result binding drifted before caller review"
        and isinstance(exc, peerworkstation.TransportError)
    )
    if adapter_binding_drift or reason in _REVIEW_SOURCE_REFUSALS:
        liaison._safe(completion.repo, completion.repo / liaison.STATE_RELATIVE)
    if adapter_binding_drift:
        # These adapters combine binding drift and board read failures.
        try:
            liaison._state(completion.repo)
        except liaison.LiaisonError as board_error:
            if str(board_error) not in _REVIEW_SOURCE_REFUSALS:
                raise
        return True
    return reason in _REVIEW_AUTHORITY_REFUSALS


def saved_result(
    repo_scope: str | Path, objective_id: str, request_id: str
) -> dict[str, Any]:
    """Read a completed answer independently of its current reporting authority."""
    completion = _completed_result(repo_scope, objective_id, request_id)
    record = completion.record
    envelope = completion.worker["prepared"]["envelope"]
    retained = record["result"]
    host._validate_result(retained, envelope["output_max_bytes"])
    answer = retained["answer"]
    if (
        record["dispatch_reserved"] is not True
        or not isinstance(answer, str)
        or not answer.strip()
        or any(ord(char) < 32 and char not in "\r\n\t" for char in answer)
    ):
        raise StationError("Station has no safe retained answer for this request")

    eligible = True
    try:
        live = _live_review(completion)
    except liaison.LiaisonError as exc:
        if not _historical_review_refusal(completion, exc):
            raise
        # An unsafe source path and an unsafe journal path can raise the same
        # refusal. Re-read the exact completion before serving historical bytes.
        if _host_record(completion.repo, completion.worker) != record:
            raise StationError(
                "Retained result changed during live review check"
            ) from exc
        eligible = False
    else:
        if live["result"] != retained:
            raise StationError("Retained result changed during live review check")

    return {
        **completion.identity,
        "session_id": envelope["session_id"],
        "task_id": envelope["task_id"],
        "envelope_hash": record["envelope_hash"],
        "review_state": "current" if eligible else "historical",
        "result": {**retained, "board_reporting_eligible": eligible},
    }


@contextmanager
def _dispatch_guard(repo: Path, work: _Work):
    """Order a station stop or deadline against the host's durable send commit."""
    request_id = work.worker["prepared"]["envelope"]["request_id"]
    with _lock(repo, STATE_LOCK, create=False, wait_seconds=2) as held:
        if not held:
            raise StationError("Station state is unavailable before host dispatch")
        state, raw = _load(repo)
        row = state["objectives"][work.objective_id]
        attempt = _pending_attempt(row)
        index = len(row["attempts"]) - 1
        if (
            not attempt
            or attempt["state"] != "reserved"
            or attempt["request_id"] != request_id
            or row["objective"]["workers"][index] != work.worker
        ):
            raise StationError("Station dispatch reservation differs")
        now = liaison._now()
        if row["state"] == "working" and _deadline(row) <= now:
            _stop(row, "expired")
            _event(state, row, "expiry", now, request_id)
            _commit(repo, state, raw)
        if row["state"] == "stopping":
            raise _DispatchStopped("Station stop or deadline won before host dispatch")
        if row["state"] != "working":
            raise StationError("Station objective no longer owns a dispatch")
        yield


def _watch_stop(
    repo: Path, work: _Work, done: Event, cancel_attempted: Event, interval: float
) -> None:
    """Route only this worker's persisted stop intent to its original journal."""
    request_id = work.worker["prepared"]["envelope"]["request_id"]
    while not done.wait(interval):
        with _lock(repo, STATE_LOCK, create=False, wait_seconds=2) as held:
            if not held:
                raise StationError("Station state is unavailable during dispatch")
            state, raw = _load(repo)
            row = state["objectives"][work.objective_id]
            now = liaison._now()
            if _lease_is_open(row) and _deadline(row) <= now:
                _stop(row, "expired")
                _event(state, row, "expiry", now, request_id)
                _commit(repo, state, raw)
            should_stop = row["state"] == "stopping"
        if should_stop and _host_record(repo, work.worker) is not None:
            cancel_attempted.set()
            _worker_adapter(work.worker).cancel(repo, request_id)
            return


def _utility_score(outcome: str, latency_seconds: float) -> float:
    """Return bounded LEAD-RL outcome utility shaped by completion latency."""
    if outcome == "completed":
        return round(max(0.6, 1.0 - min(0.4, latency_seconds / 120.0)), 4)
    if outcome == "cancelled":
        return 0.0
    if outcome == "failed":
        return -1.0
    return -0.5


def _summarize_provider_utilities(
    entries: list[dict[str, Any]],
) -> dict[str, dict[str, Any]]:
    """Aggregate bounded per-provider dispatch counts and mean utility."""
    buckets: dict[str, list[dict[str, Any]]] = {}
    for entry in entries:
        buckets.setdefault(entry["provider"], []).append(entry)
    summary: dict[str, dict[str, Any]] = {}
    for provider, rows in sorted(buckets.items()):
        mean_u = sum(row["utility_score"] for row in rows) / len(rows)
        summary[provider] = {
            "runs": len(rows),
            "completed": sum(1 for row in rows if row["outcome"] == "completed"),
            "failed": sum(1 for row in rows if row["outcome"] == "failed"),
            "cancelled": sum(1 for row in rows if row["outcome"] == "cancelled"),
            "mean_utility": round(mean_u, 4),
        }
    return summary


def _load_utility_ledger(repo: Path) -> tuple[dict[str, Any], bytes | None]:
    """Load or initialize the owned bounded LEAD-RL outcome utility ledger."""
    path = liaison._safe(repo, repo / UTILITY_RELATIVE)
    if not path.exists() and not path.is_symlink():
        return {
            "generated_by": UTILITY_OWNER,
            "schema_version": 1,
            "repo_scope": str(repo),
            "entries": [],
            "providers": {},
        }, None
    raw = liaison._read(path, MAX_UTILITY_BYTES)
    parsed = liaison._parse_json(raw)
    if (
        not isinstance(parsed, dict)
        or parsed.get("generated_by") != UTILITY_OWNER
        or parsed.get("repo_scope") != str(repo)
        or not isinstance(parsed.get("entries"), list)
    ):
        raise StationError("Existing liaison utility ledger ownership differs")
    return parsed, raw


def _update_utility_ledger(
    repo: Path, mutator: Callable[[dict[str, Any]], bool]
) -> None:
    """Apply one bounded update to the utility ledger atomically."""
    try:
        with _lock(repo, UTILITY_LOCK, create=True, wait_seconds=1) as held:
            if not held:
                return
            ledger, prior = _load_utility_ledger(repo)
            if not mutator(ledger):
                return
            entries = ledger["entries"][-MAX_UTILITY_RECORDS:]
            ledger["entries"] = entries
            ledger["providers"] = _summarize_provider_utilities(entries)
            while (
                entries
                and len(liaison._owned_bytes(ledger, UTILITY_OWNER)) > MAX_UTILITY_BYTES
            ):
                entries.pop(0)
                ledger["providers"] = _summarize_provider_utilities(entries)
            raw = liaison._owned_bytes(ledger, UTILITY_OWNER)
            path = liaison._safe(repo, repo / UTILITY_RELATIVE)
            if prior is None:
                liaison._create(repo, path, raw)
            else:
                liaison._replace(repo, path, raw)
            host._sync_directory(path.parent)
    except (liaison.LiaisonError, OSError, TypeError, ValueError):
        return


def _record_outcome_utility(
    repo: Path,
    work: _Work,
    attempt: dict[str, Any],
    record: dict[str, Any] | None,
    outcome: str,
    now: datetime,
) -> None:
    """Persist LEAD-RL outcome/latency telemetry after terminal commit."""
    reserved = liaison._time(attempt["reserved_at"])
    latency = round(max(0.0, (now - reserved).total_seconds()), 3)
    answer = (
        (record.get("result") or {}).get("answer") if isinstance(record, dict) else None
    )
    entry = {
        "objective_id": work.objective_id,
        "request_id": attempt["request_id"],
        "provider": _provider(work.worker),
        "outcome": outcome,
        "result_code": attempt.get("result_code"),
        "latency_seconds": latency,
        "result_bytes": len(answer.encode("utf-8")) if isinstance(answer, str) else 0,
        "utility_score": _utility_score(outcome, latency),
        "recorded_at": liaison._stamp(now),
    }

    def apply(ledger: dict[str, Any]) -> bool:
        entries = [
            row
            for row in ledger["entries"]
            if row.get("request_id") != entry["request_id"]
        ]
        entries.append(entry)
        ledger["entries"] = entries
        return True

    _update_utility_ledger(repo, apply)


def _record_review_utility(
    repo: Path, request_id: str, decision: str, now: datetime
) -> None:
    """Adjust recorded dispatch utility when the owner reviews a step result."""

    def apply(ledger: dict[str, Any]) -> bool:
        for entry in reversed(ledger["entries"]):
            if entry.get("request_id") == request_id:
                entry["review_decision"] = decision
                entry["reviewed_at"] = liaison._stamp(now)
                if decision == "accept":
                    entry["utility_score"] = round(
                        min(1.0, float(entry["utility_score"]) + 0.1), 4
                    )
                else:
                    entry["utility_score"] = -0.75
                return True
        return False

    _update_utility_ledger(repo, apply)


def _dispatch_outcome(
    row: dict[str, Any],
    work: _Work,
    record: dict[str, Any] | None,
    host_state: str | None,
    failure_code: str | None,
) -> tuple[str, str | None]:
    terminal = bool(
        record and host_state in host.TERMINAL and record["owned_process_pid"] is None
    )
    success = _reviewable(record)
    stopped_before_turn = row["stop_reason"] and (
        failure_code == "station-stopped-before-turn"
        or (terminal and not record["dispatch_reserved"])
    )
    if stopped_before_turn:
        outcome = "cancelled"
        failure_code = "station-stopped-before-turn"
    elif success:
        outcome = "completed"
    elif terminal:
        outcome = "cancelled" if host_state == "cancelled" else "failed"
        failure_code = (
            failure_code or (record["failure"] or {}).get("code") or "result-ineligible"
        )
    elif (
        work.action == "start"
        and not record
        and failure_code in {"adapter-start-refused", "worker-executable-mismatch"}
    ):
        outcome = "failed"
    else:
        outcome = "uncertain"
        journal_failure = (record.get("failure") or {}).get("code") if record else None
        failure_code = (
            failure_code
            or journal_failure
            or ("host-not-terminal" if record else "host-record-missing")
        )
    return outcome, failure_code


def _finish(
    repo: Path,
    work: _Work,
    record: dict[str, Any] | None,
    failure_code: str | None,
    cancel_attempted: bool,
) -> None:
    with _lock(repo, STATE_LOCK, create=False, wait_seconds=2) as held:
        if not held:
            raise StationError("Station state is unavailable after dispatch")
        state, raw = _load(repo)
        row = state["objectives"][work.objective_id]
        now = liaison._now()
        attempt = _pending_attempt(row)
        if (
            not attempt
            or attempt["request_id"]
            != work.worker["prepared"]["envelope"]["request_id"]
            or row["objective"]["workers"][len(row["attempts"]) - 1] != work.worker
        ):
            raise StationError("Station dispatch reservation differs at completion")
        host_state = record["state"] if record else None
        _expire_or_due(state, row, now, attempt["request_id"])
        outcome, failure_code = _dispatch_outcome(
            row, work, record, host_state, failure_code
        )
        if outcome == "uncertain":
            if row["stop_reason"]:
                next_state = "stop-unconfirmed" if cancel_attempted else "stopping"
            else:
                next_state = "needs-reconciliation"
        elif row["stop_reason"]:
            next_state = "expired" if row["stop_reason"] == "expired" else "stopped"
        elif outcome == "completed":
            next_state = (
                "awaiting-review"
                if row["objective"].get(REVIEW_OPTION)
                or len(row["attempts"]) == len(row["objective"]["workers"])
                else "armed"
            )
        else:
            next_state = "failed"
        attempt.update(state=outcome, host_state=host_state, result_code=failure_code)
        if outcome == "completed" and row["objective"].get(REVIEW_OPTION):
            attempt["result_sha256"] = record["result"]["answer_sha256"]
        row["state"] = next_state
        _event(state, row, next_state, now, attempt["request_id"])
        _commit(repo, state, raw)
        _record_outcome_utility(repo, work, attempt, record, outcome, now)


def _start_worker(
    repo: Path,
    work: _Work,
    provider: str,
    selected_adapter: Any,
    interval: float,
    executable: dict[str, str],
    cancel_attempted: Event,
) -> str | None:
    worker = work.worker
    failure_code = None
    done = Event()
    watch_failed = Event()

    def watch() -> None:
        try:
            _watch_stop(repo, work, done, cancel_attempted, interval)
        except (liaison.LiaisonError, OSError):
            watch_failed.set()

    watcher = Thread(target=watch, daemon=True)
    watcher.start()
    try:
        with _dispatch_guard(repo, work):
            pass
        # Each adapter validates the approved packet and uses the final
        # dispatch guard to order its reservation against a stop.
        arguments = (
            {
                "codex_path": executable["codex_executable"],
                "_allow_approvals": True,
            }
            if provider == "codex"
            else {}
        )
        selected_adapter.start(
            repo,
            worker["prepared"],
            worker["acknowledge_preview_id"],
            _dispatch_guard=lambda: _dispatch_guard(repo, work),
            **arguments,
        )
    except _DispatchStopped:
        failure_code = "station-stopped-before-turn"
    except (liaison.LiaisonError, OSError):
        failure_code = "adapter-start-refused"
    finally:
        done.set()
        watcher.join()
    if watch_failed.is_set():
        failure_code = failure_code or "stop-watch-unverified"
    return failure_code


def _execute(
    repo: Path, work: _Work, interval: float, executable: dict[str, str]
) -> None:
    worker = work.worker
    provider = _provider(worker)
    selected_adapter = _worker_adapter(worker)
    envelope = worker["prepared"]["envelope"]
    request_id = envelope["request_id"]
    failure_code = None
    cancel_attempted = Event()
    if provider == "codex" and any(
        envelope[key] != value for key, value in executable.items()
    ):
        failure_code = "worker-executable-mismatch"
        if work.action == "cancel":
            cancel_attempted.set()
    elif work.action == "start":
        failure_code = _start_worker(
            repo,
            work,
            provider,
            selected_adapter,
            interval,
            executable,
            cancel_attempted,
        )
    else:
        try:
            if work.action == "cancel":
                cancel_attempted.set()
            if _host_record(repo, worker) is not None:
                operation = (
                    selected_adapter.cancel
                    if work.action == "cancel"
                    else selected_adapter.reconcile
                )
                operation(repo, request_id)
        except (liaison.LiaisonError, OSError):
            failure_code = "host-recovery-refused"
    try:
        record = _host_record(repo, worker)
    except (liaison.LiaisonError, OSError):
        record = None
        failure_code = "host-journal-unverified"
    _finish(repo, work, record, failure_code, cancel_attempted.is_set())


def _signature(repo: Path) -> tuple[int, int, int, int] | None:
    try:
        info = liaison._safe(repo, repo / STATE_RELATIVE).stat(follow_symlinks=False)
    except FileNotFoundError:
        return None
    return info.st_dev, info.st_ino, info.st_mtime_ns, info.st_ctime_ns


def _mark_slot_failure(repo: Path, work: _Work) -> bool:
    # Keep the original provider reservation fenced without another host call.
    request_id = work.worker["prepared"]["envelope"]["request_id"]
    with _lock(repo, STATE_LOCK, create=False) as held:
        if held is False:
            return False
        if held is None:
            raise StationError("Station state is unavailable after worker failure")
        state, raw = _load(repo)
        row = state["objectives"].get(work.objective_id)
        if not row or not row["attempts"]:
            raise StationError("Failed worker reservation is absent")
        index = len(row["attempts"]) - 1
        attempt = row["attempts"][index]
        if (
            attempt["request_id"] != request_id
            or row["objective"]["workers"][index] != work.worker
        ):
            raise StationError("Failed worker reservation identity differs")
        if attempt["state"] in ACTIVE:
            attempt.update(state="uncertain", result_code="station-worker-failed")
            stage = "stop-unconfirmed" if row["stop_reason"] else "needs-reconciliation"
            row["state"] = stage
            _event(state, row, stage, liaison._now(), request_id)
            _commit(repo, state, raw)
        return True


def _run_slots(repo: Path, poll_seconds: float, executable: dict[str, str]) -> None:
    active: dict[str, tuple[_Work, Future[None]]] = {}
    changed = Event()
    previous = object()
    due = None
    # The scheduler allows one active job per provider. Keep a thread for
    # each so a reserved job starts without waiting behind another provider.
    with ThreadPoolExecutor(max_workers=len(ADAPTERS)) as pool:
        while True:
            changed.clear()
            completed = False
            for provider, (work, future) in list(active.items()):
                if future.done() and (
                    future.exception() is None or _mark_slot_failure(repo, work)
                ):
                    del active[provider]
                    completed = True
            signature = _signature(repo)
            now = liaison._now()
            if completed or signature != previous or (due is not None and due <= now):
                try:
                    work, due = _take(repo, set(active))
                except _StationBusy:
                    changed.wait(poll_seconds)
                    continue
                previous = signature
                if work:
                    # _take committed the reservation before the host can send.
                    future = pool.submit(_execute, repo, work, poll_seconds, executable)
                    active[_provider(work.worker)] = work, future
                    future.add_done_callback(lambda _: changed.set())
                    continue
            remaining = (due - liaison._now()).total_seconds() if due else poll_seconds
            changed.wait(max(0, min(poll_seconds, remaining)))


def serve(
    repo_scope: str | Path,
    *,
    codex_path: str | None = None,
    poll_seconds: float = 1.0,
    _on_ready: Callable[[dict[str, str]], None] | None = None,
) -> None:
    """Hold one local worker lease and wait for an approved schedule or event."""
    repo = liaison._repo(repo_scope)
    if not math.isfinite(poll_seconds) or not 0.05 <= poll_seconds <= 5:
        raise StationError("Station poll interval must be 0.05-5 seconds")
    with _lock(repo, WORKER_LOCK, create=True, wait_seconds=0.1) as held:
        if not held:
            raise StationError("A Liaison station worker already owns this repository")
        with _lock(repo, AUDIT_WORKER_LOCK, create=True) as audit_ready:
            if not audit_ready:
                raise StationError("Station audit capability lock is busy")
            executable = host.executable_binding(codex_path)
            if _on_ready is not None:
                with _lock(
                    repo, STATE_LOCK, create=False, wait_seconds=2
                ) as state_held:
                    if state_held is False:
                        raise StationError("Station state is busy")
                    _, raw = _load(repo)
                    if state_held is None and raw is not None:
                        raise StationError("Station state lock is absent")
                _on_ready(executable)
            _run_slots(repo, poll_seconds, executable)


_MANAGED_WORKERS: dict[str, dict[str, Any]] = {}
_MANAGED_WORKERS_LOCK = Lock()


def _managed_worker_pid(repo: Path) -> int | None:
    key = str(repo)
    with _MANAGED_WORKERS_LOCK:
        entry = _MANAGED_WORKERS.get(key)
        if not entry:
            return None
        proc = entry["proc"]
        if proc.poll() is not None:
            _MANAGED_WORKERS.pop(key, None)
            return None
        return int(proc.pid)


def _shutdown_managed_workers() -> None:
    with _MANAGED_WORKERS_LOCK:
        entries = list(_MANAGED_WORKERS.values())
        _MANAGED_WORKERS.clear()
    for entry in entries:
        proc = entry["proc"]
        if proc.poll() is None:
            try:
                proc.terminate()
                proc.wait(timeout=2)
            except (OSError, subprocess.SubprocessError):
                try:
                    proc.kill()
                except OSError:
                    # silent-fallback-allow: worker process already exited during atexit cleanup
                    pass


atexit.register(_shutdown_managed_workers)


def start_worker(repo_scope: str | Path) -> dict[str, Any]:
    """Start a bounded repository-scoped Liaison station worker process."""
    if not sys.platform.startswith("linux"):
        raise StationError("The Liaison background worker requires Linux")
    repo = liaison._repo(repo_scope)
    current = inspect(repo)
    if current["worker_active"]:
        return current
    script = Path(__file__).resolve().parents[2] / "scripts" / "liaison_station.py"
    if not script.is_file():
        raise StationError("Station worker script is missing from this installation")
    log_dir = repo / ".agents" / "working"
    log_dir.mkdir(parents=True, exist_ok=True)
    log_path = log_dir / "liaison-worker.log"
    if log_path.is_symlink():
        raise StationError("Refusing symlink for liaison-worker.log")
    with open(log_path, "ab") as log_handle:
        proc = subprocess.Popen(
            [sys.executable, str(script), "serve", "--repo", str(repo)],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=log_handle,
            start_new_session=True,
        )
    with _MANAGED_WORKERS_LOCK:
        _MANAGED_WORKERS[str(repo)] = {"proc": proc, "pid": proc.pid}
    deadline = time.monotonic() + 2.5
    while time.monotonic() < deadline:
        if proc.poll() is not None:
            with _MANAGED_WORKERS_LOCK:
                _MANAGED_WORKERS.pop(str(repo), None)
            raise StationError(
                f"Background worker exited early (code {proc.returncode}); check .agents/working/liaison-worker.log"
            )
        state = inspect(repo)
        if state["worker_active"]:
            return state
        time.sleep(0.1)
    return inspect(repo)


def stop_worker(repo_scope: str | Path) -> dict[str, Any]:
    """Stop the repository-scoped Liaison worker started by this desktop server."""
    repo = liaison._repo(repo_scope)
    key = str(repo)
    with _MANAGED_WORKERS_LOCK:
        entry = _MANAGED_WORKERS.get(key)
    if not entry:
        state = inspect(repo)
        if state["worker_active"]:
            raise StationError(
                "Background worker was started outside this app; stop it from its terminal or systemd service."
            )
        return state
    proc = entry["proc"]
    if proc.poll() is None:
        proc.terminate()
        try:
            proc.wait(timeout=2.5)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait(timeout=2.0)
    with _MANAGED_WORKERS_LOCK:
        _MANAGED_WORKERS.pop(key, None)
    return inspect(repo)


def _board_update(
    repo: Path, operation: str, *, actor: str, client: str, session_id: str, **fields
) -> dict[str, Any]:
    req = {
        "operation": operation,
        "actor": actor,
        "client": client,
        "session_id": session_id,
        "content_attestation": liaison.CONTENT_ATTESTATION,
        **fields,
    }
    prev = liaison.preview_update(repo, req)
    return liaison.apply_preview(repo, prev, prev["preview_id"])


def _ensure_station_session(repo: Path, goal: str, ttl_seconds: int) -> str:
    board = liaison.inspect_liaison(repo)
    for sess in board.get("sessions", []):
        if sess.get("status") == "active" and sess.get("session_id"):
            return str(sess["session_id"])
    session_id = f"station-{secrets.token_hex(6)}"
    _board_update(
        repo,
        "start_session",
        actor="owner-ui",
        client="antigravity",
        session_id=session_id,
        goal=goal[:240],
        owner_start_ack=liaison.START_ATTESTATION,
        ttl_seconds=ttl_seconds,
    )
    return session_id


def _parse_compose_paths(raw: Any) -> list[str]:
    if isinstance(raw, list):
        items = [str(p).strip() for p in raw if str(p).strip()]
    else:
        items = [p.strip() for p in re.split(r"[\n,]+", str(raw or "")) if p.strip()]
    if not items:
        raise StationError("List at least one repo-relative source file path.")
    host._validate_allowed_paths(items)
    return items


def _parse_compose_draft(draft: Any) -> dict[str, Any]:
    if not isinstance(draft, dict):
        raise StationError("Objective draft must be a JSON object.")
    provider = str(draft.get("provider") or "codex").strip().lower()
    if provider not in {"codex", "antigravity"}:
        raise StationError("Provider must be codex or antigravity.")
    title = _safe_title(draft.get("title"))
    brief = str(draft.get("brief") or "").strip()[:800]
    success_condition = str(draft.get("success_condition") or "").strip()[:400]
    if not brief or not success_condition:
        raise StationError("Provide both a task brief and acceptance criteria.")
    default_model = "gpt-5.4" if provider == "codex" else "gemini-3.8-flash-low"
    model = str(draft.get("model") or default_model).strip()
    effort = str(draft.get("effort") or "medium").strip().lower()
    timeout_seconds = liaison._int(
        int(draft.get("timeout_seconds") or 120), 10, 600, "timeout_seconds"
    )
    lease_minutes = liaison._int(
        int(draft.get("lease_minutes") or 30), 5, 240, "lease_minutes"
    )
    return {
        "provider": provider,
        "title": title,
        "brief": brief,
        "success_condition": success_condition,
        "model": model,
        "effort": effort,
        "timeout_seconds": timeout_seconds,
        "lease_minutes": lease_minutes,
        "allowed_paths": _parse_compose_paths(draft.get("allowed_paths")),
        "review_between_steps": bool(draft.get("review_between_steps", True)),
    }


def compose_preview(repo_scope: str | Path, draft: Any) -> dict[str, Any]:
    """Create a scoped board task, prepare one provider worker, and preview the objective."""
    repo = liaison._repo(repo_scope)
    spec = _parse_compose_draft(draft)
    token = secrets.token_hex(4)
    session_id = _ensure_station_session(
        repo, spec["title"], max(1800, spec["lease_minutes"] * 60)
    )
    task_id = f"task-{token}"
    lead = f"{spec['provider']}-worker"
    _board_update(
        repo,
        "submit_task",
        actor="owner-ui",
        client="antigravity",
        session_id=session_id,
        task_id=task_id,
        title=spec["title"],
        brief=spec["brief"],
        success_condition=spec["success_condition"],
        declared_files=spec["allowed_paths"],
        depends_on=[],
    )
    _board_update(
        repo,
        "claim_task",
        actor=lead,
        client=spec["provider"],
        session_id=session_id,
        task_id=task_id,
        lease_seconds=max(600, spec["timeout_seconds"] * 2),
        files=spec["allowed_paths"],
    )
    req = {
        "repo_scope": str(repo),
        "session_id": session_id,
        "task_id": task_id,
        "request_id": f"req-{token}",
        "lead": lead,
        "allowed_paths": spec["allowed_paths"],
        "owner_start_ack": (
            host.START_ACK if spec["provider"] == "codex" else antigravity.START_ACK
        ),
        "model": spec["model"],
        "effort": spec["effort"],
        "timeout_seconds": spec["timeout_seconds"],
        "output_max_bytes": 4096,
    }
    prepared = (
        adapter.prepare(repo, req)
        if spec["provider"] == "codex"
        else antigravity.prepare(repo, req)
    )
    objective = {
        "objective_id": f"obj-{token}",
        "repo_scope": str(repo),
        "title": spec["title"],
        "trigger": {"kind": "event"},
        "expires_at": liaison._stamp(
            liaison._now() + timedelta(minutes=spec["lease_minutes"])
        ),
        "budget_seconds": spec["timeout_seconds"],
        "budget_output_bytes": 4096,
        "review_between_steps": spec["review_between_steps"],
        "workers": [
            {
                "prepared": prepared,
                "acknowledge_preview_id": prepared["preview"]["preview_id"],
            }
        ],
    }
    return {"objective": objective, "preview": preview(repo, objective)}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "action", choices=sorted({"preview", "arm", "inspect", "serve"} | CONTROLS)
    )
    parser.add_argument("--repo", required=True)
    parser.add_argument(
        "--objective", help="Exact objective JSON inside the repository"
    )
    parser.add_argument("--objective-id")
    parser.add_argument("--acknowledge-preview")
    parser.add_argument("--codex-path", help="Locally selected executable for serve")
    args = parser.parse_args(argv)
    try:
        repo = liaison._repo(args.repo)
        if args.action == "serve":
            serve(repo, codex_path=args.codex_path)
            return 0
        if args.codex_path is not None:
            raise StationError("--codex-path applies only to serve")
        if args.action in {"preview", "arm"}:
            plan = adapter._input(repo, args.objective, "--objective", MAX_PLAN_BYTES)
            result = (
                preview(repo, plan)
                if args.action == "preview"
                else arm(repo, plan, args.acknowledge_preview)
            )
        elif args.action == "inspect":
            result = inspect(repo, args.objective_id)
        else:
            result = control(repo, args.objective_id, args.action)
        print(liaison._json(result).decode())
        return 0
    except KeyboardInterrupt:
        return 130
    except (liaison.LiaisonError, OSError, TypeError, ValueError) as exc:
        print(
            liaison._json({"error": str(exc), "automatic_retry": False}).decode(),
            file=sys.stderr,
        )
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
