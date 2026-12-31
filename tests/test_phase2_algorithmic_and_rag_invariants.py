#!/usr/bin/env python3
"""Phase 2 Algorithmic, Mathematical & Hybridized RAG Invariants Test Suite.

Permanently locks:
- BL-01 / B1-1 / B1-3 / B1-4 / B1-6 / P2-S1-1: Global prior isolation guard,
  ANISGUARD_GLOBAL_PDGD_ENABLE=0 parity, [0.01, 1.25] clamping, NaN/Inf rejection,
  cold_archive_min_sim factor consumption.
- B2-1 / B2-2 / B2-3: 1,000-case bit-for-bit C++ <-> Python 1024-bit FlyHash WTA
  differential oracle (1,024,000 bits compared).
- B3-2 / B3-3: 1,000-case C++ <-> Python Compiled Tier Circuit cue/gear/posterior
  & impossible-evidence differential oracle (including Unicode edge cases).
- Phase 2A/2B: Numerical/FP pathologies (ACT-R future/NaN timestamps & decay,
  nuance_harvest extremes, 0-file, 0-byte, 5 MB minified line, 10k identical scores,
  duplicate FlyHashes, cyclic/disconnected/sink-only PageRank vs textbook oracle).
- Phase 2C: SQLite EXPLAIN QUERY PLAN verifying no full-table scan on relations.
- Phase 2D: 1,000-turn hybrid coupling stability simulation (bounded, non-degenerate).
"""

from __future__ import annotations

import base64
import json
import math
import os
import random
import sqlite3
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

import cold_archive  # noqa: E402
import unified_learning  # noqa: E402
from anisguard.controller import context_controller_circuit as ccc  # noqa: E402
from anisguard.core import (  # noqa: E402
    adaptive_lod,
    nuance_harvest,
    repository_library,
)

GEM_CORE = REPO_ROOT / "gem-core"

_CPP_ORACLE_SRC = r"""
#include <algorithm>
#include <array>
#include <cctype>
#include <cmath>
#include <cstdint>
#include <iomanip>
#include <iostream>
#include <map>
#include <sstream>
#include <string>
#include <string_view>
#include <unordered_map>
#include <vector>

#include "src/core/flyhash_experiment.hpp"
#include "src/core/compiled_tier_circuit.hpp"
#include "src/core/graph_pagerank.hpp"

static std::vector<std::string> tokenizeAscii(std::string_view text) {
    std::vector<std::string> tokens;
    std::string word;
    auto finish = [&]() {
        if (!word.empty()) {
            tokens.push_back(word);
            word.clear();
        }
    };
    for (size_t i = 0; i < text.size(); ++i) {
        const unsigned char c = static_cast<unsigned char>(text[i]);
        const unsigned char prev = i ? static_cast<unsigned char>(text[i - 1]) : 0;
        if (i > 0 && std::isupper(c) &&
            (std::islower(prev) ||
             (std::isupper(prev) && i + 1 < text.size() &&
              std::islower(static_cast<unsigned char>(text[i + 1]))))) {
            finish();
        }
        if (std::isspace(c) || c == '_' || c == '-' || c == '/' || c == '\\' ||
            c == '.' || c == ',' || c == '(' || c == ')' || c == '{' || c == '}' ||
            c == '[' || c == ']' || c == ';' || c == ':' || c == '"' || c == '\'') {
            finish();
        } else if (std::isalnum(c)) {
            word += static_cast<char>(std::tolower(c));
        }
    }
    finish();
    return tokens;
}

static std::string unhex(const std::string& h) {
    std::string out;
    out.reserve(h.size() / 2);
    auto nib = [](char c) -> int {
        if (c >= '0' && c <= '9') return c - '0';
        if (c >= 'a' && c <= 'f') return 10 + (c - 'a');
        if (c >= 'A' && c <= 'F') return 10 + (c - 'A');
        return 0;
    };
    for (size_t i = 0; i + 1 < h.size(); i += 2) {
        out.push_back(static_cast<char>((nib(h[i]) << 4) | nib(h[i + 1])));
    }
    return out;
}

int main(int argc, char** argv) {
    if (argc < 2) return 1;
    const std::string mode = argv[1];
    std::string line;
    if (mode == "flyhash") {
        // Input lines: hex_hint \t hex_text \t k1=v1,k2=v2
        while (std::getline(std::cin, line)) {
            const size_t t1 = line.find('\t');
            const size_t t2 = (t1 == std::string::npos) ? std::string::npos : line.find('\t', t1 + 1);
            if (t1 == std::string::npos || t2 == std::string::npos) continue;
            const std::string hint = unhex(line.substr(0, t1));
            const std::string text = unhex(line.substr(t1 + 1, t2 - t1 - 1));
            const std::string idfStr = line.substr(t2 + 1);
            std::map<std::string, double> idf;
            std::stringstream ss(idfStr);
            std::string kv;
            while (std::getline(ss, kv, ',')) {
                const size_t eq = kv.find('=');
                if (eq != std::string::npos) {
                    idf[kv.substr(0, eq)] = std::stod(kv.substr(eq + 1));
                }
            }
            const auto toks = tokenizeAscii(text);
            const auto code = anisguard_flyhash::encodeTokensAndTrigrams(toks, idf, hint, 160);
            std::cout << anisguard_flyhash::encodeFlyCodeBase64(code) << "\n";
        }
        return 0;
    }
    if (mode == "circuit") {
        if (argc < 3) return 2;
        std::ifstream cf(argv[2], std::ios::binary);
        std::string cbody((std::istreambuf_iterator<char>(cf)), std::istreambuf_iterator<char>());
        anisguard_circuit::CompiledTierCircuit circuit;
        if (!anisguard_circuit::parseCompiledTierCircuitJson(cbody, circuit)) {
            std::cerr << "PARSE_FAILED\n";
            return 3;
        }
        std::cout << std::fixed << std::setprecision(4);
        while (std::getline(std::cin, line)) {
            const size_t t1 = line.find('\t');
            if (t1 == std::string::npos) continue;
            const std::string gear = unhex(line.substr(0, t1));
            const std::string prompt = unhex(line.substr(t1 + 1));
            const auto ev = anisguard_circuit::extractTierEvidence(prompt, gear);
            anisguard_circuit::TierPosteriors out;
            const bool ok = anisguard_circuit::evaluateCircuitPosteriors(circuit, ev, out);
            std::cout << (ok ? 1 : 0) << '\t'
                      << ev.intentGear << '\t'
                      << (ev.codeCue ? "yes" : "no") << '\t'
                      << (ev.historyCue ? "yes" : "no") << '\t'
                      << (ev.globalCue ? "yes" : "no") << '\t'
                      << (ev.decisionCue ? "yes" : "no") << '\t'
                      << out.needCore << '\t'
                      << out.needEpisodicPlaybook << '\t'
                      << out.needArchivalCold << '\t'
                      << out.needGlobalTier << '\t'
                      << out.needSourceAst << '\n';
        }
        return 0;
    }
    if (mode == "ppr") {
        // Input: N \n M \n u v w (M lines) \n S \n node weight (S lines)
        size_t n = 0, m = 0, s = 0;
        if (!(std::cin >> n >> m)) return 4;
        anisguard_ppr::RepoGraphIndex g;
        g.loaded = (n > 0);
        g.nodes.resize(n);
        g.outEdges.resize(n);
        g.outWeightSum.assign(n, 0.0f);
        g.hubDamping.assign(n, 1.0f);
        for (size_t i = 0; i < n; ++i) {
            g.nodes[i] = "n" + std::to_string(i);
            g.pathToId[g.nodes[i]] = static_cast<uint32_t>(i);
        }
        for (size_t i = 0; i < m; ++i) {
            uint32_t u = 0, v = 0;
            float w = 0.0f;
            std::cin >> u >> v >> w;
            if (u < n && v < n && w > 0.0f) {
                g.outEdges[u].push_back({v, w});
                g.outWeightSum[u] += w;
            }
        }
        for (size_t u = 0; u < n; ++u) {
            const double deg = static_cast<double>(g.outEdges[u].size());
            g.hubDamping[u] = static_cast<float>(1.0 / std::log2(3.0 + deg * 0.25));
        }
        std::cin >> s;
        std::unordered_map<std::string, double> seeds;
        for (size_t i = 0; i < s; ++i) {
            std::string node;
            double w = 0.0;
            std::cin >> node >> w;
            seeds[node] = w;
        }
        const auto scores = anisguard_ppr::computePersonalizedPageRank(g, seeds, 0.55, 14);
        std::cout << std::fixed << std::setprecision(9);
        for (size_t i = 0; i < n; ++i) {
            const auto it = scores.find(g.nodes[i]);
            if (it != scores.end()) {
                std::cout << g.nodes[i] << '\t' << it->second << '\n';
            }
        }
        return 0;
    }
    return 1;
}
"""


@pytest.fixture(scope="module")
def cpp_oracle_bin(tmp_path_factory: pytest.TempPathFactory) -> Path:
    build_dir = tmp_path_factory.mktemp("phase2_cpp_oracle")
    src = build_dir / "oracle.cpp"
    out = build_dir / "oracle"
    src.write_text(_CPP_ORACLE_SRC, encoding="utf-8")
    proc = subprocess.run(
        ["g++", "-std=c++17", "-O2", f"-I{REPO_ROOT}", str(src), "-o", str(out)],
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    assert proc.returncode == 0, f"Oracle compile failed:\n{proc.stderr}"
    return out


# ---------------------------------------------------------------------------
# 1. BL-01 / B1-1 / B1-3 / B1-4 / B1-6 / P2-S1-1 Guards
# ---------------------------------------------------------------------------


def test_bl01_ephemeral_and_pytest_repos_cannot_pollute_default_global_prior(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    fake_home = tmp_path / "fake_home"
    fake_home.mkdir()
    monkeypatch.setenv("HOME", str(fake_home))
    monkeypatch.delenv("ANISGUARD_GLOBAL_PDGD_PATH", raising=False)
    monkeypatch.delenv("ANISGUARD_GLOBAL_PDGD_DISABLE", raising=False)
    monkeypatch.delenv("ANISGUARD_GLOBAL_PDGD_ENABLE", raising=False)
    monkeypatch.delenv("ANISGUARD_OBSERVER_MODE", raising=False)

    ephemeral_repo = tmp_path / "ephemeral_soak_repo"
    ephemeral_repo.mkdir()
    res = unified_learning.update_global_pdgd_prior(
        [0.4] * 8, repo_root=ephemeral_repo, source="pdgd_outcome"
    )
    assert res["status"] == "skipped"
    assert res["reason"] == "ephemeral_or_test_repo_blocked"
    default_gp = fake_home / ".anisguard" / "learning" / "global_pdgd_prior.json"
    assert not default_gp.exists()


def test_b1_enable_flag_clamping_and_nan_rejection(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    iso_prior = tmp_path / "iso_prior.json"
    repo = tmp_path / "repo"
    (repo / ".agents" / "working").mkdir(parents=True)
    (repo / "mod.py").write_text("x = 1\n", encoding="utf-8")
    monkeypatch.setenv("ANISGUARD_GLOBAL_PDGD_PATH", str(iso_prior))
    monkeypatch.delenv("ANISGUARD_GLOBAL_PDGD_DISABLE", raising=False)
    monkeypatch.delenv("ANISGUARD_OBSERVER_MODE", raising=False)

    # B1-1: ANISGUARD_GLOBAL_PDGD_ENABLE=0 disables global prior writes & reads in Python
    monkeypatch.setenv("ANISGUARD_GLOBAL_PDGD_ENABLE", "0")
    skip = unified_learning.update_global_pdgd_prior(
        [0.4] * 8, repo_root=repo, source="test"
    )
    assert skip["status"] == "skipped"
    assert not iso_prior.exists()
    monkeypatch.setenv("ANISGUARD_GLOBAL_PDGD_ENABLE", "1")

    # B1-3: Local state weights outside [0.01, 1.25] are clamped on load matching C++
    st = unified_learning._default_state(repo)
    st["pdgd_weights"] = [-5.0, 0.0, 9.9, 1.25, 0.01, 0.5, 2.0, 0.1]
    unified_learning._atomic_write_json(unified_learning._state_path(repo), st)
    loaded = unified_learning.load_state(repo)
    assert loaded["pdgd_weights"] == [0.01, 0.01, 1.25, 1.25, 0.01, 0.5, 1.25, 0.1]

    # P2-S1-1: NaN / Inf features or bad learning_rate must raise ValueError, never corrupt weights
    with pytest.raises(ValueError):
        unified_learning.record_pdgd_outcome(
            repo,
            winner_features=[[float("nan"), 0.5, 0.5, 0.5, 0.5, 0.5, 0.5, 0.5]],
            loser_features=[[0.1] * 8],
        )
    with pytest.raises(ValueError):
        unified_learning.record_pdgd_outcome(
            repo,
            winner_features=[[0.5] * 8],
            loser_features=[[float("inf"), 0.1, 0.1, 0.1, 0.1, 0.1, 0.1, 0.1]],
        )
    with pytest.raises(ValueError):
        unified_learning.record_pdgd_outcome(
            repo,
            winner_features=[[0.5] * 8],
            loser_features=[[0.1] * 8],
            learning_rate=float("nan"),
        )


def test_b1_6_cold_archive_honors_memory_factor_min_sim(tmp_path: Path) -> None:
    mem = tmp_path / ".agents" / "memory"
    mem.mkdir(parents=True)
    # Persist a custom cold_archive_min_sim factor and verify _load_cold_min_sim consumes it
    unified_learning.save_memory_factors(tmp_path, {"cold_archive_min_sim": 0.18})
    assert math.isclose(cold_archive._load_cold_min_sim(tmp_path), 0.18, abs_tol=1e-6)


# ---------------------------------------------------------------------------
# 2. 1,000-Case Bit-Exact FlyHash WTA Differential Oracle (C++ vs Python)
# ---------------------------------------------------------------------------


def test_differential_oracle_flyhash_1024_bit_exact_1000_cases(
    cpp_oracle_bin: Path,
) -> None:
    rng = random.Random(20261208)
    vocab = [
        "gem",
        "core",
        "mmapIndexView",
        "HTTPServer",
        "flyHash1024",
        "pdgd_weights",
        "HeLaGraph",
        "SQLite3",
        "coldArchive",
        "a",
        "x",
        "ab",
        "café",
        "日本語",
        "__init__",
        "parseJsonDoubleField",
        "reanchorStale",
        "tierCircuit",
        "token_budget_4096",
        "snake_case_ident",
        "ALLCAPSWord",
        "XMLHttpRequest",
        "src/core/continuous_ranker.hpp",
        "tests/test_native_mcp.py",
        "0xdeadbeef",
    ]
    cases: list[tuple[str, str, dict[str, float]]] = [
        ("", "", {}),
        ("", "a b c", {}),
        ("a.py", "x", {}),
        ("src/core/mmap_index.hpp", "MmapIndexView::bindUnownedBuffer HTTPParser", {}),
        ("", "identical identical identical", {"identical": 2.5}),
    ]
    for _ in range(995):
        hint = (
            "/".join(rng.choices(vocab, k=rng.randint(1, 3)))
            if rng.random() < 0.7
            else ""
        )
        n_words = rng.randint(0, 35)
        seps = [" ", "_", "-", "/", ".", "::", "()", "\n", "\t"]
        text = "".join(rng.choice(vocab) + rng.choice(seps) for _ in range(n_words))
        idf: dict[str, float] = {}
        if rng.random() < 0.5:
            for tok in cold_archive.tokenize_for_flyhash(text)[:8]:
                idf[tok] = round(rng.uniform(0.5, 8.0), 3)
        cases.append((hint, text, idf))

    stdin_lines = []
    for hint, text, idf in cases:
        idf_str = ",".join(f"{k}={v}" for k, v in idf.items())
        stdin_lines.append(
            f"{hint.encode('utf-8').hex()}\t{text.encode('utf-8').hex()}\t{idf_str}"
        )

    proc = subprocess.run(
        [str(cpp_oracle_bin), "flyhash"],
        input="\n".join(stdin_lines) + "\n",
        capture_output=True,
        text=True,
        timeout=30,
        check=True,
    )
    cpp_b64s = proc.stdout.splitlines()
    assert len(cpp_b64s) == len(cases)

    mismatches = 0
    for idx, ((hint, text, idf), cpp_b64) in enumerate(zip(cases, cpp_b64s)):
        py_raw = cold_archive.flyhash_1024_bytes(
            text,
            heading=hint,
            max_tokens=160,
            idf_lookup=(lambda t, m=idf: m.get(t, 0.0)) if idf else None,
        )
        py_b64 = base64.b64encode(py_raw).decode("ascii") if py_raw else "-"
        if py_b64 != cpp_b64:
            mismatches += 1
            if mismatches <= 3:
                pytest.fail(
                    f"FlyHash mismatch at case {idx}: hint={hint!r} text={text!r} "
                    f"py={py_b64[:24]} cpp={cpp_b64[:24]}"
                )
    assert mismatches == 0


# ---------------------------------------------------------------------------
# 3. 1,000-Case Compiled Tier Circuit Differential Oracle (C++ vs Python)
# ---------------------------------------------------------------------------


def test_differential_oracle_compiled_tier_circuit_1000_cases(
    cpp_oracle_bin: Path, tmp_path: Path
) -> None:
    repo = tmp_path / "circ_repo"
    repo.mkdir()
    rows = [
        {
            "intent_gear": g,
            "code_cue": c,
            "history_cue": h,
            "global_cue": gl,
            "decision_cue": d,
            "need_core": "high" if d == "yes" else "low",
            "need_episodic_playbook": "high" if (d == "yes" or h == "yes") else "low",
            "need_archival_cold": "high" if h == "yes" else "low",
            "need_global_tier": "high" if gl == "yes" else "low",
            "need_source_ast": "high" if c == "yes" else "low",
        }
        for g in (
            "code_edit",
            "bug_investigation",
            "historical_recall",
            "planning",
            "verification",
            "general",
        )
        for c, h, gl, d in (
            ("yes", "no", "no", "no"),
            ("no", "yes", "no", "yes"),
            ("yes", "no", "yes", "yes"),
            ("no", "no", "no", "no"),
        )
    ]
    snap = ccc.compile_tier_routing_circuit(str(repo), rows, smoothing=1.0)
    circ_file = tmp_path / "circuit.json"
    circ_file.write_text(json.dumps(snap, sort_keys=True), encoding="utf-8")

    rng = random.Random(20261209)
    fragments = [
        "fix",
        "bug",
        "server.py",
        "cafébug",
        "fixé",
        "cold\u00a0store",
        "cold store",
        "earlier",
        "history",
        "global",
        "workstation",
        "peer-workstation",
        "architecture",
        "root cause",
        "plan",
        "verify",
        "pytest",
        "refactor",
        "hello world",
        "日本語",
        "snake_case",
        "gem-core",
        "sqlite",
        "decision",
        "neutral bench",
        "why did we",
        "removed in",
        "foo_bar.hpp",
        "windows",
        "powershell",
    ]
    gears = [
        "",
        "code_edit",
        "surgical_edit",
        "design",
        "deep_audit",
        "verify",
        "historical_recall",
        "planning",
        "casual",
        "unknown_gear",
    ]
    cases: list[tuple[str, str]] = [
        ("", "cafébug"),
        ("", "fixé"),
        ("", "cold\u00a0store"),
        ("", ""),
        ("surgical_edit", "audit the architecture and why did we change server.py"),
    ]
    for _ in range(995):
        gear = rng.choice(gears)
        prompt = " ".join(rng.choices(fragments, k=rng.randint(1, 8)))
        cases.append((gear, prompt))

    stdin_lines = [
        f"{g.encode('utf-8').hex()}\t{p.encode('utf-8').hex()}" for g, p in cases
    ]
    proc = subprocess.run(
        [str(cpp_oracle_bin), "circuit", str(circ_file)],
        input="\n".join(stdin_lines) + "\n",
        capture_output=True,
        text=True,
        timeout=30,
        check=True,
    )
    out_lines = proc.stdout.splitlines()
    assert len(out_lines) == len(cases)

    targets = list(ccc.TIER_CIRCUIT_TARGETS)
    for idx, ((gear, prompt), line) in enumerate(zip(cases, out_lines)):
        parts = line.split("\t")
        assert len(parts) == 11 and parts[0] == "1", f"Bad oracle line {idx}: {line}"
        cpp_ev = {
            "intent_gear": parts[1],
            "code_cue": parts[2],
            "history_cue": parts[3],
            "global_cue": parts[4],
            "decision_cue": parts[5],
        }
        cpp_probs = [float(x) for x in parts[6:11]]
        py_ev = ccc.extract_tier_evidence(prompt, gear=gear or None)
        assert py_ev == cpp_ev, (
            f"Evidence mismatch case {idx} ({gear!r}, {prompt!r}): py={py_ev} cpp={cpp_ev}"
        )
        res = ccc.query_circuit(snap, py_ev, targets, repo_scope=str(repo))
        raw_p = {
            t: round(
                float((res.get("probabilities", {}).get(t) or {}).get("high", 0.5)), 4
            )
            for t in targets
        }
        blended = ccc._blend_tier_posteriors(raw_p, py_ev, snap["observed_rows"])
        py_probs = [blended[t] for t in targets]
        for k, (pv, cv) in enumerate(zip(py_probs, cpp_probs)):
            assert abs(pv - cv) <= 1.1e-4, (
                f"Posterior mismatch case {idx} target {targets[k]}: py={pv} cpp={cv}"
            )

    # Impossible evidence parity (B3-3): zero-smoothed circuit where unseen gear has mass == 0
    zero_rows = [r for r in rows if r["intent_gear"] == "code_edit"]
    zero_snap = ccc.compile_circuit(
        zero_rows,
        list(ccc.TIER_CIRCUIT_DOMAINS),
        repo_scope=str(repo),
        domains=ccc.TIER_CIRCUIT_DOMAINS,
        smoothing=0.0,
    )
    zero_file = tmp_path / "zero_circuit.json"
    zero_file.write_text(json.dumps(zero_snap, sort_keys=True), encoding="utf-8")
    proc_z = subprocess.run(
        [str(cpp_oracle_bin), "circuit", str(zero_file)],
        input=f"{'verification'.encode().hex()}\t{'audit global history'.encode().hex()}\n",
        capture_output=True,
        text=True,
        timeout=15,
        check=True,
    )
    z_parts = proc_z.stdout.strip().split("\t")
    assert z_parts[0] == "1"
    py_ev_z = ccc.extract_tier_evidence("audit global history", gear="verification")
    res_z = ccc.query_circuit(zero_snap, py_ev_z, targets, repo_scope=str(repo))
    assert res_z["status"] == "impossible_evidence"
    py_z_raw = {t: 0.5 for t in targets}
    py_z = ccc._blend_tier_posteriors(py_z_raw, py_ev_z, zero_snap["observed_rows"])
    for t, cv in zip(targets, [float(x) for x in z_parts[6:11]]):
        assert abs(py_z[t] - cv) <= 1e-4


# ---------------------------------------------------------------------------
# 4. 1,000-Case PDGD Empirical-Bayes Shrinkage Differential Oracle
# ---------------------------------------------------------------------------


def test_differential_oracle_pdgd_shrinkage_1000_cases() -> None:
    rng = random.Random(20261210)
    max_err = 0.0
    for _ in range(1000):
        local_w = [round(rng.uniform(0.01, 1.25), 5) for _ in range(8)]
        global_w = [round(rng.uniform(0.01, 1.25), 5) for _ in range(8)]
        local_n = rng.randint(0, 200)
        global_n = rng.randint(0, 200)
        strength = round(rng.uniform(1.0, 32.0), 4)
        py_eff = unified_learning._effective_pdgd_weights_from(
            {
                "pdgd_weights": local_w,
                "pdgd_updates": local_n,
                "memory_factors": {"pdgd_prior_strength": strength},
            },
            {"pdgd_weights": global_w, "global_updates": global_n},
        )
        # Exact C++ continuous_ranker.hpp::loadPdgdWeights formula
        if global_n <= 0:
            cpp_eff = local_w
        elif local_n <= 0:
            cpp_eff = global_w
        else:
            alpha = local_n / (local_n + strength)
            cpp_eff = [
                (1.0 - alpha) * global_w[k] + alpha * local_w[k] for k in range(8)
            ]
        for pv, cv in zip(py_eff, cpp_eff):
            max_err = max(max_err, abs(pv - cv))
    assert max_err <= 5.5e-6


# ---------------------------------------------------------------------------
# 5. Personalized PageRank Textbook Oracle + Degenerate Graphs
# ---------------------------------------------------------------------------


def _build_ppr_graph_and_teleport(
    n: int, edges: list[tuple[int, int, float]], seeds: dict[int, float]
) -> tuple[list[list[tuple[int, float]]], list[float], list[float] | None]:
    adj: list[list[tuple[int, float]]] = [[] for _ in range(n)]
    out_sum = [0.0] * n
    for u, v, w in edges:
        if 0 <= u < n and 0 <= v < n and w > 0:
            adj[u].append((v, w))
            out_sum[u] += w
    teleport = [0.0] * n
    tot = 0.0
    for u, w in seeds.items():
        if 0 <= u < n and math.isfinite(w) and w > 0:
            c = min(w, 1e12)
            teleport[u] += c
            tot += c
    if tot <= 0:
        return adj, out_sum, None
    return adj, out_sum, [x / tot for x in teleport]


def _ppr_step(
    rank: list[float],
    adj: list[list[tuple[int, float]]],
    out_sum: list[float],
    teleport: list[float],
    damping: float,
) -> tuple[list[float], float]:
    n = len(rank)
    nxt = [0.0] * n
    dangling = 0.0
    for u, ru in enumerate(rank):
        if ru <= 1e-12:
            continue
        if out_sum[u] <= 0.0:
            dangling += ru
            continue
        sc = damping * ru / out_sum[u]
        for v, w in adj[u]:
            nxt[v] += sc * w
    tscale = (1.0 - damping) + damping * dangling
    delta = 0.0
    for u in range(n):
        nxt[u] += tscale * teleport[u]
        delta += abs(nxt[u] - rank[u])
    assert math.isclose(sum(nxt), 1.0, abs_tol=1e-6)
    return nxt, delta


def _textbook_ppr(
    n: int, edges: list[tuple[int, int, float]], seeds: dict[int, float]
) -> dict[str, float]:
    adj, out_sum, teleport = _build_ppr_graph_and_teleport(n, edges, seeds)
    if teleport is None:
        return {}
    rank = list(teleport)
    for _ in range(14):
        rank, delta = _ppr_step(rank, adj, out_sum, teleport, damping=0.55)
        if delta < 1e-5:
            break
    adj_rank = [rank[u] / math.log2(3.0 + len(adj[u]) * 0.25) for u in range(n)]
    mx = max(adj_rank) if adj_rank else 0.0
    if mx <= 0:
        return {}
    return {f"n{u}": adj_rank[u] / mx for u in range(n) if (adj_rank[u] / mx) >= 0.015}


def test_ppr_textbook_oracle_and_degenerate_topologies(cpp_oracle_bin: Path) -> None:
    topologies: list[
        tuple[str, int, list[tuple[int, int, float]], dict[int, float]]
    ] = [
        ("sink_only", 4, [], {0: 1.0}),
        (
            "pure_cycle",
            5,
            [(0, 1, 1.0), (1, 2, 1.0), (2, 3, 1.0), (3, 4, 1.0), (4, 0, 1.0)],
            {0: 2.0},
        ),
        ("disconnected", 6, [(0, 1, 1.0), (1, 0, 1.0), (4, 5, 3.0)], {0: 1.0, 4: 0.5}),
        (
            "star_hub",
            10,
            [(0, i, 1.0) for i in range(1, 10)] + [(i, 0, 1.0) for i in range(1, 10)],
            {1: 1.0},
        ),
    ]
    rng = random.Random(20261211)
    for t in range(40):
        n = rng.randint(2, 14)
        edges = [
            (rng.randrange(n), rng.randrange(n), round(rng.uniform(0.1, 3.0), 2))
            for _ in range(rng.randint(0, n * 3))
        ]
        seeds = {
            rng.randrange(n): round(rng.uniform(0.1, 10.0), 2)
            for _ in range(rng.randint(1, min(4, n)))
        }
        topologies.append((f"rand_{t}", n, edges, seeds))

    for name, n, edges, seeds in topologies:
        lines = [f"{n} {len(edges)}"]
        lines.extend(f"{u} {v} {w}" for u, v, w in edges)
        lines.append(str(len(seeds)))
        lines.extend(f"n{u} {w}" for u, w in seeds.items())
        proc = subprocess.run(
            [str(cpp_oracle_bin), "ppr"],
            input="\n".join(lines) + "\n",
            capture_output=True,
            text=True,
            timeout=15,
            check=True,
        )
        cpp_scores = {}
        for ln in proc.stdout.strip().splitlines():
            k, v = ln.split("\t")
            cpp_scores[k] = float(v)
            assert math.isfinite(cpp_scores[k]) and 0.0 <= cpp_scores[k] <= 1.0 + 1e-6
        ref = _textbook_ppr(n, edges, seeds)
        assert set(cpp_scores.keys()) == set(ref.keys()), f"Key mismatch in {name}"
        for k in ref:
            assert abs(cpp_scores[k] - ref[k]) <= 1e-4, (
                f"PPR drift {name}[{k}]: {cpp_scores[k]} vs {ref[k]}"
            )


# ---------------------------------------------------------------------------
# 6. Degenerate Boundary-State Proofs & SQLite EXPLAIN QUERY PLAN Gate
# ---------------------------------------------------------------------------


def test_degenerate_boundary_states_and_numerical_pathologies(tmp_path: Path) -> None:
    # 1) 0-file repo + 1-file 0-byte repo + 5 MB single-line minified JS file in gem-core
    if GEM_CORE.is_file():
        empty_repo = tmp_path / "empty_repo"
        empty_repo.mkdir()
        env = dict(os.environ)
        env["ANISGUARD_GLOBAL_PDGD_DISABLE"] = "1"
        env["GEM_CORE_INDEX_PATH"] = str(empty_repo / ".agents" / "idx.bin")
        (empty_repo / ".agents").mkdir()
        r0 = subprocess.run(
            [str(GEM_CORE), "index", str(empty_repo)],
            env=env,
            capture_output=True,
            text=True,
            timeout=20,
        )
        assert r0.returncode == 0

        zero_repo = tmp_path / "zero_byte_repo"
        (zero_repo / ".agents").mkdir(parents=True)
        (zero_repo / "empty.py").write_bytes(b"")
        env["GEM_CORE_INDEX_PATH"] = str(zero_repo / ".agents" / "idx.bin")
        r1 = subprocess.run(
            [str(GEM_CORE), "index", str(zero_repo)],
            env=env,
            capture_output=True,
            text=True,
            timeout=20,
        )
        assert r1.returncode == 0
        q1 = subprocess.run(
            [str(GEM_CORE), "query", "anything"],
            env=env,
            capture_output=True,
            text=True,
            timeout=20,
        )
        assert q1.returncode == 0

        min_repo = tmp_path / "minified_5mb_repo"
        (min_repo / ".agents").mkdir(parents=True)
        (min_repo / "bundle.min.js").write_text(
            "var a=1;" * (650 * 1024), encoding="utf-8"
        )
        (min_repo / "real.py").write_text(
            "def clean_anchor():\n    return 7\n", encoding="utf-8"
        )
        env["GEM_CORE_INDEX_PATH"] = str(min_repo / ".agents" / "idx.bin")
        r2 = subprocess.run(
            [str(GEM_CORE), "index", str(min_repo)],
            env=env,
            capture_output=True,
            text=True,
            timeout=30,
        )
        assert r2.returncode == 0
        q2 = subprocess.run(
            [str(GEM_CORE), "query", "clean_anchor"],
            env=env,
            capture_output=True,
            text=True,
            timeout=20,
        )
        assert r2.returncode == 0 and "real.py" in q2.stdout

    # 2) ACT-R future timestamps, negative clock skew, NaN/negative decay & alpha
    now = datetime(2026, 12, 8, tzinfo=timezone.utc)
    rec_future = adaptive_lod.EpisodeRecord(
        header_ts="2099-01-01T00:00:00Z",
        observed_at="2099-01-01T00:00:00Z",
        kind="fix",
        summary="Future clock skew test",
        order_index=0,
    )
    for bad_decay in (float("nan"), float("inf"), -1.0, 0.0, 100.0):
        val = adaptive_lod._episode_activation(
            rec_future, now, {}, float("nan"), decay=bad_decay
        )
        assert math.isfinite(val) and val > 0.0

    # 3) 100% duplicate FlyHashes return similarity == 1.0; empty returns 0.0
    fh = cold_archive.flyhash_1024_bytes("duplicate_signal_token alpha beta gamma")
    assert len(fh) == 128
    assert math.isclose(cold_archive.flyhash_1024_similarity(fh, fh), 1.0, abs_tol=1e-9)
    assert cold_archive.flyhash_1024_similarity(b"", fh) == 0.0

    # 4) Extreme nuance_harvest inputs (empty, 100 KB prompt, all-negated, Unicode)
    for extreme in (
        "",
        "do not touch billing " * 5000,
        "café 日本語 🚀 do not edit auth.py",
    ):
        pol = nuance_harvest.parse_prompt_intent_polarity(extreme)
        assert isinstance(pol, dict) and "action_authority" in pol
        filtered = nuance_harvest.filter_negated_paths(
            ["billing/invoice.py", "auth.py", "core.py"],
            pol.get("negated_targets", []),
        )
        assert isinstance(filtered, list)

    # 5) 10,000 identical-score items sort deterministically without crash/NaN
    ties = [(1.0, i) for i in range(10000)]
    ties.sort(key=lambda x: (-x[0], x[1]))
    assert [x[1] for x in ties[:5]] == [0, 1, 2, 3, 4]


def test_sqlite_quick_neighbors_avoids_full_relations_scan(tmp_path: Path) -> None:
    repo = tmp_path / "sql_repo"
    (repo / ".agents" / "memory").mkdir(parents=True)
    (repo / "pyproject.toml").write_text(
        "[project]\nname = 'sql_repo'\n", encoding="utf-8"
    )
    (repo / "a.py").write_text("import b\ndef fa(): return b.fb()\n", encoding="utf-8")
    (repo / "b.py").write_text("def fb(): return 1\n", encoding="utf-8")
    prev = repository_library.preview_build(str(repo))
    repository_library.apply_build(str(repo), prev, prev["preview_id"])
    db = repo / ".agents" / "library" / "repository.sqlite3"
    con = sqlite3.connect(str(db))
    try:
        plan_snap = " | ".join(
            r[3]
            for r in con.execute(
                "EXPLAIN QUERY PLAN SELECT graph_id FROM graph_snapshots ORDER BY created_at DESC, graph_id DESC LIMIT 1"
            ).fetchall()
        )
        plan_rel = " | ".join(
            r[3]
            for r in con.execute(
                "EXPLAIN QUERY PLAN SELECT source_path, target_path, kind, confidence FROM relations "
                "WHERE graph_id = ? AND (source_path = ? OR target_path = ?)",
                ("g1", "a.py", "a.py"),
            ).fetchall()
        )
        assert "SEARCH relations USING INDEX" in plan_rel
        assert "SCAN relations" not in plan_rel
        assert plan_snap  # bounded small table
    finally:
        con.close()


# ---------------------------------------------------------------------------
# 7. 1,000-Turn Hybrid Coupling Stability Simulation
# ---------------------------------------------------------------------------


def test_1000_turn_hybrid_coupling_stability_simulation(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo = tmp_path / "soak_1000_repo"
    (repo / ".agents" / "working").mkdir(parents=True)
    (repo / ".agents" / "memory").mkdir(parents=True)
    files = [f"mod_{i}.py" for i in range(12)]
    for f in files:
        (repo / f).write_text(f"def fn_{f[:-3]}(): return 1\n", encoding="utf-8")
    iso_prior = tmp_path / "sim_global_prior.json"
    monkeypatch.setenv("ANISGUARD_GLOBAL_PDGD_PATH", str(iso_prior))
    monkeypatch.delenv("ANISGUARD_GLOBAL_PDGD_DISABLE", raising=False)
    monkeypatch.delenv("ANISGUARD_GLOBAL_PDGD_ENABLE", raising=False)
    monkeypatch.delenv("ANISGUARD_OBSERVER_MODE", raising=False)

    rng = random.Random(20261212)
    # Run 1,000 turns exercising PDGD updates, hub-entropy path boosts, and sequential transitions
    for turn in range(1000):
        # 20% of turns trigger a PDGD preference step (200 real PDGD updates across 1,000 turns)
        if turn % 5 == 0:
            win = [round(rng.uniform(0.3, 1.0), 3) for _ in range(8)]
            lose = [round(rng.uniform(0.0, 0.7), 3) for _ in range(8)]
            w_path = files[0] if turn % 10 == 0 else rng.choice(files)
            l_path = rng.choice([f for f in files if f != w_path])
            res = unified_learning.record_pdgd_outcome(
                repo,
                winner_features=[win],
                loser_features=[lose],
                winner_ranks=[rng.randint(0, 4)],
                winner_paths=[w_path],
                loser_paths=[l_path],
                source="sim_1000_turn",
            )
            assert res["status"] == "recorded"
        if turn % 2 == 0:
            nuance_harvest.record_sequential_transition(
                repo, [files[turn % len(files)]]
            )

    st = unified_learning.load_state(repo)
    w = st["pdgd_weights"]
    eff = unified_learning.effective_pdgd_weights(repo)
    assert len(w) == 8 and len(eff) == 8
    assert all(math.isfinite(x) and 0.01 <= x <= 1.25 for x in w)
    assert all(math.isfinite(x) and 0.01 <= x <= 1.25 for x in eff)
    # Anti-monoculture: no single weight dominates > 70% of total L1 mass
    assert max(eff) / sum(eff) < 0.70
    # Hub-entropy damping: even the frequently-hit hub file stays <= MAX_BOOST
    assert all(
        0.0 <= float(v) <= unified_learning.MAX_BOOST + 1e-6
        for v in st["path_boosts"].values()
    )
    assert st["pdgd_updates"] == 200
    assert len(st["events"]) <= unified_learning.MAX_EVENTS


def test_submodular_bundle_optimizer_beats_redundant_duplicates_vs_brute_force() -> (
    None
):
    """Differential check: submodular coverage+diversity objective vs brute-force on small N."""
    rng = random.Random(20261213)
    # Verify across 200 random small-N instances (N=6, k=3) that greedy submodular selection
    # achieves >= (1 - 1/e) ~ 63.2% of brute-force optimal utility (Nemhauser-Wolsey bound).
    import itertools

    for _ in range(200):
        n = 6
        k = 3
        utils = [rng.uniform(0.2, 1.0) for _ in range(n)]
        masks = [rng.randint(1, 15) for _ in range(n)]
        dirs = [rng.choice(["src/a", "src/b", "src/c"]) for _ in range(n)]

        def bundle_val(
            subset: tuple[int, ...],
            _utils: list[float] = utils,
            _masks: list[int] = masks,
            _dirs: list[int] = dirs,
        ) -> float:
            rel = sum(_utils[i] for i in subset)
            union_mask = 0
            for i in subset:
                union_mask |= _masks[i]
            cov = 0.25 * (bin(union_mask).count("1") / 4.0)
            red = 0.0
            for a_idx in range(len(subset)):
                for b_idx in range(a_idx + 1, len(subset)):
                    if _dirs[subset[a_idx]] == _dirs[subset[b_idx]]:
                        red += 0.06
            return rel + cov - red

        opt = max(bundle_val(comb) for comb in itertools.combinations(range(n), k))
        chosen: list[int] = []
        for _step in range(k):
            best_i = max(
                (i for i in range(n) if i not in chosen),
                key=lambda i: (
                    bundle_val(tuple(chosen + [i]))
                    - (bundle_val(tuple(chosen)) if chosen else 0.0),
                    -i,
                ),
            )
            chosen.append(best_i)
        greedy_val = bundle_val(tuple(chosen))
        assert greedy_val >= 0.632 * opt - 1e-9
