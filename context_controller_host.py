"""Separately named experimental MCP route for an ordinary Codex conversation.

Use ephemeral host configuration: this adapter never edits client configuration
or replaces the production AnisGuard MCP binding. HTTP forwarding shares the
Lab's persistent engine; direct mode owns a separate lazily started engine.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
import time
import urllib.error
import urllib.request
import uuid
from collections import OrderedDict
from pathlib import Path
from urllib.parse import urlparse

from anisguard.controller.context_controller_meaning import AXES
from anisguard_contract import PRODUCT_VERSION
from context_controller_contract import REQUIREMENTS, ControllerError
from context_controller_lab import LearningLab
from scripts.long_turn_orchestrator import controller_retention_status


def _tool(name, description, properties, required):
    return {
        "name": name,
        "description": description,
        "inputSchema": {
            "type": "object",
            "properties": properties,
            "required": required,
            "additionalProperties": False,
        },
    }


TEXT = {"type": "string"}
REQUEST_HOST_CONTEXT = {
    "type": "object",
    "properties": {
        "current_request": {
            "type": "string",
            "minLength": 1,
            "maxLength": 12000,
        },
        "active_path": {"type": "string", "minLength": 1, "maxLength": 512},
        "conversation_context": {"type": "string", "maxLength": 2500},
        "active_task": {"type": "string", "maxLength": 2500},
        "frontier_context": {"type": "string", "maxLength": 2500},
    },
    "required": ["current_request"],
    "additionalProperties": False,
}
REQUEST = {
    "type": "object",
    "properties": {
        "schema_version": {"type": "integer", "enum": [1]},
        "request_id": TEXT,
        "repo_scope": TEXT,
        "text": TEXT,
        "project_purpose": TEXT,
        "observations": {"type": "array", "items": {"type": "object"}},
        "constraints": {"type": "array", "items": TEXT},
        "task_id": TEXT,
        "meaning": {"type": "object"},
        "host_context": REQUEST_HOST_CONTEXT,
    },
    "required": [
        "schema_version",
        "request_id",
        "repo_scope",
        "text",
        "project_purpose",
        "observations",
        "constraints",
    ],
    "additionalProperties": False,
}
HOST_TURN = {
    "type": "object",
    "properties": {
        "text": {
            "type": "string",
            "minLength": 1,
            "maxLength": 12000,
        },
        "project_purpose": {
            "type": "string",
            "minLength": 1,
            "maxLength": 4000,
        },
        "conversation_context": {"type": "string", "maxLength": 2500},
        "active_task": {"type": "string", "maxLength": 2500},
        "frontier_context": {"type": "string", "maxLength": 2500},
        "host_context": REQUEST_HOST_CONTEXT,
        "observations": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "id": {
                        "type": "string",
                        "minLength": 1,
                        "maxLength": 160,
                    },
                    "repo_scope": {
                        "type": "string",
                        "minLength": 1,
                        "maxLength": 2048,
                    },
                    "text": {
                        "type": "string",
                        "minLength": 1,
                        "maxLength": 4000,
                    },
                    "kind": {
                        "type": "string",
                        "minLength": 1,
                        "maxLength": 80,
                    },
                    "reviewed": {"type": "boolean"},
                    "revision": {"type": "integer", "minimum": 1},
                    "status": {
                        "type": "string",
                        "enum": ["active", "superseded", "inactive", "unresolved"],
                    },
                    "conditions": {"type": "object", "maxProperties": 16},
                    "supersedes": {
                        "oneOf": [
                            {"type": "string", "minLength": 1, "maxLength": 160},
                            {"type": "array", "items": TEXT, "maxItems": 16},
                        ]
                    },
                    "evidence_refs": {
                        "type": "array",
                        "maxItems": 8,
                        "items": {
                            "oneOf": [
                                TEXT,
                                {
                                    "type": "object",
                                    "properties": {
                                        "path": {
                                            "type": "string",
                                            "minLength": 1,
                                            "maxLength": 512,
                                        },
                                        "line_start": {
                                            "type": "integer",
                                            "minimum": 1,
                                        },
                                        "line_end": {
                                            "type": "integer",
                                            "minimum": 1,
                                        },
                                    },
                                    "required": ["path"],
                                    "additionalProperties": False,
                                },
                            ]
                        },
                    },
                },
                "required": [
                    "id",
                    "repo_scope",
                    "text",
                    "kind",
                    "reviewed",
                    "revision",
                ],
            },
            "maxItems": 32,
        },
        "constraints": {"type": "array", "items": TEXT, "maxItems": 16},
        "task_id": TEXT,
        "meaning": {"type": "object"},
    },
    "required": ["text", "project_purpose"],
    "additionalProperties": False,
}
HOST_CLIENT_ID = "codex:workspace-shield"
_CLIENT_ID_PATTERN = re.compile(r"^[a-z0-9_-]{1,32}:[a-z0-9._-]{1,64}$")


def resolve_host_client_id(
    repo: Path,
    *,
    client_id: str | None = None,
    client: str | None = None,
) -> str:
    """Resolve an isolated ``<client>:<repo-slug>`` host identity safely."""
    if client_id is not None:
        normalized = client_id.strip().lower()
        if not _CLIENT_ID_PATTERN.fullmatch(normalized):
            raise ControllerError("Unsupported host client_id format")
        return normalized
    if client is not None:
        prefix = re.sub(r"[^a-z0-9_-]+", "-", client.strip().lower()).strip("-")
        slug = (
            re.sub(r"[^a-z0-9._-]+", "-", Path(repo).name.lower()).strip("-") or "repo"
        )
        resolved = f"{prefix[:32]}:{slug[:64]}"
        if not _CLIENT_ID_PATTERN.fullmatch(resolved):
            raise ControllerError("Unsupported host client prefix")
        return resolved
    return HOST_CLIENT_ID


HOST_CONTEXT = {
    "type": "object",
    "properties": {
        key: {"type": "string", "minLength": 1, "maxLength": 160}
        for key in ("session_id", "turn_id")
    },
    "required": ["session_id", "turn_id"],
    "additionalProperties": False,
}
CONTINUITY = {
    "type": "object",
    "properties": {
        "mode": {"type": "string", "enum": ["off", "manual", "automatic"]},
        "maximum_packet_bytes": {"type": "integer", "minimum": 1024, "maximum": 65536},
        **{
            key: {"type": "string", "minLength": 1, "maxLength": 200}
            for key in (
                "current_conversation_id",
                "current_turn_id",
                "parent_conversation_id",
            )
        },
        "ancestor_conversation_ids": {"type": "array", "maxItems": 16, "items": TEXT},
        "history_review": {"type": "boolean"},
        "handoff_request_id": {
            "type": "string",
            "pattern": "^compact-[0-9a-f]{24}$",
            "description": "Verified save-first request identifier from the host handoff, with exact current host identity and lineage.",
        },
    },
    "additionalProperties": False,
}


class HostEvents:
    """Correlate executions and wire delivery without logging prompt bodies.

    A route session identifies one adapter process/serve loop. Host session and
    turn identifiers are optional caller labels, never inferred from wording.
    Every tools/call gets a new invocation even when its text is identical.
    """

    def __init__(self, stream=None):
        self.stream = stream
        self.requested = stream is not None
        self.error_type = None
        self.session_id = "route-" + uuid.uuid4().hex
        self.sequence = 0
        self.active = None
        self.stage = "tool_dispatch"
        self.stage_started = None
        self.stage_timings_ms = []

    def begin(self, message):
        self.active = {
            "route_session_id": self.session_id,
            "invocation_id": "invocation-" + uuid.uuid4().hex,
            "mcp_request_id": message["id"],
        }
        self.stage = "tool_dispatch"
        self.stage_started = time.perf_counter()
        self.stage_timings_ms = []
        self.emit("invocation_started")
        return self.active

    def start_stage(self, name):
        now = time.perf_counter()
        if self.stage_started is not None:
            self.stage_timings_ms.append(
                {"stage": self.stage, "ms": (now - self.stage_started) * 1000}
            )
        self.stage = name
        self.stage_started = now

    def failure_diagnostics(self, controller, error, *, include_native=False):
        now = time.perf_counter()
        timings = list(self.stage_timings_ms)
        if self.stage_started is not None:
            timings.append(
                {"stage": self.stage, "ms": (now - self.stage_started) * 1000}
            )
        diagnostics = {
            "failure_stage": self.stage,
            "stage_timings_ms": timings,
            "error_type": type(error).__name__,
        }
        safe_paths = self._diagnostic_drift_paths(error)
        if safe_paths:
            diagnostics["source_drift_paths"] = safe_paths
        engine_phase = getattr(error, "engine_failure_phase", None)
        if isinstance(engine_phase, str):
            diagnostics["engine_failure_phase"] = engine_phase
        engine_timings = getattr(error, "engine_stage_timings_ms", None)
        if isinstance(engine_timings, list):
            diagnostics["engine_stage_timings_ms"] = engine_timings
        engine_total = getattr(error, "engine_total_ms", None)
        if isinstance(engine_total, (int, float)):
            diagnostics["engine_total_ms"] = float(engine_total)
        engine_remaining = getattr(error, "engine_remaining_ms", None)
        if isinstance(engine_remaining, (int, float)):
            diagnostics["engine_remaining_ms"] = float(engine_remaining)
        self._add_native_recovery_diagnostics(diagnostics, error)
        if include_native:
            self._add_native_health_diagnostics(diagnostics, controller)
        self.active["failure_diagnostics"] = diagnostics
        return diagnostics

    @staticmethod
    def _diagnostic_drift_paths(error):
        raw_paths = getattr(error, "source_drift_paths", ())
        if not isinstance(raw_paths, (list, tuple)):
            return []
        safe_paths = []
        for path in raw_paths:
            if not isinstance(path, str) or not path or len(path) > 512:
                continue
            if path.startswith("/") or "\\" in path or "\x00" in path:
                continue
            parts = path.split("/")
            if any(part in {"", ".", ".."} for part in parts):
                continue
            if path not in safe_paths:
                safe_paths.append(path)
            if len(safe_paths) == 8:
                break
        return safe_paths

    @staticmethod
    def _add_native_recovery_diagnostics(diagnostics, error):
        if getattr(error, "native_process_recovery_failed", False):
            diagnostics["native_process_recovery_failed"] = True
            timing_fields = ("native_recovery_total_ms", "native_recovery_startup_ms")
        elif getattr(error, "native_process_recovered_before_request", False):
            diagnostics["native_process_recovered_before_request"] = True
            timing_fields = ("native_recovery_startup_ms", "native_recovery_total_ms")
        else:
            return
        for key in timing_fields:
            value = getattr(error, key, None)
            if isinstance(value, (int, float)):
                diagnostics[key] = float(value)

    @staticmethod
    def _add_native_health_diagnostics(diagnostics, controller):
        try:
            request = {"op": "status", "repo_scope": str(controller.repo)}
            status = (
                controller.dispatch(request, timeout=1)
                if isinstance(controller, HTTPController)
                else controller.dispatch(request)
            )
            health = status.get("native_process_health", {})
            if isinstance(health, dict):
                bounded = {
                    "state": health.get("state")
                    if health.get("state") in {"running", "closed", "not_started"}
                    else "unknown",
                    "pid": health.get("pid")
                    if type(health.get("pid")) is int
                    else None,
                    "returncode": health.get("returncode")
                    if health.get("returncode") is None
                    or type(health.get("returncode")) is int
                    else None,
                }
                reason = health.get("failure")
                if isinstance(reason, str):
                    reason_type = reason.split(":", 1)[0]
                    bounded["failure_kind"] = (
                        reason_type
                        if reason_type
                        in {"TimeoutError", "NativeEvidenceError", "OSError"}
                        else "other"
                    )
                diagnostics["native_process_health"] = bounded
        except Exception as health_error:
            diagnostics["native_health_error_type"] = type(health_error).__name__

    def emit(self, event, **fields):
        if self.stream is None:
            return
        self.sequence += 1
        record = {
            "schema_version": 1,
            "event": event,
            "sequence": self.sequence,
            "monotonic_ns": time.monotonic_ns(),
            "wall_time_ns": time.time_ns(),
            **(self.active or {}),
            **fields,
        }
        try:
            line = json.dumps(record, allow_nan=False) + "\n"
            written = self.stream.write(line)
            if written != len(line):
                raise OSError("Incomplete metadata event write")
            self.stream.flush()
        except OSError as error:
            # A diagnostic failure must never discard a computed/captured turn
            # or trigger a second invocation after bytes reached the host.
            self.error_type = type(error).__name__
            self.stream = None
            try:
                sys.stderr.write(
                    "AnisGuard execution event recording failed: "
                    + self.error_type
                    + "\n"
                )
            except OSError:
                pass

    def status(self):
        return {
            "state": "failed"
            if self.error_type
            else "active"
            if self.requested
            else "not_requested",
            "error_type": self.error_type,
        }


HOST_SERVER_INSTRUCTIONS = (
    "Before answering a substantive coding or repository-work request in "
    "this workspace, call controller_run_turn. Make it your first ordinary-work "
    "call after required exact-scope session/status checks, before source reads, "
    "repository searches or delegation. This includes read-only questions and "
    "related follow-ups. If the call fails, report the failure and continue "
    "authorized work from available evidence without claiming delivery or "
    "repeatedly retrying the same turn. Send the current user wording "
    "and its concise project purpose, with only relevant context already "
    "present in the active host conversation. Use the returned packet and "
    "source spans, and retain its context_handle for related follow-up turns. "
    "The packet includes bounded untrusted exact-workspace conversation evidence; "
    "pass real current/parent/ancestor conversation and turn identities in continuity "
    "when available. Report the returned identity qualification when unavailable. "
    "If the route is unavailable, do not claim its context was delivered."
)
CORRECTION_MEANING = {
    "type": "object",
    "properties": {
        axis: {
            "type": "string",
            "enum": list(values) if axis != "action_authority" else ["unknown"],
        }
        for axis, values in AXES.items()
    },
    "additionalProperties": False,
    "minProperties": 1,
}
COMMON = {"repo_scope": TEXT, "client_id": TEXT, "context_handle": TEXT}
_PENDING_CORRECTION_PREVIEWS: OrderedDict[str, tuple[str, str, str]] = OrderedDict()
_APPLIED_CORRECTION_PREVIEWS: OrderedDict[str, tuple[str, str, str]] = OrderedDict()
_MAX_PENDING_CORRECTION_PREVIEWS = 128
TOOLS = [
    _tool(
        "controller_open",
        "Open an explicit experimental conversation. Retain the returned "
        "context_handle and frozen configuration acknowledgement.",
        {
            "repo_scope": TEXT,
            "client_id": TEXT,
            "profile": TEXT,
            "developer_profile_id": TEXT,
        },
        ["repo_scope", "client_id"],
    ),
    _tool(
        "controller_configure",
        "Set only this conversation's controls. Read back the effective "
        "configuration; production settings are unchanged.",
        {**COMMON, "patch": {"type": "object"}},
        list(COMMON) + ["patch"],
    ),
    _tool(
        "controller_task_guidance",
        "Set task guidance for this existing conversation: off, context, or "
        "linear. Use off when the owner asks to turn task guidance off for this "
        "conversation, or inherit when asked to use the repository default. "
        "This does not delete plans or disable ordinary source retrieval; "
        "linear mode keeps the current owner request first. Returns the "
        "effective configuration.",
        {
            **COMMON,
            "mode": {
                "type": "string",
                "enum": ["off", "context", "linear", "inherit"],
            },
        },
        list(COMMON) + ["mode"],
    ),
    _tool(
        "controller_task_focus",
        "Inspect or mutate steerable task focus (interrupt, safe boundary, "
        "reconcile, evaluate return, resume parent, cancel focus, or reverse). "
        "Allows pausing a canonical parent task for an urgent interruption "
        "without losing task boundaries or drift safety. Restart recovery is a "
        "deliberate local operator action, not owner authentication or enterprise "
        "authorization.",
        {
            "repo_scope": {
                "type": "string",
                "minLength": 1,
                "maxLength": 2048,
                "description": "Canonical absolute active caller workspace.",
            },
            "client_id": {
                "type": "string",
                "description": "Client identity (e.g. codex:workspace-shield).",
            },
            "action": {
                "type": "string",
                "enum": [
                    "inspect",
                    "request_interruption",
                    "reach_safe_boundary",
                    "reconcile_operations",
                    "evaluate_return",
                    "resume_parent",
                    "cancel_focus",
                    "reverse_focus",
                    "recover",
                    "preview_recovery",
                    "acknowledge_recovery",
                ],
                "description": "Task focus operation to perform.",
            },
            "context_handle": {
                "type": "string",
                "description": "Optional conversation handle to bind or inspect focus.",
            },
            "developer_profile_id": {
                "type": "string",
                "description": "Optional human developer profile identity.",
            },
            "parent_task_id": {
                "type": "string",
                "description": (
                    "Canonical parent task ID being interrupted (e.g. T708)."
                ),
            },
            "child_focus": {
                "type": "string",
                "minLength": 1,
                "maxLength": 160,
                "description": "Short description of the interruption focus.",
            },
            "focus_kind": {
                "type": "string",
                "enum": ["interrupt", "replace", "cancel", "explain"],
                "description": "Kind of focus alteration.",
            },
            "interruption_id": {
                "type": "string",
                "description": "Unique identifier of the active interruption.",
            },
            "receipt_id": {
                "type": "string",
                "description": "Receipt ID for reversal.",
            },
            "preview_id": TEXT,
            "acknowledgement": TEXT,
            "owner_instruction": {
                "type": "string",
                "description": (
                    "Owner wording for evaluation, resumption or cancellation."
                ),
            },
            "in_flight_receipts": {
                "type": "array",
                "items": {"type": "object"},
                "maxItems": 32,
                "description": "Explicitly reconciled receipts from in-flight work.",
            },
            "expected_revision": {
                "type": "integer",
                "description": "Concurrency check revision.",
            },
            "owner_source_locator": {
                "type": "string",
                "description": "Optional locator pointing to the owner's request.",
            },
            "instruction_text": {
                "type": "string",
                "description": "Raw instruction text creating the interruption.",
            },
            "source_paths": {
                "type": "array",
                "items": TEXT,
                "maxItems": 16,
                "description": (
                    "Source paths to snapshot for parent return drift detection."
                ),
            },
            "return_policy": {
                "type": "object",
                "description": "Optional policy dictionary governing parent return.",
            },
            "force": {
                "type": "boolean",
                "description": (
                    "Force flag (refused if attempting to bypass safety guards)."
                ),
            },
        },
        ["repo_scope", "action"],
    ),
    _tool(
        "controller_developer_profile",
        "Manage human developer behavioral profiles for personalized learning "
        "and coding style isolation. Supports up to 5 profiles per repository "
        "registry (or unlimited with enterprise_mode).",
        {
            "repo_scope": {
                "type": "string",
                "minLength": 1,
                "maxLength": 2048,
                "description": "Canonical absolute active caller workspace.",
            },
            "client_id": {
                "type": "string",
                "description": "Client identity.",
            },
            "action": {
                "type": "string",
                "enum": [
                    "list",
                    "get",
                    "create",
                    "set_active",
                    "update",
                    "delete",
                    "recover",
                    "reverse",
                ],
                "description": "Developer profile management operation.",
            },
            "profile_id": {
                "type": "string",
                "minLength": 1,
                "maxLength": 64,
                "pattern": "^[a-z0-9][a-z0-9._-]{0,63}$",
                "description": "Unique developer profile identifier.",
            },
            "display_name": {
                "type": "string",
                "minLength": 1,
                "maxLength": 128,
                "description": "Human-readable display name for the profile.",
            },
            "style_preferences": {
                "type": "object",
                "description": "Key-value style preferences for this developer.",
            },
            "enterprise_mode": {
                "type": "boolean",
                "description": (
                    "Allow exceeding the default 5-profile per-repository "
                    "capacity limit."
                ),
            },
            "receipt_id": {
                "type": "string",
                "description": "Receipt ID for reversal.",
            },
            "expected_revision": {
                "type": "integer",
                "description": "Concurrency check revision.",
            },
        },
        ["repo_scope", "action"],
    ),
    _tool(
        "controller_run",
        "Retrieve decisive evidence for this exact request. Inspect frozen ACK "
        "and emitted packet; cite source spans and use evidence in your subsequent "
        "answer. A turn_override expires after this request.",
        {
            **COMMON,
            "request": REQUEST,
            "turn_override": {"type": "object"},
            "situation": {"type": "object"},
        },
        list(COMMON) + ["request"],
    ),
    _tool(
        "controller_run_turn",
        "Before answering a substantive coding or repository-work request in "
        "this workspace, call this tool even if the user does not mention "
        "AnisGuard. Make it your first ordinary-work call after required "
        "exact-scope session/status checks, before source reads, repository "
        "searches or delegation; include read-only questions and follow-ups. "
        "If it fails, report failure and continue authorized work without "
        "inventing delivery or repeatedly retrying the same turn. "
        "Send the full original wording in request.text and its short "
        "project purpose. Preserve boundaries in request.host_context: "
        "current_request is the raw foreground request; conversation_context, "
        "active_task, and frontier_context are optional bounded background. "
        "Do not parse headings from prose. Do not turn prose into "
        "request.observations. "
        "Include observations only by copying complete structured records from "
        "a trusted exact-scope AnisGuard result; otherwise omit them. Never "
        "invent observation IDs, repository scope, reviewed state, revision, or "
        "evidence references. The server binds the repository from its --repo "
        "launch argument and the stable Codex client identity; it generates the "
        "internal request schema and id. The user must not re-enter the request "
        "in another form. This MCP cannot read the host transcript from active "
        "client state. Saved exact-workspace conversation evidence is sampled "
        "automatically into the captured packet. Optional continuity controls "
        "apply to this turn: off/manual suppress automatic sampling; "
        "maximum_packet_bytes "
        "bounds its share of the combined packet. Pass actual conversation/turn "
        "and parent/ancestor identities for active-lineage echo exclusion; omit "
        "unavailable identities rather than inventing them. "
        "Pass the actual active caller workspace as repo_scope; it must match "
        "the bound repository before any context is opened or captured. "
        "Use the emitted packet and source spans in the answer. Reuse the returned "
        "context_handle for later turns in this conversation. Captures remain "
        "subject to the reviewed learning workflow. Ordinary delivery defaults "
        "to compact metadata; request response_mode=diagnostic only for explicit "
        "timing, process, model, configuration, or assessment inspection.",
        {
            "repo_scope": {
                "type": "string",
                "minLength": 1,
                "maxLength": 2048,
                "description": (
                    "Canonical absolute active caller workspace; do not infer "
                    "it from this tool's registration."
                ),
            },
            "context_handle": TEXT,
            "developer_profile_id": TEXT,
            "host_context": HOST_CONTEXT,
            "continuity": CONTINUITY,
            "request": HOST_TURN,
            "response_mode": {
                "type": "string",
                "enum": ["compact", "diagnostic"],
                "default": "compact",
                "description": (
                    "Compact is the ordinary delivery contract. Diagnostic "
                    "adds verbose assessment, configuration, timing, process, "
                    "and model metadata for explicit inspection."
                ),
            },
            "turn_override": {"type": "object"},
            "situation": {"type": "object"},
        },
        ["repo_scope", "request"],
    ),
    _tool(
        "controller_correction_preview",
        "Preview a correction to an episode emitted in this exact host "
        "conversation. Use only an explicit owner correction; show the proposed "
        "scope and effect before any update. The preview is not applied.",
        {
            **COMMON,
            "run_id": TEXT,
            "meaning": CORRECTION_MEANING,
            "scope": {
                "type": "string",
                "enum": ["turn", "conversation", "task", "repository", "personal"],
            },
            "task_id": TEXT,
            "conditions": {"type": "object"},
            "change_kind": {
                "type": "string",
                "enum": ["preference", "learning", "both"],
            },
            "requirements": {
                "type": "array",
                "items": {"type": "string", "enum": sorted(REQUIREMENTS)},
            },
        },
        list(COMMON) + ["run_id", "meaning"],
    ),
    _tool(
        "controller_improvement_preview",
        "Preview a learning-only correction with bounded, separate training "
        "and development checks through the current model consumer. Targets "
        "are evaluator-only; this is not ordinary-answer usefulness proof. "
        "The candidate remains inactive until exact owner approval.",
        {
            **COMMON,
            "run_id": TEXT,
            "meaning": CORRECTION_MEANING,
            "scope": {
                "type": "string",
                "enum": ["turn", "conversation", "task", "repository", "personal"],
            },
            "task_id": TEXT,
            "conditions": {"type": "object"},
            "requirements": {
                "type": "array",
                "items": {"type": "string", "enum": sorted(REQUIREMENTS)},
            },
            "validation": {
                "type": "object",
                "additionalProperties": False,
                "properties": {
                    split: {
                        "type": "array",
                        "minItems": 1,
                        "maxItems": 16,
                        "items": {
                            "type": "object",
                            "additionalProperties": False,
                            "properties": {
                                "run_id": TEXT,
                                "family_id": TEXT,
                                "meaning": CORRECTION_MEANING,
                                "requirements": {
                                    "type": "array",
                                    "items": {
                                        "type": "string",
                                        "enum": sorted(REQUIREMENTS),
                                    },
                                },
                            },
                            "required": ["run_id", "family_id"],
                        },
                    }
                    for split in ("training", "development")
                },
                "required": ["training", "development"],
            },
        },
        list(COMMON) + ["run_id", "meaning", "validation"],
    ),
    _tool(
        "controller_correction_reject",
        "Record the owner's rejection of this conversation's exact preview; "
        "retain it for history and refuse later activation of that preview.",
        {
            **COMMON,
            "preview_id": TEXT,
            "acknowledgement": TEXT,
            "reviewer": TEXT,
            "reviewer_kind": {"type": "string", "enum": ["owner"]},
            "reason": {"type": "string", "minLength": 1, "maxLength": 240},
        },
        list(COMMON)
        + ["preview_id", "acknowledgement", "reviewer", "reviewer_kind", "reason"],
    ),
    _tool(
        "controller_review_history",
        "Read bounded improvement and rejection history for this "
        "repository-local profile.",
        {**COMMON, "limit": {"type": "integer", "minimum": 1, "maximum": 32}},
        list(COMMON),
    ),
    _tool(
        "controller_correction_apply",
        "Apply one exact correction preview only after the owner explicitly "
        "accepts its displayed scope and effect. The host keeps this tool's "
        "normal approval prompt enabled.",
        {
            **COMMON,
            "preview_id": TEXT,
            "acknowledgement": TEXT,
            "reviewer": TEXT,
            "reviewer_kind": {"type": "string", "enum": ["owner"]},
        },
        list(COMMON) + ["preview_id", "acknowledgement", "reviewer", "reviewer_kind"],
    ),
    _tool(
        "controller_correction_reverse",
        "Reverse a previously applied correction only on the owner's explicit "
        "request and while its recorded learning version remains current.",
        {
            **COMMON,
            "receipt_id": TEXT,
            "acknowledgement": TEXT,
            "reviewer_kind": {"type": "string", "enum": ["owner"]},
        },
        list(COMMON) + ["receipt_id", "acknowledgement", "reviewer_kind"],
    ),
    _tool(
        "controller_inspect",
        "Read back effective configuration for this explicit conversation handle.",
        COMMON,
        list(COMMON),
    ),
    _tool(
        "controller_close",
        "Close this experimental conversation handle after use.",
        COMMON,
        list(COMMON),
    ),
]


class HTTPController:
    def __init__(self, url: str, repo: Path):
        parsed = urlparse(url)
        if (
            parsed.scheme != "http"
            or parsed.hostname != "127.0.0.1"
            or parsed.username
            or parsed.password
            or parsed.path not in {"", "/"}
            or parsed.query
            or parsed.fragment
        ):
            raise ControllerError(
                "Host forwarding requires an exact loopback HTTP origin"
            )
        self.url = url.rstrip("/")
        self.repo = repo
        with urllib.request.urlopen(
            self.url + "/learning-lab.html", timeout=10
        ) as response:
            html = response.read(256 * 1024).decode()
        match = re.search(r'window\.__ANISGUARD_TOKEN__="([0-9a-f]+)"', html)
        if match is None:
            raise ControllerError("Lab did not expose a same-origin launch token")
        self.token = match.group(1)

    def dispatch(self, message, *, timeout=65):
        if message.get("repo_scope") != str(self.repo):
            raise ControllerError("Exact experimental host scope required")
        request = urllib.request.Request(
            self.url + "/api/experimental-controller",
            data=json.dumps(message, allow_nan=False).encode(),
            headers={
                "Content-Type": "application/json",
                "X-AnisGuard-Token": self.token,
            },
        )
        try:
            with urllib.request.urlopen(request, timeout=timeout) as response:
                return json.load(response)
        except urllib.error.HTTPError as error:
            detail = json.load(error)
            raise ControllerError(detail.get("error", "Lab refused request")) from None

    def close(self):
        pass


def _json_sha256(value) -> str:
    encoded = json.dumps(
        value, ensure_ascii=False, sort_keys=True, separators=(",", ":")
    ).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def _compact_meaning_conditions(conditions):
    if isinstance(conditions, list):
        return [_compact_meaning_conditions(item) for item in conditions]
    if not isinstance(conditions, dict):
        return conditions
    compact = {
        key: _compact_meaning_conditions(item)
        for key, item in conditions.items()
        if key != "text"
    }
    if isinstance(conditions.get("text"), str):
        compact["text_sha256"] = hashlib.sha256(
            conditions["text"].encode("utf-8")
        ).hexdigest()
    return compact


def _compact_meaning_evidence_row(row):
    if not isinstance(row, dict):
        return None
    kept = {
        key: row[key]
        for key in (
            "axis",
            "state",
            "polarity",
            "conditions",
            "applicability",
            "clause_id",
            "operation",
            "is_blanket",
        )
        if key in row
    }
    if "conditions" in kept:
        kept["conditions"] = _compact_meaning_conditions(kept["conditions"])
    return kept or None


def _meaning_conflicts(axes, evidence):
    conflicts = []
    for axis, resolved in axes.items():
        rows = [row for row in evidence if row.get("axis") == axis]
        assertions = {
            (row.get("state"), row.get("polarity"))
            for row in rows
            if row.get("applicability") is True
        }
        if resolved == "unknown" and len(assertions) > 1:
            conflicts.append(
                {
                    "axis": axis,
                    "assertions": [
                        {"state": state, "polarity": polarity}
                        for state, polarity in sorted(
                            assertions,
                            key=lambda item: tuple(str(part) for part in item),
                        )
                    ],
                    "clause_ids": sorted(
                        {
                            row["clause_id"]
                            for row in rows
                            if isinstance(row.get("clause_id"), str)
                        }
                    ),
                }
            )

    return conflicts


def _meaning_corrections(clauses, evidence):
    corrections = []
    if isinstance(clauses, list):
        for clause in clauses:
            if not isinstance(clause, dict) or clause.get("correction") is not True:
                continue
            clause_id = clause.get("id")
            correction = {
                key: clause[key]
                for key in ("id", "status", "conditions", "applicability")
                if key in clause
            }
            if "conditions" in correction:
                correction["conditions"] = _compact_meaning_conditions(
                    correction["conditions"]
                )
            correction["assertions"] = [
                row for row in evidence if row.get("clause_id") == clause_id
            ]
            corrections.append(correction)

    return corrections


def _meaning_constraints(rows):
    constraint_rows = [
        compact
        for row in rows
        if (compact := _compact_meaning_evidence_row(row)) is not None
    ]
    grouped_constraints = {}
    for row in constraint_rows:
        key = (
            row.get("axis"),
            row.get("state"),
            row.get("polarity"),
            row.get("is_blanket"),
        )
        group = grouped_constraints.setdefault(
            key,
            {
                field: item
                for field, item in zip(("axis", "state", "polarity", "is_blanket"), key)
                if item is not None
            }
            | {"clause_ids": []},
        )
        clause_id = row.get("clause_id")
        if isinstance(clause_id, str) and clause_id not in group["clause_ids"]:
            group["clause_ids"].append(clause_id)
    return list(grouped_constraints.values())


def _compact_meaning(value) -> dict:
    """Keep resolved intent and its safety qualifiers without repeating wording."""
    if not isinstance(value, dict):
        return {}

    evidence = [
        compact
        for row in value.get("axis_evidence", [])
        if (compact := _compact_meaning_evidence_row(row)) is not None
    ]
    axes = value.get("axes") if isinstance(value.get("axes"), dict) else {}
    conditional = [
        row
        for row in evidence
        if row.get("conditions") or row.get("applicability") is not True
    ]
    result = {
        key: value[key]
        for key in (
            "schema_version",
            "axes",
            "explicit_axes",
            "authority_is_permission_grant",
        )
        if key in value
    }
    qualifiers = {
        "conditions": conditional,
        "conflicts": _meaning_conflicts(axes, evidence),
        "corrections": _meaning_corrections(value.get("intent_clauses", []), evidence),
        "constraints": _meaning_constraints(value.get("axis_constraints", [])),
    }
    if any(qualifiers.values()):
        result["qualifiers"] = qualifiers
    return result


def _compact_omissions(value: dict) -> dict:
    assessment = value.get("assessment")
    gaps = assessment.get("gaps", []) if isinstance(assessment, dict) else []
    result = {
        "assessment_gaps": [
            {
                key: row[key]
                for key in (
                    "requirement",
                    "source",
                    "reason",
                    "omitted_count",
                    "truncated_count",
                )
                if key in row
            }
            for row in gaps
            if isinstance(row, dict)
        ]
    }
    for source_key, output_key, fields in (
        (
            "source_library",
            "source_library",
            (
                "status",
                "packet_id",
                "active_path",
                "total_eligible",
                "omitted_count",
                "next_offset",
                "delivery_status",
            ),
        ),
        (
            "source_selection",
            "source_selection",
            (
                "status",
                "strategy",
                "policy_status",
                "native_plan_supported",
                "required_anchor_count",
                "required_window_count",
                "required_windows_complete",
                "required_windows_partial",
                "required_windows_missing",
                "required_lines_omitted",
                "required_acquired_count",
                "required_delivered_count",
                "required_not_acquired_count",
                "required_not_selected_count",
                "required_not_rendered_count",
                "relation_scope",
                "decision",
            ),
        ),
        (
            "genesis",
            "genesis",
            (
                "status",
                "reason",
                "relative_path",
                "sha256",
                "utf8_bytes",
                "automatic_rotation",
            ),
        ),
        (
            "conversation_context",
            "conversation_context",
            (
                "status",
                "caller_identity",
                "selected_section_count",
                "truncated_section_count",
                "relevant_sections_omitted_for_budget",
                "packet_utf8_bytes",
                "packet_sha256",
                "handoff",
            ),
        ),
    ):
        source = value.get(source_key)
        if isinstance(source, dict):
            result[output_key] = {key: source[key] for key in fields if key in source}
            if source_key == "source_selection":
                coverage = source.get("required_window_coverage", {})
                windows = (
                    coverage.get("windows", []) if isinstance(coverage, dict) else []
                )
                incomplete = [
                    row
                    for row in windows
                    if isinstance(row, dict)
                    and row.get("status") in {"partial", "missing"}
                ]
                if incomplete:
                    # Keep actionable source identities in ordinary delivery;
                    # complete bodies and full diagnostics remain on demand.
                    result[output_key]["incomplete_windows"] = [
                        {
                            key: row[key]
                            for key in (
                                "path",
                                "source_sha256",
                                "line_start",
                                "line_end",
                                "role",
                                "status",
                                "required_line_count",
                                "delivered_line_count",
                                "omitted_line_count",
                            )
                            if key in row
                        }
                        for row in incomplete[:8]
                    ]
                    result[output_key]["incomplete_window_count"] = len(incomplete)
                    result[output_key]["incomplete_window_details_omitted"] = max(
                        0, len(incomplete) - 8
                    )
    return result


def _validated_host_packet_cap(
    value: dict, acknowledgement: dict, packet: str, packet_bytes: int
) -> int:
    cap = acknowledgement["effective_configuration"]["max_bytes"]
    if acknowledgement.get("frozen") is not True:
        raise ControllerError("Refusing unfrozen host controls")
    if "delivery_budget" in acknowledgement or "packet_sections" in value:
        from context_controller_contract import validate_packet_sections

        cap = validate_packet_sections(
            packet,
            value.get("packet_sections"),
            acknowledgement.get("delivery_budget"),
            cap,
        )
        from context_controller_contract import digest

        if acknowledgement.get("delivery_budget_id") != digest(
            acknowledgement["delivery_budget"]
        ):
            raise ControllerError("Frozen delivery budget identity differs")
    elif packet_bytes > cap:
        raise ControllerError("Refusing unbounded packet")
    return cap


def _host_stage_timings(value: dict, result: dict) -> list[dict]:
    # Only stage names and durations cross the host boundary. Trace details can
    # contain candidate evidence deliberately rejected by the safe renderer.
    timings = [
        {"stage": row["stage"], "ms": row["ms"]}
        for row in value.get("trace", [])
        if isinstance(row, dict) and "stage" in row and "ms" in row
    ]
    for stage, key in (
        ("personal_context_setup", "personal_context_ms"),
        ("native_startup_wait", "native_startup_wait_ms"),
        ("source_drift_detection", "source_drift_detection_ms"),
        ("source_index_refresh", "source_refresh_ms"),
        ("controller_run_total", "controller_run_total_ms"),
    ):
        if key in result:
            timings.append({"stage": stage, "ms": result[key]})
    if "native_recovery_startup_ms" in result:
        timings.append(
            {
                "stage": "native_process_recovery_startup",
                "ms": result["native_recovery_startup_ms"],
            }
        )
    return timings


def host_run_result(
    value: dict,
    *,
    context_handle: str | None = None,
    response_mode: str = "diagnostic",
) -> dict:
    """Deliver bounded evidence plus compact audit data, or explicit diagnostics.

    Candidate bodies, stage traces and graph/model internals can contain text
    deliberately rejected or clipped by the safe renderer. The Lab retains
    them behind its separate inspection route. Compact ordinary delivery keeps
    the emitted packet and only the controls/provenance needed to assess it.
    """
    if response_mode not in {"compact", "diagnostic"}:
        raise ControllerError("Unsupported host response mode")
    packet = value["packet"]
    acknowledgement = value["effective_configuration_ack"]
    packet_bytes = len(packet.encode("utf-8"))
    cap = _validated_host_packet_cap(value, acknowledgement, packet, packet_bytes)
    acknowledged_handle = acknowledgement.get("context_handle")
    if (
        context_handle is not None
        and acknowledged_handle is not None
        and acknowledged_handle != context_handle
    ):
        raise ControllerError("Controller acknowledged a different host context")
    fields = (
        "schema_version",
        "engine_schema_version",
        "packet",
        "packet_sections",
        "genesis",
        "meaning",
        "assessment",
        "repository_task_context",
        "conversation_context",
        "source_library",
        "source_selection",
        "task_guidance",
        "active_interruption",
        "developer_profile_id",
        "personal_context",
        "effective_configuration_ack",
        "episode_id",
        "learning_capture",
        "learning_capture_ms",
        "learning_model_version",
        "personal_learning_version",
        "policy_version",
        "prepared_methods_version",
        "state_version",
        "model_generation",
        "native_process_id",
        "startup_ms",
        "native_startup_wait_ms",
        "native_process_recovered_before_request",
        "native_recovery_startup_ms",
        "native_recovery_total_ms",
        "learning_preparation_ms",
        "personal_context_ms",
        "source_index_refreshed_after_drift",
        "source_drift_detection_ms",
        "source_refresh_ms",
        "queue_ms",
        "total_ms",
        "controller_run_total_ms",
        "retrieval_end_to_end_ms",
        "retrieval_target_ms",
        "retrieval_target_met",
    )
    result = {key: value[key] for key in fields if key in value}
    retention = (
        controller_retention_status(value) if "engine_request_count" in value else None
    )
    if retention is not None:
        result["retention"] = retention
    if isinstance(result.get("source_library"), dict):
        # The emitted packet holds the bounded path manifest. Keep adapter
        # metadata compact rather than injecting the full map twice.
        result["source_library"] = {
            key: item
            for key, item in result["source_library"].items()
            if key != "allowed_paths" and key != "dependency_manifest"
        }
    result.update(
        {
            "host_response_schema_version": 1,
            "repo_scope": acknowledgement["repo_scope"],
            "request_id": value["request"]["request_id"],
            "delivery": {
                "packet_utf8_bytes": packet_bytes,
                "packet_cap_bytes": cap,
                **(
                    {"sections": value["packet_sections"]}
                    if "packet_sections" in value
                    else {}
                ),
                "packet_sha256": hashlib.sha256(packet.encode("utf-8")).hexdigest(),
                "cap_scope": (
                    "Rendered packet; MCP controls and metadata are additional"
                ),
            },
            "inspection": {
                "route": "Learning Lab lab_get_run",
                "episode_id": value.get("episode_id"),
            },
        }
    )
    result["stage_timings_ms"] = _host_stage_timings(value, result)
    if context_handle is not None:
        result["context_handle"] = context_handle
    if response_mode == "diagnostic":
        result.update(response_mode="diagnostic", success=True)
        return result

    configuration_id = acknowledgement.get("configuration_id")
    if not isinstance(configuration_id, str) or not configuration_id:
        configuration_id = _json_sha256(acknowledgement["effective_configuration"])
    capture = value.get("learning_capture")
    capture = capture if isinstance(capture, dict) else {}
    return {
        "host_response_schema_version": 2,
        "response_mode": "compact",
        "success": True,
        "packet": packet,
        "repo_scope": acknowledgement["repo_scope"],
        "request_id": value["request"]["request_id"],
        "request_sha256": _json_sha256(value["request"]),
        **({"context_handle": context_handle} if context_handle is not None else {}),
        "meaning": _compact_meaning(value.get("meaning")),
        **({"retention": retention} if retention is not None else {}),
        "controls": {
            "frozen": True,
            "configuration_id": configuration_id,
            **{
                key: acknowledgement[key]
                for key in (
                    "delivery_budget",
                    "delivery_budget_id",
                    "continuity_control_source",
                )
                if key in acknowledgement
            },
            **{
                key: acknowledgement[key]
                for key in (
                    "schema_version",
                    "repository_revision",
                    "conversation_revision",
                    "profile",
                )
                if key in acknowledgement
            },
        },
        "learning": {
            "episode_id": value.get("episode_id"),
            "capture_status": (
                "captured" if capture.get("captured") is True else "not_captured"
            ),
            "review_status": (
                "unreviewed" if capture.get("captured") is True else "not_applicable"
            ),
            **{
                key: capture[key]
                for key in ("before_update", "reason", "status")
                if key in capture
            },
        },
        "delivery": {
            "packet_utf8_bytes": packet_bytes,
            "packet_cap_bytes": cap,
            **(
                {"sections": value["packet_sections"]}
                if "packet_sections" in value
                else {}
            ),
            "packet_sha256": hashlib.sha256(packet.encode("utf-8")).hexdigest(),
            "cap_scope": "Rendered packet; compact audit metadata is additional",
            "omissions": {
                **_compact_omissions(value),
                "metadata_groups": [
                    "assessment_details",
                    "configuration_table",
                    "model_versions",
                    "process_identity",
                    "timings",
                ],
            },
            "diagnostic_expansion": {
                "request_field": "response_mode",
                "value": "diagnostic",
            },
        },
        "inspection": {
            "route": "Learning Lab lab_get_run",
            "episode_id": value.get("episode_id"),
        },
    }


_HOST_CONTEXT_LABELS = (
    ("conversation_context", "Relevant conversation context"),
    ("active_task", "Active task context"),
    ("frontier_context", "Current working frontier"),
)


def _canonical_host_text(host_context: dict) -> str:
    """Render the adapter's known foreground/context boundary without parsing prose."""
    pieces = [host_context["current_request"]]
    for key, label in _HOST_CONTEXT_LABELS:
        value = host_context.get(key, "")
        if value.strip():
            pieces.append(f"{label}:\n{value}")
    from context_controller_contract import text_field

    return text_field("\n\n".join(pieces), "current request context", 12000)


def _resolve_host_request_text(turn: dict, text: str):
    from context_controller_contract import text_field, validate_host_context

    legacy_keys = tuple(key for key, _ in _HOST_CONTEXT_LABELS)
    if "host_context" in turn and any(key in turn for key in legacy_keys):
        raise ControllerError("Use host_context or legacy context fields, not both")
    legacy_context = {}
    for key, _ in _HOST_CONTEXT_LABELS:
        if key in turn:
            value = text_field(turn[key], key, 2500, empty=True)
            if value.strip():
                legacy_context[key] = value
    if "host_context" in turn:
        host_context = validate_host_context(turn["host_context"])
        if text not in {
            host_context["current_request"],
            _canonical_host_text(host_context),
        }:
            raise ControllerError(
                "Current request text does not match host foreground "
                "or canonical context"
            )
        # Preserve either supported form exactly after checking its boundary.
        request_text = text
    else:
        host_context = validate_host_context(
            {"current_request": text, **legacy_context}
        )
        request_text = _canonical_host_text(host_context)
        # Even a context-free ordinary turn has a real foreground boundary.
        # Literal heading-like text in the user's question is not a separator.
    return host_context, request_text


def build_host_request(controller, turn: dict) -> dict:
    """Bind host wording and context to the route's validated request contract."""
    allowed = {
        "text",
        "project_purpose",
        "conversation_context",
        "active_task",
        "frontier_context",
        "host_context",
        "observations",
        "constraints",
        "task_id",
        "meaning",
    }
    if not isinstance(turn, dict) or set(turn) - allowed:
        raise ControllerError("Unknown or invalid ordinary-turn request fields")
    repo = getattr(controller, "repo", None)
    if (
        not isinstance(repo, Path)
        or not repo.is_absolute()
        or repo.is_symlink()
        or repo.resolve() != repo
        or not repo.is_dir()
    ):
        raise ControllerError(
            "Ordinary-turn route requires its bound canonical repository"
        )

    from context_controller_contract import text_field, validate_request

    text = text_field(turn.get("text"), "current request", 12000)
    host_context, request_text = _resolve_host_request_text(turn, text)
    request = {
        "schema_version": 1,
        "request_id": "codex-ordinary-" + uuid.uuid4().hex,
        "repo_scope": str(repo),
        "text": request_text,
        "project_purpose": text_field(
            turn.get("project_purpose"), "project purpose", 4000
        ),
        "observations": turn.get("observations", []),
        "constraints": turn.get("constraints", []),
    }
    if host_context is not None:
        request["host_context"] = host_context
    for key in ("task_id", "meaning"):
        if key in turn:
            request[key] = turn[key]
    return validate_request(request)


def _open_host_context(controller, message: dict, continuity_mode: str) -> str:
    if (
        isinstance(controller, LearningLab)
        and not controller.capture_learning
        and continuity_mode == "automatic"
    ):
        opened = controller.dispatch(message, defer_native_readiness=True)
    else:
        opened = controller.dispatch(message)
    handle = opened.get("context_handle")
    if not isinstance(handle, str) or not handle:
        raise ControllerError("Controller did not acknowledge a host context")
    return handle


def _prepare_ordinary_continuity(raw_continuity):
    from anisguard.controller.context_controller import validate_continuity_options

    if (
        isinstance(raw_continuity, dict)
        and "host_handoff_lineage_bound" in raw_continuity
    ):
        raise ControllerError("Handoff lineage must be bound by the host adapter")
    continuity = validate_continuity_options(raw_continuity)
    if "maximum_packet_bytes" not in raw_continuity:
        # Preserve omission so the engine can consume the saved project choice.
        continuity.pop("maximum_packet_bytes")
    return continuity


def _bind_ordinary_handoff_lineage(continuity, host_context, execution):
    handoff_identity_bound = bool(host_context) and (
        execution.get("host_session_id") == continuity.get("current_conversation_id")
        and execution.get("host_turn_id") == continuity.get("current_turn_id")
    )
    if "handoff_request_id" in continuity and not handoff_identity_bound:
        raise ControllerError(
            "Verified handoff identity differs from the current host event"
        )
    parent = continuity.get("parent_conversation_id")
    if (
        handoff_identity_bound
        and continuity["mode"] == "automatic"
        and parent
        and parent != continuity["current_conversation_id"]
    ):
        continuity["host_handoff_lineage_bound"] = True


def _validate_host_turn_scope(controller, repo_scope) -> None:
    # Validate the caller before opening a handle, querying sources or capturing
    # an episode. A globally registered route cannot attest its caller's cwd.
    from context_controller_contract import text_field

    caller_scope = text_field(repo_scope, "caller repo_scope", 2048)
    caller_repo = Path(caller_scope)
    if (
        not caller_repo.is_absolute()
        or caller_repo.is_symlink()
        or not caller_repo.is_dir()
        or str(caller_repo.resolve()) != caller_scope
        or caller_repo.resolve() != controller.repo
    ):
        raise ControllerError("Caller repo_scope does not match the bound repository")


def _bind_host_execution(events, host_context) -> dict:
    execution = events.active
    if execution is None:
        execution = events.begin({"id": None})
    if host_context is not None:
        from context_controller_contract import text_field

        if not isinstance(host_context, dict) or set(host_context) != {
            "session_id",
            "turn_id",
        }:
            raise ControllerError("Host context requires exact session_id and turn_id")
        execution.update(
            {
                "host_session_id": text_field(
                    host_context["session_id"], "host session id", 160
                ),
                "host_turn_id": text_field(
                    host_context["turn_id"], "host turn id", 160
                ),
            }
        )
    return execution


def _open_host_turn(
    controller, arguments, *, binding, continuity_mode, events, execution
):
    handle = arguments.get("context_handle")
    events.start_stage("context_open")
    open_began = time.perf_counter()
    opened_here = handle is None
    if opened_here:
        open_message = {"op": "open", **binding}
        if "developer_profile_id" in arguments:
            open_message["developer_profile_id"] = arguments["developer_profile_id"]
        handle = _open_host_context(controller, open_message, continuity_mode)
    elif not isinstance(handle, str) or not handle:
        raise ControllerError("A valid conversation context handle is required")
    open_ms = (time.perf_counter() - open_began) * 1000
    execution["context_handle"] = handle
    events.emit("context_ready", opened_here=opened_here, context_open_ms=open_ms)
    return handle, opened_here, open_ms


def _emit_completed_host_run(events, value: dict, run_ms: float) -> None:
    if events.stream is not None:
        stages = {row["stage"]: row["ms"] for row in value.get("trace", ())}
        events.emit(
            "controller_run_completed",
            controller_dispatch_ms=run_ms,
            conversation_sample_ms=stages.get("workspace_conversation_context"),
            native_readiness_ms=value.get("startup_ms"),
            native_readiness_wait_ms=value.get("native_startup_wait_ms"),
            source_library_scope_ms=stages.get("source_scope_acquisition"),
            source_refresh_ms=value.get("source_refresh_ms"),
            native_retrieve_render_ms=value.get("retrieval_end_to_end_ms"),
        )


def _record_failed_host_run(controller, events, run_error, close_message):
    # Retain failure-only timing outside the success result contract.
    if events.stage == "controller_dispatch":
        events.failure_diagnostics(controller, run_error, include_native=True)
    else:
        events.failure_diagnostics(controller, run_error)
    if close_message is not None:
        try:
            controller.dispatch(close_message)
        except Exception as close_error:
            raise ControllerError(
                f"Controller run failed ({run_error}); context close also "
                f"failed ({close_error})"
            ) from run_error


def run_current_turn(controller, arguments: dict, events=None) -> dict:
    """Run one host-supplied turn without asking the owner for a second form."""
    began = time.perf_counter()
    allowed = {
        "repo_scope",
        "context_handle",
        "developer_profile_id",
        "host_context",
        "continuity",
        "request",
        "response_mode",
        "turn_override",
        "situation",
    }
    if set(arguments) - allowed:
        raise ControllerError("Unknown ordinary-turn host fields")
    _validate_host_turn_scope(controller, arguments.get("repo_scope"))
    request = build_host_request(controller, arguments.get("request"))
    response_mode = arguments.get("response_mode", "compact")
    if response_mode not in {"compact", "diagnostic"}:
        raise ControllerError("Unsupported host response mode")
    continuity = _prepare_ordinary_continuity(arguments.get("continuity", {}))
    events = events or HostEvents()
    host_context = arguments.get("host_context")
    execution = _bind_host_execution(events, host_context)
    _bind_ordinary_handoff_lineage(continuity, host_context, execution)
    execution["request_id"] = request["request_id"]
    binding = {
        "repo_scope": str(controller.repo),
        "client_id": getattr(controller, "host_client_id", HOST_CLIENT_ID),
    }

    handle, opened_here, open_ms = _open_host_turn(
        controller,
        arguments,
        binding=binding,
        continuity_mode=continuity["mode"],
        events=events,
        execution=execution,
    )
    run_message = {
        "op": "run",
        **binding,
        "context_handle": handle,
        "request": request,
        "continuity": continuity,
    }
    for key in ("turn_override", "situation"):
        if key in arguments:
            run_message[key] = arguments[key]
    if "developer_profile_id" in arguments and not opened_here:
        run_message.setdefault("turn_override", {})["developer_profile_id"] = arguments[
            "developer_profile_id"
        ]
    close_message = {
        "op": "close",
        **binding,
        "context_handle": handle,
    }
    try:
        run_began = time.perf_counter()
        events.start_stage("controller_dispatch")
        events.emit("controller_run_started")
        value = controller.dispatch(run_message)
        run_ms = (time.perf_counter() - run_began) * 1000
        execution["episode_id"] = value.get("episode_id")
        _emit_completed_host_run(events, value, run_ms)
        validation_began = time.perf_counter()
        events.start_stage("packet_validation")
        result = host_run_result(
            value, context_handle=handle, response_mode=response_mode
        )
        result["execution"] = {**execution, "status": "succeeded"}
        if response_mode == "diagnostic":
            result["event_recording"] = events.status()
            result["host_timings_ms"] = {
                "context_open": open_ms,
                "controller_dispatch": run_ms,
                "packet_validation": (time.perf_counter() - validation_began) * 1000,
                "response_preparation": (time.perf_counter() - began) * 1000,
            }
        return result
    except Exception as run_error:
        _record_failed_host_run(
            controller, events, run_error, close_message if opened_here else None
        )
        raise


def preview_host_correction(controller, arguments: dict, *, improvement=False) -> dict:
    repo_scope = arguments["repo_scope"]
    client_id = arguments["client_id"]
    handle = arguments["context_handle"]
    observed = controller.dispatch({**arguments, "op": "lab_get_run"})
    episode = observed.get("episode", {})
    if (
        episode.get("repo_scope") != repo_scope
        or episode.get("client_id") != client_id
        or episode.get("context_handle") != handle
    ):
        raise ControllerError(
            "Correction must target an episode from this exact host conversation"
        )
    preview = controller.dispatch(
        {
            **arguments,
            "op": "lab_improvement_preview" if improvement else "lab_feedback_preview",
        }
    )
    preview_id = preview.get("preview_id")
    if not isinstance(preview_id, str) or not preview_id:
        raise ControllerError("Controller did not acknowledge the correction preview")
    binding = (repo_scope, client_id, handle)
    _PENDING_CORRECTION_PREVIEWS[preview_id] = binding
    _PENDING_CORRECTION_PREVIEWS.move_to_end(preview_id)
    while len(_PENDING_CORRECTION_PREVIEWS) > _MAX_PENDING_CORRECTION_PREVIEWS:
        _PENDING_CORRECTION_PREVIEWS.popitem(last=False)
    return preview


def apply_host_correction(controller, arguments: dict) -> dict:
    if arguments.get("reviewer_kind") != "owner":
        raise ControllerError("Owner approval is required for correction activation")
    preview_id = arguments.get("preview_id")
    expected = (
        arguments.get("repo_scope"),
        arguments.get("client_id"),
        arguments.get("context_handle"),
    )
    if _PENDING_CORRECTION_PREVIEWS.get(preview_id) != expected:
        raise ControllerError(
            "Correction apply requires this host conversation's live preview"
        )
    result = controller.dispatch({**arguments, "op": "lab_feedback_apply"})
    _APPLIED_CORRECTION_PREVIEWS[preview_id] = expected
    _APPLIED_CORRECTION_PREVIEWS.move_to_end(preview_id)
    while len(_APPLIED_CORRECTION_PREVIEWS) > _MAX_PENDING_CORRECTION_PREVIEWS:
        _APPLIED_CORRECTION_PREVIEWS.popitem(last=False)
    _PENDING_CORRECTION_PREVIEWS.pop(preview_id, None)
    return result


def reject_host_correction(controller, arguments: dict) -> dict:
    if arguments.get("reviewer_kind") != "owner":
        raise ControllerError("Owner approval is required for correction rejection")
    identity = arguments.get("preview_id")
    binding = (
        arguments.get("repo_scope"),
        arguments.get("client_id"),
        arguments.get("context_handle"),
    )
    if _PENDING_CORRECTION_PREVIEWS.get(identity) != binding:
        raise ControllerError(
            "Correction rejection requires this host conversation's live preview"
        )
    result = controller.dispatch({**arguments, "op": "lab_feedback_reject"})
    # Retain the bounded binding so a lost response can be retried. The durable
    # rejection still prevents activation of this exact preview.
    return result


def reverse_host_correction(controller, arguments: dict) -> dict:
    if arguments.get("reviewer_kind") != "owner":
        raise ControllerError("Owner approval is required for correction reversal")
    controller.dispatch(
        {
            "op": "inspect",
            "repo_scope": arguments["repo_scope"],
            "client_id": arguments["client_id"],
            "context_handle": arguments["context_handle"],
        }
    )
    result = controller.dispatch({**arguments, "op": "lab_reverse"})
    identity = result.get("preview_id")
    binding = (
        arguments["repo_scope"],
        arguments["client_id"],
        arguments["context_handle"],
    )
    if _APPLIED_CORRECTION_PREVIEWS.get(identity) == binding:
        _PENDING_CORRECTION_PREVIEWS[identity] = binding
        _PENDING_CORRECTION_PREVIEWS.move_to_end(identity)
        while len(_PENDING_CORRECTION_PREVIEWS) > _MAX_PENDING_CORRECTION_PREVIEWS:
            _PENDING_CORRECTION_PREVIEWS.popitem(last=False)
        _APPLIED_CORRECTION_PREVIEWS.pop(identity, None)
    return result


def _invoke_host_tool(controller, message, events):
    events.begin(message)
    params = message.get("params", {})
    name = params.get("name")
    if name not in {tool["name"] for tool in TOOLS}:
        raise ControllerError("Unknown experimental host tool")
    arguments = params.get("arguments", {})
    if not isinstance(arguments, dict):
        raise ControllerError("Tool arguments must be an object")
    return name, arguments, _dispatch_host_tool(controller, name, arguments, events)


def _dispatch_host_review(controller, name, arguments):
    if name == "controller_correction_preview":
        return preview_host_correction(controller, arguments)
    elif name == "controller_improvement_preview":
        return preview_host_correction(controller, arguments, improvement=True)
    elif name == "controller_correction_reject":
        return reject_host_correction(controller, arguments)
    elif name == "controller_review_history":
        return controller.dispatch({**arguments, "op": "lab_review_history"})
    elif name == "controller_correction_apply":
        return apply_host_correction(controller, arguments)
    return reverse_host_correction(controller, arguments)


def _dispatch_host_tool(controller, name, arguments, events):
    if name == "controller_run_turn":
        value = run_current_turn(controller, arguments, events)
    elif name == "controller_task_guidance":
        mode = arguments.get("mode")
        if mode not in ("off", "context", "linear", "inherit"):
            raise ControllerError("Unsupported task guidance mode")
        value = controller.dispatch(
            {
                **{key: arguments[key] for key in COMMON},
                "op": "configure",
                "patch": {"task_guidance": mode},
            }
        )
        value["applied_mode"] = mode
        value["scope"] = "conversation"
    elif name in {
        "controller_correction_preview",
        "controller_improvement_preview",
        "controller_correction_reject",
        "controller_review_history",
        "controller_correction_apply",
        "controller_correction_reverse",
    }:
        value = _dispatch_host_review(controller, name, arguments)
    elif name in {"controller_task_focus", "controller_developer_profile"}:
        host_client_id = getattr(controller, "host_client_id", HOST_CLIENT_ID)
        value = controller.dispatch(
            {
                **arguments,
                "op": name.removeprefix("controller_"),
                "client_id": host_client_id,
            }
        )
    else:
        operation = name.removeprefix("controller_")
        value = controller.dispatch({**arguments, "op": operation})
        if operation == "run":
            value = host_run_result(value, response_mode="diagnostic")
    return value


def respond(controller, message: dict, audit=None, events=None):
    events = events or HostEvents()
    events.active = None
    identity = message.get("id")
    if identity is None:
        return None
    method = message.get("method")
    audit_record = None
    if method == "initialize":
        result = {
            "protocolVersion": "2024-11-05",
            "capabilities": {"tools": {}},
            "instructions": HOST_SERVER_INSTRUCTIONS,
            "serverInfo": {
                "name": "anisguard-experimental-controller-host",
                "version": PRODUCT_VERSION,
            },
        }
    elif method == "ping":
        result = {}
    elif method == "tools/list":
        result = {"tools": TOOLS}
    elif method == "tools/call":
        name, arguments, value = _invoke_host_tool(controller, message, events)
        if audit is not None:
            audit_record = {"tool": name, "arguments": arguments, "result": value}
        result = {
            "content": [{"type": "text", "text": json.dumps(value, allow_nan=False)}],
            "isError": False,
        }
    else:
        return {
            "jsonrpc": "2.0",
            "id": identity,
            "error": {"code": -32601, "message": "Unsupported method"},
        }
    response = {"jsonrpc": "2.0", "id": identity, "result": result}
    if audit_record is not None:
        # Measure the actual tool text and newline-delimited MCP wire response
        # separately from the rendered packet cap, without self-counting fields.
        audit_record["tool_text_utf8_bytes"] = len(
            result["content"][0]["text"].encode("utf-8")
        )
        audit_record["mcp_wire_utf8_bytes"] = len(
            (json.dumps(response, allow_nan=False) + "\n").encode("utf-8")
        )
        audit.write(json.dumps(audit_record, allow_nan=False) + "\n")
        audit.flush()
    return response


def _flush_host_response(response, writer, events):
    serialized_began = time.perf_counter()
    wire = (json.dumps(response, allow_nan=False) + "\n").encode()
    serialization_ms = (time.perf_counter() - serialized_began) * 1000
    delivery_began = time.perf_counter()
    try:
        offset = 0
        while offset < len(wire):
            written = writer.write(wire[offset:])
            if type(written) is not int or not 0 < written <= len(wire) - offset:
                raise OSError("Host transport made no valid write progress")
            offset += written
        writer.flush()
    except OSError:
        events.emit("delivery_failed", wire_bytes=len(wire))
        raise
    if events.active is not None:
        events.emit(
            "response_flushed",
            successful="error" not in response,
            wire_bytes=len(wire),
            serialization_ms=serialization_ms,
            wire_write_flush_ms=(time.perf_counter() - delivery_began) * 1000,
        )


def serve(controller, reader, writer, audit=None, events=None):
    events = HostEvents(events)
    while line := reader.readline(2 * 1024 * 1024 + 1):
        message = None
        events.active = None
        try:
            if len(line) > 2 * 1024 * 1024 or not line.endswith(b"\n"):
                raise ControllerError("Bounded MCP line required")
            message = json.loads(line)
            if not isinstance(message, dict):
                raise ControllerError("MCP message must be an object")
            response = respond(controller, message, audit, events)
        except (ValueError, RuntimeError, OSError, KeyError, TypeError) as error:
            if events.active is not None and "failure_diagnostics" not in events.active:
                events.failure_diagnostics(
                    controller,
                    error,
                    include_native=events.stage
                    in {"context_open", "controller_dispatch"},
                )
            events.emit("invocation_failed", error_type=type(error).__name__)
            response = {
                "jsonrpc": "2.0",
                "id": message.get("id") if isinstance(message, dict) else None,
                "error": {"code": -32602, "message": str(error)},
            }
            if events.active is not None:
                response["error"]["data"] = {"execution": dict(events.active)}
        if response is not None:
            _flush_host_response(response, writer, events)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", type=Path, required=True)
    parser.add_argument("--native", type=Path)
    parser.add_argument("--connect-http")
    parser.add_argument(
        "--client-id",
        help="Explicit host client identity (<client>:<repo-slug>)",
    )
    parser.add_argument(
        "--client",
        help="Client application name used to derive <client>:<repo-slug>",
    )
    parser.add_argument(
        "--no-capture",
        action="store_true",
        help="Skip automatic learning episode capture in this local host process",
    )
    snapshot = parser.add_mutually_exclusive_group()
    snapshot.add_argument(
        "--source-snapshot",
        action="store_true",
        help="Reuse the exact repository's validated native source chunks",
    )
    snapshot.add_argument(
        "--compact-source-snapshot",
        action="store_true",
        help="Reuse the repository's compact source postings when supported",
    )
    parser.add_argument(
        "--audit", type=Path, help="Explicit new review artifact; refuses overwrite"
    )
    parser.add_argument(
        "--events",
        type=Path,
        help=(
            "New repository-local metadata-only execution/delivery log; "
            "refuses overwrite"
        ),
    )
    args = parser.parse_args(argv)
    if args.connect_http and args.native:
        parser.error("Choose a shared Lab or a direct native engine")
    if args.connect_http and args.no_capture:
        parser.error("--no-capture requires a direct local engine")
    snapshot_mode = "compact" if args.compact_source_snapshot else args.source_snapshot
    if snapshot_mode and (args.connect_http or not args.no_capture):
        flag = (
            "--compact-source-snapshot"
            if args.compact_source_snapshot
            else "--source-snapshot"
        )
        parser.error(f"{flag} requires a direct local engine with --no-capture")
    if args.client_id and args.client:
        parser.error("Choose --client-id or --client, not both")
    try:
        resolved_client_id = resolve_host_client_id(
            args.repo.resolve(), client_id=args.client_id, client=args.client
        )
    except ControllerError as exc:
        parser.error(str(exc))
    from context_controller_contract import scoped_path

    event_path = scoped_path(args.repo, str(args.events)) if args.events else None
    controller = (
        HTTPController(args.connect_http, args.repo)
        if args.connect_http
        else LearningLab(
            args.repo,
            args.native,
            capture_learning=not args.no_capture,
            **({"use_source_snapshot": snapshot_mode} if snapshot_mode else {}),
        )
    )
    controller.host_client_id = resolved_client_id
    audit = events = None
    try:
        audit = args.audit.open("x") if args.audit else None
        events = event_path.open("x") if event_path else None
        serve(controller, sys.stdin.buffer, sys.stdout.buffer, audit, events)
    finally:
        controller.close()
        if audit:
            audit.close()
        if events:
            events.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
