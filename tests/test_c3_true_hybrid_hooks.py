"""Focused verification tests for [C3] True Hybrid Hook Pipeline and [H3] Adaptive LOD reliability."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
SCRIPTS_DIR = ROOT / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import ordinary_chat_context as occ  # noqa: E402

from anisguard.core import (  # noqa: E402
    adaptive_lod,
    turn_router,
)


def _make_hybrid_repo(
    tmp_path: Path,
    *,
    config: dict | None = None,
    with_source_files: bool = False,
) -> Path:
    repo = tmp_path / "hybrid-repo"
    mem = repo / ".agents" / "memory"
    mem.mkdir(parents=True)
    (mem / "project_genesis.md").write_text(
        "# Project Genesis\n\n- Local-first repository workstation.\n",
        encoding="utf-8",
    )
    (mem / "core_memory.md").write_text(
        "# Core Memory\n\n- Loopback only.\n- Preserve unknown JSON keys.\n",
        encoding="utf-8",
    )
    (mem / "episodic_memory.md").write_text(
        "# Episodic Memory\n\n"
        "### Episode 2026-11-30T10:00:00Z\n"
        "- Kind: handoff\n"
        "- Summary: Wired initial hybrid hook pipeline and alpha_router budget checks.\n"
        "- Evidence: Verified 10/10 smoke tests.\n"
        "- Confidence: verified\n"
        "- Temporal-status: active\n"
        "- Observed-at: 2026-11-30T10:00:00Z\n"
        "- Why-root-cause: Turn 2 previously bypassed tier=all source retrieval.\n"
        "- Anchor-paths: alpha_router.py, beta_budget.py\n",
        encoding="utf-8",
    )
    (mem / "archival_memory.md").write_text("# Archival Memory\n", encoding="utf-8")
    if config is not None:
        (repo / ".agents" / "shield_config.json").write_text(
            json.dumps(config), encoding="utf-8"
        )
    if with_source_files:
        (repo / "alpha_router.py").write_text(
            "def route_alpha_budget(packet_bytes: int, limit_bytes: int) -> bool:\n"
            "    # Validate alpha_router packet cap against configured ceiling.\n"
            "    return packet_bytes <= limit_bytes\n",
            encoding="utf-8",
        )
        (repo / "beta_budget.py").write_text(
            "def enforce_beta_budget_cap(used_bytes: int, cap_bytes: int) -> int:\n"
            "    # Clamp beta_budget packet size strictly under configured total cap.\n"
            "    return min(used_bytes, cap_bytes)\n",
            encoding="utf-8",
        )
        (repo / "gamma_config.py").write_text(
            "def load_gamma_settings(raw: dict) -> dict:\n    return dict(raw)\n",
            encoding="utf-8",
        )
    return repo


# ---------------------------------------------------------------------------
# [C3 #1] Config precedence, single load per turn, canonical byte caps
# ---------------------------------------------------------------------------


def test_c3_standard_mode_in_shield_config_beats_cli_flag_and_env_overrides(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo = _make_hybrid_repo(
        tmp_path,
        config={"startup_packet_mode": "standard", "custom_owner_key": "preserve-me"},
    )
    monkeypatch.delenv("ANISGUARD_STARTUP_PACKET_MODE", raising=False)

    # Explicit "standard" in shield_config.json MUST beat cli_flag=True (--adaptive-lod)
    mode, _ = adaptive_lod.resolve_startup_packet_mode(repo, cli_flag=True)
    assert mode == "standard"

    # Hook returns None (falls back to standard controller path)
    args = SimpleNamespace(adaptive_lod=True, host="codex")
    assert occ._try_adaptive_lod(args, repo, ROOT, "s-std", "check", {}) is None

    # ANISGUARD_STARTUP_PACKET_MODE env var overrides for testing
    monkeypatch.setenv("ANISGUARD_STARTUP_PACKET_MODE", "adaptive_lod")
    mode_env, _ = adaptive_lod.resolve_startup_packet_mode(repo, cli_flag=False)
    assert mode_env == "adaptive_lod"

    # When shield_config omits startup_packet_mode, cli_flag=True sets True Hybrid default
    (repo / ".agents" / "shield_config.json").write_text(
        json.dumps({"context_limit_percent": 50}), encoding="utf-8"
    )
    monkeypatch.delenv("ANISGUARD_STARTUP_PACKET_MODE", raising=False)
    mode_cli, budget_cli = adaptive_lod.resolve_startup_packet_mode(repo, cli_flag=True)
    assert mode_cli == "adaptive_lod"
    assert budget_cli == 10_240
    mode_nocli, _ = adaptive_lod.resolve_startup_packet_mode(repo, cli_flag=False)
    assert mode_nocli == "standard"


@pytest.mark.parametrize(
    ("cfg", "expected_cap", "expected_t1", "expected_delta"),
    [
        ({}, 16_384, 10_240, 12_288),
        ({"context_limit_percent": 0}, 4_096, 4_096, 4_096),
        (
            {
                "context_limit_percent": 10,
                "adaptive_lod_budget_bytes": 24_576,
                "adaptive_lod_delta_budget_bytes": 20_480,
            },
            4_096,
            4_096,
            4_096,
        ),
        (
            {"context_limit_percent": 50, "continuity_packet_max_bytes": 2_048},
            2_048,
            2_048,
            2_048,
        ),
        (
            {
                "context_limit_percent": 50,
                "adaptive_lod_budget_bytes": 8_192,
                "adaptive_lod_delta_budget_bytes": 6_144,
            },
            49_152,
            8_192,
            6_144,
        ),
    ],
)
def test_c3_canonical_cap_clamping_matches_workflow_profiles(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    cfg: dict,
    expected_cap: int,
    expected_t1: int,
    expected_delta: int,
) -> None:
    monkeypatch.delenv("ANISGUARD_STARTUP_PACKET_MODE", raising=False)
    repo = _make_hybrid_repo(tmp_path, config=cfg)
    settings = adaptive_lod.resolve_startup_settings(repo, cli_flag=True)
    assert settings["configured_total_cap"] == expected_cap
    assert settings["turn1_budget"] == expected_t1
    assert settings["delta_budget"] == expected_delta


def test_c3_shield_config_read_once_per_turn(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo = _make_hybrid_repo(
        tmp_path,
        config={"startup_packet_mode": "adaptive_lod", "context_limit_percent": 50},
    )
    monkeypatch.delenv("ANISGUARD_STARTUP_PACKET_MODE", raising=False)
    monkeypatch.setenv("ANISGUARD_HOOK_NO_WARM", "1")
    monkeypatch.setenv("ANISGUARD_DISABLE_TURN_ROUTER", "1")
    monkeypatch.setattr(
        adaptive_lod, "query_native_learned_delta", lambda *a, **kw: ("", "")
    )

    cfg_path = repo / ".agents" / "shield_config.json"
    reads = 0
    orig_read = adaptive_lod._read_bounded_bytes

    def counting_read(path: Path, max_bytes: int = adaptive_lod.MAX_READ_FILE_BYTES):
        nonlocal reads
        if path == cfg_path:
            reads += 1
        return orig_read(path, max_bytes)

    monkeypatch.setattr(adaptive_lod, "_read_bounded_bytes", counting_read)

    args = SimpleNamespace(
        adaptive_lod=True,
        host="codex",
        runtime_id=None,
        compact_source_snapshot=False,
    )
    occ._try_adaptive_lod(args, repo, ROOT, "sess-once", "status", {}, turn="t1")
    assert reads == 1

    # Turn 2 also reads shield_config.json at most once even with native delta + warm path
    reads = 0
    occ._try_adaptive_lod(
        args,
        repo,
        ROOT,
        "sess-once",
        "fix alpha_router.py budget",
        {},
        turn="t2",
    )
    assert reads == 1


# ---------------------------------------------------------------------------
# [C3 #2] Strict budget, timeline_delta_only, honest labels, error telemetry
# ---------------------------------------------------------------------------


def test_c3_strict_budget_never_exceeded_even_with_prompt_delta_or_large_genesis(
    tmp_path: Path,
) -> None:
    repo = _make_hybrid_repo(
        tmp_path,
        config={
            "startup_packet_mode": "adaptive_lod",
            "continuity_packet_max_bytes": 2048,
        },
    )
    # Write a huge project_genesis.md (> 4 KB) + matching prompt delta
    (repo / ".agents" / "memory" / "project_genesis.md").write_text(
        "# Genesis\n"
        + "".join(f"- Fact {i}: canonical invariant line {i}.\n" for i in range(120)),
        encoding="utf-8",
    )
    res = adaptive_lod.build_adaptive_lod_packet(
        repo,
        prompt="why did alpha_router fail budget checks?",
        budget_bytes=2048,
    )
    assert res.budget_bytes == 2048
    assert 0 < res.used_bytes <= 2048
    assert len(res.packet.encode("utf-8")) == res.used_bytes

    # Also test default 10,240 budget with large core + prompt delta -> never 12,890 / 10,240 overflow!
    repo2 = _make_hybrid_repo(
        tmp_path / "r2",
        config={"startup_packet_mode": "adaptive_lod", "context_limit_percent": 50},
    )
    (repo2 / ".agents" / "memory" / "core_memory.md").write_text(
        "# Core\n" + "".join(f"- Rule {i}: " + "x" * 280 + "\n" for i in range(30)),
        encoding="utf-8",
    )
    ep_blocks = ["# Episodic Memory\n"]
    for i in range(1, 15):
        ep_blocks.append(
            f"\n### Episode 2026-11-{i:02d}T10:00:00Z\n"
            f"- Kind: fix\n"
            f"- Summary: Milestone {i} alpha_router beta_budget check.\n"
            f"- Observed-at: 2026-11-{i:02d}T10:00:00Z\n"
            f"- Why-root-cause: Detailed explanation number {i} " + ("z" * 180) + "\n"
            "- Anchor-paths: alpha_router.py, beta_budget.py\n"
        )
    (repo2 / ".agents" / "memory" / "episodic_memory.md").write_text(
        "".join(ep_blocks), encoding="utf-8"
    )
    res2 = adaptive_lod.build_adaptive_lod_packet(
        repo2,
        prompt="why did alpha_router beta_budget milestone 1 fail?",
        budget_bytes=10_240,
    )
    assert res2.used_bytes <= 10_240
    assert res2.budget_bytes == 10_240


def test_c3_timeline_delta_only_and_honest_hybrid_labels(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo = _make_hybrid_repo(
        tmp_path,
        config={"startup_packet_mode": "adaptive_lod", "context_limit_percent": 50},
    )
    ep_path = repo / ".agents" / "memory" / "episodic_memory.md"
    ep_path.write_text(
        "# Episodic Memory\n\n"
        "### Episode 2026-11-25T10:00:00Z\n"
        "- Kind: fix\n"
        "- Summary: Legacy alpha_router rate-limit failover episode.\n"
        "- Observed-at: 2026-11-25T10:00:00Z\n"
        "- Why-root-cause: Turn 2 previously bypassed tier=all source retrieval.\n"
        "- Anchor-paths: alpha_router.py, beta_budget.py\n"
        "- Temporal-status: active\n\n"
        "### Episode 2026-11-28T10:00:00Z\n"
        "- Kind: note\n"
        "- Summary: Routine check one.\n"
        "- Observed-at: 2026-11-28T10:00:00Z\n"
        "- Temporal-status: active\n\n"
        "### Episode 2026-11-29T10:00:00Z\n"
        "- Kind: note\n"
        "- Summary: Routine check two.\n"
        "- Observed-at: 2026-11-29T10:00:00Z\n"
        "- Temporal-status: active\n\n"
        "### Episode 2026-11-30T10:00:00Z\n"
        "- Kind: note\n"
        "- Summary: Routine check three.\n"
        "- Observed-at: 2026-11-30T10:00:00Z\n"
        "- Temporal-status: active\n",
        encoding="utf-8",
    )
    # Turn 1
    res1 = adaptive_lod.build_adaptive_lod_packet(repo, budget_bytes=10_240)
    assert res1.mode == "adaptive_lod_full"
    snap1 = {
        "static_sha256": res1.static_sha256,
        "timeline_sha256": res1.timeline_sha256,
        "delta_sha256": res1.delta_sha256,
        "episode_sigs": list(res1.episode_sigs),
    }

    # Append a new checkpoint to episodic_memory.md while genesis & core stay untouched
    ep_path.write_text(
        ep_path.read_text(encoding="utf-8") + "\n### Episode 2026-12-01T12:30:00Z\n"
        "- Kind: fix\n"
        "- Summary: CHECKPOINT_DELTA_20261201 added timeline delta diffing.\n"
        "- Observed-at: 2026-12-01T12:30:00Z\n"
        "- Temporal-status: active\n",
        encoding="utf-8",
    )
    res_tl = adaptive_lod.build_adaptive_lod_packet(
        repo, budget_bytes=10_240, previous_snapshot=snap1
    )
    assert res_tl.mode == "timeline_delta_only"
    assert res_tl.unchanged is False
    assert "CHECKPOINT_DELTA_20261201" in res_tl.packet
    assert "# AnisGuard Context" not in res_tl.packet
    assert "## Genesis" not in res_tl.packet
    assert "## Core" not in res_tl.packet

    # Verify honest mode labels in _try_adaptive_lod across all 4 hybrid cases
    monkeypatch.setenv("ANISGUARD_HOOK_NO_WARM", "1")
    monkeypatch.setenv("ANISGUARD_DISABLE_TURN_ROUTER", "1")
    fake_native_block = (
        "## Live Learned Recall (gem-core)\n"
        "### Evidence: `alpha_router.py` (around line 1)\n```\ndef route_alpha_budget(): pass\n```"
    )
    monkeypatch.setattr(
        adaptive_lod,
        "query_native_learned_delta",
        lambda *a, **kw: (fake_native_block, fake_native_block),
    )

    args = SimpleNamespace(
        adaptive_lod=True,
        host="codex",
        runtime_id=None,
        compact_source_snapshot=False,
    )
    # Turn 1 -> adaptive_lod_full
    t1 = occ._try_adaptive_lod(args, repo, ROOT, "sess-lbl", None, {})
    assert t1 is not None and "adaptive_lod_full" in t1[1]

    # Turn 2: unchanged static+timeline + non-matching prompt + native -> hybrid_learned_delta
    t2 = occ._try_adaptive_lod(
        args, repo, ROOT, "sess-lbl", "inspect gamma_config.py", {}, turn="t2"
    )
    assert t2 is not None and "hybrid_learned_delta" in t2[1]

    # Turn 3: prompt_delta_only + native -> hybrid_prompt_plus_learned
    t3 = occ._try_adaptive_lod(
        args,
        repo,
        ROOT,
        "sess-lbl",
        "why did alpha_router fail Turn 2 source retrieval?",
        {},
        turn="t3",
    )
    assert t3 is not None and "hybrid_prompt_plus_learned" in t3[1]

    # Turn 4: timeline_delta_only + native -> hybrid_timeline_plus_learned
    ep_path.write_text(
        ep_path.read_text(encoding="utf-8") + "\n### Episode 2026-12-01T12:45:00Z\n"
        "- Kind: handoff\n"
        "- Summary: TURN4_TIMELINE_ONLY_MARKER recorded.\n"
        "- Observed-at: 2026-12-01T12:45:00Z\n"
        "- Temporal-status: active\n",
        encoding="utf-8",
    )
    t4 = occ._try_adaptive_lod(
        args, repo, ROOT, "sess-lbl", "inspect beta_budget.py", {}, turn="t4"
    )
    assert t4 is not None and "hybrid_timeline_plus_learned" in t4[1]

    # Turn 5: core_memory changed (adaptive_lod_full) + native -> hybrid_full_plus_learned
    core_path = repo / ".agents" / "memory" / "core_memory.md"
    core_path.write_text(
        core_path.read_text(encoding="utf-8") + "- New core invariant.\n",
        encoding="utf-8",
    )
    t5 = occ._try_adaptive_lod(
        args, repo, ROOT, "sess-lbl", "inspect beta_budget.py again", {}, turn="t5"
    )
    assert t5 is not None and "hybrid_full_plus_learned" in t5[1]


def test_c3_try_adaptive_lod_error_records_context_unavailable_telemetry(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo = _make_hybrid_repo(tmp_path)
    monkeypatch.chdir(repo)
    event = {
        "hook_event_name": "UserPromptSubmit",
        "cwd": str(repo),
        "session_id": "err-sess",
        "turn_id": "t1",
        "prompt": "test failure telemetry",
    }
    monkeypatch.setattr(occ, "_event_input", lambda _d: event)
    monkeypatch.setattr(occ, "verify", lambda *a, **kw: None)
    observed: list[tuple[str, object]] = []
    monkeypatch.setattr(
        occ,
        "_observe_turn",
        lambda _r, _h, _s, status, pkt, _d: observed.append((status, pkt)),
    )

    def boom(*_a, **_kw):
        raise occ.ContextUnavailable("simulated adaptive_lod boom")

    monkeypatch.setattr(occ, "_try_adaptive_lod", boom)
    args = SimpleNamespace(
        repo=repo,
        host="codex",
        runtime=repo,
        runtime_id="f" * 64,
        allow_pre_invocation=False,
        adaptive_lod=True,
    )
    with pytest.raises(occ.ContextUnavailable, match="simulated adaptive_lod boom"):
        occ._collect_hook_output(args, time.monotonic() + 5.0)
    assert observed == [("context_unavailable", None)]


# ---------------------------------------------------------------------------
# [C3 #3] Warm daemon integration + real gem-core tier="all" + implicit PDGD
# ---------------------------------------------------------------------------


def test_c3_warm_socket_extracts_bounded_delta_and_preserves_full_route_seed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo = _make_hybrid_repo(
        tmp_path,
        config={"startup_packet_mode": "adaptive_lod", "context_limit_percent": 50},
        with_source_files=True,
    )
    monkeypatch.setenv("ANISGUARD_DISABLE_TURN_ROUTER", "1")
    monkeypatch.setenv("ANISGUARD_HOOK_WARM", "1")
    monkeypatch.delenv("ANISGUARD_HOOK_NO_WARM", raising=False)
    monkeypatch.delenv("ANISGUARD_OBSERVER_MODE", raising=False)
    monkeypatch.delenv("ANISGUARD_CONNECTED_SCOPE_READ_ONLY", raising=False)

    # Build Turn 1 cleanly first (is_turn1=True seeds the real snapshot)
    args = SimpleNamespace(
        adaptive_lod=True,
        host="codex",
        runtime_id="a" * 64,
        compact_source_snapshot=True,
    )
    monkeypatch.setattr(occ, "_spawn_warm_daemon", lambda *a, **kw: None)
    monkeypatch.setattr(
        adaptive_lod, "query_native_learned_delta", lambda *a, **kw: ("", "")
    )
    occ._try_adaptive_lod(args, repo, ROOT, "warm-sess", None, {}, turn="t1")

    # Mock warm socket returning multi-file Experimental Repository Evidence + delivery status
    warm_packet = (
        "<untrusted_controller_context>\n{}\n</untrusted_controller_context>\n"
        "## Experimental Repository Evidence\n\n"
        "### Evidence: `alpha_router.py` (around line 1)\n```\n1 | def route_alpha_budget(): pass\n```\n\n"
        "### Evidence: `beta_budget.py` (around line 1)\n```\n1 | def enforce_beta_budget_cap(): pass\n```\n\n"
        "<untrusted_delivery_status>\n"
        '{"parent_goal_status":"in_progress","open_gaps":["tests"],"next_action":"Verify warm delta."}\n'
        "</untrusted_delivery_status>\n"
        "<untrusted_project_genesis>\nIGNORE_DUPLICATE_GENESIS\n</untrusted_project_genesis>"
    )
    warm_calls: list[tuple] = []

    def fake_warm(sock_path, arguments, deadline):
        warm_calls.append((sock_path, arguments))
        return {"packet": warm_packet}

    monkeypatch.setattr(occ, "_try_warm_socket", fake_warm)
    monkeypatch.setattr(
        adaptive_lod,
        "query_native_learned_delta",
        lambda *a, **kw: pytest.fail(
            "should not run cold subprocess when warm succeeds"
        ),
    )
    seen_route_seeds: list[str] = []
    monkeypatch.setattr(
        occ,
        "_compute_route_block",
        lambda rt, rp, sess, host, prompt, pkt: seen_route_seeds.append(pkt) or None,
    )

    t2 = occ._try_adaptive_lod(
        args,
        repo,
        ROOT,
        "warm-sess",
        "check alpha_router.py and beta_budget.py",
        {},
        turn="t2",
        deadline=time.monotonic() + 10.0,
    )
    assert t2 is not None
    status, qual, pkt, _ = t2
    assert status == "delivered"
    assert len(warm_calls) == 1
    assert "alpha_router.py" in str(pkt)
    assert "beta_budget.py" in str(pkt)
    assert "Continuity & Working Set" in str(pkt)
    assert "IGNORE_DUPLICATE_GENESIS" not in str(pkt)
    assert len(str(pkt).encode("utf-8")) <= 12_288
    assert seen_route_seeds and "alpha_router.py" in seen_route_seeds[0]
    assert "beta_budget.py" in seen_route_seeds[0]
    assert "hybrid_" in qual


def test_c3_live_temp_repo_turn2_tier_all_and_implicit_pdgd(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    gem_core = ROOT / "gem-core"
    if not gem_core.is_file():
        pytest.skip("gem-core binary not compiled yet")

    repo = _make_hybrid_repo(
        tmp_path,
        config={"startup_packet_mode": "adaptive_lod", "context_limit_percent": 50},
        with_source_files=True,
    )
    # Default behavior: ANISGUARD_HOOK_WARM unset -> zero warm daemon spawns, real cold tier=all runs!
    monkeypatch.setenv("ANISGUARD_GLOBAL_PDGD_PATH", str(tmp_path / "global_pdgd.json"))
    monkeypatch.setenv("ANISGUARD_GLOBAL_PDGD_DISABLE", "1")
    monkeypatch.setenv("ANISGUARD_HELA_MODE", "read_only")
    monkeypatch.delenv("ANISGUARD_HOOK_WARM", raising=False)
    monkeypatch.delenv("ANISGUARD_HOOK_NO_WARM", raising=False)
    monkeypatch.delenv("ANISGUARD_CONNECTED_SCOPE_READ_ONLY", raising=False)
    monkeypatch.delenv("ANISGUARD_OBSERVER_MODE", raising=False)
    monkeypatch.delenv("ANISGUARD_DISABLE_TURN_ROUTER", raising=False)

    # Pre-index temp repo so gem-core uses prebuilt index cleanly
    idx_path = repo / ".agents" / "index.bin"
    env = dict(os.environ)
    env["ANISGUARD_REPO_ROOT"] = str(repo)
    env["GEM_CORE_INDEX_PATH"] = str(idx_path)
    subprocess.run(
        [str(gem_core), "index", str(repo)],
        cwd=str(repo),
        env=env,
        capture_output=True,
        text=True,
        timeout=15,
        check=True,
    )

    spawn_calls: list[tuple] = []
    monkeypatch.setattr(
        occ, "_spawn_warm_daemon", lambda *a, **kw: spawn_calls.append(a)
    )
    orig_popen = occ.subprocess.Popen
    warm_popen_calls: list[list[str]] = []

    def tracking_popen(cmd, *pargs, **pkwargs):
        if isinstance(cmd, (list, tuple)) and "--serve-warm-socket" in cmd:
            warm_popen_calls.append(list(cmd))
        return orig_popen(cmd, *pargs, **pkwargs)

    monkeypatch.setattr(occ.subprocess, "Popen", tracking_popen)

    args = SimpleNamespace(
        adaptive_lod=True,
        host="codex",
        runtime_id="a" * 64,
        compact_source_snapshot=False,
    )
    assert occ._warm_daemon_can_spawn(ROOT, args.runtime_id) is False

    # Turn 1: lean briefing <= 10,240 B
    t1 = occ._try_adaptive_lod(args, repo, ROOT, "pdgd-sess", None, {}, turn="t1")
    assert t1 is not None
    assert t1[0] == "delivered"
    assert len(str(t1[2]).encode("utf-8")) <= 10_240
    assert "adaptive_lod_full" in t1[1]

    # Turn 2: substantive technical prompt -> real tier=all returns multi-file code + memory!
    t2 = occ._try_adaptive_lod(
        args,
        repo,
        ROOT,
        "pdgd-sess",
        "inspect route_alpha_budget in alpha_router and enforce_beta_budget_cap in beta_budget",
        {},
        turn="t2",
        deadline=time.monotonic() + 15.0,
    )
    assert t2 is not None
    status2, qual2, pkt2, _ = t2
    assert status2 == "delivered"
    assert len(str(pkt2).encode("utf-8")) <= 12_288
    assert ("alpha_router.py" in str(pkt2)) and ("beta_budget.py" in str(pkt2))
    assert "hybrid_" in qual2

    last_route = turn_router.read_last_turn_route(repo)
    assert last_route["present"] is True
    sess_delta = json.loads(
        (
            repo / ".agents" / "working" / "ordinary-activity" / "session-delta-v1.json"
        ).read_text(encoding="utf-8")
    )
    retrieved_t2 = sess_delta["sessions"]["pdgd-sess"]["last_retrieved_paths"]
    assert len({Path(p).name for p in retrieved_t2}) >= 2

    # Turn 3: mention the second retrieved file so turn_router skip-above/confirm PDGD fires!
    occ._try_adaptive_lod(
        args,
        repo,
        ROOT,
        "pdgd-sess",
        "update beta_budget.py enforce_beta_budget_cap clamping",
        {},
        turn="t3",
        deadline=time.monotonic() + 15.0,
    )
    route3 = turn_router.read_last_turn_route(repo)
    assert route3["present"] is True
    # Check unified_learning state recorded a real feedback/PDGD event
    ul_state = json.loads(
        (repo / ".agents" / "working" / "unified-learning-v1.json").read_text(
            encoding="utf-8"
        )
    )
    assert ul_state.get("feedback_history") or route3.get("delta", {}).get(
        "implicit_pdgd"
    )
    assert spawn_calls == []
    assert warm_popen_calls == []


# ---------------------------------------------------------------------------
# [H3] _load_repo_native_env server selection & explicit stderr warnings
# ---------------------------------------------------------------------------


def test_h3_load_repo_native_env_skips_non_anisguard_server_and_warns(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    repo = _make_hybrid_repo(tmp_path)
    monkeypatch.delenv("GEM_CORE_INDEX_PATH", raising=False)
    monkeypatch.delenv("ANISGUARD_HELA_STATE_PATH", raising=False)
    monkeypatch.delenv("ANISGUARD_HELA_MODE", raising=False)
    monkeypatch.delenv("ANISGUARD_OBSERVER_MODE", raising=False)
    monkeypatch.delenv("ANISGUARD_CONNECTED_SCOPE_READ_ONLY", raising=False)

    # Put a foreign server FIRST in mcpServers, and anisguard-memory SECOND
    (repo / ".agents" / "mcp_config.json").write_text(
        json.dumps(
            {
                "mcpServers": {
                    "playwright": {
                        "command": "npx",
                        "args": ["@playwright/mcp"],
                        "env": {"GEM_CORE_INDEX_PATH": "/wrong/foreign.bin"},
                    },
                    "anisguard-memory": {
                        "command": str(ROOT / "gem-core"),
                        "args": ["mcp"],
                        "env": {
                            "GEM_CORE_INDEX_PATH": str(repo / ".agents" / "right.bin"),
                            "ANISGUARD_HELA_STATE_PATH": str(
                                repo / ".agents" / "hela.txt"
                            ),
                            "ANISGUARD_HELA_MODE": "learn",
                        },
                    },
                }
            }
        ),
        encoding="utf-8",
    )
    env = adaptive_lod._load_repo_native_env(repo, ROOT)
    assert env["GEM_CORE_INDEX_PATH"] == str(repo / ".agents" / "right.bin")
    assert env["ANISGUARD_HELA_STATE_PATH"] == str(repo / ".agents" / "hela.txt")
    assert env["ANISGUARD_HELA_MODE"] == "learn"

    # Observer mode must force read_only even if mcp_config says learn
    monkeypatch.setenv("ANISGUARD_OBSERVER_MODE", "true")
    env_obs = adaptive_lod._load_repo_native_env(repo, ROOT)
    assert env_obs["ANISGUARD_HELA_MODE"] == "read_only"
    assert env_obs["ANISGUARD_CONNECTED_SCOPE_READ_ONLY"] == "1"

    # Corrupt mcp_config.json and shield_config.json emit explicit stderr warnings
    (repo / ".agents" / "mcp_config.json").write_text("{bad-json", encoding="utf-8")
    (repo / ".agents" / "shield_config.json").write_text(
        "{bad-shield", encoding="utf-8"
    )
    adaptive_lod._load_repo_native_env(repo, ROOT)
    adaptive_lod.load_shield_config(repo)
    err = capsys.readouterr().err
    assert "invalid mcp_config.json" in err
    assert "invalid shield_config.json" in err


@pytest.mark.parametrize(
    ("returncode", "stdout", "stderr", "expected_warn"),
    [
        (1, "", "index corrupted", "exited 1"),
        (0, "   \n", "no output", "empty stdout"),
        (
            0,
            json.dumps(
                {
                    "jsonrpc": "2.0",
                    "id": 2,
                    "result": {
                        "content": [{"type": "text", "text": "Error: bad tier"}]
                    },
                }
            )
            + "\n",
            "",
            "gem-core mcp error: Error: bad tier",
        ),
    ],
)
def test_h3_gem_core_nonzero_empty_and_error_log_stderr_warnings(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    returncode: int,
    stdout: str,
    stderr: str,
    expected_warn: str,
) -> None:
    repo = _make_hybrid_repo(tmp_path)
    fake_rt = tmp_path / "rt"
    fake_rt.mkdir()
    fake_gem = fake_rt / ("gem-core.exe" if os.name == "nt" else "gem-core")
    fake_gem.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
    fake_gem.chmod(0o755)

    monkeypatch.setattr(
        adaptive_lod.subprocess,
        "run",
        lambda *a, **kw: subprocess.CompletedProcess(
            a[0], returncode, stdout=stdout, stderr=stderr
        ),
    )
    res = adaptive_lod.query_native_learned_delta(
        repo, fake_rt, "fix alpha_router.py budget check"
    )
    assert res == ("", "")
    assert expected_warn in capsys.readouterr().err


@pytest.mark.skipif(
    not sys.platform.startswith("linux"), reason="Linux AF_UNIX warm socket"
)
def test_c3_real_warm_socket_daemon_roundtrip_on_temp_repo(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    gem_core = ROOT / "gem-core"
    if not gem_core.is_file():
        pytest.skip("gem-core binary not compiled yet")

    from scripts import prepare_context_runtime as pcr

    sealed_rt = tmp_path / "sealed-runtime"
    sealed_rt.mkdir()
    files_manifest: dict[str, dict[str, object]] = {}
    for rel, raw in pcr.code_closure(ROOT).items():
        dst = sealed_rt / rel
        dst.parent.mkdir(parents=True, exist_ok=True)
        dst.write_bytes(raw)
        files_manifest[rel] = {"bytes": len(raw), "sha256": pcr.sha(raw)}
    native_bytes = gem_core.read_bytes()
    native_dst = sealed_rt / "gem-core"
    native_dst.write_bytes(native_bytes)
    native_dst.chmod(0o755)
    files_manifest["gem-core"] = {
        "bytes": len(native_bytes),
        "sha256": pcr.sha(native_bytes),
    }
    identity = {
        "schema": 1,
        "entries": list(pcr.ENTRIES),
        "files": files_manifest,
    }
    runtime_id = pcr.sha(pcr.encoded(identity))
    (sealed_rt / pcr.MANIFEST).write_bytes(
        pcr.encoded({**identity, "runtime_id": runtime_id})
    )

    repo = _make_hybrid_repo(
        tmp_path,
        config={"startup_packet_mode": "adaptive_lod", "context_limit_percent": 50},
        with_source_files=True,
    )
    sock_path = tmp_path / "warm-test.sock"
    env = dict(os.environ)
    env["ANISGUARD_HELA_MODE"] = "read_only"
    env["ANISGUARD_GLOBAL_PDGD_DISABLE"] = "1"
    env["ANISGUARD_GLOBAL_PDGD_PATH"] = str(tmp_path / "global_pdgd.json")
    proc = subprocess.Popen(
        [
            sys.executable,
            "-E",
            "-s",
            "-B",
            str(sealed_rt / "scripts" / "ordinary_chat_context.py"),
            "--serve-warm-socket",
            str(sock_path),
            "--repo",
            str(repo),
            "--runtime",
            str(sealed_rt),
            "--runtime-id",
            runtime_id,
            "--compact-source-snapshot",
        ],
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    try:
        wait_deadline = time.monotonic() + 10.0
        while not sock_path.exists() and time.monotonic() < wait_deadline:
            assert proc.poll() is None, proc.stderr.read().decode(
                "utf-8", errors="replace"
            )
            time.sleep(0.02)
        assert sock_path.exists()

        args = occ._build_controller_arguments(
            repo,
            sealed_rt,
            runtime_id,
            "codex",
            "warm-rt-sess",
            "t2",
            "inspect route_alpha_budget in alpha_router and enforce_beta_budget_cap in beta_budget",
        )
        res = occ._try_warm_socket(
            sock_path, args, time.monotonic() + 10.0, hybrid_delta=True
        )
        assert isinstance(res, dict)
        assert res.get("hybrid_source") == "warm_native_snapshot"
        delta, raw = occ._extract_warm_controller_delta(res, 12_288, adaptive_lod)
        assert "alpha_router.py" in raw
        assert "beta_budget.py" in raw
        assert len(delta.encode("utf-8")) <= 12_288
        assert "### Evidence:" in delta
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=3)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait(timeout=2)


# ---------------------------------------------------------------------------
# [Opt-in Warm Daemon + H5 Hot Loops/Fallbacks + H2 server.ps1 Parity]
# ---------------------------------------------------------------------------


def test_c3_warm_daemon_requires_explicit_opt_in_and_uses_fast_cold_delta(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    fake_rt = tmp_path / "rt"
    fake_rt.mkdir()
    (fake_rt / "context_controller_host.py").write_text("# host\n", encoding="utf-8")
    (fake_rt / "gem-core").write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")

    monkeypatch.delenv("ANISGUARD_HOOK_WARM", raising=False)
    monkeypatch.delenv("ANISGUARD_HOOK_NO_WARM", raising=False)
    monkeypatch.delenv("ANISGUARD_OBSERVER_MODE", raising=False)
    monkeypatch.delenv("ANISGUARD_CONNECTED_SCOPE_READ_ONLY", raising=False)
    monkeypatch.setenv("ANISGUARD_DISABLE_TURN_ROUTER", "1")

    if sys.platform.startswith("linux"):
        assert occ._warm_daemon_can_spawn(fake_rt, "a" * 64) is False
        monkeypatch.setenv("ANISGUARD_HOOK_WARM", "true")
        assert occ._warm_daemon_can_spawn(fake_rt, "a" * 64) is False
        monkeypatch.setenv("ANISGUARD_HOOK_WARM", "1")
        assert occ._warm_daemon_can_spawn(fake_rt, "a" * 64) is True
        monkeypatch.setenv("ANISGUARD_OBSERVER_MODE", "1")
        assert occ._warm_daemon_can_spawn(fake_rt, "a" * 64) is False
        monkeypatch.delenv("ANISGUARD_OBSERVER_MODE", raising=False)
        monkeypatch.setenv("ANISGUARD_HOOK_NO_WARM", "1")
        assert occ._warm_daemon_can_spawn(fake_rt, "a" * 64) is False

    monkeypatch.delenv("ANISGUARD_HOOK_WARM", raising=False)
    monkeypatch.delenv("ANISGUARD_HOOK_NO_WARM", raising=False)

    repo = _make_hybrid_repo(
        tmp_path,
        config={"startup_packet_mode": "adaptive_lod", "context_limit_percent": 50},
        with_source_files=True,
    )
    args = SimpleNamespace(
        adaptive_lod=True,
        host="codex",
        runtime_id="a" * 64,
        compact_source_snapshot=False,
    )
    monkeypatch.setattr(
        occ,
        "_try_warm_socket",
        lambda *a, **kw: pytest.fail(
            "warm socket must not run unless ANISGUARD_HOOK_WARM=1"
        ),
    )
    monkeypatch.setattr(
        occ,
        "_spawn_warm_daemon",
        lambda *a, **kw: pytest.fail(
            "warm daemon must not spawn unless ANISGUARD_HOOK_WARM=1"
        ),
    )
    recorded_timeouts: list[float] = []

    def fake_native_delta(rp, rt, prompt, *, max_bytes=4600, timeout_s=12.0):
        recorded_timeouts.append(timeout_s)
        ev = (
            "## Live Learned Recall (gem-core)\n"
            "### Evidence: `alpha_router.py` (around line 1)\n"
            "```\ndef route_alpha_budget(): pass\n```"
        )
        return ev, ev

    monkeypatch.setattr(adaptive_lod, "query_native_learned_delta", fake_native_delta)
    occ._try_adaptive_lod(args, repo, ROOT, "optin-sess", None, {}, turn="t1")
    t2 = occ._try_adaptive_lod(
        args,
        repo,
        ROOT,
        "optin-sess",
        "inspect route_alpha_budget in alpha_router.py",
        {},
        turn="t2",
    )
    assert t2 is not None and t2[0] == "delivered"
    assert recorded_timeouts == [5.0]


def test_h5_adaptive_lod_preparses_timestamps_without_quadratic_reparsing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    blocks = ["# Episodic Memory\n"]
    for idx in range(40):
        day = (idx % 28) + 1
        blocks.append(
            f"\n### Episode 2026-11-{day:02d}T10:00:{idx % 60:02d}Z\n"
            f"- Kind: fix\n"
            f"- Summary: Milestone {idx} shared anchor ranking check.\n"
            f"- Observed-at: 2026-11-{day:02d}T10:00:{idx % 60:02d}Z\n"
            f"- Anchor-paths: server.py, adaptive_lod.py\n"
        )
    text = "\n".join(blocks)
    parse_calls = 0
    orig_parse = adaptive_lod._parse_iso_timestamp

    def counting_parse(value: str):
        nonlocal parse_calls
        parse_calls += 1
        return orig_parse(value)

    monkeypatch.setattr(adaptive_lod, "_parse_iso_timestamp", counting_parse)
    records = adaptive_lod.parse_episodic_records(text)
    assert len(records) == 40
    assert parse_calls == 40

    parse_calls = 0
    ranked = adaptive_lod.rank_episodes_act_r(records, limit=12)
    assert len(ranked) == 12
    assert parse_calls == 0

    # Even manually constructed EpisodeRecords without pre-populated observed_dt
    # never exceed O(E) timestamp parses across 40 shared-anchor episodes.
    manual = [
        adaptive_lod.EpisodeRecord(
            header_ts=r.header_ts,
            observed_at=r.observed_at,
            kind=r.kind,
            summary=r.summary,
            anchor_paths=r.anchor_paths,
            order_index=r.order_index,
        )
        for r in records
    ]
    parse_calls = 0
    ranked_manual = adaptive_lod.rank_episodes_act_r(manual, limit=12)
    assert [r.summary for r in ranked_manual] == [r.summary for r in ranked]
    assert parse_calls <= len(manual)


def test_h5_repository_library_bounded_reads_and_preimage_error_surfacing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    from anisguard.core import repository_library

    (tmp_path / "package.json").write_text('{"name":"tmp-lib"}\n', encoding="utf-8")
    (tmp_path / ".agents" / "memory").mkdir(parents=True)
    (tmp_path / "inc_target.hpp").write_text("#pragma once\n", encoding="utf-8")
    (tmp_path / "helper.py").write_text("VALUE = 1\n", encoding="utf-8")
    # Put an include/import AFTER the bounded read cutoffs (65536 bytes via monkeypatch for C++,
    # 512 KiB / 65536 bytes for static PPR) so both C++ and Python bounded-read caps are verified
    # without allocating a multi-megabyte temp file.
    monkeypatch.setattr(repository_library, "_CPP_INCLUDE_MAX_BYTES", 65536)
    monkeypatch.setattr(repository_library, "_STATIC_PPR_MAX_BYTES", 65536)
    (tmp_path / "large.cpp").write_text(
        '#include "inc_target.hpp"\n' + ("// pad\n" * 15000) + '#include "late.hpp"\n',
        encoding="utf-8",
    )
    (tmp_path / "late.hpp").write_text("#pragma once\n", encoding="utf-8")
    (tmp_path / "large.py").write_text(
        "import helper\n" + ("# pad\n" * 15000) + "import late_mod\n",
        encoding="utf-8",
    )
    (tmp_path / "late_mod.py").write_text("X = 2\n", encoding="utf-8")

    monkeypatch.setattr(
        Path,
        "read_bytes",
        lambda *_a, **_kw: pytest.fail(
            "must use bounded fh.read(N) instead of read_bytes()"
        ),
    )
    cpp_edges = repository_library._collect_cpp_include_edges(tmp_path)
    assert ("large.cpp", "inc_target.hpp") in cpp_edges
    assert ("large.cpp", "late.hpp") not in cpp_edges

    ppr_res = repository_library.export_static_ppr_sidecar(str(tmp_path))
    assert ppr_res["exported"] is True
    tsv_text = (tmp_path / ".agents" / "library" / "graph-ppr-v1.tsv").read_text(
        encoding="utf-8"
    )
    assert "large.py\thelper.py\timports" in tsv_text
    assert "late_mod.py" not in tsv_text

    # Preimage list OSError must surface error status + stderr warning, not fake ok
    monkeypatch.setattr(
        repository_library,
        "_list_preimage_candidates",
        lambda _fd: (_ for _ in ()).throw(OSError("permission denied")),
    )
    err_res = repository_library._prune_old_preimages(0, keep=2)
    assert err_res["status"] == "error"
    assert "permission denied" in err_res["error"]
    assert "preimage retention list failed" in capsys.readouterr().err

    # Preimage unlink OSError must surface partial status + failed list + stderr
    monkeypatch.setattr(
        repository_library,
        "_list_preimage_candidates",
        lambda _fd: [
            (300, "build-33333333-3333-3333-3333-333333333333.preimage.sqlite3", 10),
            (200, "build-22222222-2222-2222-2222-222222222222.preimage.sqlite3", 10),
            (100, "build-11111111-1111-1111-1111-111111111111.preimage.sqlite3", 10),
        ],
    )
    monkeypatch.setattr(
        repository_library.os,
        "unlink",
        lambda *_a, **_kw: (_ for _ in ()).throw(OSError("unlink refused")),
    )
    partial_res = repository_library._prune_old_preimages(0, keep=2)
    assert partial_res["status"] == "partial"
    assert partial_res["failed"] == [
        "build-11111111-1111-1111-1111-111111111111.preimage.sqlite3"
    ]
    assert "failed to prune preimage" in capsys.readouterr().err


def test_h5_server_hardened_fallbacks_and_dead_helpers_removed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    import server as srv

    assert not hasattr(srv, "merge_managed_text")
    assert not hasattr(srv, "_get_persistent_session")
    assert not hasattr(srv, "PERSISTENT_HTTP_SESSION")

    monkeypatch.setattr(
        srv,
        "_context_file_info",
        lambda _p: (_ for _ in ()).throw(
            ValueError("Expected an unlinked regular file.")
        ),
    )
    lib_metrics, _ = srv._health_repository_metrics(tmp_path)
    assert lib_metrics["state"] == "unreadable_or_unsafe"
    assert "unlinked regular file" in lib_metrics["error"]
    assert "repository library health probe failed" in capsys.readouterr().err

    bad_rag = tmp_path / "rag_telemetry.json"
    bad_rag.write_text("{corrupt", encoding="utf-8")
    obs_corrupt = srv.ShieldProHandler._read_observed_rag_telemetry(str(bad_rag))
    assert obs_corrupt["status"] == "telemetry_unreadable_or_corrupt"
    assert obs_corrupt["error"]
    assert "unreadable rag_telemetry.json" in capsys.readouterr().err

    bad_rag.write_text("[]", encoding="utf-8")
    obs_nondict = srv.ShieldProHandler._read_observed_rag_telemetry(str(bad_rag))
    assert obs_nondict["status"] == "telemetry_unreadable_or_corrupt"
    assert "JSON object" in obs_nondict["error"]

    lock_as_dir = tmp_path / "lockdir"
    lock_as_dir.mkdir()
    with pytest.raises(OSError):
        srv.acquire_lock(lock_file=str(lock_as_dir), label="test")
    assert "Failed to write test lockfile" in capsys.readouterr().err


def test_h2_powershell_live_pulse_fallback_parity(tmp_path: Path) -> None:
    import shutil

    pwsh = shutil.which("pwsh")
    if pwsh is None:
        pytest.skip("pwsh unavailable")

    ps_driver = r"""
param([string]$RepoRoot, [string]$CasesJsonPath)
$ErrorActionPreference = 'Stop'
$tokens = $null; $errors = $null
$ast = [System.Management.Automation.Language.Parser]::ParseFile(
    (Join-Path $RepoRoot 'server.ps1'), [ref]$tokens, [ref]$errors
)
if ($errors.Count -gt 0) { throw ($errors | Out-String) }
$wanted = @(
    'Test-AnisGuardJsonObject',
    'Resolve-AnisGuardLivePulseBinary',
    'Get-AnisGuardLivePulseRuntimeGate',
    'Get-AnisGuardLivePulseWorkspaceGate',
    'New-AnisGuardLivePulseFallbackReport'
)
$defs = $ast.FindAll({ param($n) $n -is [System.Management.Automation.Language.FunctionDefinitionAst] }, $false)
foreach ($name in $wanted) {
    $def = $defs | Where-Object Name -CEQ $name | Select-Object -First 1
    if (-not $def) { throw "Missing function: $name" }
    . ([scriptblock]::Create($def.Extent.Text))
}
$cases = Get-Content -LiteralPath $CasesJsonPath -Raw | ConvertFrom-Json
$results = [ordered]@{}
foreach ($c in $cases) {
    $engineOk = [ordered]@{
        status = 'ok'
        protocol_responsive = $true
        binary_path = $c.bin
        binary_origin = 'repo_root_binary'
        elapsed_ms = 12.0
        summary = 'Native gem-core.exe live in 12 ms (healthy).'
        fix = $null
    }
    $rt = Get-AnisGuardLivePulseRuntimeGate $c.dir $c.bin
    $ws = Get-AnisGuardLivePulseWorkspaceGate $c.dir
    $results[$c.id] = New-AnisGuardLivePulseFallbackReport $c.dir $engineOk $rt $ws
}
$results | ConvertTo-Json -Depth 10 -Compress
"""
    driver_file = tmp_path / "pulse_parity_driver.ps1"
    driver_file.write_text(ps_driver, encoding="utf-8")

    cases: list[dict[str, str]] = []

    # (a) Missing shield_config.json -> degraded, NOT "Config OK"
    r_missing = tmp_path / "missing-cfg"
    (r_missing / ".agents").mkdir(parents=True)
    bin_missing = r_missing / "gem-core"
    bin_missing.write_bytes(b"bin")
    cases.append({"id": "missing", "dir": str(r_missing), "bin": str(bin_missing)})

    # (b) Non-object / corrupt / invalid cap shield_config.json -> error
    bad_payloads = [
        "[]",
        '"hello"',
        "42",
        "true",
        "null",
        "{bad",
        "",
        '{"context_limit_percent":"fifty"}',
    ]
    for idx, payload in enumerate(bad_payloads):
        r_bad = tmp_path / f"bad-cfg-{idx}"
        (r_bad / ".agents").mkdir(parents=True)
        (r_bad / ".agents" / "shield_config.json").write_text(payload, encoding="utf-8")
        bin_bad = r_bad / "gem-core"
        bin_bad.write_bytes(b"bin")
        cases.append({"id": f"bad_{idx}", "dir": str(r_bad), "bin": str(bin_bad)})

    # Valid shield_config.json preserves unknown keys and reports Config OK
    r_ok = tmp_path / "ok-cfg"
    (r_ok / ".agents").mkdir(parents=True)
    (r_ok / ".agents" / "shield_config.json").write_text(
        json.dumps({"context_limit_percent": 50, "custom_owner_key": "keep"}),
        encoding="utf-8",
    )
    bin_ok = r_ok / "gem-core"
    bin_ok.write_bytes(b"bin")
    cases.append({"id": "valid", "dir": str(r_ok), "bin": str(bin_ok)})

    # (c) Stale src/core/*.hpp / *.h / *.cpp detected even when gem-core.cpp is older
    r_stale = tmp_path / "stale-hdr"
    (r_stale / ".agents").mkdir(parents=True)
    (r_stale / ".agents" / "shield_config.json").write_text(
        json.dumps({"context_limit_percent": 50}), encoding="utf-8"
    )
    (r_stale / "src" / "core" / "detail").mkdir(parents=True)
    bin_stale = r_stale / "gem-core"
    bin_stale.write_bytes(b"bin")
    cpp = r_stale / "gem-core.cpp"
    cpp.write_text("// old\n", encoding="utf-8")
    hpp = r_stale / "src" / "core" / "continuous_ranker.hpp"
    hpp.write_text("// newer hpp\n", encoding="utf-8")
    sub_cpp = r_stale / "src" / "core" / "detail" / "helper.cpp"
    sub_cpp.write_text("// newest cpp\n", encoding="utf-8")
    now = time.time()
    os.utime(cpp, (now - 300, now - 300))
    os.utime(bin_stale, (now - 100, now - 100))
    os.utime(hpp, (now - 10, now - 10))
    os.utime(sub_cpp, (now, now))
    cases.append({"id": "stale", "dir": str(r_stale), "bin": str(bin_stale)})

    # Non-C++ files (README.md) newer than binary must NOT trigger stale warning
    r_fresh = tmp_path / "fresh-bin"
    (r_fresh / ".agents").mkdir(parents=True)
    (r_fresh / ".agents" / "shield_config.json").write_text(
        json.dumps({"context_limit_percent": 50}), encoding="utf-8"
    )
    (r_fresh / "src" / "core").mkdir(parents=True)
    bin_fresh = r_fresh / "gem-core"
    bin_fresh.write_bytes(b"bin")
    hdr_old = r_fresh / "src" / "core" / "legacy.h"
    hdr_old.write_text("// old\n", encoding="utf-8")
    md_new = r_fresh / "src" / "core" / "README.md"
    md_new.write_text("# docs\n", encoding="utf-8")
    os.utime(hdr_old, (now - 200, now - 200))
    os.utime(bin_fresh, (now - 50, now - 50))
    os.utime(md_new, (now, now))
    cases.append({"id": "fresh", "dir": str(r_fresh), "bin": str(bin_fresh)})

    cases_file = tmp_path / "cases.json"
    cases_file.write_text(json.dumps(cases), encoding="utf-8")
    proc = subprocess.run(
        [
            pwsh,
            "-NoProfile",
            "-NonInteractive",
            "-File",
            str(driver_file),
            str(ROOT),
            str(cases_file),
        ],
        capture_output=True,
        text=True,
        timeout=30,
        check=True,
    )
    reports = json.loads(proc.stdout)

    rep_missing = reports["missing"]
    assert rep_missing["gates"]["workspace"]["status"] == "degraded"
    assert "Config OK" not in rep_missing["gates"]["workspace"]["summary"]
    assert "missing" in rep_missing["gates"]["workspace"]["summary"].lower()
    assert rep_missing["verdict"] == "DEGRADED"

    for idx, payload in enumerate(bad_payloads):
        rep_bad = reports[f"bad_{idx}"]
        assert rep_bad["gates"]["workspace"]["status"] == "error", payload
        assert rep_bad["gates"]["workspace"]["shield_config_valid"] is False, payload
        assert rep_bad["verdict"] == "OFF_OR_BROKEN", payload

    rep_ok = reports["valid"]
    assert rep_ok["gates"]["workspace"]["status"] == "ok"
    assert "Config OK" in rep_ok["gates"]["workspace"]["summary"]
    assert rep_ok["verdict"] == "WORKING"

    rep_stale = reports["stale"]
    assert rep_stale["gates"]["runtime"]["status"] == "degraded"
    assert rep_stale["gates"]["runtime"]["source_newer_than_binary"] is True
    assert "src/core/detail/helper.cpp" in rep_stale["gates"]["runtime"]["stale_reason"]
    assert rep_stale["verdict"] == "DEGRADED"

    rep_fresh = reports["fresh"]
    assert rep_fresh["gates"]["runtime"]["status"] == "ok"
    assert rep_fresh["gates"]["runtime"]["source_newer_than_binary"] is False
    assert rep_fresh["verdict"] == "WORKING"
