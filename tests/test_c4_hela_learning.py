"""Focused Phase 2 [C4] tests for HeLa node stability, narrow-tier decay safety, and real direct association signal."""

from __future__ import annotations

import json
import os
import re
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
GEM_CORE = ROOT / "gem-core"


def _make_repo(
    root: Path, *, workflow_depth: int = 70, context_limit_percent: int = 50
) -> Path:
    (root / ".git").mkdir(parents=True, exist_ok=True)
    memory = root / ".agents" / "memory"
    memory.mkdir(parents=True, exist_ok=True)
    (memory / "core_memory.md").write_text(
        "# Core Memory\n\n- Verified local boundary.\n", encoding="utf-8"
    )
    (memory / "episodic_memory.md").write_text(
        "# Episodic Memory\n\n## Episodes\n", encoding="utf-8"
    )
    (memory / "archival_memory.md").write_text("# Archival Memory\n", encoding="utf-8")
    (root / ".agents" / "working").mkdir(parents=True, exist_ok=True)
    (root / ".agents" / "shield_config.json").write_text(
        json.dumps(
            {
                "workflow_depth": workflow_depth,
                "context_limit_percent": context_limit_percent,
            }
        ),
        encoding="utf-8",
    )
    return root


def _base_env(repo: Path, *, hela_mode: str = "learn") -> dict[str, str]:
    return {
        "PATH": os.environ.get("PATH", "/usr/bin:/bin"),
        "ANISGUARD_REPO_ROOT": str(repo),
        "ANISGUARD_HELA_MODE": hela_mode,
        "ANISGUARD_GLOBAL_PDGD_DISABLE": "1",
        "ANISGUARD_WRITE_RANK_TELEMETRY": "1",
        "GEM_CORE_INDEX_PATH": str(repo / ".agents" / "index.bin"),
    }


def _run_mcp(repo: Path, messages: list[dict], env: dict[str, str]) -> list[dict]:
    payload = "".join(json.dumps(msg) + "\n" for msg in messages)
    proc = subprocess.run(
        [str(GEM_CORE), "mcp"],
        cwd=str(repo),
        input=payload,
        capture_output=True,
        text=True,
        env=env,
        timeout=30,
        check=False,
    )
    assert proc.returncode == 0, f"gem-core mcp failed: {proc.stderr}"
    return [json.loads(line) for line in proc.stdout.splitlines() if line.strip()]


def _parse_hela_state(state_path: Path) -> dict:
    lines = state_path.read_text(encoding="utf-8").splitlines()
    assert lines[0] == "ANISGUARD_HELA_STATE_V2"
    nodes: dict[str, dict] = {}
    edges: dict[tuple[str, str], dict] = {}
    retrievals = 0
    for line in lines[1:]:
        parts = line.split()
        if not parts:
            continue
        if parts[0] == "retrievals":
            retrievals = int(parts[1])
        elif parts[0] == "node":
            nodes[parts[1]] = {
                "id": parts[1],
                "path": bytes.fromhex(parts[2]).decode("utf-8"),
                "line_start": int(parts[3]),
                "evidence_type": parts[4],
                "access_count": int(parts[7]),
                "active": parts[8] == "1",
            }
        elif parts[0] == "edge":
            edges[(parts[1], parts[2])] = {
                "weight": float(parts[3]),
                "reinforcements": int(parts[4]),
            }
    return {"retrievals": retrievals, "nodes": nodes, "edges": edges}


def _parse_evidence_diagnostics(
    packet: str,
) -> list[tuple[str, str, float, float, float]]:
    number = r"[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?"
    results = []
    for line in packet.splitlines():
        if not line.startswith("### Evidence: `"):
            continue
        m_path = re.match(r"### Evidence: `([^`]+)`", line)
        m_diag = re.search(
            rf"; lexical score ({number}); association contribution ({number}); ranking score ({number})",
            line,
        )
        assert m_path and m_diag, f"Missing ranking diagnostics in header: {line}"
        results.append(
            (
                m_path.group(1),
                line,
                float(m_diag.group(1)),
                float(m_diag.group(2)),
                float(m_diag.group(3)),
            )
        )
    return results


@pytest.mark.skipif(not GEM_CORE.is_file(), reason="gem-core binary not built")
def test_c4_rotating_episodic_preserves_stable_hela_node_ids_and_zero_orphans(
    tmp_path: Path,
) -> None:
    repo = _make_repo(tmp_path / "repo_rot")
    episodic_path = repo / ".agents" / "memory" / "episodic_memory.md"

    # Seed 12 episodes so the next record_memory_checkpoint triggers rotation (keeping newest 8 + 1).
    episodes = []
    for idx in range(1, 13):
        summary = (
            f"SURVIVING_BRIDGE_TOKEN episode {idx:03d} linked with module_anchor"
            if idx >= 9
            else f"Older disposable topic episode {idx:03d}"
        )
        episodes.append(
            f"### Episode 2026-10-01T00:00:{idx:02d}Z\n"
            f"- Kind: fix\n"
            f"- Summary: {summary}\n"
            f"- Evidence: fixture step {idx:03d}\n"
            f"- Confidence: verified\n"
            f"- Temporal-status: active\n"
            f"- Source: mcp:record_memory_checkpoint\n"
            f"- Observed-at: 2026-10-01T00:00:{idx:02d}Z"
        )
    episodic_path.write_text(
        "# Episodic Memory\n\n" + "\n\n".join(episodes) + "\n", encoding="utf-8"
    )

    # Source file co-retrieved with surviving episodes and also shifting lines separately
    # to confirm source code keeps lineStart in its node ID while rotating memory drops lineStart.
    src_file = repo / "src" / "module_anchor.py"
    src_file.parent.mkdir(parents=True, exist_ok=True)
    src_file.write_text(
        "def bridge_anchor():\n    return 'SURVIVING_BRIDGE_TOKEN anchor implementation'\n",
        encoding="utf-8",
    )

    env = _base_env(repo, hela_mode="learn")
    state_path = repo / ".agents" / "anisguard-hela-state-v2.txt"

    # 1. Pre-rotation associative query in learn mode creates nodes + edge
    res_pre = _run_mcp(
        repo,
        [
            {
                "jsonrpc": "2.0",
                "id": 1,
                "method": "initialize",
                "params": {"clientInfo": {"name": "c4-rot"}},
            },
            {
                "jsonrpc": "2.0",
                "id": 2,
                "method": "tools/call",
                "params": {
                    "name": "query_memory",
                    "arguments": {
                        "repo_scope": str(repo),
                        "query": "SURVIVING_BRIDGE_TOKEN",
                        "tier": "all",
                        "retrieval_mode": "associative",
                    },
                },
            },
        ],
        env,
    )
    assert "learning=persisted" in res_pre[1]["result"]["content"][0]["text"]
    pre_state = _parse_hela_state(state_path)
    pre_episodic_nodes = {
        nid: info
        for nid, info in pre_state["nodes"].items()
        if info["path"] == str(episodic_path)
    }
    assert len(pre_episodic_nodes) == 4  # Episodes 009..012
    assert len(pre_state["edges"]) >= 1

    pre_lines = {
        line: i + 1
        for i, line in enumerate(episodic_path.read_text(encoding="utf-8").splitlines())
        if line.startswith("### Episode 2026-10-01T00:00:09Z")
    }
    assert len(pre_lines) == 1

    # 2. Record checkpoint #13 -> triggers consolidation/rotation, shifting surviving episodes earlier
    res_ckpt = _run_mcp(
        repo,
        [
            {
                "jsonrpc": "2.0",
                "id": 1,
                "method": "initialize",
                "params": {"clientInfo": {"name": "c4-ckpt"}},
            },
            {
                "jsonrpc": "2.0",
                "id": 2,
                "method": "tools/call",
                "params": {
                    "name": "record_memory_checkpoint",
                    "arguments": {
                        "repo_scope": str(repo),
                        "kind": "fix",
                        "summary": "Rotation trigger checkpoint 013",
                        "evidence": "verified rotation step 013",
                        "confidence": "verified",
                    },
                },
            },
        ],
        env,
    )
    assert res_ckpt[1]["result"].get("isError") is not True

    post_lines = {
        line: i + 1
        for i, line in enumerate(episodic_path.read_text(encoding="utf-8").splitlines())
        if line.startswith("### Episode 2026-10-01T00:00:09Z")
    }
    assert len(post_lines) == 1
    assert (
        post_lines["### Episode 2026-10-01T00:00:09Z"]
        < pre_lines["### Episode 2026-10-01T00:00:09Z"]
    ), "Rotation must shift surviving episode lineStart"

    # 3. Post-rotation query on the exact same surviving episodes must reuse identical node IDs (0 orphans!)
    res_post = _run_mcp(
        repo,
        [
            {
                "jsonrpc": "2.0",
                "id": 1,
                "method": "initialize",
                "params": {"clientInfo": {"name": "c4-rot-post"}},
            },
            {
                "jsonrpc": "2.0",
                "id": 2,
                "method": "tools/call",
                "params": {
                    "name": "query_memory",
                    "arguments": {
                        "repo_scope": str(repo),
                        "query": "SURVIVING_BRIDGE_TOKEN",
                        "tier": "all",
                        "retrieval_mode": "associative",
                    },
                },
            },
        ],
        env,
    )
    assert "learning=persisted" in res_post[1]["result"]["content"][0]["text"]
    post_state = _parse_hela_state(state_path)
    post_episodic_nodes = {
        nid: info
        for nid, info in post_state["nodes"].items()
        if info["path"] == str(episodic_path)
    }

    assert set(post_episodic_nodes.keys()) == set(pre_episodic_nodes.keys()), (
        "Surviving episodic chunks must retain identical stableHeLaNodeId across rotations (0 orphaned nodes)"
    )
    for nid, info in post_episodic_nodes.items():
        assert info["access_count"] == 2
        assert info["line_start"] < pre_episodic_nodes[nid]["line_start"]

    # Edges connecting surviving episodic nodes and module_anchor.py were reinforced, not orphaned
    for edge_key, pre_edge in pre_state["edges"].items():
        assert edge_key in post_state["edges"]
        assert (
            post_state["edges"][edge_key]["reinforcements"]
            == pre_edge["reinforcements"] + 1
        )
        assert post_state["edges"][edge_key]["weight"] > pre_edge["weight"]

    # 4. Verify non-rotating source file still includes lineStart in stableHeLaNodeId
    src_node_before = {
        nid
        for nid, info in post_state["nodes"].items()
        if info["path"] == str(src_file)
    }
    assert len(src_node_before) == 1
    src_file.write_text(
        "# prepended comment line 1\n# prepended comment line 2\n"
        + src_file.read_text(encoding="utf-8"),
        encoding="utf-8",
    )
    _run_mcp(
        repo,
        [
            {
                "jsonrpc": "2.0",
                "id": 1,
                "method": "initialize",
                "params": {"clientInfo": {"name": "c4-src-shift"}},
            },
            {
                "jsonrpc": "2.0",
                "id": 2,
                "method": "tools/call",
                "params": {
                    "name": "query_memory",
                    "arguments": {
                        "repo_scope": str(repo),
                        "query": "SURVIVING_BRIDGE_TOKEN",
                        "tier": "all",
                        "retrieval_mode": "associative",
                    },
                },
            },
        ],
        env,
    )
    shifted_state = _parse_hela_state(state_path)
    src_nodes_after = {
        nid
        for nid, info in shifted_state["nodes"].items()
        if info["path"] == str(src_file)
    }
    assert len(src_nodes_after) == 2 and src_node_before < src_nodes_after


@pytest.mark.skipif(not GEM_CORE.is_file(), reason="gem-core binary not built")
def test_c4_narrow_episodic_tier_does_not_decay_existing_code_edges(
    tmp_path: Path,
) -> None:
    repo = _make_repo(tmp_path / "repo_decay")
    (repo / ".agents" / "memory" / "episodic_memory.md").write_text(
        "# Episodic Memory\n\n"
        "### Episode 2026-11-01T00:00:01Z\n"
        "- Kind: decision\n"
        "- Summary: EPISODIC_ONLY_NEEDLE narrow episodic lookup target\n"
        "- Evidence: unit fixture\n"
        "- Confidence: verified\n"
        "- Temporal-status: active\n"
        "- Source: mcp:record_memory_checkpoint\n"
        "- Observed-at: 2026-11-01T00:00:01Z\n",
        encoding="utf-8",
    )
    (repo / "src").mkdir(parents=True, exist_ok=True)
    (repo / "src" / "alpha.py").write_text(
        "def alpha_fn():\n    return 'QUARTZ_COACTIVATION_SIGNAL alpha'\n",
        encoding="utf-8",
    )
    (repo / "src" / "beta.py").write_text(
        "def beta_fn():\n    return 'QUARTZ_COACTIVATION_SIGNAL beta'\n",
        encoding="utf-8",
    )

    env = _base_env(repo, hela_mode="learn")
    state_path = repo / ".agents" / "anisguard-hela-state-v2.txt"

    # 1. Build code edges between alpha.py and beta.py in learn mode
    train_msgs = [
        {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "initialize",
            "params": {"clientInfo": {"name": "c4-decay-train"}},
        }
    ]
    for req_id in range(2, 7):
        train_msgs.append(
            {
                "jsonrpc": "2.0",
                "id": req_id,
                "method": "tools/call",
                "params": {
                    "name": "query_memory",
                    "arguments": {
                        "repo_scope": str(repo),
                        "query": "QUARTZ_COACTIVATION_SIGNAL",
                        "tier": "source",
                        "retrieval_mode": "associative",
                    },
                },
            }
        )
    train_res = _run_mcp(repo, train_msgs, env)
    for resp in train_res[1:]:
        assert "learning=persisted" in resp["result"]["content"][0]["text"]

    before_bytes = state_path.read_bytes()
    before_state = _parse_hela_state(state_path)
    assert len(before_state["edges"]) == 1
    code_edge_before = next(iter(before_state["edges"].values()))["weight"]
    assert code_edge_before > 0.08

    # 2. Run 20 narrow tier="episodic" queries in learn mode (both adaptive & associative)
    ep_msgs = [
        {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "initialize",
            "params": {"clientInfo": {"name": "c4-decay-ep"}},
        }
    ]
    for idx in range(20):
        mode = "adaptive" if idx % 2 == 0 else "associative"
        ep_msgs.append(
            {
                "jsonrpc": "2.0",
                "id": idx + 2,
                "method": "tools/call",
                "params": {
                    "name": "query_memory",
                    "arguments": {
                        "repo_scope": str(repo),
                        "query": "EPISODIC_ONLY_NEEDLE",
                        "tier": "episodic",
                        "retrieval_mode": mode,
                    },
                },
            }
        )
    ep_res = _run_mcp(repo, ep_msgs, env)
    for resp in ep_res[1:]:
        text = resp["result"]["content"][0]["text"]
        assert "EPISODIC_ONLY_NEEDLE" in text
        assert "learning=skipped; reason=narrow_tier_episodic_only" in text

    # 3. Verify ZERO decay on existing code-file HeLa edges and exact byte invariance
    assert state_path.read_bytes() == before_bytes
    after_state = _parse_hela_state(state_path)
    assert next(iter(after_state["edges"].values()))["weight"] == code_edge_before
    assert after_state["retrievals"] == before_state["retrievals"]


@pytest.mark.skipif(not GEM_CORE.is_file(), reason="gem-core binary not built")
def test_c4_connected_direct_hits_emit_real_association_and_hela_assoc_norm(
    tmp_path: Path,
) -> None:
    repo = _make_repo(
        tmp_path / "repo_assoc", workflow_depth=70, context_limit_percent=50
    )
    (repo / ".agents" / "memory" / "project_genesis.md").write_text(
        "# Project Genesis\n\nCOUPLED_TRAINING_XYZZY SHARED_QUERY_QWERTY genesis boundary.\n",
        encoding="utf-8",
    )
    (repo / "src").mkdir(parents=True, exist_ok=True)
    coupled_a = repo / "src" / "coupled_a.py"
    coupled_b = repo / "src" / "coupled_b.py"
    unconnected_c = repo / "src" / "unconnected_c.py"

    coupled_a.write_text(
        "def coupled_alpha():\n    return 'COUPLED_TRAINING_XYZZY SHARED_QUERY_QWERTY alpha_marker'\n",
        encoding="utf-8",
    )
    coupled_b.write_text(
        "def coupled_beta():\n    return 'COUPLED_TRAINING_XYZZY SHARED_QUERY_QWERTY beta_marker'\n",
        encoding="utf-8",
    )
    unconnected_c.write_text(
        "def isolated_gamma():\n    return 'SHARED_QUERY_QWERTY isolated_marker'\n",
        encoding="utf-8",
    )

    env = _base_env(repo, hela_mode="learn")
    telemetry_path = repo / ".agents" / "working" / "last-rank-features-v1.json"

    # 1. Co-activate coupled_a.py and coupled_b.py via tier="all" (unconnected_c.py & genesis remain unconnected)
    train_msgs = [
        {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "initialize",
            "params": {"clientInfo": {"name": "c4-assoc-train"}},
        }
    ]
    for req_id in range(2, 6):
        train_msgs.append(
            {
                "jsonrpc": "2.0",
                "id": req_id,
                "method": "tools/call",
                "params": {
                    "name": "query_memory",
                    "arguments": {
                        "repo_scope": str(repo),
                        "query": "COUPLED_TRAINING_XYZZY",
                        "tier": "all",
                        "retrieval_mode": "associative",
                        "response_mode": "full",
                    },
                },
            }
        )
    train_res = _run_mcp(repo, train_msgs, env)
    for resp in train_res[1:]:
        assert "learning=persisted" in resp["result"]["content"][0]["text"]

    # 2. Query tier="all" where coupled_a.py, coupled_b.py, and unconnected_c.py are ALL direct BM25 hits
    eval_res = _run_mcp(
        repo,
        [
            {
                "jsonrpc": "2.0",
                "id": 1,
                "method": "initialize",
                "params": {"clientInfo": {"name": "c4-assoc-eval"}},
            },
            {
                "jsonrpc": "2.0",
                "id": 2,
                "method": "tools/call",
                "params": {
                    "name": "query_memory",
                    "arguments": {
                        "repo_scope": str(repo),
                        "query": "SHARED_QUERY_QWERTY",
                        "tier": "all",
                        "retrieval_mode": "associative",
                        "response_mode": "full",
                    },
                },
            },
        ],
        env,
    )
    packet = eval_res[1]["result"]["content"][0]["text"]
    diagnostics = {
        path: (header, lex, assoc, score)
        for path, header, lex, assoc, score in _parse_evidence_diagnostics(packet)
    }

    assert str(coupled_a) in diagnostics
    assert str(coupled_b) in diagnostics
    assert str(unconnected_c) in diagnostics

    # Connected direct hits must keep direct-bm25 retrieval path AND report real association contribution > 0
    for connected_path in (str(coupled_a), str(coupled_b)):
        header, lex, assoc, _ = diagnostics[connected_path]
        assert "retrieval path direct-bm25" in header
        assert "retrieval path associative" not in header
        assert lex > 0.0
        assert assoc > 0.0, (
            f"Expected association contribution > 0 for {connected_path}: {header}"
        )

    # Unconnected direct hit and genesis must remain at association contribution == 0
    _, unc_lex, unc_assoc, _ = diagnostics[str(unconnected_c)]
    assert unc_lex > 0.0
    assert unc_assoc == 0.0
    if str(repo / ".agents" / "memory" / "project_genesis.md") in diagnostics:
        assert (
            diagnostics[str(repo / ".agents" / "memory" / "project_genesis.md")][2]
            == 0.0
        )

    # 3. Verify last-rank-features-v1.json reports non-zero hela_assoc_norm (feature index 4)
    assert telemetry_path.is_file()
    telemetry = json.loads(telemetry_path.read_text(encoding="utf-8"))
    assert telemetry["feature_names"][4] == "hela_assoc_norm"
    by_rel = {item["path"]: item["features"] for item in telemetry["items"]}
    assert by_rel["src/coupled_a.py"][4] > 0.0
    assert by_rel["src/coupled_b.py"][4] > 0.0
    assert by_rel["src/unconnected_c.py"][4] == 0.0

    # 4. Lexical mode must still keep association contribution == 0 and hela_assoc_norm == 0
    lex_res = _run_mcp(
        repo,
        [
            {
                "jsonrpc": "2.0",
                "id": 1,
                "method": "initialize",
                "params": {"clientInfo": {"name": "c4-lex-check"}},
            },
            {
                "jsonrpc": "2.0",
                "id": 2,
                "method": "tools/call",
                "params": {
                    "name": "query_memory",
                    "arguments": {
                        "repo_scope": str(repo),
                        "query": "SHARED_QUERY_QWERTY",
                        "tier": "all",
                        "retrieval_mode": "lexical",
                        "response_mode": "full",
                    },
                },
            },
        ],
        env,
    )
    lex_packet = lex_res[1]["result"]["content"][0]["text"]
    lex_diag = {
        path: assoc for path, _, _, assoc, _ in _parse_evidence_diagnostics(lex_packet)
    }
    assert lex_diag[str(coupled_a)] == 0.0
    assert lex_diag[str(coupled_b)] == 0.0
    lex_telemetry = json.loads(telemetry_path.read_text(encoding="utf-8"))
    lex_by_rel = {item["path"]: item["features"] for item in lex_telemetry["items"]}
    assert lex_by_rel["src/coupled_a.py"][4] == 0.0
    assert lex_by_rel["src/coupled_b.py"][4] == 0.0
