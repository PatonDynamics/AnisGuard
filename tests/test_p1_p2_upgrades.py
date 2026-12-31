"""Focused regression tests for Priority 1 & Priority 2 AnisGuard upgrades."""

from __future__ import annotations

import json
import os
import subprocess
from pathlib import Path

import pytest

import capability_broker
from anisguard.core import global_context
from anisguard.core.storage_layout import (
    PROJECT_GENESIS_MAX_BYTES,
    read_project_genesis,
)
from scripts.check_mcp_schema_safety import validate_pattern, verify_native_mcp_schemas

REPO_ROOT = Path(__file__).resolve().parent.parent
NATIVE_BIN = REPO_ROOT / "gem-core"


def _mcp_calls(
    repo: Path,
    calls: list[tuple[str, dict]],
    *,
    extra_env: dict[str, str] | None = None,
) -> dict[int, object]:
    env = {
        "HOME": str(Path.home()),
        "PATH": os.environ.get("PATH", os.defpath),
        "ANISGUARD_REPO_ROOT": str(repo),
        "ANISGUARD_HELA_MODE": "learn",
        "ANISGUARD_GLOBAL_MEMORY_ROOT": "",
    }
    if extra_env:
        env.update(extra_env)
    msgs = [
        {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "initialize",
            "params": {
                "protocolVersion": "2024-11-05",
                "capabilities": {},
                "clientInfo": {"name": "pytest-p1p2", "version": "1"},
            },
        },
        {"jsonrpc": "2.0", "method": "notifications/initialized", "params": {}},
    ]
    for idx, (tool, args) in enumerate(calls, start=2):
        msgs.append(
            {
                "jsonrpc": "2.0",
                "id": idx,
                "method": "tools/call",
                "params": {"name": tool, "arguments": args},
            }
        )
    proc = subprocess.run(
        [str(NATIVE_BIN), "mcp"],
        input="\n".join(json.dumps(m) for m in msgs) + "\n",
        text=True,
        capture_output=True,
        cwd=repo,
        env=env,
        timeout=20,
        check=True,
    )
    replies: dict[int, object] = {}
    for line in proc.stdout.splitlines():
        try:
            obj = json.loads(line)
        except json.JSONDecodeError:
            continue
        if isinstance(obj.get("id"), int) and obj["id"] >= 2:
            raw = obj["result"]["content"][0]["text"]
            try:
                replies[obj["id"]] = json.loads(raw)
            except json.JSONDecodeError:
                replies[obj["id"]] = raw
    return replies


def test_project_genesis_8kb_cap_python_and_native(tmp_path: Path) -> None:
    assert PROJECT_GENESIS_MAX_BYTES == 8192
    repo = (tmp_path / "repo").resolve()
    mem = repo / ".agents" / "memory"
    mem.mkdir(parents=True)
    for name in ("core_memory.md", "episodic_memory.md", "archival_memory.md"):
        (mem / name).write_text(f"# {name}\n", encoding="utf-8")

    ok_bytes = b"a" * 8192
    (mem / "project_genesis.md").write_bytes(ok_bytes)
    assert read_project_genesis(repo)["status"] == "available"
    assert read_project_genesis(repo)["utf8_bytes"] == 8192

    if NATIVE_BIN.is_file():
        rep = _mcp_calls(repo, [("begin_session", {"repo_scope": str(repo)})])
        assert rep[2]["project_genesis"]["status"] == "available"
        assert rep[2]["project_genesis"]["utf8_bytes"] == 8192

    (mem / "project_genesis.md").write_bytes(b"a" * 8193)
    assert read_project_genesis(repo)["reason"] == "foundation_exceeds_content_limit"


def test_session_1_global_bootstrap_respects_off_and_1kb_cap(tmp_path: Path) -> None:
    repo = (tmp_path / "repo").resolve()
    (repo / ".agents").mkdir(parents=True)
    groot = (tmp_path / "global").resolve()
    groot.mkdir()
    (groot / "global_episodic.md").write_text(
        "# Global\n\n### Global Context global-0001\n"
        "- Context-Type: operating_playbook\n"
        "- Scope: system_workflow\n"
        "- Status: active\n"
        "- Summary: Keep workspace-shield and peer-workstation writes isolated to active repo.\n"
        "- Observed-at: 2026-11-22T00:00:00Z\n",
        encoding="utf-8",
    )

    boot = global_context.read_session_bootstrap_global_context(repo, global_root=groot)
    assert boot["status"] == "available"
    assert boot["utf8_bytes"] <= 1024
    assert len(boot["records"]) == 1

    (repo / ".agents" / "shield_config.json").write_text(
        json.dumps({"global_context_mode": "off"}), encoding="utf-8"
    )
    boot_off = global_context.read_session_bootstrap_global_context(
        repo, global_root=groot
    )
    assert boot_off["status"] == "off"
    assert boot_off["rendered"] == ""


def test_capability_broker_priors_and_budget(tmp_path: Path) -> None:
    repo = (tmp_path / "repo").resolve()
    mem = repo / ".agents" / "memory"
    mem.mkdir(parents=True)
    (mem / "episodic_memory.md").write_text(
        "# Episodic\n\n### Episode 2026-11-22T00:00:00Z\n"
        "- Observed-at: 2026-11-22T00:00:00Z\n"
        '- Tool-trace: [{"tool":"begin_session","turn":1,"ok":true},{"tool":"read_file_chunk","turn":2,"ok":true,"prev_tool":"begin_session"}]\n',
        encoding="utf-8",
    )
    res = capability_broker.recommend_turn_capabilities(
        repo,
        "inspect source file",
        turn_number=2,
        previous_tool="begin_session",
        global_root="",
    )
    encoded = json.dumps(res).encode("utf-8")
    assert len(encoded) <= capability_broker.MAX_RESPONSE_BYTES
    assert res["priors"]["trace_events"] == 2
    assert any(
        t["name"] == "read_file_chunk" and t["bigram"] > 0
        for t in res["recommended_tools"]
    )


def test_mcp_schema_redos_safety_gate() -> None:
    assert validate_pattern("^product-ckpt-[0-9]{6}$") == []
    assert validate_pattern("unanchored") != []
    assert validate_pattern("^(a+)+$") != []
    assert validate_pattern(r"^(\w+)\1$") != []
    assert validate_pattern("^(?=foo)bar$") != []
    if NATIVE_BIN.is_file():
        report = verify_native_mcp_schemas(NATIVE_BIN, REPO_ROOT)
        assert report["passed"] is True, report["findings"]
        assert report["tools_checked"] >= 38


@pytest.mark.skipif(not NATIVE_BIN.is_file(), reason="native gem-core binary required")
def test_product_checkpoint_reverse_drift_and_peer_read_only_lock(
    tmp_path: Path,
) -> None:
    primary = (tmp_path / "primary").resolve()
    peer = (tmp_path / "peer").resolve()
    for r in (primary, peer):
        (r / ".agents" / "memory").mkdir(parents=True)
        for name in ("core_memory.md", "episodic_memory.md", "archival_memory.md"):
            (r / ".agents" / "memory" / name).write_text(
                f"# {name}\n", encoding="utf-8"
            )
    (peer / "README.md").write_text("# Peer Repo\nLine 2\n", encoding="utf-8")
    (primary / ".agents" / "shield_config.json").write_text(
        json.dumps({"read_only_peer_repos": [str(peer)]}), encoding="utf-8"
    )

    rep = _mcp_calls(
        primary,
        [
            (
                "read_file_chunk",
                {
                    "repo_scope": str(peer),
                    "filepath": "README.md",
                    "start_line": 1,
                    "end_line": 2,
                },
            ),
            (
                "product_record_checkpoint",
                {
                    "repo_scope": str(peer),
                    "client_id": "peer-workstation:product",
                    "kind": "chat_edit",
                    "summary": "Blocked write on peer",
                    "evidence": "test",
                    "confidence": "verified",
                },
            ),
            (
                "product_record_checkpoint",
                {
                    "repo_scope": str(primary),
                    "client_id": "peer-workstation:product",
                    "kind": "chat_edit",
                    "summary": "Reversible UI-006 checkpoint",
                    "evidence": "test",
                    "confidence": "verified",
                    "tool_trace": "begin_session:1:1,read_file_chunk:2:1",
                    "early_turn_signals": "ui-006 undo",
                },
            ),
            (
                "product_reverse_checkpoint",
                {
                    "repo_scope": str(primary),
                    "client_id": "peer-workstation:product",
                    "receipt_id": "product-ckpt-000001",
                },
            ),
        ],
    )
    assert "Peer Repo" in str(rep[2])
    assert "connected repository scope is read-only" in str(rep[3])
    assert rep[4]["success"] is True and rep[4]["receipt_id"] == "product-ckpt-000001"
    assert rep[5]["success"] is True and rep[5]["reversed"] is True
    assert (primary / ".agents" / "memory" / "episodic_memory.md").read_text(
        encoding="utf-8"
    ) == "# episodic_memory.md\n"
