#!/usr/bin/env python3
"""Summarize Codex session context pressure without emitting message contents."""

from __future__ import annotations

import argparse
import csv
import hashlib
import importlib
import json
import os
import sys
import tempfile
from collections import Counter, deque
from pathlib import Path
from typing import IO, Any

COMMENTARY_HISTORY_LIMIT = 8
COMMENTARY_TEXT_LIMIT = 8192
RESPONSE_RECORD_LIMIT = 10
MAX_RESPONSE_RECORD_LIMIT = 1000
USAGE_FIELDS = (
    "input_tokens",
    "cached_input_tokens",
    "cache_write_input_tokens",
    "output_tokens",
    "reasoning_output_tokens",
    "total_tokens",
)
RESPONSE_CSV_FIELDS = (
    "source_line",
    "timestamp",
    "session_id",
    "thread_id",
    "turn_id",
    "root_turn_id",
    "response_id",
    "model",
    "scope",
    "parent_thread_id",
    "agent_path",
    "window_index",
    "compaction_response_observed",
    "input_tokens",
    "cached_input_tokens",
    "uncached_input_tokens",
    "cache_write_input_tokens",
    "output_tokens",
    "reasoning_output_tokens_subset",
    "total_tokens",
    "reported_context_window",
    "input_share_of_reported_window",
    "cached_input_share",
    "input_change_since_previous_response_same_window",
    "intervening_logged_tool_output_bytes",
    "billing_cost",
    "billing_cost_state",
    "tool_descriptor_input_tokens",
    "tool_descriptor_input_tokens_state",
)


class SessionAuditError(ValueError):
    """Raised when a session cannot be audited safely."""


def _token_value(value: Any) -> int | None:
    return value if type(value) is int and value >= 0 else None


def _metadata_text(value: Any) -> str | None:
    return value if isinstance(value, str) and len(value) <= 512 else None


def _share(numerator: Any, denominator: Any) -> float | None:
    if type(numerator) is int and type(denominator) is int and denominator > 0:
        return round(numerator / denominator, 6)
    return None


class _ResponseUsageAudit:
    """Keep a bounded response tail and stream rows after following metadata arrives.

    token_count is a summary mirror, never another model response. One pending row
    also lets the current log format attach its following compaction marker before
    CSV emission; delayed/unmatched markers are reported as a coverage gap.
    """

    def __init__(self, limit: int, csv_handle: IO[str] | None = None) -> None:
        if type(limit) is not int or not 1 <= limit <= MAX_RESPONSE_RECORD_LIMIT:
            raise SessionAuditError(
                f"response limit must be between 1 and {MAX_RESPONSE_RECORD_LIMIT}"
            )
        self.rows: deque[dict[str, Any]] = deque(maxlen=limit)
        self.boundaries: deque[dict[str, Any]] = deque(maxlen=limit)
        self.pending: dict[str, Any] | None = None
        self.count = 0
        self.invalid_usage_records = 0
        self.totals: Counter[str] = Counter()
        self.coverage: Counter[str] = Counter()
        self.window_index = 0
        self.previous_input: int | None = None
        self.previous_window: int | None = None
        self.context_window: int | None = None
        self.context: dict[str, Any] = {}
        self.metadata: dict[str, Any] = {}
        self.output_bytes_since_response = 0
        self.unassociated_compactions = 0
        self.writer = (
            csv.DictWriter(csv_handle, fieldnames=RESPONSE_CSV_FIELDS)
            if csv_handle is not None
            else None
        )
        if self.writer:
            self.writer.writeheader()

    def observe(self, record: dict[str, Any], line_number: int) -> None:
        record_type = record.get("type")
        payload = record.get("payload")
        payload = payload if isinstance(payload, dict) else {}
        if record_type == "session_meta":
            self._observe_session_metadata(payload)
        elif record_type == "turn_context":
            self.context = {
                key: _metadata_text(payload.get(key)) for key in ("model", "turn_id")
            }
        elif record_type == "event_msg" and payload.get("type") == "token_count":
            info = payload.get("info")
            if isinstance(info, dict):
                window = _token_value(info.get("model_context_window"))
                if window:
                    self.context_window = window
                    if self.pending is not None:
                        self.pending["reported_context_window"] = window
        elif record_type == "compacted":
            self._observe_compaction(payload, record.get("timestamp"), line_number)
        elif record_type == "token_usage_record":
            self._observe_usage(payload, record.get("timestamp"), line_number)

    def _observe_session_metadata(self, payload: dict[str, Any]) -> None:
        source = payload.get("source")
        subagent = source.get("subagent") if isinstance(source, dict) else None
        spawn = subagent.get("thread_spawn") if isinstance(subagent, dict) else None
        spawn = spawn if isinstance(spawn, dict) else {}
        self.metadata = {
            "session_id": _metadata_text(payload.get("id")),
            "scope": "child"
            if subagent is not None
            else ("root" if isinstance(source, str) else "unknown"),
            "parent_thread_id": _metadata_text(spawn.get("parent_thread_id")),
            "agent_path": _metadata_text(spawn.get("agent_path")),
        }

    def _observe_compaction(
        self, payload: dict[str, Any], timestamp: Any, line: int
    ) -> None:
        response_id = _metadata_text(payload.get("compaction_response_id"))
        matched = bool(
            response_id
            and self.pending is not None
            and response_id == self.pending["response_id"]
        )
        if matched and self.pending is not None:
            self.pending["compaction_response_observed"] = True
        elif response_id:
            self.unassociated_compactions += 1
        self.boundaries.append(
            {
                "source_line": line,
                "timestamp": _metadata_text(timestamp),
                "response_id": response_id,
                "window_index_after_boundary": self.window_index + 1,
                "association_state": (
                    "pending_response_matched"
                    if matched
                    else "unavailable_response_id"
                    if response_id is None
                    else "unmatched_or_delayed_response_id"
                ),
            }
        )
        self.window_index += 1

    def observe_output_size(self, size: int) -> None:
        self.output_bytes_since_response += size

    def _observe_usage(
        self, payload: dict[str, Any], timestamp: Any, line: int
    ) -> None:
        raw_usage = payload.get("usage")
        if not isinstance(raw_usage, dict) or not any(
            _token_value(raw_usage.get(field)) is not None for field in USAGE_FIELDS
        ):
            self.invalid_usage_records += 1
            return
        self._flush()
        usage = {field: _token_value(raw_usage.get(field)) for field in USAGE_FIELDS}
        input_tokens = usage["input_tokens"]
        cached_tokens = usage["cached_input_tokens"]
        uncached = (
            input_tokens - cached_tokens
            if input_tokens is not None
            and cached_tokens is not None
            and cached_tokens <= input_tokens
            else None
        )
        change = (
            input_tokens - self.previous_input
            if input_tokens is not None
            and self.previous_input is not None
            and self.previous_window == self.window_index
            else None
        )
        self.pending = {
            "source_line": line,
            "timestamp": _metadata_text(timestamp),
            **self.metadata,
            **{
                key: _metadata_text(payload.get(key))
                for key in ("thread_id", "root_turn_id", "response_id")
            },
            "session_id": _metadata_text(payload.get("session_id"))
            or self.metadata.get("session_id"),
            "turn_id": _metadata_text(payload.get("turn_id"))
            or self.context.get("turn_id"),
            "model": _metadata_text(payload.get("model")) or self.context.get("model"),
            "scope": self.metadata.get("scope", "unknown"),
            "parent_thread_id": self.metadata.get("parent_thread_id"),
            "agent_path": self.metadata.get("agent_path"),
            "window_index": self.window_index,
            "compaction_response_observed": False,
            **{
                key: value
                for key, value in usage.items()
                if key != "reasoning_output_tokens"
            },
            "reasoning_output_tokens_subset": usage["reasoning_output_tokens"],
            "uncached_input_tokens": uncached,
            "reported_context_window": self.context_window,
            "cached_input_share": (
                _share(cached_tokens, input_tokens) if uncached is not None else None
            ),
            "input_change_since_previous_response_same_window": change,
            "intervening_logged_tool_output_bytes": self.output_bytes_since_response,
            "billing_cost": None,
            "billing_cost_state": "unavailable_no_billing_or_pricing_evidence",
            "tool_descriptor_input_tokens": None,
            "tool_descriptor_input_tokens_state": "unavailable_not_recorded",
        }
        self.previous_input = input_tokens
        self.previous_window = self.window_index
        self.output_bytes_since_response = 0
        self.count += 1
        for field, value in {**usage, "uncached_input_tokens": uncached}.items():
            if field == "reasoning_output_tokens":
                field = "reasoning_output_tokens_subset"
            if value is not None:
                self.totals[field] += value
                self.coverage[field] += 1

    def _flush(self) -> None:
        if self.pending is None:
            return
        self.pending["input_share_of_reported_window"] = _share(
            self.pending["input_tokens"], self.pending["reported_context_window"]
        )
        self.rows.append(self.pending)
        if self.writer:
            self.writer.writerow(self.pending)
        self.pending = None

    def report(self) -> dict[str, Any]:
        self._flush()
        return {
            "schema_version": 1,
            "state": "observed" if self.count else "unavailable_no_token_usage_records",
            "source": "top_level_token_usage_record.usage",
            "context_window_source": "event_msg.token_count.info.model_context_window",
            "recorded_response_count": self.count,
            "invalid_usage_record_count": self.invalid_usage_records,
            "record_limit": self.rows.maxlen,
            "retained_record_count": len(self.rows),
            "omitted_record_count": self.count - len(self.rows),
            "csv_exported_record_count": self.count if self.writer else None,
            "totals": {
                field: self.totals[field] if self.coverage[field] else None
                for field in (
                    "input_tokens",
                    "cached_input_tokens",
                    "uncached_input_tokens",
                    "cache_write_input_tokens",
                    "output_tokens",
                    "reasoning_output_tokens_subset",
                    "total_tokens",
                )
            },
            "measured_record_count_by_metric": dict(self.coverage),
            "records": list(self.rows),
            "compaction_boundaries": list(self.boundaries),
            "compaction_boundaries_omitted": self.window_index - len(self.boundaries),
            "unassociated_compaction_response_count": self.unassociated_compactions,
            "coverage_note": (
                "Only top-level recorded model responses are counted; token_count "
                "mirrors and retained replacement histories are excluded. This is "
                "not a count of attempted API calls, retries or billing. Reasoning "
                "is a subset of output, not added to total tokens. Input change "
                "compares consecutive recorded responses only within one top-level "
                "compaction segment. Event-only compaction boundaries are unsupported. "
                "Compaction response flags match markers observed before the next "
                "usage record; unmatched or delayed IDs remain in boundary evidence. "
                "Tool output bytes measure logged values, including serialized "
                "non-text content; they are not tokens or descriptor attribution."
            ),
        }


def _encoded_size(value: Any) -> int:
    if isinstance(value, str):
        return len(value.encode("utf-8"))
    return len(json.dumps(value, sort_keys=True, default=str).encode("utf-8"))


def _commentary_signature(payload: dict[str, Any]) -> tuple[str | None, str]:
    """Fingerprint complete bounded text; never match an oversized prefix."""
    content = payload.get("content")
    if isinstance(content, str):
        content = [{"text": content}]
    if not isinstance(content, list):
        return None, "unsupported_content"
    parts: list[str] = []
    characters = 0
    for part in content:
        if (
            not isinstance(part, dict)
            or part.get("type") not in (None, "text", "input_text", "output_text")
            or not isinstance(part.get("text"), str)
        ):
            return None, "unsupported_content"
        text = part["text"]
        characters += len(text) + bool(parts)
        if characters > COMMENTARY_TEXT_LIMIT:
            return None, "text_limit"
        parts.append(text)
    normalized = " ".join(" ".join(parts).split())
    if not normalized:
        return None, "empty_text"
    return hashlib.sha256(normalized.encode("utf-8")).hexdigest(), "eligible"


class _CommentaryAudit:
    """Track bounded assistant delivery evidence across compaction segments."""

    def __init__(self) -> None:
        self.phases: Counter[str] = Counter()
        self.coverage: Counter[str] = Counter()
        self.history: deque[tuple[int, str | None]] = deque(
            maxlen=COMMENTARY_HISTORY_LIMIT
        )
        self.repeats: Counter[str] = Counter()
        self.history_evictions = 0
        self.compactions = 0
        self.compaction_event_markers = 0

    def observe(self, record_type: Any, payload: dict[str, Any]) -> None:
        if record_type == "compacted":
            self.compactions += 1
        if record_type == "event_msg" and payload.get("type") == "context_compacted":
            self.compaction_event_markers += 1
        if (
            record_type != "response_item"
            or payload.get("type") != "message"
            or payload.get("role") != "assistant"
        ):
            return
        phase = payload.get("phase")
        phase = phase if phase in ("commentary", "final_answer") else "unknown"
        self.phases[phase] += 1
        if phase == "commentary":
            self._observe_commentary(payload)

    def _observe_commentary(self, payload: dict[str, Any]) -> None:
        signature, coverage = _commentary_signature(payload)
        self.coverage[coverage] += 1
        if signature is not None:
            for segment, previous in reversed(self.history):
                if signature == previous:
                    location = (
                        "within_segment"
                        if segment == self.compactions
                        else "across_compaction"
                    )
                    self.repeats[location] += 1
                    break
        if len(self.history) == COMMENTARY_HISTORY_LIMIT:
            self.history_evictions += 1
        self.history.append((self.compactions, signature))

    def report(self) -> dict[str, Any]:
        return {
            "assistant_message_items_by_phase": dict(sorted(self.phases.items())),
            "compaction_events": self.compactions,
            "commentary_repetition": {
                "eligible_message_count": self.coverage["eligible"],
                "excluded_empty_text_count": self.coverage["empty_text"],
                "excluded_unsupported_content_count": self.coverage[
                    "unsupported_content"
                ],
                "excluded_text_limit_count": self.coverage["text_limit"],
                "exact_repeat_within_segment_count": self.repeats["within_segment"],
                "exact_repeat_across_compaction_count": self.repeats[
                    "across_compaction"
                ],
                "history_message_limit": COMMENTARY_HISTORY_LIMIT,
                "message_text_character_limit": COMMENTARY_TEXT_LIMIT,
                "history_eviction_count": self.history_evictions,
                "context_compacted_event_markers": self.compaction_event_markers,
                "compaction_boundary_source": "top_level_compacted",
                "event_only_compaction_boundaries_supported": False,
                "method": (
                    "Whitespace-normalized, case-sensitive exact full-message matches "
                    "against the previous eight commentary items, including excluded "
                    "items. Each repeat uses its nearest matching prior item."
                ),
                "coverage_note": (
                    "Oversized, empty and unsupported commentary is excluded. Final "
                    "answers, unknown phases, event mirrors and replacement histories "
                    "are not compared. Event-only compaction formats are unsupported. "
                    "Paraphrases are not detected; zero matches does not establish "
                    "absence of repetition, and a match does not prove compaction "
                    "caused it or that repetition was unnecessary."
                ),
            },
        }


def _provider_usage(last_usage: dict[str, Any] | None) -> dict[str, Any]:
    cumulative: dict[str, Any] = {}
    active: dict[str, Any] = {}
    context_window = None
    if last_usage:
        raw_cumulative = last_usage.get("total_token_usage")
        raw_active = last_usage.get("last_token_usage")
        if isinstance(raw_cumulative, dict):
            cumulative = raw_cumulative
        if isinstance(raw_active, dict):
            active = raw_active
        context_window = last_usage.get("model_context_window")
    total_input = cumulative.get("input_tokens")
    cached_input = cumulative.get("cached_input_tokens")
    active_total = active.get("total_tokens")
    cached_share = (
        round(cached_input / total_input, 6)
        if isinstance(cached_input, int)
        and isinstance(total_input, int)
        and total_input > 0
        else None
    )
    active_share = (
        round(active_total / context_window, 6)
        if isinstance(active_total, int)
        and isinstance(context_window, int)
        and context_window > 0
        else None
    )
    return {
        "cumulative_input_tokens": total_input,
        "cumulative_cached_input_tokens": cached_input,
        "cumulative_output_tokens": cumulative.get("output_tokens"),
        "cumulative_reasoning_output_tokens": cumulative.get("reasoning_output_tokens"),
        "cumulative_total_tokens": cumulative.get("total_tokens"),
        "cached_input_share": cached_share,
        "latest_input_tokens": active.get("input_tokens"),
        "latest_cached_input_tokens": active.get("cached_input_tokens"),
        "latest_output_tokens": active.get("output_tokens"),
        "latest_reasoning_output_tokens": active.get("reasoning_output_tokens"),
        "latest_active_total_tokens": active_total,
        "model_context_window": context_window,
        "latest_active_window_share": active_share,
    }


def _usage_record_info(
    payload: dict[str, Any], previous: dict[str, Any] | None
) -> dict[str, Any] | None:
    """Use actual response usage when a later summary mirror is not yet logged."""
    usage = payload.get("usage")
    if not isinstance(usage, dict):
        return previous
    return {
        "last_token_usage": usage,
        "total_token_usage": payload.get("thread_token_usage"),
        "model_context_window": (previous or {}).get("model_context_window"),
    }


class _ProviderUsageAudit:
    """Share latest-response and summary-mirror handling between both scans."""

    def __init__(self) -> None:
        self.info: dict[str, Any] | None = None
        self.observed_at: str | None = None

    def observe(
        self, record_type: Any, payload: dict[str, Any], timestamp: Any
    ) -> None:
        if (
            record_type == "event_msg"
            and payload.get("type") == "token_count"
            and isinstance(payload.get("info"), dict)
        ):
            self.info = payload["info"]
            self.observed_at = _metadata_text(timestamp)
        elif record_type == "token_usage_record" and isinstance(
            payload.get("usage"), dict
        ):
            self.info = _usage_record_info(payload, self.info)
            self.observed_at = _metadata_text(timestamp)

    def report(self) -> dict[str, Any]:
        return {**_provider_usage(self.info), "observed_at": self.observed_at}


def _unavailable_context_accounting(state: str) -> dict[str, Any]:
    return {
        "provider_reported_usage": {"state": state, "client": "codex", "value": None},
        "client_context_pressure": {"state": state, "client": "codex", "value": None},
        "client_compaction": {"state": state, "client": "codex", "value": None},
    }


def audit_usage_events(path: Path) -> dict[str, Any]:
    """Scan only usage/compaction records; message and tool bodies are not parsed."""
    if not path.is_file() or path.is_symlink():
        raise SessionAuditError("session must be a regular non-symlink file")
    usage = _ProviderUsageAudit()
    compactions = 0
    compaction_event_markers = 0
    with path.open("rb") as handle:
        for raw_line in handle:
            if not any(
                marker in raw_line
                for marker in (
                    b'"token_count"',
                    b'"compacted"',
                    b'"token_usage_record"',
                    b'"context_compacted"',
                )
            ):
                continue
            try:
                record = json.loads(raw_line.decode("utf-8", errors="replace"))
            except json.JSONDecodeError:
                continue
            if not isinstance(record, dict):
                continue
            record_type = record.get("type")
            payload = record.get("payload")
            if not isinstance(payload, dict):
                payload = {}
            if record_type == "compacted":
                compactions += 1
            if (
                record_type == "event_msg"
                and payload.get("type") == "context_compacted"
            ):
                compaction_event_markers += 1
            usage.observe(record_type, payload, record.get("timestamp"))
    return {
        "session_file_bytes": path.stat().st_size,
        "provider_reported": usage.report(),
        "compaction_events": compactions,
        "context_compacted_event_markers": compaction_event_markers,
        "message_content_parsed": False,
        "tool_content_parsed": False,
    }


def workspace_context_accounting(
    repo_scope: str | Path,
    *,
    home: str | Path | None = None,
) -> dict[str, Any]:
    """Read the newest exact-workspace Codex usage event without returning content."""
    home_path = Path(home).expanduser().resolve() if home else Path.home().resolve()
    repository_root = str(Path(__file__).resolve().parents[1])
    inserted_repository_root = repository_root not in sys.path
    try:
        if inserted_repository_root:
            sys.path.insert(0, repository_root)
        conversation_module = importlib.import_module("conversation_insights")
        discovery = conversation_module.discover_conversations(
            repo_scope,
            codex_sessions_root=home_path / ".codex" / "sessions",
            antigravity_root=home_path / ".gemini" / "antigravity",
        )
    except (ImportError, KeyError, OSError, TypeError, ValueError):
        return _unavailable_context_accounting("unavailable_session_discovery_failed")
    finally:
        if inserted_repository_root:
            sys.path.remove(repository_root)
    sources = [
        source for source in discovery["sources"] if source.get("client") == "codex"
    ]
    if not sources:
        return _unavailable_context_accounting(
            "unavailable_no_exact_workspace_codex_session"
        )
    source = sources[0]
    try:
        report = audit_usage_events(Path(str(source["source_path"])))
    except (OSError, SessionAuditError):
        return _unavailable_context_accounting("unavailable_session_audit_failed")
    usage = report["provider_reported"]
    if not any(
        isinstance(usage.get(field), int)
        for field in ("cumulative_input_tokens", "latest_active_total_tokens")
    ):
        return _unavailable_context_accounting("unavailable_no_provider_token_event")
    evidence = {
        "client": "codex",
        "session_id": source["conversation_id"],
        "session_modified_at": source["modified_at"],
        "session_file_bytes": report["session_file_bytes"],
        "workspace_evidence": source["workspace_evidence"],
        "read_only": True,
        "source_file_path_returned": False,
        "message_content_parsed": report["message_content_parsed"],
        "tool_content_parsed": report["tool_content_parsed"],
    }
    pressure_available = isinstance(usage.get("latest_active_total_tokens"), int) and (
        isinstance(usage.get("model_context_window"), int)
    )
    pressure = (
        {
            "active_total_tokens": usage["latest_active_total_tokens"],
            "model_context_window": usage["model_context_window"],
            "active_window_share": usage["latest_active_window_share"],
        }
        if pressure_available
        else None
    )
    return {
        "provider_reported_usage": {
            "state": "observed_codex_session_log",
            "value": usage,
            "evidence": evidence,
            "billing_claim": False,
        },
        "client_context_pressure": {
            "state": (
                "observed_codex_session_log"
                if pressure_available
                else "unavailable_in_observed_token_event"
            ),
            "value": pressure,
            "evidence": evidence,
        },
        "client_compaction": {
            "state": "observed_codex_session_log",
            "value": {
                "compaction_events": report["compaction_events"],
                "context_compacted_event_markers": report[
                    "context_compacted_event_markers"
                ],
            },
            "evidence": evidence,
            "causation_claim": False,
        },
    }


def _observe_response_item(
    record_type: Any,
    payload: dict[str, Any],
    message_roles: Counter[str],
    tool_calls: Counter[str],
    argument_bytes: Counter[str],
    output_bytes: Counter[str],
    call_names: dict[str, str],
    signatures: Counter[str],
) -> None:
    if record_type != "response_item":
        return
    item_type = payload.get("type")
    if item_type == "message":
        message_roles[str(payload.get("role", "unknown"))] += 1
        return
    if item_type in {"custom_tool_call", "function_call"}:
        name = str(payload.get("name") or payload.get("tool_name") or "unknown")
        arguments = payload.get("arguments", payload.get("input", ""))
        encoded = json.dumps(
            arguments, sort_keys=True, default=str, separators=(",", ":")
        ).encode("utf-8")
        tool_calls[name] += 1
        argument_bytes[name] += len(encoded)
        signatures[hashlib.sha256(name.encode() + b"\0" + encoded).hexdigest()] += 1
        call_id = payload.get("call_id")
        if isinstance(call_id, str):
            call_names[call_id] = name
        return
    if item_type in {"custom_tool_call_output", "function_call_output"}:
        call_id = payload.get("call_id")
        name = call_names.get(str(call_id), "unmatched")
        output_bytes[name] += _encoded_size(payload.get("output", ""))


def audit_session(
    path: Path,
    *,
    response_limit: int = RESPONSE_RECORD_LIMIT,
    usage_csv: IO[str] | None = None,
) -> dict[str, Any]:
    if not path.is_file() or path.is_symlink():
        raise SessionAuditError("session must be a regular non-symlink file")
    message_roles: Counter[str] = Counter()
    commentary = _CommentaryAudit()
    responses = _ResponseUsageAudit(response_limit, usage_csv)
    tool_calls: Counter[str] = Counter()
    argument_bytes: Counter[str] = Counter()
    output_bytes: Counter[str] = Counter()
    call_names: dict[str, str] = {}
    signatures: Counter[str] = Counter()
    invalid_lines = 0
    usage = _ProviderUsageAudit()
    file_hash = hashlib.sha256()
    file_bytes = 0

    with path.open("rb") as handle:
        for line_number, raw_line in enumerate(handle, 1):
            file_hash.update(raw_line)
            file_bytes += len(raw_line)
            try:
                record = json.loads(raw_line.decode("utf-8", errors="replace"))
            except json.JSONDecodeError:
                invalid_lines += 1
                continue
            if not isinstance(record, dict):
                invalid_lines += 1
                continue
            record_type = record.get("type")
            payload = record.get("payload")
            if not isinstance(payload, dict):
                payload = {}
            commentary.observe(record_type, payload)
            responses.observe(record, line_number)
            usage.observe(record_type, payload, record.get("timestamp"))
            if record_type == "response_item" and payload.get("type") in {
                "custom_tool_call_output",
                "function_call_output",
            }:
                responses.observe_output_size(_encoded_size(payload.get("output", "")))
            _observe_response_item(
                record_type,
                payload,
                message_roles,
                tool_calls,
                argument_bytes,
                output_bytes,
                call_names,
                signatures,
            )

    return {
        "schema_version": 1,
        "session_file_sha256": file_hash.hexdigest(),
        "session_file_bytes": file_bytes,
        "invalid_json_lines": invalid_lines,
        "message_items_by_role": dict(sorted(message_roles.items())),
        **commentary.report(),
        "tool_execution": {
            "call_count": sum(tool_calls.values()),
            "unique_tool_names": len(tool_calls),
            "calls_by_tool": dict(tool_calls.most_common()),
            "argument_bytes": sum(argument_bytes.values()),
            "output_bytes": sum(output_bytes.values()),
            "output_bytes_by_tool": dict(output_bytes.most_common()),
            "exact_repeat_count": sum(
                count - 1 for count in signatures.values() if count > 1
            ),
        },
        "provider_reported": usage.report(),
        "per_response_usage": responses.report(),
        "boundaries": {
            "raw_message_content_emitted": False,
            "raw_tool_content_emitted": False,
            "message_fingerprints_emitted": False,
            "stored_transcript_bytes_are_active_context_bytes": False,
            "tool_descriptor_reload_observed": "unavailable",
            "tool_descriptor_input_tokens": None,
            "billing_cost": None,
            "billing_cost_state": "unavailable_no_billing_or_pricing_evidence",
            "tool_descriptor_note": (
                "The session log records tool executions and provider cache "
                "totals; it does not identify descriptor bytes or prove "
                "per-call schema reloads."
            ),
            "billing_claim": False,
            "goldilocks_zone_accepted": False,
        },
    }


def _audit_with_csv(
    path: Path, destination: Path, response_limit: int
) -> dict[str, Any]:
    """Publish a complete new export atomically and refuse existing destinations."""
    if destination.exists() or destination.is_symlink():
        raise SessionAuditError("CSV destination already exists")
    temporary: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            newline="",
            dir=destination.parent,
            prefix=".session-usage-",
            suffix=".csv",
            delete=False,
        ) as handle:
            temporary = Path(handle.name)
            report = audit_session(
                path, response_limit=response_limit, usage_csv=handle.file
            )
            handle.flush()
            os.fsync(handle.fileno())
        # link is an atomic no-clobber publication; a concurrent creator wins.
        os.link(temporary, destination)
        return report
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("session", type=Path, nargs="?")
    parser.add_argument(
        "--repo-scope",
        type=Path,
        help=(
            "report the newest exact-workspace Codex session without exposing its path"
        ),
    )
    parser.add_argument(
        "--home",
        type=Path,
        help="optional user-profile root for an isolated repo-scope audit",
    )
    parser.add_argument(
        "--usage-csv",
        type=Path,
        help="export every top-level response usage record to a new CSV file",
    )
    parser.add_argument(
        "--response-limit",
        type=int,
        default=RESPONSE_RECORD_LIMIT,
        help=f"recent response records in JSON (1-{MAX_RESPONSE_RECORD_LIMIT})",
    )
    args = parser.parse_args()
    if (args.session is None) == (args.repo_scope is None):
        parser.error("choose exactly one session path or --repo-scope")
    if args.usage_csv is not None and args.repo_scope is not None:
        parser.error("--usage-csv requires an explicit session path")
    try:
        report = (
            workspace_context_accounting(args.repo_scope, home=args.home)
            if args.repo_scope is not None
            else _audit_with_csv(args.session, args.usage_csv, args.response_limit)
            if args.usage_csv is not None
            else audit_session(args.session, response_limit=args.response_limit)
        )
    except (OSError, SessionAuditError) as exc:
        raise SystemExit(f"session audit refused: {exc}") from exc
    print(json.dumps(report, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
