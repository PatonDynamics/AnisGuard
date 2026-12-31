"""Behavior audit reports aggregates and hashes without exposing transcript text."""

from __future__ import annotations

import hashlib
import json

import pytest

from scripts.audit_behavior_context_surfaces import audit


def audit_fixture(tmp_path):
    repo = tmp_path / "repo"
    codex = tmp_path / "codex"
    paths = (
        codex / "AGENTS.md",
        repo / "AGENTS.md",
        repo / ".agents/skills/clear-context/SKILL.md",
        repo / ".agents/skills/clear-context/references/finite-context.md",
        codex / "skills/finite-context/SKILL.md",
        repo / "docs/OWNER_DEVELOPMENT_PREFERENCES.md",
    )
    for index, path in enumerate(paths):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(f"Instruction surface {index} 🐍\n", encoding="utf-8")
    return repo, codex, paths


def test_metadata_preserves_counts_without_message_or_tool_bodies(tmp_path):
    repo, codex, paths = audit_fixture(tmp_path)
    private = "PRIVATE TRANSCRIPT SENTINEL 🐍"
    body = (
        "AGENTS.md instructions\n"
        + paths[0].read_text().strip()
        + paths[1].read_text().strip()
        + "========= MEMORY_SUMMARY BEGINS ========="
        + private
        + "========= MEMORY_SUMMARY ENDS ========="
        + "<skills_instructions>\n- example (file: /example)\n"
        + "</skills_instructions>"
    )
    usage = {
        "total_token_usage": {"input_tokens": 100, "total_tokens": 120},
        "last_token_usage": {"input_tokens": 60, "total_tokens": 70},
        "model_context_window": 1000,
    }
    records = [
        {"type": "session_meta", "payload": {"base_instructions": private}},
        {"type": "turn_context", "payload": {"model": "example", "cwd": str(repo)}},
        {
            "type": "response_item",
            "payload": {
                "type": "message",
                "role": "developer",
                "content": [{"text": body}],
            },
        },
        {
            "type": "response_item",
            "payload": {
                "type": "message",
                "role": "assistant",
                "content": private,
            },
        },
        {
            "type": "response_item",
            "payload": {
                "type": "custom_tool_call",
                "call_id": "call",
                "input": "await tools.zeta({}); await tools.alpha({}); tools.alpha({})",
            },
        },
        {
            "timestamp": "2026-10-12T00:01:00Z",
            "type": "response_item",
            "payload": {
                "type": "custom_tool_call_output",
                "call_id": "call",
                "output": [{"text": private + " truncated"}, {"opaque": private}],
            },
        },
        {
            "timestamp": "2026-10-12T00:02:00Z",
            "type": "event_msg",
            "payload": {
                "type": "token_count",
                "info": usage,
            },
        },
        {
            "timestamp": "2026-10-12T00:03:00Z",
            "type": "event_msg",
            "payload": {
                "type": "token_count",
                "info": usage,
            },
        },
        {
            "type": "compacted",
            "payload": {
                "replacement_history": [
                    {"role": "user", "content": private},
                    {"opaque": True},
                    None,
                ]
            },
        },
        {"type": "response_item", "payload": []},
    ]
    raw = b"invalid JSON\n" + b"".join(
        (json.dumps(record, ensure_ascii=False) + "\n").encode() for record in records
    )
    session = tmp_path / "session.jsonl"
    session.write_bytes(raw)
    report = audit(repo, session, codex, "2026-10-12T00:01:00Z")

    assert report["session_snapshot_sha256"] == hashlib.sha256(raw).hexdigest()
    assert report["session_snapshot_bytes"] == len(raw)
    assert report["malformed_lines"] == 1
    assert private not in json.dumps(report, ensure_ascii=False)
    row = report["logged_user_developer_text_surfaces"][0]
    assert row["exact_global_agents_occurrences"] == 1
    assert row["exact_repository_agents_occurrences"] == 1
    assert row["skill_catalog_entry_count"] == 1
    assert report["stored_message_plain_text_bytes_by_role"] == {
        "developer": len(body.encode()),
        "assistant": len(private.encode()),
    }
    output = report["largest_tool_outputs"][0]
    assert output["underlying_tool_names"] == ["alpha", "zeta"]
    assert output["plain_text_bytes"] == len((private + " truncated").encode())
    assert output["mentions_truncation"] is True
    assert report["selected_continuation_outputs"] == [output]
    assert (
        report["observed_usage_statistics"]["distinct_cumulative_usage_snapshots"] == 1
    )
    assert report["provider_reported_latest_event"]["at"] == "2026-10-12T00:03:00Z"
    compaction = report["compaction_metadata"][0]
    assert compaction["replacement_item_count"] == 3
    assert compaction["replacement_role_counts"] == {"user": 1, "opaque": 1}
    assert compaction["replacement_plain_text_bytes_by_role"] == {
        "user": len(private.encode()),
        "opaque": 0,
    }
    for source, path in zip(report["sources"], paths, strict=True):
        assert source["sha256"] == hashlib.sha256(path.read_bytes()).hexdigest()
        assert source["measurement_is_injected_prompt_proof"] is False


def test_empty_session_has_no_usage_or_outputs(tmp_path):
    repo, codex, _ = audit_fixture(tmp_path)
    session = tmp_path / "session.jsonl"
    session.write_bytes(b"")
    report = audit(repo, session, codex)
    assert report["largest_tool_outputs"] == []
    assert report["selected_continuation_outputs"] == []
    assert report["stored_tool_output_container_bytes"] == 0
    assert report["observed_usage_statistics"]["observed_last_input_tokens"] == {
        "minimum": None,
        "median": None,
        "maximum": None,
        "mean": None,
    }


def test_explicit_session_and_surface_symlinks_are_refused(tmp_path):
    repo, codex, paths = audit_fixture(tmp_path)
    session = tmp_path / "session.jsonl"
    session.write_bytes(b"")
    linked_session = tmp_path / "linked.jsonl"
    linked_session.symlink_to(session)
    with pytest.raises(ValueError, match="explicitly supplied regular file"):
        audit(repo, linked_session, codex)
    paths[0].rename(codex / "retained.md")
    paths[0].symlink_to(codex / "retained.md")
    with pytest.raises(ValueError, match="instruction surface is not a regular file"):
        audit(repo, session, codex)
