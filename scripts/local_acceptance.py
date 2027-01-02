#!/usr/bin/env python3
"""Read-only, machine-local AnisGuard acceptance evidence.

This is intentionally a report, not an installer, optimizer, or client
emulator.  It records what this computer can prove about the packaged/native
runtime and names the two things only a person in a fresh client can prove:
client loading and a user-visible accepted task.

The optional native probe confines its index and global-memory paths to a
temporary directory.  It never prints repository memory or MCP response
content.  It also hashes the known repository memory surfaces before and after
the probe so unexpected state movement is surfaced rather than hidden.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import platform
import re
import shutil
import subprocess
import sys
import tempfile
import threading
from pathlib import Path
from queue import Empty, Queue
from typing import Any

SCRIPT_ROOT = Path(__file__).resolve().parent.parent
LEDGER = json.loads(
    (SCRIPT_ROOT / "capability_ledger.json").read_text(encoding="utf-8")
)
REGISTRY = LEDGER["registry"]
WORKFLOW_CONTRACT = json.loads(
    (SCRIPT_ROOT / "workflow_contract.json").read_text(encoding="utf-8")
)
CONFIG_RELATIVE_PATH = Path(".codex") / "config.toml"
MEMORY_SURFACES = (
    "core_memory.md",
    "episodic_memory.md",
    "archival_memory.md",
    "project_patterns.md",
    "pattern_archive.md",
    "work_journal.md",
)
EXPECTED_NATIVE_MCP_VERSION = REGISTRY["mcp"]["native"]["version"]
EXPECTED_HEALTH_SCHEMA = REGISTRY["schemas"]["memory_health"]
EXPECTED_TIER_MODEL = "3_repository_plus_3_global"
EXPECTED_REPOSITORY_TIERS = ("all", "core", "episodic", "archival", "source")
EXPECTED_GLOBAL_TIERS = ("all", "core", "episodic", "archival")
EXPECTED_RETRIEVAL_MODES = ("adaptive", "lexical", "associative")
EXPECTED_CURRENT_REQUEST_MAXIMUM = LEDGER["memory_policy"]["working_set"][
    "conversation_insight_import"
]["sampling"]["limits"]["maximum_query_characters"]


def _contract_profile(kind: str, profile_id: str) -> dict[str, Any]:
    profiles = (
        WORKFLOW_CONTRACT["profiles"]
        if kind == "workflow"
        else WORKFLOW_CONTRACT["evidence_packet"]["profiles"]
    )
    return next(profile for profile in profiles if profile["id"] == profile_id)


EXPECTED_RESEARCH_PROFILE = _contract_profile("workflow", "research")
EXPECTED_FORENSIC_PROFILE = _contract_profile("evidence", "forensic")


def _file_sha256(path: Path) -> str | None:
    try:
        digest = hashlib.sha256()
        with path.open("rb") as handle:
            while chunk := handle.read(64 * 1024):
                digest.update(chunk)
        return digest.hexdigest()
    except OSError:
        return None


def _memory_surface_hashes(repo_root: Path) -> dict[str, str | None]:
    memory_root = repo_root / ".agents" / "memory"
    result: dict[str, str | None] = {}
    for name in MEMORY_SURFACES:
        path = memory_root / name
        result[name] = _file_sha256(path) if path.is_file() else None
    return result


def _command_version(command: str, arguments: list[str]) -> dict[str, Any]:
    executable = shutil.which(command)
    if not executable:
        return {"state": "unavailable"}
    try:
        completed = subprocess.run(
            [executable, *arguments],
            capture_output=True,
            text=True,
            timeout=8,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return {"state": "unavailable"}
    lines = (completed.stdout or completed.stderr).strip().splitlines()
    return {
        "state": "observed",
        "path": executable,
        "exit_code": completed.returncode,
        "version": lines[0][:240] if lines else "no_version_text",
    }


def _physical_memory_bytes() -> int | None:
    if os.name == "nt":
        try:
            import ctypes

            class MemoryStatus(ctypes.Structure):
                _fields_ = [
                    ("length", ctypes.c_ulong),
                    ("memory_load", ctypes.c_ulong),
                    ("total_physical", ctypes.c_ulonglong),
                    ("available_physical", ctypes.c_ulonglong),
                    ("total_page_file", ctypes.c_ulonglong),
                    ("available_page_file", ctypes.c_ulonglong),
                    ("total_virtual", ctypes.c_ulonglong),
                    ("available_virtual", ctypes.c_ulonglong),
                    ("available_extended_virtual", ctypes.c_ulonglong),
                ]

            status = MemoryStatus()
            status.length = ctypes.sizeof(status)
            if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status)):
                return int(status.total_physical)
        except (AttributeError, OSError):
            return None
        return None
    try:
        return int(os.sysconf("SC_PAGE_SIZE")) * int(os.sysconf("SC_PHYS_PAGES"))
    except (AttributeError, OSError, ValueError):
        return None


def _machine_profile(repo_root: Path) -> dict[str, Any]:
    disk = shutil.disk_usage(repo_root)
    return {
        "operating_system": platform.system(),
        "release": platform.release(),
        "architecture": platform.machine(),
        "logical_cpu_count": os.cpu_count(),
        "physical_memory_bytes": _physical_memory_bytes(),
        "repository_disk_free_bytes": disk.free,
        "tools": {
            "python": _command_version(sys.executable, ["--version"]),
            "node": _command_version("node", ["--version"]),
            "npm": _command_version("npm", ["--version"]),
            "pwsh": _command_version("pwsh", ["--version"]),
            "codex": _command_version("codex", ["--version"]),
        },
    }


def _anisguard_section(raw: str) -> str | None:
    header = re.search(r"(?m)^\s*\[mcp_servers\.anisguard\]\s*$", raw)
    if not header:
        return None
    after_header = raw[header.end() :]
    next_header = re.search(r"(?m)^\s*\[", after_header)
    return after_header[: next_header.start()] if next_header else after_header


def _quoted_setting(section: str, key: str) -> str | None:
    match = re.search(
        rf"(?m)^\s*{re.escape(key)}\s*=\s*(['\"])(?P<value>.*?)\1\s*$",
        section,
    )
    return match.group("value") if match else None


def _config_evidence(repo_root: Path) -> dict[str, Any]:
    expected_command = repo_root / ("gem-core.exe" if os.name == "nt" else "gem-core")
    expected_cwd = repo_root
    candidates = (
        ("project", repo_root / CONFIG_RELATIVE_PATH),
        ("user_host", Path.home() / ".codex" / "config.toml"),
    )
    result: dict[str, Any] = {
        "state": "not_found",
        "relative_path": str(CONFIG_RELATIVE_PATH),
        "expected_command": str(expected_command),
        "expected_cwd": str(expected_cwd),
        "expected_args": ["mcp"],
        "inspected": [str(path) for _, path in candidates],
    }
    for scope, path in candidates:
        try:
            raw = path.read_text(encoding="utf-8")
        except FileNotFoundError:
            continue
        except (OSError, UnicodeDecodeError):
            return {**result, "state": "unreadable", "scope": scope, "path": str(path)}

        section = _anisguard_section(raw)
        if section is None:
            continue
        command = _quoted_setting(section, "command")
        cwd = _quoted_setting(section, "cwd")
        args_match = re.search(r"(?m)^\s*args\s*=\s*\[(?P<value>[^\]]*)\]", section)
        args = args_match.group("value") if args_match else ""
        required_match = re.search(
            r"(?m)^\s*required\s*=\s*(?P<value>true|false)\s*$", section
        )
        required = required_match.group("value") == "true" if required_match else False
        absolute_command = bool(command and Path(command).is_absolute())
        absolute_cwd = bool(cwd and Path(cwd).is_absolute())
        result.update(
            {
                "scope": scope,
                "path": str(path),
                "command": command,
                "cwd": cwd,
                "args_include_mcp": bool(re.search(r"['\"]mcp['\"]", args)),
                "required": required,
                "desktop_safe_absolute_paths": absolute_command and absolute_cwd,
            }
        )
        if (
            absolute_command
            and Path(command).resolve() == expected_command
            and absolute_cwd
            and Path(cwd).resolve() == expected_cwd
            and result["args_include_mcp"]
            and required is False
        ):
            result["state"] = "verified"
        else:
            result["state"] = "not_verified"
        return result
    return result


def _readline_with_timeout(stream: Any, timeout_seconds: float) -> str:
    queue: Queue[str] = Queue(maxsize=1)

    def read_line() -> None:
        queue.put(stream.readline())

    threading.Thread(target=read_line, daemon=True).start()
    try:
        line = queue.get(timeout=timeout_seconds)
    except Empty as exc:
        raise RuntimeError("native MCP response timed out") from exc
    if not line:
        raise RuntimeError("native MCP process closed its protocol stream")
    return line


def _rpc(process: subprocess.Popen[str], payload: dict[str, Any]) -> dict[str, Any]:
    assert process.stdin is not None
    assert process.stdout is not None
    process.stdin.write(json.dumps(payload, separators=(",", ":")) + "\n")
    process.stdin.flush()
    return json.loads(_readline_with_timeout(process.stdout, 12))


def _tool_call(
    process: subprocess.Popen[str],
    request_id: int,
    name: str,
    arguments: dict[str, Any],
) -> dict[str, Any]:
    return _rpc(
        process,
        {
            "jsonrpc": "2.0",
            "id": request_id,
            "method": "tools/call",
            "params": {"name": name, "arguments": arguments},
        },
    )


def _content_json(response: dict[str, Any]) -> dict[str, Any]:
    content = response.get("result", {}).get("content", [])
    if not isinstance(content, list) or not content or not isinstance(content[0], dict):
        raise RuntimeError("native MCP response lacked tool content")
    text = content[0].get("text")
    if not isinstance(text, str):
        raise RuntimeError("native MCP tool content was not text")
    return json.loads(text)


def _content_text(response: dict[str, Any]) -> str:
    content = response.get("result", {}).get("content", [])
    if not isinstance(content, list) or not content or not isinstance(content[0], dict):
        raise RuntimeError("native MCP response lacked tool content")
    text = content[0].get("text")
    if not isinstance(text, str):
        raise RuntimeError("native MCP tool content was not text")
    return text


def _validate_runtime_identities(
    server: dict[str, Any],
    session: dict[str, Any],
    status: dict[str, Any],
    initialize_identity: dict[str, Any] | None,
    expected_repository: Path | None,
) -> None:
    expected_server = {
        "name": REGISTRY["mcp"]["server_name"],
        "version": EXPECTED_NATIVE_MCP_VERSION,
    }
    if server != expected_server:
        raise RuntimeError(
            f"native MCP identity/version mismatch: observed {server!r}, "
            f"expected {expected_server!r}"
        )
    expected_identity = {
        "name": REGISTRY["mcp"]["server_name"],
        "implementation": REGISTRY["mcp"]["native"]["implementation"],
        "version": EXPECTED_NATIVE_MCP_VERSION,
        "product_version": REGISTRY["product"]["version"],
        "mcp_protocol": REGISTRY["mcp"]["protocol"],
        "schemas": REGISTRY["schemas"],
        "build_provenance": REGISTRY["build_provenance"],
        "bound_repository": (
            str(expected_repository) if expected_repository is not None else None
        ),
    }
    if expected_repository is not None:
        observed_identities = {
            "initialize": initialize_identity,
            "begin_session": session.get("server"),
            "get_memory_status": status.get("server"),
        }
        for surface, observed in observed_identities.items():
            if observed != expected_identity:
                raise RuntimeError(
                    f"native {surface} runtime identity drifted: {observed!r}"
                )


def _validate_native_retrieval_schemas(
    by_name: dict[str, Any],
) -> tuple[tuple[str, ...], tuple[str, ...], tuple[str, ...]]:
    try:
        repository_tiers = tuple(
            by_name["query_memory"]["inputSchema"]["properties"]["tier"]["enum"]
        )
        retrieval_modes = tuple(
            by_name["query_memory"]["inputSchema"]["properties"]["retrieval_mode"][
                "enum"
            ]
        )
        global_tiers = tuple(
            by_name["query_global_memory"]["inputSchema"]["properties"]["tier"]["enum"]
        )
    except (KeyError, TypeError) as exc:
        raise RuntimeError("native MCP tier schemas are incomplete") from exc
    if repository_tiers != EXPECTED_REPOSITORY_TIERS:
        raise RuntimeError(f"repository tier filter drifted: {repository_tiers!r}")
    if global_tiers != EXPECTED_GLOBAL_TIERS:
        raise RuntimeError(f"global tier filter drifted: {global_tiers!r}")
    if retrieval_modes != EXPECTED_RETRIEVAL_MODES:
        raise RuntimeError(f"repository retrieval modes drifted: {retrieval_modes!r}")
    if "get_workflow_profile" not in by_name:
        raise RuntimeError("native workflow profile tool is missing")
    if "get_global_context" not in by_name:
        raise RuntimeError("native typed global-context tool is missing")
    begin_properties = (
        by_name.get("begin_session", {}).get("inputSchema", {}).get("properties", {})
    )
    if set(begin_properties) != {"repo_scope", "current_request"}:
        raise RuntimeError("native conversation-aware begin_session schema is missing")
    if (
        begin_properties["current_request"].get("maxLength")
        != EXPECTED_CURRENT_REQUEST_MAXIMUM
    ):
        raise RuntimeError("native current_request generated limit drifted")
    return repository_tiers, global_tiers, retrieval_modes


def _validate_native_hela_schemas(by_name: dict[str, Any]) -> None:
    required_lifecycle_tools = {
        "inspect_hela_lifecycle",
        "review_hela_lifecycle",
        "reverse_hela_lifecycle",
    }
    if not required_lifecycle_tools.issubset(by_name):
        raise RuntimeError("native HeLa lifecycle tool surface is incomplete")
    decisions = tuple(
        by_name["review_hela_lifecycle"]["inputSchema"]["properties"]["decision"][
            "enum"
        ]
    )
    if decisions != ("retire", "reactivate"):
        raise RuntimeError(f"HeLa lifecycle review schema drifted: {decisions!r}")
    required_consolidation_tools = {
        "inspect_hela_consolidations",
        "propose_hela_consolidation",
        "review_hela_consolidation",
        "reverse_hela_consolidation",
    }
    if not required_consolidation_tools.issubset(by_name):
        raise RuntimeError("native HeLa consolidation tool surface is incomplete")
    targets = tuple(
        by_name["propose_hela_consolidation"]["inputSchema"]["properties"]["target"][
            "enum"
        ]
    )
    if targets != ("core", "project_pattern"):
        raise RuntimeError(f"HeLa consolidation target schema drifted: {targets!r}")
    consolidation_decisions = tuple(
        by_name["review_hela_consolidation"]["inputSchema"]["properties"]["decision"][
            "enum"
        ]
    )
    if consolidation_decisions != ("approve", "reject"):
        raise RuntimeError(
            f"HeLa consolidation review schema drifted: {consolidation_decisions!r}"
        )


def _validate_native_session_context(
    session: dict[str, Any], expected_repository: Path | None
) -> tuple[dict[str, Any], dict[str, Any], dict[str, Any]]:
    if session.get("session_storage") != "none":
        raise RuntimeError("begin_session unexpectedly stores session content")
    conversation_context = session.get("conversation_context", {})
    conversation_packet = conversation_context.get("packet", {})
    conversation_boundary = conversation_packet.get("memory_boundary", {})
    if expected_repository is not None:
        if (
            conversation_context.get("status") != "available"
            or conversation_context.get("retrieval_performed") is not True
            or conversation_context.get("query_source") != "caller_current_request"
            or conversation_context.get("query_text_stored") is not False
            or conversation_context.get("native_composition")
            != "python_sidecar_exact_scope"
            or conversation_packet.get("repo_scope") != str(expected_repository)
            or conversation_boundary.get("durable_memory_written") is not False
            or conversation_boundary.get("original_sources_mutated") is not False
            or conversation_boundary.get("output_persisted") is not False
        ):
            raise RuntimeError("native conversation-context composition is incomplete")
    global_context = session.get("global_context", {})
    if (
        global_context.get("mode") != "session_bootstrap"
        or global_context.get("retrieval_performed") is not True
        or global_context.get("repository_memory_queried") is not False
        or not global_context.get("records")
    ):
        raise RuntimeError("native typed session-bootstrap contract is incomplete")
    if (
        global_context.get("policy", {})
        .get("enforcement", {})
        .get("spawn_interception")
        is not False
    ):
        raise RuntimeError("native global-context host boundary drifted")
    return conversation_context, conversation_packet, global_context


def _validate_native_tier_health(status: dict[str, Any]) -> None:
    if status.get("health_schema") != EXPECTED_HEALTH_SCHEMA:
        raise RuntimeError(
            f"native health schema drifted: {status.get('health_schema')!r}"
        )
    if status.get("tier_model") != EXPECTED_TIER_MODEL:
        raise RuntimeError(f"native tier model drifted: {status.get('tier_model')!r}")
    if set(status.get("repository_tiers", {})) != {"core", "episodic", "archival"}:
        raise RuntimeError("native repository tier health is incomplete")
    if set(status.get("global_tiers", {})) != {
        "global_core",
        "global_episodic",
        "global_archival",
    }:
        raise RuntimeError("native global tier health is incomplete")
    auxiliary = status.get("auxiliary_surfaces", {})
    if set(auxiliary) != {"work_journal", "project_patterns", "pattern_archive"}:
        raise RuntimeError("native auxiliary lifecycle accounting is incomplete")
    if any(surface.get("tier") is not False for surface in auxiliary.values()):
        raise RuntimeError("an auxiliary lifecycle file was misreported as a tier")


def _validate_native_hela_state(status: dict[str, Any]) -> dict[str, Any]:
    association = status.get("association_memory", {})
    if association.get("tier") is not False or association.get("mode") != "learn":
        raise RuntimeError("native HeLa generated-state boundary is incomplete")
    if (
        association.get("association_retrieval_enabled") is not True
        or association.get("learning_enabled") is not True
        or association.get("learning_reason") != "enabled_process_mode_learn"
    ):
        raise RuntimeError("native HeLa process learning reason is incomplete")
    if association.get("records_query_text") is not False:
        raise RuntimeError("native HeLa state privacy contract is incomplete")
    if association.get("retirement_policy") != "reviewed_reversible_generated_state":
        raise RuntimeError("native HeLa retirement boundary is incomplete")
    if association.get("retention_profile") != "long_rotation":
        raise RuntimeError("native HeLa retention profile is not long_rotation")
    consolidation = status.get("hela_consolidation", {})
    if consolidation.get("promotion_automatic") is not False:
        raise RuntimeError("native HeLa consolidation review boundary is incomplete")
    return association


def _validate_native_research_workflow(workflow: dict[str, Any]) -> None:
    if workflow.get("schema") != WORKFLOW_CONTRACT["schema_version"]:
        raise RuntimeError("native workflow schema drifted")
    if (
        workflow.get("depth") != EXPECTED_RESEARCH_PROFILE["preset_value"]
        or workflow.get("profile", {}).get("id") != "research"
        or workflow.get("effective", {}).get("retrieval_mode") != "associative"
        or workflow.get("source") != "repository_shield_config"
        or workflow.get("mutation_permission") != "independent_owner_control"
    ):
        raise RuntimeError("native Research workflow resolution drifted")
    expected_settings = EXPECTED_RESEARCH_PROFILE["settings"]
    for key, value in expected_settings.items():
        if workflow.get("effective", {}).get(key) != value:
            raise RuntimeError(f"native Research control drifted: {key}")
    if workflow.get("process_retrieval", {}) != {
        "configured_mode": "learn",
        "observed_mode": "learn",
        "matches_config": True,
        "restart_required": False,
        "association_retrieval_enabled": True,
        "learning_enabled": True,
        "learning_reason": "enabled_process_mode_learn",
    }:
        raise RuntimeError("native Research HeLa process status drifted")


def _validate_native_evidence_budget(
    session: dict[str, Any],
    status: dict[str, Any],
    workflow_report: dict[str, Any],
) -> None:
    workflow = workflow_report["workflow"]
    evidence_packet = workflow_report["evidence_packet"]
    if (
        evidence_packet.get("percent") != 100
        or evidence_packet.get("profile", {}).get("id") != "forensic"
        or evidence_packet.get("max_bytes") != EXPECTED_FORENSIC_PROFILE["max_bytes"]
        or evidence_packet.get("max_response_bytes")
        != EXPECTED_FORENSIC_PROFILE["max_bytes"]
        + WORKFLOW_CONTRACT["evidence_packet"]["outer_envelope_allowance_bytes"]
    ):
        raise RuntimeError("native Forensic evidence budget drifted")
    for surface_name, surface in (("begin_session", session), ("status", status)):
        if surface.get("workflow") != workflow:
            raise RuntimeError(f"native {surface_name} workflow report drifted")
        if surface.get("evidence_packet") != evidence_packet:
            raise RuntimeError(f"native {surface_name} evidence budget report drifted")
    if session.get("evidence_packet_max_bytes") != evidence_packet.get("max_bytes"):
        raise RuntimeError("begin_session compatibility evidence cap drifted")
    separation = workflow_report.get("separation", {})
    if (
        separation.get("evidence_depth_independent") is not True
        or separation.get("mutation_permission_independent") is not True
    ):
        raise RuntimeError("workflow separation contract is incomplete")


def _validate_native_workflow_report(
    session: dict[str, Any],
    status: dict[str, Any],
    workflow_report: dict[str, Any] | None,
) -> dict[str, Any]:
    if not isinstance(workflow_report, dict):
        raise RuntimeError("native workflow profile report is missing")
    workflow = workflow_report.get("workflow")
    evidence_packet = workflow_report.get("evidence_packet")
    if not isinstance(workflow, dict) or not isinstance(evidence_packet, dict):
        raise RuntimeError("native workflow/evidence report is incomplete")
    _validate_native_research_workflow(workflow)
    _validate_native_evidence_budget(session, status, workflow_report)
    return {
        "workflow_schema": workflow["schema"],
        "workflow_profile": workflow["profile"]["id"],
        "workflow_depth": workflow["depth"],
        "workflow_source": workflow["source"],
        "hela_process_mode": workflow["effective"]["hela_process_mode"],
        "hela_process_matches_config": workflow["process_retrieval"]["matches_config"],
        "evidence_profile": evidence_packet["profile"]["id"],
        "evidence_packet_max_bytes": evidence_packet["max_bytes"],
        "evidence_response_max_bytes": evidence_packet["max_response_bytes"],
    }


def _validate_native_contract(
    server: dict[str, Any],
    tools: list[dict[str, Any]],
    session: dict[str, Any],
    status: dict[str, Any],
    initialize_identity: dict[str, Any] | None = None,
    expected_repository: Path | None = None,
    workflow_report: dict[str, Any] | None = None,
) -> dict[str, Any]:
    _validate_runtime_identities(
        server, session, status, initialize_identity, expected_repository
    )
    by_name = {tool.get("name"): tool for tool in tools if isinstance(tool, dict)}
    repository_tiers, global_tiers, retrieval_modes = (
        _validate_native_retrieval_schemas(by_name)
    )
    _validate_native_hela_schemas(by_name)
    conversation_context, conversation_packet, global_context = (
        _validate_native_session_context(session, expected_repository)
    )
    _validate_native_tier_health(status)
    association = _validate_native_hela_state(status)
    workflow_evidence: dict[str, Any] = {}
    if expected_repository is not None:
        workflow_evidence = _validate_native_workflow_report(
            session, status, workflow_report
        )
    return {
        "server_version": EXPECTED_NATIVE_MCP_VERSION,
        "health_schema": EXPECTED_HEALTH_SCHEMA,
        "tier_model": EXPECTED_TIER_MODEL,
        "repository_tier_filters": list(repository_tiers),
        "global_tier_filters": list(global_tiers),
        "global_context_mode": global_context.get("mode"),
        "global_context_delivery": global_context.get("delivery"),
        "global_context_typed_records": "verified",
        "global_context_repository_memory_queried": False,
        "global_context_host_invocation": "instruction_guided_unverified",
        "conversation_context_status": conversation_context.get("status"),
        "conversation_context_query_source": conversation_context.get("query_source"),
        "conversation_context_native_composition": conversation_context.get(
            "native_composition"
        ),
        "conversation_context_source_count": conversation_packet.get("source_count"),
        "conversation_context_selected_sections": conversation_packet.get(
            "selected_section_count"
        ),
        "conversation_context_client_loaded": "not_tested",
        "conversation_context_behavior_accepted": "not_tested",
        "retrieval_modes": list(retrieval_modes),
        "association_state": association.get("state"),
        "retention_profile": association.get("retention_profile"),
        **workflow_evidence,
    }


def _native_binary(repo_root: Path) -> Path:
    return repo_root / ("gem-core.exe" if os.name == "nt" else "gem-core")


def _validate_source_tier_probe(local_text: str) -> None:
    if (
        "probe-local-source-marker" not in local_text
        or "probe-local-core-marker" in local_text
        or "probe-global-core-marker" in local_text
    ):
        raise RuntimeError("repository source tier filtering/provenance failed")


def _validate_research_probe(research_bytes: int, research_limit: int) -> None:
    if research_bytes <= 4600:
        raise RuntimeError(
            "Research evidence response did not exceed the former 4.6KB ceiling"
        )
    if research_bytes > research_limit:
        raise RuntimeError("Research evidence response exceeded its native cap")


def _validate_global_core_probe(global_text: str) -> None:
    if (
        "probe-global-core-marker" not in global_text
        or "global_core.md" not in global_text
        or "global_episodic.md" in global_text
        or "global_archival.md" in global_text
        or "probe-local-source-marker" in global_text
    ):
        raise RuntimeError("global core tier filtering/provenance failed")


def _validate_scope_rejection_probe(rejection_text: str) -> None:
    if "does not match" not in rejection_text:
        raise RuntimeError("out-of-repository scope was not rejected")


def _validate_hela_retrieval_probe(lexical_hela: str, associative_hela: str) -> None:
    if "hela_associated.py" in lexical_hela:
        raise RuntimeError("lexical baseline promoted associative evidence")
    if (
        "hela_associated.py" not in associative_hela
        or "retrieval path associative" not in associative_hela
        or "activated by" not in associative_hela
        or "source=explicit_query" not in associative_hela
        or "learning=persisted" not in associative_hela
        or "reason=process_mode_learn" not in associative_hela
    ):
        raise RuntimeError("HeLa dual-path promotion/provenance/policy report failed")


def _validate_hela_learning_probe(learned_status: dict[str, Any]) -> None:
    if learned_status.get("nodes", 0) < 2 or learned_status.get("edges", 0) < 1:
        raise RuntimeError("HeLa co-activation state did not learn")
    if (
        learned_status.get("learning_enabled") is not True
        or learned_status.get("learning_reason") != "enabled_process_mode_learn"
    ):
        raise RuntimeError("HeLa learning reason was not reported")


def _validate_hela_lifecycle_probe(lifecycle: dict[str, Any]) -> None:
    if (
        lifecycle.get("schema") != 2
        or lifecycle.get("retention_profile") != "long_rotation"
        or lifecycle.get("retention_by_evidence_type", {})
        .get("repository_evidence", {})
        .get("minimum_age_days")
        != 180
        or lifecycle.get("retention_by_evidence_type", {})
        .get("core", {})
        .get("protected")
        is not True
        or lifecycle.get("generated_state_only") is not True
        or lifecycle.get("underlying_evidence_deleted") is not False
        or lifecycle.get("semantic_promotion_automatic") is not False
    ):
        raise RuntimeError("HeLa lifecycle inspection boundary is incomplete")
    if lifecycle.get("hub_candidate_count", 0) < 1:
        raise RuntimeError("HeLa consolidation acceptance hub was not learned")


def _validate_hela_proposal_probe(
    proposal: dict[str, Any], consolidation: dict[str, Any]
) -> None:
    if (
        proposal.get("promotion_automatic") is not False
        or consolidation.get("pending_review") != 1
    ):
        raise RuntimeError("HeLa consolidation proposal bypassed review")


def _validate_hela_approval_probe(
    proposal: dict[str, Any], approval: dict[str, Any], core_text: str
) -> None:
    if (
        approval.get("sha256_bound") is not True
        or proposal["candidate_id"] not in core_text
    ):
        raise RuntimeError("reviewed HeLa promotion was not receipt-bound")


def _validate_hela_reversal_probe(
    reversal: dict[str, Any], core_before: bytes, core_after: bytes
) -> None:
    if (
        reversal.get("displaced_bytes_preserved") is not True
        or core_after != core_before
    ):
        raise RuntimeError("HeLa consolidation reverse did not restore exact bytes")


def _validate_hela_serialization_probe(serialized_state: str) -> None:
    if (
        "bridge calibration" in serialized_state
        or "orion destination" in serialized_state
    ):
        raise RuntimeError("HeLa state recorded raw query text")


def _native_probe(repo_root: Path) -> dict[str, Any]:
    binary = _native_binary(repo_root)
    result: dict[str, Any] = {
        "state": "not_tested",
        "binary": binary.name,
        "binary_sha256": _file_sha256(binary) if binary.is_file() else None,
        "process": "not_tested",
        "protocol": "not_tested",
        "scope_rejection": "not_tested",
        "repository_memory": "not_checked",
    }
    if not binary.is_file():
        result["state"] = "native_binary_not_found"
        return result

    before = _memory_surface_hashes(repo_root)
    with tempfile.TemporaryDirectory(prefix="anisguard-local-acceptance-") as temporary:
        temporary_root = Path(temporary)
        probe_repo = temporary_root / "probe-repository"
        probe_memory = probe_repo / ".agents" / "memory"
        probe_memory.mkdir(parents=True)
        (probe_memory / "core_memory.md").write_text(
            "# Core Memory\n\n- Local acceptance core: probe-local-core-marker.\n",
            encoding="utf-8",
        )
        (probe_memory / "episodic_memory.md").write_text(
            "# Episodic Memory\n\n## Episodes\n", encoding="utf-8"
        )
        (probe_memory / "archival_memory.md").write_text(
            "# Archival Memory\n", encoding="utf-8"
        )
        (probe_memory / "project_patterns.md").write_text(
            "# Project Patterns\n", encoding="utf-8"
        )
        (probe_memory / "pattern_archive.md").write_text(
            "# Pattern Archive\n", encoding="utf-8"
        )
        (probe_repo / ".agents" / "shield_config.json").write_text(
            json.dumps(
                {
                    "context_limit_percent": 100,
                    "workflow_depth": 90,
                    "global_context_mode": "session_bootstrap",
                }
            ),
            encoding="utf-8",
        )
        (probe_repo / "probe.py").write_text(
            "PROBE_SOURCE = 'probe-local-source-marker'\n", encoding="utf-8"
        )
        (probe_repo / "hela_cue.py").write_text(
            "def orion_destination():\n    return 'bridge calibration target'\n",
            encoding="utf-8",
        )
        (probe_repo / "hela_associated.py").write_text(
            "def hidden_route():\n    return 'bridge calibration hidden evidence'\n",
            encoding="utf-8",
        )
        (probe_repo / "hela_associated_b.py").write_text(
            "def alternate_route():\n"
            "    return 'bridge calibration secondary evidence'\n",
            encoding="utf-8",
        )
        for file_number in range(12):
            lines = [
                (
                    f"def research_depth_marker_{file_number}_{line_number}(): "
                    "return 'research depth marker bounded acceptance evidence "
                    f"file {file_number} line {line_number}'"
                )
                for line_number in range(180)
            ]
            (probe_repo / f"research_depth_{file_number:02d}.py").write_text(
                "\n".join(lines) + "\n", encoding="utf-8"
            )
        foreign = temporary_root / "outside-repository"
        foreign.mkdir()
        global_memory = temporary_root / "global-memory"
        global_memory.mkdir()
        (global_memory / "global_core.md").write_text(
            "# Global Core\n\n"
            "### Global Context acceptance-practice\n"
            "- Context-Type: operating_playbook\n"
            "- Scope: system_workflow\n"
            "- Status: active\n"
            "- Summary: Shared acceptance probe-global-core-marker.\n"
            "- Observed-at: 2026-08-31T00:00:00Z\n"
            "- Source: local_acceptance\n"
            "- Confidence: verified\n",
            encoding="utf-8",
        )
        (global_memory / "global_episodic.md").write_text(
            "# Global Episodic\n\n"
            "### Global Context acceptance-change\n"
            "- Context-Type: system_change\n"
            "- Scope: system_workflow\n"
            "- Status: active\n"
            "- Summary: Shared episode probe-global-episode-marker.\n"
            "- Observed-at: 2026-08-30T00:00:00Z\n"
            "- Source: local_acceptance\n"
            "- Confidence: verified\n",
            encoding="utf-8",
        )
        (global_memory / "global_archival.md").write_text(
            "# Global Archival\n\n"
            "### Global Context retired-acceptance\n"
            "- Context-Type: operating_playbook\n"
            "- Scope: system_workflow\n"
            "- Status: retired\n"
            "- Summary: Shared archive probe-global-archive-marker.\n"
            "- Observed-at: 2026-08-29T00:00:00Z\n"
            "- Source: local_acceptance\n"
            "- Confidence: verified\n",
            encoding="utf-8",
        )
        environment = dict(os.environ)
        hela_state_path = probe_repo / ".agents" / "anisguard-hela-state-v2.txt"
        environment.update(
            {
                "ANISGUARD_REPO_ROOT": str(probe_repo),
                "ANISGUARD_GLOBAL_MEMORY_ROOT": str(global_memory),
                "GEM_CORE_INDEX_PATH": str(temporary_root / "acceptance-index.bin"),
                "ANISGUARD_HELA_STATE_PATH": str(hela_state_path),
                "ANISGUARD_HELA_MODE": "learn",
                "ANISGUARD_HELA_RETENTION_PROFILE": "long_rotation",
                "ANISGUARD_MCP_PROFILE": "full",
            }
        )
        process: subprocess.Popen[str] | None = None
        try:
            process = subprocess.Popen(
                [str(binary), "mcp"],
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                cwd=probe_repo,
                env=environment,
            )
            # Process observation and protocol acceptance are separate evidence.
            # Once Popen succeeds, a later identity/schema failure must not be
            # rewritten as though the native executable never started.
            result["process"] = "observed_transient_local_native_process"
            initialized = _rpc(
                process,
                {
                    "jsonrpc": "2.0",
                    "id": 1,
                    "method": "initialize",
                    "params": {
                        "protocolVersion": "2025-06-18",
                        "capabilities": {},
                        "clientInfo": {
                            "name": "anisguard-local-acceptance",
                            "version": "1",
                        },
                    },
                },
            )
            server = initialized.get("result", {}).get("serverInfo", {})
            initialize_identity = (
                initialized.get("result", {})
                .get("capabilities", {})
                .get("experimental", {})
                .get("anisguard")
            )
            assert process.stdin is not None
            process.stdin.write(
                json.dumps(
                    {
                        "jsonrpc": "2.0",
                        "method": "notifications/initialized",
                        "params": {},
                    }
                )
                + "\n"
            )
            process.stdin.flush()

            listed = _rpc(
                process,
                {"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}},
            )
            tools = listed.get("result", {}).get("tools", [])

            session = _content_json(
                _tool_call(
                    process,
                    3,
                    "begin_session",
                    {
                        "repo_scope": str(probe_repo),
                        "current_request": "local acceptance conversation context",
                    },
                )
            )
            status = _content_json(
                _tool_call(
                    process, 4, "get_memory_status", {"repo_scope": str(probe_repo)}
                )
            )
            workflow_report = _content_json(
                _tool_call(
                    process,
                    22,
                    "get_workflow_profile",
                    {"repo_scope": str(probe_repo)},
                )
            )
            contract = _validate_native_contract(
                server,
                tools,
                session,
                status,
                initialize_identity,
                probe_repo,
                workflow_report,
            )
            local_query = _tool_call(
                process,
                5,
                "query_memory",
                {
                    "repo_scope": str(probe_repo),
                    "query": "probe local source marker",
                    "tier": "source",
                    "retrieval_mode": "lexical",
                },
            )
            local_text = _content_text(local_query)
            _validate_source_tier_probe(local_text)
            research_query = _tool_call(
                process,
                23,
                "query_memory",
                {
                    "repo_scope": str(probe_repo),
                    "query": "research depth marker bounded acceptance evidence",
                    "tier": "source",
                    "retrieval_mode": "lexical",
                },
            )
            research_text = _content_text(research_query)
            research_bytes = len(research_text.encode("utf-8"))
            research_limit = workflow_report["evidence_packet"]["max_response_bytes"]
            _validate_research_probe(research_bytes, research_limit)
            global_query = _tool_call(
                process,
                6,
                "query_global_memory",
                {
                    "repo_scope": str(probe_repo),
                    "query": "shared acceptance marker",
                    "tier": "core",
                },
            )
            global_text = _content_text(global_query)
            _validate_global_core_probe(global_text)
            rejected = _tool_call(
                process,
                7,
                "query_memory",
                {"repo_scope": str(foreign), "query": "must reject foreign scope"},
            )
            rejection_text = _content_text(rejected)
            _validate_scope_rejection_probe(rejection_text)
            for request_id in range(8, 14):
                _tool_call(
                    process,
                    request_id,
                    "query_memory",
                    {
                        "repo_scope": str(probe_repo),
                        "query": "bridge calibration",
                        "tier": "source",
                        "retrieval_mode": "associative",
                    },
                )
            lexical_heLa = _content_text(
                _tool_call(
                    process,
                    14,
                    "query_memory",
                    {
                        "repo_scope": str(probe_repo),
                        "query": "orion destination",
                        "tier": "source",
                        "retrieval_mode": "lexical",
                    },
                )
            )
            associative_heLa = _content_text(
                _tool_call(
                    process,
                    15,
                    "query_memory",
                    {
                        "repo_scope": str(probe_repo),
                        "query": "orion destination",
                        "tier": "source",
                        "retrieval_mode": "associative",
                    },
                )
            )
            _validate_hela_retrieval_probe(lexical_heLa, associative_heLa)
            learned_status = _content_json(
                _tool_call(
                    process, 16, "get_memory_status", {"repo_scope": str(probe_repo)}
                )
            )["association_memory"]
            _validate_hela_learning_probe(learned_status)
            lifecycle = _content_json(
                _tool_call(
                    process,
                    17,
                    "inspect_hela_lifecycle",
                    {"repo_scope": str(probe_repo)},
                )
            )
            _validate_hela_lifecycle_probe(lifecycle)
            core_path = probe_memory / "core_memory.md"
            core_before = core_path.read_bytes()
            proposal = _content_json(
                _tool_call(
                    process,
                    18,
                    "propose_hela_consolidation",
                    {
                        "repo_scope": str(probe_repo),
                        "hub_node_id": lifecycle["hub_candidates"][0]["node_id"],
                        "target": "core",
                        "summary": (
                            "Acceptance bridge routes share stable repository evidence"
                        ),
                        "evidence": "one hub and two active provenance-bound neighbors",
                        "confidence": "verified",
                    },
                )
            )
            consolidation = _content_json(
                _tool_call(
                    process,
                    19,
                    "inspect_hela_consolidations",
                    {"repo_scope": str(probe_repo)},
                )
            )
            _validate_hela_proposal_probe(proposal, consolidation)
            approval = _content_json(
                _tool_call(
                    process,
                    20,
                    "review_hela_consolidation",
                    {
                        "repo_scope": str(probe_repo),
                        "candidate_id": proposal["candidate_id"],
                        "decision": "approve",
                    },
                )
            )
            _validate_hela_approval_probe(
                proposal, approval, core_path.read_text(encoding="utf-8")
            )
            reversal = _content_json(
                _tool_call(
                    process,
                    21,
                    "reverse_hela_consolidation",
                    {
                        "repo_scope": str(probe_repo),
                        "receipt_id": approval["receipt_id"],
                    },
                )
            )
            _validate_hela_reversal_probe(reversal, core_before, core_path.read_bytes())
            serialized_state = hela_state_path.read_text(encoding="utf-8")
            _validate_hela_serialization_probe(serialized_state)
            result.update(
                {
                    "state": "verified",
                    "process": "observed_transient_local_native_process",
                    "protocol": "verified",
                    "scope_rejection": "verified",
                    **contract,
                    "source_tier_excludes_memory": "verified",
                    "global_core_provenance": "verified_global_core_only",
                    "query_response_body": "not_recorded",
                    "hela_dual_path": "verified",
                    "hela_automatic_coactivation": "verified",
                    "hela_lifecycle_inspection": "verified",
                    "hela_retirement_policy": "reviewed_reversible_generated_state",
                    "hela_retention_profile": "long_rotation",
                    "hela_consolidation": "behavior_verified",
                    "hela_state_records_query_text": False,
                    "research_evidence_response_bytes": research_bytes,
                    "former_evidence_ceiling_exceeded": "verified",
                }
            )
        except (OSError, RuntimeError, ValueError, json.JSONDecodeError) as exc:
            result.update(
                {
                    "state": "not_verified",
                    "process": (
                        result["process"]
                        if process is not None
                        else "failed_to_start_or_not_observed"
                    ),
                    "protocol": "not_verified",
                    "scope_rejection": "not_verified",
                    "error": str(exc)[:240],
                }
            )
        finally:
            if process is not None:
                if process.stdin:
                    process.stdin.close()
                try:
                    process.wait(timeout=8)
                except subprocess.TimeoutExpired:
                    process.terminate()
                    process.wait(timeout=8)

    after = _memory_surface_hashes(repo_root)
    result["repository_memory"] = (
        "unchanged" if before == after else "changed_during_probe"
    )
    return result


def build_report(repo_root: Path, native_probe: bool) -> dict[str, Any]:
    repo_root = repo_root.resolve()
    config = _config_evidence(repo_root)
    native = (
        _native_probe(repo_root)
        if native_probe
        else {
            "state": "not_tested",
            "process": "not_tested_run_with_native_probe",
            "protocol": "not_tested_run_with_native_probe",
            "scope_rejection": "not_tested_run_with_native_probe",
            "repository_memory": "not_checked",
        }
    )
    return {
        "schema": 2,
        "purpose": "local_machine_acceptance_evidence",
        "read_only": True,
        "repository": {"path": str(repo_root), "exists": repo_root.is_dir()},
        "machine": _machine_profile(repo_root),
        "evidence": {
            "configured": config,
            "process": {"state": native["process"]},
            "protocol": {
                "state": native["protocol"],
                "scope_rejection": native["scope_rejection"],
            },
            "client_loaded": {
                "state": "not_tested",
                "reason": "requires_a_fresh_trusted_client_session",
            },
            "behavior_accepted": {
                "state": "not_tested",
                "reason": "requires_a_user_visible_task_in_that_fresh_client",
            },
        },
        "native_probe": native,
        "next_manual_step": (
            "Open a fresh trusted Codex, Antigravity, or VS Code client in this exact "
            "repository. Confirm the AnisGuard tools appear, then run begin_session, "
            "get_memory_status, one bounded query_memory call, and an "
            "out-of-repository rejection."
        ),
    }


def _strict_failures(report: dict[str, Any], native_probe_requested: bool) -> list[str]:
    failures: list[str] = []
    if report["evidence"]["configured"]["state"] not in {"verified", "not_found"}:
        failures.append("effective Codex MCP configuration is not verified")
    if not native_probe_requested:
        failures.append("native probe was not requested")
    elif report["evidence"]["protocol"]["state"] != "verified":
        failures.append("native MCP protocol probe did not verify")
    if report["native_probe"].get("repository_memory") == "changed_during_probe":
        failures.append(
            "repository memory changed during the supposedly read-only probe"
        )
    return failures


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--repo-root",
        type=Path,
        default=SCRIPT_ROOT,
        help=(
            "AnisGuard source or extracted release root "
            "(default: this script's repository)"
        ),
    )
    parser.add_argument(
        "--native-probe",
        action="store_true",
        help=(
            "start a transient native MCP process with temporary "
            "index/global-memory paths"
        ),
    )
    parser.add_argument(
        "--strict",
        action="store_true",
        help=(
            "exit non-zero when configuration/native protocol evidence is missing "
            "or memory changes"
        ),
    )
    args = parser.parse_args()
    report = build_report(args.repo_root, args.native_probe)
    print(json.dumps(report, indent=2, sort_keys=True))
    if args.strict:
        failures = _strict_failures(report, args.native_probe)
        if failures:
            print(
                "Strict local acceptance failed: " + "; ".join(failures),
                file=sys.stderr,
            )
            return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
