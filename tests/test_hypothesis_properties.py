#!/usr/bin/env python3
"""Property-based fuzzing (Hypothesis) for AnisGuard v3.5 core Python invariants."""

from __future__ import annotations

import math
import sys
from datetime import datetime, timezone
from pathlib import Path

import pytest

pytest.importorskip("hypothesis")
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

import unified_learning  # noqa: E402
from anisguard.controller import context_controller_circuit  # noqa: E402
from anisguard.core import (  # noqa: E402
    adaptive_lod,
    token_budget,
)


@settings(
    max_examples=40,
    deadline=None,
    suppress_health_check=[HealthCheck.function_scoped_fixture],
)
@given(
    model=st.text(min_size=0, max_size=40),
    prompt=st.text(min_size=0, max_size=400),
    used_tokens=st.one_of(st.none(), st.integers(min_value=-50, max_value=2_000_000)),
    window_override=st.one_of(
        st.none(), st.integers(min_value=-100, max_value=5_000_000)
    ),
)
def test_token_budget_evaluate_always_bounded_and_finite(
    tmp_path: Path,
    model: str,
    prompt: str,
    used_tokens: int | None,
    window_override: int | None,
) -> None:
    repo = tmp_path / "tb_prop"
    (repo / ".agents" / "working").mkdir(parents=True, exist_ok=True)
    payload: dict[str, object] = {"prompt": prompt, "model": model}
    if used_tokens is not None:
        payload["input_tokens"] = used_tokens
    if window_override is not None:
        payload["context_window"] = window_override
    est = token_budget.evaluate_and_record_token_budget(
        repo,
        session_id="prop-sess",
        event_name="UserPromptSubmit",
        payload=payload,
        model_name=model,
        reported_window=window_override,
        persist=False,
    )
    ratio = est["ratio"]
    assert math.isfinite(ratio)
    assert 0.0 <= ratio <= 1.0
    assert est["window_tokens"] >= 4096
    assert est["zone"] in {"healthy", "soft_flush", "auto_compact_ready"}


@settings(
    max_examples=40,
    deadline=None,
    suppress_health_check=[HealthCheck.function_scoped_fixture],
)
@given(
    prompt=st.text(min_size=0, max_size=300),
    gear=st.one_of(
        st.none(),
        st.sampled_from(
            ["code_edit", "verification", "historical_recall", "general", "unknown"]
        ),
    ),
)
def test_compiled_tier_circuit_posteriors_strictly_bounded(
    tmp_path: Path, prompt: str, gear: str | None
) -> None:
    res = context_controller_circuit.infer_tier_allocation(tmp_path, prompt, gear=gear)
    probs = res["probabilities"]
    assert len(probs) == 5
    for k, p in probs.items():
        assert isinstance(p, float) and math.isfinite(p), f"non-finite {k}={p}"
        assert 0.0 < p < 1.0, f"out-of-bounds posterior {k}={p}"


@settings(
    max_examples=25,
    deadline=None,
    suppress_health_check=[HealthCheck.function_scoped_fixture],
)
@given(
    budget=st.integers(min_value=1536, max_value=8192),
    summaries=st.lists(st.text(min_size=1, max_size=140), min_size=1, max_size=10),
)
def test_adaptive_lod_respects_utf8_and_byte_budget(
    tmp_path: Path, budget: int, summaries: list[str]
) -> None:
    repo = tmp_path / "lod_prop_repo"
    mem = repo / ".agents" / "memory"
    mem.mkdir(parents=True, exist_ok=True)
    (mem / "project_genesis.md").write_text(
        "# Genesis\nCore mission.\n", encoding="utf-8"
    )
    (mem / "core_memory.md").write_text("# Core\n- Rule 1\n", encoding="utf-8")
    lines = ["# Episodic\n"]
    for idx, s in enumerate(summaries):
        clean_s = s.replace("\n", " ").replace("\r", " ").strip() or "episode"
        lines.append(
            f"### Episode 2026-11-{1 + (idx % 28):02d}T10:00:00Z\n"
            f"- Kind: fix\n"
            f"- Summary: {clean_s}\n\n"
        )
    (mem / "episodic_memory.md").write_text("".join(lines), encoding="utf-8")

    packet = adaptive_lod.build_adaptive_lod_packet(
        repo,
        budget_bytes=budget,
        now=datetime(2026, 12, 2, tzinfo=timezone.utc),
    )
    encoded = packet.packet.encode("utf-8")
    assert encoded.decode("utf-8") == packet.packet
    assert len(encoded) <= budget


@settings(
    max_examples=30,
    deadline=None,
    suppress_health_check=[HealthCheck.function_scoped_fixture],
)
@given(
    win=st.lists(
        st.floats(
            min_value=-10.0, max_value=10.0, allow_nan=False, allow_infinity=False
        ),
        min_size=8,
        max_size=8,
    ),
    lose=st.lists(
        st.floats(
            min_value=-10.0, max_value=10.0, allow_nan=False, allow_infinity=False
        ),
        min_size=8,
        max_size=8,
    ),
    rank=st.integers(min_value=0, max_value=25),
    decay=st.one_of(
        st.floats(
            min_value=-5.0, max_value=10.0, allow_nan=False, allow_infinity=False
        ),
        st.just(float("nan")),
        st.just(float("inf")),
        st.just(float("-inf")),
    ),
)
def test_pdgd_weights_and_memory_factors_always_clamped_and_reversible(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    win: list[float],
    lose: list[float],
    rank: int,
    decay: float,
) -> None:
    monkeypatch.setenv("ANISGUARD_GLOBAL_PDGD_DISABLE", "1")
    repo = tmp_path / f"pdgd_prop_{rank}"
    repo.mkdir(exist_ok=True)
    before = list(unified_learning.load_state(repo)["pdgd_weights"])
    res = unified_learning.record_pdgd_outcome(
        repo,
        winner_features=[win],
        loser_features=[lose],
        winner_ranks=[rank],
        learning_rate=0.05,
    )
    after = res["pdgd_after"]
    assert len(after) == 8
    for w in after:
        assert math.isfinite(w)
        assert unified_learning.PDGD_MIN_WEIGHT <= w <= unified_learning.PDGD_MAX_WEIGHT

    rev = unified_learning.reverse_feedback(repo, res["event_id"])
    assert rev["status"] == "reversed"
    restored = unified_learning.load_state(repo)["pdgd_weights"]
    assert restored == before

    mf = unified_learning.save_memory_factors(repo, {"episodic_actr_decay": decay})[
        "memory_factors"
    ]
    lo, hi = unified_learning.MEMORY_FACTOR_BOUNDS["episodic_actr_decay"]
    assert math.isfinite(mf["episodic_actr_decay"])
    assert lo <= mf["episodic_actr_decay"] <= hi


def test_token_budget_window_boundaries_and_model_normalization() -> None:
    w, src = token_budget.resolve_model_context_window("claude-3.7-sonnet", None)
    assert w == 200_000 and src == "model_table:claude-3-7"
    w2, src2 = token_budget.resolve_model_context_window("unknown", 4096)
    assert w2 == 4096 and src2 == "host_reported"
    w3, src3 = token_budget.resolve_model_context_window("unknown", 4095)
    assert w3 == token_budget.DEFAULT_MODEL_WINDOW and src3 == "default_fallback"
    w4, src4 = token_budget.resolve_model_context_window("unknown", True)  # type: ignore[arg-type]
    assert w4 == token_budget.DEFAULT_MODEL_WINDOW and src4 == "default_fallback"
    w5, _ = token_budget.resolve_model_context_window(
        "gemini-2.5-pro", None, effective_cap=65_536
    )
    assert w5 == 65_536
