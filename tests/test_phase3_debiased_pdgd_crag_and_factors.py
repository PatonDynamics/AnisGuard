#!/usr/bin/env python3
"""Phase 3 tests: Debiased PDGD (IPS/hard-neg/hub-entropy), CRAG gate,
strict lexical-vs-adaptive isolation, Graphiti Invalid-at, and memory_factors_v1."""

from __future__ import annotations

import json
import math
import os
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

import unified_learning  # noqa: E402
from anisguard.core import adaptive_lod  # noqa: E402

GEM_CORE = REPO_ROOT / "gem-core"


def _mcp_query(
    repo: Path, query: str, retrieval_mode: str = "adaptive", tier: str = "all"
) -> str:
    reqs = [
        {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}},
        {
            "jsonrpc": "2.0",
            "id": 2,
            "method": "tools/call",
            "params": {
                "name": "query_memory",
                "arguments": {
                    "query": query,
                    "repo_scope": str(repo),
                    "tier": tier,
                    "retrieval_mode": retrieval_mode,
                    "budget_bytes": 4096,
                },
            },
        },
    ]
    payload = "\n".join(json.dumps(r) for r in reqs) + "\n"
    env = dict(os.environ)
    env["ANISGUARD_GLOBAL_PDGD_DISABLE"] = "1"
    env["ANISGUARD_HELA_MODE"] = "read_only"
    env["ANISGUARD_REPO_ROOT"] = str(repo)
    env["GEM_CORE_INDEX_PATH"] = str(
        repo / ".agents" / "anisguard-antigravity-index.bin"
    )
    proc = subprocess.run(
        [str(GEM_CORE), "mcp"],
        input=payload,
        capture_output=True,
        text=True,
        timeout=25,
        cwd=str(repo),
        env=env,
        check=True,
    )
    for line in proc.stdout.splitlines():
        try:
            obj = json.loads(line)
        except json.JSONDecodeError:
            continue
        if obj.get("id") == 2:
            content = obj.get("result", {}).get("content", [])
            if content:
                return str(content[0].get("text", ""))
    return ""


def _init_mini_repo(tmp_path: Path) -> Path:
    repo = tmp_path / "mini_repo"
    (repo / ".agents" / "memory").mkdir(parents=True)
    (repo / ".agents" / "working").mkdir(parents=True)
    (repo / "alpha_target.py").write_text(
        "def compute_alpha_signal(val):\n    # shared_token_xyz_gamma calibration helper calibration\n    return val * 2\n",
        encoding="utf-8",
    )
    (repo / "beta_decoy.py").write_text(
        "def compute_beta_signal(val):\n    # shared_token_xyz_gamma helper\n    return val * 3\n",
        encoding="utf-8",
    )
    (repo / ".agents" / "memory" / "core_memory.md").write_text(
        "# Core Memory\n\n### Current Active Rule\n"
        "- Valid-at: 2026-01-01T00:00:00Z\n"
        "- Summary: Active canonical calibration rule zeta_active_invariant.\n\n"
        "### Retired Old Rule\n"
        "- Valid-at: 2024-01-01T00:00:00Z\n"
        "- Invalid-at: 2025-01-01T00:00:00Z\n"
        "- Summary: Retired obsolete calibration rule zeta_retired_legacy.\n",
        encoding="utf-8",
    )
    idx_env = dict(os.environ)
    idx_env["ANISGUARD_REPO_ROOT"] = str(repo)
    idx_env["GEM_CORE_INDEX_PATH"] = str(
        repo / ".agents" / "anisguard-antigravity-index.bin"
    )
    subprocess.run(
        [str(GEM_CORE), "index", str(repo)],
        capture_output=True,
        text=True,
        timeout=25,
        env=idx_env,
        check=True,
    )
    return repo


def test_debiased_pdgd_ips_hard_negative_and_hub_entropy(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("ANISGUARD_GLOBAL_PDGD_DISABLE", "1")
    repo_shallow = tmp_path / "shallow"
    repo_deep = tmp_path / "deep"
    for r in (repo_shallow, repo_deep):
        r.mkdir()
        (r / "tail.py").write_text("x = 1\n", encoding="utf-8")
        (r / "hub.py").write_text("y = 2\n", encoding="utf-8")

    win_vec = [0.2, 0.9, 0.1, 0.1, 0.1, 0.1, 0.1, 0.1]
    lose_vec = [0.9, 0.1, 0.1, 0.1, 0.1, 0.1, 0.1, 0.1]

    res_shallow = unified_learning.record_pdgd_outcome(
        repo_shallow,
        winner_features=[win_vec],
        loser_features=[lose_vec],
        winner_ranks=[0],
        winner_paths=["tail.py"],
        learning_rate=0.05,
    )
    res_deep = unified_learning.record_pdgd_outcome(
        repo_deep,
        winner_features=[win_vec],
        loser_features=[lose_vec],
        winner_ranks=[6],
        winner_paths=["tail.py"],
        learning_rate=0.05,
    )
    # Deeper-rank winner carries higher IPS propensity weight -> larger positive gradient on feature 1.
    assert res_deep["pdgd_after"][1] > res_shallow["pdgd_after"][1]

    # Hub-entropy regularization: heavily boosted hub grows strictly slower than a fresh tail path.
    st = unified_learning.load_state(repo_shallow)
    st["path_boosts"]["hub.py"] = 0.25
    st["path_boosts"]["tail.py"] = 0.0
    unified_learning._atomic_write_json(unified_learning._state_path(repo_shallow), st)

    res_hub = unified_learning.record_pdgd_outcome(
        repo_shallow,
        winner_features=[win_vec],
        loser_features=[lose_vec],
        winner_paths=["hub.py", "tail.py"],
    )
    hub_delta = (
        res_hub["path_changes"]["hub.py"]["after"]
        - res_hub["path_changes"]["hub.py"]["before"]
    )
    tail_delta = (
        res_hub["path_changes"]["tail.py"]["after"]
        - res_hub["path_changes"]["tail.py"]["before"]
    )
    assert 0.0 < hub_delta < tail_delta

    # Atomic undo restores both weights and path_boosts.
    rev = unified_learning.reverse_feedback(repo_shallow, res_hub["event_id"])
    assert rev["status"] == "reversed"
    st_after = unified_learning.load_state(repo_shallow)
    assert math.isclose(st_after["path_boosts"]["hub.py"], 0.25, abs_tol=1e-6)


def test_memory_factors_roundtrip_clamping_and_effect(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("ANISGUARD_GLOBAL_PDGD_DISABLE", "1")
    repo = tmp_path / "factors_repo"
    (repo / ".agents" / "memory").mkdir(parents=True)

    defaults = unified_learning.load_memory_factors(repo)
    assert defaults == unified_learning.DEFAULT_MEMORY_FACTORS

    saved = unified_learning.save_memory_factors(
        repo,
        {
            "episodic_actr_decay": 9.99,  # clamps to 1.50
            "pdgd_prior_strength": 0.01,  # clamps to 1.0
            "hela_coedit_fallback": 0.45,
            "unknown_key": 123.0,  # ignored
            "core_weight": float("nan"),  # ignored
        },
    )
    assert saved["status"] == "updated"
    mf = saved["memory_factors"]
    assert mf["episodic_actr_decay"] == 1.5
    assert mf["pdgd_prior_strength"] == 1.0
    assert mf["hela_coedit_fallback"] == 0.45
    assert "unknown_key" not in mf
    assert mf["core_weight"] == unified_learning.DEFAULT_MEMORY_FACTORS["core_weight"]

    st = unified_learning.status(repo)
    assert st["memory_factors"]["pdgd_prior_strength"] == 1.0

    # Prior strength governs empirical-Bayes shrinkage toward global prior.
    prior = {"global_updates": 20, "pdgd_weights": [0.1] * 8}
    local_strong = {
        "pdgd_updates": 4,
        "pdgd_weights": [0.9] * 8,
        "memory_factors": {"pdgd_prior_strength": 16.0},
    }
    local_weak = {
        "pdgd_updates": 4,
        "pdgd_weights": [0.9] * 8,
        "memory_factors": {"pdgd_prior_strength": 1.0},
    }
    eff_strong = unified_learning._effective_pdgd_weights_from(local_strong, prior)
    eff_weak = unified_learning._effective_pdgd_weights_from(local_weak, prior)
    assert eff_weak[0] > eff_strong[0]

    # ACT-R decay factor is respected by adaptive_lod.rank_episodes_act_r.
    now = datetime(2026, 12, 2, tzinfo=timezone.utc)
    rec_old = adaptive_lod.EpisodeRecord(
        header_ts="2026-01-01T00:00:00Z",
        observed_at="2026-01-01T00:00:00Z",
        kind="fix",
        summary="Old fix",
        order_index=0,
    )
    slow_act = adaptive_lod._episode_activation(rec_old, now, {}, 1.0, decay=0.15)
    fast_act = adaptive_lod._episode_activation(rec_old, now, {}, 1.0, decay=1.40)
    assert slow_act > fast_act


def test_cpp_lexical_vs_adaptive_isolation_and_crag_gate(tmp_path: Path) -> None:
    if not GEM_CORE.is_file():
        pytest.skip("gem-core binary not built")
    repo = _init_mini_repo(tmp_path)

    # Plant strong learned boost on beta_decoy.py.
    unified_learning.record_feedback(
        repo,
        paths=["beta_decoy.py"],
        outcome="helpful",
        reason="Test learned boost isolation",
    )
    st = unified_learning.load_state(repo)
    st["path_boosts"]["beta_decoy.py"] = 0.35
    unified_learning._atomic_write_json(unified_learning._state_path(repo), st)

    # Adaptive mode picks up learned boost and ranks beta_decoy.py before alpha_target.py.
    out_adaptive = _mcp_query(
        repo, "shared_token_xyz_gamma calibration helper", retrieval_mode="adaptive"
    )
    out_lexical = _mcp_query(
        repo, "shared_token_xyz_gamma calibration helper", retrieval_mode="lexical"
    )
    assert "beta_decoy.py" in out_adaptive and "alpha_target.py" in out_adaptive
    assert out_adaptive.index("beta_decoy.py") < out_adaptive.index("alpha_target.py")
    # Lexical mode ignores learned state so alpha_target.py stays first (alphabetical tie-break).
    assert out_lexical.index("alpha_target.py") < out_lexical.index("beta_decoy.py")

    # Graphiti Valid-at / Invalid-at bitemporal filtering in C++ omits expired record.
    assert "zeta_active_invariant" in out_lexical
    assert "zeta_retired_legacy" not in out_lexical

    # Strong match must NOT trigger CRAG low-confidence warning.
    assert "[CRAG: LOW_CONFIDENCE" not in out_adaptive

    # Completely weak / off-topic query with fuzzy noise triggers CRAG low-confidence advisory.
    out_weak = _mcp_query(
        repo, "quantum_subspace_eigenvalue_calibraton_xyz", retrieval_mode="adaptive"
    )
    if "### Evidence:" in out_weak:
        assert "[CRAG: LOW_CONFIDENCE" in out_weak
