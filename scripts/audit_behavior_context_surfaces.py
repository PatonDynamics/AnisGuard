#!/usr/bin/env python3
"""Measure selected instruction surfaces and public usage metadata, never bodies.

The byte/3..byte/5 range is a rough planning heuristic, not a tokenizer count.
The script reads one explicitly supplied Codex transcript and selected instruction
files. It emits aggregates and locators, never message or tool-result contents.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import re
import statistics
import sys
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
from audit_codex_session_context import _provider_usage  # noqa: E402


def planning_range(byte_count: int) -> dict[str, int | str]:
    return {
        "lower": math.ceil(byte_count / 5),
        "upper": math.ceil(byte_count / 3),
        "method": "UTF8 bytes divided by 5 and 3; heuristic only",
    }


def plain_text(value: object) -> str:
    if isinstance(value, str):
        return value
    if isinstance(value, list):
        return "\n".join(
            item["text"]
            for item in value
            if isinstance(item, dict) and isinstance(item.get("text"), str)
        )
    return ""


def measure_file(path: Path) -> dict[str, object]:
    if not path.is_file() or path.is_symlink():
        raise ValueError(f"instruction surface is not a regular file: {path}")
    raw = path.read_bytes()
    return {
        "path": str(path),
        "utf8_bytes": len(raw),
        "unicode_characters": len(raw.decode("utf-8")),
        "sha256": hashlib.sha256(raw).hexdigest(),
        "planning_token_range": planning_range(len(raw)),
        "measurement_is_injected_prompt_proof": False,
    }


def compaction_metadata(payload: dict[str, Any], at: object) -> dict[str, object]:
    replacement = payload.get("replacement_history", [])
    roles: Counter[str] = Counter()
    sizes: Counter[str] = Counter()
    for item in replacement:
        if isinstance(item, dict):
            role = str(item.get("role", "opaque"))
            roles[role] += 1
            sizes[role] += len(plain_text(item.get("content")).encode())
    return {
        "at": at,
        "replacement_item_count": len(replacement),
        "replacement_role_counts": dict(roles),
        "replacement_plain_text_bytes_by_role": dict(sizes),
        "opaque_compaction_items_not_tokenized": True,
    }


def instruction_metadata(
    body: str, role: str, at: object, exact_agents: list[str]
) -> dict[str, Any]:
    row = {"at": at, "role": role, "plain_text_bytes": len(body.encode())}
    if "AGENTS.md instructions" in body:
        row["exact_global_agents_occurrences"] = body.count(exact_agents[0])
        row["exact_repository_agents_occurrences"] = body.count(exact_agents[1])
    for name, start, end in (
        (
            "memory_summary",
            "========= MEMORY_SUMMARY BEGINS =========",
            "========= MEMORY_SUMMARY ENDS =========",
        ),
        ("skills_catalog", "<skills_instructions>", "</skills_instructions>"),
    ):
        begin = body.find(start)
        finish = body.find(end, begin)
        if begin >= 0 and finish > begin:
            section = body[begin:finish]
            row[f"{name}_block_bytes"] = len(section.encode())
            if name == "skills_catalog":
                row["skill_catalog_entry_count"] = sum(
                    line.startswith("- ") and "(file:" in line
                    for line in section.splitlines()
                )
    return row


class SessionMeasurements:
    """Collect public transcript metadata without retaining message bodies."""

    def __init__(self, exact_agents: list[str]) -> None:
        self.exact_agents = exact_agents
        self.instruction_rows: list[dict[str, Any]] = []
        self.usage_snapshots: list[dict[str, Any]] = []
        self.seen_usage: set[str] = set()
        self.last_usage: dict[str, Any] | None = None
        self.last_usage_at: object = None
        self.latest_turn: dict[str, Any] = {}
        self.message_role_bytes: Counter[str] = Counter()
        self.output_rows: list[dict[str, Any]] = []
        self.call_sources: dict[object, list[str]] = {}
        self.record_types: Counter[str] = Counter()
        self.base: dict[str, Any] = {}
        self.compactions: list[dict[str, object]] = []

    def observe(self, record: dict[str, Any]) -> None:
        kind = record.get("type")
        self.record_types[str(kind)] += 1
        payload = record.get("payload", {})
        if not isinstance(payload, dict):
            return
        at = record.get("timestamp")
        if kind == "session_meta":
            instructions = payload.get("base_instructions", {})
            instruction_text = (
                instructions.get("text", "")
                if isinstance(instructions, dict)
                else plain_text(instructions)
            )
            self.base = {
                "client_version": payload.get("cli_version"),
                "originator": payload.get("originator"),
                "provider": payload.get("model_provider"),
                "base_instruction_text_bytes": len(instruction_text.encode()),
            }
        if kind == "turn_context":
            self.latest_turn = {
                key: payload[key]
                for key in (
                    "cwd",
                    "model",
                    "effort",
                    "summary",
                    "approval_policy",
                    "sandbox_policy",
                )
                if key in payload
            }
        if kind == "compacted":
            self.compactions.append(compaction_metadata(payload, at))
        if kind == "event_msg" and payload.get("type") == "token_count":
            self.observe_usage(payload.get("info"), at)
        if kind == "response_item":
            self.observe_response(payload, at)

    def observe_usage(self, info: object, at: object) -> None:
        if not isinstance(info, dict):
            return
        self.last_usage, self.last_usage_at = info, at
        signature = json.dumps(info.get("total_token_usage"), sort_keys=True)
        if signature not in self.seen_usage:
            self.seen_usage.add(signature)
            current = info.get("last_token_usage", {})
            self.usage_snapshots.append({"at": at, **current})

    def observe_response(self, payload: dict[str, Any], at: object) -> None:
        item_kind = payload.get("type")
        if item_kind in ("function_call", "custom_tool_call"):
            code = payload.get("input", payload.get("arguments", ""))
            if isinstance(code, str):
                self.call_sources[payload.get("call_id")] = sorted(
                    set(re.findall(r"tools\.([A-Za-z0-9_]+)", code))
                )[:12]
        if item_kind == "message":
            body = plain_text(payload.get("content"))
            role = str(payload.get("role"))
            self.message_role_bytes[role] += len(body.encode())
            if role in ("user", "developer"):
                self.instruction_rows.append(
                    instruction_metadata(body, role, at, self.exact_agents)
                )
        if item_kind in ("function_call_output", "custom_tool_call_output"):
            self.observe_output(payload, at)

    def observe_output(self, payload: dict[str, Any], at: object) -> None:
        output = payload.get("output", "")
        body = plain_text(output)
        byte_count = len(body.encode())
        self.output_rows.append(
            {
                "at": at,
                "call_id": payload.get("call_id"),
                "plain_text_bytes": byte_count,
                "planning_token_range": planning_range(byte_count),
                "serialized_output_container_bytes": len(
                    (
                        output
                        if isinstance(output, str)
                        else json.dumps(output, sort_keys=True)
                    ).encode()
                ),
                "mentions_truncation": "truncated" in body.lower(),
                "underlying_tool_names": self.call_sources.get(
                    payload.get("call_id"), []
                ),
            }
        )


def audit(
    repo: Path, session: Path, codex_home: Path, since: str | None = None
) -> dict[str, object]:
    if not session.is_file() or session.is_symlink():
        raise ValueError("session must be an explicitly supplied regular file")
    paths = [
        codex_home / "AGENTS.md",
        repo / "AGENTS.md",
        repo / ".agents/skills/clear-context/SKILL.md",
        repo / ".agents/skills/clear-context/references/finite-context.md",
        codex_home / "skills/finite-context/SKILL.md",
    ]
    owner_prefs = repo / "docs/OWNER_DEVELOPMENT_PREFERENCES.md"
    if owner_prefs.is_file() and not owner_prefs.is_symlink():
        paths.append(owner_prefs)
    surfaces = [measure_file(path) for path in paths]
    exact_agents = [paths[0].read_text().strip(), paths[1].read_text().strip()]
    measurements = SessionMeasurements(exact_agents)
    snapshot_hash = hashlib.sha256()
    snapshot_bytes = 0
    malformed_lines = 0
    with session.open("rb") as handle:
        for raw in handle:
            snapshot_hash.update(raw)
            snapshot_bytes += len(raw)
            try:
                record = json.loads(raw)
            except (UnicodeDecodeError, json.JSONDecodeError):
                malformed_lines += 1
                continue
            measurements.observe(record)
    input_values = [
        row["input_tokens"]
        for row in measurements.usage_snapshots
        if isinstance(row.get("input_tokens"), int)
    ]
    usage_stats = {
        "distinct_cumulative_usage_snapshots": len(measurements.usage_snapshots),
        "snapshot_count_is_exact_model_call_count": False,
        "observed_last_input_tokens": {
            "minimum": min(input_values, default=None),
            "median": statistics.median(input_values) if input_values else None,
            "maximum": max(input_values, default=None),
            "mean": round(statistics.mean(input_values), 2) if input_values else None,
        },
    }
    return {
        "schema": 1,
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "scope": str(repo),
        "session": str(session),
        "session_snapshot_sha256": snapshot_hash.hexdigest(),
        "session_snapshot_bytes": snapshot_bytes,
        "malformed_lines": malformed_lines,
        "sources": surfaces,
        "logged_host_base": measurements.base,
        "latest_logged_turn_parameters": measurements.latest_turn,
        "logged_user_developer_text_surfaces": measurements.instruction_rows,
        "stored_message_plain_text_bytes_by_role": dict(
            measurements.message_role_bytes
        ),
        "stored_tool_output_plain_text_bytes": sum(
            row["plain_text_bytes"] for row in measurements.output_rows
        ),
        "stored_tool_output_container_bytes": sum(
            row["serialized_output_container_bytes"] for row in measurements.output_rows
        ),
        "largest_tool_outputs": sorted(
            measurements.output_rows,
            key=lambda row: row["plain_text_bytes"],
            reverse=True,
        )[:8],
        "selected_continuation_outputs": [
            row
            for row in measurements.output_rows
            if since is not None and str(row["at"]) >= since
        ],
        "selected_continuation_since": since,
        "compaction_metadata": measurements.compactions,
        "provider_reported_latest_event": {
            **_provider_usage(measurements.last_usage),
            "at": measurements.last_usage_at,
        },
        "observed_usage_statistics": usage_stats,
        "boundaries": {
            "raw_messages_emitted": False,
            "raw_tool_outputs_emitted": False,
            "credentials_or_full_config_emitted": False,
            "source_size_is_actual_active_context_size": False,
            "stored_transcript_size_is_actual_active_context_size": False,
            "hidden_system_prompt_reconstructed": False,
            "full_tool_schema_serialization_measured": False,
            "billing_inferred": False,
            "subagent_usage_included_or_excluded": "not established by these events",
        },
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", required=True, type=Path)
    parser.add_argument("--session", required=True, type=Path)
    parser.add_argument("--codex-home", required=True, type=Path)
    parser.add_argument(
        "--since", help="optional UTC ISO timestamp for selected output metadata"
    )
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    report = audit(
        args.repo.resolve(), args.session, args.codex_home.resolve(), args.since
    )
    serialized = json.dumps(report, indent=2, sort_keys=True) + "\n"
    if args.output:
        with args.output.open("x", encoding="utf-8") as handle:
            handle.write(serialized)
        print(
            json.dumps({"output": str(args.output), "bytes": len(serialized.encode())})
        )
    else:
        print(serialized, end="")


if __name__ == "__main__":
    main()
