"""Regression tests for Tranche 1: incremental hot-overlay, clean LOD trimming, and de-noised global recall."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from anisguard.core import (  # noqa: E402
    adaptive_lod,
    global_context,
)

GEM_CORE = REPO_ROOT / "gem-core"


def test_trim_clean_clause_preserves_words_and_backticks() -> None:
    sample = (
        "- `gem-core.cpp` + modular `src/core/*.hpp` headers "
        "(`continuous_ranker.hpp`, `graph_pagerank.hpp`, `flyhash_experiment.hpp`, "
        "`fuzzy_fallback.hpp`, `bundle_optimizer.hpp`, `mmap_index.hpp`) build the engine."
    )
    trimmed = adaptive_lod._trim_clean_clause(sample, 140)
    assert len(trimmed) <= 140
    assert trimmed.endswith("...")
    assert trimmed.count("`") % 2 == 0
    assert not trimmed.endswith("fallbac...")

    crag = "Use explicit CRAG `[LOW_CONFIDENCE]` advisory marker when support is weak."
    trimmed_crag = adaptive_lod._trim_clean_clause(crag, 30)
    assert trimmed_crag.count("`") % 2 == 0
    assert trimmed_crag.endswith("...")


def test_global_query_suppresses_meta_schema_boilerplate_on_ordinary_prompts(
    tmp_path: Path,
) -> None:
    repo = tmp_path / "repo"
    (repo / ".agents").mkdir(parents=True)
    (repo / ".agents" / "shield_config.json").write_text(
        json.dumps({"global_context_mode": "session_bootstrap"}), encoding="utf-8"
    )
    groot = tmp_path / "global_mem"
    groot.mkdir()
    (groot / "global_core.md").write_text(
        "# Global Core Memory\n\n"
        "## Scope\n\n"
        "- Never store repository source, credentials, or raw conversations.\n\n"
        "## Tier Contract\n\n"
        "- Repository tiers: core, episodic, archival under `.agents/memory`.\n"
        "- Shared tiers: global core, global episodic, global archival under this directory.\n",
        encoding="utf-8",
    )
    (groot / "global_episodic.md").write_text(
        "# Global Episodic Memory\n\n## Episodes\n\n"
        "### Global Context global-desktop-launch\n"
        "- Context-Type: workflow_preference\n"
        "- Scope: system_workflow\n"
        "- Status: active\n"
        "- Summary: Owner always launches desktop apps via Linux .desktop icons and keeps dist freshly built.\n"
        "- Observed-at: 2026-12-01T00:00:00Z\n",
        encoding="utf-8",
    )

    # Generic mention of "tiers" must NOT dump static Tier Contract boilerplate.
    noisy = global_context.query_global_tiers(
        repo,
        "why did we keep the compiled tier circuit and what does compaction lose?",
        global_root=groot,
    )
    assert "Repository tiers: core, episodic, archival" not in noisy.get("rendered", "")

    # Real workflow preference query DOES retrieve the episodic preference cleanly.
    pref = global_context.query_global_tiers(
        repo,
        "how does owner launch desktop apps via .desktop icons?",
        global_root=groot,
    )
    assert pref["status"] == "ok"
    assert "desktop icons" in pref["rendered"]

    # Explicit schema/contract query CAN still retrieve the Tier Contract bullets.
    schema = global_context.query_global_tiers(
        repo,
        "show me the global_core tier contract schema rules",
        global_root=groot,
    )
    assert schema["status"] == "ok"
    assert "Repository tiers: core, episodic, archival" in schema["rendered"]


def test_gem_core_mcp_incremental_hot_overlay_avoids_full_crawl(
    tmp_path: Path,
) -> None:
    assert GEM_CORE.is_file(), "gem-core binary must be built"
    repo = tmp_path / "ws"
    (repo / "src").mkdir(parents=True)
    (repo / ".agents").mkdir(parents=True)
    (repo / "src" / "alpha.py").write_text(
        "def alpha_initial_fn():\n    return 'initial_only_sentinel'\n",
        encoding="utf-8",
    )
    (repo / "src" / "beta.py").write_text(
        "def beta_keep_fn():\n    return 'beta_stable_sentinel'\n",
        encoding="utf-8",
    )

    idx_path = repo / ".agents" / "anisguard-antigravity-index.bin"
    idx_env = dict(os.environ)
    idx_env["ANISGUARD_REPO_ROOT"] = str(repo)
    idx_env["GEM_CORE_INDEX_PATH"] = str(idx_path)
    idx_env["ANISGUARD_HELA_MODE"] = "read_only"
    idx_env["ANISGUARD_GLOBAL_PDGD_DISABLE"] = "1"
    idx_env["ANISGUARD_FORCE_MMAP_SIDECAR"] = "1"
    idx_env.pop("ANISGUARD_OBSERVER_MODE", None)
    idx_env.pop("ANISGUARD_CONNECTED_SCOPE_READ_ONLY", None)

    idx_proc = subprocess.run(
        [str(GEM_CORE), "index", str(repo)],
        env=idx_env,
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )
    assert idx_proc.returncode == 0, idx_proc.stderr
    assert Path(f"{idx_path}.agbin").is_file()

    # Edit alpha.py AFTER indexing without rebuilding index.bin!
    (repo / "src" / "alpha.py").write_text(
        "def alpha_patched_fn():\n    return 'patched_hot_overlay_sentinel'\n",
        encoding="utf-8",
    )

    env = dict(idx_env)
    env["ANISGUARD_OBSERVER_MODE"] = "1"

    reqs = [
        {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "initialize",
            "params": {
                "protocolVersion": "2024-11-05",
                "capabilities": {},
                "clientInfo": {"name": "test-hot-overlay", "version": "1.0"},
            },
        },
        {
            "jsonrpc": "2.0",
            "id": 2,
            "method": "tools/call",
            "params": {
                "name": "query_memory",
                "arguments": {
                    "repo_scope": str(repo),
                    "query": "patched_hot_overlay_sentinel alpha_patched_fn",
                    "tier": "all",
                    "retrieval_mode": "adaptive",
                    "response_mode": "compact",
                },
            },
        },
    ]
    mcp_proc = subprocess.run(
        [str(GEM_CORE), "mcp"],
        input="\n".join(json.dumps(r) for r in reqs) + "\n",
        env=env,
        capture_output=True,
        text=True,
        timeout=15,
        check=False,
    )
    assert mcp_proc.returncode == 0
    # Must serve via incremental hot-overlay — ZERO full repo crawl!
    assert "Crawling:" not in mcp_proc.stderr
    assert "patched_hot_overlay_sentinel" in mcp_proc.stdout
    assert "initial_only_sentinel" not in mcp_proc.stdout
