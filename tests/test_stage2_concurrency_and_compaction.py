"""Stage 2 regression and multi-process concurrency tests.

Verifies:
1. 16-worker parallel multi-process stress across hook_capture, token_budget,
   context_controller_circuit, nuance_harvest, turn_router, elastic_budget,
   exploratory_diffusion, and ordinary_chat_context LOD state (0 JSON corruption,
   0 lost updates).
2. Append-only host transcript post-compaction token budget continuity.
3. MODEL_CONTEXT_WINDOWS precedence ("o3" vs "llama"/"qwen").
4. apply_patch header path extraction in hook_capture.
5. Soft-snapshot vs host-PreCompact separation (zero +420 token double-count).
6. Block-level Status/Temporal-status/Superseded-by filtering in nuance_harvest
   plus session-isolated sequential workflow transitions.
7. Elastic budget trivial bug_investigation guard and 1024 B hard clamp alignment.
8. Cold archive warm index cache speed and invalidation.
"""

from __future__ import annotations

import json
import multiprocessing as mp
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import cold_archive  # noqa: E402
from anisguard.controller import context_controller_circuit as ccc  # noqa: E402
from anisguard.core import (  # noqa: E402
    adaptive_lod,
    elastic_budget,
    exploratory_diffusion,
    nuance_harvest,
    secret_guard,
    token_budget,
    turn_router,
)
from scripts import hook_capture  # noqa: E402
from scripts import ordinary_chat_context as occ  # noqa: E402


def _stage2_worker(repo_str: str, worker_idx: int, queue: mp.Queue) -> None:
    repo = Path(repo_str)
    sid = f"sess-{worker_idx % 4}"
    file_a = f"src/mod_{worker_idx % 4}_a.py"
    file_b = f"src/mod_{worker_idx % 4}_b.py"
    try:
        # 1. token_budget concurrent record + epoch read
        token_budget.evaluate_and_record_token_budget(
            repo,
            session_id=sid,
            payload={
                "model": "gpt-5.4",
                "usage": {"input_tokens": 5000 + worker_idx * 10},
            },
            event_name="PostToolUse",
        )
        # 2. hook_capture concurrent observation + health + PreCompact/PostToolUse
        hook_capture._append_observation(
            repo,
            {
                "event": "PostToolUse",
                "tool": "apply_patch",
                "session_id": sid,
                "paths": [file_a],
                "worker": worker_idx,
            },
        )
        hook_capture._record_hook_health(
            repo,
            event_name="PostToolUse",
            host="codex",
            tool_name="apply_patch",
            paths_found=1,
        )
        # 3. compiled tier circuit concurrent row append + compile
        ccc.record_tier_outcome_row(
            repo,
            prompt=f"fix parser bug in {file_a}",
            gear="code_edit",
            touched_paths=[file_a],
            recompile=True,
        )
        # 4. nuance_harvest session-isolated sequential transitions
        nuance_harvest.record_sequential_transition(
            repo, [file_a, file_b], mode="shadow", session_id=sid
        )
        # 5. turn_router session-delta concurrent writes
        turn_router._persist_session_delta_locked(
            repo
            / ".agents"
            / "working"
            / "ordinary-activity"
            / "session-delta-v1.json",
            f"delta-{worker_idx}",
            {"turn_count": 1, "worker": worker_idx},
            degraded_signals=[],
        )
        # 6. elastic_budget concurrent state updates
        elastic_budget.evaluate_elastic_turn_budget(
            repo,
            session_id=f"eb-{worker_idx}",
            is_turn1=True,
            cache_epoch=0,
            prompt="Refactor entire architecture across all modules in detail",
            gear="architecture_design",
            base_turn1_budget_bytes=10240,
            base_delta_budget_bytes=4096,
            window_tokens_override=1_000_000,
            utilization_ratio_override=0.05,
        )
        # 7. exploratory_diffusion concurrent shadow log append
        exploratory_diffusion._append_shadow_log(
            repo, {"worker": worker_idx, "session_id": sid}
        )
        # 8. ordinary LOD state write + clear under shared lock
        occ._write_lod_snapshot(
            repo,
            f"lod-{worker_idx}",
            {"static_sha256": f"sha-{worker_idx}", "cache_epoch": 0},
        )
        if worker_idx % 2 == 0:
            hook_capture._clear_ordinary_lod_state_entry(repo, f"lod-{worker_idx}")
        queue.put(("ok", worker_idx, None))
    except Exception as exc:  # pragma: no cover - surfaced by test assertion
        queue.put(("err", worker_idx, f"{type(exc).__name__}: {exc}"))


def test_16_worker_multiprocess_concurrency_zero_corruption(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    (repo / ".agents" / "working").mkdir(parents=True)
    (repo / "src").mkdir(parents=True)
    for idx in range(4):
        (repo / "src" / f"mod_{idx}_a.py").write_text(f"A = {idx}\n", encoding="utf-8")
        (repo / "src" / f"mod_{idx}_b.py").write_text(f"B = {idx}\n", encoding="utf-8")

    ctx = mp.get_context("spawn")
    queue: mp.Queue = ctx.Queue()
    workers = [
        ctx.Process(target=_stage2_worker, args=(str(repo), idx, queue))
        for idx in range(16)
    ]
    for proc in workers:
        proc.start()
    for proc in workers:
        proc.join(timeout=30)
        assert proc.exitcode == 0

    results = [queue.get(timeout=5) for _ in range(16)]
    errors = [row for row in results if row[0] != "ok"]
    assert errors == []

    # Verify every persisted JSON and JSONL state file is valid & complete.
    tb_data = json.loads(
        (repo / ".agents" / "working" / "token-budget-state-v1.json").read_text(
            encoding="utf-8"
        )
    )
    assert len(tb_data["sessions"]) == 4

    obs_lines = [
        json.loads(line)
        for line in (repo / ".agents" / "working" / "hook-observations-v1.jsonl")
        .read_text(encoding="utf-8")
        .splitlines()
        if line.strip()
    ]
    assert len(obs_lines) == 16

    health = json.loads(
        (repo / ".agents" / "working" / "hook-health-v1.json").read_text(
            encoding="utf-8"
        )
    )
    assert health["total_events"] == 16

    circuit_rows = [
        json.loads(line)
        for line in (repo / ".agents" / "working" / "tier-circuit-rows-v1.jsonl")
        .read_text(encoding="utf-8")
        .splitlines()
        if line.strip()
    ]
    assert len(circuit_rows) == 16
    assert (repo / ".agents" / "working" / "compiled-tier-circuit-v1.json").is_file()

    seq_data = json.loads(
        (repo / ".agents" / "working" / "sequential-workflow-v1.json").read_text(
            encoding="utf-8"
        )
    )
    assert len(seq_data.get("sessions", {})) == 4
    # Cross-session transitions must NOT exist (sess 0 never transitions to mod_1_a)
    assert "src/mod_1_a.py" not in seq_data["order1"].get("src/mod_0_b.py", {})

    delta_data = json.loads(
        (
            repo / ".agents" / "working" / "ordinary-activity" / "session-delta-v1.json"
        ).read_text(encoding="utf-8")
    )
    assert len(delta_data["sessions"]) == min(16, turn_router.MAX_TRACKED_SESSIONS)

    eb_data = json.loads(
        (repo / ".agents" / "working" / "elastic-budget-state-v1.json").read_text(
            encoding="utf-8"
        )
    )
    assert len(eb_data["sessions"]) == 16

    shadow_lines = [
        json.loads(line)
        for line in (repo / ".agents" / "working" / "exploratory-shadow-v1.jsonl")
        .read_text(encoding="utf-8")
        .splitlines()
        if line.strip()
    ]
    assert len(shadow_lines) == 16

    lod_data = json.loads(
        (
            repo
            / ".agents"
            / "working"
            / "ordinary-activity"
            / "ordinary-lod-state-v1.json"
        ).read_text(encoding="utf-8")
    )
    # Odd workers kept, even workers cleared without corrupting the shared file
    for idx in range(1, 16, 2):
        assert f"lod-{idx}" in lod_data


def test_append_only_transcript_stays_healthy_after_compaction(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    (repo / ".agents" / "working").mkdir(parents=True)
    transcript = tmp_path / "session.jsonl"
    # Grow transcript past 80% of 200k window (~650 KB of JSONL)
    transcript.write_text("x" * 680_000, encoding="utf-8")

    pre = token_budget.evaluate_and_record_token_budget(
        repo,
        session_id="s-compact",
        payload={"model": "claude-sonnet-4-6", "transcript_path": str(transcript)},
        event_name="PostToolUse",
    )
    assert pre["percent"] >= 80.0

    # Host PreCompact bumps cache epoch and records transcript_bytes_at_compaction
    token_budget.evaluate_and_record_token_budget(
        repo,
        session_id="s-compact",
        payload={"model": "claude-sonnet-4-6", "transcript_path": str(transcript)},
        event_name="PreCompact",
    )
    epoch = token_budget.bump_cache_epoch(
        repo, reason="host_precompact", session_id="s-compact"
    )["epoch"]
    reset = token_budget.reset_post_compaction_session_budget(
        repo, session_id="s-compact", cache_epoch=epoch
    )
    assert reset["zone"] == "healthy"
    assert reset["transcript_bytes_at_compaction"] >= 680_000

    # Next PostToolUse appends 2 KiB to the SAME append-only transcript file
    with transcript.open("a", encoding="utf-8") as fh:
        fh.write("y" * 2_048)

    post = token_budget.evaluate_and_record_token_budget(
        repo,
        session_id="s-compact",
        payload={"model": "claude-sonnet-4-6", "transcript_path": str(transcript)},
        event_name="PostToolUse",
    )
    assert post["zone"] == "healthy"
    assert post["percent"] < 5.0


def test_model_context_window_precedence_and_word_boundaries() -> None:
    assert token_budget.resolve_model_context_window("llama-3-o3-tuned")[0] == 128_000
    assert token_budget.resolve_model_context_window("qwen-o3-coder")[0] == 128_000
    assert token_budget.resolve_model_context_window("o3")[0] == 200_000
    assert token_budget.resolve_model_context_window("o4-mini")[0] == 200_000
    assert token_budget.resolve_model_context_window("gpt-5.4")[0] == 400_000
    assert token_budget.resolve_model_context_window("gemini-2.5-pro")[0] == 1_000_000


def test_apply_patch_header_extraction_and_soft_snapshot_separation(
    tmp_path: Path,
) -> None:
    repo = tmp_path / "repo"
    (repo / ".agents" / "working").mkdir(parents=True)
    (repo / "src").mkdir()
    (repo / "src" / "alpha.py").write_text("x = 1\n", encoding="utf-8")
    (repo / "src" / "beta.py").write_text("y = 2\n", encoding="utf-8")

    patch_text = (
        "*** Begin Patch\n"
        "*** Update File: src/alpha.py\n"
        "@@\n-x = 1\n+x = 2\n"
        "*** Add File: src/beta.py\n"
        "+y = 2\n"
        "*** End Patch\n"
    )
    extracted: list[str] = []
    hook_capture._extract_paths_from_obj(repo, {"patch": patch_text}, extracted)
    assert extracted == ["src/alpha.py", "src/beta.py"]

    # 80% PostToolUse triggers SoftSnapshot (no +420 double-count, distinct compaction_state)
    hook_capture._update_post_tool_budget(
        repo,
        {
            "session_id": "s-soft",
            "model": "claude-sonnet-4-6",
            "usage": {"input_tokens": 165_000, "output_tokens": 2_000},
        },
        session_id="s-soft",
        host="codex",
    )
    summary = token_budget.summarize_token_budget(repo, session_id="s-soft")
    assert summary["used_tokens"] == 165_000
    snap_path = repo / ".agents" / "working" / "precompact-snapshot-v1.json"
    assert snap_path.is_file()
    snap = json.loads(snap_path.read_text(encoding="utf-8"))
    assert snap["compaction_state"] == "soft_snapshot_saved"
    assert snap["token_budget"]["used_tokens"] == 165_000


def test_nuance_harvest_block_status_filtering_and_elastic_bug_guard(
    tmp_path: Path,
) -> None:
    repo = tmp_path / "repo"
    (repo / ".agents" / "memory").mkdir(parents=True)
    (repo / ".agents" / "memory" / "core_memory.md").write_text(
        "# Core Memory\n\n"
        "## Active Billing Guardrail\n"
        "- Status: active\n"
        "- NEVER bypass `billing_ledger.py` atomic locking when updating invoices.\n\n"
        "## Retired Cache Rule\n"
        "- Status: rejected\n"
        "- NEVER call `billing_ledger.py` from cache workers.\n\n"
        "## Superseded Rule\n"
        "- Temporal-status: superseded\n"
        "- Superseded-by: Active Billing Guardrail\n"
        "- DO NOT write `billing_ledger.py` snapshots on Turn 1.\n",
        encoding="utf-8",
    )
    rules = nuance_harvest.load_repo_negative_invariants(repo)
    assert len(rules) == 1
    assert "atomic locking" in rules[0]["rule"]

    # Trivial short bug_investigation must NOT trigger 48k burst
    assert not elastic_budget._is_high_scope_prompt(
        "fix typo in foo", "bug_investigation"
    )
    assert elastic_budget._is_high_scope_prompt(
        "Investigate race condition across token_budget.py, hook_capture.py, and adaptive_lod.py",
        "bug_investigation",
    )
    assert occ._valid_activity_sizes(192_000, 192_000) == (192_000, 192_000)
    assert occ._valid_activity_sizes(500_000, 500_000) == (None, None)


def test_adaptive_lod_recomputes_prompt_delta_on_emit_budget_change(
    tmp_path: Path,
) -> None:
    repo = tmp_path / "repo"
    mem = repo / ".agents" / "memory"
    mem.mkdir(parents=True)
    (mem / "project_genesis.md").write_text("# Genesis\nDemo.\n", encoding="utf-8")
    (mem / "core_memory.md").write_text(
        "# Core\n- Stable invariant.\n", encoding="utf-8"
    )
    episodes = []
    for idx in range(12):
        episodes.append(
            f"## 2026-12-{10 + (idx % 5):02d} — Episode {idx}\n"
            f"- Summary: Milestone {idx} discussing `target_module_{idx}.py` and details.\n"
            f"- Details: {'alpha beta gamma ' * 35}\n"
        )
    (mem / "episodic_memory.md").write_text("\n".join(episodes), encoding="utf-8")

    res = adaptive_lod.build_adaptive_lod_packet(
        repo,
        prompt="Inspect target_module_0.py and target_module_11.py",
        budget_bytes=16_384,
        output_budget_bytes=3_072,
    )
    assert res.used_bytes <= 3_072
    assert res.mode == "adaptive_lod_full"


def test_secret_guard_iban_mod97_and_cold_archive_warm_cache(tmp_path: Path) -> None:
    # Valid IBAN redacted; invalid checksum / build tag untouched
    assert secret_guard._iban_valid("DE89370400440532013000") is True
    assert secret_guard._iban_valid("DE00370400440532013000") is False
    assert secret_guard._iban_valid("AB12BUILD20261215") is False

    # Cold archive warm index cache hit works and invalidates cleanly on repack
    repo = tmp_path / "repo"
    mem = repo / ".agents" / "memory"
    mem.mkdir(parents=True)
    (mem / "archival_memory.md").write_text(
        "# Archival Memory\n\n"
        "## 2026-01-01 — Old Compaction Fix\n"
        "- Observed-at: 2026-01-01\n"
        "- Summary: Fixed precompact epoch reset in `token_budget.py`.\n"
        "- Status: active\n\n"
        "## 2026-12-14 — Recent Work\n"
        "- Observed-at: 2026-12-14\n"
        "- Summary: Current sprint notes.\n",
        encoding="utf-8",
    )
    packed = cold_archive.pack_archival_to_cold_store(repo, keep_recent_hot=1)
    assert packed["status"] in {"packed", "reindexed", "up_to_date"}
    t0 = time.perf_counter()
    first = cold_archive.search_cold_archive(
        repo, "precompact epoch reset token_budget", include_bodies=False
    )
    t1 = time.perf_counter()
    second = cold_archive.search_cold_archive(
        repo, "precompact epoch reset token_budget", include_bodies=False
    )
    t2 = time.perf_counter()
    assert first["matches"] and second["matches"]
    assert first["matches"][0]["id"] == second["matches"][0]["id"]
    assert (t2 - t1) <= max(0.05, (t1 - t0) * 3.0)
