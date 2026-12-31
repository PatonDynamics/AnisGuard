"""Regression tests for live-flight AnisGuard v3.5.0 session guardrails.

Covers five real production behaviors caught during live multi-turn Antigravity
sessions in connected repositories:
1. Per-query implicit PDGD deduplication (stops 20+ read_file / 30+ PostInvocation
   callbacks on one turn from slamming HeLa weights into the 0.01 floor or flooding
   the global PDGD prior).
2. Unchanged PostInvocation short-circuit (skips redundant behavioral/HeLa/circuit
   writes when snapshot_id has not changed).
3. Clean Compiled Tier Circuit rows (no conversation_history flood on read_file,
   canonical turn_router gear mapping, and tightened _HISTORY_CUE_RE so "before
   reporting completion" does not false-trigger historical recall).
4. Prose-verb filtering in nuance_harvest negated_targets (rejects ordinary English
   verbs/adverbs like "write", "override", "ever", "per" while keeping real code
   targets and backticked identifiers).
5. Antigravity SessionStart -> PreInvocation deduplication on the same Turn-1 prompt.
"""

from __future__ import annotations

import json
import types
from pathlib import Path

import pytest

import unified_learning
from anisguard.controller import context_controller_circuit as ccc
from anisguard.core import nuance_harvest
from scripts import hook_capture, ordinary_chat_context


def _seed_rank_features(repo: Path, query_sha: str) -> None:
    for rel in ("src/runpod.ts", "src/index.ts", "src/ipc.ts"):
        p = repo / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(f"// {rel}\n", encoding="utf-8")
    working = repo / ".agents" / "working"
    working.mkdir(parents=True, exist_ok=True)
    payload = {
        "schema_version": 1,
        "query_sha256": query_sha,
        "items": [
            {
                "path": "src/runpod.ts",
                "score": 14.3,
                "features": [1.0, 0.3, 0.1, 0.05, 0.99, 1.0, 0.1, 0.0],
            },
            {
                "path": "src/index.ts",
                "score": 11.2,
                "features": [0.5, 0.3, 0.1, 0.6, 0.0, 1.0, 0.0, 0.1],
            },
            {
                "path": "src/ipc.ts",
                "score": 11.0,
                "features": [0.4, 0.3, 0.1, 0.8, 0.0, 1.0, 0.0, 0.0],
            },
        ],
    }
    (working / "last-rank-features-v1.json").write_text(
        json.dumps(payload), encoding="utf-8"
    )


def test_per_query_pdgd_dedup_prevents_read_and_postinvocation_amplification(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    gp_path = tmp_path / "global_pdgd_prior.json"
    monkeypatch.setenv("ANISGUARD_GLOBAL_PDGD_PATH", str(gp_path))
    monkeypatch.delenv("ANISGUARD_OBSERVER_MODE", raising=False)
    monkeypatch.delenv("ANISGUARD_GLOBAL_PDGD_DISABLE", raising=False)

    q1 = "a" * 64
    _seed_rank_features(repo, q1)

    # Simulate 15 repeated read_file PostToolUse hooks on the exact same Turn-1 query.
    for _ in range(15):
        hook_capture.handle_post_tool_use(
            repo,
            {
                "tool_name": "read_file",
                "tool_input": {"Path": str(repo / "src/index.ts")},
                "session_id": "live-sess-1",
            },
            host="antigravity",
        )

    state_after_reads = unified_learning.load_state(repo)
    assert state_after_reads["pdgd_updates"] == 1
    # HeLa slot (index 4) must NOT crash to the 0.01 floor from repeated reads.
    assert state_after_reads["pdgd_weights"][4] > 0.05

    # One edit_file on the same query is allowed to record at most 1 edit-mode PDGD step,
    # and subsequent edit_file + PostInvocation calls on the same query must dedup cleanly.
    for _ in range(6):
        hook_capture.handle_post_tool_use(
            repo,
            {
                "tool_name": "edit_file",
                "tool_input": {"Path": str(repo / "src/ipc.ts")},
                "session_id": "live-sess-1",
            },
            host="antigravity",
        )
    for _ in range(10):
        hook_capture.handle_precompact_or_stop(
            repo,
            {"session_id": "live-sess-1"},
            event_name="PostInvocation",
            host="antigravity",
        )

    state_after_edits = unified_learning.load_state(repo)
    assert state_after_edits["pdgd_updates"] == 2
    gp = unified_learning.load_global_pdgd_prior()
    assert gp["global_updates"] == 2

    # A brand-new query_sha256 immediately unlocks a fresh PDGD update on Turn 2.
    q2 = "b" * 64
    _seed_rank_features(repo, q2)
    hook_capture.handle_post_tool_use(
        repo,
        {
            "tool_name": "read_file",
            "tool_input": {"Path": str(repo / "src/ipc.ts")},
            "session_id": "live-sess-1",
        },
        host="antigravity",
    )
    assert unified_learning.load_state(repo)["pdgd_updates"] == 3


def test_tier_circuit_does_not_flood_on_reads_and_maps_gears_and_before_cleanly(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo = tmp_path / "repo"
    (repo / ".agents" / "working").mkdir(parents=True)
    monkeypatch.setenv("ANISGUARD_GLOBAL_PDGD_PATH", str(tmp_path / "gp.json"))
    q1 = "c" * 64
    _seed_rank_features(repo, q1)

    # Mark conversation_history_used=True as Turn 2 might.
    (repo / ".agents" / "working" / "last-tier-signals-v1.json").write_text(
        json.dumps(
            {
                "schema_version": 1,
                "recorded_at_epoch": 9_999_999_999.0,
                "conversation_history_used": True,
                "global_matched_ids": [],
                "peer_peek_active": False,
            }
        ),
        encoding="utf-8",
    )

    # Routine read_file calls must NOT write archival_cold=high circuit rows.
    for _ in range(12):
        hook_capture.handle_post_tool_use(
            repo,
            {
                "tool_name": "read_file",
                "tool_input": {"Path": str(repo / "src/index.ts")},
                "session_id": "sess-circuit",
            },
            host="antigravity",
        )
    assert ccc.load_tier_circuit_rows(repo) == []

    # Gear mapping & tightened history cue checks.
    ev_audit = ccc.extract_tier_evidence(
        "Verify every change with tests before reporting completion.",
        gear="question_or_audit",
    )
    assert ev_audit["intent_gear"] == "verification"
    assert ev_audit["history_cue"] == "no"

    ev_fix = ccc.extract_tier_evidence("Fix blur lag", gear="surgical_fix")
    assert ev_fix["intent_gear"] == "code_edit"

    ev_hist = ccc.extract_tier_evidence(
        "What did we decide before compaction last week?",
        gear="historical_recall",
    )
    assert ev_hist["intent_gear"] == "historical_recall"
    assert ev_hist["history_cue"] == "yes"


def test_nuance_negation_filters_prose_verbs_while_keeping_real_code_targets(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("ANISGUARD_INTENT_POLARITY", "1")
    prose_prompt = (
        "Do NOT Override Host Thermal Defaults. Never write model weights to ~/.cache. "
        "Detect wedged PCIe without ever invoking nvidia-smi, never recommending weight "
        "streaming, and never forcing GPU rendering so it can never wedge per turn."
    )
    parsed = nuance_harvest.parse_prompt_intent_polarity(prose_prompt, repo=tmp_path)
    for bad in (
        "Override",
        "write",
        "ever",
        "recommending",
        "invoking",
        "forcing",
        "wedge",
        "per",
    ):
        assert bad not in parsed["negated_targets"]
        assert bad.lower() not in [t.lower() for t in parsed["negated_targets"]]

    code_prompt = (
        "Only inspect hardware-capacity.ts, do NOT touch billing.py or `write.py` "
        "and avoid auth_legacy."
    )
    parsed_code = nuance_harvest.parse_prompt_intent_polarity(
        code_prompt, repo=tmp_path
    )
    assert "billing.py" in parsed_code["negated_targets"]
    assert "write.py" in parsed_code["negated_targets"]
    assert "auth_legacy" in parsed_code["negated_targets"]


def test_antigravity_session_start_dedups_identical_turn1_preinvocation(
    tmp_path: Path,
) -> None:
    repo = tmp_path / "repo"
    (repo / ".agents" / "working").mkdir(parents=True)
    session = "11111111-2222-3333-4444-555555555555"
    prompt = "Verify PeerWorkstation parity and optimize renderer performance."

    # 1. SessionStart runs without --allow-pre-invocation and records Turn 1.
    ss_args = types.SimpleNamespace(
        host="antigravity",
        allow_pre_invocation=False,
        antigravity_cli_data_root=None,
        antigravity_desktop_data_root=None,
    )
    ss_key = ordinary_chat_context._antigravity_dedup_key(
        ss_args, {}, session, prompt, allow_session_start=True
    )
    assert ss_key is not None
    assert ss_key["from_session_start"] is True
    assert (
        ordinary_chat_context._update_dedup_state(repo, session, ss_key, delivered=True)
        is False
    )

    # 2. Immediate PreInvocation (invocationNum=1) for the EXACT same Turn-1 prompt
    #    must be detected as a duplicate and skipped.
    pre_args = types.SimpleNamespace(
        host="antigravity",
        allow_pre_invocation=True,
        antigravity_cli_data_root=None,
        antigravity_desktop_data_root=None,
    )
    pre_key = ordinary_chat_context._antigravity_dedup_key(
        pre_args,
        {"initialNumSteps": 24, "invocationNum": 1},
        session,
        prompt,
    )
    assert pre_key is not None
    assert ordinary_chat_context._update_dedup_state(repo, session, pre_key) is True

    # 3. Turn 2 with a new prompt must NOT be suppressed.
    turn2_key = ordinary_chat_context._antigravity_dedup_key(
        pre_args,
        {"initialNumSteps": 40, "invocationNum": 2},
        session,
        "Now run the build and summarize performance gains.",
    )
    assert turn2_key is not None
    assert ordinary_chat_context._update_dedup_state(repo, session, turn2_key) is False
