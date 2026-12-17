"""Authentic reviewed imports, native save recovery and lossless promotion."""

from __future__ import annotations

import json
import os
import signal
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

import pytest

import conversation_insights as insights
import working_set

NOW = datetime(2026, 10, 23, 12, tzinfo=timezone.utc)


@pytest.fixture(scope="session")
def native_binary(request: pytest.FixtureRequest) -> Path:
    root = Path(__file__).resolve().parents[1]
    for env_key in ("ANISGUARD_NATIVE_MCP_BINARY", "ANISGUARD_EXPERIMENTAL_CORE"):
        configured = os.environ.get(env_key, "").strip()
        if configured:
            return Path(configured).expanduser().resolve(strict=False)
    root_binary = root / "gem-core"
    if root_binary.is_file() and os.access(root_binary, os.X_OK):
        return root_binary
    return request.getfixturevalue("experimental_core_binary")


@pytest.fixture
def imported(tmp_path):
    repo = tmp_path / "repo"
    repo.mkdir()
    memory = repo / ".agents/memory"
    memory.mkdir(parents=True)
    for tier in ("core", "episodic", "archival"):
        (memory / f"{tier}_memory.md").write_text(f"# {tier} memory\n")

    def make(items=None, *, apply=True):
        source = tmp_path / "owner-source.txt"
        source.write_text(
            "Owner: use the local renderer only when available; retain the exception.\n"
        )
        request = {
            "source": {
                "path": str(source),
                "kind": "chat_export",
                "observed_at": "2026-10-23T10:00:00Z",
                "locators": ["owner:message-1"],
            },
            "review": {
                "owner_reviewed": True,
                "reviewer": "actual owner",
                "reviewed_at": "2026-10-23T11:00:00Z",
                "global_scope_attested": True,
            },
            "insights": items
            or [
                {
                    "id": "conditional-choice",
                    "type": "hypothesis",
                    "scope": "repository",
                    "summary": "Use the local renderer ONLY IF it is available.",
                    "details": (
                        "EXCEPTION: preserve the remote path when the local "
                        "renderer is unavailable."
                    ),
                }
            ],
        }
        preview = insights.preview_import(repo, request)
        if apply:
            receipt = insights.apply_import(
                repo, preview, preview["preview_id"], now=NOW
            )
        else:
            receipt = None
            target = repo / preview["target_relative_path"]
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(insights._document_bytes(preview["candidate"]))
        candidate_id = preview["candidate_id"]
        return (
            repo,
            source,
            candidate_id,
            repo / preview["target_relative_path"],
            receipt,
        )

    return make


@pytest.fixture
def native(monkeypatch):
    calls = []

    def append(repo, args):
        path = Path(repo) / ".agents/memory/episodic_memory.md"
        with path.open("a") as handle:
            handle.write("\n### Episode 2026-10-23T12:00:00Z\n")
            for field, key in (
                ("Kind", "kind"),
                ("Summary", "summary"),
                ("Evidence", "evidence"),
                ("Confidence", "confidence"),
            ):
                handle.write(f"- {field}: {args[key]}\n")
            handle.write(
                "- Temporal-status: active\n- Source: mcp:record_memory_checkpoint\n"
            )
            handle.write(f"- Next-step: {args.get('next_step', '')}\n")

    def invoke(repo, args, **kwargs):
        calls.append(dict(args))
        path = Path(repo) / ".agents/memory/episodic_memory.md"
        collision = f"- Summary: {args['summary']}\n" in path.read_text()
        if collision:
            exact = working_set.checkpoint_record_matches(repo, args)
            return {
                "success": exact,
                "status": "duplicate" if exact else "refused",
                "native_ack": {"operation_success": True, "repo_scope": str(repo)},
                "content": "Checkpoint already exists; duplicate not written.",
            }
        append(repo, args)
        return {
            "success": True,
            "status": "saved",
            "native_ack": {"operation_success": True, "repo_scope": str(repo)},
            "content": "Repository checkpoint recorded.",
        }

    monkeypatch.setattr(working_set, "invoke_native_record_checkpoint", invoke)
    return calls, append, invoke


def test_authentic_import_preserves_meaning_provenance_and_idempotence(
    imported, native
):
    repo, source, candidate_id, _, receipt = imported()
    calls, _, _ = native
    result = insights.promote_candidate(repo, candidate_id, now=NOW)
    assert result["success"] is True
    assert len(calls) == 1
    assert calls[0]["kind"] == "discovery"
    assert calls[0]["confidence"] == "uncertain"
    assert "ONLY IF" in calls[0]["summary"]
    assert "EXCEPTION" in calls[0]["evidence"]
    detail = insights.inspect_candidate(repo, candidate_id)
    assert detail["import_receipt_id"] == receipt["receipt_id"]
    assert detail["source_current"] is True
    assert detail["reviewed_candidate"]["source"]["source_path"] == str(source)
    assert detail["reviewed_candidate"]["source"]["source_locators"] == [
        "owner:message-1"
    ]
    assert detail["reviewed_candidate"]["review"]["reviewer"] == "actual owner"
    assert detail["reviewed_candidate_sha256"] in calls[0]["evidence"]
    assert detail["promotion"]["state"] == "applied"
    again = insights.promote_candidate(repo, candidate_id, now=NOW)
    assert again["success"] is True
    assert again["changed"] is False
    assert again["repository_memory_written"] is False
    assert len(calls) == 1
    listing = insights.inspect_candidates(repo)["candidates"][0]
    assert listing["promotion"]["promoted_insights"] == ["conditional-choice"]


def test_mutable_review_flag_without_import_receipt_never_authorizes_save(
    imported, native
):
    repo, _, candidate_id, _, _ = imported(apply=False)
    with pytest.raises(
        insights.ConversationInsightError, match="authentic applied reviewed import"
    ):
        insights.promote_candidate(repo, candidate_id)
    assert native[0] == []


@pytest.mark.parametrize("field", ["summary", "review", "scope"])
def test_changed_reviewed_content_fails_before_native_write(imported, native, field):
    repo, _, candidate_id, path, _ = imported()
    document = json.loads(path.read_text())
    if field == "summary":
        document["insights"][0]["summary"] = "Changed after owner review"
    elif field == "review":
        document["review"]["reviewer"] = "different actor"
    else:
        document["repo_scope"] = str(repo.parent)
    path.write_text(json.dumps(document))
    with pytest.raises(insights.ConversationInsightError, match="changed|scope"):
        insights.promote_candidate(repo, candidate_id)
    assert native[0] == []


@pytest.mark.parametrize("change", ["delete", "drift"])
def test_missing_or_changed_source_fails_closed(imported, native, change):
    repo, source, candidate_id, _, _ = imported()
    source.unlink() if change == "delete" else source.write_text(
        "Different owner instruction"
    )
    with pytest.raises(insights.ConversationInsightError, match="source"):
        insights.promote_candidate(repo, candidate_id)
    assert native[0] == []


def test_lock_refusal_precedes_native_save(imported, native):
    repo, _, candidate_id, _, _ = imported()
    lock = repo / ".agents/working/conversation-insight.lock"
    lock.write_text("another active transaction")
    with pytest.raises(insights.ConversationInsightError, match="lock already exists"):
        insights.promote_candidate(repo, candidate_id)
    assert native[0] == []


def test_live_typed_guard_is_preserved(imported, native):
    repo, _, candidate_id, _, _ = imported()
    identity = insights._promotion_process_identity(os.getpid())
    content = insights._canonical_json(
        {
            "schema_version": 1,
            "operation": "conversation_promotion_guard",
            "repo_scope": str(repo),
            **identity,
        }
    )
    guard = repo / ".agents/working/conversation-insight.lock"
    guard.write_bytes(content)
    with pytest.raises(insights.ConversationInsightError, match="still alive"):
        insights.promote_candidate(repo, candidate_id)
    assert guard.read_bytes() == content
    assert native[0] == []


def test_sigkill_after_real_native_save_recovers_owned_guard_and_journal(
    imported, monkeypatch, tmp_path, native_binary
):
    assert native_binary.is_file(), "The qualified native candidate is required"
    repo, _, candidate_id, _, _ = imported()
    home = tmp_path / "killed-worker-home"
    home.mkdir()
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("ANISGUARD_GLOBAL_MEMORY_ROOT", str(home / "global"))
    script = """
import os,signal,sys
import conversation_insights as insights
import working_set
original = working_set.invoke_native_record_checkpoint
def save_then_kill(*args, **kwargs):
    result = original(*args, **kwargs)
    assert result['success'], result
    os.kill(os.getpid(), signal.SIGKILL)
working_set.invoke_native_record_checkpoint = save_then_kill
insights.promote_candidate(sys.argv[1], sys.argv[2], native_binary=sys.argv[3])
"""
    killed = subprocess.run(
        [sys.executable, "-c", script, str(repo), candidate_id, str(native_binary)],
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert killed.returncode == -signal.SIGKILL, killed.stderr
    guard = repo / ".agents/working/conversation-insight.lock"
    previous_guard = guard.read_bytes()
    assert json.loads(previous_guard)["operation"] == "conversation_promotion_guard"
    before = (repo / ".agents/memory/episodic_memory.md").read_bytes()
    resumed = insights.promote_candidate(
        repo, candidate_id, native_binary=native_binary
    )
    assert resumed["success"] is True
    assert resumed["changed"] is False
    assert resumed["items"][0]["outcome"] == "recovered"
    assert not guard.exists()
    assert (repo / ".agents/memory/episodic_memory.md").read_bytes() == before
    retained = list(
        (repo / ".agents/working/conversation-insight-receipts").glob(
            "promotion-guard-*.preimage"
        )
    )
    assert len(retained) == 1 and retained[0].read_bytes() == previous_guard


def test_response_lost_after_save_reconciles_without_second_native_call(
    imported, native, monkeypatch
):
    repo, _, candidate_id, _, _ = imported()
    calls, append, invoke = native

    def lost_response(target, args, **kwargs):
        calls.append(dict(args))
        append(target, args)
        raise RuntimeError("response lost after save")

    monkeypatch.setattr(working_set, "invoke_native_record_checkpoint", lost_response)
    with pytest.raises(
        insights.ConversationInsightError, match="outcome is unresolved"
    ):
        insights.promote_candidate(repo, candidate_id, now=NOW)
    assert (
        insights.inspect_candidate(repo, candidate_id)["promotion"]["recovery_required"]
        is True
    )
    monkeypatch.setattr(working_set, "invoke_native_record_checkpoint", invoke)
    result = insights.promote_candidate(repo, candidate_id, now=NOW)
    assert result["success"] is True
    assert result["items"][0]["outcome"] == "recovered"
    assert len(calls) == 1


@pytest.mark.parametrize("failure", ["item_receipt", "candidate", "final_receipt"])
def test_write_failure_resumes_without_replaying_saved_content(
    imported, native, monkeypatch, failure
):
    repo, _, candidate_id, path, _ = imported()
    original_write = insights._atomic_write
    failed = False

    def interrupted(target, content):
        nonlocal failed
        payload = json.loads(content)
        journal = target.name.startswith("conversation-promotion-")
        trigger = (
            (failure == "candidate" and target == path)
            or (
                failure == "final_receipt"
                and journal
                and payload.get("state") == "applied"
            )
            or (
                failure == "item_receipt"
                and journal
                and payload.get("state") == "pending"
                and any(x["state"] == "saved" for x in payload.get("items", []))
            )
        )
        if trigger and not failed:
            failed = True
            raise OSError("simulated storage interruption")
        return original_write(target, content)

    monkeypatch.setattr(insights, "_atomic_write", interrupted)
    with pytest.raises(OSError, match="storage interruption"):
        insights.promote_candidate(repo, candidate_id, now=NOW)
    assert failed
    result = insights.promote_candidate(repo, candidate_id, now=NOW)
    assert result["success"] is True
    assert len(native[0]) == 1
    assert (
        insights.inspect_candidate(repo, candidate_id)["promotion"]["recovery_required"]
        is False
    )


def test_partial_retry_skips_saved_item_and_retains_full_overcapacity_and_foreign_items(
    imported, native
):
    long_summary = (
        "Hypothesis "
        + "detail " * 80
        + "ONLY IF owner accepts; EXCEPTION: keep original."
    )
    items = [
        {
            "id": "short",
            "type": "decision",
            "scope": "repository",
            "summary": "Retain existing local behavior.",
        },
        {
            "id": "long",
            "type": "hypothesis",
            "scope": "repository",
            "summary": long_summary,
        },
        {
            "id": "global",
            "type": "preference",
            "scope": "system_workflow",
            "global_context_type": "workflow_preference",
            "summary": "Ask before changing accounts.",
        },
    ]
    repo, _, candidate_id, _, _ = imported(items)
    first = insights.promote_candidate(repo, candidate_id, now=NOW)
    assert first["success"] is False
    assert first["promoted_insights"] == ["short"]
    assert {x["state"] for x in first["pending_insights"]} == {
        "pending_capacity",
        "pending_scope",
    }
    detail = insights.inspect_candidate(repo, candidate_id)
    assert detail["candidate"]["status"] == "partially_promoted"
    assert detail["reviewed_candidate"]["insights"] == detail["candidate"]["insights"]
    assert detail["candidate"]["insights"][1]["summary"] == long_summary
    assert len(native[0]) == 1
    insights.promote_candidate(repo, candidate_id, now=NOW)
    assert len(native[0]) == 1


def test_duplicate_summary_with_changed_conditions_remains_pending(imported, native):
    repo, _, first_id, _, _ = imported()
    insights.promote_candidate(repo, first_id, now=NOW)
    changed = [
        {
            "id": "conditional-choice",
            "type": "hypothesis",
            "scope": "repository",
            "summary": "Use the local renderer ONLY IF it is available.",
            "details": (
                "EXCEPTION: this replacement requires additional owner approval."
            ),
        }
    ]
    _, _, second_id, _, _ = imported(changed)
    second = insights.promote_candidate(repo, second_id, now=NOW)
    assert second["success"] is False
    assert second["repository_memory_written"] is False
    assert second["promoted_insights"] == []
    assert second["pending_insights"][0]["state"] == "pending_refused"


def test_concurrent_candidate_edit_is_preserved(imported, native, monkeypatch):
    repo, _, candidate_id, path, _ = imported()
    invoke = native[2]

    def owner_edit(target, args, **kwargs):
        result = invoke(target, args, **kwargs)
        document = json.loads(path.read_text())
        document["owner_note"] = "Preserve this concurrent edit"
        path.write_text(json.dumps(document))
        return result

    monkeypatch.setattr(working_set, "invoke_native_record_checkpoint", owner_edit)
    with pytest.raises(
        insights.ConversationInsightError, match="changed during promotion"
    ):
        insights.promote_candidate(repo, candidate_id, now=NOW)
    assert json.loads(path.read_text())["owner_note"] == "Preserve this concurrent edit"


def test_source_drift_between_items_stops_following_native_writes(
    imported, native, monkeypatch
):
    items = [
        {
            "id": "first",
            "type": "decision",
            "scope": "repository",
            "summary": "Preserve the first reviewed decision.",
        },
        {
            "id": "second",
            "type": "decision",
            "scope": "repository",
            "summary": "Preserve the second reviewed decision.",
        },
    ]
    repo, source, candidate_id, _, _ = imported(items)
    original_source = source.read_bytes()
    invoke = native[2]

    def changed_source(target, args, **kwargs):
        result = invoke(target, args, **kwargs)
        source.write_text("Changed after the first save")
        return result

    monkeypatch.setattr(working_set, "invoke_native_record_checkpoint", changed_source)
    with pytest.raises(
        insights.ConversationInsightError, match="source changed during promotion"
    ):
        insights.promote_candidate(repo, candidate_id, now=NOW)
    assert len(native[0]) == 1
    source.write_bytes(original_source)
    monkeypatch.setattr(working_set, "invoke_native_record_checkpoint", invoke)
    resumed = insights.promote_candidate(repo, candidate_id, now=NOW)
    assert resumed["success"] is True
    assert len(native[0]) == 2


def test_journal_argument_changes_are_refused(imported, native, monkeypatch):
    repo, _, candidate_id, _, _ = imported()
    invoke = native[2]

    def refuse(target, args, **kwargs):
        raise RuntimeError("interrupted before save")

    monkeypatch.setattr(working_set, "invoke_native_record_checkpoint", refuse)
    with pytest.raises(insights.ConversationInsightError):
        insights.promote_candidate(repo, candidate_id, now=NOW)
    journal = next(
        (repo / ".agents/working/conversation-insight-receipts").glob(
            "conversation-promotion-*.json"
        )
    )
    payload = json.loads(journal.read_text())
    payload["items"][0]["arguments"]["summary"] = "Unreviewed journal mutation"
    journal.write_text(json.dumps(payload))
    monkeypatch.setattr(working_set, "invoke_native_record_checkpoint", invoke)
    with pytest.raises(insights.ConversationInsightError, match="journal arguments"):
        insights.promote_candidate(repo, candidate_id, now=NOW)
    assert native[0] == []


def test_real_native_save_and_durable_readback_use_authentic_import(
    imported, monkeypatch, tmp_path, native_binary
):
    assert native_binary.is_file(), (
        "Qualified candidate native binary is required for this integration check"
    )
    home = tmp_path / "isolated-home"
    home.mkdir()
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("USERPROFILE", str(home))
    monkeypatch.setenv("ANISGUARD_GLOBAL_MEMORY_ROOT", str(home / "global"))
    repo, _, candidate_id, _, _ = imported()
    result = insights.promote_candidate(
        repo, candidate_id, native_binary=native_binary, now=NOW
    )
    assert result["success"] is True
    assert result["native_acknowledgement"]["operation_success"] is True
    assert working_set.checkpoint_record_matches(repo, result["items"][0]["arguments"])
    assert insights.inspect_candidate(repo, candidate_id)["promotion"][
        "promoted_insights"
    ] == ["conditional-choice"]
