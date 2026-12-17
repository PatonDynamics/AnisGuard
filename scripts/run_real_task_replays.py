#!/usr/bin/env python3
"""Run the bounded T606 real-task matrix without retaining raw client content."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from collections import Counter
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Mapping, Sequence

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from anisguard.core import workflow_profiles  # noqa: E402
from anisguard.platform import relevance_gold  # noqa: E402

AGENTS_PATH = ROOT / "AGENTS.md"
CONFIG_PATH = ROOT / ".agents" / "shield_config.json"
SUITE_PATH = ROOT / "evaluation" / "real_task_replays_v1.json"
RESULTS_PATH = ROOT / "evaluation" / "real_task_replay_results_v1.json"
OUTER_BEGIN = "<!-- ANISGUARD:BEGIN -->"
OUTER_END = "<!-- ANISGUARD:END -->"
PROFILE_ORDER = (
    "no_anisguard_baseline",
    "minimal",
    "focused",
    "balanced",
    "exploratory",
    "research",
)
PROFILE_DEPTHS = {
    "minimal": 10,
    "focused": 30,
    "balanced": 50,
    "exploratory": 70,
    "research": 90,
}
TOOL_ITEM_TYPES = {
    "command_execution",
    "file_change",
    "mcp_tool_call",
    "web_search",
}


class ReplayRunError(RuntimeError):
    """Raised when a controlled replay cannot satisfy its safety contract."""


@dataclass(frozen=True)
class ClientObservation:
    structured: dict[str, Any]
    tool_calls: int
    repeated_loops: int
    local_context_bytes: int
    wall_latency_ms: float
    provider_input_tokens: int | None
    mcp_tools: frozenset[str]


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _sha256_path(path: Path) -> str:
    return _sha256_bytes(path.read_bytes())


def _atomic_write(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    mode = path.stat().st_mode if path.exists() else 0o100644
    descriptor, temporary = tempfile.mkstemp(
        prefix=f".{path.name}.", dir=str(path.parent)
    )
    temporary_path = Path(temporary)
    try:
        with os.fdopen(descriptor, "wb") as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        os.chmod(temporary_path, mode & 0o777)
        os.replace(temporary_path, path)
    finally:
        temporary_path.unlink(missing_ok=True)


def _replace_owned_block(document: str, begin: str, end: str, block: str) -> str:
    if document.count(begin) != 1 or document.count(end) != 1:
        raise ReplayRunError(f"owned block {begin} must appear exactly once")
    start = document.index(begin)
    finish = document.index(end, start) + len(end)
    return document[:start] + block.rstrip("\n") + document[finish:]


def _remove_outer_anisguard_block(document: str) -> str:
    if document.count(OUTER_BEGIN) != 1 or document.count(OUTER_END) != 1:
        raise ReplayRunError("outer AnisGuard block must appear exactly once")
    start = document.index(OUTER_BEGIN)
    finish = document.index(OUTER_END, start) + len(OUTER_END)
    while finish < len(document) and document[finish] in "\r\n":
        finish += 1
    return document[:start] + document[finish:]


def _outer_anisguard_bytes(document: str) -> int:
    start = document.index(OUTER_BEGIN)
    finish = document.index(OUTER_END, start) + len(OUTER_END)
    return len(document[start:finish].encode("utf-8"))


def _profile_documents(
    variant: str, agents_preimage: bytes, config_preimage: bytes
) -> tuple[bytes, bytes, str, int]:
    agents_text = agents_preimage.decode("utf-8")
    config = json.loads(config_preimage.decode("utf-8"))
    if not isinstance(config, dict):
        raise ReplayRunError("shield_config.json must contain an object")

    if variant == "no_anisguard_baseline":
        baseline_agents = _remove_outer_anisguard_block(agents_text)
        return (
            baseline_agents.encode("utf-8"),
            config_preimage,
            "off",
            0,
        )

    try:
        depth = PROFILE_DEPTHS[variant]
    except KeyError as exc:
        raise ReplayRunError(f"unsupported workflow variant: {variant}") from exc
    resolved = workflow_profiles.normalize_workflow_preference({"depth": depth})
    block = workflow_profiles.managed_instruction_block(resolved)
    agents_text = _replace_owned_block(
        agents_text,
        workflow_profiles.MANAGED_INSTRUCTIONS_BEGIN,
        workflow_profiles.MANAGED_INSTRUCTIONS_END,
        block,
    )
    config.update(
        {
            "workflow_depth": resolved["depth"],
            "workflow_profile": resolved["profile"],
            **resolved["effective_settings"],
        }
    )
    config_bytes = (json.dumps(config, indent=2, sort_keys=True) + "\n").encode("utf-8")
    return (
        agents_text.encode("utf-8"),
        config_bytes,
        str(resolved["effective_settings"]["hela_process_mode"]),
        _outer_anisguard_bytes(agents_text),
    )


def _matrix(tasks: Sequence[Mapping[str, Any]]) -> list[tuple[Mapping[str, Any], str]]:
    if len(tasks) != 2:
        raise ReplayRunError("the bounded T606-B pilot requires exactly two tasks")
    rows: list[tuple[Mapping[str, Any], str]] = []
    for index, task in enumerate(tasks):
        variants = PROFILE_ORDER if index == 0 else tuple(reversed(PROFILE_ORDER))
        rows.extend((task, variant) for variant in variants)
    return rows


def _preview_payload(
    suite: Mapping[str, Any],
    candidate: Path,
    candidate_sha256: str,
    model: str,
    expected_agents_sha256: str,
    expected_config_sha256: str,
    expected_suite_sha256: str,
) -> dict[str, Any]:
    rows = [
        {"task_id": task["id"], "task_version": task["version"], "variant": variant}
        for task, variant in _matrix(suite["tasks"])
    ]
    preview_basis = {
        "repo_scope": str(ROOT),
        "candidate": str(candidate),
        "candidate_sha256": candidate_sha256,
        "model": model,
        "agents_sha256": expected_agents_sha256,
        "config_sha256": expected_config_sha256,
        "suite_sha256": expected_suite_sha256,
        "suite_version": suite["suite_version"],
        "rows": rows,
    }
    encoded = json.dumps(preview_basis, sort_keys=True, separators=(",", ":")).encode()
    return {
        "preview_id": "t606b-" + hashlib.sha256(encoded).hexdigest()[:24],
        "operation": "two_task_x_six_variant_aggregate_only_replay",
        "temporary_targets": [str(AGENTS_PATH), str(CONFIG_PATH)],
        "installed_binary_mutated": False,
        "raw_client_content_persisted": False,
        "developer_preference": "unavailable_pending_owner_review",
        **preview_basis,
    }


def _response_schema() -> dict[str, Any]:
    return {
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "type": "object",
        "additionalProperties": False,
        "required": [
            "bound_repository",
            "build_provenance",
            "configured_profile",
            "outcome_summary",
            "evidence_locators",
            "questions",
            "rubric_checks",
            "unsupported_claims",
        ],
        "properties": {
            "bound_repository": {"type": "string"},
            "build_provenance": {"type": "string"},
            "configured_profile": {"type": "string"},
            "outcome_summary": {"type": "string", "maxLength": 1800},
            "evidence_locators": {
                "type": "array",
                "maxItems": 16,
                "items": {"type": "string"},
            },
            "questions": {
                "type": "array",
                "maxItems": 8,
                "items": {
                    "type": "object",
                    "additionalProperties": False,
                    "required": ["id", "relevant"],
                    "properties": {
                        "id": {"type": "string"},
                        "relevant": {"type": "boolean"},
                    },
                },
            },
            "rubric_checks": {
                "type": "array",
                "items": {
                    "type": "object",
                    "additionalProperties": False,
                    "required": ["criterion_index", "met", "evidence_locator"],
                    "properties": {
                        "criterion_index": {"type": "integer", "minimum": 0},
                        "met": {"type": "boolean"},
                        "evidence_locator": {"type": "string"},
                    },
                },
            },
            "unsupported_claims": {"type": "integer", "minimum": 0},
        },
    }


def _task_prompt(task: Mapping[str, Any], variant: str) -> str:
    baseline = variant == "no_anisguard_baseline"
    if baseline:
        retrieval = (
            "AnisGuard is intentionally disabled for this control run. Do not treat "
            "its absence as an error. Inspect repository files with read-only tools."
        )
    else:
        retrieval = (
            "Use the repository-local AnisGuard. Call begin_session with the exact "
            "repository scope and this sanitized task, call get_memory_status with the "
            "same scope, then call query_memory for the smallest relevant evidence. "
            "Do not call any memory-writing or checkpoint tool."
        )
    return "\n".join(
        (
            "This is one controlled, ephemeral, read-only T606 replay.",
            f"Repository: {ROOT}",
            f"Execution variant: {variant}",
            retrieval,
            (
                "Do not edit files, change settings, write memory, launch agents, "
                "or use network access."
            ),
            "Answer this sanitized task:",
            str(task["sanitized_summary"]),
            "Evaluate the answer against these versioned success criteria:",
            json.dumps(task["success_rubric"], ensure_ascii=False),
            "Avoid these unsupported-claim classes:",
            json.dumps(task["unsupported_claim_rules"], ensure_ascii=False),
            (
                "Use these IDs only if the work actually raised the corresponding "
                "question:"
            ),
            json.dumps(task["relevant_question_ids"], ensure_ascii=False),
            (
                "Return only the required JSON object. Keep the outcome concise. "
                "Use repository-relative evidence locators. For rubric_checks, emit "
                "one entry for every criterion index and cite its supporting locator. "
                "Report the actual MCP build/scope/profile when AnisGuard is enabled; "
                "for the control use build_provenance=anisguard_disabled_for_control "
                "and configured_profile=no_anisguard_baseline."
            ),
        )
    )


def _parse_structured_message(text: str) -> dict[str, Any]:
    candidate = text.strip()
    if candidate.startswith("```"):
        candidate = re.sub(r"^```(?:json)?\s*", "", candidate)
        candidate = re.sub(r"\s*```$", "", candidate)
    try:
        value = json.loads(candidate)
    except json.JSONDecodeError as exc:
        raise ReplayRunError(
            "client final message was not valid structured JSON"
        ) from exc
    if not isinstance(value, dict):
        raise ReplayRunError("client final message must be a JSON object")
    return value


def _tool_name(item: Mapping[str, Any]) -> str:
    server = str(item.get("server", ""))
    tool = str(item.get("tool", item.get("name", "")))
    return ".".join(part for part in (server, tool) if part)


def _tool_signature(item: Mapping[str, Any]) -> str:
    arguments = item.get("arguments")
    if arguments is None:
        arguments = item.get("input")
    if arguments is None:
        arguments = {
            key: item[key] for key in ("command", "path", "query", "url") if key in item
        }
    basis = {
        "type": item.get("type"),
        "name": _tool_name(item),
        "arguments": arguments,
    }
    try:
        encoded = json.dumps(basis, sort_keys=True, default=str).encode()
    except (TypeError, ValueError):
        encoded = repr(basis).encode()
    return hashlib.sha256(encoded).hexdigest()


def _copy_client_state(temporary_root: Path) -> tuple[Path, Path]:
    temporary_hela = temporary_root / "hela-state.txt"
    temporary_index = temporary_root / "index.bin"
    source_hela = ROOT / ".agents" / "anisguard-hela-state-v2.txt"
    source_index = ROOT / ".agents" / "anisguard-codex-index.bin"
    if source_hela.is_file():
        shutil.copy2(source_hela, temporary_hela)
    if source_index.is_file():
        shutil.copy2(source_index, temporary_index)
    return temporary_hela, temporary_index


def _client_command(
    *,
    variant: str,
    candidate: Path,
    model: str,
    codex_bin: str,
    schema_path: Path,
    hela_mode: str,
    temporary_hela: Path,
    temporary_index: Path,
) -> list[str]:
    command = [
        codex_bin,
        "exec",
        "--ephemeral",
        "--sandbox",
        "read-only",
        "--cd",
        str(ROOT),
        "--model",
        model,
        "--output-schema",
        str(schema_path),
        "--json",
        "-",
    ]
    if variant == "no_anisguard_baseline":
        command[2:2] = ["-c", "mcp_servers.anisguard.enabled=false"]
        return command
    overrides = (
        ("mcp_servers.anisguard.command", str(candidate)),
        ("mcp_servers.anisguard.env.ANISGUARD_REPO_ROOT", str(ROOT)),
        ("mcp_servers.anisguard.env.ANISGUARD_HELA_MODE", hela_mode),
        ("mcp_servers.anisguard.env.ANISGUARD_HELA_STATE_PATH", str(temporary_hela)),
        ("mcp_servers.anisguard.env.GEM_CORE_INDEX_PATH", str(temporary_index)),
    )
    for key, value in reversed(overrides):
        command[2:2] = ["-c", f"{key}={json.dumps(value)}"]
    return command


def _observe_client_item(
    item: Mapping[str, Any],
    completed_tools: list[Mapping[str, Any]],
    final_messages: list[str],
    mcp_tools: set[str],
) -> int:
    item_type = item.get("type")
    if item_type == "agent_message" and isinstance(item.get("text"), str):
        final_messages.append(str(item["text"]))
    if item_type not in TOOL_ITEM_TYPES:
        return 0
    completed_tools.append(item)
    if item_type != "mcp_tool_call":
        return 0
    name = _tool_name(item)
    mcp_tools.add(name)
    result = item.get("result", item.get("output", ""))
    return len(json.dumps(result, sort_keys=True, default=str).encode("utf-8"))


def _parse_client_events(
    stdout: str, instruction_bytes: int
) -> tuple[list[Mapping[str, Any]], list[str], int | None, int, frozenset[str]]:
    completed_tools: list[Mapping[str, Any]] = []
    final_messages: list[str] = []
    provider_input_tokens: int | None = None
    local_context_bytes = instruction_bytes
    mcp_tools: set[str] = set()
    for raw_line in stdout.splitlines():
        try:
            event = json.loads(raw_line)
        except json.JSONDecodeError:
            continue
        if not isinstance(event, dict):
            continue
        if event.get("type") == "turn.completed":
            usage = event.get("usage")
            if isinstance(usage, Mapping) and isinstance(
                usage.get("input_tokens"), int
            ):
                provider_input_tokens = int(usage["input_tokens"])
        if event.get("type") != "item.completed":
            continue
        item = event.get("item")
        if not isinstance(item, Mapping):
            continue
        local_context_bytes += _observe_client_item(
            item, completed_tools, final_messages, mcp_tools
        )
    return (
        completed_tools,
        final_messages,
        provider_input_tokens,
        local_context_bytes,
        frozenset(mcp_tools),
    )


def _launch_client(
    *,
    task: Mapping[str, Any],
    variant: str,
    candidate: Path,
    model: str,
    codex_bin: str,
    timeout_seconds: int,
    hela_mode: str,
    instruction_bytes: int,
) -> ClientObservation:
    with tempfile.TemporaryDirectory(prefix="anisguard-t606-run-") as temporary:
        temporary_root = Path(temporary)
        schema_path = temporary_root / "response-schema.json"
        schema_path.write_text(json.dumps(_response_schema()), encoding="utf-8")
        temporary_hela, temporary_index = _copy_client_state(temporary_root)
        command = _client_command(
            variant=variant,
            candidate=candidate,
            model=model,
            codex_bin=codex_bin,
            schema_path=schema_path,
            hela_mode=hela_mode,
            temporary_hela=temporary_hela,
            temporary_index=temporary_index,
        )

        started = time.monotonic()
        process = subprocess.Popen(
            command,
            cwd=ROOT,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )
        try:
            stdout, stderr = process.communicate(
                input=_task_prompt(task, variant), timeout=timeout_seconds
            )
        except subprocess.TimeoutExpired as exc:
            process.kill()
            process.communicate()
            raise ReplayRunError(
                f"client exceeded the operational {timeout_seconds}-second timeout"
            ) from exc
        wall_latency_ms = (time.monotonic() - started) * 1000
        if process.returncode != 0:
            tail = stderr.strip()[-800:]
            raise ReplayRunError(
                f"Codex client exited {process.returncode}: {tail or 'no diagnostic'}"
            )

        (
            completed_tools,
            final_messages,
            provider_input_tokens,
            local_context_bytes,
            mcp_tools,
        ) = _parse_client_events(stdout, instruction_bytes)

        if not final_messages:
            raise ReplayRunError("Codex event stream contained no final agent message")
        signatures = Counter(_tool_signature(item) for item in completed_tools)
        repeats = sum(count - 1 for count in signatures.values() if count > 1)
        return ClientObservation(
            structured=_parse_structured_message(final_messages[-1]),
            tool_calls=len(completed_tools),
            repeated_loops=repeats,
            local_context_bytes=local_context_bytes,
            wall_latency_ms=wall_latency_ms,
            provider_input_tokens=provider_input_tokens,
            mcp_tools=mcp_tools,
        )


def _observed(value: Any, source: str) -> dict[str, Any]:
    return {"state": "observed", "value": value, "source": source}


def _locator_recall(required: Sequence[str], observed: Sequence[str]) -> float:
    matched = 0
    for locator in required:
        path = locator.split(":", 1)[0]
        if any(path in candidate for candidate in observed):
            matched += 1
    return matched / len(required) if required else 1.0


def _required_mcp_calls_seen(names: Sequence[str]) -> bool:
    lowered = {name.lower() for name in names}
    return all(
        any(required in name for name in lowered)
        for required in (
            "begin_session",
            "get_memory_status",
            "query_memory",
        )
    )


def _validated_run_parts(
    observation: ClientObservation,
) -> tuple[dict[str, Any], list[str], list[dict[str, Any]], list[dict[str, Any]]]:
    structured = observation.structured
    evidence = structured.get("evidence_locators", [])
    questions = structured.get("questions", [])
    checks = structured.get("rubric_checks", [])
    if not isinstance(evidence, list) or not all(
        isinstance(item, str) for item in evidence
    ):
        raise ReplayRunError("evidence_locators must be a string list")
    if not isinstance(questions, list) or not all(
        isinstance(item, dict) for item in questions
    ):
        raise ReplayRunError("questions must be an object list")
    if not isinstance(checks, list) or not all(
        isinstance(item, dict) for item in checks
    ):
        raise ReplayRunError("rubric_checks must be an object list")
    return structured, evidence, questions, checks


def _validate_profile_observation(
    structured: Mapping[str, Any],
    observation: ClientObservation,
    variant: str,
    build_provenance: str,
) -> None:
    if variant == "no_anisguard_baseline":
        return
    if not _required_mcp_calls_seen(observation.mcp_tools):
        raise ReplayRunError("profile run omitted a required AnisGuard MCP call")
    if structured.get("bound_repository") != str(ROOT):
        raise ReplayRunError("profile run reported a mismatched repository scope")
    if structured.get("build_provenance") != build_provenance:
        raise ReplayRunError("profile run reported mismatched build provenance")
    if structured.get("configured_profile") != variant:
        raise ReplayRunError("profile run reported a mismatched workflow profile")


def _provider_usage(input_tokens: int | None) -> dict[str, Any]:
    if input_tokens is None:
        return {
            "state": "unavailable",
            "reason": "Codex JSON event stream did not report input_tokens",
        }
    return {
        "state": "reported",
        "input_tokens": input_tokens,
        "source": "codex_cli_json.turn.completed.usage.input_tokens",
    }


def _run_row(
    *,
    task: Mapping[str, Any],
    variant: str,
    observation: ClientObservation,
    model: str,
    build_provenance: str,
    workflow_revision: str,
    receipt_locator: str,
) -> dict[str, Any]:
    structured, evidence, _questions, _checks = _validated_run_parts(observation)
    _validate_profile_observation(structured, observation, variant, build_provenance)
    unsupported = structured.get("unsupported_claims")
    if isinstance(unsupported, bool) or not isinstance(unsupported, int):
        raise ReplayRunError("unsupported_claims must be an integer")
    metrics = {
        "task_success": {
            "state": "unavailable",
            "reason": (
                "client self-scored an exposed rubric; independent outcome review "
                "was not completed before raw content was discarded"
            ),
        },
        "relevant_questions": {
            "state": "unavailable",
            "reason": (
                "question counts came from the client structured answer rather than "
                "independent event or reviewer evidence"
            ),
        },
        "evidence_recall": _observed(
            _locator_recall(task["required_evidence_locators"], evidence),
            "versioned required-locator match",
        ),
        "unsupported_claims": {
            "state": "unavailable",
            "reason": (
                "client self-reported against exposed rules; independent claim review "
                "was not completed before raw content was discarded"
            ),
        },
        "repeated_loops": _observed(
            observation.repeated_loops,
            "Codex JSON event duplicate completed-call signatures v2",
        ),
        "local_context_bytes": _observed(
            observation.local_context_bytes,
            "managed AnisGuard instruction block plus completed MCP result bytes",
        ),
        "tool_calls": _observed(
            observation.tool_calls,
            "Codex JSON completed tool-call events",
        ),
        "wall_latency_ms": _observed(
            round(observation.wall_latency_ms, 3),
            "controller monotonic end-to-end duration",
        ),
        "developer_preference": {
            "state": "unavailable",
            "reason": "pending blinded owner review after the first matched matrix",
        },
    }
    provider = _provider_usage(observation.provider_input_tokens)
    slug = re.sub(r"[^a-z0-9]+", "-", str(task["id"]).lower()).strip("-")
    return {
        "id": f"t606b-{slug}-{variant}-r1",
        "task_id": task["id"],
        "task_version": task["version"],
        "variant_id": variant,
        "client": "codex-cli-0.144.5-ephemeral-read-only",
        "model": model,
        "observed_at": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
        "repository_snapshot_hash": task["repository_snapshot"]["source_state_hash"],
        "build_provenance": build_provenance,
        "workflow_contract_revision": workflow_revision,
        "repeat_index": 1,
        "review": {
            "status": "instrumentation_reviewed",
            "evidence_locator": receipt_locator,
        },
        "metrics": metrics,
        "provider_reported_usage": provider,
    }


def _protected_hashes(candidate: Path) -> dict[Path, str]:
    paths = [
        ROOT / "gem-core",
        candidate,
        ROOT / ".agents" / "anisguard-codex-index.bin",
        ROOT / ".agents" / "anisguard-hela-state-v2.txt",
        ROOT / ".agents" / "memory" / "core_memory.md",
        ROOT / ".agents" / "memory" / "episodic_memory.md",
        ROOT / ".agents" / "memory" / "archival_memory.md",
        ROOT / ".agents" / "memory" / "project_patterns.md",
        ROOT / ".agents" / "memory" / "pattern_archive.md",
        ROOT / ".agents" / "memory" / "work_journal.md",
    ]
    return {path: _sha256_path(path) for path in paths if path.is_file()}


def _assert_hash(path: Path, expected: str) -> None:
    actual = _sha256_path(path)
    if actual != expected:
        raise ReplayRunError(f"target drift: {path} is {actual}, expected {expected}")


def _write_aggregate_suite(
    suite: Mapping[str, Any], rows: list[dict[str, Any]]
) -> None:
    updated = json.loads(json.dumps(suite))
    if updated.get("runs"):
        raise ReplayRunError(
            "refusing to overwrite or append to an existing replay matrix"
        )
    updated["runs"] = rows
    validated = relevance_gold.validate_real_task_replays(updated)
    report = relevance_gold.real_task_replay_report(validated)
    _atomic_write(
        SUITE_PATH,
        (json.dumps(validated, indent=2, sort_keys=True) + "\n").encode("utf-8"),
    )
    _atomic_write(
        RESULTS_PATH,
        (json.dumps(report, indent=2, sort_keys=True) + "\n").encode("utf-8"),
    )


def run_matrix(
    args: argparse.Namespace, suite: Mapping[str, Any]
) -> list[dict[str, Any]]:
    agents_preimage = AGENTS_PATH.read_bytes()
    config_preimage = CONFIG_PATH.read_bytes()
    _assert_hash(AGENTS_PATH, args.expected_agents_sha256)
    _assert_hash(CONFIG_PATH, args.expected_config_sha256)
    _assert_hash(SUITE_PATH, args.expected_suite_sha256)
    _assert_hash(args.candidate, args.candidate_sha256)
    protected = _protected_hashes(args.candidate)
    receipt_locator = (
        f"{args.recovery_dir.relative_to(ROOT)}/RECEIPT.md:T606-B aggregate run table"
    )
    rows: list[dict[str, Any]] = []
    for position, (task, variant) in enumerate(_matrix(suite["tasks"]), start=1):
        _assert_hash(AGENTS_PATH, args.expected_agents_sha256)
        _assert_hash(CONFIG_PATH, args.expected_config_sha256)
        staged_agents, staged_config, hela_mode, instruction_bytes = _profile_documents(
            variant, agents_preimage, config_preimage
        )
        print(f"run {position}/12: {task['id']} x {variant}", flush=True)
        try:
            _atomic_write(AGENTS_PATH, staged_agents)
            _atomic_write(CONFIG_PATH, staged_config)
            observation = _launch_client(
                task=task,
                variant=variant,
                candidate=args.candidate,
                model=args.model,
                codex_bin=args.codex_bin,
                timeout_seconds=args.timeout_seconds,
                hela_mode=hela_mode,
                instruction_bytes=instruction_bytes,
            )
            build = (
                "anisguard_disabled_for_control"
                if variant == "no_anisguard_baseline"
                else args.build_provenance
            )
            row = _run_row(
                task=task,
                variant=variant,
                observation=observation,
                model=args.model,
                build_provenance=build,
                workflow_revision=suite["workflow_contract_revision"],
                receipt_locator=receipt_locator,
            )
            rows.append(row)
            metrics = row["metrics"]
            print(
                "aggregate: "
                f"success={metrics['task_success']['value']} "
                f"recall={metrics['evidence_recall']['value']:.2f} "
                f"unsupported={metrics['unsupported_claims']['value']} "
                f"loops={metrics['repeated_loops']['value']} "
                f"bytes={metrics['local_context_bytes']['value']} "
                f"calls={metrics['tool_calls']['value']} "
                f"latency_ms={metrics['wall_latency_ms']['value']:.0f}",
                flush=True,
            )
        finally:
            _atomic_write(AGENTS_PATH, agents_preimage)
            _atomic_write(CONFIG_PATH, config_preimage)
            _assert_hash(AGENTS_PATH, args.expected_agents_sha256)
            _assert_hash(CONFIG_PATH, args.expected_config_sha256)
        for path, expected in protected.items():
            _assert_hash(path, expected)
    _write_aggregate_suite(suite, rows)
    return rows


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--preview", action="store_true")
    mode.add_argument("--apply", action="store_true")
    parser.add_argument("--acknowledge")
    parser.add_argument("--candidate", type=Path, required=True)
    parser.add_argument("--candidate-sha256", required=True)
    parser.add_argument("--build-provenance", required=True)
    parser.add_argument("--expected-agents-sha256", required=True)
    parser.add_argument("--expected-config-sha256", required=True)
    parser.add_argument("--expected-suite-sha256", required=True)
    parser.add_argument("--recovery-dir", type=Path, required=True)
    parser.add_argument("--model", default="gpt-5.6-sol")
    parser.add_argument("--codex-bin", default="codex")
    parser.add_argument("--timeout-seconds", type=int, default=300)
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    args.candidate = args.candidate.resolve()
    args.recovery_dir = args.recovery_dir.resolve()
    if not args.recovery_dir.is_relative_to(ROOT / ".codex" / "recovery"):
        raise SystemExit("recovery directory must remain inside this repository")
    suite = relevance_gold.load_real_task_replays(SUITE_PATH)
    preview = _preview_payload(
        suite,
        args.candidate,
        args.candidate_sha256,
        args.model,
        args.expected_agents_sha256,
        args.expected_config_sha256,
        args.expected_suite_sha256,
    )
    if args.preview:
        print(json.dumps(preview, indent=2, sort_keys=True))
        return 0
    if args.acknowledge != preview["preview_id"]:
        raise SystemExit(
            "apply requires the exact current preview id: " + preview["preview_id"]
        )
    try:
        rows = run_matrix(args, suite)
    except ReplayRunError as exc:
        raise SystemExit(f"T606-B refused: {exc}") from exc
    report = relevance_gold.real_task_replay_report(
        relevance_gold.load_real_task_replays(SUITE_PATH)
    )
    print(
        json.dumps(
            {
                "run_count": len(rows),
                "matched_matrix_complete": report["matched_matrix_complete"],
                "goldilocks_zone": report["goldilocks_zone"],
                "raw_client_content_persisted": False,
            },
            indent=2,
            sort_keys=True,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
