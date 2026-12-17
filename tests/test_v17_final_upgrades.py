#!/usr/bin/env python3
"""End-to-end verification tests for AnisGuard v1.7 upgrades:
- Bi-Temporal Zstd cold archive pack & on-demand selective recall
- Unified learning record / reverse & Capability Broker consumption
- Repository Library preimage retention cap (max 2 snapshots)
- Linked Workspaces reader
- Antigravity 2.0 Swarm compact brief (<4 KB)
- Context & Skill Suitcase Overhead Auditor
- Native Antigravity 2.0 MCP App JSON-RPC server (ui:// + app-only tools)
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import agent_launch
import capability_broker
import cold_archive
import unified_learning
from anisguard.core import repository_library, storage_layout

REPO_ROOT = Path(__file__).resolve().parent.parent


def test_cold_archive_pack_and_selective_recall(tmp_path: Path) -> None:
    mem = tmp_path / ".agents" / "memory"
    mem.mkdir(parents=True)
    blocks = ["# Archival Memory\n\n## Entries\n\n"]
    for i in range(1, 16):
        blocks.append(
            f"### Archived episode {i}: 2026-08-{i:02d}\n"
            f"- Observed-at: 2026-08-{i:02d}T00:00:00Z\n"
            f"- Valid-until: 2026-09-01\n"
            f"- Summary: Episode {i} unique_needle_{i} details for cold archive testing.\n\n"
        )
    arch = mem / "archival_memory.md"
    arch.write_text("".join(blocks), encoding="utf-8")

    res = cold_archive.pack_archival_to_cold_store(tmp_path, keep_recent_hot=5)
    assert res["status"] == "packed"
    assert res["hot_records_after"] == 5
    assert res["cold_records_total"] == 10
    assert res["archival_bytes_after"] < res["archival_bytes_before"]
    assert res["compression_ratio"] > 1.0

    # Query with no matches must NOT decompress the cold blob
    miss = cold_archive.search_cold_archive(tmp_path, "nonexistent_xyzzy_token")
    assert miss["decompressed"] is False
    assert miss["matches"] == []

    # Query matching an archived cold entry decompresses ONLY on hit
    hit = cold_archive.search_cold_archive(tmp_path, "unique_needle_3")
    assert hit["decompressed"] is True
    assert len(hit["matches"]) >= 1
    assert "unique_needle_3" in hit["matches"][0]["body"]


def test_unified_learning_feedback_reverse_and_broker_priors(tmp_path: Path) -> None:
    (tmp_path / ".agents" / "memory").mkdir(parents=True)
    target = tmp_path / "server.py"
    target.write_text("def handle(): return 1\n", encoding="utf-8")

    rec = unified_learning.record_feedback(
        tmp_path,
        paths=["server.py"],
        tools=["query_memory", "record_memory_checkpoint"],
        outcome="helpful",
        reason="verified test feedback",
    )
    assert rec["status"] == "recorded"
    assert rec["active_path_boosts"] == 1
    assert rec["active_tool_priors"] == 2

    # Capability Broker must consume the live unified tool_priors
    broker = capability_broker.recommend_turn_capabilities(
        tmp_path,
        "Inspect server routes and save a checkpoint",
        available_tools=["query_memory", "record_memory_checkpoint", "begin_session"],
    )
    assert broker["priors"]["trace_events"] >= 2

    # Undo cleanly restores zero state
    rev = unified_learning.reverse_feedback(tmp_path)
    assert rev["status"] == "reversed"
    st = unified_learning.status(tmp_path)
    assert st["active_path_boosts"] == 0
    assert st["active_tool_priors"] == 0


def test_library_preimage_retention_prunes_oldest(tmp_path: Path) -> None:
    lib = tmp_path / ".agents" / "library"
    lib.mkdir(parents=True)
    uuids = [
        "11111111-1111-1111-1111-111111111111",
        "22222222-2222-2222-2222-222222222222",
        "33333333-3333-3333-3333-333333333333",
        "44444444-4444-4444-4444-444444444444",
    ]
    for idx, uid in enumerate(uuids):
        p = lib / f"build-{uid}.preimage.sqlite3.zst"
        p.write_bytes(b"x" * 1024)
        os.utime(p, (1_700_000_000 + idx * 10, 1_700_000_000 + idx * 10))

    fd = os.open(lib, os.O_RDONLY | os.O_DIRECTORY)
    try:
        res = repository_library._prune_old_preimages(fd, keep=2)
    finally:
        os.close(fd)
    assert res["pruned_count"] == 2
    assert res["retained_count"] == 2
    remaining = sorted(p.name for p in lib.glob("build-*.preimage.*"))
    assert len(remaining) == 2
    assert any(uuids[-1] in n for n in remaining)
    assert any(uuids[-2] in n for n in remaining)


def test_linked_workspaces_and_swarm_brief(tmp_path: Path) -> None:
    peer = tmp_path / "sibling-app"
    (peer / ".agents" / "memory").mkdir(parents=True)
    repo = tmp_path / "main-app"
    (repo / ".agents" / "memory").mkdir(parents=True)
    (repo / ".agents" / "shield_config.json").write_text(
        json.dumps({"linked_workspaces": [str(peer)]}), encoding="utf-8"
    )
    (repo / ".agents" / "memory" / "project_genesis.md").write_text(
        "# Genesis\nMain application foundation.\n", encoding="utf-8"
    )
    lw = storage_layout.read_linked_workspaces(repo)
    assert lw["default_isolation"] == "active_repo_only"
    assert lw["linked_count"] == 1
    assert lw["linked_workspaces"][0]["name"] == "sibling-app"
    assert lw["linked_workspaces"][0]["has_memory"] is True

    brief = agent_launch.build_swarm_worker_brief(
        repo,
        worker_name="audit-1",
        goal="Inspect auth routes",
        owned_paths=["server.py"],
        done_criteria=["All route tests pass"],
    )
    assert brief["host_target"] == "antigravity_swarm"
    assert brief["utf8_bytes"] <= 3800
    assert "audit-1" in brief["brief_markdown"]


def test_context_overhead_auditor_and_mcp_app_roundtrip(tmp_path: Path) -> None:
    sys.path.insert(0, str(REPO_ROOT / "scripts"))
    import audit_context_overhead as aco

    report = aco.audit_context_overhead(REPO_ROOT)
    assert report["schema_version"] == 1
    assert report["summary"]["rule_bytes"] > 0
    # Root AGENTS.md must stay under the 12 KB truncation warning cap
    repo_rule = next(r for r in report["rules"] if r["name"] == "repo_root_agents")
    assert repo_rule["truncation_risk"] is False

    # Live JSON-RPC round-trip against the Antigravity 2.0 MCP App server
    proc = subprocess.Popen(
        [
            sys.executable,
            str(REPO_ROOT / "plugins/anisguard-antigravity/mcp_app_server.py"),
        ],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    try:

        def rpc(obj: dict) -> dict:
            assert proc.stdin and proc.stdout
            proc.stdin.write(json.dumps(obj) + "\n")
            proc.stdin.flush()
            return json.loads(proc.stdout.readline())

        init = rpc(
            {
                "jsonrpc": "2.0",
                "id": 1,
                "method": "initialize",
                "params": {
                    "protocolVersion": "2024-11-05",
                    "capabilities": {},
                    "clientInfo": {"name": "pytest", "version": "1"},
                },
            }
        )
        assert init["result"]["serverInfo"]["name"] == "anisguard-mcp-app"
        res = rpc(
            {
                "jsonrpc": "2.0",
                "id": 2,
                "method": "resources/read",
                "params": {"uri": "ui://anisguard/dashboard.html"},
            }
        )
        assert res["result"]["contents"][0]["mimeType"] == "text/html;profile=mcp-app"
        call = rpc(
            {
                "jsonrpc": "2.0",
                "id": 3,
                "method": "tools/call",
                "params": {
                    "name": "app_build_swarm_brief",
                    "arguments": {"worker_name": "w1", "goal": "Test"},
                },
            }
        )
        assert "Swarm Worker Brief" in call["result"]["content"][0]["text"]

        # Skill Vault live JSON-RPC search + transient load
        sv_search = rpc(
            {
                "jsonrpc": "2.0",
                "id": 4,
                "method": "tools/call",
                "params": {
                    "name": "search_skill_vault",
                    "arguments": {"query": "rdkit molecular", "limit": 3},
                },
            }
        )
        assert sv_search["result"]["structuredContent"]["status"] == "ok"
        sv_plugins = rpc(
            {
                "jsonrpc": "2.0",
                "id": 5,
                "method": "tools/call",
                "params": {
                    "name": "app_skill_vault",
                    "arguments": {"action": "plugins"},
                },
            }
        )
        assert "plugins" in sv_plugins["result"]["structuredContent"]
    finally:
        proc.terminate()
        proc.wait(timeout=3)


def test_skill_vault_transient_isolation_and_bm25(tmp_path: Path) -> None:
    from anisguard.core import skill_vault

    fake_home = tmp_path / "home"
    sdir = (
        fake_home
        / ".gemini"
        / "config"
        / "plugins"
        / "demo-science"
        / "skills"
        / "spectroscopy"
    )
    (sdir / "scripts").mkdir(parents=True)
    (sdir / "scripts" / "run_nmr.py").write_text("print('ok')\n", encoding="utf-8")
    (sdir / "SKILL.md").write_text(
        "---\nname: nmr-spectroscopy\ndescription: Analyze 1H and 13C NMR chemical shifts for organic molecules.\n---\n# NMR Guide\nRun run_nmr.py.\n",
        encoding="utf-8",
    )
    idx_file = tmp_path / "vault.json"
    built = skill_vault.rebuild_vault_index(home_dir=fake_home, index_path=idx_file)
    assert built["unique_skills"] == 1
    assert built["plugins"][0]["vault_mode"] == "SAFE_TO_DISABLE_PURE_SKILLS"

    found = skill_vault.search_skill_vault(
        "organic NMR shifts", home_dir=fake_home, index_path=idx_file
    )
    assert found["match_count"] == 1
    sid = found["matches"][0]["skill_id"]
    loaded = skill_vault.load_vault_skill(sid, home_dir=fake_home, index_path=idx_file)
    assert loaded["status"] == "loaded_transient"
    assert "Run run_nmr.py" in loaded["instructions"]
    assert loaded["requires_mcp_plugin"] is None
    assert len(loaded["scripts"]) == 1
