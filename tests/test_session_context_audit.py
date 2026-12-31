"""Focused tests for the privacy-preserving Codex session audit."""

from __future__ import annotations

import csv
import hashlib
import importlib.util
import io
import json
import subprocess
import sys
from pathlib import Path

import pytest


def _module():
    path = (
        Path(__file__).resolve().parents[1] / "scripts/audit_codex_session_context.py"
    )
    spec = importlib.util.spec_from_file_location("audit_codex_session_context", path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_audit_counts_execution_without_emitting_content(tmp_path):
    audit = _module()
    session = tmp_path / "session.jsonl"
    records = [
        {
            "type": "response_item",
            "payload": {
                "type": "message",
                "role": "user",
                "content": [{"text": "PRIVATE REQUEST"}],
            },
        },
        {
            "type": "response_item",
            "payload": {
                "type": "custom_tool_call",
                "name": "exec",
                "call_id": "one",
                "arguments": "PRIVATE COMMAND",
            },
        },
        {
            "type": "response_item",
            "payload": {
                "type": "custom_tool_call_output",
                "call_id": "one",
                "output": "PRIVATE OUTPUT",
            },
        },
        {
            "type": "response_item",
            "payload": {
                "type": "custom_tool_call",
                "name": "exec",
                "call_id": "two",
                "arguments": "PRIVATE COMMAND",
            },
        },
        {"type": "compacted", "payload": {}},
        {
            "type": "event_msg",
            "payload": {
                "type": "token_count",
                "info": {
                    "total_token_usage": {
                        "input_tokens": 100,
                        "cached_input_tokens": 80,
                    },
                    "last_token_usage": {"total_tokens": 50},
                    "model_context_window": 200,
                },
            },
        },
    ]
    session.write_text(
        "".join(json.dumps(record) + "\n" for record in records),
        encoding="utf-8",
    )

    report = audit.audit_session(session)
    serialized = json.dumps(report)

    assert report["compaction_events"] == 1
    assert report["message_items_by_role"] == {"user": 1}
    assert report["tool_execution"]["call_count"] == 2
    assert report["tool_execution"]["unique_tool_names"] == 1
    assert report["tool_execution"]["exact_repeat_count"] == 1
    assert report["tool_execution"]["output_bytes"] > 0
    assert report["provider_reported"]["cached_input_share"] == 0.8
    assert report["provider_reported"]["latest_active_window_share"] == 0.25
    assert report["provider_reported"]["cumulative_total_tokens"] is None
    assert report["provider_reported"]["latest_input_tokens"] is None
    assert "PRIVATE" not in serialized


def test_workspace_context_accounting_uses_latest_exact_repo_session(tmp_path):
    audit = _module()
    repo = tmp_path / "exact repo"
    repo.mkdir()
    session_root = tmp_path / ".codex" / "sessions" / "2026" / "09" / "10"
    session_root.mkdir(parents=True)
    foreign = session_root / "rollout-foreign.jsonl"
    exact = session_root / "rollout-exact.jsonl"
    foreign.write_text(
        json.dumps(
            {
                "type": "session_meta",
                "payload": {"id": "foreign", "cwd": str(tmp_path)},
            }
        )
        + "\n",
        encoding="utf-8",
    )
    records = [
        {
            "type": "session_meta",
            "payload": {"id": "exact-session", "cwd": str(repo)},
        },
        {"type": "compacted", "payload": {}},
        {
            "timestamp": "2026-09-10T06:00:00Z",
            "type": "event_msg",
            "payload": {
                "type": "token_count",
                "info": {
                    "total_token_usage": {
                        "input_tokens": 1000,
                        "cached_input_tokens": 750,
                        "output_tokens": 80,
                        "reasoning_output_tokens": 20,
                        "total_tokens": 1080,
                    },
                    "last_token_usage": {
                        "input_tokens": 190,
                        "cached_input_tokens": 120,
                        "output_tokens": 10,
                        "reasoning_output_tokens": 5,
                        "total_tokens": 200,
                    },
                    "model_context_window": 1000,
                },
            },
        },
    ]
    exact.write_text(
        "".join(json.dumps(record) + "\n" for record in records),
        encoding="utf-8",
    )

    accounting = audit.workspace_context_accounting(repo, home=tmp_path)

    provider = accounting["provider_reported_usage"]
    assert provider["state"] == "observed_codex_session_log"
    assert provider["value"]["cumulative_total_tokens"] == 1080
    assert provider["value"]["latest_input_tokens"] == 190
    assert provider["value"]["observed_at"] == "2026-09-10T06:00:00Z"
    assert provider["billing_claim"] is False
    assert provider["evidence"]["session_id"] == "exact-session"
    assert provider["evidence"]["source_file_path_returned"] is False
    assert accounting["client_context_pressure"]["value"] == {
        "active_total_tokens": 200,
        "model_context_window": 1000,
        "active_window_share": 0.2,
    }
    assert accounting["client_compaction"]["value"]["compaction_events"] == 1
    assert str(exact) not in json.dumps(accounting)
    assert str(foreign) not in json.dumps(accounting)


def test_workspace_context_accounting_reports_absent_exact_session(tmp_path):
    audit = _module()
    repo = tmp_path / "repo"
    repo.mkdir()

    accounting = audit.workspace_context_accounting(repo, home=tmp_path)

    assert {item["state"] for item in accounting.values()} == {
        "unavailable_no_exact_workspace_codex_session"
    }
    assert all(item["value"] is None for item in accounting.values())


def test_repo_scope_cli_emits_workspace_accounting(monkeypatch, capsys, tmp_path):
    audit = _module()
    expected = {
        "provider_reported_usage": {
            "state": "unavailable_no_exact_workspace_codex_session",
            "client": "codex",
            "value": None,
        }
    }
    monkeypatch.setattr(
        audit, "workspace_context_accounting", lambda *_args, **_kwargs: expected
    )
    monkeypatch.setattr(
        sys,
        "argv",
        ["audit_codex_session_context.py", "--repo-scope", str(tmp_path)],
    )

    assert audit.main() == 0
    assert json.loads(capsys.readouterr().out) == expected


def test_repo_scope_cli_loads_repository_module_outside_repository_cwd(tmp_path):
    repo = tmp_path / "exact repo"
    repo.mkdir()
    home = tmp_path / "profile"
    session_root = home / ".codex" / "sessions" / "2026" / "09" / "10"
    session_root.mkdir(parents=True)
    session = session_root / "rollout-exact.jsonl"
    session.write_text(
        "".join(
            json.dumps(record) + "\n"
            for record in (
                {
                    "type": "session_meta",
                    "payload": {"id": "exact-cli-session", "cwd": str(repo)},
                },
                {
                    "timestamp": "2026-09-10T06:00:00Z",
                    "type": "event_msg",
                    "payload": {
                        "type": "token_count",
                        "info": {
                            "total_token_usage": {"input_tokens": 500},
                            "last_token_usage": {"total_tokens": 100},
                            "model_context_window": 1000,
                        },
                    },
                },
            )
        ),
        encoding="utf-8",
    )
    script = (
        Path(__file__).resolve().parents[1] / "scripts/audit_codex_session_context.py"
    )

    completed = subprocess.run(
        [
            sys.executable,
            str(script),
            "--repo-scope",
            str(repo),
            "--home",
            str(home),
        ],
        cwd=tmp_path,
        check=True,
        capture_output=True,
        text=True,
    )

    report = json.loads(completed.stdout)
    assert report["provider_reported_usage"]["state"] == ("observed_codex_session_log")
    assert report["provider_reported_usage"]["value"]["cumulative_input_tokens"] == 500
    assert report["provider_reported_usage"]["evidence"]["session_id"] == (
        "exact-cli-session"
    )
    assert str(session) not in completed.stdout


def _message(text, *, phase="commentary"):
    payload = {
        "type": "message",
        "role": "assistant",
        "content": [{"type": "output_text", "text": text}],
    }
    if phase is not None:
        payload["phase"] = phase
    return {"type": "response_item", "payload": payload}


def _report(tmp_path, records):
    session = tmp_path / "session.jsonl"
    session.write_text(
        "".join(json.dumps(record) + "\n" for record in records), encoding="utf-8"
    )
    return _module().audit_session(session)


def test_commentary_repeats_use_phase_and_nearest_compaction_segment(tmp_path):
    private = "PRIVATE explanation was already delivered"
    report = _report(
        tmp_path,
        [
            _message(private),
            _message(private.replace(" ", "\n  ")),
            _message(private, phase="final_answer"),
            _message(private, phase=None),
            _message(private, phase="PRIVATE UNKNOWN PHASE"),
            {"type": "compacted", "payload": {}},
            {"type": "event_msg", "payload": {"type": "context_compacted"}},
            _message(private),
            _message(private),
        ],
    )
    repetition = report["commentary_repetition"]

    assert report["compaction_events"] == 1
    assert report["assistant_message_items_by_phase"] == {
        "commentary": 4,
        "final_answer": 1,
        "unknown": 2,
    }
    assert repetition["eligible_message_count"] == 4
    assert repetition["context_compacted_event_markers"] == 1
    assert repetition["exact_repeat_within_segment_count"] == 2
    assert repetition["exact_repeat_across_compaction_count"] == 1
    serialized = json.dumps(report)
    assert "PRIVATE" not in serialized
    assert hashlib.sha256(private.encode()).hexdigest() not in serialized
    assert report["boundaries"]["message_fingerprints_emitted"] is False


def test_event_mirrors_replacement_history_and_other_phases_are_not_compared(tmp_path):
    private = "PRIVATE mirrored or embedded explanation"
    report = _report(
        tmp_path,
        [
            _message(private, phase="final_answer"),
            _message(private, phase=None),
            {
                "type": "event_msg",
                "payload": {"type": "agent_message", "message": private},
            },
            {
                "type": "compacted",
                "payload": {"replacement_history": [_message(private)["payload"]]},
            },
            _message(private),
        ],
    )
    repetition = report["commentary_repetition"]

    assert report["message_items_by_role"] == {"assistant": 3}
    assert repetition["eligible_message_count"] == 1
    assert repetition["exact_repeat_within_segment_count"] == 0
    assert repetition["exact_repeat_across_compaction_count"] == 0
    assert "PRIVATE" not in json.dumps(report)


def test_event_only_compaction_format_has_explicit_coverage_limit(tmp_path):
    report = _report(
        tmp_path,
        [
            _message("PRIVATE repeated explanation"),
            {"type": "event_msg", "payload": {"type": "context_compacted"}},
            _message("PRIVATE repeated explanation"),
        ],
    )
    repetition = report["commentary_repetition"]

    assert report["compaction_events"] == 0
    assert repetition["context_compacted_event_markers"] == 1
    assert repetition["exact_repeat_within_segment_count"] == 1
    assert repetition["exact_repeat_across_compaction_count"] == 0
    assert repetition["event_only_compaction_boundaries_supported"] is False


@pytest.mark.parametrize("gap, expected_cross_count", [(7, 1), (8, 0)])
def test_history_is_bounded_and_excluded_commentary_still_occupies_slots(
    tmp_path, gap, expected_cross_count
):
    report = _report(
        tmp_path,
        [
            _message("PRIVATE early explanation"),
            *[_message(" \n ") for _ in range(gap)],
            {"type": "compacted", "payload": {}},
            _message("PRIVATE early explanation"),
        ],
    )
    repetition = report["commentary_repetition"]

    assert repetition["history_message_limit"] == 8
    assert repetition["eligible_message_count"] == 2
    assert repetition["excluded_empty_text_count"] == gap
    assert repetition["history_eviction_count"] == gap - 6
    assert repetition["exact_repeat_across_compaction_count"] == expected_cross_count


def test_text_limit_excludes_whole_message_and_never_matches_shared_prefix(tmp_path):
    limit = _module().COMMENTARY_TEXT_LIMIT
    prefix = "x" * limit
    multipart = _message("")
    multipart["payload"]["content"] = [{"text": prefix}, {"text": "tail"}]
    report = _report(
        tmp_path,
        [
            _message(prefix),
            _message(prefix + "PRIVATE FIRST TAIL"),
            {"type": "compacted", "payload": {}},
            _message(prefix + "PRIVATE SECOND TAIL"),
            multipart,
            _message(prefix),
        ],
    )
    repetition = report["commentary_repetition"]

    assert repetition["message_text_character_limit"] == limit
    assert repetition["eligible_message_count"] == 2
    assert repetition["excluded_text_limit_count"] == 3
    assert repetition["exact_repeat_across_compaction_count"] == 1
    assert repetition["exact_repeat_within_segment_count"] == 0
    assert "PRIVATE" not in json.dumps(report)


def test_mixed_non_text_content_is_excluded_instead_of_matching_partial_text(tmp_path):
    private = "PRIVATE common text"
    mixed = _message(private)
    mixed["payload"]["content"].append(
        {"type": "image", "image_url": "PRIVATE image data"}
    )
    malformed = _message(private)
    malformed["payload"]["content"] = "PRIVATE string content"
    report = _report(
        tmp_path,
        [_message(private), mixed, {"type": "compacted", "payload": {}}, malformed],
    )
    repetition = report["commentary_repetition"]

    assert repetition["eligible_message_count"] == 2
    assert repetition["excluded_unsupported_content_count"] == 1
    assert repetition["exact_repeat_within_segment_count"] == 0
    assert repetition["exact_repeat_across_compaction_count"] == 0
    assert "PRIVATE" not in json.dumps(report)


def test_case_changes_and_paraphrases_are_not_reported_as_exact_repetition(tmp_path):
    report = _report(
        tmp_path,
        [
            _message("PRIVATE explanation already delivered"),
            {"type": "compacted", "payload": {}},
            _message("Private explanation already delivered"),
            _message("PRIVATE explanation was communicated previously"),
        ],
    )
    repetition = report["commentary_repetition"]

    assert repetition["eligible_message_count"] == 3
    assert repetition["exact_repeat_across_compaction_count"] == 0
    assert repetition["exact_repeat_within_segment_count"] == 0
    assert "Paraphrases are not detected" in repetition["coverage_note"]


def test_streamed_hash_covers_exact_bytes_including_invalid_json(tmp_path, monkeypatch):
    session = tmp_path / "session.jsonl"
    raw = b'{"type":"compacted","payload":{}}\r\nINVALID\xff\n'
    session.write_bytes(raw)

    def refuse_whole_file_read(*args, **kwargs):
        raise AssertionError("audit must hash the stream it analyzes")

    monkeypatch.setattr(Path, "read_bytes", refuse_whole_file_read)
    report = _module().audit_session(session)

    assert report["session_file_sha256"] == hashlib.sha256(raw).hexdigest()
    assert report["session_file_bytes"] == len(raw)
    assert report["invalid_json_lines"] == 1
    assert report["compaction_events"] == 1


def test_commentary_observation_state_is_isolated_between_audits(tmp_path):
    audit = _module()
    session = tmp_path / "session.jsonl"
    records = [
        _message("PRIVATE explanation"),
        {"type": "compacted", "payload": {}},
        _message("PRIVATE explanation"),
    ]
    session.write_text("".join(json.dumps(record) + "\n" for record in records))

    first = audit.audit_session(session)
    second = audit.audit_session(session)

    assert first == second
    assert second["assistant_message_items_by_phase"] == {"commentary": 2}
    assert second["compaction_events"] == 1
    assert second["commentary_repetition"]["exact_repeat_within_segment_count"] == 0
    assert second["commentary_repetition"]["exact_repeat_across_compaction_count"] == 1


def _usage_record(response_id, input_tokens, cached_tokens, *, output=10, reasoning=4):
    return {
        "type": "token_usage_record",
        "timestamp": "2026-10-12T00:00:00Z",
        "payload": {
            "session_id": "child-session",
            "thread_id": "child-thread",
            "turn_id": "turn-one",
            "root_turn_id": "root-turn",
            "response_id": response_id,
            "usage": {
                "input_tokens": input_tokens,
                "cached_input_tokens": cached_tokens,
                "cache_write_input_tokens": 0,
                "output_tokens": output,
                "reasoning_output_tokens": reasoning,
                "total_tokens": input_tokens + output,
            },
        },
    }


def test_response_usage_streams_complete_csv_with_bounded_private_json_tail(tmp_path):
    audit = _module()
    first = _usage_record("response-one", 100, 80)
    mirror = {
        "type": "event_msg",
        "payload": {
            "type": "token_count",
            "info": {
                "model_context_window": 1000,
                "last_token_usage": first["payload"]["usage"],
            },
        },
    }
    records = [
        {
            "type": "session_meta",
            "payload": {
                "id": "child-session",
                "cwd": "PRIVATE WORKSPACE PATH",
                "source": {
                    "subagent": {
                        "thread_spawn": {
                            "parent_thread_id": "root-thread",
                            "agent_path": "/root/audit",
                        }
                    }
                },
            },
        },
        {"type": "turn_context", "payload": {"model": "test-model"}},
        _message("PRIVATE MESSAGE"),
        first,
        mirror,
        mirror,
        {
            "type": "response_item",
            "payload": {
                "type": "function_call_output",
                "output": "PRIVATE TOOL OUTPUT",
            },
        },
        _usage_record("response-two", 130, 100),
        {
            "type": "compacted",
            "payload": {
                "compaction_response_id": "response-two",
                "message": "PRIVATE COMPACTION SUMMARY",
                "latest_token_usage_record": first["payload"],
                "replacement_history": [first],
            },
        },
        {"type": "event_msg", "payload": {"type": "context_compacted"}},
        _usage_record("response-three", 70, 40),
    ]
    session = tmp_path / "session.jsonl"
    session.write_text("".join(json.dumps(record) + "\n" for record in records))
    stream = io.StringIO(newline="")

    report = audit.audit_session(session, response_limit=2, usage_csv=stream)
    usage = report["per_response_usage"]
    rows = list(csv.DictReader(io.StringIO(stream.getvalue())))

    assert usage["recorded_response_count"] == 3
    assert usage["csv_exported_record_count"] == 3
    assert usage["retained_record_count"] == 2
    assert usage["omitted_record_count"] == 1
    assert [row["response_id"] for row in rows] == [
        "response-one",
        "response-two",
        "response-three",
    ]
    assert usage["totals"] == {
        "input_tokens": 300,
        "cached_input_tokens": 220,
        "uncached_input_tokens": 80,
        "cache_write_input_tokens": 0,
        "output_tokens": 30,
        "reasoning_output_tokens_subset": 12,
        "total_tokens": 330,
    }
    before, after = usage["records"]
    assert before["scope"] == "child"
    assert before["parent_thread_id"] == "root-thread"
    assert before["agent_path"] == "/root/audit"
    assert before["model"] == "test-model"
    assert before["compaction_response_observed"] is True
    assert before["window_index"] == 0
    assert after["window_index"] == 1
    assert before["input_change_since_previous_response_same_window"] == 30
    assert after["input_change_since_previous_response_same_window"] is None
    assert before["intervening_logged_tool_output_bytes"] == len(b"PRIVATE TOOL OUTPUT")
    assert after["input_share_of_reported_window"] == 0.07
    assert rows[0]["input_share_of_reported_window"] == "0.1"
    assert rows[0]["billing_cost"] == ""
    assert rows[0]["billing_cost_state"].startswith("unavailable")
    assert rows[0]["tool_descriptor_input_tokens_state"] == "unavailable_not_recorded"
    assert (
        usage["compaction_boundaries"][0]["association_state"]
        == "pending_response_matched"
    )
    assert "PRIVATE" not in json.dumps(report) + stream.getvalue()


def test_partial_usage_keeps_missing_measurements_unavailable(tmp_path):
    report = _report(
        tmp_path,
        [
            {
                "type": "token_usage_record",
                "payload": {
                    "usage": {
                        "input_tokens": True,
                        "cached_input_tokens": -1,
                        "output_tokens": 0,
                    }
                },
            },
            {
                "type": "token_usage_record",
                "payload": {"usage": {"input_tokens": "12"}},
            },
            _usage_record("inconsistent-cache", 10, 20),
        ],
    )
    usage = report["per_response_usage"]

    assert usage["recorded_response_count"] == 2
    assert usage["invalid_usage_record_count"] == 1
    assert usage["records"][0]["input_tokens"] is None
    assert usage["records"][0]["output_tokens"] == 0
    assert usage["records"][0]["scope"] == "unknown"
    assert usage["records"][1]["uncached_input_tokens"] is None
    assert usage["records"][1]["cached_input_share"] is None
    assert usage["totals"]["uncached_input_tokens"] is None
    assert usage["measured_record_count_by_metric"]["input_tokens"] == 1


def test_delayed_compaction_ids_remain_explicit_unassociated_evidence(tmp_path):
    usage = _report(
        tmp_path,
        [
            _usage_record("response-one", 100, 80),
            _usage_record("response-two", 130, 100),
            {
                "type": "compacted",
                "payload": {"compaction_response_id": "response-one"},
            },
        ],
    )["per_response_usage"]

    assert usage["unassociated_compaction_response_count"] == 1
    assert usage["compaction_boundaries"][0]["response_id"] == "response-one"
    assert (
        usage["compaction_boundaries"][0]["association_state"]
        == "unmatched_or_delayed_response_id"
    )
    assert not any(row["compaction_response_observed"] for row in usage["records"])


def test_response_usage_is_unavailable_for_summary_only_legacy_logs(tmp_path):
    report = _report(
        tmp_path,
        [
            {
                "type": "event_msg",
                "payload": {
                    "type": "token_count",
                    "info": {
                        "last_token_usage": {"input_tokens": 10, "total_tokens": 12}
                    },
                },
            }
        ],
    )

    assert report["provider_reported"]["latest_input_tokens"] == 10
    assert report["per_response_usage"]["state"] == "unavailable_no_token_usage_records"
    assert report["per_response_usage"]["records"] == []
    assert report["per_response_usage"]["totals"]["input_tokens"] is None


def test_usage_only_accounting_reads_new_response_without_summary_mirror(tmp_path):
    audit = _module()
    session = tmp_path / "session.jsonl"
    record = _usage_record("response-one", 100, 80)
    record["payload"]["thread_token_usage"] = record["payload"]["usage"]
    session.write_text(json.dumps(record) + "\n")

    report = audit.audit_usage_events(session)

    assert report["provider_reported"]["latest_input_tokens"] == 100
    assert report["provider_reported"]["cumulative_total_tokens"] == 110
    assert report["provider_reported"]["model_context_window"] is None
    assert report["message_content_parsed"] is False
    assert report["tool_content_parsed"] is False


def test_usage_only_scan_counts_compaction_event_markers_without_top_level_boundary(
    tmp_path,
):
    audit = _module()
    session = tmp_path / "session.jsonl"
    session.write_text(
        json.dumps({"type": "event_msg", "payload": {"type": "context_compacted"}})
        + "\n"
    )

    report = audit.audit_usage_events(session)

    assert report["compaction_events"] == 0
    assert report["context_compacted_event_markers"] == 1


def test_csv_cli_publishes_complete_export_and_refuses_overwrite(tmp_path):
    audit = _module()
    session = tmp_path / "session.jsonl"
    destination = tmp_path / "usage.csv"
    session.write_text(json.dumps(_usage_record("response-one", 100, 80)) + "\n")
    command = [
        sys.executable,
        audit.__file__,
        str(session),
        "--usage-csv",
        str(destination),
    ]

    completed = subprocess.run(command, check=True, capture_output=True, text=True)
    original = destination.read_bytes()
    refused = subprocess.run(command, capture_output=True, text=True)

    assert (
        json.loads(completed.stdout)["per_response_usage"]["csv_exported_record_count"]
        == 1
    )
    assert len(list(csv.DictReader(io.StringIO(original.decode())))) == 1
    assert refused.returncode != 0
    assert "CSV destination already exists" in refused.stderr
    assert destination.read_bytes() == original
    assert not list(tmp_path.glob(".session-usage-*.csv"))


def test_failed_csv_audit_leaves_no_partial_export(tmp_path):
    audit = _module()
    destination = tmp_path / "usage.csv"
    with pytest.raises(audit.SessionAuditError):
        audit._audit_with_csv(tmp_path / "missing.jsonl", destination, 2)

    assert not destination.exists()
    assert not list(tmp_path.glob(".session-usage-*.csv"))


@pytest.mark.parametrize("limit", [0, -1, 1001, True])
def test_response_limit_is_validated(tmp_path, limit):
    audit = _module()
    session = tmp_path / "session.jsonl"
    session.write_text("")
    with pytest.raises(audit.SessionAuditError, match="response limit"):
        audit.audit_session(session, response_limit=limit)


def test_session_cli_refuses_symlink_instead_of_resolving_it(tmp_path):
    audit = _module()
    session = tmp_path / "session.jsonl"
    session.write_text("")
    link = tmp_path / "linked-session.jsonl"
    link.symlink_to(session)

    completed = subprocess.run(
        [sys.executable, audit.__file__, str(link)], capture_output=True, text=True
    )

    assert completed.returncode != 0
    assert "regular non-symlink file" in completed.stderr
