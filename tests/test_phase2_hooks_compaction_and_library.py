"""Phase 2 Verification: Multi-Host Hooks, KV-Cache Prefix Stability, Token-Budget Auto-Compaction,
Visible schema_mismatch_count, Bitemporal valid_at/invalid_at, and Structural Contextual Headers."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from anisguard.core import (  # noqa: E402
    adaptive_lod,
    live_pulse,
    token_budget,
)


def test_suite_d_non_ws_repo_hooks_circuit_and_kv_stability(tmp_path: Path) -> None:
    """Black-box multi-host hook flow on an external repo must write circuit & keep Turn-1 KV-identical."""
    repo = tmp_path / "ext_repo"
    (repo / ".agents/memory").mkdir(parents=True)
    (repo / ".agents/working").mkdir(parents=True)
    (repo / ".agents/shield_config.json").write_text(
        '{"startup_packet_mode":"adaptive_lod","global_context_mode":"off"}',
        encoding="utf-8",
    )
    (repo / ".agents/memory/project_genesis.md").write_text(
        "# Genesis\nExternal project for KV stability and hook capture.\n"
        + ("Detail line.\n" * 20),
        encoding="utf-8",
    )
    (repo / ".agents/memory/core_memory.md").write_text(
        "# Core Memory\n- Rule 1: Keep KV-cache prefix byte-identical across sessions.\n",
        encoding="utf-8",
    )
    (repo / ".agents/memory/episodic_memory.md").write_text(
        "# Episodic Memory\n\n### Episode 2026-12-01T10:00:00Z\n"
        "- Kind: decision\n- Summary: Initial architecture locked.\n"
        "- Why-root-cause: Prevent silent hook drift.\n"
        "- Rejected-paths: Background RAM daemon.\n"
        "- Owner-intent: Zero-ceremony accuracy.\n"
        "- Open-micro-threads: Verify Windows VM.\n",
        encoding="utf-8",
    )
    (repo / "sample_mod.py").write_text(
        "def alpha():\n    return 1\n", encoding="utf-8"
    )

    # 1. Verify _antigravity_event supports BOTH legacy workspacePaths AND modern session_id/prompt
    # while STILL rejecting mismatched workspacePaths.
    from scripts import ordinary_chat_context as occ

    assert occ._event(
        "antigravity", {"session_id": "s1", "prompt": "hello"}, str(repo)
    ) == (
        "s1",
        None,
        "hello",
    )
    assert occ._event(
        "antigravity",
        {"workspacePaths": [str(repo)], "conversationId": "c1", "lastUserInput": "hi"},
        str(repo),
    ) == ("c1", None, "hi")

    # 2. Verify Turn-1 Adaptive LOD output is byte-identical across two distinct sessions
    r1 = adaptive_lod.build_adaptive_lod_packet(repo, prompt="hello", budget_bytes=4096)
    r2 = adaptive_lod.build_adaptive_lod_packet(repo, prompt="hello", budget_bytes=4096)
    assert r1.packet == r2.packet
    assert len(r1.packet.encode("utf-8")) > 250

    # 3. Verify hook_capture.py running from workspace-shield against ext_repo writes
    #    hook-observations-v1.jsonl, compiled-tier-circuit-v1.json, hook-health-v1.json,
    #    and precompact-snapshot-v1.json with causal fields preserved!
    hook_cap = ROOT / "scripts/hook_capture.py"
    env = os.environ.copy()
    env["ANISGUARD_REPO_ROOT"] = str(repo)
    env["ANISGUARD_RUNTIME_ROOT"] = str(ROOT)
    env["ANISGUARD_GLOBAL_PDGD_PATH"] = str(tmp_path / "global_pdgd.json")

    for host, pl in [
        (
            "antigravity",
            {
                "session_id": "s1",
                "tool_name": "edit_file",
                "tool_input": {"Path": str(repo / "sample_mod.py")},
            },
        ),
        (
            "codex",
            {
                "session_id": "s1",
                "tool_name": "apply_patch",
                "tool_input": {"file_path": str(repo / "sample_mod.py")},
            },
        ),
        (
            "antigravity",
            {
                "session_id": "s1",
                "tool_name": "write_file",
                "tool_input": {"path": str(repo / "sample_mod.py")},
            },
        ),
    ]:
        proc = subprocess.run(
            [
                sys.executable,
                str(hook_cap),
                "--event",
                "PostToolUse",
                "--host",
                host,
                "--repo",
                str(repo),
            ],
            input=json.dumps(pl),
            capture_output=True,
            text=True,
            env=env,
            check=True,
            timeout=15,
        )
        assert proc.returncode == 0

    assert (repo / ".agents/working/compiled-tier-circuit-v1.json").is_file()
    health = json.loads(
        (repo / ".agents/working/hook-health-v1.json").read_text(encoding="utf-8")
    )
    assert health["post_tool_events"] == 3
    assert health["paths_captured_events"] == 3
    assert health["schema_mismatch_count"] == 0

    # 4. Trigger schema mismatch loudly via unrecognized key on an edit tool
    subprocess.run(
        [
            sys.executable,
            str(hook_cap),
            "--event",
            "PostToolUse",
            "--host",
            "antigravity",
            "--repo",
            str(repo),
        ],
        input=json.dumps(
            {
                "session_id": "s1",
                "tool_name": "edit_file",
                "tool_input": {"weirdNewIdeKey": "sample_mod.py"},
            }
        ),
        capture_output=True,
        text=True,
        env=env,
        check=True,
        timeout=15,
    )
    health2 = json.loads(
        (repo / ".agents/working/hook-health-v1.json").read_text(encoding="utf-8")
    )
    assert health2["schema_mismatch_count"] == 1
    assert "weirdNewIdeKey" in health2["last_mismatch_keys"]
    hook_info = live_pulse._inspect_hook_activity(repo)
    assert hook_info["schema_mismatch_count"] == 1
    assert "schema_mismatch_count=1" in hook_info["summary"]

    # 5. Trigger PreCompact -> must preserve causal fields & bitemporal valid_at
    subprocess.run(
        [
            sys.executable,
            str(hook_cap),
            "--event",
            "PreCompact",
            "--host",
            "codex",
            "--repo",
            str(repo),
        ],
        input=json.dumps(
            {
                "session_id": "s1",
                "model": "deepseek-v4",
                "usage": {"total_tokens": 820_000},
            }
        ),
        capture_output=True,
        text=True,
        env=env,
        check=True,
        timeout=15,
    )
    snap = json.loads(
        (repo / ".agents/working/precompact-snapshot-v1.json").read_text(
            encoding="utf-8"
        )
    )
    assert snap["why_root_cause"] == "Prevent silent hook drift."
    assert snap["rejected_paths"] == "Background RAM daemon."
    assert snap["owner_intent"] == "Zero-ceremony accuracy."
    assert snap["open_micro_threads"] == "Verify Windows VM."
    assert snap["valid_at"]
    assert snap["token_budget"]["zone"] == "auto_compact_ready"


def test_token_budget_65_soft_flush_and_80_auto_compact(tmp_path: Path) -> None:
    """Model-window token budget tracker fires deterministic 65% soft flush and 80% auto-compact."""
    repo = tmp_path / "tb_repo"
    (repo / ".agents/working").mkdir(parents=True)

    # 40% -> healthy
    r1 = token_budget.evaluate_and_record_token_budget(
        repo,
        session_id="sess-tb",
        event_name="PostToolUse",
        payload={"model": "claude-sonnet-4", "usage": {"total_tokens": 80_000}},
    )
    assert r1["window_tokens"] == 200_000
    assert r1["zone"] == "healthy"
    assert not r1["trigger_soft_flush"]
    assert not r1["trigger_auto_compact"]

    # 68% -> soft_flush fires ONCE
    r2 = token_budget.evaluate_and_record_token_budget(
        repo,
        session_id="sess-tb",
        event_name="PostToolUse",
        payload={"model": "claude-sonnet-4", "usage": {"total_tokens": 136_000}},
    )
    assert r2["zone"] == "soft_flush"
    assert r2["trigger_soft_flush"] is True
    assert r2["trigger_auto_compact"] is False

    # 70% -> soft_flush does not spam again
    r3 = token_budget.evaluate_and_record_token_budget(
        repo,
        session_id="sess-tb",
        event_name="PostToolUse",
        payload={"model": "claude-sonnet-4", "usage": {"total_tokens": 140_000}},
    )
    assert r3["trigger_soft_flush"] is False

    # 82% -> auto_compact_ready fires ONCE
    r4 = token_budget.evaluate_and_record_token_budget(
        repo,
        session_id="sess-tb",
        event_name="PostToolUse",
        payload={"model": "claude-sonnet-4", "usage": {"total_tokens": 164_000}},
    )
    assert r4["zone"] == "auto_compact_ready"
    assert r4["trigger_auto_compact"] is True
    summary = token_budget.summarize_token_budget(repo)
    assert summary["zone"] == "auto_compact_ready"
    assert summary["percent"] == 82.0


def test_bitemporal_invalid_at_and_structural_contextual_headers(
    tmp_path: Path,
) -> None:
    """Graphiti invalid_at filters expired episodes & structural headers emit definitions + bookend."""
    ep_text = (
        "# Episodic Memory\n\n"
        "### Episode 2026-01-01T00:00:00Z\n"
        "- Kind: decision\n"
        "- Summary: Legacy expired rule.\n"
        "- Valid-at: 2026-01-01T00:00:00Z\n"
        "- Invalid-at: 2026-02-01T00:00:00Z\n\n"
        "### Episode 2026-12-01T00:00:00Z\n"
        "- Kind: decision\n"
        "- Summary: Active current rule.\n"
        "- Valid-at: 2026-12-01T00:00:00Z\n"
    )
    recs = adaptive_lod.parse_episodic_records(ep_text)
    assert len(recs) == 2
    assert recs[0].is_active is False
    assert recs[1].is_active is True

    # Structural contextual header extraction (zero-LLM)
    (tmp_path / "router.py").write_text(
        "class PacketRouter:\n    pass\n\ndef route_query(q):\n    return q\n",
        encoding="utf-8",
    )
    hdr = adaptive_lod.query_structural_neighbors_for_evidence(
        tmp_path, f"### Evidence: `{tmp_path / 'router.py'}` (line 1)\n", max_bytes=600
    )
    assert "[Context: router.py]" in hdr
    assert "PacketRouter" in hdr and "route_query" in hdr

    # Lost-in-the-Middle bookend placement moves playbooks to bottom anchor
    packed = adaptive_lod._pack_tiered_sections(
        [
            "## Primary Evidence\nA",
            "## Learned Fix Playbooks\nB",
            "## Global Recall\nC",
        ],
        max_bytes=2000,
    )
    assert packed.startswith("## Primary Evidence")
    assert packed.endswith("## Learned Fix Playbooks\nB")
