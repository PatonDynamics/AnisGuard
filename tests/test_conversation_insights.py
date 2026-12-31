"""Focused tests for reviewed conversation insight candidates."""

from __future__ import annotations

import io
import json
import os
import shutil
import sqlite3
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from threading import Barrier

import pytest

import conversation_insights as insights

SOURCE_TIME = "2026-08-27T05:58:00Z"
REVIEW_TIME = "2026-09-01T00:00:00Z"
APPLY_TIME = datetime(2026, 9, 1, 0, 1, tzinfo=timezone.utc)


def _source(tmp_path: Path, content: bytes = b"preserved chat bytes\n") -> Path:
    path = tmp_path / "source-session.jsonl"
    path.write_bytes(content)
    return path


def _request(source: Path, *, include_global: bool = True) -> dict:
    items = [
        {
            "id": "decision-spectrum",
            "type": "decision",
            "scope": "repository",
            "summary": "AnisGuard offers a concise-to-research workflow spectrum.",
            "details": "Evidence allowance and permissions remain independent.",
        }
    ]
    if include_global:
        items.append(
            {
                "id": "preference-depth-choice",
                "type": "preference",
                "scope": "system_workflow",
                "global_context_type": "workflow_preference",
                "summary": "Let the developer choose concise or exploratory work.",
            }
        )
    return {
        "source": {
            "path": str(source),
            "kind": "codex_session",
            "observed_at": SOURCE_TIME,
            "locators": ["turn:2026-08-27T05:58:00Z", "turn:2026-08-30T01:21:00Z"],
        },
        "review": {
            "owner_reviewed": True,
            "reviewer": "repository owner",
            "reviewed_at": REVIEW_TIME,
            "global_scope_attested": include_global,
        },
        "insights": items,
    }


def _apply(repo: Path, source: Path) -> tuple[dict, dict]:
    preview = insights.preview_import(repo, _request(source))
    applied = insights.apply_import(
        repo, preview, preview["preview_id"], now=APPLY_TIME
    )
    return preview, applied


def _write_jsonl(path: Path, records: list[dict]) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        "".join(json.dumps(record) + "\n" for record in records),
        encoding="utf-8",
    )
    return path


def _codex_session(root: Path, repo: Path, conversation_id: str = "codex-one") -> Path:
    path = root / f"2026/09/03/rollout-2026-09-03T00-00-00-{conversation_id}.jsonl"
    return _write_jsonl(
        path,
        [
            {
                "timestamp": "2026-09-03T00:00:00Z",
                "type": "session_meta",
                "payload": {"id": conversation_id, "cwd": str(repo)},
            },
            {
                "timestamp": "2026-09-03T00:00:01Z",
                "type": "response_item",
                "payload": {
                    "type": "message",
                    "role": "developer",
                    "content": [{"text": "DEVELOPER TEXT MUST STAY OUT"}],
                },
            },
            {
                "timestamp": "2026-09-03T00:00:02Z",
                "type": "response_item",
                "payload": {
                    "type": "message",
                    "role": "user",
                    "content": [
                        {"text": "<environment_context>INJECTED TEXT MUST STAY OUT"}
                    ],
                },
            },
            {
                "timestamp": "2026-09-03T00:00:02Z",
                "type": "response_item",
                "payload": {
                    "type": "message",
                    "role": "user",
                    "content": [
                        {
                            "text": (
                                '<codex_internal_context source="goal">'
                                "INTERNAL GOAL MUST STAY OUT"
                            )
                        }
                    ],
                },
            },
            {
                "timestamp": "2026-09-03T00:00:03Z",
                "type": "response_item",
                "payload": {
                    "type": "message",
                    "role": "user",
                    "content": [
                        {
                            "text": (
                                "Please preserve continuity and the recovery trail; "
                                "password=hunter2 must not leak."
                            )
                        }
                    ],
                    "internal_chat_message_metadata_passthrough": {
                        "turn_id": "turn-one"
                    },
                },
            },
            {
                "timestamp": "2026-09-03T00:00:04Z",
                "type": "response_item",
                "payload": {
                    "type": "message",
                    "role": "assistant",
                    "phase": "commentary",
                    "content": [{"text": "COMMENTARY TEXT MUST STAY OUT"}],
                },
            },
            {
                "timestamp": "2026-09-03T00:00:05Z",
                "type": "response_item",
                "payload": {
                    "type": "message",
                    "role": "assistant",
                    "phase": "final_answer",
                    "content": [
                        {"text": "Continuity was verified and the open loop remains."}
                    ],
                },
            },
        ],
    )


def _zstd_copy(source: Path, destination: Path, *, truncate: int = 0) -> Path:
    executable = shutil.which("zstd")
    if executable is None:
        pytest.skip("zstd CLI is unavailable")
    compressed = subprocess.run(
        [executable, "-q", "-c", "--", str(source)],
        check=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    ).stdout
    if truncate:
        compressed = compressed[:-truncate]
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_bytes(compressed)
    return destination


def _antigravity_conversation(
    root: Path,
    repo: Path,
    conversation_id: str = "antigravity-one",
    *,
    transcript_mentions: str = "",
) -> tuple[Path, Path]:
    database = root / "conversations" / f"{conversation_id}.db"
    database.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(database)
    try:
        connection.execute("CREATE TABLE trajectory_metadata_blob (data BLOB)")
        connection.execute(
            "INSERT INTO trajectory_metadata_blob (data) VALUES (?)",
            (b"\x00" + repo.as_uri().encode("utf-8") + b"\x00",),
        )
        connection.commit()
    finally:
        connection.close()
    transcript = (
        root
        / "brain"
        / conversation_id
        / ".system_generated"
        / "logs"
        / "transcript_full.jsonl"
    )
    _write_jsonl(
        transcript,
        [
            {
                "type": "USER_INPUT",
                "step_index": 1,
                "created_at": "2026-09-03T01:00:00Z",
                "content": (
                    "We need the relevant ontology without keyword-only retrieval. "
                    + transcript_mentions
                ),
            },
            {
                "type": "PLANNER_RESPONSE",
                "step_index": 2,
                "created_at": "2026-09-03T01:00:01Z",
                "thinking": "THINKING TEXT MUST STAY OUT",
            },
            {
                "type": "GENERIC",
                "step_index": 3,
                "content": "TOOL TEXT MUST STAY OUT",
            },
            {
                "type": "PLANNER_RESPONSE",
                "step_index": 4,
                "created_at": "2026-09-03T01:00:02Z",
                "content": (
                    "The ontology path is implemented; client acceptance remains."
                ),
            },
        ],
    )
    return database, transcript


def test_generated_policy_keeps_candidates_outside_memory_tiers():
    policy = insights.load_conversation_insight_policy()

    assert policy["is_memory_tier"] is False
    assert policy["source_policy"]["content_parsed"] is False
    assert policy["source_policy"]["content_copied"] is False
    assert policy["promotion"] == {
        "automatic": False,
        "candidate_only": True,
        "repository_memory_written": False,
        "global_memory_written": False,
        "review_tasks": ["T304", "T305"],
    }
    assert policy["global_candidate_policy"]["writes_global_memory"] is False


def test_preview_is_read_only_and_preserves_source_bytes_and_metadata(tmp_path):
    repo = tmp_path / "repo"
    repo.mkdir()
    source = _source(tmp_path)
    before = (source.read_bytes(), source.stat().st_mtime_ns)

    preview = insights.preview_import(repo, _request(source))

    assert preview["writes_state"] is False
    assert preview["source_content_parsed"] is False
    assert preview["source_content_copied"] is False
    assert preview["candidate"]["memory_boundary"] == {
        "is_memory_tier": False,
        "repository_memory_written": False,
        "global_memory_written": False,
        "automatic_promotion": False,
    }
    assert {item["scope"] for item in preview["candidate"]["insights"]} == {
        "repository",
        "system_workflow",
    }
    assert not (repo / ".agents").exists()
    assert (source.read_bytes(), source.stat().st_mtime_ns) == before
    serialized = json.dumps(preview)
    assert "preserved chat bytes" not in serialized


def test_preview_requires_owner_review_and_global_scope_attestation(tmp_path):
    repo = tmp_path / "repo"
    repo.mkdir()
    source = _source(tmp_path)
    request = _request(source)
    request["review"]["owner_reviewed"] = False

    with pytest.raises(insights.ConversationInsightError, match="owner_reviewed"):
        insights.preview_import(repo, request)

    request = _request(source)
    request["review"]["global_scope_attested"] = False
    with pytest.raises(
        insights.ConversationInsightError, match="global_scope_attested"
    ):
        insights.preview_import(repo, request)


def test_global_candidate_requires_allowlisted_context_type(tmp_path):
    repo = tmp_path / "repo"
    repo.mkdir()
    source = _source(tmp_path)
    request = _request(source)
    request["insights"][1]["global_context_type"] = "repository_decision"

    with pytest.raises(insights.ConversationInsightError, match="allowlisted"):
        insights.preview_import(repo, request)


@pytest.mark.parametrize("field", ["transcript", "messages", "secret"])
def test_raw_chat_and_secret_fields_are_rejected(tmp_path, field):
    repo = tmp_path / "repo"
    repo.mkdir()
    source = _source(tmp_path)
    request = _request(source, include_global=False)
    request["insights"][0][field] = "must not be accepted"

    with pytest.raises(insights.ConversationInsightError, match="forbidden"):
        insights.preview_import(repo, request)


def test_source_symlink_is_refused(tmp_path):
    repo = tmp_path / "repo"
    repo.mkdir()
    source = _source(tmp_path)
    link = tmp_path / "source-link.jsonl"
    link.symlink_to(source)

    with pytest.raises(insights.ConversationInsightError, match="symlinks"):
        insights.preview_import(repo, _request(link))


def test_apply_requires_exact_preview_ack_and_rejects_tampering(tmp_path):
    repo = tmp_path / "repo"
    repo.mkdir()
    source = _source(tmp_path)
    preview = insights.preview_import(repo, _request(source))

    with pytest.raises(insights.ConversationInsightError, match="preview_ack"):
        insights.apply_import(repo, preview, "wrong")

    tampered = json.loads(json.dumps(preview))
    tampered["candidate"]["insights"][0]["summary"] = "tampered"
    with pytest.raises(insights.ConversationInsightError, match="preview_id"):
        insights.apply_import(repo, tampered, preview["preview_id"])


def test_apply_writes_candidate_and_receipt_but_not_memory(tmp_path):
    repo = tmp_path / "repo"
    repo.mkdir()
    source = _source(tmp_path)
    source_before = source.read_bytes()

    preview, applied = _apply(repo, source)

    target = Path(applied["target"])
    receipt = (
        repo
        / ".agents/working/conversation-insight-receipts"
        / f"{applied['receipt_id']}.json"
    )
    assert target.is_file()
    assert receipt.is_file()
    assert json.loads(receipt.read_text())["state"] == "applied"
    assert applied["target_sha256"] == preview["target_after_sha256"]
    assert applied["repository_memory_written"] is False
    assert applied["global_memory_written"] is False
    assert not (repo / ".agents/memory").exists()
    assert source.read_bytes() == source_before

    report = insights.inspect_candidates(repo)
    assert report["candidate_count"] == 1
    assert report["receipt_count"] == 1
    assert report["candidates"][0]["scopes"] == ["repository", "system_workflow"]


def test_apply_refuses_source_drift_after_preview(tmp_path):
    repo = tmp_path / "repo"
    repo.mkdir()
    source = _source(tmp_path)
    preview = insights.preview_import(repo, _request(source))
    source.write_bytes(b"changed after preview\n")

    with pytest.raises(
        insights.ConversationInsightError, match="source conversation drifted"
    ):
        insights.apply_import(repo, preview, preview["preview_id"])
    assert not (repo / ".agents/working/conversation-insights").exists()


def test_apply_refuses_target_that_appears_after_preview(tmp_path):
    repo = tmp_path / "repo"
    repo.mkdir()
    source = _source(tmp_path)
    preview = insights.preview_import(repo, _request(source))
    target = repo / preview["target_relative_path"]
    target.parent.mkdir(parents=True)
    target.write_text("user-owned collision", encoding="utf-8")

    with pytest.raises(insights.ConversationInsightError, match="drifted"):
        insights.apply_import(repo, preview, preview["preview_id"])
    assert target.read_text(encoding="utf-8") == "user-owned collision"


def test_stale_lock_fails_closed(tmp_path):
    repo = tmp_path / "repo"
    repo.mkdir()
    source = _source(tmp_path)
    preview = insights.preview_import(repo, _request(source))
    lock = repo / ".agents/working/conversation-insight.lock"
    lock.parent.mkdir(parents=True)
    lock.write_text("stale", encoding="utf-8")

    with pytest.raises(insights.ConversationInsightError, match="lock already exists"):
        insights.apply_import(repo, preview, preview["preview_id"])
    assert lock.read_text(encoding="utf-8") == "stale"


def test_reverse_refuses_drift_then_removes_exact_candidate(tmp_path):
    repo = tmp_path / "repo"
    repo.mkdir()
    source = _source(tmp_path)
    _, applied = _apply(repo, source)
    target = Path(applied["target"])
    original = target.read_bytes()
    target.write_bytes(original + b"drift")

    with pytest.raises(insights.ConversationInsightError, match="drifted"):
        insights.reverse_import(repo, applied["receipt_id"])
    assert target.read_bytes().endswith(b"drift")

    target.write_bytes(original)
    reversed_result = insights.reverse_import(
        repo, applied["receipt_id"], now=APPLY_TIME
    )
    assert reversed_result["target_exists"] is False
    assert not target.exists()
    receipt = (
        repo
        / ".agents/working/conversation-insight-receipts"
        / f"{applied['receipt_id']}.json"
    )
    payload = json.loads(receipt.read_text())
    assert payload["state"] == "reversed"
    assert payload["reverse_candidate_bytes_base64"]


def test_preview_rejects_duplicate_ids_and_repository_context_type(tmp_path):
    repo = tmp_path / "repo"
    repo.mkdir()
    source = _source(tmp_path)
    request = _request(source, include_global=False)
    request["insights"].append(dict(request["insights"][0]))
    with pytest.raises(insights.ConversationInsightError, match="unique"):
        insights.preview_import(repo, request)

    request = _request(source, include_global=False)
    request["insights"][0]["global_context_type"] = "workflow_preference"
    with pytest.raises(insights.ConversationInsightError, match="only valid"):
        insights.preview_import(repo, request)


def test_private_key_redaction_handles_unmatched_headers_linearly():
    unmatched = "-----BEGIN PRIVATE KEY-----\n" * 5000
    result, count = insights._redact_sensitive(unmatched)

    assert result == unmatched
    assert count == 0


def test_private_key_redaction_replaces_each_complete_block():
    value = (
        "before\n-----BEGIN PRIVATE KEY-----\na\n-----END PRIVATE KEY-----\n"
        "middle\n-----BEGIN RSA PRIVATE KEY-----\nb\n"
        "-----END RSA PRIVATE KEY-----\nafter"
    )

    result, count = insights._redact_sensitive(value)

    assert count == 2
    assert result == (
        "before\n[redacted private key]\nmiddle\n[redacted private key]\nafter"
    )


def test_sampling_policy_is_bounded_read_only_and_provisional():
    sampling = insights.load_conversation_sampling_policy()

    assert sampling["clients"] == ["codex", "antigravity"]
    assert sampling["workspace_match"] == "exact_canonical_path_from_client_metadata"
    assert sampling["calibration"] == "provisional"
    assert sampling["limits"]["minimum_sources_per_available_client"] == 4
    assert sampling["limits"]["maximum_query_characters"] == 32768
    assert sampling["limits"]["maximum_query_intent_characters"] == 1000
    assert sampling["read_only"] is True
    assert sampling["original_sources_mutated"] is False
    assert sampling["complete_conversations_copied"] is False
    assert sampling["output_persisted"] is False
    assert sampling["output_is_memory_tier"] is False
    assert sampling["durable_memory_written"] is False


def test_discovery_uses_exact_client_metadata_without_reading_messages(tmp_path):
    repo = tmp_path / "repo"
    repo.mkdir()
    codex_root = tmp_path / "codex-sessions"
    antigravity_root = tmp_path / "antigravity"
    _codex_session(codex_root, repo)
    _antigravity_conversation(antigravity_root, repo)

    report = insights.discover_conversations(
        repo,
        codex_sessions_root=codex_root,
        antigravity_root=antigravity_root,
    )

    assert report["source_content_read"] is False
    assert report["original_sources_mutated"] is False
    assert report["source_count"] == 2
    assert report["source_count_by_client"] == {"codex": 1, "antigravity": 1}
    assert {source["workspace_evidence"] for source in report["sources"]} == {
        "session_meta.cwd@line:1",
        "trajectory_metadata_blob.file_uri",
    }
    serialized = json.dumps(report)
    assert "Please preserve continuity" not in serialized
    assert "relevant ontology" not in serialized


def test_discovery_reads_archived_zstd_and_deduplicates_live_preferred(tmp_path):
    repo = tmp_path / "repo"
    repo.mkdir()
    live_root = tmp_path / "codex" / "sessions"
    archive_root = tmp_path / "codex" / "archived_sessions"
    live = _codex_session(live_root, repo, "same-conversation")
    archived_jsonl = _codex_session(
        tmp_path / "archive-build", repo, "same-conversation"
    )
    archived = _zstd_copy(
        archived_jsonl,
        archive_root / "rollout-2026-09-03T00-00-00-same-conversation.jsonl.zst",
    )
    foreign_jsonl = _codex_session(
        tmp_path / "foreign-build", tmp_path / "other", "foreign"
    )
    foreign = _zstd_copy(
        foreign_jsonl,
        archive_root / "rollout-2026-09-03T00-00-00-foreign.jsonl.zst",
    )

    report = insights.discover_conversations(
        repo,
        codex_sessions_root=live_root,
        codex_archived_sessions_root=archive_root,
        antigravity_root=tmp_path / "none",
    )

    assert report["source_count"] == 1
    assert report["sources"][0]["source_path"] == str(live)
    assert report["scan"]["codex"]["compressed_sources_examined"] == 2
    assert report["scan"]["codex"]["duplicate_conversations_omitted"] == 1
    assert report["scan"]["codex"]["foreign_workspace_sources"] == 1
    assert str(archived) not in json.dumps(report)
    assert str(foreign) not in json.dumps(report)


def test_discovery_reads_only_a_small_metadata_prefix_from_many_archives(
    tmp_path, monkeypatch
):
    # This counts bytes read, so a slow machine must not end the scan early.
    monkeypatch.setattr(insights, "ZSTD_METADATA_TOTAL_SECONDS", 120.0)
    repo = tmp_path / "repo"
    repo.mkdir()
    archive_root = tmp_path / "archived_sessions"
    count = 24
    for index in range(count):
        source = _codex_session(
            tmp_path / f"build-{index}", repo, f"large-archive-{index:02d}"
        )
        with source.open("ab") as handle:
            handle.write(
                (
                    json.dumps({"type": "event_msg", "body": "x" * (2 * 1024 * 1024)})
                    + "\n"
                ).encode()
            )
        _zstd_copy(
            source,
            archive_root / f"rollout-2026-09-03T00-00-00-large-{index:02d}.jsonl.zst",
        )

    report = insights.discover_conversations(
        repo,
        codex_sessions_root=tmp_path / "no-live-sessions",
        codex_archived_sessions_root=archive_root,
        antigravity_root=tmp_path / "none",
    )

    assert report["source_count"] == count
    assert report["scan"]["codex"]["compressed_sources_examined"] == count
    assert report["scan"]["codex"]["compressed_metadata_bytes_read"] <= (
        count * insights.ZSTD_METADATA_READ_CHUNK_BYTES
    )


def test_sampler_reads_archived_zstd_transiently_and_reports_provenance(tmp_path):
    repo = tmp_path / "repo"
    repo.mkdir()
    archive_root = tmp_path / "archived_sessions"
    uncompressed = _codex_session(tmp_path / "build", repo, "archived-history")
    compressed = _zstd_copy(
        uncompressed,
        archive_root / "rollout-2026-09-03T00-00-00-archived-history.jsonl.zst",
    )

    packet = insights.sample_conversation_context(
        repo,
        "continuity recovery trail",
        codex_sessions_root=tmp_path / "no-live-sessions",
        codex_archived_sessions_root=archive_root,
        antigravity_root=tmp_path / "none",
    )

    content = "\n".join(section["content"] for section in packet["sections"])
    assert "Please preserve continuity" in content
    section = next(s for s in packet["sections"] if "Please preserve" in s["content"])
    assert section["source_path"] == str(compressed)
    assert section["locator"].startswith("response_item:line:")
    assert packet["catalogue_receipt"]["compressed_sources_read"] == 1
    assert packet["catalogue_receipt"]["compressed_source_text_persisted"] is False
    receipt = packet["catalogue_receipt"]
    assert (
        receipt["actual_source_bytes_read"]
        == sum(
            receipt[key]
            for key in (
                "metadata_bytes_read",
                "full_scan_bytes",
                "appended_scan_bytes",
                "eligible_record_bytes_read",
                "guard_bytes_read",
            )
        )
        + receipt["compressed_decompressed_bytes_read"]
        - receipt["compressed_metadata_revalidation_bytes_read"]
    )
    catalogue = repo / ".agents/working/conversation-catalogue-v1.json"
    raw = catalogue.read_text(encoding="utf-8")
    state = json.loads(raw)
    assert state["sources"] == {}
    checkpoint = state["archive_checkpoints"][str(compressed)]
    assert checkpoint["stream_sha256"] == insights._sha256(uncompressed.read_bytes())
    assert all(
        set(record) == {"line_number", "sha256"} for record in checkpoint["records"]
    )
    assert "Please preserve continuity" not in raw
    assert "continuity recovery trail" not in raw


@pytest.mark.parametrize(
    ("tail", "status"), [(b"skipped\n", "complete"), (b"partial", "incomplete_line")]
)
def test_zstd_wanted_lines_preserve_scan_proof_and_skip_assembly(
    tmp_path, monkeypatch, tail, status
):
    selected = [b"important\n", b"turn\n"]
    raw = b"ignored\n" + selected[0] + (b"z" * 40) + b"\n" + selected[1] + tail
    plain = tmp_path / "data.jsonl"
    plain.write_bytes(raw)
    compressed = _zstd_copy(plain, tmp_path / "data.jsonl.zst")
    reads = []

    class RecordingBuffer(bytearray):
        def extend(self, piece):
            reads.append(piece)
            super().extend(piece)

    monkeypatch.setattr(insights, "bytearray", RecordingBuffer, raising=False)
    seen = []

    def receive(line, line_number):
        seen.append((line_number, line))
        return False

    scan_options = {
        "expected_identity": insights._source_identity(compressed),
        "maximum_bytes": len(raw) + 1,
        "maximum_line_bytes": 12,
        "maximum_lines": 20,
        "timeout_seconds": 5.0,
        "on_line": receive,
        "read_chunk_bytes": 4,
    }
    baseline = insights._zstd_scan_lines(compressed, **scan_options)
    reads.clear()
    seen.clear()
    filtered = insights._zstd_scan_lines(
        compressed, wanted_lines={2, 4}, **scan_options
    )

    assert filtered == baseline
    assert filtered["status"] == status
    assert filtered["stream_sha256"] == insights._sha256(raw)
    assert filtered["oversized_lines"] == 1
    assert filtered["first_oversized_line"] == 3
    assert filtered["bytes_read"] == len(raw)
    assert seen == [(2, selected[0]), (4, selected[1])]
    assert len(reads) > len(selected)
    assert b"".join(reads) == b"".join(selected)


def test_archive_checkpoint_replays_turn_transitions_and_verifies_stream(
    tmp_path, monkeypatch
):
    repo = tmp_path / "repo"
    repo.mkdir()
    archive_root = tmp_path / "archived_sessions"
    plain = _codex_session(tmp_path / "build", repo, "older-history")
    lines = (
        plain.read_bytes()
        .replace(b'"turn-one"', b'"older-turn"')
        .splitlines(keepends=True)
    )
    lines.insert(1, b'{"type":"turn_context","payload":{"turn_id":"older-turn"}}\n')
    lines.insert(2, b"{incomplete JSON}\n")
    lines.insert(3, b'{"type":"tool-output","payload":{"secret":"ignored"}}\n')
    plain.write_bytes(b"".join(lines))
    compressed = _zstd_copy(
        plain, archive_root / "rollout-2026-09-03T00-00-00-older-history.jsonl.zst"
    )

    def sample():
        return insights.sample_conversation_context(
            repo,
            "continuity recovery trail",
            codex_sessions_root=tmp_path / "no-live-sessions",
            codex_archived_sessions_root=archive_root,
            antigravity_root=tmp_path / "none",
            now=APPLY_TIME,
        )

    cold = sample()
    assert cold["sections"]
    assert any(
        section["role"] == "assistant" and section["turn_id"] == "older-turn"
        for section in cold["sections"]
    )
    assert cold["parser_stats"]["invalid_lines"] == 1
    catalogue = repo / ".agents/working/conversation-catalogue-v1.json"
    first_catalogue = catalogue.read_bytes()
    legacy_checkpoints = json.loads(first_catalogue)["archive_checkpoints"]
    assert "archive_hmac" not in legacy_checkpoints[str(compressed)]
    # The shared catalogue can still be replaced by a running older sampler.
    # Its owner-local memoization proofs live independently of that rewrite.
    catalogue.write_bytes(first_catalogue)
    seen = []
    original = insights._record_sections

    def record_sections(record, *args):
        seen.append(record["type"])
        return original(record, *args)

    monkeypatch.setattr(insights, "_record_sections", record_sections)
    warm = sample()
    assert "turn_context" in seen
    assert "tool-output" not in seen
    assert warm["sections"] == cold["sections"]
    assert warm["parser_stats"] == cold["parser_stats"]
    assert warm["source_coverage"] == cold["source_coverage"]
    assert warm["catalogue_receipt"]["compressed_sources_read"] == 1
    assert warm["catalogue_receipt"]["compressed_sources_omitted"] == 0
    may_reuse = int(
        insights._archive_stat_identity_supported(compressed, compressed.stat().st_dev)
        and compressed.stat().st_ctime_ns % 1_000_000_000 != 0
    )
    assert warm["catalogue_receipt"]["compressed_stream_digests_reused"] == may_reuse
    with monkeypatch.context() as unsupported:
        unsupported.setattr(
            insights, "_archive_stat_identity_supported", lambda *_: False
        )
        reviewed = sample()
    assert reviewed["sections"] == cold["sections"]
    assert reviewed["catalogue_receipt"]["compressed_stream_digests_reused"] == 0
    assert catalogue.read_bytes() == first_catalogue

    state = json.loads(first_catalogue)
    checkpoint = state["archive_checkpoints"][str(compressed)]
    checkpoint["stream_sha256"] = "0" * 64
    checkpoint["checkpoint_sha256"] = insights._ArchiveCheckpoint._digest(checkpoint)
    catalogue.write_bytes(
        insights.CATALOGUE_OWNERSHIP_HEADER + insights._document_bytes(state)[1:]
    )
    seen.clear()
    recovered = sample()
    assert "tool-output" in seen
    assert recovered["sections"] == cold["sections"]
    assert recovered["parser_stats"] == cold["parser_stats"]
    assert recovered["catalogue_receipt"]["compressed_sources_read"] == 1
    assert recovered["catalogue_receipt"]["compressed_sources_omitted"] == 0
    assert recovered["catalogue_receipt"]["compressed_stream_digests_reused"] == 0
    assert catalogue.read_bytes() == first_catalogue

    state = json.loads(first_catalogue)
    state["archive_checkpoints"][str(compressed)]["records"][0]["sha256"] = "\ud800"
    catalogue.write_bytes(
        insights.CATALOGUE_OWNERSHIP_HEADER
        + json.dumps(state, ensure_ascii=True).encode("ascii")[1:]
    )
    malformed = sample()
    assert malformed["sections"] == cold["sections"]
    assert malformed["catalogue_receipt"]["compressed_stream_digests_reused"] == 0
    assert catalogue.read_bytes() == first_catalogue

    # Even with the same byte size and mtime a rewritten inode's ctime invalidates
    # the source identity. All rows must be checked again before digest reuse.
    stamp = compressed.stat()
    compressed.write_bytes(compressed.read_bytes())
    os.utime(compressed, ns=(stamp.st_atime_ns, stamp.st_mtime_ns))
    rebuilt = sample()
    assert rebuilt["sections"] == cold["sections"]
    assert rebuilt["catalogue_receipt"]["compressed_stream_digests_reused"] == 0
    may_reuse = int(
        insights._archive_stat_identity_supported(compressed, compressed.stat().st_dev)
        and compressed.stat().st_ctime_ns % 1_000_000_000 != 0
    )
    assert (
        sample()["catalogue_receipt"]["compressed_stream_digests_reused"] == may_reuse
    )

    foreign = tmp_path / "foreign"
    foreign.mkdir()
    foreign_source = _codex_session(
        tmp_path / "foreign-build", foreign, "older-history"
    )
    _zstd_copy(foreign_source, compressed)
    replacement = sample()
    assert replacement["sections"] == []
    assert replacement["source_count"] == 0
    assert json.loads(catalogue.read_bytes()).get("archive_checkpoints", {}) == {}


@pytest.mark.skipif(sys.platform != "linux", reason="identity checks use Linux mounts")
def test_archive_mount_check_reads_current_table_on_every_proof(monkeypatch):
    root = b"1 0 8:1 / / rw - ext4 /dev/example rw\n"
    nested = b"2 1 8:1 / /archive\\040history rw - ext4 /dev/example rw\n"
    unsupported = nested.replace(b"ext4", b"xfs")
    versions = iter(
        [
            root + nested,
            root + nested,
            root + unsupported,
            root + nested + unsupported,
            b"invalid",
        ]
    )
    original = Path.open

    def mountinfo(path, *args, **kwargs):
        if path == Path("/proc/self/mountinfo"):
            return io.BytesIO(next(versions))
        return original(path, *args, **kwargs)

    monkeypatch.setattr(Path, "open", mountinfo)
    check = insights._archive_stat_identity_supported
    archive = Path("/archive history/rollout.jsonl.zst")
    device = os.makedev(8, 1)
    assert [check(archive, device) for _ in range(5)] == [
        True,
        True,
        False,
        False,
        False,
    ]


@pytest.mark.skipif(
    os.name != "posix", reason="archive proofs require POSIX file modes"
)
def test_archive_span_sidecar_replays_exact_records_and_refuses_bad_signature(
    tmp_path, monkeypatch
):
    repo = tmp_path / "repo"
    repo.mkdir()
    plain = _codex_session(tmp_path / "build", repo, "archive-spans")
    compressed = _zstd_copy(
        plain,
        tmp_path
        / "archived_sessions"
        / "rollout-2026-09-03T00-00-00-archive-spans.jsonl.zst",
    )
    archive_stat = compressed.stat()
    original_stat_identity = insights._stat_identity

    def stat_identity(observed):
        identity = original_stat_identity(observed)
        same_archive = (observed.st_dev, observed.st_ino) == (
            archive_stat.st_dev,
            archive_stat.st_ino,
        )
        if same_archive and identity["ctime_ns"] % 1_000_000_000 == 0:
            identity["ctime_ns"] += 1
        return identity

    monkeypatch.setattr(insights, "_stat_identity", stat_identity)
    monkeypatch.setattr(
        insights, "_archive_stat_identity_supported", lambda path, _: path == compressed
    )

    def sample(query="continuity recovery decisive trail provenance"):
        return insights.sample_conversation_context(
            repo,
            query,
            codex_sessions_root=tmp_path / "no-live-sessions",
            codex_archived_sessions_root=compressed.parent,
            antigravity_root=tmp_path / "none",
            now=APPLY_TIME,
        )

    cold = sample()
    assert cold["sections"]
    assert cold["catalogue_receipt"]["compressed_indexed_sources_read"] == 0

    sidecar = repo / ".agents/working/conversation-archive-spans-v1.json"
    assert (sidecar.stat().st_mode & 0o7777) == 0o600
    raw = sidecar.read_bytes()
    assert b"Please preserve continuity" not in raw
    assert b"Continuity was verified" not in raw
    assert b"hunter2" not in raw
    assert b"DEVELOPER TEXT MUST STAY OUT" not in raw
    assert b"continuity recovery decisive trail provenance" not in raw
    state = json.loads(raw)
    assert set(state) == {"generated_by", "repo_scope", "entries"}
    assert state["repo_scope"] == str(repo)
    catalogue = sidecar.with_name("conversation-catalogue-v1.json")
    checkpoint = json.loads(catalogue.read_bytes())["archive_checkpoints"][
        str(compressed)
    ]
    assert set(state["entries"]) == {checkpoint["checkpoint_sha256"]}
    entry = state["entries"][checkpoint["checkpoint_sha256"]]
    assert set(entry) == {"spans", "signature", "ranking", "ranking_signature"}
    expected_spans = []
    selected_lines = {record["line_number"] for record in checkpoint["records"]}
    offset = 0
    for line_number, line in enumerate(plain.read_bytes().splitlines(keepends=True), 1):
        if line_number in selected_lines:
            expected_spans.append([offset, len(line)])
        offset += len(line)
    assert entry["spans"] == expected_spans

    warm = sample()
    assert warm["catalogue_receipt"]["compressed_indexed_sources_read"] == 1
    assert warm["catalogue_receipt"]["compressed_metadata_revalidation_bytes_read"] == 0
    assert warm["catalogue_receipt"]["compressed_ranked_sources"] == 1
    assert warm["catalogue_receipt"]["compressed_selective_sources_decoded"] == 1
    for field in ("sections", "parser_stats", "source_coverage"):
        assert warm[field] == cold[field]

    # A one-word literal cannot safely be decided by interior token hashes.
    original_select = insights._preselect_archive_sections

    def refuse(*args):
        raise insights._ArchiveReplayUnavailable

    monkeypatch.setattr(insights, "_preselect_archive_sections", refuse)
    full_phrase = sample("continuity")
    monkeypatch.setattr(insights, "_preselect_archive_sections", original_select)
    exact_phrase = sample("continuity")
    assert exact_phrase["sections"] == full_phrase["sections"]
    assert "compressed_ranked_sources" not in exact_phrase["catalogue_receipt"]

    # A ranking update without the receipt takes the full-reader path.
    entry["ranking"] += " "
    sidecar.write_text(json.dumps(state))
    rank_fallback = sample()
    assert "compressed_ranked_sources" not in rank_fallback["catalogue_receipt"]
    assert rank_fallback["sections"] == cold["sections"]
    sidecar.write_bytes(raw)

    signature = entry["signature"].encode("ascii")
    assert len(signature) == 64
    bad_signature = b"0" * 64 if signature != b"0" * 64 else b"1" * 64
    sidecar.write_bytes(raw.replace(signature, bad_signature, 1))
    fallback = sample()
    assert fallback["catalogue_receipt"]["compressed_indexed_sources_read"] == 0
    for field in ("sections", "parser_stats", "source_coverage"):
        assert fallback[field] == cold[field]


@pytest.mark.skipif(os.name != "posix", reason="private archive cache requires POSIX")
def test_archive_hot_window_authenticates_before_replaying_and_never_writes_readonly(
    tmp_path, monkeypatch
):
    pytest.importorskip("cryptography.hazmat.primitives.ciphers.aead")
    monkeypatch.delenv("ANISGUARD_CONNECTED_SCOPE_READ_ONLY", raising=False)
    repo = tmp_path / "repo"
    repo.mkdir()
    archived = tmp_path / "archive"
    source = _codex_session(tmp_path / "build", repo, "hot-archive")
    source.write_bytes(
        source.read_bytes().replace(b"recovery trail", b"recovery \\u03c0 trail")
    )
    compressed = _zstd_copy(source, archived / source.with_suffix(".jsonl.zst").name)
    after_cutoff = _codex_session(tmp_path / "build", repo, "after-cutoff")
    later_archive = _zstd_copy(
        after_cutoff, archived / after_cutoff.with_suffix(".jsonl.zst").name
    )
    cutoff = "2026-09-01T00:00:00Z"
    cutoff_ns = insights._archive_cutoff_ns(True, cutoff)
    os.utime(compressed, ns=(cutoff_ns, cutoff_ns))
    os.utime(later_archive, ns=(cutoff_ns + 1000, cutoff_ns + 1000))
    original_source = compressed.read_bytes()
    query = "continuity recovery verified provenance"

    def sample(text=query, archive_cutoff=cutoff, **kwargs):
        return insights.sample_conversation_context(
            repo,
            text,
            codex_sessions_root=tmp_path / "no-live",
            codex_archived_sessions_root=archived,
            antigravity_root=tmp_path / "no-ag",
            archive_only=True,
            archive_cutoff=archive_cutoff,
            now=APPLY_TIME,
            **kwargs,
        )

    first = sample()
    hot = repo / ".agents/working/conversation-archive-hot-v1.bin"
    encrypted = hot.read_bytes()
    assert hot.stat().st_mode & 0o777 == 0o600
    assert encrypted.startswith(insights._ARCHIVE_HOT_MAGIC)
    for value in (
        b"Please preserve continuity",
        b"hunter2",
        # With its spaces, as in the source. The symbol's two bytes alone appear by
        # chance in about one encrypted file in 23.
        " π ".encode(),
        query.encode(),
    ):
        assert value not in encrypted
    assert first["catalogue_receipt"]["compressed_source_text_persisted"] is True
    assert first["catalogue_receipt"]["compressed_hot_window_written"] is True
    assert any("π" in row["content"] for row in first["sections"])

    monkeypatch.setenv("ANISGUARD_CONNECTED_SCOPE_READ_ONLY", "1")
    monkeypatch.setattr(insights, "_archive_stat_identity_supported", lambda *_: False)
    warm = sample()
    receipt = warm["catalogue_receipt"]
    assert receipt["compressed_hot_window_hit"] is True
    assert receipt["compressed_hot_source_sha256_bytes_read"] == len(original_source)
    assert receipt["compressed_decompressed_bytes_read"] == 0
    assert warm["source_coverage"]["archive_cutoff_epoch_ns"] == cutoff_ns
    for field in ("sections", "parser_stats", "source_coverage", "caller_identity"):
        assert warm[field] == first[field]
    assert {row["conversation_id"] for row in warm["sections"]} == {"hot-archive"}

    assert not sample("different archive query")["catalogue_receipt"].get(
        "compressed_hot_window_hit"
    )
    assert not sample(archive_cutoff="2026-09-01T00:00:01Z")["catalogue_receipt"].get(
        "compressed_hot_window_hit"
    )
    assert not sample(history_review=True)["catalogue_receipt"].get(
        "compressed_hot_window_hit"
    )
    file_hash = insights._archive_hot_file_hash

    def wrong_digest(*args):
        file_hash(*args)
        return "f" * 64

    with monkeypatch.context() as patched:
        patched.setattr(insights, "_archive_hot_file_hash", wrong_digest)
        fallback = sample()
        assert not fallback["catalogue_receipt"].get("compressed_hot_window_hit")
        assert fallback["catalogue_receipt"][
            "compressed_hot_source_sha256_bytes_read"
        ] == len(original_source)
        assert fallback["sections"] == first["sections"]
    assert hot.read_bytes() == encrypted

    corrupted = encrypted[:-1] + bytes([encrypted[-1] ^ 1])
    hot.write_bytes(corrupted)
    monkeypatch.delenv("ANISGUARD_CONNECTED_SCOPE_READ_ONLY")
    refused = sample()
    assert not refused["catalogue_receipt"].get("compressed_hot_window_hit")
    assert refused["sections"] == first["sections"]
    assert hot.read_bytes() == corrupted
    assert compressed.read_bytes() == original_source


@pytest.mark.skipif(os.name != "posix", reason="private archive replay requires POSIX")
def test_primed_archive_passages_replay_varying_queries_without_decompression(
    tmp_path, monkeypatch, capsys
):
    pytest.importorskip("cryptography.hazmat.primitives.ciphers.aead")
    monkeypatch.delenv("ANISGUARD_CONNECTED_SCOPE_READ_ONLY", raising=False)
    repo = tmp_path / "repo"
    repo.mkdir()
    archived = tmp_path / "archived_sessions"
    plain = _codex_session(tmp_path / "build", repo, "primed-archive")
    compressed = _zstd_copy(plain, archived / plain.with_suffix(".jsonl.zst").name)
    live = tmp_path / "no-live"
    antigravity = tmp_path / "no-ag"
    monkeypatch.setattr(
        insights, "_archive_stat_identity_supported", lambda path, _: path == compressed
    )
    epoch = compressed.stat().st_ctime_ns
    monkeypatch.setattr(insights.time, "time_ns", lambda: epoch)

    def sample(query, *, archive_only=False, **kwargs):
        return insights.sample_conversation_context(
            repo,
            query,
            codex_sessions_root=live,
            codex_archived_sessions_root=archived,
            antigravity_root=antigravity,
            archive_only=archive_only,
            **kwargs,
        )

    seed = "continuity recovery verified provenance"
    varied = ("continuity", "Find the verified recovery trail details.")
    with monkeypatch.context() as readonly_ref:
        readonly_ref.setenv("ANISGUARD_CONNECTED_SCOPE_READ_ONLY", "1")
        reference = {query: sample(query, archive_only=True) for query in varied}
    first = sample(seed, archive_only=True)
    directory = repo / ".agents/working"
    passage_file = directory / "conversation-archive-passages-v1.bin"
    assert not passage_file.exists()
    assert first["catalogue_receipt"]["compressed_hot_window_written"] is True
    monkeypatch.setattr(
        insights.time, "time_ns", lambda: epoch + insights.DISCOVERY_REUSE_SETTLE_NS + 1
    )

    assert (
        insights.main(
            [
                "sample",
                "--repo-scope",
                str(repo),
                "--query",
                seed,
                "--archive-only",
                "--codex-sessions-root",
                str(live),
                "--antigravity-root",
                str(antigravity),
                "--prime-archive-passages",
            ]
        )
        == 0
    )
    primed = json.loads(capsys.readouterr().out)
    proof = primed["catalogue_receipt"]["compressed_passage_cache"]
    assert proof["sources_written"] == 1
    assert proof["sha256_bytes_read"] == compressed.stat().st_size
    encrypted = passage_file.read_bytes()
    assert passage_file.stat().st_mode & 0o777 == 0o600
    assert b"Please preserve continuity" not in encrypted
    assert b"hunter2" not in encrypted

    with pytest.raises(
        insights.ConversationInsightError, match="requires writable ordinary"
    ):
        sample(seed, history_review=True, prime_archive_passages=True)
    monkeypatch.setenv("ANISGUARD_CONNECTED_SCOPE_READ_ONLY", "1")
    with pytest.raises(
        insights.ConversationInsightError, match="requires writable ordinary"
    ):
        sample(seed, prime_archive_passages=True)
    for query in varied:
        warm = sample(query, archive_only=True)
        receipt = warm["catalogue_receipt"]
        assert receipt["compressed_passage_cache"]["sources_replayed"] == 1
        assert receipt["compressed_passage_cache"]["sha256_bytes_read"] == 0
        assert receipt["compressed_decompressed_bytes_read"] == 0
        for field in ("sections", "parser_stats", "source_coverage", "caller_identity"):
            assert warm[field] == reference[query][field]
    exact = sample(seed, archive_only=True)["catalogue_receipt"]
    assert exact["compressed_hot_stat_identity_reused"] is True
    assert exact["compressed_hot_source_sha256_bytes_read"] == 0
    assert (
        sample(varied[0])["catalogue_receipt"]["compressed_passage_cache"][
            "sources_replayed"
        ]
        == 1
    )
    strict = sample(varied[0], history_review=True)["catalogue_receipt"]
    assert strict["compressed_decompressed_bytes_read"] > 0
    assert not strict.get("compressed_passage_cache")
    assert passage_file.read_bytes() == encrypted


@pytest.mark.parametrize(
    ("timestamp", "stable"),
    [
        ("2026-09-01T08:07:00Z", True),
        ("2026-09-01T08:07:00+10:00", True),
        ("2026-09-01T08:07:00", True),
        ("not-an-iso-time", False),
    ],
)
def test_persisted_archive_ranking_requires_a_zone_independent_timestamp(
    timestamp, stable
):
    assert (
        insights._archive_ranking_is_stable(
            {"timestamp": timestamp, "turn_id": "test-turn"}
        )
        is stable
    )


def test_naive_archive_timestamp_has_the_same_score_as_explicit_utc():
    assert insights._timestamp_score(
        "2026-09-01T08:07:00"
    ) == insights._timestamp_score("2026-09-01T08:07:00Z")
    feature = insights._archive_section_features(
        b"test-key",
        {
            "text": "archive",
            "timestamp": "2026-09-01T08:07:00",
            "locator": "response_item:line:2:part:0",
            "role": "user",
        },
    )
    assert feature["naive_timestamp_utc"] is True


def test_parallel_archive_reads_reserve_the_total_and_charge_failed_prefixes(
    monkeypatch,
):
    replay = insights._ArchiveRankReplay("read two exact archives", set(), 100, 100)
    ready = Barrier(3, timeout=3)
    calls = []

    def plan(path, _):
        return insights._ArchiveReadPlan(path, {}, [], 1, 5)

    def read(planned, deadline):
        calls.append(planned.path)
        ready.wait()
        return (None, 3) if planned.path == "middle" else ({planned.path: {}}, 5)

    monkeypatch.setattr(replay, "_read_plan", plan)
    monkeypatch.setattr(replay, "read_archive", read)
    requests = {"first": [{}], "middle": [{}], "last": [{}]}
    counters = {"compressed_decompressed_bytes_read": 2, "actual_source_bytes_read": 2}
    with pytest.raises(insights._ArchiveReplayUnavailable):
        replay._materialize_requests(requests, 16, time.monotonic() + 5, counters)
    assert calls == []
    with pytest.raises(insights._ArchiveReplayUnavailable):
        replay._materialize_requests(requests, 17, time.monotonic() + 5, counters)
    assert set(calls) == set(requests)
    assert replay.decoded_bytes == 13
    assert counters == {
        "compressed_decompressed_bytes_read": 15,
        "actual_source_bytes_read": 15,
    }


def test_archive_worker_shortage_falls_back_before_any_read(monkeypatch):
    import threading

    replay = insights._ArchiveRankReplay("read exact archives", set(), 100, 100)
    calls, attempts = [], []
    start = threading.Thread.start

    def limited(thread):
        attempts.append(thread.name)
        if len(attempts) == 2:
            raise RuntimeError("test thread quota")
        return start(thread)

    def read(plan, deadline):
        calls.append(plan.path)
        return {}, 1

    monkeypatch.setattr(threading.Thread, "start", limited)
    monkeypatch.setattr(replay, "read_archive", read)
    plans = [insights._ArchiveReadPlan(name, {}, [], 1, 1) for name in ("a", "b", "c")]
    assert replay._read_plans(plans, time.monotonic() + 5) == [({}, 1)] * 3
    assert calls == ["a", "b", "c"]


@pytest.mark.parametrize("compact", [False, True])
def test_incremental_packet_admission_matches_complete_utf8_serialization(compact):
    selected = [
        {"content": "aĉ😀" * 10, "fields": {"file": "a.py"}},
        {"content": "b\n\\c", "samples": [1, 2, 3]},
        {"content": "…" * 60, "empty": {}},
    ]
    base = {"source": "å", "sections": []}
    for capacity in range(80, 600, 13):
        expected = []
        for rank, row in enumerate(selected, start=1):
            proposed = {
                **base,
                "sections": [*expected, {**row, "rank": rank}],
                "packet_bytes": 0,
            }
            if (
                len(insights._serialize_packet(proposed, compact=compact))
                > capacity - 16
            ):
                break
            expected[:] = proposed["sections"]
        actual = {**base, "sections": []}
        insights._fill_packet_sections(
            actual, selected, len(selected), capacity, compact=compact
        )
        assert actual["sections"] == expected


def test_archive_digest_reuse_with_live_source_and_unselected_archive(tmp_path):
    repo = tmp_path / "repo"
    repo.mkdir()
    live_root = tmp_path / "live"
    archive_root = tmp_path / "archives"
    _codex_session(live_root, repo, "live-mixed")
    archive_source = _codex_session(tmp_path / "build", repo, "archive-mixed")
    compressed = _zstd_copy(
        archive_source,
        archive_root / "rollout-2026-09-03T00-00-00-archive-mixed.jsonl.zst",
    )
    discovery = insights.discover_conversations(
        repo,
        codex_sessions_root=live_root,
        codex_archived_sessions_root=archive_root,
        antigravity_root=tmp_path / "none",
    )
    live = next(s for s in discovery["sources"] if s["source_path"] != str(compressed))
    archive = next(
        s for s in discovery["sources"] if s["source_path"] == str(compressed)
    )

    def replay(sources):
        return insights._parse_sample_sources(
            sources, 1024 * 1024, 1024 * 1024, 16 * 1024 * 1024, discovery
        )

    original, _, cold = replay([live, archive])
    assert cold["compressed_sources_read"] == 1
    assert cold["compressed_stream_digests_reused"] == 0
    replay([live])
    restored, _, warm = replay([live, archive])
    assert restored == original
    assert warm["compressed_sources_read"] == 1
    may_reuse = int(
        insights._archive_stat_identity_supported(compressed, compressed.stat().st_dev)
        and compressed.stat().st_ctime_ns % 1_000_000_000 != 0
    )
    assert warm["compressed_stream_digests_reused"] == may_reuse


def test_truncated_archived_zstd_is_omitted_with_explicit_coverage(tmp_path):
    repo = tmp_path / "repo"
    repo.mkdir()
    archive_root = tmp_path / "archived_sessions"
    uncompressed = _codex_session(tmp_path / "build", repo, "truncated-history")
    _zstd_copy(
        uncompressed,
        archive_root / "rollout-2026-09-03T00-00-00-truncated-history.jsonl.zst",
        truncate=4,
    )

    packet = insights.sample_conversation_context(
        repo,
        "continuity recovery trail",
        codex_sessions_root=tmp_path / "no-live-sessions",
        codex_archived_sessions_root=archive_root,
        antigravity_root=tmp_path / "none",
    )

    assert packet["selected_section_count"] == 0
    assert packet["catalogue_receipt"]["compressed_sources_omitted"] == 1
    assert packet["catalogue_receipt"]["compressed_sources_incomplete"] == 1
    assert packet["source_coverage"]["complete_history_review"] is False
    assert not (repo / ".agents/working/conversation-catalogue-v1.json").exists()


def test_unselected_archive_checkpoint_survives_until_source_identity_changes(
    tmp_path, monkeypatch
):
    repo = tmp_path / "repo"
    repo.mkdir()
    archive_root = tmp_path / "archived_sessions"
    older_plain = _codex_session(tmp_path / "build", repo, "older-history")
    older = _zstd_copy(
        older_plain,
        archive_root / "rollout-2026-09-03T00-00-00-older-history.jsonl.zst",
    )
    newer = _zstd_copy(
        _codex_session(tmp_path / "build", repo, "newer-history"),
        archive_root / "rollout-2026-09-03T00-00-00-newer-history.jsonl.zst",
    )
    catalogue = repo / ".agents/working/conversation-catalogue-v1.json"

    def sample():
        return insights.sample_conversation_context(
            repo,
            "continuity recovery trail",
            codex_sessions_root=tmp_path / "no-live-sessions",
            codex_archived_sessions_root=archive_root,
            antigravity_root=tmp_path / "none",
            now=APPLY_TIME,
        )

    sample()
    original_bytes = catalogue.read_bytes()
    assert set(json.loads(original_bytes)["archive_checkpoints"]) == {
        str(older),
        str(newer),
    }
    select_sources = insights._select_sample_sources
    replace_older = False

    def select_newer(source_order, maximum_sources, maximum_bytes):
        if replace_older:
            with older_plain.open("ab") as handle:
                handle.write(b'{"type":"excluded-event"}\n')
            _zstd_copy(older_plain, older)
        return select_sources(
            [source for source in source_order if source["source_path"] == str(newer)],
            maximum_sources,
            maximum_bytes,
        )

    monkeypatch.setattr(insights, "_select_sample_sources", select_newer)
    warm = sample()
    assert warm["source_coverage"]["unsampled"] == 1
    assert warm["sections"] and all(
        section["source_path"] == str(newer) for section in warm["sections"]
    )
    assert catalogue.read_bytes() == original_bytes

    replace_older = True
    changed = sample()
    assert changed["source_coverage"]["unsampled"] == 1
    assert changed["sections"] == warm["sections"]
    assert set(json.loads(catalogue.read_bytes())["archive_checkpoints"]) == {
        str(newer)
    }


def test_archived_zstd_without_cli_is_reported_as_unavailable(tmp_path, monkeypatch):
    repo = tmp_path / "repo"
    repo.mkdir()
    archive_root = tmp_path / "archived_sessions"
    uncompressed = _codex_session(tmp_path / "build", repo, "unsupported-history")
    _zstd_copy(
        uncompressed,
        archive_root / "rollout-2026-09-03T00-00-00-unsupported-history.jsonl.zst",
    )
    monkeypatch.setattr(insights.shutil, "which", lambda _name: None)

    packet = insights.sample_conversation_context(
        repo,
        "continuity",
        codex_sessions_root=tmp_path / "no-live-sessions",
        codex_archived_sessions_root=archive_root,
        antigravity_root=tmp_path / "none",
    )

    assert packet["source_count"] == 0
    assert packet["catalogue_receipt"]["compressed_sources_omitted"] == 1
    assert packet["catalogue_receipt"]["compressed_sources_omitted_during_read"] == 0
    assert packet["source_coverage"]["compressed_discovery_omissions"] == 1
    assert packet["source_coverage"]["compressed_sources_omitted_during_read"] == 0


def test_archived_zstd_stops_at_first_foreign_workspace_metadata(tmp_path):
    executable = shutil.which("zstd")
    if executable is None:
        pytest.skip("zstd CLI is unavailable")
    repo = tmp_path / "repo"
    foreign_repo = tmp_path / "foreign-repo"
    repo.mkdir()
    foreign_repo.mkdir()
    archive_root = tmp_path / "archived_sessions"
    raw = (
        b"\n".join(
            [
                _metadata_record(foreign_repo, "foreign-first"),
                _metadata_record(repo, "matching-later"),
                json.dumps(
                    {
                        "type": "response_item",
                        "payload": {
                            "type": "message",
                            "role": "user",
                            "content": [{"text": "FOREIGN SENTINEL MUST NOT EMIT"}],
                        },
                    }
                ).encode(),
            ]
        )
        + b"\n"
    )
    compressed = subprocess.run(
        [executable, "-q", "-c"],
        input=raw,
        check=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    ).stdout
    archive = archive_root / "rollout-2026-09-03T00-00-00-foreign-first.jsonl.zst"
    archive.parent.mkdir(parents=True, exist_ok=True)
    archive.write_bytes(compressed)

    report = insights.discover_conversations(
        repo,
        codex_sessions_root=tmp_path / "no-live-sessions",
        codex_archived_sessions_root=archive_root,
        antigravity_root=tmp_path / "none",
    )

    assert report["source_count"] == 0
    assert report["scan"]["codex"]["foreign_workspace_sources"] == 1
    assert "FOREIGN SENTINEL" not in json.dumps(report)


def test_archived_zstd_rejects_oversized_ambiguous_metadata_prefix(tmp_path):
    executable = shutil.which("zstd")
    if executable is None:
        pytest.skip("zstd CLI is unavailable")
    repo = tmp_path / "repo"
    foreign_repo = tmp_path / "foreign-repo"
    repo.mkdir()
    foreign_repo.mkdir()
    raw = (
        b"\n".join(
            [
                json.dumps(
                    {
                        "type": "session_meta",
                        "payload": {
                            "id": "oversized-foreign-first",
                            "cwd": str(foreign_repo),
                            "padding": "x" * 400,
                        },
                    }
                ).encode(),
                json.dumps(
                    {
                        "type": "response_item",
                        "payload": {
                            "type": "message",
                            "role": "user",
                            "content": [{"text": "FOREIGN SENTINEL MUST NOT EMIT"}],
                        },
                    }
                ).encode(),
                _metadata_record(repo, "matching-later"),
            ]
        )
        + b"\n"
    )
    compressed = subprocess.run(
        [executable, "-q", "-c"],
        input=raw,
        check=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    ).stdout
    archive = tmp_path / "ambiguous-prefix.jsonl.zst"
    archive.write_bytes(compressed)

    metadata, status = insights._codex_zstd_metadata(
        archive,
        repo,
        maximum_scan_bytes=4096,
        maximum_line_bytes=256,
    )

    assert metadata is None
    assert status == "ambiguous_metadata_prefix"


def test_archived_zstd_metadata_skips_json_integer_limit_failure(tmp_path):
    executable = shutil.which("zstd")
    if executable is None:
        pytest.skip("zstd CLI is unavailable")
    repo = tmp_path / "repo"
    repo.mkdir()
    archive_root = tmp_path / "archived_sessions"
    raw = (
        b"\n".join(
            [
                b'{"oversized_integer":' + b"9" * 5000 + b"}",
                _metadata_record(repo, "after-invalid-record"),
                json.dumps(
                    {
                        "type": "response_item",
                        "payload": {
                            "type": "message",
                            "role": "user",
                            "content": [{"text": "continuity remains available"}],
                        },
                    }
                ).encode(),
            ]
        )
        + b"\n"
    )
    compressed = subprocess.run(
        [executable, "-q", "-c"],
        input=raw,
        check=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    ).stdout
    archive = archive_root / "rollout-2026-09-03T00-00-00-after-invalid.jsonl.zst"
    archive.parent.mkdir(parents=True, exist_ok=True)
    archive.write_bytes(compressed)

    packet = insights.sample_conversation_context(
        repo,
        "continuity",
        codex_sessions_root=tmp_path / "no-live-sessions",
        codex_archived_sessions_root=archive_root,
        antigravity_root=tmp_path / "none",
    )

    assert any(
        "continuity remains available" in item["content"] for item in packet["sections"]
    )
    assert packet["parser_stats"]["invalid_lines"] == 1


@pytest.mark.parametrize("invalid_cwd", [chr(0xD800), "bad\x00cwd", "."])
def test_archived_zstd_invalid_workspace_path_is_rejected(
    tmp_path, monkeypatch, invalid_cwd
):
    repo = tmp_path / "repo"
    repo.mkdir()
    monkeypatch.chdir(repo)
    source_jsonl = tmp_path / "source.jsonl"
    source_jsonl.write_text(
        json.dumps(
            {
                "type": "session_meta",
                "payload": {"cwd": invalid_cwd, "id": "invalid-cwd"},
            }
        )
        + "\n",
        encoding="utf-8",
    )
    archive = _zstd_copy(
        source_jsonl,
        tmp_path
        / "archived_sessions"
        / "rollout-2026-09-03T00-00-00-invalid-cwd.jsonl.zst",
    )

    report = insights.discover_conversations(
        repo,
        codex_sessions_root=tmp_path / "no-live-sessions",
        codex_archived_sessions_root=archive.parent,
        antigravity_root=tmp_path / "none",
    )

    assert report["source_count"] == 0
    assert report["scan"]["codex"]["foreign_workspace_sources"] == 1


@pytest.mark.parametrize(
    "bad_record_kind",
    ["unhashable_role", "lone_surrogate", "lone_surrogate_timestamp"],
)
def test_archived_zstd_invalid_records_are_omitted_and_bytes_are_charged(
    tmp_path, bad_record_kind
):
    repo = tmp_path / "repo"
    repo.mkdir()
    archive_root = tmp_path / "archived_sessions"
    source_jsonl = tmp_path / "source.jsonl"
    if bad_record_kind == "unhashable_role":
        bad_record = {
            "type": "response_item",
            "payload": {"type": "message", "role": [], "content": []},
        }
    elif bad_record_kind == "lone_surrogate":
        bad_record = {
            "type": "response_item",
            "payload": {
                "type": "message",
                "role": "user",
                "content": [{"text": "continuity " + chr(0xD800)}],
            },
        }
    else:
        bad_record = {
            "type": "response_item",
            "timestamp": chr(0xD800),
            "payload": {
                "type": "message",
                "role": "user",
                "content": [{"text": "continuity is still attributable"}],
            },
        }
    source_jsonl.write_bytes(
        _metadata_record(repo, "malformed-record")
        + b"\n"
        + json.dumps(bad_record).encode()
        + b"\n"
    )
    compressed = _zstd_copy(
        source_jsonl,
        archive_root / "rollout-2026-09-03T00-00-00-malformed-record.jsonl.zst",
    )
    discovery = insights.discover_conversations(
        repo,
        codex_sessions_root=tmp_path / "no-live-sessions",
        codex_archived_sessions_root=archive_root,
        antigravity_root=tmp_path / "none",
    )
    source = discovery["sources"][0]
    counters = {
        "metadata_bytes_read": 0,
        "compressed_decompressed_bytes_read": 0,
        "compressed_sources_omitted": 0,
        "compressed_sources_omitted_during_read": 0,
        "compressed_sources_incomplete": 0,
        "compressed_source_timeouts": 0,
        "compressed_source_omission_reasons": {},
        "compressed_parser_stats": {
            "invalid_lines": 0,
            "oversized_lines": 0,
            "excluded_records": 0,
        },
    }

    sections = insights._compressed_codex_sections(
        source,
        repo,
        1024 * 1024,
        1024 * 1024,
        1024 * 1024,
        counters,
        5.0,
    )

    assert sections == []
    assert counters["compressed_source_omission_reasons"]["invalid_record"] == 1
    assert counters["compressed_sources_omitted_during_read"] == 1
    assert (
        counters["compressed_decompressed_bytes_read"] > counters["metadata_bytes_read"]
    )
    assert Path(source["source_path"]) == compressed


def test_archived_zstd_revalidation_does_not_read_when_byte_budget_is_exhausted(
    tmp_path,
):
    repo = tmp_path / "repo"
    repo.mkdir()
    uncompressed = _codex_session(tmp_path / "build", repo, "exhausted-budget")
    compressed = _zstd_copy(
        uncompressed,
        tmp_path
        / "archived_sessions"
        / "rollout-2026-09-03T00-00-00-exhausted-budget.jsonl.zst",
    )
    discovery = insights.discover_conversations(
        repo,
        codex_sessions_root=tmp_path / "no-live-sessions",
        codex_archived_sessions_root=compressed.parent,
        antigravity_root=tmp_path / "none",
    )
    source = discovery["sources"][0]
    counters = {
        "metadata_bytes_read": 0,
        "compressed_decompressed_bytes_read": 0,
        "compressed_sources_omitted": 0,
        "compressed_sources_omitted_during_read": 0,
        "compressed_sources_incomplete": 0,
        "compressed_source_omission_reasons": {},
    }

    sections = insights._compressed_codex_sections(
        source, repo, 1024, 1024, 0, counters, 5.0
    )

    assert sections == []
    assert counters["metadata_bytes_read"] == 0
    assert counters["compressed_decompressed_bytes_read"] == 0
    assert counters["compressed_source_omission_reasons"]["byte_limit"] == 1


def test_archived_zstd_retained_section_cap_omits_whole_source(tmp_path, monkeypatch):
    repo = tmp_path / "repo"
    repo.mkdir()
    uncompressed = _codex_session(tmp_path / "build", repo, "retained-cap")
    compressed = _zstd_copy(
        uncompressed,
        tmp_path
        / "archived_sessions"
        / "rollout-2026-09-03T00-00-00-retained-cap.jsonl.zst",
    )
    discovery = insights.discover_conversations(
        repo,
        codex_sessions_root=tmp_path / "no-live-sessions",
        codex_archived_sessions_root=compressed.parent,
        antigravity_root=tmp_path / "none",
    )
    monkeypatch.setattr(insights, "ZSTD_MAXIMUM_RETAINED_SECTION_BYTES", 1)
    counters = {
        "metadata_bytes_read": 0,
        "compressed_decompressed_bytes_read": 0,
        "compressed_sources_omitted": 0,
        "compressed_sources_omitted_during_read": 0,
        "compressed_sources_incomplete": 0,
        "compressed_source_timeouts": 0,
        "compressed_source_omission_reasons": {},
        "compressed_parser_stats": {
            "invalid_lines": 0,
            "oversized_lines": 0,
            "excluded_records": 0,
        },
    }

    sections = insights._compressed_codex_sections(
        discovery["sources"][0],
        repo,
        1024 * 1024,
        1024 * 1024,
        1024 * 1024,
        counters,
        5.0,
    )

    assert sections == []
    assert counters["compressed_source_omission_reasons"]["retained_text_limit"] == 1
    assert counters["compressed_retained_section_count"] == 0
    assert counters["compressed_decompressed_bytes_read"] > 0


def test_archived_zstd_reader_uses_verified_open_file_after_path_swap(
    tmp_path, monkeypatch
):
    repo = tmp_path / "repo"
    repo.mkdir()
    uncompressed = _codex_session(tmp_path / "build", repo, "path-swap")
    archive = _zstd_copy(
        uncompressed,
        tmp_path
        / "archived_sessions"
        / "rollout-2026-09-03T00-00-00-path-swap.jsonl.zst",
    )
    original_identity = insights._source_identity(archive)
    displaced = archive.with_suffix(".displaced")
    real_popen = insights.subprocess.Popen

    def replace_path_after_open(arguments, **kwargs):
        assert len(arguments) == 4
        assert kwargs["stdin"].fileno() >= 0
        archive.rename(displaced)
        archive.write_bytes(b"replacement at the original path")
        return real_popen(arguments, **kwargs)

    monkeypatch.setattr(insights.subprocess, "Popen", replace_path_after_open)

    with pytest.raises(insights._UnstableConversationSource):
        insights._codex_zstd_metadata(archive, repo, 1024 * 1024, 1024 * 1024)

    displaced_identity = insights._source_identity(displaced)
    assert displaced_identity["device"] == original_identity["device"]
    assert displaced_identity["inode"] == original_identity["inode"]
    assert displaced_identity["size"] == original_identity["size"]


def test_discovery_cap_preserves_older_secondary_client_and_primary_recency(
    tmp_path,
):
    repo = tmp_path / "repo"
    repo.mkdir()
    codex_root = tmp_path / "codex-sessions"
    antigravity_root = tmp_path / "antigravity"
    for index in range(5):
        _codex_session(codex_root, repo, f"recent-codex-{index}")
    database, transcript = _antigravity_conversation(
        antigravity_root, repo, "older-antigravity"
    )
    old_timestamp = 1_600_000_000
    os.utime(database, (old_timestamp, old_timestamp))
    os.utime(transcript, (old_timestamp, old_timestamp))

    contract = json.loads(insights.CONTRACT_PATH.read_text(encoding="utf-8"))
    limits = contract["conversation_insight_import"]["sampling"]["limits"]
    limits["maximum_discovered_sources"] = 3
    limits["minimum_sources_per_available_client"] = 1
    contract_path = tmp_path / "contract.json"
    contract_path.write_text(json.dumps(contract), encoding="utf-8")

    report = insights.discover_conversations(
        repo,
        contract_path=contract_path,
        codex_sessions_root=codex_root,
        antigravity_root=antigravity_root,
    )

    assert report["source_count"] == 3
    assert report["truncated"] is True
    assert report["source_count_by_client"] == {"codex": 2, "antigravity": 1}
    assert report["sources"][0]["client"] == "codex"
    assert next(
        source for source in report["sources"] if source["client"] == "antigravity"
    )["source_path"] == str(transcript)


@pytest.mark.parametrize(
    ("maximum", "minimum", "expected_clients"),
    [
        (1, 2, ["codex"]),
        (2, 1, ["codex", "antigravity"]),
    ],
)
def test_discovery_cap_is_deterministic_below_and_at_attainable_client_floor(
    tmp_path, maximum, minimum, expected_clients
):
    repo = tmp_path / "repo"
    repo.mkdir()
    codex_root = tmp_path / "codex-sessions"
    antigravity_root = tmp_path / "antigravity"
    for index in range(3):
        _codex_session(codex_root, repo, f"codex-{index}")
    _antigravity_conversation(antigravity_root, repo)

    contract = json.loads(insights.CONTRACT_PATH.read_text(encoding="utf-8"))
    limits = contract["conversation_insight_import"]["sampling"]["limits"]
    limits["maximum_discovered_sources"] = maximum
    limits["minimum_sources_per_available_client"] = minimum
    contract_path = tmp_path / "contract.json"
    contract_path.write_text(json.dumps(contract), encoding="utf-8")

    report = insights.discover_conversations(
        repo,
        contract_path=contract_path,
        codex_sessions_root=codex_root,
        antigravity_root=antigravity_root,
    )

    assert report["source_count"] == maximum
    assert [source["client"] for source in report["sources"]] == expected_clients


def test_discovery_cap_stratifies_codex_history_instead_of_recent_only(tmp_path):
    repo = tmp_path / "repo"
    repo.mkdir()
    codex_root = tmp_path / "codex"
    sources = []
    for index in range(100):
        source = _codex_session(codex_root, repo, f"history-{index:03d}")
        modified = 1_700_000_000 - index
        os.utime(source, (modified, modified))
        sources.append(source)

    contract = json.loads(insights.CONTRACT_PATH.read_text(encoding="utf-8"))
    limits = contract["conversation_insight_import"]["sampling"]["limits"]
    limits["maximum_discovered_sources"] = 10
    contract_path = tmp_path / "contract.json"
    contract_path.write_text(json.dumps(contract), encoding="utf-8")

    report = insights.discover_conversations(
        repo,
        contract_path=contract_path,
        codex_sessions_root=codex_root,
        antigravity_root=tmp_path / "none",
    )

    ids = {source["conversation_id"] for source in report["sources"]}
    assert report["source_count"] == 10
    assert report["truncated"] is True
    assert "history-099" in ids
    assert "history-000" in ids


def test_sampler_selects_work_sections_redacts_and_preserves_sources(tmp_path):
    repo = tmp_path / "repo"
    repo.mkdir()
    codex_root = tmp_path / "codex-sessions"
    antigravity_root = tmp_path / "antigravity"
    codex_source = _codex_session(codex_root, repo)
    database, antigravity_source = _antigravity_conversation(antigravity_root, repo)
    sources = [codex_source, database, antigravity_source]
    before = {path: (path.read_bytes(), path.stat().st_mtime_ns) for path in sources}

    packet = insights.sample_conversation_context(
        repo,
        "continuity ontology open loop",
        codex_sessions_root=codex_root,
        antigravity_root=antigravity_root,
        now=datetime(2026, 9, 3, 2, 0, tzinfo=timezone.utc),
    )

    content = "\n".join(section["content"] for section in packet["sections"])
    assert "Please preserve continuity" in content
    assert "Continuity was verified" in content
    assert "relevant ontology" in content
    assert "client acceptance remains" in content
    assert "hunter2" not in content
    assert "password=[redacted]" in content
    assert "DEVELOPER TEXT" not in content
    assert "INJECTED TEXT" not in content
    assert "INTERNAL GOAL" not in content
    assert "COMMENTARY TEXT" not in content
    assert "THINKING TEXT" not in content
    assert "TOOL TEXT" not in content
    assert packet["query_text_stored"] is False
    assert "query" not in packet
    assert packet["packet_bytes"] <= 16384
    assert packet["selection_policy"]["selection_floors"] == [
        "newest sources per available client",
        (
            "highest-relevance section first and best available section per "
            "client before remaining relevance order"
        ),
    ]
    assert packet["memory_boundary"] == {
        "output_persisted": False,
        "output_is_memory_tier": False,
        "durable_memory_written": False,
        "original_sources_mutated": False,
        "complete_conversations_copied": False,
    }
    assert any(section["redaction_count"] == 1 for section in packet["sections"])
    assert {
        (section["client"], section["section_kind"]) for section in packet["sections"]
    } == {
        ("codex", "user_request"),
        ("codex", "assistant_outcome"),
        ("antigravity", "user_request"),
        ("antigravity", "assistant_outcome"),
    }
    for path, original in before.items():
        assert (path.read_bytes(), path.stat().st_mtime_ns) == original


def test_sampler_keeps_relevant_sections_ahead_of_newer_vague_sections(
    tmp_path,
):
    repo = tmp_path / "repo"
    repo.mkdir()
    codex_root = tmp_path / "codex-sessions"
    source = _codex_session(codex_root, repo)
    later_records = [
        {
            "timestamp": "2026-09-03T00:00:06Z",
            "type": "response_item",
            "payload": {
                "type": "message",
                "role": "user",
                "content": [
                    {
                        "text": (
                            "Identify the completed task, current next task, and "
                            "explicit stop boundaries from conversation context."
                        )
                    }
                ],
            },
        },
        {
            "timestamp": "2026-09-03T00:00:07Z",
            "type": "response_item",
            "payload": {
                "type": "message",
                "role": "assistant",
                "phase": "final_answer",
                "content": [
                    {
                        "text": (
                            "The completed task is T403, the current next task is "
                            "T606, and the explicit stop boundaries are preserved."
                        )
                    }
                ],
            },
        },
        {
            "timestamp": "2026-09-03T01:00:00Z",
            "type": "response_item",
            "payload": {
                "type": "message",
                "role": "user",
                "content": [{"text": "Continue to the next step."}],
            },
        },
        {
            "timestamp": "2026-09-03T01:00:01Z",
            "type": "response_item",
            "payload": {
                "type": "message",
                "role": "assistant",
                "phase": "final_answer",
                "content": [{"text": "T503 is complete. T702 is current."}],
            },
        },
    ]
    with source.open("a", encoding="utf-8") as handle:
        for record in later_records:
            handle.write(json.dumps(record) + "\n")

    packet = insights.sample_conversation_context(
        repo,
        (
            "Identify the completed task, current next task, and explicit stop "
            "boundaries from conversation context."
        ),
        codex_sessions_root=codex_root,
        antigravity_root=tmp_path / "no-antigravity",
    )

    assert packet["sections"][0]["content"].startswith("Identify the completed task")
    assert packet["sections"][1]["content"] == (
        "The completed task is T403, the current next task is T606, and the "
        "explicit stop boundaries are preserved."
    )
    assert packet["sections"][0]["role"] == "user"
    assert packet["sections"][1]["role"] == "assistant"


def test_sampler_keeps_newest_relevant_owner_correction_ahead_of_old_summary(
    tmp_path,
):
    repo = tmp_path / "repo"
    repo.mkdir()
    codex_root = tmp_path / "codex-sessions"
    old_path = codex_root / "2026/09/03/rollout-2026-09-03T00-00-00-old.jsonl"
    current_path = codex_root / "2026/09/10/rollout-2026-09-10T22-20-00-current.jsonl"
    _write_jsonl(
        old_path,
        [
            {
                "timestamp": "2026-09-03T00:00:00Z",
                "type": "session_meta",
                "payload": {"id": "old", "cwd": str(repo)},
            },
            {
                "timestamp": "2026-09-03T00:00:01Z",
                "type": "response_item",
                "payload": {
                    "type": "message",
                    "role": "assistant",
                    "phase": "final_answer",
                    "content": [
                        {
                            "text": (
                                "Verified stale state context retrieval CPU loop error "
                                "checking. The old implementation was completed and "
                                "the remaining architecture was planned."
                            )
                        }
                    ],
                },
            },
        ],
    )
    _write_jsonl(
        current_path,
        [
            {
                "timestamp": "2026-09-10T22:20:00Z",
                "type": "session_meta",
                "payload": {"id": "current", "cwd": str(repo)},
            },
            {
                "timestamp": "2026-09-10T22:24:00Z",
                "type": "response_item",
                "payload": {
                    "type": "message",
                    "role": "assistant",
                    "phase": "final_answer",
                    "content": [
                        {
                            "text": (
                                "The audit found stale frontier state and an "
                                "unbounded CPU animation."
                            )
                        }
                    ],
                },
            },
            {
                "timestamp": "2026-09-10T22:39:00Z",
                "type": "response_item",
                "payload": {
                    "type": "message",
                    "role": "user",
                    "content": [
                        {
                            "text": (
                                "The stale state is wrong. Fix context retrieval and "
                                "the CPU loop now."
                            )
                        }
                    ],
                },
            },
        ],
    )

    packet = insights.sample_conversation_context(
        repo,
        "Fix the stale state, context retrieval, CPU loop, and error checking.",
        codex_sessions_root=codex_root,
        antigravity_root=tmp_path / "no-antigravity",
    )

    assert packet["sections"][0]["role"] == "user"
    assert packet["sections"][0]["conversation_id"] == "current"
    assert packet["sections"][0]["content"].startswith("The stale state is wrong")
    assert packet["sections"][1]["role"] == "assistant"
    assert packet["sections"][1]["conversation_id"] == "current"


def test_sampler_opt_in_excludes_only_unanswered_current_query_echo(tmp_path, capsys):
    repo = tmp_path / "repo"
    repo.mkdir()
    codex_root = tmp_path / "codex-sessions"
    source = codex_root / "2026/09/10/rollout-2026-09-10T22-20-00-current.jsonl"
    query = "Which corrected decision should we preserve?"
    _write_jsonl(
        source,
        [
            {
                "timestamp": "2026-09-10T22:20:00Z",
                "type": "session_meta",
                "payload": {"id": "current", "cwd": str(repo)},
            },
            {
                "timestamp": "2026-09-10T22:21:00Z",
                "type": "response_item",
                "payload": {
                    "type": "message",
                    "role": "user",
                    "content": [
                        {
                            "text": (
                                "The corrected decision is to preserve "
                                "the sapphire lane."
                            )
                        }
                    ],
                },
            },
            {
                "timestamp": "2026-09-10T22:22:00Z",
                "type": "response_item",
                "payload": {
                    "type": "message",
                    "role": "assistant",
                    "phase": "final_answer",
                    "content": [{"text": "Sapphire lane preservation was verified."}],
                },
            },
            {
                "timestamp": "2026-09-10T22:39:00Z",
                "type": "response_item",
                "payload": {
                    "type": "message",
                    "role": "user",
                    "content": [
                        {"text": " Which  corrected decision should we preserve?\r\n "}
                    ],
                },
            },
        ],
    )
    before = source.read_bytes()
    roots = {
        "codex_sessions_root": codex_root,
        "antigravity_root": tmp_path / "no-antigravity",
    }

    default_packet = insights.sample_conversation_context(repo, query, **roots)
    filtered_packet = insights.sample_conversation_context(
        repo, query, exclude_unanswered_query_echo=True, **roots
    )

    assert any(section["content"] == query for section in default_packet["sections"])
    assert filtered_packet["candidate_section_count"] == 2
    assert not any(
        section["content"] == query for section in filtered_packet["sections"]
    )
    assert any(
        "sapphire lane" in section["content"] for section in filtered_packet["sections"]
    )
    assert source.read_bytes() == before

    assert (
        insights.main(
            [
                "sample",
                "--repo-scope",
                str(repo),
                "--query-hex",
                query.encode("utf-8").hex(),
                "--exclude-unanswered-query-echo",
                "--codex-sessions-root",
                str(codex_root),
                "--antigravity-root",
                str(tmp_path / "no-antigravity"),
                "--compact",
            ]
        )
        == 0
    )
    cli_packet = json.loads(capsys.readouterr().out)
    assert cli_packet["candidate_section_count"] == 2
    assert source.read_bytes() == before


def test_sampler_echo_filter_keeps_completed_match_and_unmatched_summary(tmp_path):
    repo = tmp_path / "repo"
    repo.mkdir()
    codex_root = tmp_path / "codex-sessions"
    source = codex_root / "2026/09/10/rollout-2026-09-10T22-20-00-current.jsonl"
    query = "Which corrected decision should we preserve?"
    records = [
        {
            "timestamp": "2026-09-10T22:20:00Z",
            "type": "session_meta",
            "payload": {"id": "current", "cwd": str(repo)},
        },
        {
            "timestamp": "2026-09-10T22:21:00Z",
            "type": "response_item",
            "payload": {
                "type": "message",
                "role": "user",
                "content": [{"text": query}],
            },
        },
        {
            "timestamp": "2026-09-10T22:22:00Z",
            "type": "response_item",
            "payload": {
                "type": "message",
                "role": "assistant",
                "phase": "final_answer",
                "content": [{"text": "Preserve the sapphire lane."}],
            },
        },
    ]
    _write_jsonl(source, records)
    roots = {
        "codex_sessions_root": codex_root,
        "antigravity_root": tmp_path / "no-antigravity",
        "exclude_unanswered_query_echo": True,
    }

    completed = insights.sample_conversation_context(repo, query, **roots)
    assert any(section["content"] == query for section in completed["sections"])

    records.append(
        {
            "timestamp": "2026-09-10T22:39:00Z",
            "type": "response_item",
            "payload": {
                "type": "message",
                "role": "user",
                "content": [{"text": query}],
            },
        }
    )
    _write_jsonl(source, records)
    repeated = insights.sample_conversation_context(repo, query, **roots)
    matching = [
        section for section in repeated["sections"] if section["content"] == query
    ]
    assert len(matching) == 1
    assert matching[0]["locator"] == "response_item:line:2:part:0"

    records[-1]["payload"]["content"] = [
        {"text": "Please recover the detailed corrected sapphire decision."}
    ]
    _write_jsonl(source, records)
    summary = insights.sample_conversation_context(repo, "sapphire decision", **roots)
    assert any(
        "Please recover the detailed" in section["content"]
        for section in summary["sections"]
    )


def test_sampler_echo_filter_covers_unanswered_antigravity_input(tmp_path):
    repo = tmp_path / "repo"
    repo.mkdir()
    antigravity_root = tmp_path / "antigravity"
    _, transcript = _antigravity_conversation(antigravity_root, repo)
    query = "What ontology decision is current?"
    with transcript.open("a", encoding="utf-8") as handle:
        handle.write(
            json.dumps(
                {
                    "type": "USER_INPUT",
                    "step_index": 5,
                    "created_at": "2026-09-03T01:00:03Z",
                    "content": query,
                }
            )
            + "\n"
        )

    packet = insights.sample_conversation_context(
        repo,
        query,
        codex_sessions_root=tmp_path / "no-codex",
        antigravity_root=antigravity_root,
        exclude_unanswered_query_echo=True,
    )

    assert packet["candidate_section_count"] == 2
    assert all(section["content"] != query for section in packet["sections"])
    assert any(
        "client acceptance remains" in section["content"]
        for section in packet["sections"]
    )
    terms = insights._query_terms("Finish fixes. Check server.py and assessment.")
    assert "server.py" in terms
    assert "assessment" in terms
    assert "assessment." not in terms
    assert "fixes." not in terms
    assert "finish" not in terms
    assert "continue" not in terms
    conversational_terms = insights._query_terms(
        "ok lets proceed to the next steps and get what you mentioned finished,great"
    )
    assert conversational_terms == set()
    assert (
        insights._relevance_terms(
            "ok lets proceed to the next steps and get what you mentioned "
            "finished,great work"
        )
        == set()
    )


def test_antigravity_transcript_text_cannot_fake_workspace_binding(tmp_path):
    repo = tmp_path / "repo"
    repo.mkdir()
    foreign_repo = tmp_path / "foreign"
    foreign_repo.mkdir()
    antigravity_root = tmp_path / "antigravity"
    _antigravity_conversation(
        antigravity_root,
        foreign_repo,
        "foreign-conversation",
        transcript_mentions=f"This text merely mentions {repo}",
    )

    report = insights.discover_conversations(
        repo,
        codex_sessions_root=tmp_path / "no-codex",
        antigravity_root=antigravity_root,
    )

    assert report["source_count"] == 0
    assert report["scan"]["antigravity"]["files_examined"] == 1
    assert report["scan"]["antigravity"]["workspace_matches"] == 0


def test_sampler_source_ceiling_keeps_both_available_clients(tmp_path):
    repo = tmp_path / "repo"
    repo.mkdir()
    codex_root = tmp_path / "codex-sessions"
    antigravity_root = tmp_path / "antigravity"
    for index in range(25):
        _codex_session(codex_root, repo, f"codex-{index:02d}")
    for index in range(4):
        _antigravity_conversation(antigravity_root, repo, f"antigravity-{index:02d}")

    packet = insights.sample_conversation_context(
        repo,
        "continuity ontology",
        codex_sessions_root=codex_root,
        antigravity_root=antigravity_root,
    )

    assert packet["source_count"] == 24
    assert packet["source_count_by_client"] == {"codex": 20, "antigravity": 4}
    assert {section["client"] for section in packet["sections"]} == {
        "codex",
        "antigravity",
    }


def test_sampler_skips_invalid_and_oversized_lines(tmp_path):
    repo = tmp_path / "repo"
    repo.mkdir()
    codex_root = tmp_path / "codex-sessions"
    source = _codex_session(codex_root, repo)
    with source.open("ab") as handle:
        handle.write(b"{invalid json\n")
        handle.write(b"x" * (1024 * 1024 + 1) + b"\n")

    ordinary = insights.sample_conversation_context(
        repo,
        "continuity",
        codex_sessions_root=codex_root,
        antigravity_root=tmp_path / "no-antigravity",
    )
    assert ordinary["catalogue_receipt"]["full_scan_bytes"] <= 512 * 1024

    # Ordinary cold scans cap at 512 KiB; history_review scans the full file
    # against the 1 MiB maximum_line_bytes contract.
    packet = insights.sample_conversation_context(
        repo,
        "continuity",
        codex_sessions_root=codex_root,
        antigravity_root=tmp_path / "no-antigravity",
        history_review=True,
    )

    assert packet["parser_stats"]["invalid_lines"] == 1
    assert packet["parser_stats"]["oversized_lines"] == 1
    assert any(
        "Please preserve continuity" in item["content"] for item in packet["sections"]
    )


def test_sampler_rejects_query_over_provisional_limit(tmp_path):
    repo = tmp_path / "repo"
    repo.mkdir()

    with pytest.raises(insights.ConversationInsightError, match="32768-character"):
        insights.sample_conversation_context(
            repo,
            "x" * 32769,
            codex_sessions_root=tmp_path / "no-codex",
            antigravity_root=tmp_path / "no-antigravity",
        )


def test_sampler_reduces_large_request_and_preserves_final_constraint(tmp_path):
    repo = tmp_path / "repo"
    repo.mkdir()
    codex_root = tmp_path / "codex-sessions"
    source = _codex_session(codex_root, repo)
    with source.open("a", encoding="utf-8") as handle:
        handle.write(
            json.dumps(
                {
                    "timestamp": "2026-09-03T02:00:00Z",
                    "type": "response_item",
                    "payload": {
                        "type": "message",
                        "role": "user",
                        "content": [
                            {
                                "text": (
                                    "The final non-negotiable constraint is to "
                                    "preserve "
                                    "the cobalt continuity receipt."
                                )
                            }
                        ],
                    },
                }
            )
            + "\n"
        )

    request = (
        "Assess the context strategy. "
        + "Routine background detail. " * 120
        + "The final non-negotiable constraint is to preserve the cobalt "
        "continuity receipt."
    )
    packet = insights.sample_conversation_context(
        repo,
        request,
        codex_sessions_root=codex_root,
        antigravity_root=tmp_path / "no-antigravity",
    )

    assert packet["query_reduced"] is True
    assert packet["query_input_characters"] > 1000
    assert packet["query_intent_characters"] <= 1000
    assert "cobalt continuity receipt" in packet["sections"][0]["content"]


def test_sampler_uses_bounded_repository_relationships_across_wording(tmp_path):
    repo = tmp_path / "repo"
    repo.mkdir()
    (repo / "capability_ledger.json").write_text(
        json.dumps(
            {
                "purpose": (
                    "The Goldilocks budget connects automatic compaction with "
                    "preserving factual continuity and rejecting stale history."
                )
            }
        ),
        encoding="utf-8",
    )
    codex_root = tmp_path / "codex-sessions"
    source = _codex_session(codex_root, repo)
    with source.open("a", encoding="utf-8") as handle:
        for timestamp, text in (
            (
                "2026-09-03T02:00:00Z",
                "Automatic compaction must preserve factual continuity, "
                "not stale history.",
            ),
            ("2026-09-03T03:00:00Z", "The latest color theme is blue."),
        ):
            handle.write(
                json.dumps(
                    {
                        "timestamp": timestamp,
                        "type": "response_item",
                        "payload": {
                            "type": "message",
                            "role": "user",
                            "content": [{"text": text}],
                        },
                    }
                )
                + "\n"
            )

    packet = insights.sample_conversation_context(
        repo,
        "Find the Goldilocks budget decision.",
        codex_sessions_root=codex_root,
        antigravity_root=tmp_path / "no-antigravity",
    )

    assert "Automatic compaction" in packet["sections"][0]["content"]
    assert "repository relationship" in packet["sections"][0]["relevance_signals"]
    assert packet["selection_policy"]["relationship_sources"] == [
        "capability_ledger.json"
    ]


def test_sampler_accepts_a_smaller_native_packet_cap(tmp_path):
    repo = tmp_path / "repo"
    repo.mkdir()
    codex_root = tmp_path / "codex-sessions"
    _codex_session(codex_root, repo)

    with pytest.raises(
        insights.ConversationInsightError,
        match="conversation packet (?:metadata exceeds its limit|allowance is insufficient for useful continuity)",
    ):
        insights.sample_conversation_context(
            repo,
            "continuity",
            codex_sessions_root=codex_root,
            antigravity_root=tmp_path / "no-antigravity",
            maximum_packet_bytes=4096,
        )

    # Feasible payload budget includes useful evidence and exact envelope accounting
    packet = insights.sample_conversation_context(
        repo,
        "continuity",
        codex_sessions_root=codex_root,
        antigravity_root=tmp_path / "no-antigravity",
        maximum_packet_bytes=8192,
    )
    assert packet["packet_bytes"] <= 8192
    assert packet["packet_bytes"] == len(insights._document_bytes(packet))
    assert len(packet["sections"]) > 0
    assert packet["selection_policy"]["maximum_packet_bytes"] == 8192
    assert packet["selection_policy"]["configured_maximum_packet_bytes"] == 65536


@pytest.mark.parametrize("value", [0, -1, True, "4096"])
def test_sampler_rejects_invalid_native_packet_cap(tmp_path, value):
    repo = tmp_path / "repo"
    repo.mkdir()

    with pytest.raises(insights.ConversationInsightError, match="positive integer"):
        insights.sample_conversation_context(
            repo,
            "continuity",
            codex_sessions_root=tmp_path / "no-codex",
            antigravity_root=tmp_path / "no-antigravity",
            maximum_packet_bytes=value,
        )


def test_sampler_clamps_a_larger_native_allowance_to_its_provisional_cap(tmp_path):
    repo = tmp_path / "repo"
    repo.mkdir()

    packet = insights.sample_conversation_context(
        repo,
        "continuity",
        codex_sessions_root=tmp_path / "no-codex",
        antigravity_root=tmp_path / "no-antigravity",
        maximum_packet_bytes=131072,
    )

    assert packet["selection_policy"]["maximum_packet_bytes"] == 65536


def _catalogue_sample(repo, codex_root, antigravity_root, query="continuity"):
    return insights.sample_conversation_context(
        repo,
        query,
        codex_sessions_root=codex_root,
        antigravity_root=antigravity_root,
        now=datetime(2026, 9, 4, tzinfo=timezone.utc),
    )


def _append_codex_message(path, text, *, role="user"):
    record = {
        "type": "response_item",
        "timestamp": "2026-09-04T00:00:00Z",
        "payload": {
            "type": "message",
            "role": role,
            "phase": "final_answer" if role == "assistant" else None,
            "content": [{"text": text}],
        },
    }
    raw = (json.dumps(record) + "\n").encode()
    with path.open("ab") as handle:
        handle.write(raw)
    return raw


def _metadata_record(repo, conversation_id):
    return json.dumps(
        {"type": "session_meta", "payload": {"cwd": str(repo), "id": conversation_id}}
    ).encode()


def test_codex_metadata_oversized_fragments_cannot_prove_workspace(tmp_path):
    repo = tmp_path / "repo"
    repo.mkdir()
    path = tmp_path / "source.jsonl"
    forged = _metadata_record(repo, "forged")
    maximum_line_bytes = len(forged) + 16
    raw = b"x" * (maximum_line_bytes + 1) + forged + b"\n"
    path.write_bytes(raw)
    stats = {"metadata_bytes_read": 0}
    assert (
        insights._codex_metadata(path, repo, len(raw), maximum_line_bytes, stats)
        is None
    )
    assert stats["metadata_bytes_read"] == len(raw)


def test_codex_metadata_drains_oversized_line_and_preserves_physical_locator(tmp_path):
    repo = tmp_path / "repo"
    repo.mkdir()
    path = tmp_path / "source.jsonl"
    forged = _metadata_record(repo, "forged")
    genuine = _metadata_record(repo, "genuine")
    maximum_line_bytes = max(len(forged), len(genuine)) + 16
    raw = b"x" * (maximum_line_bytes + 1) + forged + b"\n" + genuine + b"\n"
    path.write_bytes(raw)
    stats = {"metadata_bytes_read": 0}
    metadata = insights._codex_metadata(path, repo, len(raw), maximum_line_bytes, stats)
    assert metadata["conversation_id"] == "genuine"
    assert metadata["workspace_evidence"] == "session_meta.cwd@line:2"
    assert metadata["workspace_proof_sha256"] == insights._sha256(genuine + b"\n")
    assert stats["metadata_bytes_read"] == len(raw)


def test_codex_metadata_budget_cut_cannot_authorize_a_valid_json_prefix(tmp_path):
    repo = tmp_path / "repo"
    repo.mkdir()
    path = tmp_path / "source.jsonl"
    prefix = _metadata_record(repo, "forged")
    path.write_bytes(prefix + b"INVALID_TRAILER\n")
    stats = {"metadata_bytes_read": 0}
    assert (
        insights._codex_metadata(path, repo, len(prefix), len(prefix) + 128, stats)
        is None
    )
    assert stats["metadata_bytes_read"] == len(prefix)
    # A complete JSON record at true source EOF retains the legacy behavior.
    path.write_bytes(prefix)
    metadata = insights._codex_metadata(path, repo, len(prefix), len(prefix) + 128)
    assert metadata["conversation_id"] == "forged"
    assert metadata["workspace_evidence"] == "session_meta.cwd@line:1"


def test_catalogue_warm_reuses_offsets_without_copying_chat_or_query(
    tmp_path, monkeypatch
):
    monkeypatch.setattr(insights, "_archive_hot_crypto", lambda: None)
    repo = tmp_path / "repo"
    repo.mkdir()
    codex_root = tmp_path / "codex"
    antigravity_root = tmp_path / "antigravity"
    source = _codex_session(codex_root, repo)
    with source.open("ab") as handle:
        handle.write(
            (
                json.dumps({"type": "event_msg", "tool": "UNIQUE TOOL BODY " * 10000})
                + "\n"
            ).encode()
        )
    before = (source.read_bytes(), source.stat().st_mtime_ns)
    cold = _catalogue_sample(repo, codex_root, antigravity_root, "UNIQUE QUERY BODY")
    cache = repo / ".agents/working/conversation-catalogue-v1.json"
    cache_before = (cache.read_bytes(), cache.stat().st_mtime_ns)
    warm = _catalogue_sample(repo, codex_root, antigravity_root, "UNIQUE QUERY BODY")

    assert warm["sections"] == cold["sections"]
    assert warm["parser_stats"] == cold["parser_stats"]
    assert cold["catalogue_receipt"]["full_scan_bytes"] == len(before[0])
    receipt = warm["catalogue_receipt"]
    assert receipt["full_scan_bytes"] == receipt["appended_scan_bytes"] == 0
    assert 0 < receipt["eligible_record_bytes_read"] < len(before[0]) // 10
    assert receipt["sources_reused"] == 1
    assert receipt["catalogue_generated_state_written"] is False
    assert receipt["actual_source_bytes_read"] == sum(
        receipt[key]
        for key in (
            "metadata_bytes_read",
            "full_scan_bytes",
            "appended_scan_bytes",
            "eligible_record_bytes_read",
            "guard_bytes_read",
        )
    )
    assert (cache.read_bytes(), cache.stat().st_mtime_ns) == cache_before
    assert (source.read_bytes(), source.stat().st_mtime_ns) == before
    assert json.loads(cache.read_bytes())["repo_scope"] == str(repo)
    for forbidden in (
        "UNIQUE TOOL BODY",
        "UNIQUE QUERY BODY",
        "Please preserve continuity",
        "hunter2",
    ):
        assert forbidden.encode() not in cache.read_bytes()


def test_catalogue_omits_only_source_that_changes_during_multi_source_read(
    tmp_path, monkeypatch
):
    repo = tmp_path / "repo"
    repo.mkdir()
    codex_root = tmp_path / "codex"
    unstable = _codex_session(codex_root, repo, "unstable")
    stable = _codex_session(codex_root, repo, "stable")
    original = insights._catalogue_source_sections
    changed = False

    def race_one_source(source, *args, **kwargs):
        nonlocal changed
        if source["source_path"] == str(unstable) and not changed:
            unstable.write_text("replacement after discovery\n", encoding="utf-8")
            changed = True
        return original(source, *args, **kwargs)

    monkeypatch.setattr(insights, "_catalogue_source_sections", race_one_source)
    packet = _catalogue_sample(
        repo, codex_root, tmp_path / "no-antigravity", "continuity recovery"
    )

    assert packet["catalogue_receipt"]["unstable_sources_omitted"] == 1
    assert packet["sections"]
    assert {item["source_path"] for item in packet["sections"]} == {str(stable)}
    catalogue = json.loads(
        (repo / ".agents/working/conversation-catalogue-v1.json").read_text()
    )
    assert set(catalogue["sources"]) == {str(stable)}


def test_metadata_retry_keeps_source_when_normal_append_races_workspace_proof(
    tmp_path, monkeypatch
):
    repo = tmp_path / "repo"
    repo.mkdir()
    codex_root = tmp_path / "codex"
    unstable = _codex_session(codex_root, repo, "append-race")
    _codex_session(codex_root, repo, "stable")
    original = insights._codex_workspace_record
    appended = False

    def append_after_stat(record, path, *args, **kwargs):
        nonlocal appended
        if path == unstable and not appended:
            _append_codex_message(
                unstable, "Continuity evidence appended during metadata proof."
            )
            appended = True
        return original(record, path, *args, **kwargs)

    monkeypatch.setattr(insights, "_codex_workspace_record", append_after_stat)
    packet = _catalogue_sample(
        repo,
        codex_root,
        tmp_path / "no-antigravity",
        "continuity evidence appended",
    )

    assert appended
    assert packet["catalogue_receipt"]["metadata_retries"] == 1
    assert packet["catalogue_receipt"]["unstable_sources_omitted"] == 0
    assert packet["source_count_by_client"]["codex"] == 2
    assert any(
        "Continuity evidence appended during metadata proof." in item["content"]
        for item in packet["sections"]
    )


def test_repeated_metadata_append_omits_one_source_and_reports_it(
    tmp_path, monkeypatch
):
    repo = tmp_path / "repo"
    repo.mkdir()
    codex_root = tmp_path / "codex"
    unstable = _codex_session(codex_root, repo, "repeated-append-race")
    stable = _codex_session(codex_root, repo, "stable")
    original = insights._codex_workspace_record
    append_count = 0

    def append_on_each_validation(record, path, *args, **kwargs):
        nonlocal append_count
        if path == unstable:
            append_count += 1
            _append_codex_message(
                unstable, f"Concurrent metadata append {append_count}."
            )
        return original(record, path, *args, **kwargs)

    monkeypatch.setattr(insights, "_codex_workspace_record", append_on_each_validation)
    packet = _catalogue_sample(
        repo, codex_root, tmp_path / "no-antigravity", "continuity recovery"
    )

    assert append_count == 2
    assert packet["catalogue_receipt"]["metadata_retries"] == 1
    assert packet["catalogue_receipt"]["unstable_sources_omitted"] == 1
    assert packet["sections"]
    assert {item["source_path"] for item in packet["sections"]} == {str(stable)}


@pytest.mark.parametrize("packet_cap", [8192, 16384])
def test_catalogue_fixed_packet_cap_keeps_owner_and_client_selection(
    tmp_path, packet_cap
):
    repo = tmp_path / "repo"
    repo.mkdir()
    codex_root, antigravity_root = tmp_path / "codex", tmp_path / "antigravity"
    _codex_session(codex_root, repo)
    _antigravity_conversation(antigravity_root, repo)
    packet = insights.sample_conversation_context(
        repo,
        "continuity ontology",
        codex_sessions_root=codex_root,
        antigravity_root=antigravity_root,
        maximum_packet_bytes=packet_cap,
    )
    assert packet["packet_bytes"] <= packet_cap
    assert {item["client"] for item in packet["sections"]} == {"codex", "antigravity"}
    assert {item["role"] for item in packet["sections"]} == {"user", "assistant"}
    assert packet["sections"][0]["role"] == "user"


def test_catalogue_appends_codex_records_and_retains_exact_locators(tmp_path):
    repo = tmp_path / "repo"
    repo.mkdir()
    codex_root, antigravity_root = tmp_path / "codex", tmp_path / "antigravity"
    source = _codex_session(codex_root, repo)
    before = _catalogue_sample(repo, codex_root, antigravity_root)
    line_number = len(source.read_bytes().splitlines()) + 1
    appended = _append_codex_message(
        source, "Actually, catalogue continuity is now verified."
    )
    packet = _catalogue_sample(repo, codex_root, antigravity_root)

    receipt = packet["catalogue_receipt"]
    assert receipt["full_scan_bytes"] == 0
    assert receipt["appended_scan_bytes"] == len(appended)
    assert receipt["sources_reused"] == 1
    assert packet["parser_stats"] == before["parser_stats"]
    newest = next(
        item for item in packet["sections"] if "catalogue continuity" in item["content"]
    )
    assert newest["locator"] == f"response_item:line:{line_number}:part:0"
    assert newest["role"] == "user"
    assert "correction" in newest["relevance_signals"]


def test_unrelated_client_history_does_not_fill_a_current_query(tmp_path):
    repo = tmp_path / "repo"
    repo.mkdir()
    codex_root, antigravity_root = tmp_path / "codex", tmp_path / "antigravity"
    codex = _codex_session(codex_root, repo)
    _, antigravity = _antigravity_conversation(antigravity_root, repo)
    records = [json.loads(line) for line in codex.read_text().splitlines()]
    for record in records:
        payload = record.get("payload", {})
        if payload.get("role") == "user" and payload.get("content", [{}])[0].get(
            "text", ""
        ).startswith("Please preserve"):
            payload["content"] = [{"text": "We need a memory supersession audit."}]
    _write_jsonl(codex, records)
    ag_records = [json.loads(line) for line in antigravity.read_text().splitlines()]
    for record in ag_records:
        if record.get("type") in {"USER_INPUT", "PLANNER_RESPONSE"}:
            record["content"] = "The Antigravity application upgrade is complete."
    _write_jsonl(antigravity, ag_records)
    packet = insights.sample_conversation_context(
        repo,
        "memory supersession audit",
        codex_sessions_root=codex_root,
        antigravity_root=antigravity_root,
    )
    assert packet["sections"]
    assert {section["client"] for section in packet["sections"]} == {"codex"}
    assert "application upgrade" not in json.dumps(packet["sections"])


def test_owner_companion_cannot_come_from_a_different_turn():
    def section(role, turn, timestamp, text, matches):
        return {
            "role": role,
            "turn_id": turn,
            "timestamp": timestamp,
            "content": text,
            "content_sha256": text,
            "client": "codex",
            "conversation_id": "same-conversation",
            "matched_query_terms": matches,
            "relevance_score": 30,
            "relevance_signals": ["decision"] if role == "user" else [],
        }

    current = section(
        "user",
        "audit",
        "2026-10-12T00:01:00Z",
        "Audit memory corrections",
        ["memory", "corrections"],
    )
    old = section(
        "assistant",
        "upgrade",
        "2026-10-12T00:00:59Z",
        "Memory connected after upgrade",
        ["memory"],
    )
    answer = section(
        "assistant",
        "audit",
        "2026-10-12T00:01:02Z",
        "The memory audit is underway",
        ["memory"],
    )
    ordered = insights._diverse_selection_order([current, old, answer], ["codex"])
    assert ordered == [current, answer]


def _identity_session(root, repo, conversation_id, turns, parent=None):
    source = (
        "vscode"
        if parent is None
        else {"subagent": {"thread_spawn": {"parent_thread_id": parent, "depth": 1}}}
    )
    records = [
        {
            "type": "session_meta",
            "payload": {
                "id": conversation_id,
                "cwd": str(repo),
                "source": source,
            },
        }
    ]
    for index, (turn, role, text) in enumerate(turns):
        records.extend(
            [
                {"type": "turn_context", "payload": {"turn_id": turn}},
                {
                    "type": "response_item",
                    "timestamp": f"2026-10-23T00:00:{index:02d}Z",
                    "payload": {
                        "type": "message",
                        "role": role,
                        "phase": "final_answer",
                        "content": [{"text": text}],
                    },
                },
            ]
        )
    return _write_jsonl(root / f"2026/10/23/rollout-{conversation_id}.jsonl", records)


def test_identity_excludes_current_lineage_echoes_but_retains_older_owner_conditions(
    tmp_path,
):
    repo = tmp_path / "repo"
    repo.mkdir()
    root = tmp_path / "sessions"
    sources = [
        _identity_session(
            root,
            repo,
            "active",
            [
                (
                    "older",
                    "user",
                    "Actually compaction checkpoint provenance must remain reviewable.",
                ),
                (
                    "older",
                    "assistant",
                    "Verified compaction checkpoint provenance in the old root reply.",
                ),
                ("now", "user", "Audit compaction checkpoint provenance."),
                (
                    "now",
                    "assistant",
                    "The current audit found compaction checkpoint provenance.",
                ),
            ],
        ),
        _identity_session(
            root,
            repo,
            "child",
            [
                (
                    "child-turn",
                    "user",
                    "Check compaction checkpoint provenance for the parent audit.",
                ),
                (
                    "child-turn",
                    "assistant",
                    "Child audit compaction checkpoint provenance findings.",
                ),
            ],
            parent="active",
        ),
        _identity_session(
            root,
            repo,
            "grandchild",
            [
                (
                    "grandchild-turn",
                    "assistant",
                    "Grandchild compaction checkpoint provenance findings.",
                ),
            ],
            parent="child",
        ),
        _identity_session(
            root,
            repo,
            "prior-child",
            [
                (
                    "prior",
                    "user",
                    "Inspect historical compaction checkpoint provenance.",
                ),
                (
                    "prior",
                    "assistant",
                    "Previously verified compaction checkpoint provenance receipts.",
                ),
            ],
            parent="prior-root",
        ),
    ]
    before = {path: path.read_bytes() for path in sources}
    kwargs = dict(
        codex_sessions_root=root,
        antigravity_root=tmp_path / "none",
        current_conversation_id="active",
        current_turn_id="now",
    )
    for _ in range(2):  # Cold scan and metadata-only warm reuse must agree.
        packet = insights.sample_conversation_context(
            repo, "Audit compaction checkpoint provenance.", **kwargs
        )
        selected = packet["sections"]
        assert [item["conversation_id"] for item in selected] == ["prior-child"]
        historical = selected[0]
        assert historical["role"] == "assistant"
        assert historical["attribution"] == "delegated_assistant_evidence"
        assert historical["parent_conversation_id"] == "prior-root"
        assert packet["caller_identity"]["status"] == "conversation_and_turn"
        assert packet["caller_identity"]["lineage_conversation_count"] == 3
        assert packet["caller_identity"]["omitted_sections"] == {
            "active_lineage_sources": 3,
            "delegated_instruction_is_not_owner_statement": 1,
        }
    assert {path: path.read_bytes() for path in sources} == before
    review = insights.sample_conversation_context(
        repo,
        "Audit compaction checkpoint provenance.",
        **kwargs,
        history_review=True,
    )
    assert any(
        item["conversation_id"] == "active"
        and item["turn_id"] == "older"
        and item["role"] == "user"
        and item["content"].startswith("Actually compaction")
        for item in review["sections"]
    )
    assert any(
        item["conversation_id"] == "child"
        and item["attribution"] == "delegated_instruction"
        for item in review["sections"]
    )
    assert review["caller_identity"]["history_review"] is True
    assert review["caller_identity"]["omitted_sections"] == {}


def test_identity_unavailable_and_partial_ancestry_are_reported_honestly(tmp_path):
    repo = tmp_path / "repo"
    repo.mkdir()
    root = tmp_path / "sessions"
    _identity_session(
        root,
        repo,
        "parent",
        [("old", "user", "Preserve compaction checkpoint receipts.")],
    )
    _identity_session(
        root,
        repo,
        "child",
        [("now", "assistant", "Child compaction checkpoint receipts.")],
        parent="parent",
    )
    _identity_session(
        root,
        repo,
        "sibling",
        [("now", "assistant", "Sibling compaction checkpoint receipts.")],
        parent="parent",
    )
    _identity_session(
        root,
        repo,
        "unrelated",
        [("hist", "user", "Unrelated compaction checkpoint receipts.")],
    )
    kwargs = dict(codex_sessions_root=root, antigravity_root=tmp_path / "none")
    without = insights.sample_conversation_context(
        repo, "compaction checkpoint receipts", **kwargs
    )
    assert without["caller_identity"]["status"] == "unavailable"
    assert "parent" in {item["conversation_id"] for item in without["sections"]}
    for identity, status in (
        ({"current_conversation_id": "child"}, "conversation_only"),
        ({"parent_conversation_id": "parent"}, "ancestry_only"),
        ({"ancestor_conversation_ids": ["parent"]}, "ancestry_only"),
    ):
        partial = insights.sample_conversation_context(
            repo,
            "compaction checkpoint receipts",
            **kwargs,
            **identity,
        )
        assert partial["caller_identity"]["status"] == status
        assert partial["caller_identity"]["active_lineage_filter_available"] is True
        assert partial["caller_identity"]["lineage_conversation_count"] == 3
        assert partial["caller_identity"]["omitted_sections"] == {
            "active_lineage_sources": 3
        }
        assert {item["conversation_id"] for item in partial["sections"]} == {
            "unrelated"
        }


def test_older_correction_anchor_reserves_newest_owner_decision_in_tight_packet():
    def section(name, timestamp, score, signals):
        return {
            "client": "codex",
            "conversation_id": name,
            "role": "user",
            "content_sha256": name,
            "timestamp": timestamp,
            "matched_query_terms": ["checkpoint", "provenance"],
            "relevance_score": score,
            "relevance_signals": signals,
        }

    old = section("old-correction", "2026-09-01", 100, ["correction"])
    middle = section("middle-decision", "2026-10-01", 60, ["decision"])
    newest = section("newest-condition", "2026-10-23", 50, ["constraint"])
    selected = insights._diverse_selection_order([old, middle, newest], ["codex"])
    packet = {"sections": []}
    insights._fill_packet_sections(packet, selected, 2, 4096)
    assert [item["conversation_id"] for item in packet["sections"]] == [
        "old-correction",
        "newest-condition",
    ]


def test_explicit_subject_anchors_beat_recent_relation_only_owner_paste():
    query = "major audit of function not a rebuilding"
    sections = [
        {
            "text": query,
            "client": "codex",
            "conversation_id": "older-explicit-owner-instruction",
            "source_path": "/sessions/older-owner",
            "source_origin": "direct",
            "role": "user",
            "timestamp": "2026-08-12T10:30:32Z",
            "locator": "response_item:line:9:part:0",
        },
        {
            "text": (
                "Actually, we should not preserve docs, event, frozen gate, memory, "
                "new remain stability, tests, and work. This was wrong and missing."
            ),
            "client": "antigravity",
            "conversation_id": "recent-relation-only-paste",
            "source_path": "/antigravity/recent-paste",
            "source_origin": "unknown",
            "role": "user",
            "timestamp": "2026-11-05T10:30:32Z",
            "locator": "step:1:line:1",
        },
    ]
    relationships = {
        "docs",
        "event",
        "frozen",
        "gate",
        "memory",
        "new",
        "preserve",
        "remain",
        "stability",
        "tests",
        "work",
    }

    ranked = insights._rank_sections(
        sections, query, 1400, relationships, prefer_subject_anchors=True
    )
    ordered = insights._diverse_selection_order(
        ranked, ["codex", "antigravity"], query_term_count=3
    )
    packet = {"sections": []}
    insights._fill_packet_sections(packet, ordered, 2, 4096, compact=True)

    assert ranked[0]["conversation_id"] == "older-explicit-owner-instruction"
    assert ranked[0]["matched_subject_terms"] == ["function", "major", "rebuilding"]
    assert ranked[1]["matched_subject_terms"] == []
    assert ranked[1]["matched_relationship_terms"]
    assert ordered[0]["conversation_id"] == "older-explicit-owner-instruction"
    assert (
        packet["sections"][0]["conversation_id"] == "older-explicit-owner-instruction"
    )


def test_relationship_only_relevance_remains_available_without_subject_anchors():
    ranked = insights._rank_sections(
        [
            {
                "text": "The docs and event records remain available.",
                "client": "codex",
                "conversation_id": "relationship-only",
                "source_path": "/sessions/relationship-only",
                "source_origin": "direct",
                "role": "assistant",
                "timestamp": "2026-11-05T10:30:32Z",
                "locator": "response_item:line:1:part:0",
            }
        ],
        "frozen stability",
        1400,
        {"docs", "event"},
    )

    selected = insights._diverse_selection_order(
        ranked,
        ["codex"],
        query_term_count=2,
        prefer_conversation_diversity=True,
    )

    assert ranked[0]["matched_subject_terms"] == []
    assert len(ranked[0]["matched_relationship_terms"]) >= 2
    assert selected == ranked


def test_normal_selection_prefers_conversation_breadth_then_falls_back():
    def section(conversation_id, content_hash, score):
        return {
            "client": "codex",
            "conversation_id": conversation_id,
            "role": "assistant",
            "content_sha256": content_hash,
            "timestamp": "2026-11-05T10:30:32Z",
            "relevance_score": score,
            "matched_query_terms": ["audit", "memory"],
            "matched_subject_terms": ["audit", "memory"],
            "matched_relationship_terms": [],
            "relevance_signals": ["current-query overlap", "verified_outcome"],
        }

    ranked = [
        section("conversation-a", "a1", 100),
        section("conversation-a", "a2", 90),
        section("conversation-b", "b1", 80),
        section("conversation-c", "c1", 70),
        section("conversation-d", "d1", 60),
    ]
    reviewed = insights._diverse_selection_order(
        ranked,
        ["codex"],
        query_term_count=2,
        prefer_conversation_diversity=False,
    )
    normal = insights._diverse_selection_order(
        ranked,
        ["codex"],
        query_term_count=2,
        prefer_conversation_diversity=True,
    )
    packet = {"sections": []}
    insights._fill_packet_sections(packet, normal, 4, 8192)

    assert [section["content_sha256"] for section in reviewed] == [
        "a1",
        "a2",
        "b1",
        "c1",
        "d1",
    ]
    assert [section["content_sha256"] for section in normal] == [
        "a1",
        "b1",
        "c1",
        "d1",
        "a2",
    ]
    assert len(normal) == len(ranked)
    assert [section["conversation_id"] for section in packet["sections"]] == [
        "conversation-a",
        "conversation-b",
        "conversation-c",
        "conversation-d",
    ]
    single_conversation = insights._diverse_selection_order(
        ranked[:2],
        ["codex"],
        query_term_count=2,
        prefer_conversation_diversity=True,
    )
    assert [section["content_sha256"] for section in single_conversation] == [
        "a1",
        "a2",
    ]


@pytest.mark.parametrize("extra_conversations", [0, 12])
def test_selection_keeps_owner_condition_before_same_turn_answer(extra_conversations):
    def section(content_hash, role, timestamp, score, signals, turn_id=None):
        return {
            "client": "codex",
            "conversation_id": "one-conversation",
            "role": role,
            "content_sha256": content_hash,
            "timestamp": timestamp,
            "turn_id": turn_id,
            "relevance_score": score,
            "matched_query_terms": ["checkpoint", "provenance"],
            "matched_subject_terms": ["checkpoint", "provenance"],
            "matched_relationship_terms": [],
            "relevance_signals": signals,
        }

    ranked = [
        section(
            "old-correction",
            "user",
            "2026-09-01T00:00:00Z",
            100,
            ["correction", "decision"],
            "old-turn",
        ),
        section(
            "new-owner-condition",
            "user",
            "2026-10-23T00:00:00Z",
            70,
            ["constraint"],
            "new-turn",
        ),
        section(
            "old-answer-companion",
            "assistant",
            "2026-09-01T00:00:01Z",
            90,
            ["verified_outcome"],
            "old-turn",
        ),
    ]
    for index in range(extra_conversations):
        other = section(
            f"other-{index:02d}",
            "assistant",
            "2026-10-01T00:00:00Z",
            60 - index,
            ["verified_outcome"],
            f"other-turn-{index:02d}",
        )
        other["conversation_id"] = f"other-conversation-{index:02d}"
        ranked.append(other)
    original = insights._diverse_selection_order(
        ranked,
        ["codex"],
        query_term_count=2,
        prefer_conversation_diversity=False,
    )
    diversified = insights._diverse_selection_order(
        ranked,
        ["codex"],
        query_term_count=2,
        prefer_conversation_diversity=True,
    )

    assert [section["content_sha256"] for section in diversified[:3]] == [
        section["content_sha256"] for section in original[:3]
    ]
    packet = {"sections": []}
    insights._fill_packet_sections(packet, diversified, 12, 49152)
    assert "new-owner-condition" in {
        section["content_sha256"] for section in packet["sections"]
    }
    assert [section["content_sha256"] for section in diversified[:3]] == [
        "old-correction",
        "new-owner-condition",
        "old-answer-companion",
    ]


@pytest.mark.parametrize(
    "declaration, expected",
    [
        ({"schema": 1, "runtime_id": "frozen-runtime-1"}, "hash_mismatch"),
        (
            {"schema_version": 1, "runtime_id": "frozen-runtime-1"},
            "hash_mismatch",
        ),
        (
            {"schema": 1, "schema_version": 2, "runtime_id": "conflicting-runtime"},
            "unavailable",
        ),
        ({"schema_version": 2, "runtime_id": "other-runtime"}, "unavailable"),
        ([], "unavailable"),
    ],
)
def test_sampler_reports_actual_runtime_and_only_declared_manifest_identity(
    tmp_path, monkeypatch, declaration, expected
):
    runtime = tmp_path / "runtime"
    runtime.mkdir()
    (runtime / "CONTEXT_RUNTIME.json").write_text(json.dumps(declaration))
    monkeypatch.setattr(insights, "ROOT", runtime)
    monkeypatch.setattr(insights, "__file__", str(runtime / "conversation_insights.py"))
    identity = insights._sampler_runtime_identity()
    assert identity["resolved_sampler_path"] == str(
        runtime / "conversation_insights.py"
    )
    assert identity["resolved_runtime_root"] == str(runtime)
    assert identity["manifest_status"] == expected
    assert identity["manifest_hashes_verified"] is False
    if expected == "hash_mismatch":
        assert identity["manifest_runtime_id"] == "frozen-runtime-1"


def test_single_broad_subject_does_not_qualify_a_multi_subject_request():
    raw = [
        {
            "role": "user",
            "client": "antigravity",
            "conversation_id": "cleanup",
            "text": "Actually memory must preserve the backup.",
            "timestamp": "2026-10-23",
        }
    ]
    ranked = insights._rank_sections(raw, "memory supersession checkpoint", 1400)
    assert (
        insights._diverse_selection_order(ranked, ["antigravity"], query_term_count=3)
        == []
    )


@pytest.mark.parametrize(
    "identity",
    [
        {"current_conversation_id": "bad identity"},
        {"current_turn_id": 7},
        {"ancestor_conversation_ids": ["x"] * 17},
        {"history_review": "true"},
    ],
)
def test_invalid_caller_identity_refuses_before_discovery(
    tmp_path, monkeypatch, identity
):
    def unexpected(*args, **kwargs):
        pytest.fail("invalid identity reached discovery")

    monkeypatch.setattr(insights, "discover_conversations", unexpected)
    with pytest.raises(insights.ConversationInsightError):
        insights.sample_conversation_context(
            tmp_path, "compaction checkpoint", **identity
        )


def test_generic_paths_and_client_reservation_do_not_displace_owner_corrections():
    raw = [
        {
            "client": "codex",
            "conversation_id": "old",
            "role": "user",
            "text": "Actually checkpoint provenance must preserve the compaction receipt.",
            "timestamp": "2026-09-01",
        },
        {
            "client": "codex",
            "conversation_id": "new",
            "role": "user",
            "text": "Checkpoint provenance should remain inspectable.",
            "timestamp": "2026-10-23",
        },
        {
            "client": "antigravity",
            "conversation_id": "adjacent",
            "role": "user",
            "text": "Review current owner repository source requirements at /home/developer/Desktop/clean.",
            "timestamp": "2026-10-23",
        },
    ]
    ranked = insights._rank_sections(
        raw,
        "Review checkpoint provenance compaction requirements at /home/developer/Desktop/clean",
        1400,
    )
    selected = insights._diverse_selection_order(
        ranked, ["codex", "antigravity"], query_term_count=3
    )
    assert selected[0]["conversation_id"] == "old"
    assert {item["client"] for item in selected[:2]} == {"codex"}
    assert not any(item["conversation_id"] == "adjacent" for item in selected)


def test_bounded_source_window_includes_older_history_and_reports_omissions(tmp_path):
    repo = tmp_path / "repo"
    repo.mkdir()
    root = tmp_path / "sessions"
    for index in range(32):
        path = _identity_session(
            root,
            repo,
            f"conversation-{index:02d}",
            [
                (
                    "old",
                    "user",
                    "Actually checkpoint provenance must retain the oldest compaction receipt."
                    if index == 0
                    else "The weather forecast remains dry.",
                ),
            ],
        )
        os.utime(path, (index + 1, index + 1))
    packet = insights.sample_conversation_context(
        repo,
        "checkpoint provenance compaction",
        codex_sessions_root=root,
        antigravity_root=tmp_path / "none",
    )
    assert packet["sections"][0]["conversation_id"] == "conversation-00"
    assert packet["source_count"] == 24
    assert packet["source_coverage"]["unsampled"] == 8
    assert packet["source_coverage"]["next_conversation_ids"]


def test_owner_history_precedes_recent_delegated_work_with_fallback():
    sources = [
        {
            "client": "codex",
            "conversation_id": f"delegate-{index:02d}",
            "source_path": f"/sessions/delegate-{index:02d}",
            "source_origin": "delegated",
        }
        for index in range(40)
    ]
    sources.extend(
        {
            "client": "codex",
            "conversation_id": f"direct-{index:02d}",
            "source_path": f"/sessions/direct-{index:02d}",
            "source_origin": "direct",
        }
        for index in range(10)
    )
    sources.append(
        {
            "client": "codex",
            "conversation_id": "unknown-origin",
            "source_path": "/sessions/unknown-origin",
            "source_origin": "unknown",
        }
    )
    sources.append(
        {
            "client": "antigravity",
            "conversation_id": "antigravity-floor",
            "source_path": "/antigravity/floor",
        }
    )

    order = insights._source_selection_order(
        sources, ["codex", "antigravity"], 4, 24, prefer_owner_history=True
    )
    prefix = order[:24]
    ids = {source["conversation_id"] for source in prefix}

    assert len(order) == len(sources)
    assert len({source["source_path"] for source in order}) == len(sources)
    assert {f"direct-{index:02d}" for index in range(10)} <= ids
    assert "unknown-origin" in ids
    assert "antigravity-floor" in ids
    assert sum(source.get("source_origin") == "delegated" for source in prefix) == 12
    assert {"delegate-00", "delegate-39"} <= ids


def test_history_review_keeps_all_origin_recency_and_delegated_only_fallback():
    mixed = [
        {
            "client": "codex",
            "conversation_id": f"delegate-{index:02d}",
            "source_path": f"/sessions/delegate-{index:02d}",
            "source_origin": "delegated",
        }
        for index in range(40)
    ]
    mixed.extend(
        {
            "client": "codex",
            "conversation_id": f"direct-{index:02d}",
            "source_path": f"/sessions/direct-{index:02d}",
            "source_origin": "direct",
        }
        for index in range(10)
    )
    history_review = insights._source_selection_order(
        mixed, ["codex"], 4, 24, prefer_owner_history=False
    )
    delegated_only = [
        source for source in mixed if source["source_origin"] == "delegated"
    ]
    fallback = insights._source_selection_order(
        delegated_only, ["codex"], 4, 10, prefer_owner_history=True
    )

    assert history_review[0]["conversation_id"] == "delegate-00"
    assert any(source["source_origin"] == "delegated" for source in history_review[:24])
    assert len(fallback[:10]) == 10
    assert {"delegate-00", "delegate-39"} <= {
        source["conversation_id"] for source in fallback[:10]
    }


def test_catalogue_append_preserves_antigravity_turn_state(tmp_path):
    repo = tmp_path / "repo"
    repo.mkdir()
    codex_root, antigravity_root = tmp_path / "codex", tmp_path / "antigravity"
    _, source = _antigravity_conversation(antigravity_root, repo)
    _catalogue_sample(repo, codex_root, antigravity_root, "ontology")
    raw = (
        json.dumps(
            {
                "type": "PLANNER_RESPONSE",
                "step_index": 5,
                "content": "The ontology continuation is verified.",
            }
        )
        + "\n"
    ).encode()
    with source.open("ab") as handle:
        handle.write(raw)
    packet = _catalogue_sample(repo, codex_root, antigravity_root, "ontology")
    section = next(
        item
        for item in packet["sections"]
        if "continuation is verified" in item["content"]
    )
    assert section["turn_id"] == "step-1"
    assert section["locator"] == "step:5:line:5"
    assert packet["catalogue_receipt"]["appended_scan_bytes"] == len(raw)
    assert packet["catalogue_receipt"]["full_scan_bytes"] == 0


@pytest.mark.parametrize(
    "change", ["same_size_rewrite", "truncate", "replace", "rewrite_tail_and_append"]
)
def test_catalogue_rebuilds_detectable_source_changes(tmp_path, change):
    repo = tmp_path / "repo"
    repo.mkdir()
    codex_root, antigravity_root = tmp_path / "codex", tmp_path / "antigravity"
    source = _codex_session(codex_root, repo)
    _catalogue_sample(repo, codex_root, antigravity_root)
    raw = source.read_bytes()
    if change == "truncate":
        _write_jsonl(source, [json.loads(raw.splitlines()[0])])
        _append_codex_message(source, "Post-truncation continuity correction.")
    elif change == "replace":
        replacement = source.with_suffix(".replacement")
        replacement.write_bytes(raw)
        os.replace(replacement, source)
    else:
        changed = raw.replace(b"continuity", b"ontologies")
        assert len(changed) == len(raw) and changed != raw
        source.write_bytes(changed)
        if change == "rewrite_tail_and_append":
            _append_codex_message(source, "Post-rewrite continuity correction.")
    packet = _catalogue_sample(
        repo, codex_root, antigravity_root, "continuity ontologies"
    )
    assert packet["catalogue_receipt"]["sources_rebuilt"] == 1
    assert packet["catalogue_receipt"]["full_scan_bytes"] == source.stat().st_size
    assert packet["catalogue_receipt"]["appended_scan_bytes"] == 0
    if change == "truncate":
        assert len(packet["sections"]) == 1
        assert "Post-truncation" in packet["sections"][0]["content"]


def test_catalogue_defers_partial_eof_until_newline_and_keeps_statistics(tmp_path):
    repo = tmp_path / "repo"
    repo.mkdir()
    codex_root, antigravity_root = tmp_path / "codex", tmp_path / "antigravity"
    source = _codex_session(codex_root, repo)
    partial = _append_codex_message(source, "Pending partial continuity correction.")[
        :-1
    ]
    source.write_bytes(source.read_bytes()[:-1])
    cold = _catalogue_sample(repo, codex_root, antigravity_root)
    warm = _catalogue_sample(repo, codex_root, antigravity_root)
    assert all("Pending partial" not in item["content"] for item in warm["sections"])
    assert warm["catalogue_receipt"]["pending_partial_sources"] == 1
    assert warm["catalogue_receipt"]["full_scan_bytes"] == 0
    assert warm["catalogue_receipt"]["appended_scan_bytes"] == 0
    with source.open("ab") as handle:
        handle.write(b"\nnot JSON\n[]\n42\n")
    completed = _catalogue_sample(repo, codex_root, antigravity_root)
    assert any("Pending partial" in item["content"] for item in completed["sections"])
    assert completed["catalogue_receipt"]["appended_scan_bytes"] == len(partial) + len(
        b"\nnot JSON\n[]\n42\n"
    )
    assert (
        completed["parser_stats"]["invalid_lines"]
        == cold["parser_stats"]["invalid_lines"] + 3
    )
    again = _catalogue_sample(repo, codex_root, antigravity_root)
    assert again["parser_stats"] == completed["parser_stats"]


@pytest.mark.parametrize("corruption", ["body", "scope", "offset", "parser"])
def test_catalogue_rebuilds_only_recognized_generated_cache(tmp_path, corruption):
    repo = tmp_path / "repo"
    repo.mkdir()
    codex_root, antigravity_root = tmp_path / "codex", tmp_path / "antigravity"
    source = _codex_session(codex_root, repo)
    cold = _catalogue_sample(repo, codex_root, antigravity_root)
    cache = repo / ".agents/working/conversation-catalogue-v1.json"
    state = json.loads(cache.read_bytes())
    if corruption == "body":
        raw = insights.CATALOGUE_OWNERSHIP_HEADER + b"truncated generated body"
    else:
        if corruption == "scope":
            state["repo_scope"] = str(tmp_path / "foreign")
        elif corruption == "parser":
            state["parser_version"] = "obsolete-parser"
        else:
            state["sources"][str(source)]["records"][0]["offset"] = -1
        state.pop("generated_by")
        raw = insights.CATALOGUE_OWNERSHIP_HEADER + insights._document_bytes(state)[1:]
    cache.write_bytes(raw)
    rebuilt = _catalogue_sample(repo, codex_root, antigravity_root)
    assert rebuilt["sections"] == cold["sections"]
    assert rebuilt["catalogue_receipt"]["sources_rebuilt"] == 1
    assert rebuilt["catalogue_receipt"]["catalogue_generated_state_written"] is True


def test_catalogue_refuses_unknown_existing_file_and_preserves_it(tmp_path):
    repo = tmp_path / "repo"
    repo.mkdir()
    codex_root, antigravity_root = tmp_path / "codex", tmp_path / "antigravity"
    _codex_session(codex_root, repo)
    cache = repo / ".agents/working/conversation-catalogue-v1.json"
    cache.parent.mkdir(parents=True)
    raw = b"Owner notes in an unexpected location.\n"
    cache.write_bytes(raw)
    with pytest.raises(insights.ConversationInsightError, match="unowned.*collision"):
        _catalogue_sample(repo, codex_root, antigravity_root)
    assert cache.read_bytes() == raw
    assert not (cache.parent / "conversation-catalogue.lock").exists()


def test_catalogue_reproves_codex_workspace_and_discards_foreign_offsets(tmp_path):
    repo = tmp_path / "repo"
    repo.mkdir()
    foreign = tmp_path / "foreign"
    foreign.mkdir()
    codex_root, antigravity_root = tmp_path / "codex", tmp_path / "antigravity"
    source = _codex_session(codex_root, repo)
    _catalogue_sample(repo, codex_root, antigravity_root)
    source.write_bytes(
        source.read_bytes().replace(str(repo).encode(), str(foreign).encode())
    )
    _append_codex_message(source, "Foreign continuity must stay out.")
    packet = _catalogue_sample(repo, codex_root, antigravity_root)
    assert packet["source_count"] == 0
    assert packet["sections"] == []
    state = json.loads(
        (repo / ".agents/working/conversation-catalogue-v1.json").read_bytes()
    )
    assert state["sources"] == {}


@pytest.mark.parametrize("rebind", [False, True])
def test_catalogue_invalidates_antigravity_changed_metadata_even_with_append(
    tmp_path, rebind
):
    repo = tmp_path / "repo"
    repo.mkdir()
    foreign = tmp_path / "foreign"
    foreign.mkdir()
    codex_root, antigravity_root = tmp_path / "codex", tmp_path / "antigravity"
    database, source = _antigravity_conversation(antigravity_root, repo)
    _catalogue_sample(repo, codex_root, antigravity_root, "ontology")
    with sqlite3.connect(database) as connection:
        connection.execute(
            "UPDATE trajectory_metadata_blob SET data=?",
            ((foreign if rebind else repo).as_uri().encode() + b"\x00changed",),
        )
    with source.open("ab") as handle:
        handle.write(
            (
                json.dumps(
                    {"type": "PLANNER_RESPONSE", "content": "Latest ontology result."}
                )
                + "\n"
            ).encode()
        )
    packet = _catalogue_sample(repo, codex_root, antigravity_root, "ontology")
    if rebind:
        assert packet["sections"] == []
    else:
        assert packet["catalogue_receipt"]["sources_rebuilt"] == 1
        assert packet["catalogue_receipt"]["appended_scan_bytes"] == 0
        assert packet["catalogue_receipt"]["full_scan_bytes"] == source.stat().st_size


def test_catalogue_omits_midread_drift_without_writing_stale_cache(
    tmp_path, monkeypatch
):
    monkeypatch.setattr(insights, "_archive_hot_crypto", lambda: None)
    repo = tmp_path / "repo"
    repo.mkdir()
    codex_root, antigravity_root = tmp_path / "codex", tmp_path / "antigravity"
    source = _codex_session(codex_root, repo)
    _catalogue_sample(repo, codex_root, antigravity_root)
    cache = repo / ".agents/working/conversation-catalogue-v1.json"
    before = cache.read_bytes()
    reread = insights._reread_catalogue_records

    def mutate_after_read(*args, **kwargs):
        result = reread(*args, **kwargs)
        _append_codex_message(source, "Concurrent continuity correction.")
        return result

    monkeypatch.setattr(insights, "_reread_catalogue_records", mutate_after_read)
    packet = _catalogue_sample(repo, codex_root, antigravity_root)
    assert packet["sections"] == []
    assert packet["catalogue_receipt"]["unstable_sources_omitted"] == 1
    assert not any(
        "Concurrent continuity correction." in item["content"]
        for item in packet["sections"]
    )
    assert cache.read_bytes() == before


def test_catalogue_refuses_symlink_ancestors_and_generated_state(tmp_path):
    repo = tmp_path / "repo"
    repo.mkdir()
    codex_root, antigravity_root = tmp_path / "codex", tmp_path / "antigravity"
    _codex_session(codex_root, repo)
    linked_root = tmp_path / "linked-root"
    linked_root.symlink_to(codex_root, target_is_directory=True)
    with pytest.raises(insights.ConversationInsightError, match="symlinks"):
        _catalogue_sample(repo, linked_root, antigravity_root)
    agents = repo / ".agents"
    agents.symlink_to(tmp_path / "foreign-state", target_is_directory=True)
    # A dangling symlink is also an ownership boundary, not a missing directory.
    with pytest.raises(insights.ConversationInsightError, match="symlink|escapes"):
        _catalogue_sample(repo, codex_root, antigravity_root)


def test_catalogue_recovers_owned_pointer_hash_corruption_once(tmp_path, monkeypatch):
    monkeypatch.setattr(insights, "_archive_hot_crypto", lambda: None)
    repo = tmp_path / "repo"
    repo.mkdir()
    codex_root, antigravity_root = tmp_path / "codex", tmp_path / "antigravity"
    source = _codex_session(codex_root, repo)
    cold = _catalogue_sample(repo, codex_root, antigravity_root)
    cache = repo / ".agents/working/conversation-catalogue-v1.json"
    state = json.loads(cache.read_bytes())
    state["sources"][str(source)]["records"][0]["sha256"] = "0" * 64
    state.pop("generated_by")
    cache.write_bytes(
        insights.CATALOGUE_OWNERSHIP_HEADER + insights._document_bytes(state)[1:]
    )
    recovered = _catalogue_sample(repo, codex_root, antigravity_root)
    assert recovered["sections"] == cold["sections"]
    assert recovered["catalogue_receipt"]["record_hash_rebuilds"] == 1
    assert recovered["catalogue_receipt"]["sources_rebuilt"] == 1
    assert recovered["catalogue_receipt"]["full_scan_bytes"] == source.stat().st_size
    warm = _catalogue_sample(repo, codex_root, antigravity_root)
    assert warm["catalogue_receipt"]["record_hash_rebuilds"] == 0
    assert warm["catalogue_receipt"]["full_scan_bytes"] == 0
    assert warm["sections"] == cold["sections"]


def test_catalogue_recovers_eligible_rewrite_plus_append_outside_tail_guard(
    tmp_path, monkeypatch
):
    monkeypatch.setattr(insights, "_archive_hot_crypto", lambda: None)
    repo = tmp_path / "repo"
    repo.mkdir()
    codex_root, antigravity_root = tmp_path / "codex", tmp_path / "antigravity"
    source = _codex_session(codex_root, repo)
    with source.open("ab") as handle:
        handle.write(
            (
                json.dumps({"type": "event_msg", "tool": "tail filler " * 2000}) + "\n"
            ).encode()
        )
    _catalogue_sample(repo, codex_root, antigravity_root)
    original = source.read_bytes()
    rewritten = original.replace(b"continuity", b"ontologies")
    assert (
        original[-insights.CATALOGUE_GUARD_BYTES :]
        == rewritten[-insights.CATALOGUE_GUARD_BYTES :]
    )
    source.write_bytes(rewritten)
    appended = _append_codex_message(source, "Current ontology continuity correction.")
    packet = _catalogue_sample(
        repo, codex_root, antigravity_root, "ontologies continuity"
    )
    receipt = packet["catalogue_receipt"]
    assert receipt["record_hash_rebuilds"] == 1
    assert receipt["sources_rebuilt"] == 1
    assert receipt["sources_reused"] == 0
    assert receipt["appended_scan_bytes"] == len(appended)
    assert receipt["full_scan_bytes"] == source.stat().st_size
    assert any("ontologies" in item["content"] for item in packet["sections"])


def test_live_passages_reuse_exact_redacted_sections_and_verify_appends(
    tmp_path, monkeypatch
):
    if os.name != "posix" or insights._archive_hot_crypto() is None:
        pytest.skip("requires private authenticated cache support")
    repo = tmp_path / "repo"
    repo.mkdir()
    codex_root, antigravity_root = tmp_path / "codex", tmp_path / "antigravity"
    source = _codex_session(codex_root, repo)
    record = {
        "type": "response_item",
        "payload": {
            "type": "message",
            "role": "user",
            "content": [{"text": "Continuity password=synthetic-secret-one"}],
        },
    }
    with source.open("ab") as handle:
        handle.write((json.dumps(record) + "\n").encode())
        handle.write(
            (
                json.dumps({"type": "event_msg", "tool": "ineligible " * 1000}) + "\n"
            ).encode()
        )
    first = _catalogue_sample(repo, codex_root, antigravity_root)
    path = repo / ".agents/working/conversation-live-passages-v1.bin"
    preimage = path.read_bytes()
    assert b"synthetic-secret-one" not in preimage
    assert b"ineligible" not in preimage
    assert first["catalogue_receipt"]["transcript_text_persisted"] is True

    warm = _catalogue_sample(repo, codex_root, antigravity_root)
    assert warm["sections"] == first["sections"]
    assert warm["source_coverage"] == first["source_coverage"]
    assert warm["parser_stats"] == first["parser_stats"]
    assert warm["catalogue_receipt"]["eligible_record_bytes_read"] == 0
    assert warm["catalogue_receipt"]["live_passage_cache"]["sources_replayed"] == 1
    assert path.read_bytes() == preimage

    appended = _append_codex_message(source, "Actually, continuity is now verified.")
    growth = _catalogue_sample(repo, codex_root, antigravity_root)
    assert growth["catalogue_receipt"]["full_scan_bytes"] == 0
    assert growth["catalogue_receipt"]["appended_scan_bytes"] == len(appended)
    assert growth["catalogue_receipt"]["live_passage_cache"]["sources_replayed"] == 1
    with monkeypatch.context() as reference:
        reference.setenv("ANISGUARD_CONNECTED_SCOPE_READ_ONLY", "1")
        reference.setattr(insights, "_archive_hot_crypto", lambda: None)
        uncached = _catalogue_sample(repo, codex_root, antigravity_root)
    assert growth["sections"] == uncached["sections"]

    original = source.read_bytes()
    rewritten = original.replace(b"synthetic-secret-one", b"synthetic-secret-two")
    assert (
        original[-insights.CATALOGUE_GUARD_BYTES :]
        == rewritten[-insights.CATALOGUE_GUARD_BYTES :]
    )
    source.write_bytes(rewritten)
    _append_codex_message(source, "One more continuity outcome.")
    after_rewrite = _catalogue_sample(repo, codex_root, antigravity_root)
    receipt = after_rewrite["catalogue_receipt"]
    assert receipt["full_scan_bytes"] == source.stat().st_size
    assert receipt["appended_scan_bytes"] == 0
    assert receipt["live_passage_cache"]["prefix_drift_rebuilds"] == 1
    assert b"synthetic-secret-two" not in path.read_bytes()


def test_hex_cli_values_are_exact_and_fail_closed():
    value = "/workspace/AnisGuard context"
    encoded = value.encode("utf-8").hex()

    assert insights._decode_hex_cli_value(encoded, "value") == value
    assert insights._one_cli_value(None, encoded, "query") == value
    with pytest.raises(insights.ConversationInsightError, match="exactly one"):
        insights._one_cli_value(value, encoded, "query")
    with pytest.raises(insights.ConversationInsightError, match="UTF-8 hex"):
        insights._decode_hex_cli_value("zz", "value")


@pytest.mark.parametrize(
    ("message", "code"),
    [
        (
            "conversation workspace metadata drift was refused",
            "workspace_metadata_drift",
        ),
        (
            "conversation source or workspace metadata changed during read",
            "source_snapshot_drift",
        ),
        ("conversation catalogue drift was refused", "catalogue_drift"),
        (
            "private source /elsewhere/secret-chat.jsonl has owner text",
            "conversation_sampler_failed",
        ),
    ],
)
def test_compact_sampler_failure_is_scoped_and_does_not_expose_error_text(
    tmp_path, monkeypatch, capsys, message, code
):
    repo = tmp_path / "repo"
    repo.mkdir()

    def fail(*args, **kwargs):
        raise insights.ConversationInsightError(message)

    monkeypatch.setattr(insights, "sample_conversation_context", fail)
    assert (
        insights.main(
            [
                "sample",
                "--repo-scope",
                str(repo),
                "--query",
                "private current query",
                "--compact",
            ]
        )
        == 2
    )
    captured = capsys.readouterr()
    assert captured.err == ""
    assert json.loads(captured.out) == {
        "packet_kind": "bounded_workspace_conversation_error",
        "repo_scope": str(repo.resolve()),
        "error_code": code,
    }
    assert "secret-chat" not in captured.out
    assert "private current query" not in captured.out


def test_compact_sampler_refuses_unowned_catalogue_without_changing_it(
    tmp_path, capsys
):
    repo = tmp_path / "repo"
    repo.mkdir()
    codex_root, antigravity_root = tmp_path / "codex", tmp_path / "antigravity"
    source = _codex_session(codex_root, repo)
    source_before = source.read_bytes()
    cache = repo / ".agents/working/conversation-catalogue-v1.json"
    cache.parent.mkdir(parents=True)
    cache.write_bytes(b"owner-owned unrelated state")
    assert (
        insights.main(
            [
                "sample",
                "--repo-scope",
                str(repo),
                "--query",
                "continuity",
                "--compact",
                "--codex-sessions-root",
                str(codex_root),
                "--antigravity-root",
                str(antigravity_root),
            ]
        )
        == 2
    )
    captured = capsys.readouterr()
    assert captured.err == ""
    assert json.loads(captured.out)["error_code"] == "catalogue_collision"
    assert cache.read_bytes() == b"owner-owned unrelated state"
    assert source.read_bytes() == source_before


def test_compact_sampler_invalid_scope_does_not_echo_unvalidated_path(tmp_path, capsys):
    invalid = tmp_path / "private-invalid-location"
    assert (
        insights.main(
            ["sample", "--repo-scope", str(invalid), "--query", "context", "--compact"]
        )
        == 2
    )
    captured = capsys.readouterr()
    assert captured.err == ""
    packet = json.loads(captured.out)
    assert packet["repo_scope"] is None
    assert packet["error_code"] == "conversation_sampler_failed"
    assert str(invalid) not in captured.out


def test_compact_sampler_reports_insufficient_budget_without_truncated_success(
    tmp_path, capsys
):
    repo = tmp_path / "repo"
    repo.mkdir()
    codex_root, antigravity_root = tmp_path / "codex", tmp_path / "antigravity"
    source = _codex_session(codex_root, repo)
    before = source.read_bytes()
    assert (
        insights.main(
            [
                "sample",
                "--repo-scope",
                str(repo),
                "--query",
                "continuity",
                "--compact",
                "--maximum-packet-bytes",
                "1024",
                "--codex-sessions-root",
                str(codex_root),
                "--antigravity-root",
                str(antigravity_root),
            ]
        )
        == 2
    )
    captured = capsys.readouterr()
    assert captured.err == ""
    packet = json.loads(captured.out)
    assert packet["packet_kind"] == "bounded_workspace_conversation_error"
    assert packet["error_code"] == "conversation_packet_budget_insufficient"
    assert packet["repo_scope"] == str(repo.resolve())
    assert "sections" not in packet
    assert len(captured.out.encode()) <= 1024
    assert source.read_bytes() == before


@pytest.mark.parametrize("history_review", [False, True])
def test_owner_history_survives_discovery_cap_before_sampling(tmp_path, history_review):
    repo = tmp_path / "repo"
    repo.mkdir()
    root = tmp_path / "sessions"
    owner_indexes = {34, 36, 38, 40, 42, 43, 45, 47}
    owner_ids = {f"history-{index:03d}" for index in owner_indexes}
    originals = {}
    for index in range(100):
        direct = index in owner_indexes
        path = _identity_session(
            root,
            repo,
            f"history-{index:03d}",
            [
                (
                    "work",
                    "user" if direct else "assistant",
                    f"Actually owner checkpoint provenance must preserve source {index}."
                    if direct
                    else f"Verified checkpoint provenance from delegated task {index}.",
                )
            ],
            parent=None if direct else "other-root",
        )
        modified = 1_700_000_000 - index
        os.utime(path, (modified, modified))
        originals[path] = path.read_bytes()

    returned = []
    for _ in range(2):
        packet = insights.sample_conversation_context(
            repo,
            "owner checkpoint provenance",
            codex_sessions_root=root,
            antigravity_root=tmp_path / "none",
            history_review=history_review,
        )
        owner_sections = [
            section
            for section in packet["sections"]
            if section.get("conversation_id") in owner_ids
            and section["role"] == "user"
            and section.get("source_origin") == "direct"
        ]
        assert bool(owner_sections) is not history_review
        if not history_review:
            assert (
                "owner checkpoint provenance must preserve source"
                in owner_sections[0]["content"]
            )
        assert packet["source_count"] == 24
        assert packet["source_coverage"]["discovered"] == 64
        assert packet["source_coverage"]["complete_history_review"] is False
        returned.append([section["content_sha256"] for section in packet["sections"]])
    assert returned[0] == returned[1]
    assert all(path.read_bytes() == original for path, original in originals.items())


def test_discovery_index_reuses_unchanged_archives_and_respects_read_only(
    tmp_path, monkeypatch
):
    repo = tmp_path / "repo"
    repo.mkdir()
    live_root = tmp_path / "codex" / "sessions"
    archive_root = tmp_path / "codex" / "archived_sessions"
    _codex_session(live_root, repo, "live-conv")
    archive_match = _zstd_copy(
        _codex_session(tmp_path / "build-match", repo, "arch-conv"),
        archive_root / "rollout-2026-09-03T00-00-00-arch-conv.jsonl.zst",
    )
    _zstd_copy(
        _codex_session(tmp_path / "build-foreign", tmp_path / "other", "foreign-conv"),
        archive_root / "rollout-2026-09-03T00-00-00-foreign-conv.jsonl.zst",
    )
    index_path = repo / ".agents/working/conversation-discovery-v1.json"

    monkeypatch.setenv("ANISGUARD_CONNECTED_SCOPE_READ_ONLY", "1")
    read_only_report = insights.discover_conversations(
        repo,
        codex_sessions_root=live_root,
        codex_archived_sessions_root=archive_root,
        antigravity_root=tmp_path / "none",
    )
    assert read_only_report["source_count"] == 2
    assert read_only_report["scan"]["codex"]["discovery_index_written"] is False
    assert not index_path.exists()

    monkeypatch.delenv("ANISGUARD_CONNECTED_SCOPE_READ_ONLY")
    cold = insights.discover_conversations(
        repo,
        codex_sessions_root=live_root,
        codex_archived_sessions_root=archive_root,
        antigravity_root=tmp_path / "none",
    )
    assert cold["scan"]["codex"]["discovery_index_written"] is True
    assert index_path.is_file()
    raw_index = index_path.read_bytes()
    assert raw_index.startswith(insights.DISCOVERY_INDEX_OWNERSHIP_HEADER)
    assert b"Please preserve continuity" not in raw_index
    assert str(archive_match) in json.loads(raw_index)["entries"]

    def fail_scan(*_args, **_kwargs):
        pytest.fail("warm discovery re-scanned unchanged Codex source")

    monkeypatch.setattr(insights, "_codex_zstd_metadata", fail_scan)
    monkeypatch.setattr(insights, "_codex_metadata", fail_scan)
    warm = insights.discover_conversations(
        repo,
        codex_sessions_root=live_root,
        codex_archived_sessions_root=archive_root,
        antigravity_root=tmp_path / "none",
    )
    assert warm["sources"] == cold["sources"]
    assert warm["scan"]["codex"]["discovery_index_hits"] == 3
    assert warm["scan"]["codex"]["discovery_index_misses"] == 0
    assert warm["scan"]["codex"]["compressed_metadata_bytes_read"] == 0
    assert warm["scan"]["codex"]["foreign_workspace_sources"] == 1


def test_discovery_index_catches_fast_overwrite_and_refuses_unowned(tmp_path, capsys):
    repo = tmp_path / "repo"
    other = tmp_path / "othr"
    repo.mkdir()
    other.mkdir()
    codex_root = tmp_path / "codex"
    source = _codex_session(codex_root, repo, "fast-overwrite")

    cold = insights.discover_conversations(
        repo,
        codex_sessions_root=codex_root,
        antigravity_root=tmp_path / "none",
    )
    assert cold["source_count"] == 1

    replacement = source.read_bytes().replace(str(repo).encode(), str(other).encode())
    source.write_bytes(replacement)
    updated = insights.discover_conversations(
        repo,
        codex_sessions_root=codex_root,
        antigravity_root=tmp_path / "none",
    )
    assert updated["source_count"] == 0
    assert updated["scan"]["codex"]["discovery_index_misses"] == 1

    index_path = repo / ".agents/working/conversation-discovery-v1.json"
    owner_bytes = b"owner-managed discovery file\n"
    index_path.write_bytes(owner_bytes)
    assert (
        insights.main(
            [
                "sample",
                "--repo-scope",
                str(repo),
                "--query",
                "continuity",
                "--compact",
                "--codex-sessions-root",
                str(codex_root),
                "--antigravity-root",
                str(tmp_path / "none"),
            ]
        )
        == 2
    )
    captured = capsys.readouterr()
    assert json.loads(captured.out)["error_code"] == "catalogue_collision"
    assert index_path.read_bytes() == owner_bytes


def test_cache_lock_reclaims_dead_owned_and_preboot_legacy_but_preserves_unknown(
    tmp_path, capsys
):
    repo = tmp_path / "repo"
    repo.mkdir()
    codex_root = tmp_path / "codex"
    _codex_session(codex_root, repo, "lock-recovery")
    lock = repo / ".agents/working/conversation-catalogue.lock"
    lock.parent.mkdir(parents=True)

    lock.write_text("stale", encoding="utf-8")
    assert (
        insights.main(
            [
                "sample",
                "--repo-scope",
                str(repo),
                "--query",
                "continuity",
                "--compact",
                "--codex-sessions-root",
                str(codex_root),
                "--antigravity-root",
                str(tmp_path / "none"),
            ]
        )
        == 2
    )
    assert (
        json.loads(capsys.readouterr().out)["error_code"]
        == "conversation_sampler_failed"
    )
    assert lock.read_text(encoding="utf-8") == "stale"

    dead_lock = {
        "schema_version": 1,
        "generated_by": insights.GENERATED_LOCK_MARKER,
        "created_at": "2026-11-12T04:30:15.661552Z",
        "pid": 999999999,
        "boot_id": "00000000-0000-0000-0000-000000000000",
        "process_start": "1",
    }
    lock.write_text(json.dumps(dead_lock), encoding="utf-8")
    recovered = insights.sample_conversation_context(
        repo,
        "continuity",
        codex_sessions_root=codex_root,
        antigravity_root=tmp_path / "none",
    )
    assert recovered["selected_section_count"] >= 1
    assert not lock.exists()

    if insights._linux_boot_epoch_seconds() is not None:
        lock.write_text("1999-01-01T00:00:00Z\n", encoding="utf-8")
        recovered_legacy = insights.sample_conversation_context(
            repo,
            "continuity",
            codex_sessions_root=codex_root,
            antigravity_root=tmp_path / "none",
        )
        assert recovered_legacy["selected_section_count"] >= 1
        assert not lock.exists()


def test_discovery_index_skips_caching_transient_timeouts(tmp_path, monkeypatch):
    repo = tmp_path / "repo"
    repo.mkdir()
    archive_root = tmp_path / "archived"
    archive = _zstd_copy(
        _codex_session(tmp_path / "build-timeout", repo, "timeout-conv"),
        archive_root / "rollout-2026-09-03T00-00-00-timeout-conv.jsonl.zst",
    )
    original = insights._codex_zstd_metadata
    calls = 0

    def timeout_once(*args, **kwargs):
        nonlocal calls
        calls += 1
        if calls == 1:
            return None, "time_limit"
        return original(*args, **kwargs)

    monkeypatch.setattr(insights, "_codex_zstd_metadata", timeout_once)
    first = insights.discover_conversations(
        repo,
        codex_sessions_root=tmp_path / "none",
        codex_archived_sessions_root=archive_root,
        antigravity_root=tmp_path / "none",
    )
    assert first["source_count"] == 0
    assert first["scan"]["codex"]["compressed_source_timeouts"] == 1

    second = insights.discover_conversations(
        repo,
        codex_sessions_root=tmp_path / "none",
        codex_archived_sessions_root=archive_root,
        antigravity_root=tmp_path / "none",
    )
    assert second["source_count"] == 1
    assert (
        str(archive)
        in json.loads(
            (repo / ".agents/working/conversation-discovery-v1.json").read_bytes()
        )["entries"]
    )


def test_antigravity_pre_invocation_unwraps_request_echo_and_ignores_filler_words(
    tmp_path,
):
    repo = tmp_path / "repo"
    repo.mkdir()
    ag_root = tmp_path / "antigravity"
    prompt = "Finish manual Antigravity plugin tool validation cleanly."
    current_prompt = f"Okay but every thing are good; {prompt}"
    prior_prompt = "Earlier hook timing check with diagnostics."
    _, log = _antigravity_conversation(ag_root, repo, "ag-conv")
    log.write_text(
        "\n".join(
            [
                json.dumps(
                    {
                        "step_index": 0,
                        "source": "USER_EXPLICIT",
                        "type": "USER_INPUT",
                        "created_at": "2026-11-13T00:00:00Z",
                        "content": f"<USER_REQUEST>\n{prior_prompt}\n</USER_REQUEST>",
                        "workspace_uris": [f"file://{repo}"],
                    }
                ),
                json.dumps(
                    {
                        "step_index": 1,
                        "source": "USER_EXPLICIT",
                        "type": "USER_INPUT",
                        "created_at": "2026-11-13T00:01:00Z",
                        "content": (
                            f"<USER_REQUEST>\n{current_prompt}\n</USER_REQUEST>\n"
                            "<ADDITIONAL_METADATA>\nThe current local time is: now\n"
                            "</ADDITIONAL_METADATA>"
                        ),
                        "workspace_uris": [f"file://{repo}"],
                    }
                ),
            ]
        )
        + "\n",
        encoding="utf-8",
    )
    # Historical unrelated owner turn that shares substantive and filler terms.
    _, older = _antigravity_conversation(ag_root, repo, "older-conv")
    older.write_text(
        json.dumps(
            {
                "step_index": 0,
                "source": "USER_EXPLICIT",
                "type": "USER_INPUT",
                "created_at": "2026-11-12T00:00:00Z",
                "content": (
                    "<USER_REQUEST>\nOkay but everything good here are want to "
                    "keep Antigravity plugin validation.\n</USER_REQUEST>"
                ),
                "workspace_uris": [f"file://{repo}"],
            }
        )
        + "\n",
        encoding="utf-8",
    )

    packet = insights.sample_conversation_context(
        repo,
        current_prompt,
        codex_sessions_root=tmp_path / "none",
        antigravity_root=ag_root,
        current_conversation_id="ag-conv",
        current_turn_id="inv-1",
    )
    assert all(s.get("conversation_id") != "ag-conv" for s in packet["sections"])
    assert packet["caller_identity"]["omitted_sections"] == {
        "active_lineage_sources": 1
    }
    assert any("Antigravity plugin" in s["content"] for s in packet["sections"])
    for section in packet["sections"]:
        assert not {"are", "but", "every", "everything", "good", "okay", "want"} & set(
            section["matched_query_terms"]
        )
    unwrapped = insights.sample_conversation_context(
        repo,
        current_prompt,
        codex_sessions_root=tmp_path / "none",
        antigravity_root=ag_root,
        exclude_unanswered_query_echo=True,
    )
    assert all(s.get("turn_id") != "step-1" for s in unwrapped["sections"])
    assert unwrapped["caller_identity"]["omitted_sections"] == {
        "unanswered_query_echo": 1
    }


@pytest.mark.parametrize("history_review", [False, True])
@pytest.mark.parametrize("cap", [32768, 65536])
def test_sampler_honors_large_continuity_ceiling_in_both_modes(cap, history_review):
    assert (
        insights._effective_packet_limit(cap, 65536, history_review=history_review)
        == cap
    )
