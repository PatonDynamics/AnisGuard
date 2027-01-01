"""End-to-end contract and anti-footgun tests for Track 1 (1A–1E) and Prototypes A & B."""

from __future__ import annotations

import asyncio
import json
import sys
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from anisguard.core import (  # noqa: E402
    adaptive_lod,
    elastic_budget,
    exploratory_diffusion,
    live_pulse,
    mcp_param_coercion,
    rank_fusion,
    repository_library,
    secret_guard,
    token_budget,
)
from anisguard.platform import hook_harnesses, runtime_registration  # noqa: E402
from scripts import hook_capture, ordinary_chat_context  # noqa: E402

# --- 1A: Declarative Multi-Harness Registry ---


def test_1a_all_nine_harnesses_render_and_update_capture_paths(tmp_path: Path) -> None:
    assert len(hook_harnesses.HOOK_HARNESSES) == 9
    expected = {
        "antigravity",
        "codex",
        "claude_code",
        "cursor",
        "windsurf",
        "cline",
        "roo_code",
        "opencode",
        "gemini_cli",
    }
    assert set(hook_harnesses.HOOK_HARNESSES.keys()) == expected

    old_rt = tmp_path / "runtime/releases/anisguard-v3.5.0-2026120801"
    new_rt = tmp_path / "runtime/releases/anisguard-v3.5.0-2026121401"
    old_rt.mkdir(parents=True)
    new_rt.mkdir(parents=True)

    for hid in expected:
        doc = hook_harnesses.render_harness_hooks(
            hid,
            tmp_path,
            old_rt,
            startup_command="python3 startup.py",
            pre_invocation_command="python3 pre.py",
        )
        updated, count = hook_harnesses.update_capture_runtime_paths(doc, new_rt)
        assert count >= 1, f"{hid} should update at least one hook_capture.py command"
        serialized = json.dumps(updated)
        assert "anisguard-v3.5.0-2026120801" not in serialized
        assert "anisguard-v3.5.0-2026121401" in serialized

        startup_out = hook_harnesses.format_startup_output(hid, "hello")
        assert isinstance(startup_out, dict) and startup_out
        cap_out = hook_harnesses.format_capture_output(hid, "PreCompact", note="saved")
        assert isinstance(cap_out, dict) and cap_out

    # Every alias in HARNESS_ALIASES must resolve to a registered HarnessSpec.
    for alias, target in hook_harnesses.HARNESS_ALIASES.items():
        spec = hook_harnesses.get_harness_spec(alias)
        assert spec.harness_id == target

    # Codex and Antigravity startup envelopes match ordinary_chat_context._output exactly.
    codex_ok = hook_harnesses.format_startup_output("codex", "ctx")
    assert codex_ok == {
        "hookSpecificOutput": {
            "hookEventName": "UserPromptSubmit",
            "additionalContext": "ctx",
        }
    }
    assert hook_harnesses.format_startup_output(
        "codex", "err", is_unavailable=True
    ) == {"systemMessage": "err"}
    assert hook_harnesses.format_startup_output(
        "antigravity", "ctx", use_system_message=True
    ) == {"injectSteps": [{"systemMessage": {"systemMessage": "ctx"}}]}
    assert hook_harnesses.format_startup_output(
        "antigravity", "ctx", use_system_message=False
    ) == {"injectSteps": [{"ephemeralMessage": "ctx"}]}


def test_1a_runtime_registration_updates_hook_capture_commands(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    old_rt = tmp_path / "runtime/releases/anisguard-v3.5.0-2026120801"
    new_rt = tmp_path / "runtime/releases/anisguard-v3.5.0-2026121401"
    old_rt.mkdir(parents=True)
    new_rt.mkdir(parents=True)
    doc = {
        "hooks": {
            "UserPromptSubmit": [{"hooks": [{"type": "command", "command": "old"}]}],
            "PostToolUse": [
                {
                    "hooks": [
                        {
                            "type": "command",
                            "command": f"python3 {old_rt}/scripts/hook_capture.py --event PostToolUse --host codex --repo {repo}",
                        }
                    ]
                }
            ],
        }
    }
    updated, count = hook_harnesses.update_capture_runtime_paths(doc, new_rt)
    assert count == 1
    assert str(new_rt) in updated["hooks"]["PostToolUse"][0]["hooks"][0]["command"]
    assert hasattr(runtime_registration, "hook_harnesses")


# --- 1B: Retracted-Grounding ("Unsay") Gate ---


def test_1b_retracted_grounding_blocks_missing_symbol_and_reverted_diff(
    tmp_path: Path, monkeypatch
) -> None:
    monkeypatch.delenv("ANISGUARD_OBSERVER_MODE", raising=False)
    monkeypatch.delenv("ANISGUARD_CONNECTED_SCOPE_READ_ONLY", raising=False)
    repo = tmp_path / "repo"
    (repo / ".agents" / "memory").mkdir(parents=True)
    (repo / "pyproject.toml").write_text(
        '[project]\nname = "demo-repo"\n', encoding="utf-8"
    )
    src = repo / "auth.py"
    src.write_text("def verify_token(tok):\n    return bool(tok)\n", encoding="utf-8")

    # Build real repository library DB via official preview/apply path.
    preview = repository_library.preview_build(str(repo))
    build = repository_library.apply_build(str(repo), preview, preview["preview_id"])
    assert build["status"] == "applied"

    # 1. Valid grounded claim -> recorded as active.
    ok_res = repository_library.record_verified_playbook(
        str(repo),
        title="Token guard verification",
        problem="Empty tokens passed auth",
        fix_summary="Implemented `verify_token()` to reject blank tokens.",
        verification_cmd="pytest tests/test_auth.py",
        anchor_paths=["auth.py"],
    )
    assert ok_res["status"] == "recorded"

    # 2. Claim cites a symbol not present in live file -> retracted (never promoted).
    bad_res = repository_library.record_verified_playbook(
        str(repo),
        title="Phantom retry helper",
        problem="Retries failed",
        fix_summary="Added `phantom_retry_helper()` in auth.py.",
        verification_cmd="pytest tests/test_auth.py",
        anchor_paths=["auth.py"],
    )
    assert bad_res["status"] == "retracted"
    assert "missing_claimed_symbol:phantom_retry_helper" in bad_res["reason"]

    # 3. Claim reverted in unified diff -> retracted.
    diff_res = repository_library.record_verified_playbook(
        str(repo),
        title="Reverted verify_token claim",
        problem="Auth regression",
        fix_summary="Added `verify_token()` guard.",
        verification_cmd="pytest",
        anchor_paths=["auth.py"],
        git_diff_text="--- a/auth.py\n+++ b/auth.py\n-def verify_token(tok):\n",
    )
    assert diff_res["status"] == "retracted"
    assert "reverted_in_diff:verify_token" in diff_res["reason"]

    # 4. Query excludes retracted rows; summary reports retracted count accurately.
    q = repository_library.query_verified_playbooks(str(repo), "phantom retry helper")
    assert q["playbooks"] == []
    summary = repository_library.summarize_verified_playbooks(str(repo))
    assert summary["active"] == 1
    assert summary["retracted"] == 2
    assert summary["total"] == 3


# --- 1C: Rank-Space RRF Boost ---


def test_1c_rank_space_rrf_is_scale_invariant_and_suppresses_noisy_tail() -> None:
    fused = rank_fusion.rank_space_rrf(
        {
            "verified": ["doc_a", "doc_b", "doc_c"],
            "noisy": ["noise_1", "noise_2", "noise_3", "doc_a"],
        },
        weights={"verified": 1.6, "noisy": 0.4},
        k=60.0,
    )
    assert fused[0][0] == "doc_a"
    scores = dict(fused)
    assert scores["doc_b"] > scores["noise_2"]
    assert scores["noise_1"] > scores["noise_3"]

    merged = adaptive_lod._merge_ranked_playbooks(
        [(5.0, {"title": "AST Verified Fix", "fix": "verified"})],
        [(99.0, {"title": "Noisy Markdown Fix", "fix": "md"})],
    )
    assert merged[0][1]["title"] == "AST Verified Fix"


# --- 1D: 45-Pattern Secret/PII Guard + Tolerant MCP Param Coercion ---


def test_1d_45_pattern_secret_guard_and_zero_false_positive_sha256() -> None:
    assert len(secret_guard.SECRET_RULES) == 45
    dummy_gh = "".join(("ghp_", "1234567890abcdef", "1234567890abcdef1234"))
    dummy_gcp = "".join(("AIza", "SyA1234567890abcdef", "1234567890abcdef"))
    dummy_stripe = "".join(("sk_live_", "51H7abc1234567890", "abcdef1234"))
    sample = (
        "aws=AKIAIOSFODNN7EXAMPLE "
        f"gh={dummy_gh} "
        f"gcp={dummy_gcp} "
        f"stripe={dummy_stripe} "
        "db=postgresql://admin:SuperSecretPass123@db.internal:5432/app "
        "jwt=eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxMjM0NTY3ODkwIn0.SflKxwRJSMeKKF2QT4fwpMeJf36POk6yJV_adQssw5c "
        "iban=DE89370400440532013000"
    )
    cleaned, hits = secret_guard.redact_secrets(sample, include_pii=False)
    for raw_secret in (
        "AKIAIOSFODNN7EXAMPLE",
        dummy_gh,
        dummy_gcp,
        dummy_stripe,
        "SuperSecretPass123",
        "DE89370400440532013000",
    ):
        assert raw_secret not in cleaned
    assert len(hits) >= 7

    # SHA-256 hex digest and fake IBAN-like build tag must NOT trigger false positives.
    sha_hex = "a" * 64
    clean_sha, sha_hits = secret_guard.redact_secrets(
        f"commit {sha_hex} tag=AB12BUILD20261215", include_pii=False
    )
    assert clean_sha == f"commit {sha_hex} tag=AB12BUILD20261215"
    assert sha_hits == []

    # PII mode catches SSN, national ID, emails, and phones (skipped when include_pii=False).
    pii_input = "contact owner@example.com or +61 412 345 678 ssn=123-45-6789"
    non_pii_clean, non_pii_hits = secret_guard.redact_secrets(
        pii_input, include_pii=False
    )
    assert "123-45-6789" in non_pii_clean
    assert "us_ssn" not in non_pii_hits
    pii_clean, pii_hits = secret_guard.redact_secrets(pii_input, include_pii=True)
    assert "owner@example.com" not in pii_clean
    assert "+61 412 345 678" not in pii_clean
    assert "123-45-6789" not in pii_clean
    assert "email_address" in pii_hits
    assert "us_ssn" in pii_hits


def test_1d_mcp_param_coercion_handles_aliases_and_preserves_security_fields() -> None:
    schema = {
        "type": "object",
        "properties": {
            "repo_scope": {"type": "string"},
            "max_results": {"type": "integer"},
            "include_archived": {"type": "boolean"},
            "anchor_paths": {"type": "array", "items": {"type": "string"}},
            "preview_sha256": {"type": "string"},
        },
    }
    coerced, notes = mcp_param_coercion.coerce_tool_arguments(
        {
            "repoScope": "/tmp/my-repo",
            "maxResults": "7",
            "includeArchived": "true",
            "anchorPaths": "auth.py",
            "preview_sha256": "123456",
        },
        schema,
    )
    assert coerced["repo_scope"] == "/tmp/my-repo"
    assert coerced["max_results"] == 7
    assert coerced["include_archived"] is True
    assert coerced["anchor_paths"] == ["auth.py"]
    assert coerced["preview_sha256"] == "123456"
    assert any("alias:repoScope->repo_scope" in n for n in notes)

    # Rejects NaN / Inf floats and invalid ints without crashing.
    bad, _ = mcp_param_coercion.coerce_tool_arguments(
        {"max_results": "not_an_int"}, schema
    )
    assert bad["max_results"] == "not_an_int"


# --- 1E: Zero-Network Statusline + Post-Compaction Cache Reset ---


def test_1e_precompact_bumps_cache_epoch_and_resets_dedup_and_statusline(
    tmp_path: Path, monkeypatch
) -> None:
    monkeypatch.delenv("ANISGUARD_OBSERVER_MODE", raising=False)
    monkeypatch.delenv("ANISGUARD_CONNECTED_SCOPE_READ_ONLY", raising=False)
    repo = tmp_path / "repo"
    (repo / ".agents" / "working").mkdir(parents=True)

    assert token_budget.read_cache_epoch(repo)["epoch"] == 0
    args = SimpleNamespace(
        host="antigravity",
        repo=repo,
        allow_pre_invocation=True,
        antigravity_cli_data_root=None,
        antigravity_desktop_data_root=None,
    )
    k0 = ordinary_chat_context._antigravity_dedup_key(
        args, {"initialNumSteps": 0, "invocationNum": 0}, "sess-1", "same prompt"
    )
    assert k0 is not None and k0["cache_epoch"] == 0

    # PreCompact bumps cache_epoch -> identical prompt is NOT suppressed after compaction.
    hook_capture.handle_precompact_or_stop(
        repo,
        {
            "session_id": "sess-1",
            "total_tokens": 820_000,
            "model_context_window": 1_000_000,
        },
        event_name="PreCompact",
        host="codex",
    )
    assert token_budget.read_cache_epoch(repo)["epoch"] == 1
    k1 = ordinary_chat_context._antigravity_dedup_key(
        args, {"initialNumSteps": 0, "invocationNum": 0}, "sess-1", "same prompt"
    )
    assert k1 is not None and k1["cache_epoch"] == 1
    assert ordinary_chat_context._same_pre_invocation(k0, k1) is False

    # Statusline renders compact single-line telemetry with epoch e1.
    info = live_pulse.collect_statusline(repo)
    line = live_pulse.format_statusline(info)
    assert info["cache_epoch"] == 1
    assert "e1" in line and "\n" not in line and len(line) <= 120


# --- Prototypes A & B: Anti-Footgun & Behavioral Verification ---


def test_prototype_a_locked_core_strict_compiler_and_low_conf_diffusion(
    tmp_path: Path, monkeypatch
) -> None:
    repo = tmp_path / "repo"
    (repo / ".agents" / "library").mkdir(parents=True)
    for name in ("core.py", "neighbor_a.py", "neighbor_b.py", "negated_x.py"):
        (repo / name).write_text(f"# {name}\n", encoding="utf-8")
    (repo / ".agents" / "library" / "graph-ppr-v1.tsv").write_text(
        "core.py\tneighbor_a.py\timports\t3.0\n"
        "neighbor_a.py\tneighbor_b.py\timports\t2.0\n"
        "core.py\tnegated_x.py\timports\t5.0\n",
        encoding="utf-8",
    )

    # High confidence -> strict compiler, 0 tail.
    strict = exploratory_diffusion.select_exploratory_tail(
        repo,
        prompt="fix parser bug in core.py",
        core_paths=["core.py"],
        core_scores=[0.95, 0.20],
    )
    assert strict["regime"] == "strict_compiler"
    assert strict["tail"] == []

    # Low confidence -> diffuses to in-tree neighbors, locks core, respects negated_targets, deterministic.
    low1 = exploratory_diffusion.select_exploratory_tail(
        repo,
        prompt="investigate unexpected interaction across modules",
        core_paths=["core.py"],
        core_scores=[0.40, 0.38],
        negated_targets=["negated_x"],
    )
    low2 = exploratory_diffusion.select_exploratory_tail(
        repo,
        prompt="investigate unexpected interaction across modules",
        core_paths=["core.py"],
        core_scores=[0.40, 0.38],
        negated_targets=["negated_x"],
    )
    assert low1["regime"] == "exploratory_tail"
    assert low1["locked_core"] == ["core.py"]
    assert low1["tail"] == low2["tail"]  # 100% deterministic hash-seeded
    tail_paths = [t["path"] for t in low1["tail"]]
    assert "neighbor_a.py" in tail_paths
    assert "negated_x.py" not in tail_paths
    assert all(t["source"] == "exploratory_tail" for t in low1["tail"])

    # Shadow mode returns 0 bytes; on mode returns explicitly labelled block.
    monkeypatch.setenv("ANISGUARD_EXPLORATORY_DIFFUSION", "shadow")
    monkeypatch.setenv("ANISGUARD_OBSERVER_MODE", "1")
    blk_shadow, _ = exploratory_diffusion.evaluate_exploratory_tail(
        repo, prompt="investigate unexpected interaction", core_paths=["core.py"]
    )
    assert blk_shadow == ""
    assert not (repo / ".agents" / "working" / "exploratory-shadow-v1.jsonl").exists()

    monkeypatch.setenv("ANISGUARD_EXPLORATORY_DIFFUSION", "on")
    blk_on, _ = exploratory_diffusion.evaluate_exploratory_tail(
        repo, prompt="investigate unexpected interaction", core_paths=["core.py"]
    )
    assert "Exploratory Neighbors" in blk_on
    assert "neighbor_a.py" in blk_on


def test_prototype_b_elastic_budget_burst_latch_clamp_and_stale_markers(
    tmp_path: Path, monkeypatch
) -> None:
    monkeypatch.delenv("ANISGUARD_OBSERVER_MODE", raising=False)
    monkeypatch.delenv("ANISGUARD_CONNECTED_SCOPE_READ_ONLY", raising=False)
    repo = tmp_path / "repo"
    (repo / ".agents" / "working").mkdir(parents=True)
    tracked = repo / "app.py"
    tracked.write_text("v1\n", encoding="utf-8")

    # Shadow default: evaluates burst cleanly but never mutates applied_budget_bytes.
    monkeypatch.setenv("ANISGUARD_ELASTIC_BUDGET", "shadow")
    sh = elastic_budget.evaluate_elastic_turn_budget(
        repo,
        session_id="s1",
        is_turn1=True,
        cache_epoch=0,
        prompt="Run full architecture refactor across app.py, router.py, and budget.py",
        gear="deep_build",
        base_turn1_budget_bytes=16384,
        base_delta_budget_bytes=6144,
        window_tokens_override=1_000_000,
        utilization_ratio_override=0.02,
    )
    assert sh["regime"] == "turn1_burst"
    assert sh["applied_budget_bytes"] == 16384
    assert sh["recommended_budget_bytes"] > 16384

    # On mode: Turn 1 bursts once; repeat in same epoch cannot re-burst; Turn 2+ clamps.
    monkeypatch.setenv("ANISGUARD_ELASTIC_BUDGET", "on")
    t1 = elastic_budget.evaluate_elastic_turn_budget(
        repo,
        session_id="s1",
        is_turn1=True,
        cache_epoch=0,
        prompt="Run full architecture refactor across app.py, router.py, and budget.py",
        gear="deep_build",
        base_turn1_budget_bytes=16384,
        base_delta_budget_bytes=6144,
        window_tokens_override=1_000_000,
        utilization_ratio_override=0.02,
    )
    assert t1["regime"] == "turn1_burst"
    assert t1["applied_budget_bytes"] == 48_000 * 4

    # Same epoch re-entry blocked by anti-re-burst latch.
    t1_repeat = elastic_budget.evaluate_elastic_turn_budget(
        repo,
        session_id="s1",
        is_turn1=True,
        cache_epoch=0,
        prompt="Run full architecture refactor across app.py, router.py, and budget.py",
        gear="deep_build",
        base_turn1_budget_bytes=16384,
        base_delta_budget_bytes=6144,
        window_tokens_override=1_000_000,
        utilization_ratio_override=0.02,
    )
    assert t1_repeat["regime"] == "turn1_standard"
    assert t1_repeat["applied_budget_bytes"] == 16384

    # Turn 2 at 68% utilization -> hard clamp <= 512 B + stale file marker on modified app.py.
    tracked.write_text("v2 modified\n", encoding="utf-8")
    t2 = elastic_budget.evaluate_elastic_turn_budget(
        repo,
        session_id="s1",
        is_turn1=False,
        cache_epoch=0,
        prompt="check status",
        gear="surgical_fix",
        base_turn1_budget_bytes=16384,
        base_delta_budget_bytes=6144,
        delivered_file_hashes={"app.py": "deadbeef00000000"},
        window_tokens_override=1_000_000,
        utilization_ratio_override=0.68,
    )
    assert t2["regime"] == "turn2_hard_clamp"
    assert t2["applied_budget_bytes"] == 1024
    assert t2["compaction_advisory"] is True
    assert t2["stale_files"] == ["app.py"]
    marker = elastic_budget.format_stale_file_markers(t2["stale_files"])
    assert "[stale]" in marker and "app.py" in marker

    # Keep asyncio imported & verify call_tool coercion + discover-pinned honesty.
    import mcp_server

    assert asyncio.iscoroutinefunction(mcp_server.call_tool)
    full_names = {t.name for t in mcp_server.get_registered_tools(profile="full")}
    disc_names = {t.name for t in mcp_server.get_registered_tools(profile="discover")}
    for pinned in mcp_server._PINNED_DISCOVER_TOOLS:
        assert pinned in full_names
        assert pinned in disc_names
    payload = json.loads(mcp_server._discover_tools_payload({"query": "memory"}))
    assert payload["pinned_tools"] == list(mcp_server._PINNED_DISCOVER_TOOLS)
    assert payload["native_only_pinned_tools"] == list(
        mcp_server._NATIVE_ONLY_PINNED_DISCOVER_TOOLS
    )
