"""Phase 4 permanent mutation-killing, fuzz-boundary, and determinism invariants.

Kills high-impact surviving semantic mutants discovered by mutmut across:
  - unified_learning.py (_effective_pdgd_weights_from, record_pdgd_outcome)
  - nuance_harvest.py (parse_prompt_intent_polarity, record_sequential_transition, predict_next_workflow_files)
  - context_controller_circuit.py (extract_tier_evidence, evaluate_circuit)
  - adaptive_lod.py (_safe_decay, rank_episodes_act_r, is_substantive_technical_prompt)
"""

from __future__ import annotations

import json
import math
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

import unified_learning  # noqa: E402
from anisguard.controller import context_controller_circuit as ccc  # noqa: E402
from anisguard.core import (  # noqa: E402
    adaptive_lod,
    nuance_harvest,
)

# ---------------------------------------------------------------------------
# 1. unified_learning.py mutant killers
# ---------------------------------------------------------------------------


def test_mut_unified_learning_effective_weights_missing_and_nondefault() -> None:
    # Kills mutmut_4 (missing pdgd_weights -> defaults) & mutmut_8 (key name case)
    eff_default = unified_learning._effective_pdgd_weights_from(
        {}, {"global_updates": 0}
    )
    assert eff_default == list(unified_learning.DEFAULT_PDGD_WEIGHTS)

    custom_local = [0.90, 0.10, 0.80, 0.20, 0.70, 0.30, 0.60, 0.40]
    custom_global = [0.20, 0.80, 0.10, 0.90, 0.30, 0.70, 0.40, 0.60]

    # global_updates == 0 -> exact local weights
    eff_local_only = unified_learning._effective_pdgd_weights_from(
        {"pdgd_weights": custom_local, "pdgd_updates": 5},
        {"pdgd_weights": custom_global, "global_updates": 0},
    )
    assert eff_local_only == custom_local

    # local_updates == 0 & global_updates > 0 -> exact global weights
    eff_global_only = unified_learning._effective_pdgd_weights_from(
        {"pdgd_weights": custom_local, "pdgd_updates": 0},
        {"pdgd_weights": custom_global, "global_updates": 12},
    )
    assert eff_global_only == custom_global

    # Exact shrinkage alpha = local_n / (local_n + prior_strength) = 8 / (8 + 8) = 0.5
    eff_half = unified_learning._effective_pdgd_weights_from(
        {
            "pdgd_weights": custom_local,
            "pdgd_updates": 8,
            "memory_factors": {"pdgd_prior_strength": 8.0},
        },
        {"pdgd_weights": custom_global, "global_updates": 10},
    )
    for lv, gv, ev in zip(custom_local, custom_global, eff_half):
        assert math.isclose(ev, 0.5 * lv + 0.5 * gv, abs_tol=1e-4)

    # Prior strength clamped to [1.0, 32.0]
    eff_clamped_lo = unified_learning._effective_pdgd_weights_from(
        {
            "pdgd_weights": custom_local,
            "pdgd_updates": 1,
            "memory_factors": {"pdgd_prior_strength": 0.01},
        },
        {"pdgd_weights": custom_global, "global_updates": 10},
    )
    # With strength clamped to 1.0, alpha = 1/(1+1) = 0.5
    assert math.isclose(eff_clamped_lo[0], 0.5 * 0.90 + 0.5 * 0.20, abs_tol=1e-4)


def test_mut_unified_learning_pdgd_gradient_direction_and_loser_path_boosts(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo = (tmp_path / "pdgd-mut-repo").resolve()
    (repo / ".agents" / "working").mkdir(parents=True)
    (repo / "win.py").write_text("x = 1\n", encoding="utf-8")
    (repo / "lose.py").write_text("y = 2\n", encoding="utf-8")
    monkeypatch.setenv("ANISGUARD_GLOBAL_PDGD_PATH", str(tmp_path / "iso_gp.json"))
    monkeypatch.delenv("ANISGUARD_OBSERVER_MODE", raising=False)
    monkeypatch.delenv("ANISGUARD_CONNECTED_SCOPE_READ_ONLY", raising=False)

    # Seed lose.py with a positive path boost first so loser_paths decay is observable
    seed_st = unified_learning.load_state(repo)
    seed_st["path_boosts"]["lose.py"] = 0.40
    unified_learning._atomic_write_json(unified_learning._state_path(repo), seed_st)

    before = unified_learning.load_state(repo)
    w0 = list(before["pdgd_weights"])

    # Feature 0 strongly favors winner (1.0 vs 0.0); feature 1 favors loser (0.0 vs 1.0)
    # Kills mutmut_135 (pair_count -= 1 skipping weight update) and mutmut_234 (loser_paths)
    res = unified_learning.record_pdgd_outcome(
        repo,
        winner_features=[[1.0, 0.0, 0.5, 0.5, 0.5, 0.5, 0.5, 0.5]],
        loser_features=[[0.0, 1.0, 0.5, 0.5, 0.5, 0.5, 0.5, 0.5]],
        winner_paths=["win.py"],
        loser_paths=["lose.py", "win.py"],  # win.py in both must NOT be penalized
        winner_ranks=[3],  # IPS rank weight > 1.0
        learning_rate=0.05,
        reason="mutation-lock",
    )
    assert res["status"] == "recorded"
    assert res["pairs"] == 1
    w1 = res["pdgd_after"]
    assert w1[0] > w0[0], f"Winner feature weight must rise: {w0[0]} -> {w1[0]}"
    assert w1[1] < w0[1], f"Loser feature weight must fall: {w0[1]} -> {w1[1]}"

    state = unified_learning.load_state(repo)
    assert state["path_boosts"]["win.py"] > 0.0
    assert state["path_boosts"]["lose.py"] < 0.40
    assert state["pdgd_updates"] == 1

    # Higher rank_pos (worse rank) must produce strictly larger IPS weight -> larger step
    repo2 = (tmp_path / "pdgd-mut-repo-rank0").resolve()
    (repo2 / ".agents" / "working").mkdir(parents=True)
    res_top = unified_learning.record_pdgd_outcome(
        repo2,
        winner_features=[[1.0, 0.0, 0.5, 0.5, 0.5, 0.5, 0.5, 0.5]],
        loser_features=[[0.0, 1.0, 0.5, 0.5, 0.5, 0.5, 0.5, 0.5]],
        winner_ranks=[0],
        learning_rate=0.05,
    )
    assert (w1[0] - w0[0]) > (res_top["pdgd_after"][0] - w0[0])


# ---------------------------------------------------------------------------
# 2. nuance_harvest.py mutant killers
# ---------------------------------------------------------------------------


def test_mut_nuance_harvest_intent_polarity_and_repo_toggles(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo = (tmp_path / "nuance-mut-repo").resolve()
    (repo / ".agents").mkdir(parents=True)
    monkeypatch.delenv("ANISGUARD_INTENT_POLARITY", raising=False)
    monkeypatch.delenv("ANISGUARD_SEQUENTIAL_PREDICTOR", raising=False)
    monkeypatch.delenv("ANISGUARD_OBSERVER_MODE", raising=False)
    monkeypatch.delenv("ANISGUARD_CONNECTED_SCOPE_READ_ONLY", raising=False)

    # Empty prompt returns neutral polarity without crashing (kills mutmut_3)
    empty_res = nuance_harvest.parse_prompt_intent_polarity("", repo=repo)
    assert empty_res["enabled"] is True
    assert empty_res["negated_targets"] == []
    assert empty_res["action_authority"] == "unknown"
    assert empty_res["investigation_depth"] == "unknown"
    assert empty_res["has_explicit_constraints"] is False

    # Repo-level shield_config.json disables intent_polarity (kills mutmut_7)
    (repo / ".agents" / "shield_config.json").write_text(
        json.dumps(
            {
                "nuance_harvest": {
                    "intent_polarity": False,
                    "sequential_predictor": "off",
                }
            }
        ),
        encoding="utf-8",
    )
    disabled = nuance_harvest.parse_prompt_intent_polarity(
        "do not use legacy_router.py, inspect only core.py in depth", repo=repo
    )
    assert disabled["enabled"] is False
    assert disabled["negated_targets"] == []

    # Sequential predictor respects repo-level "off" mode (kills predict mutmut_3 & record mutmut_3)
    (repo / "a.py").write_text("a = 1\n", encoding="utf-8")
    (repo / "b.py").write_text("b = 2\n", encoding="utf-8")
    rec_off = nuance_harvest.record_sequential_transition(repo, ["a.py", "b.py"])
    assert rec_off["mode"] == "off"
    assert rec_off["recorded"] is False

    pred_off = nuance_harvest.predict_next_workflow_files(repo, ["a.py"])
    assert pred_off["mode"] == "off"
    assert pred_off["predictions"] == []


def test_mut_nuance_harvest_sequential_transitions_and_shadow_scoring(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo = (tmp_path / "seq-mut-repo").resolve()
    (repo / ".agents" / "working").mkdir(parents=True)
    for name in ("a.py", "b.py", "c.py"):
        (repo / name).write_text(f"{name[0]} = 1\n", encoding="utf-8")
    monkeypatch.delenv("ANISGUARD_OBSERVER_MODE", raising=False)
    monkeypatch.delenv("ANISGUARD_CONNECTED_SCOPE_READ_ONLY", raising=False)
    monkeypatch.setenv("ANISGUARD_SEQUENTIAL_PREDICTOR", "shadow")

    # Empty touched paths must return recorded=False (kills mutmut_27)
    empty = nuance_harvest.record_sequential_transition(repo, [])
    assert empty["recorded"] is False
    assert empty["mode"] == "shadow"

    # First transition a -> b: no prior predictions exist, so shadow_trials MUST stay 0 (kills mutmut_73)
    r1 = nuance_harvest.record_sequential_transition(repo, ["a.py", "b.py"])
    assert r1["recorded"] is True
    assert r1["transitions_recorded"] == 1
    assert r1["shadow_trials"] == 0
    assert r1["shadow_hits"] == 0
    assert isinstance(r1["predicted"], list)

    # Exact persisted state: order1["a.py"]["b.py"] == 1 (kills mutmut_107 +1 -> -1)
    # and recorded_at_epoch key preserved (kills mutmut_194)
    state_path = repo / nuance_harvest._SEQ_STATE_REL
    st = json.loads(state_path.read_text(encoding="utf-8"))
    assert st["order1"]["a.py"]["b.py"] == 1
    assert "recorded_at_epoch" in st["last_shadow_prediction"]

    # Repeat a -> b -> c so predictions for ["a.py"] predict "b.py"
    nuance_harvest.record_sequential_transition(repo, ["c.py"])
    nuance_harvest.record_sequential_transition(repo, ["a.py"])
    preds = nuance_harvest.predict_next_workflow_files(repo, ["a.py"], mode="on")
    assert preds["predictions"]
    assert preds["predictions"][0]["path"] == "b.py"
    assert preds["predictions"][0]["score"] > 0.0

    # Follow with predicted b.py -> shadow_trials & shadow_hits MUST increment
    r_hit = nuance_harvest.record_sequential_transition(repo, ["b.py"])
    assert r_hit["shadow_trials"] >= 1
    assert r_hit["shadow_hits"] >= 1
    assert "predicted" in r_hit

    # Repeating identical last file produces no new transition -> recorded=False & mode key present (kills mutmut_139)
    r_dup = nuance_harvest.record_sequential_transition(repo, ["b.py"])
    assert r_dup["recorded"] is False
    assert r_dup["mode"] == "shadow"


# ---------------------------------------------------------------------------
# 3. context_controller_circuit.py & adaptive_lod.py mutant killers
# ---------------------------------------------------------------------------


def test_mut_circuit_extract_evidence_empty_and_cues() -> None:
    # Kills extract_tier_evidence mutmut_3 ("" -> "XXXX") & cue flags
    ev_empty = ccc.extract_tier_evidence("")
    assert ev_empty["intent_gear"] == "general"
    assert ev_empty["code_cue"] == "no"
    assert ev_empty["history_cue"] == "no"
    assert ev_empty["global_cue"] == "no"
    assert ev_empty["decision_cue"] == "no"

    ev_full = ccc.extract_tier_evidence(
        "compare history of global workstation architecture in gem-core.cpp"
    )
    assert ev_full["code_cue"] == "yes"
    assert ev_full["history_cue"] == "yes"
    assert ev_full["global_cue"] == "yes"
    assert ev_full["decision_cue"] == "yes"


def test_mut_adaptive_lod_safe_decay_act_r_and_substantive_prompt() -> None:
    # Kills _safe_decay boundary mutants
    assert adaptive_lod._safe_decay(0.5) == 0.5
    assert adaptive_lod._safe_decay(float("nan")) == 0.5
    assert adaptive_lod._safe_decay(float("inf")) == 0.5
    assert adaptive_lod._safe_decay(-3.0) == 0.5
    assert adaptive_lod._safe_decay(0.0) == 0.5
    assert adaptive_lod._safe_decay(9.0) == 5.0

    # Kills rank_episodes_act_r recency/reinforcement/limit ordering mutants
    now = datetime(2026, 12, 8, 12, 0, 0, tzinfo=timezone.utc)
    recent_dt = now - timedelta(hours=1)
    old_dt = now - timedelta(days=90)
    episodes = [
        adaptive_lod.EpisodeRecord(
            header_ts=old_dt.strftime("%Y-%m-%dT%H:%M:%SZ"),
            observed_at=old_dt.strftime("%Y-%m-%dT%H:%M:%SZ"),
            kind="checkpoint",
            summary="Old single-access episode",
            record_id="old-ep",
            order_index=0,
            observed_dt=old_dt,
        ),
        adaptive_lod.EpisodeRecord(
            header_ts=recent_dt.strftime("%Y-%m-%dT%H:%M:%SZ"),
            observed_at=recent_dt.strftime("%Y-%m-%dT%H:%M:%SZ"),
            kind="checkpoint",
            summary="Recent reinforced episode",
            reinforced_dates=(
                (now - timedelta(hours=4)).strftime("%Y-%m-%dT%H:%M:%SZ"),
                (now - timedelta(hours=2)).strftime("%Y-%m-%dT%H:%M:%SZ"),
            ),
            record_id="recent-ep",
            order_index=1,
            observed_dt=recent_dt,
        ),
    ]
    ranked = adaptive_lod.rank_episodes_act_r(
        episodes,
        limit=2,
        alpha=1.0,
        decay=0.5,
        now=now,
    )
    assert len(ranked) == 2
    assert ranked[0].record_id == "recent-ep"
    assert len(adaptive_lod.rank_episodes_act_r(episodes, limit=1, now=now)) == 1
    # Expired episode with valid_until in the past is filtered or demoted without NaN
    expired_ep = adaptive_lod.EpisodeRecord(
        header_ts=recent_dt.strftime("%Y-%m-%dT%H:%M:%SZ"),
        observed_at=recent_dt.strftime("%Y-%m-%dT%H:%M:%SZ"),
        kind="checkpoint",
        summary="Expired episode",
        record_id="expired-ep",
        order_index=2,
        observed_dt=recent_dt,
        valid_until=(now - timedelta(days=1)).strftime("%Y-%m-%dT%H:%M:%SZ"),
        valid_until_dt=now - timedelta(days=1),
    )
    ranked_with_exp = adaptive_lod.rank_episodes_act_r(
        episodes + [expired_ep], limit=3, now=now
    )
    assert ranked_with_exp[0].record_id == "recent-ep"

    # Kills is_substantive_technical_prompt mutants
    assert adaptive_lod.is_substantive_technical_prompt("") is False
    assert adaptive_lod.is_substantive_technical_prompt("ok thanks") is False
    assert (
        adaptive_lod.is_substantive_technical_prompt(
            "fix the mmap_index.hpp alignment bug in gem-core.cpp"
        )
        is True
    )
