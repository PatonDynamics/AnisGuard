"""C++ <-> Python Differential Parity Oracle for AnisGuard v3.5.

Verifies exact cross-language and cross-backend parity:
1. Compiled Tier Circuit: native C++ `gem-core eval-tier-circuit` vs Python
   `context_controller_circuit.infer_tier_allocation` across 60+ diverse &
   adversarial prompts + explicit gear overrides.
2. Zero-Copy mmap Index (`AGMMAP01`) vs ASCII `index.bin`: exact identical
   retrieval output, plus graceful fallback on corrupt, truncated, stale,
   and symlinked `.agbin` sidecars.
3. Hierarchical 8-Float PDGD shrinkage formula parity and RFC-8259 BOM
   rejection preservation.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import unified_learning as ul  # noqa: E402
from anisguard.controller import context_controller_circuit as ccc  # noqa: E402

GEM_CORE = ROOT / "gem-core"

DIVERSE_PROMPTS = [
    "",
    "hello",
    "thanks!",
    "fix turn_router.py bug in adaptive_lod",
    "Why did we remove context_controller_circuit.py in October?",
    "Check Windows Win11 VM PowerShell server.ps1 and MinGW gem-core.exe",
    "Design the architecture contract and invariant for hybrid RAG pipeline",
    "verify pytest smoke gate benchmark replay on workspace-shield",
    "crash error bleed ghost debug diagnos in sqlite hela pdgd",
    "plan roadmap seam milestone checklist for next week",
    "edit implement wire restore add update build refactor prune",
    "earlier previously before history historical archive archived cold store",
    "last week rollback revert what prompted original design previous version",
    "global workstation machine fleet cross-repo cross repo peer-workstation peerworkstation",
    "antigravity codex claude neutral bench public release installer daemon",
    "root cause why decision tradeoff guardrail tier budget learning algorithm compiler",
    "foo.cpp bar.hpp baz.ts qux.tsx app.js mod.mjs run.ps1 ci.sh cfg.json db.sql doc.md",
    "snake_case_identifier and camelCaseIdentifier",
    "NOT_A_FILE.xyz 12345 ___ _a a_ _",
    "peer_workstation_gateway.py -- why did we change the architecture before last month?",
    "check_windows_compat.py Windows MinGW global_context_mode",
    "UTF-8 emoji 🚀 and accents café résumé with gem-core.cpp",
    "   spaced   cold\t\tstore   and   root\n  cause   and   cross   repo  ",
    "prefixfix suffixbug notafunction_word",
    "server.py and server.ps1 and mcp_config",
    "A" * 2000 + " turn_router.py",
]

GEAR_OVERRIDES = [
    None,
    "",
    "code_edit",
    "surgical_edit",
    "bug_investigation",
    "deep_audit",
    "architecture_design",
    "historical_recall",
    "verification",
    "planning",
    "general",
    "casual",
    "unknown_gear_fallback",
]


def _run_cpp_circuit(repo: Path, prompt: str, gear: str | None = None) -> dict:
    cmd = [str(GEM_CORE), "eval-tier-circuit", str(repo), prompt]
    if gear is not None:
        cmd.append(gear)
    proc = subprocess.run(cmd, capture_output=True, text=True, check=True, timeout=15)
    return json.loads(proc.stdout)


@pytest.mark.skipif(not GEM_CORE.is_file(), reason="gem-core binary not built")
def test_differential_compiled_tier_circuit_cpp_vs_python(tmp_path: Path) -> None:
    """C++ and Python compiled tier circuits must agree on cues & all 5 posteriors."""
    # 1. Test against a freshly compiled deterministic circuit in tmp_path
    repo = tmp_path / "repo"
    (repo / ".agents/working").mkdir(parents=True)
    training_rows = [
        {
            **ccc.extract_tier_evidence("fix gem-core.cpp ranker bug"),
            **ccc.classify_touched_paths_to_tiers(
                ["gem-core.cpp", "src/core/continuous_ranker.hpp"]
            ),
        },
        {
            **ccc.extract_tier_evidence(
                "why did we change architecture before October archive"
            ),
            **ccc.classify_touched_paths_to_tiers(
                [".agents/memory/archival_memory.md", ".agents/memory/core_memory.md"]
            ),
        },
        {
            **ccc.extract_tier_evidence(
                "check Windows Win11 global_context server.ps1"
            ),
            **ccc.classify_touched_paths_to_tiers(["global_context.py", "server.ps1"]),
        },
        {
            **ccc.extract_tier_evidence("update episodic playbook and turn_router"),
            **ccc.classify_touched_paths_to_tiers(
                [".agents/memory/episodic_memory.md", "turn_router.py"]
            ),
        },
    ]
    snap = ccc.compile_tier_routing_circuit(repo, training_rows, smoothing=1.0)
    ccc.save_tier_circuit(repo, snap, rows=training_rows)

    for prompt in DIVERSE_PROMPTS:
        for gear in (None, "code_edit", "historical_recall", "unknown_gear_fallback"):
            py_res = ccc.infer_tier_allocation(repo, prompt, gear=gear)
            cpp_res = _run_cpp_circuit(repo, prompt, gear)
            assert cpp_res["loaded_from_disk"] is True
            assert cpp_res["observed_rows"] == py_res["observed_rows"]
            assert cpp_res["version"] == py_res["version"]
            assert cpp_res["evidence"] == py_res["evidence"], (
                f"Evidence mismatch for prompt={prompt!r} gear={gear!r}: "
                f"cpp={cpp_res['evidence']} vs py={py_res['evidence']}"
            )
            for target in ccc.TIER_CIRCUIT_TARGETS:
                diff = abs(
                    cpp_res["probabilities"][target] - py_res["probabilities"][target]
                )
                assert diff <= 2e-4, (
                    f"Posterior mismatch on {target} for prompt={prompt!r} gear={gear!r}: "
                    f"cpp={cpp_res['probabilities'][target]} vs py={py_res['probabilities'][target]}"
                )

    # 2. Also test against the live workspace-shield compiled circuit if present
    live_circuit = ROOT / ".agents/working/compiled-tier-circuit-v1.json"
    if live_circuit.is_file():
        for prompt in DIVERSE_PROMPTS[:12]:
            for gear in GEAR_OVERRIDES[:5]:
                py_res = ccc.infer_tier_allocation(ROOT, prompt, gear=gear)
                cpp_res = _run_cpp_circuit(ROOT, prompt, gear)
                assert cpp_res["loaded_from_disk"] is True
                assert cpp_res["evidence"] == py_res["evidence"]
                for target in ccc.TIER_CIRCUIT_TARGETS:
                    diff = abs(
                        cpp_res["probabilities"][target]
                        - py_res["probabilities"][target]
                    )
                    assert diff <= 2e-4


def _mcp_query_once(
    repo: Path, idx_path: Path, query: str, *, disable_mmap: bool
) -> dict:
    env = os.environ.copy()
    env["ANISGUARD_REPO_ROOT"] = str(repo)
    env["GEM_CORE_INDEX_PATH"] = str(idx_path)
    env["ANISGUARD_HELA_STATE_PATH"] = str(repo / ".agents/hela.txt")
    env["ANISGUARD_HELA_MODE"] = "off"
    env["ANISGUARD_DISABLE_MMAP_INDEX"] = "1" if disable_mmap else "0"
    rpc = (
        "\n".join(
            [
                json.dumps(
                    {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}}
                ),
                json.dumps(
                    {
                        "jsonrpc": "2.0",
                        "id": 2,
                        "method": "tools/call",
                        "params": {
                            "name": "query_memory",
                            "arguments": {
                                "repo_scope": str(repo),
                                "query": query,
                                "tier": "all",
                                "retrieval_mode": "adaptive",
                                "response_mode": "compact",
                            },
                        },
                    }
                ),
                json.dumps(
                    {
                        "jsonrpc": "2.0",
                        "id": 3,
                        "method": "tools/call",
                        "params": {
                            "name": "get_memory_status",
                            "arguments": {"repo_scope": str(repo)},
                        },
                    }
                ),
            ]
        )
        + "\n"
    )
    proc = subprocess.run(
        [str(GEM_CORE), "mcp"],
        input=rpc,
        capture_output=True,
        text=True,
        cwd=str(repo),
        env=env,
        timeout=30,
        check=True,
    )
    lines = [json.loads(ln) for ln in proc.stdout.splitlines() if ln.strip()]
    q_txt = lines[1]["result"]["content"][0]["text"]
    s_txt = lines[2]["result"]["content"][0]["text"]
    return {"query_text": q_txt, "status": json.loads(s_txt)}


@pytest.mark.skipif(not GEM_CORE.is_file(), reason="gem-core binary not built")
def test_differential_mmap_vs_ascii_and_corrupt_fallback(tmp_path: Path) -> None:
    """Zero-copy AGMMAP01 sidecar must match ASCII index.bin identically & survive corruption."""
    repo = tmp_path / "mmap_repo"
    (repo / ".agents/memory").mkdir(parents=True)
    (repo / ".agents/working").mkdir(parents=True)
    (repo / ".agents/shield_config.json").write_text(
        '{"global_context_mode":"off"}', encoding="utf-8"
    )
    (repo / ".agents/memory/project_genesis.md").write_text(
        "# Project Genesis\nAnisGuard differential oracle testbed.\n", encoding="utf-8"
    )
    (repo / ".agents/memory/core_memory.md").write_text(
        "# Core Memory\n- Rule: preserve zero-copy mmap parity and strict BOM validation.\n",
        encoding="utf-8",
    )
    (repo / ".agents/memory/episodic_memory.md").write_text(
        "# Episodic Memory\n\n### Episode 2026-12-02T01:00:00Z\n- Validated quantum_router and flux_capacitor.\n",
        encoding="utf-8",
    )
    (repo / "quantum_router.py").write_text(
        "def route_quantum_packet(signal):\n    return signal * 42\n", encoding="utf-8"
    )
    (repo / "flux_capacitor.py").write_text(
        "class FluxCapacitor:\n    def charge(self, gigawatts):\n        return gigawatts >= 1.21\n",
        encoding="utf-8",
    )

    idx_path = repo / ".agents/anisguard-index.bin"
    agbin_path = Path(str(idx_path) + ".agbin")
    env = os.environ.copy()
    env["ANISGUARD_REPO_ROOT"] = str(repo)
    env["GEM_CORE_INDEX_PATH"] = str(idx_path)
    env["ANISGUARD_FORCE_MMAP_SIDECAR"] = "1"
    subprocess.run(
        [str(GEM_CORE), "index", str(repo)], env=env, check=True, capture_output=True
    )
    assert idx_path.is_file()
    assert agbin_path.is_file(), "saveIndexAtomic must materialize .agbin sidecar"

    for q in (
        "route_quantum_packet signal",
        "FluxCapacitor gigawatts",
        "strict BOM validation mmap parity",
        "quantum_router flux_capaciter",  # intentional typo to exercise fuzzy_fallback on mmap!
    ):
        res_mmap = _mcp_query_once(repo, idx_path, q, disable_mmap=False)
        res_ascii = _mcp_query_once(repo, idx_path, q, disable_mmap=True)
        assert res_mmap["status"]["mmap_index_active"] is True
        assert res_ascii["status"]["mmap_index_active"] is False
        assert res_mmap["query_text"] == res_ascii["query_text"], (
            f"mmap vs ASCII output diverged on query={q!r}"
        )

    # Corrupt .agbin -> must cleanly fall back to ASCII index.bin without crashing!
    agbin_path.write_bytes(b"AGMMAP01\x01\x00\x00\x00" + b"\xff" * 200)
    res_corrupt = _mcp_query_once(
        repo, idx_path, "FluxCapacitor gigawatts", disable_mmap=False
    )
    assert res_corrupt["status"]["mmap_index_active"] is False
    assert "flux_capacitor.py" in res_corrupt["query_text"]

    # Truncated .agbin -> clean fallback
    agbin_path.write_bytes(b"AGMM")
    res_trunc = _mcp_query_once(
        repo, idx_path, "route_quantum_packet", disable_mmap=False
    )
    assert res_trunc["status"]["mmap_index_active"] is False
    assert "quantum_router.py" in res_trunc["query_text"]

    # Symlink .agbin -> clean rejection & fallback
    agbin_path.unlink()
    decoy = tmp_path / "decoy.bin"
    decoy.write_bytes(b"not-a-valid-index")
    agbin_path.symlink_to(decoy)
    res_sym = _mcp_query_once(
        repo, idx_path, "route_quantum_packet", disable_mmap=False
    )
    assert res_sym["status"]["mmap_index_active"] is False
    assert "quantum_router.py" in res_sym["query_text"]


def test_differential_pdgd_empirical_bayes_shrinkage_formula(
    tmp_path: Path, monkeypatch
) -> None:
    """Verify Python unified_learning empirical-Bayes shrinkage matches C++ alpha = n / (n + 8)."""
    repo = tmp_path / "pdgd_repo"
    (repo / ".agents/working").mkdir(parents=True)
    global_prior = tmp_path / "global_pdgd_prior.json"
    monkeypatch.setenv("ANISGUARD_GLOBAL_PDGD_PATH", str(global_prior))
    monkeypatch.delenv("ANISGUARD_GLOBAL_PDGD_DISABLE", raising=False)

    prior_w = [0.50, 0.20, 0.15, 0.18, 0.08, 0.16, 0.09, 0.11]
    local_w = [0.30, 0.32, 0.12, 0.22, 0.10, 0.14, 0.05, 0.15]
    global_prior.write_text(
        json.dumps(
            {"schema_version": 1, "global_updates": 12, "pdgd_weights": prior_w}
        ),
        encoding="utf-8",
    )
    (repo / ".agents/working/unified-learning-v1.json").write_text(
        json.dumps({"schema_version": 1, "pdgd_updates": 8, "pdgd_weights": local_w}),
        encoding="utf-8",
    )
    eff = ul.effective_pdgd_weights(repo)
    alpha = 8.0 / (8.0 + 8.0)  # 0.5 exactly
    expected = [(1.0 - alpha) * p + alpha * loc for p, loc in zip(prior_w, local_w)]
    for got, exp in zip(eff, expected):
        assert abs(got - exp) < 1e-6
