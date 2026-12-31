"""Wave 4 tests: Prototype A/B live wiring, GraphRAG Zero representative selection, and honest benchmark contracts."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from anisguard.core import adaptive_lod, exploratory_diffusion  # noqa: E402
from scripts import (  # noqa: E402
    eval_exploratory_prototypes,
    eval_honest_benchmark,
    ordinary_chat_context,
)

GEM_CORE = ROOT / "gem-core"


def test_wave4_prototype_a_word_boundary_and_live_wiring(
    tmp_path: Path, monkeypatch
) -> None:
    monkeypatch.delenv("ANISGUARD_EXPLORATORY_DIFFUSION", raising=False)
    monkeypatch.setenv("ANISGUARD_OBSERVER_MODE", "1")

    # Word-boundary explicit mention: "server.py" must NOT match "serverless"
    assert (
        exploratory_diffusion._has_explicit_file_mention(
            "investigate serverless routing and auth behavior", ["server.py"]
        )
        is False
    )
    assert (
        exploratory_diffusion._has_explicit_file_mention(
            "update helper in server.py and run tests", ["server.py"]
        )
        is True
    )
    assert (
        exploratory_diffusion._has_explicit_file_mention(
            "inspect server routing handler", ["server.py"]
        )
        is True
    )

    # Setup minimal graph repo to verify exclude_paths, cfg_obj, and Turn-1 negation
    repo = tmp_path / "repo"
    (repo / ".agents" / "library").mkdir(parents=True)
    for name in ("core.py", "already_shown.py", "negated_mod.py", "fresh_neighbor.py"):
        (repo / name).write_text(f"# {name}\n", encoding="utf-8")
    (repo / ".agents" / "library" / "graph-ppr-v1.tsv").write_text(
        "core.py\talready_shown.py\timports\t5.0\n"
        "core.py\tnegated_mod.py\timports\t4.0\n"
        "core.py\tfresh_neighbor.py\timports\t3.0\n",
        encoding="utf-8",
    )

    # exclude_paths prevents duplicating an already-delivered file; cfg_obj enables mode="on"
    block, dec = exploratory_diffusion.evaluate_exploratory_tail(
        repo,
        prompt="investigate cross-module wiring issue",
        core_paths=["core.py"],
        core_scores=[0.42, 0.39],
        negated_targets=["negated_mod.py"],
        exclude_paths=["already_shown.py"],
        cfg_obj={"exploratory_diffusion_mode": "on"},
    )
    tail_paths = [t["path"] for t in dec["tail"]]
    assert dec["mode"] == "on"
    assert "already_shown.py" not in tail_paths
    assert "negated_mod.py" not in tail_paths
    assert "fresh_neighbor.py" in tail_paths
    assert "fresh_neighbor.py" in block

    # Turn-1 negation is still extracted by adaptive_lod._collect_turn2_nuance_sections
    extra_t1, neg_t1 = adaptive_lod._collect_turn2_nuance_sections(
        repo,
        "fix core.py without touching negated_mod.py",
        "### Evidence: `core.py` (line 1)\n# core.py",
        is_turn1=True,
    )
    assert extra_t1 == []
    assert any("negated_mod" in n for n in neg_t1)


def test_wave4_prototype_b_burst_budget_propagation() -> None:
    # Standard Turn 1 (no elastic expansion): preserves original 10240 cap
    lod_std, out_std = ordinary_chat_context._resolve_lod_turn_budgets(
        True, True, 10240, 10240, None, None
    )
    assert lod_std == out_std == int(10240 * 0.65)

    # Burst Turn 1 (effective_budget expanded to 192000 when mode="on"):
    # LOD turn1 cap scales up to MAX_LOD_BUDGET_BYTES (32768) cleanly
    lod_burst, out_burst = ordinary_chat_context._resolve_lod_turn_budgets(
        True, True, 10240, 192000, None, None
    )
    assert lod_burst == out_burst == int(32768 * 0.65)
    assert lod_burst > lod_std


def test_wave4_honest_benchmark_suite_integrity_and_no_circular_eval() -> None:
    suite = json.loads(eval_honest_benchmark.DEFAULT_SUITE.read_text(encoding="utf-8"))
    tasks = suite.get("tasks") or []
    repos = {t["repo"] for t in tasks}
    ws_tasks = [t for t in tasks if t.get("repo") == "workspace-shield"]
    assert "workspace-shield" in repos
    assert len(ws_tasks) >= 16
    if len(repos) > 1:
        assert len(tasks) >= 30
        assert {"workspace-shield", "peer-workstation"}.issubset(repos)

    # Verify every workspace-shield target file actually exists on disk
    for t in tasks:
        if t["repo"] != "workspace-shield":
            continue
        for grp in t["relevant_groups"]:
            for rel in grp["files"]:
                assert (ROOT / rel).is_file(), f"Missing benchmark file: {rel}"

    # Verify circular graph-derived pair sampler is completely gone from eval_exploratory_prototypes
    assert not hasattr(eval_exploratory_prototypes, "_select_eval_pairs")

    # Verify benchmark self-leakage stripper removes benchmark JSON blocks
    raw = (
        "### Evidence: `evaluation/honest_assertion_benchmark_v1.json` (line 1)\n{}\n\n"
        "### Evidence: `cold_archive.py` (line 1)\ndef pack(): pass\n"
    )
    stripped = eval_honest_benchmark._strip_benchmark_self_evidence(raw)
    assert "honest_assertion_benchmark" not in stripped
    assert "cold_archive.py" in stripped


@pytest.mark.skipif(not GEM_CORE.is_file(), reason="gem-core binary not built")
def test_wave4_native_representative_selection_toggle_executes_cleanly(
    tmp_path: Path,
) -> None:
    repo = tmp_path / "repo"
    (repo / ".agents" / "memory").mkdir(parents=True)
    (repo / ".agents" / "memory" / "core_memory.md").write_text(
        "# Core Memory\n- Auth tokens validate session integrity.\n", encoding="utf-8"
    )
    (repo / "auth_impl.py").write_text(
        "def verify_session_token(tok):\n    return tok.startswith('ok_')\n"
        "def refresh_session_token(tok):\n    return tok + '_v2'\n",
        encoding="utf-8",
    )
    (repo / "auth_config.json").write_text(
        '{"session_token_ttl": 3600, "strict_validation": true}\n', encoding="utf-8"
    )
    idx = repo / ".agents" / "idx.bin"
    env = {
        **os.environ,
        "ANISGUARD_REPO_ROOT": str(repo),
        "GEM_CORE_INDEX_PATH": str(idx),
        "ANISGUARD_HELA_MODE": "off",
    }
    env.pop("ANISGUARD_OBSERVER_MODE", None)
    env.pop("ANISGUARD_CONNECTED_SCOPE_READ_ONLY", None)
    subprocess.run(
        [str(GEM_CORE), "index", str(repo)],
        cwd=repo,
        env=env,
        check=True,
        capture_output=True,
        timeout=15,
    )

    req = (
        json.dumps({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}})
        + "\n"
        + json.dumps(
            {
                "jsonrpc": "2.0",
                "id": 2,
                "method": "tools/call",
                "params": {
                    "name": "query_memory",
                    "arguments": {
                        "repo_scope": str(repo),
                        "query": "verify session token config validation",
                        "tier": "all",
                        "retrieval_mode": "adaptive",
                        "response_mode": "compact",
                    },
                },
            }
        )
        + "\n"
    )
    for flag in ("0", "1"):
        q_env = {
            **env,
            "ANISGUARD_OBSERVER_MODE": "1",
            "ANISGUARD_CONNECTED_SCOPE_READ_ONLY": "1",
            "ANISGUARD_V3_REP_SELECT": flag,
        }
        proc = subprocess.run(
            [str(GEM_CORE), "mcp"],
            input=req,
            text=True,
            capture_output=True,
            cwd=repo,
            env=q_env,
            timeout=15,
            check=True,
        )
        assert "auth_impl.py" in proc.stdout


def test_wave4_fair_multifile_tight_packing_prevents_single_file_starvation() -> None:
    block_1 = (
        "### Evidence: `scripts/hook_capture.py` (lines 1-60)\n```python\n"
        + ("def capture_line():\n    return 'capture_payload_data'\n" * 55)
        + "```"
    )
    block_2 = (
        "### Evidence: `anisguard/core/token_budget.py` (lines 1-30)\n```python\n"
        + ("def track_budget():\n    return 'budget_payload'\n" * 25)
        + "```"
    )
    block_3 = (
        "### Evidence: `anisguard/core/adaptive_lod.py` (lines 1-30)\n```python\n"
        + ("def build_lod():\n    return 'lod_payload'\n" * 25)
        + "```"
    )
    cleaned = f"{block_1}\n\n{block_2}\n\n{block_3}"
    packed = adaptive_lod._pack_evidence_blocks_lossless(cleaned, 4600)
    assert len(packed.encode("utf-8")) <= 4600
    assert "scripts/hook_capture.py" in packed
    assert "anisguard/core/token_budget.py" in packed
    assert "anisguard/core/adaptive_lod.py" in packed
    # Balanced markdown code fences after trimming
    assert packed.count("```") % 2 == 0


@pytest.mark.skipif(not GEM_CORE.is_file(), reason="gem-core binary not built")
def test_wave4_native_negation_demotes_excluded_file_and_keeps_target_first(
    tmp_path: Path,
) -> None:
    repo = tmp_path / "repo"
    (repo / ".agents" / "memory").mkdir(parents=True)
    (repo / "worktree_manager.py").write_text(
        "def isolate_git_worktree(branch):\n    return f'worktree:{branch}'\n",
        encoding="utf-8",
    )
    (repo / "phantom_handoff.py").write_text(
        "def phantom_wallet_handoff():\n    return 'phantom_wallet_handoff_swap'\n"
        * 20,
        encoding="utf-8",
    )
    (repo / "MyApp.desktop").write_text(
        "[Desktop Entry]\nName=worktree_manager isolate_git_worktree\n",
        encoding="utf-8",
    )
    idx = repo / ".agents" / "idx.bin"
    env = {
        **os.environ,
        "ANISGUARD_REPO_ROOT": str(repo),
        "GEM_CORE_INDEX_PATH": str(idx),
        "ANISGUARD_HELA_MODE": "off",
    }
    env.pop("ANISGUARD_OBSERVER_MODE", None)
    env.pop("ANISGUARD_CONNECTED_SCOPE_READ_ONLY", None)
    subprocess.run(
        [str(GEM_CORE), "index", str(repo)],
        cwd=repo,
        env=env,
        check=True,
        capture_output=True,
        timeout=15,
    )
    req = (
        json.dumps({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}})
        + "\n"
        + json.dumps(
            {
                "jsonrpc": "2.0",
                "id": 2,
                "method": "tools/call",
                "params": {
                    "name": "query_memory",
                    "arguments": {
                        "repo_scope": str(repo),
                        "query": "Inspect git worktree isolation in worktree_manager.py without modifying phantom_handoff.py",
                        "tier": "all",
                        "retrieval_mode": "adaptive",
                        "response_mode": "compact",
                    },
                },
            }
        )
        + "\n"
    )
    q_env = {
        **env,
        "ANISGUARD_OBSERVER_MODE": "1",
        "ANISGUARD_CONNECTED_SCOPE_READ_ONLY": "1",
    }
    proc = subprocess.run(
        [str(GEM_CORE), "mcp"],
        input=req,
        text=True,
        capture_output=True,
        cwd=repo,
        env=q_env,
        timeout=15,
        check=True,
    )
    raw = ""
    for line in reversed(proc.stdout.splitlines()):
        if '"id":2' in line or '"id": 2' in line:
            msg = json.loads(line)
            raw = msg["result"]["content"][0]["text"]
            break
    ranked = eval_honest_benchmark._extract_primary_evidence_paths(raw, repo)
    assert ranked, "Expected ranked evidence paths"
    assert ranked[0] == "worktree_manager.py"
    assert "MyApp.desktop" not in ranked[:2]
    assert "phantom_handoff.py" not in ranked[:1]
