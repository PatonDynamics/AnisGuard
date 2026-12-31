"""End-to-end tests for Adaptive LOD, ACT-R ranking, causal checkpoints, and SourceLens memory/ fix."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from anisguard.core import (  # noqa: E402
    adaptive_lod,
    source_graph,
)


def _make_repo(tmp_path: Path) -> Path:
    repo = tmp_path / "demo-repo"
    mem = repo / ".agents" / "memory"
    mem.mkdir(parents=True)
    (mem / "project_genesis.md").write_text(
        "# Project Genesis\n\n- Canonical local-first memory workstation.\n",
        encoding="utf-8",
    )
    (mem / "core_memory.md").write_text(
        "# Core Memory\n\n"
        "### Active Fact\n"
        "- Summary: Keep Turn-1 context compact and cache-friendly.\n"
        "- Temporal-status: active\n\n"
        "### Old Fact\n"
        "- Summary: Legacy 48 KB raw transcript dump is mandatory.\n"
        "- Temporal-status: superseded\n",
        encoding="utf-8",
    )
    (mem / "episodic_memory.md").write_text("# Episodic Memory\n", encoding="utf-8")
    (mem / "archival_memory.md").write_text("# Archival Memory\n", encoding="utf-8")
    peer = tmp_path / "peer-repo"
    peer.mkdir(exist_ok=True)
    (repo / ".agents" / "shield_config.json").write_text(
        json.dumps(
            {
                "startup_packet_mode": "adaptive_lod",
                "adaptive_lod_budget_bytes": 10240,
                "read_only_peer_repos": [str(peer.resolve())],
            }
        ),
        encoding="utf-8",
    )
    return repo


def test_act_r_ranking_protects_recency_head_and_lifts_reinforced_causal() -> None:
    now = datetime(2026, 11, 30, 12, 0, tzinfo=timezone.utc)
    episodes = [
        adaptive_lod.EpisodeRecord(
            header_ts=f"2026-11-{day:02d}T10:00:00Z",
            observed_at=f"2026-11-{day:02d}T10:00:00Z",
            kind="fix",
            summary=f"Routine update day {day}",
            order_index=day,
        )
        for day in range(10, 29)
    ]
    # Add an older episode reinforced multiple times with causal surprise notes.
    reinforced = adaptive_lod.EpisodeRecord(
        header_ts="2026-11-01T10:00:00Z",
        observed_at="2026-11-01T10:00:00Z",
        kind="decision",
        summary="KV-cache prefix stability invariant",
        why_root_cause="Dynamic Turn-1 timestamps invalidated provider prompt cache.",
        rejected_paths="Injecting volatile JSON at top of system prompt.",
        reinforced_dates=(
            "2026-11-26T10:00:00Z",
            "2026-11-28T10:00:00Z",
            "2026-11-29T10:00:00Z",
        ),
        order_index=0,
    )
    superseded = adaptive_lod.EpisodeRecord(
        header_ts="2026-11-29T11:00:00Z",
        observed_at="2026-11-29T11:00:00Z",
        kind="decision",
        summary="Obsolete choice",
        temporal_status="superseded",
        order_index=99,
    )
    ranked = adaptive_lod.rank_episodes_act_r(
        [*episodes, reinforced, superseded], limit=6, now=now
    )
    summaries = [r.summary for r in ranked]
    assert "Obsolete choice" not in summaries
    # Newest recency head (day 28, day 27) must survive.
    assert "Routine update day 28" in summaries
    assert "Routine update day 27" in summaries
    # Reinforced causal episode must climb into the selected window.
    assert "KV-cache prefix stability invariant" in summaries


def test_adaptive_lod_budget_fit_bitemporal_filter_and_delta_unchanged(
    tmp_path: Path,
) -> None:
    repo = _make_repo(tmp_path)
    ep_path = repo / ".agents" / "memory" / "episodic_memory.md"
    blocks = ["# Episodic Memory\n"]
    for i in range(1, 16):
        blocks.append(
            f"\n### Episode 2026-11-{i:02d}T10:00:00Z\n"
            f"- Kind: fix\n"
            f"- Summary: Milestone {i} hardened market-data cycler and rate-limit failover.\n"
            f"- Evidence: Verified 96/96 tests passing across endpoint pool {i}.\n"
            f"- Confidence: verified\n"
            f"- Temporal-status: active\n"
            f"- Observed-at: 2026-11-{i:02d}T10:00:00Z\n"
            f"- Why-root-cause: Parallel Promise.all Stage-2 fan-out blasted keyless OHLCV providers.\n"
            f"- Rejected-paths: Adding sleep delays inside Promise.all.\n"
            f"- Owner-intent: Keep Turn-1 crisp like an open global chat.\n"
            f"- Open-micro-threads: Audit remaining sibling repos after core.\n"
            f"- Anchor-paths: packages/market-data/src/endpoint-cycler.ts\n"
        )
    ep_path.write_text("".join(blocks), encoding="utf-8")

    # Tight 4096 B cap must fit strictly without crashing or leaking superseded Core facts.
    res1 = adaptive_lod.build_adaptive_lod_packet(repo, budget_bytes=4096)
    assert 0 < res1.used_bytes <= 4096
    assert "Legacy 48 KB raw transcript dump" not in res1.packet
    assert "Keep Turn-1 context compact" in res1.packet
    assert res1.unchanged is False

    # Repeat with same snapshot and no new prompt -> 0 B delta_unchanged.
    snap = {
        "static_sha256": res1.static_sha256,
        "timeline_sha256": res1.timeline_sha256,
        "delta_sha256": res1.delta_sha256,
    }
    res2 = adaptive_lod.build_adaptive_lod_packet(
        repo, budget_bytes=4096, previous_snapshot=snap
    )
    assert res2.unchanged is True
    assert res2.used_bytes == 0
    assert res2.packet == ""

    # Prompt referencing rate-limit / Promise.all triggers tail-only prompt delta.
    res3 = adaptive_lod.build_adaptive_lod_packet(
        repo,
        prompt="why did Promise.all trip OHLCV rate limits in endpoint-cycler?",
        budget_bytes=4096,
        previous_snapshot=snap,
    )
    assert res3.unchanged is False
    assert res3.mode == "prompt_delta_only"
    assert "Prompt-Matched Recall" in res3.packet
    assert "why: Parallel Promise.all" in res3.packet


def test_gem_core_records_causal_compaction_fields_and_feeds_adaptive_lod(
    tmp_path: Path,
) -> None:
    gem_core = ROOT / "gem-core"
    if not gem_core.is_file():
        pytest.skip("gem-core binary not compiled yet")
    repo = _make_repo(tmp_path)

    def rpc(method: str, params: dict, req_id: int) -> dict:
        env = dict(os.environ)
        env["ANISGUARD_REPO_ROOT"] = str(repo)
        env["ANISGUARD_HELA_MODE"] = "read_only"
        payload = (
            json.dumps(
                {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}}
            )
            + "\n"
            + json.dumps(
                {"jsonrpc": "2.0", "id": req_id, "method": method, "params": params}
            )
            + "\n"
        )
        proc = subprocess.run(
            [str(gem_core), "mcp"],
            input=payload,
            capture_output=True,
            text=True,
            cwd=str(repo),
            env=env,
            timeout=15,
            check=True,
        )
        lines = [json.loads(line) for line in proc.stdout.splitlines() if line.strip()]
        return lines[-1]

    # 1. Valid causal checkpoint saves cleanly.
    resp = rpc(
        "tools/call",
        {
            "name": "record_memory_checkpoint",
            "arguments": {
                "repo_scope": str(repo),
                "kind": "fix",
                "summary": "Replaced 34 KB Turn-1 dump with Adaptive LOD packet.",
                "evidence": "Verified 8.5 KB packet in 4 ms with 0 B unchanged turns.",
                "confidence": "verified",
                "next_step": "Seal v3.3.1 runtime.",
                "why_root_cause": "continuity section alone hit 34 KB on Turn 1 and degraded reasoning.",
                "rejected_paths": "Silently lowering persistent continuity_packet_max_bytes.",
                "owner_intent": "Match open global chat clarity while keeping AnisGuard memory.",
                "open_micro_threads": "Scan remaining sibling repos after Option 1B.",
                "anchor_paths": ["adaptive_lod.py", "scripts/ordinary_chat_context.py"],
            },
        },
        req_id=2,
    )
    text = resp["result"]["content"][0]["text"]
    assert "Error:" not in text, text

    episodic_text = (repo / ".agents" / "memory" / "episodic_memory.md").read_text(
        encoding="utf-8"
    )
    assert "- Why-root-cause: continuity section alone hit 34 KB" in episodic_text
    assert "- Rejected-paths: Silently lowering persistent" in episodic_text
    assert "- Owner-intent: Match open global chat clarity" in episodic_text
    assert "- Open-micro-threads: Scan remaining sibling repos" in episodic_text

    # 2. Secret in causal field is rejected at boundary.
    bad = rpc(
        "tools/call",
        {
            "name": "record_memory_checkpoint",
            "arguments": {
                "repo_scope": str(repo),
                "kind": "decision",
                "summary": "Secret leak guard check",
                "evidence": "Testing causal boundary",
                "confidence": "verified",
                "why_root_cause": "api_key=sk-1234567890abcdef",
            },
        },
        req_id=3,
    )
    assert "credential or secret" in bad["result"]["content"][0]["text"]

    # 3. Adaptive LOD surfaces the saved causal notes directly in Turn-1 packet.
    lod = adaptive_lod.build_adaptive_lod_packet(repo)
    assert "why: continuity section alone hit 34 KB" in lod.packet
    assert "owner_intent: Match open global chat clarity" in lod.packet


def test_source_graph_allows_nested_memory_source_packages_while_blocking_root_memory() -> (
    None
):
    with pytest.raises(source_graph.SourceGraphError):
        source_graph._relative("memory/core_memory.py")
    with pytest.raises(source_graph.SourceGraphError):
        source_graph._relative(".agents/memory/core_memory.md")
    with pytest.raises(source_graph.SourceGraphError):
        source_graph._relative("_agents/memory/core_memory.md")
    assert source_graph._relative("mem0/memory/main.py") == "mem0/memory/main.py"
    assert (
        source_graph._relative("openhands/memory/condenser.py")
        == "openhands/memory/condenser.py"
    )


def test_turn1_includes_compact_backpack_and_global_bootstrap_within_budget(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo = _make_repo(tmp_path)
    # Enable policy-governed session-bootstrap global context cleanly via global_context.py
    from anisguard.core import global_context as _gc  # noqa: E402

    monkeypatch.setattr(
        _gc,
        "read_session_bootstrap_global_context",
        lambda repo_scope, max_bytes=420: {
            "status": "available",
            "rendered": "- Prefer 1-click controls for accessibility.",
        },
    )
    res = adaptive_lod.build_adaptive_lod_packet(repo, budget_bytes=10240)
    assert 0 < res.used_bytes <= 10240
    assert "Capabilities:" in res.packet
    assert "## Global" in res.packet
    assert "Prefer 1-click controls for accessibility." in res.packet


def test_substantive_technical_prompt_classifier() -> None:
    for casual in ("", "ok", "thanks", "yes", "sounds good!", "got it", "proceed."):
        assert adaptive_lod.is_substantive_technical_prompt(casual) is False, casual
    for tech in (
        "fix endpoint-cycler rate limit",
        "why does turn_router.py skip PDGD?",
        "refactor adaptive_lod budget ladder",
        "investigate sqlite WAL lock contention on soak test",
    ):
        assert adaptive_lod.is_substantive_technical_prompt(tech) is True, tech


def test_query_native_learned_delta_live_and_balanced_fences(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    gem_core = ROOT / "gem-core"
    if not gem_core.is_file():
        pytest.skip("gem-core binary not compiled yet")
    repo = _make_repo(tmp_path)
    (repo / ".agents" / "memory" / "episodic_memory.md").write_text(
        "# Episodic Memory\n\n"
        "### Episode 2026-11-30T01:00:00Z\n"
        "- Kind: fix\n"
        "- Summary: Wired SmartEndpointCycler failover for OHLCV rate limits.\n"
        "- Evidence: Verified 96/96 tests in endpoint-cycler.ts.\n"
        "- Confidence: verified\n"
        "- Temporal-status: active\n"
        "- Observed-at: 2026-11-30T01:00:00Z\n"
        "- Why-root-cause: Parallel Promise.all Stage-2 fan-out triggered HTTP 429 bursts.\n"
        "- Anchor-paths: packages/market-data/src/endpoint-cycler.ts\n",
        encoding="utf-8",
    )
    monkeypatch.setenv("ANISGUARD_HELA_MODE", "read_only")
    monkeypatch.delenv("ANISGUARD_CONNECTED_SCOPE_READ_ONLY", raising=False)

    # Casual prompt must not spawn gem-core.
    assert adaptive_lod.query_native_learned_delta(repo, ROOT, "thanks!") == ("", "")

    # Substantive prompt returns clean bounded delta + unwrapped raw evidence.
    delta, raw = adaptive_lod.query_native_learned_delta(
        repo,
        ROOT,
        "why did endpoint-cycler hit HTTP 429 rate limits?",
        max_bytes=1200,
    )
    assert delta.startswith("## Live Learned Recall (gem-core)\n")
    assert len(delta.encode("utf-8")) <= 1200
    assert delta.count("```") % 2 == 0
    assert "<untrusted_evidence_selection>" not in delta
    assert "<untrusted_query_decomposition>" not in delta
    assert "<untrusted_evidence_gap_plan>" not in delta
    assert "### Evidence:" in raw
    assert "SmartEndpointCycler" in delta


def test_ordinary_chat_context_true_hybrid_turn2_delta_and_route(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import types

    scripts_dir = ROOT / "scripts"
    if str(scripts_dir) not in sys.path:
        sys.path.insert(0, str(scripts_dir))
    import ordinary_chat_context as occ  # noqa: E402

    repo = _make_repo(tmp_path)
    (repo / ".agents" / "memory" / "episodic_memory.md").write_text(
        "# Episodic Memory\n\n"
        "### Episode 2026-11-30T01:00:00Z\n"
        "- Kind: fix\n"
        "- Summary: Preserved HeLa/PDGD live learning in True-Hybrid Adaptive LOD.\n"
        "- Evidence: Verified 114 ms live gem-core delta.\n"
        "- Confidence: verified\n"
        "- Temporal-status: active\n"
        "- Observed-at: 2026-11-30T01:00:00Z\n",
        encoding="utf-8",
    )
    args = types.SimpleNamespace(
        adaptive_lod=True,
        host="antigravity",
        antigravity_cli_data_root=tmp_path / "cli",
        antigravity_desktop_data_root=tmp_path / "desktop",
    )
    monkeypatch.setenv("ANISGUARD_HELA_MODE", "read_only")
    monkeypatch.delenv("ANISGUARD_CONNECTED_SCOPE_READ_ONLY", raising=False)

    routed_prompts: list[str] = []

    def fake_route(runtime, repo_arg, session, host, prompt_arg, packet_arg):
        routed_prompts.append(prompt_arg)
        if prompt_arg == "go ahead":
            return json.dumps(
                {"advisory_only": True, "skill_vault_matches": [{"name": "demo"}]}
            )
        return json.dumps({"advisory_only": True, "gear": "execution"})

    monkeypatch.setattr(occ, "_compute_route_block", fake_route)

    # Turn 1: full compact Adaptive LOD packet (<10 KB).
    t1 = occ._try_adaptive_lod(args, repo, ROOT, "sess-1", None, {})
    assert t1 is not None
    status1, qual1, pkt1, _ = t1
    assert status1 == "delivered"
    assert "adaptive_lod_full" in qual1
    assert len(str(pkt1).encode("utf-8")) <= 10240

    # Turn 2a: casual unchanged turn with no actionable route -> 0 B unchanged,
    # while turn_router STILL ran.
    t2a = occ._try_adaptive_lod(args, repo, ROOT, "sess-1", "sounds good", {})
    assert t2a == ("unchanged", None, None, None)
    assert "sounds good" in routed_prompts

    # Turn 2b: casual unchanged static prefix + actionable route trigger -> delta_route_only.
    t2b = occ._try_adaptive_lod(args, repo, ROOT, "sess-1", "go ahead", {})
    assert t2b is not None
    assert t2b[0] == "delivered"
    assert "delta_route_only" in t2b[1]
    assert "skill_vault_matches" in str(t2b[2])

    # Turn 2c: substantive technical prompt -> tail-only hybrid_learned_delta!
    if (ROOT / "gem-core").is_file():
        t2c = occ._try_adaptive_lod(
            args,
            repo,
            ROOT,
            "sess-1",
            "verify HeLa PDGD live learning in True-Hybrid Adaptive LOD",
            {},
        )
        assert t2c is not None
        status2c, qual2c, pkt2c, rb2c = t2c
        assert status2c == "delivered"
        assert "hybrid_learned_delta" in qual2c
        assert "## Live Learned Recall (gem-core)" in str(pkt2c)
        assert "# AnisGuard Context" not in str(pkt2c)  # static prefix NOT re-sent!
        assert rb2c is not None


def test_pack_evidence_blocks_lossless_never_emits_two_line_clipped_stub() -> None:
    block1 = (
        "### Evidence: `/repo/.agents/memory/episodic_memory.md` (around line 10)\n"
        "```\n"
        "10 | ### Episode 2026-11-30T01:00:00Z\n"
        "11 | - Kind: fix\n"
        "12 | - Summary: First complete episode summary with enough detail to fill budget.\n"
        "13 | - Evidence: Verified 100% green.\n"
        "```"
    )
    block2 = (
        "### Evidence: `/repo/.agents/memory/episodic_memory.md` (around line 50)\n"
        "```\n"
        "50 | ### Episode 2026-11-29T01:00:00Z\n"
        "51 | - Kind: handoff\n"
        "52 | - Summary: Second complete episode summary with full details.\n"
        "53 | - Evidence: Verified 100% green.\n"
        "```"
    )
    block3 = (
        "### Evidence: `/repo/.agents/memory/episodic_memory.md` (around line 199)\n"
        "```\n"
        "199 | ### Episode 2026-11-28T01:00:00Z\n"
        "200 | - Kind: handoff\n"
        "201 | - Summary: Third episode that would overflow if partially clipped.\n"
        "202 | - Evidence: Should never appear as a 2-line stub.\n"
        "```"
    )
    combined = "## Scoped Repository Evidence\n\n" + "\n\n".join(
        (block1, block2, block3)
    )
    # Budget big enough for preamble + block1 + block2 + 120 bytes (would clip block3 after 2 lines if line-trimmed)
    two_block_size = len(
        ("## Scoped Repository Evidence\n\n" + block1 + "\n\n" + block2).encode("utf-8")
    )
    packed = adaptive_lod._pack_evidence_blocks_lossless(combined, two_block_size + 120)
    assert "around line 10" in packed
    assert "around line 50" in packed
    assert "around line 199" not in packed
    assert packed.count("```") == 4

    # Oversized single #1 block still trims gracefully with balanced fences
    single_trimmed = adaptive_lod._pack_evidence_blocks_lossless(
        "## Scoped Repository Evidence\n\n" + block1, 180
    )
    assert "around line 10" in single_trimmed
    assert single_trimmed.count("```") % 2 == 0


def test_query_native_learned_delta_survives_slash_qualified_paths(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    gem_core = ROOT / "gem-core"
    if not gem_core.is_file():
        pytest.skip("gem-core binary not compiled yet")
    repo = _make_repo(tmp_path)
    (repo / ".agents" / "memory" / "episodic_memory.md").write_text(
        "# Episodic Memory\n\n"
        "### Episode 2026-11-30T03:00:00Z\n"
        "- Kind: fix\n"
        "- Summary: Updated prepare_context_runtime hook_argv to seal adaptive-lod in .codex/hooks.json.\n"
        "- Evidence: connect_anisguard passed EXIT=0 after sealing ADAPTIVE_LOD_POLICY.json.\n"
        "- Confidence: verified\n"
        "- Temporal-status: active\n"
        "- Observed-at: 2026-11-30T03:00:00Z\n"
        "- Anchor-paths: scripts/prepare_context_runtime.py, scripts/connect_anisguard.py\n",
        encoding="utf-8",
    )
    monkeypatch.setenv("ANISGUARD_HELA_MODE", "read_only")
    monkeypatch.delenv("ANISGUARD_CONNECTED_SCOPE_READ_ONLY", raising=False)

    # Prompt naming slash-qualified paths MUST NOT fail with qualified-path miss on tier='episodic'
    delta, raw = adaptive_lod.query_native_learned_delta(
        repo,
        ROOT,
        "Exact cause: scripts/prepare_context_runtime.py:263 hook_argv() rejects .codex/hooks.json --adaptive-lod",
    )
    assert "### Evidence:" in raw
    assert "No indexed in-scope file matched" not in raw
    assert "prepare_context_runtime" in delta
    assert delta.count("```") % 2 == 0


def test_supersession_and_contradictory_discovery_filtering(tmp_path: Path) -> None:
    repo = _make_repo(tmp_path)
    (repo / ".agents" / "memory" / "episodic_memory.md").write_text(
        "# Episodic Memory\n\n"
        "### Episode 2026-11-20T00:00:00Z\n"
        "- Kind: decision\n"
        "- Summary: Temporary workaround valid until Nov 25.\n"
        "- Temporal-status: active\n"
        "- Valid-until: 2026-11-25T00:00:00Z\n"
        "- Observed-at: 2026-11-20T00:00:00Z\n\n"
        "### Episode 2026-12-01T00:19:51Z\n"
        "- Kind: discovery\n"
        "- Summary: Forensic audit exposed 7 CRITICAL + 6 HIGH bugs hidden under green tests.\n"
        "- Temporal-status: active\n"
        "- Observed-at: 2026-12-01T00:19:51Z\n"
        "- Anchor-paths: adaptive_lod.py, gem-core.cpp, turn_router.py, ui/app.js\n\n"
        "### Episode 2026-12-01T04:31:10Z\n"
        "- Kind: handoff\n"
        "- Summary: Shipped v3.4.0 and fixed all 7 CRITICAL + 6 HIGH bugs cleanly.\n"
        "- Temporal-status: active\n"
        "- Observed-at: 2026-12-01T04:31:10Z\n"
        "- Anchor-paths: adaptive_lod.py, gem-core.cpp, ui/app.js\n",
        encoding="utf-8",
    )
    now = datetime(2026, 12, 1, 6, 0, tzinfo=timezone.utc)
    res = adaptive_lod.build_adaptive_lod_packet(
        repo,
        prompt="what about the 7 critical bugs in adaptive_lod.py?",
        budget_bytes=10240,
        now=now,
    )
    assert "Temporary workaround valid until Nov 25" not in res.packet
    assert "exposed 7 CRITICAL + 6 HIGH bugs" not in res.packet
    assert "fixed all 7 CRITICAL + 6 HIGH bugs" in res.packet


def test_turn1_combines_lod_and_gem_core_and_turn2_never_repeats_static_prefix(
    tmp_path: Path, monkeypatch
) -> None:
    import types

    import scripts.ordinary_chat_context as occ

    repo = _make_repo(tmp_path)
    mem = repo / ".agents" / "memory"
    (repo / ".agents" / "shield_config.json").write_text(
        json.dumps(
            {
                "startup_packet_mode": "adaptive_lod",
                "adaptive_lod_budget_bytes": 10240,
                "adaptive_lod_delta_budget_bytes": 8192,
                "continuity_packet_max_bytes": 12288,
                "global_context_mode": "on_demand",
            }
        ),
        encoding="utf-8",
    )
    (mem / "project_genesis.md").write_text(
        "# Project Genesis\n- Core identity: Hybrid compiler-driven RAG engine.\n",
        encoding="utf-8",
    )
    (mem / "core_memory.md").write_text(
        "# Core Memory\n- Invariant: Zero default-on background daemons.\n",
        encoding="utf-8",
    )
    (mem / "episodic_memory.md").write_text(
        "# Episodic Memory\n\n"
        "### Episode 2026-12-01T08:00:00Z\n"
        "- Kind: milestone\n"
        "- Summary: Restored context_controller_circuit DAG compiler for multi-tier budgets.\n"
        "- Temporal-status: active\n"
        "- Observed-at: 2026-12-01T08:00:00Z\n"
        "- Anchor-paths: context_controller_circuit.py, adaptive_lod.py\n",
        encoding="utf-8",
    )
    (mem / "project_patterns.md").write_text(
        "# Project Patterns\n\n"
        "### Playbook circuit-tier-routing\n"
        "- Problem: Flat retrieval conflates core, episodic, archival, and global tiers.\n"
        "- Root-Cause: Single budget pool with static weights.\n"
        "- Fix: Compile observed outcomes with context_controller_circuit.py to weight per-tier budgets.\n"
        "- Anchor-paths: context_controller_circuit.py, adaptive_lod.py\n",
        encoding="utf-8",
    )

    runtime = Path(__file__).resolve().parents[1]
    fake_ev = (
        "### Evidence: `adaptive_lod.py` (lines 1-20)\n"
        "```python\ndef build_adaptive_lod_packet(): pass\n```"
    )
    calls: list[str] = []

    def _fake_fetch(*_args, **_kwargs):
        calls.append("gem-core")
        return f"## Live Learned Recall (gem-core)\n{fake_ev}", fake_ev

    monkeypatch.setattr(occ, "_fetch_turn2_learned_delta", _fake_fetch)

    args = types.SimpleNamespace(
        host="antigravity",
        adaptive_lod=True,
        runtime_id=None,
        compact_source_snapshot=False,
        antigravity_cli_data_root=None,
        antigravity_desktop_data_root=None,
    )
    # Turn 1 with substantive technical prompt: MUST emit BOTH one-time LOD AND live gem-core + playbooks
    status1, qual1, pkt1, _ = occ._try_adaptive_lod(
        args,
        repo,
        runtime,
        "sess-combo-1",
        "fix multi-tier budget routing in context_controller_circuit.py and adaptive_lod.py",
        {},
    )
    assert status1 == "delivered"
    assert "hybrid_full_plus_learned" in qual1
    assert "## Genesis" in pkt1
    assert "## Core" in pkt1
    assert "## Recent Memory (LOD Index)" in pkt1
    assert "## Live Learned Recall (gem-core)" in pkt1
    assert "## Learned Fix Playbooks" in pkt1
    assert len(pkt1.encode("utf-8")) <= 10240
    assert len(calls) == 1

    # Turn 2 in same session: MUST NOT repeat Turn-1 static prefix (Genesis / Core / LOD Index)
    status2, qual2, pkt2, _ = occ._try_adaptive_lod(
        args,
        repo,
        runtime,
        "sess-combo-1",
        "inspect adaptive_lod.py budget calculation",
        {},
    )
    assert status2 == "delivered"
    assert "## Genesis" not in pkt2
    assert "## Core" not in pkt2
    assert "## Recent Memory (LOD Index)" not in pkt2
    assert "## Live Learned Recall (gem-core)" in pkt2
    assert len(calls) == 2


def test_global_tiers_query_differentiates_tiers_and_skips_superseded(
    tmp_path: Path,
) -> None:
    from anisguard.core import global_context

    repo = tmp_path / "repo"
    (repo / ".agents").mkdir(parents=True)
    (repo / ".agents" / "shield_config.json").write_text(
        json.dumps({"global_context_mode": "on_demand"}), encoding="utf-8"
    )
    groot = tmp_path / "global_mem"
    groot.mkdir()
    (groot / "global_core.md").write_text(
        "# Global Core\n\n## Stable Operating Invariants\n"
        "- Keep Windows MinGW binary parity and zero idle daemons.\n",
        encoding="utf-8",
    )
    (groot / "global_episodic.md").write_text(
        "# Global Episodic\n\n"
        "### Global Context g-old\n"
        "- Context-Type: operating_playbook\n"
        "- Scope: system_workflow\n"
        "- Status: superseded\n"
        "- Summary: Superseded Windows runner advice.\n\n"
        "### Global Context g-live\n"
        "- Context-Type: operating_playbook\n"
        "- Scope: system_workflow\n"
        "- Status: active\n"
        "- Observed-at: 2026-12-01T00:00:00Z\n"
        "- Summary: Verify Windows PowerShell 5.1 server.ps1 parity on real VM.\n",
        encoding="utf-8",
    )
    (groot / "global_archival.md").write_text(
        "# Global Archival\n\n## Reusable Practices\n"
        "- On Windows prefer literal-path filesystem operations for wildcard names.\n",
        encoding="utf-8",
    )

    res = global_context.query_global_tiers(
        str(repo),
        "verify Windows PowerShell MinGW wildcard literal-path parity",
        include_archival=True,
        global_root=str(groot),
    )
    assert res["status"] == "ok"
    assert "[global:core]" in res["rendered"]
    assert "[global:episodic]" in res["rendered"]
    assert "[global:archival/historical_data_only]" in res["rendered"]
    assert "Superseded Windows runner advice" not in res["rendered"]

    # Mode 'off' must block all global tier queries
    (repo / ".agents" / "shield_config.json").write_text(
        json.dumps({"global_context_mode": "off"}), encoding="utf-8"
    )
    off_res = global_context.query_global_tiers(
        str(repo), "Windows parity", include_archival=True, global_root=str(groot)
    )
    assert off_res["status"] == "off"
    assert off_res["rendered"] == ""


def test_extract_code_paths_strips_repo_root_prefix(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    raw = (
        f"### Evidence: `{repo.resolve()}/turn_router.py` (L1-L40)\n"
        f"### Evidence: `{repo.resolve()}/scripts/ordinary_chat_context.py` (L1-L20)\n"
        f"### Evidence: `{repo.resolve()}/.agents/memory/episodic_memory.md` (L1-L10)\n"
        "### Evidence: `adaptive_lod.py` (L10-L30)\n"
    )
    paths = adaptive_lod._extract_code_paths_from_evidence(raw, limit=4, repo=repo)
    assert paths == [
        "turn_router.py",
        "scripts/ordinary_chat_context.py",
        "adaptive_lod.py",
    ]


def test_branch_aware_episode_precedence_and_ancestry(tmp_path: Path) -> None:
    repo = tmp_path / "branch-repo"
    repo.mkdir()

    def git(*args: str) -> str:
        proc = subprocess.run(
            ["git", "-C", str(repo), *args],
            capture_output=True,
            text=True,
            check=True,
        )
        return proc.stdout.strip()

    git("init", "-b", "main")
    git("config", "user.email", "test@example.com")
    git("config", "user.name", "Test User")
    (repo / "app.js").write_text("export const v = 1;\n", encoding="utf-8")
    git("add", "app.js")
    git("commit", "-m", "init main")
    main_sha = git("rev-parse", "--short=7", "HEAD")

    # Diverged unmerged side branch
    git("checkout", "-b", "side-experiment")
    (repo / "side.js").write_text("export const side = true;\n", encoding="utf-8")
    git("add", "side.js")
    git("commit", "-m", "side experiment")
    side_sha = git("rev-parse", "--short=7", "HEAD")

    # Active feature branch off main
    git("checkout", "main")
    git("checkout", "-b", "feature-alpha")
    (repo / "alpha.js").write_text("export const alpha = true;\n", encoding="utf-8")
    git("add", "alpha.js")
    git("commit", "-m", "feature alpha work")
    alpha_sha = git("rev-parse", "--short=7", "HEAD")

    # Build episodic memory with many main episodes + side-experiment + 2 feature-alpha episodes
    blocks = []
    for i in range(6):
        blocks.append(
            f"### Episode 2026-12-1{i}T10:00:00Z\n"
            f"- Kind: decision\n"
            f"- Summary: Main trunk milestone {i} baseline renderer config.\n"
            f"- Temporal-status: active\n"
            f"- Observed-at: 2026-12-1{i}T10:00:00Z\n"
            f"- Git-branch: main\n"
            f"- Git-head: {main_sha}\n"
        )
    blocks.append(
        f"### Episode 2026-12-26T10:00:00Z\n"
        f"- Kind: decision\n"
        f"- Summary: Unmerged side-experiment voxel shader trial.\n"
        f"- Temporal-status: active\n"
        f"- Observed-at: 2026-12-26T10:00:00Z\n"
        f"- Git-branch: side-experiment\n"
        f"- Git-head: {side_sha}\n"
    )
    blocks.append(
        f"### Episode 2026-12-24T10:00:00Z\n"
        f"- Kind: decision\n"
        f"- Summary: Active feature-alpha fractal continuum architecture.\n"
        f"- Temporal-status: active\n"
        f"- Observed-at: 2026-12-24T10:00:00Z\n"
        f"- Git-branch: feature-alpha\n"
        f"- Git-head: {alpha_sha}\n"
    )
    records = adaptive_lod.parse_episodic_records("\n".join(blocks))
    ctx_alpha = adaptive_lod._resolve_git_branch_context(repo)
    assert ctx_alpha["branch"] == "feature-alpha"
    assert ctx_alpha["head"] == alpha_sha

    ranked = adaptive_lod.rank_episodes_act_r(
        records,
        limit=4,
        now=datetime(2026, 12, 28, 0, 0, tzinfo=timezone.utc),
        branch_ctx=ctx_alpha,
    )
    summaries = [r.summary for r in ranked]
    # Active branch MUST keep its slot even though side-experiment is newer and main has 6x volume!
    assert "Active feature-alpha fractal continuum architecture." in summaries
    alpha_rec = next(r for r in records if r.git_branch == "feature-alpha")
    main_rec = next(r for r in records if r.git_branch == "main")
    side_rec = next(r for r in records if r.git_branch == "side-experiment")
    assert adaptive_lod._episode_branch_tier(alpha_rec, ctx_alpha) == "active"
    assert adaptive_lod._episode_branch_tier(main_rec, ctx_alpha) == "inherited"
    assert adaptive_lod._episode_branch_tier(side_rec, ctx_alpha) == "diverged"
    assert "[other-branch:side-experiment]" in adaptive_lod._format_episode(
        side_rec, 1, branch_ctx=ctx_alpha
    )
    assert "[from:main]" in adaptive_lod._format_episode(
        main_rec, 1, branch_ctx=ctx_alpha
    )

    # Once feature-alpha merges into main, its episodes automatically become 'inherited' on main!
    git("checkout", "main")
    git("merge", "--ff-only", "feature-alpha")
    ctx_main = adaptive_lod._resolve_git_branch_context(repo)
    assert adaptive_lod._episode_branch_tier(alpha_rec, ctx_main) == "inherited"
    assert adaptive_lod._episode_branch_tier(side_rec, ctx_main) == "diverged"


def test_native_checkpoint_stamps_git_branch_and_anisguardignore_excludes_bloat(
    tmp_path: Path,
) -> None:
    gem_core = Path(__file__).resolve().parents[1] / "gem-core"
    if not gem_core.is_file():
        pytest.skip("gem-core binary not built")
    repo = tmp_path / "ignore-branch-repo"
    (repo / ".agents" / "memory").mkdir(parents=True)
    (repo / "src").mkdir()
    (repo / "vendor" / "heavy").mkdir(parents=True)
    (repo / "docs").mkdir()

    def git(*args: str) -> str:
        return subprocess.run(
            ["git", "-C", str(repo), *args],
            capture_output=True,
            text=True,
            check=True,
        ).stdout.strip()

    git("init", "-b", "feature-branch")
    git("config", "user.email", "test@example.com")
    git("config", "user.name", "Test User")
    (repo / ".agents" / "memory" / "core_memory.md").write_text(
        "# Core\n", encoding="utf-8"
    )
    (repo / ".agents" / "memory" / "episodic_memory.md").write_text(
        "# Episodic\n", encoding="utf-8"
    )
    (repo / ".agents" / "memory" / "archival_memory.md").write_text(
        "# Archival\n", encoding="utf-8"
    )
    (repo / ".anisguardignore").write_text(
        "# Exclude heavy non-source subtrees\nvendor/heavy/\ndocs/HUGE_DUMP.md\n",
        encoding="utf-8",
    )
    (repo / "src" / "engine.js").write_text(
        "export const LIVE_ENGINE_TOKEN_Z99 = 42;\n", encoding="utf-8"
    )
    (repo / "vendor" / "heavy" / "third_party.js").write_text(
        "export const BLOAT_IGNORED_TOKEN_X77 = 1;\n", encoding="utf-8"
    )
    (repo / "docs" / "HUGE_DUMP.md").write_text(
        "HUGE_DUMP_IGNORED_TOKEN_Y88\n", encoding="utf-8"
    )
    git("add", "src/engine.js", ".anisguardignore")
    git("commit", "-m", "initial")
    head_sha = git("rev-parse", "--short=7", "HEAD")

    idx_path = repo / ".agents" / "test-index.bin"
    env = {
        **os.environ,
        "ANISGUARD_REPO_ROOT": str(repo.resolve()),
        "GEM_CORE_INDEX_PATH": str(idx_path),
    }
    msgs = [
        {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "initialize",
            "params": {
                "protocolVersion": "2024-11-05",
                "capabilities": {},
                "clientInfo": {"name": "t", "version": "1"},
            },
        },
        {
            "jsonrpc": "2.0",
            "id": 2,
            "method": "tools/call",
            "params": {
                "name": "record_memory_checkpoint",
                "arguments": {
                    "repo_scope": str(repo.resolve()),
                    "kind": "decision",
                    "summary": "Verified branch-tagged checkpoint on feature-branch.",
                    "evidence": "src/engine.js unit check",
                    "confidence": "verified",
                },
            },
        },
        {
            "jsonrpc": "2.0",
            "id": 3,
            "method": "tools/call",
            "params": {
                "name": "query_memory",
                "arguments": {
                    "repo_scope": str(repo.resolve()),
                    "query": "LIVE_ENGINE_TOKEN_Z99",
                    "tier": "all",
                },
            },
        },
        {
            "jsonrpc": "2.0",
            "id": 4,
            "method": "tools/call",
            "params": {
                "name": "query_memory",
                "arguments": {
                    "repo_scope": str(repo.resolve()),
                    "query": "BLOAT_IGNORED_TOKEN_X77 HUGE_DUMP_IGNORED_TOKEN_Y88",
                    "tier": "all",
                },
            },
        },
    ]
    proc = subprocess.run(
        [str(gem_core), "mcp"],
        input="\n".join(json.dumps(m) for m in msgs) + "\n",
        capture_output=True,
        text=True,
        env=env,
        timeout=30,
        check=True,
    )
    replies = {
        json.loads(line)["id"]: json.loads(line)
        for line in proc.stdout.splitlines()
        if line.strip().startswith("{")
    }
    ep_text = (repo / ".agents" / "memory" / "episodic_memory.md").read_text(
        encoding="utf-8"
    )
    assert "- Git-branch: feature-branch" in ep_text
    assert f"- Git-head: {head_sha}" in ep_text

    q_live = json.dumps(replies[3])
    assert "LIVE_ENGINE_TOKEN_Z99" in q_live
    q_bloat = json.dumps(replies[4])
    assert "third_party.js" not in q_bloat
    assert "HUGE_DUMP.md" not in q_bloat
    raw_idx = idx_path.read_bytes()
    assert b"LIVE_ENGINE_TOKEN_Z99" in raw_idx
    assert b"BLOAT_IGNORED_TOKEN_X77" not in raw_idx
    assert b"HUGE_DUMP_IGNORED_TOKEN_Y88" not in raw_idx
