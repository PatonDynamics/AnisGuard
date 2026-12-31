"""Actual native consumer regressions for connected repository boundaries."""

import hashlib
import importlib.util
import json
import os
import select
import shutil
import subprocess
from contextlib import contextmanager
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]

pytestmark = pytest.mark.skipif(
    os.name != "posix", reason="POSIX connected source guards"
)
_SHARED_PATH = Path(__file__).with_name("test_native_mcp.py")
if _SHARED_PATH.exists():
    _SPEC = importlib.util.spec_from_file_location(
        "connected_native_shared", _SHARED_PATH
    )
    _SHARED = importlib.util.module_from_spec(_SPEC)
    _SPEC.loader.exec_module(_SHARED)
    native_mcp_binary = _SHARED.native_mcp_binary


@pytest.fixture(autouse=True)
def select_native_consumer(request, monkeypatch):
    if not os.environ.get("ANISGUARD_NATIVE_MCP_BINARY"):
        monkeypatch.setenv(
            "ANISGUARD_NATIVE_MCP_BINARY",
            str(request.getfixturevalue("native_mcp_binary")),
        )


def call(process, repo, name, **arguments):
    request = {
        "jsonrpc": "2.0",
        "id": 7,
        "method": "tools/call",
        "params": {"name": name, "arguments": {"repo_scope": str(repo), **arguments}},
    }
    process.stdin.write(json.dumps(request) + "\n")
    process.stdin.flush()
    assert select.select([process.stdout], [], [], 30)[0], "native response timeout"
    raw = process.stdout.readline()
    assert raw, "native process ended before response"
    return json.loads(raw)["result"]


def tree(root):
    return {
        str(p.relative_to(root)): (
            p.stat().st_mode,
            p.stat().st_mtime_ns,
            hashlib.sha256(p.read_bytes()).hexdigest() if p.is_file() else None,
        )
        for p in root.rglob("*")
    }


@contextmanager
def case(tmp_path, namespaced=False):
    binary = os.environ.get("ANISGUARD_NATIVE_MCP_BINARY")
    if not binary:
        pytest.skip("ANISGUARD_NATIVE_MCP_BINARY selects qualified native consumer")
    repo, other, home = (tmp_path / n for n in ("primary", "connected", "home"))
    for p in (repo / ".agents", other / ".agents/memory", home):
        p.mkdir(parents=True)
    (other / ".git").mkdir()
    state = tmp_path / "namespace" if namespaced else repo / ".agents"
    (state / "memory").mkdir(parents=True, exist_ok=True)
    (state / "memory/core_memory.md").write_text(
        "# Core Memory\nNAMESPACE alpha primary-private-payload.\n"
    )
    (other / ".agents/memory/core_memory.md").write_text(
        "# Core Memory\nNAMESPACE beta connected-owner-payload.\n"
    )
    (repo / "source.py").write_text("def primary_value(): return 1\n")
    (other / "source.py").write_text("def foreign_only_marker(): return 2\n")
    (other / ".agents/shield_config.json").write_text(
        json.dumps({"repository_library_mode": "auto"})
    )
    (home / ".anisguard").mkdir()
    (home / ".anisguard/config.json").write_text(
        json.dumps({"repository-library-mode": "auto"})
    )
    config = state / "shield_config.json"
    config.write_text(
        json.dumps({"connected_scopes": [str(other)], "workflow_depth": 70})
    )
    env = {
        k: v
        for k, v in os.environ.items()
        if not k.startswith(("ANISGUARD_", "GEM_CORE_"))
    }
    env.update(
        HOME=str(home),
        USERPROFILE=str(home),
        ANISGUARD_REPO_ROOT=str(repo),
        ANISGUARD_RUNTIME_ROOT=os.environ.get("ANISGUARD_TEST_RUNTIME_ROOT", str(ROOT)),
        GEM_CORE_INDEX_PATH=str(state / "index.bin"),
        ANISGUARD_HELA_MODE="learn",
        PYTHONDONTWRITEBYTECODE="1",
    )
    if namespaced:
        env["ANISGUARD_STATE_ROOT"] = str(state)
    isolated_binary = tmp_path / "gem-core"
    shutil.copy2(binary, isolated_binary)
    process = subprocess.Popen(
        [str(isolated_binary), "mcp"],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        cwd=repo,
        env=env,
    )
    process.stdin.write(
        json.dumps(
            {
                "jsonrpc": "2.0",
                "id": 1,
                "method": "initialize",
                "params": {
                    "clientInfo": {"name": "connected-contract", "version": "1"}
                },
            }
        )
        + "\n"
    )
    process.stdin.flush()
    assert json.loads(process.stdout.readline())["id"] == 1
    try:
        yield process, repo, other, state, config
    finally:
        process.stdin.close()
        try:
            process.wait(timeout=10)
        except subprocess.TimeoutExpired:
            process.terminate()
            process.wait(timeout=5)


def test_connected_memory_uses_target_default_storage(tmp_path):
    with case(tmp_path, namespaced=True) as (p, repo, other, state, config):
        result = call(
            p,
            other,
            "query_memory",
            query="NAMESPACE",
            tier="core",
            response_mode="full",
        )
        assert not result["isError"]
        text = result["content"][0]["text"]
        assert "beta connected-owner-payload" in text
        assert "alpha primary-private-payload" not in text
        assert result["_meta"]["live_settings"]["connected_read_only"] is True
        ack = result["_meta"]["live_settings"]
        assert ack["process_hela_mode"] == "learn"
        assert ack["effective_operation_hela_mode"] == "read_only"
        assert ack["reconnect_required"] is False


@pytest.mark.parametrize(
    "tool,args",
    [
        (
            "begin_session",
            {"current_request": "foreign_only_marker", "response_mode": "full"},
        ),
        (
            "execute_context_flow",
            {
                "steps": [
                    {
                        "id": "q",
                        "tool": "query_memory",
                        "args": {"query": "foreign_only_marker"},
                    }
                ],
                "compression": "none",
                "max_response_bytes": 8192,
            },
        ),
        (
            "execute_context_flow",
            {
                "steps": [
                    {
                        "id": "r",
                        "tool": "query_relationships",
                        "args": {"filepath": "source.py"},
                    }
                ],
                "compression": "none",
                "max_response_bytes": 8192,
            },
        ),
        (
            "query_repository_library",
            {"query": "foreign_only_marker", "max_bytes": 8192},
        ),
    ],
)
def test_connected_reads_leave_target_tree_unchanged(tmp_path, tool, args):
    with case(tmp_path) as (p, repo, other, state, config):
        before = tree(other)
        result = call(p, other, tool, **args)
        assert not result["isError"], result
        assert tree(other) == before


@pytest.mark.parametrize("adopt_binary", [False, True])
def test_connected_root_identity_cannot_be_replaced(tmp_path, adopt_binary):
    with case(tmp_path) as (p, repo, other, state, config):
        assert not call(p, repo, "get_workflow_profile")["isError"]
        other.rename(tmp_path / "original-connected")
        other.mkdir()
        (other / "source.py").write_text("def substituted(): return 3\n")
        if adopt_binary:
            stage = tmp_path / "replacement-native"
            shutil.copy2(tmp_path / "gem-core", stage)
            os.replace(stage, tmp_path / "gem-core")
        result = call(
            p, other, "read_file_chunk", filepath="source.py", start_line=1, end_line=1
        )
        assert result["isError"]
        assert "substituted" not in result["content"][0]["text"]


def test_persisted_policy_change_revokes_session_link(tmp_path):
    with case(tmp_path) as (p, repo, other, state, config):
        assert not call(
            p,
            repo,
            "begin_session",
            session_overrides={"connected_scopes": [str(other)]},
        )["isError"]
        config.write_text(json.dumps({"connected_scopes": [], "workflow_depth": 70}))
        assert call(
            p, other, "read_file_chunk", filepath="source.py", start_line=1, end_line=1
        )["isError"]


def test_missing_connected_directory_can_be_revoked(tmp_path):
    with case(tmp_path) as (p, repo, other, state, config):
        other.rename(tmp_path / "moved-connected")
        preview = call(p, repo, "settings_preview", patch={"connected_scopes": []})
        assert not preview["isError"], preview
        packet = json.loads(preview["content"][0]["text"])
        assert packet["success"]
        result = call(
            p, repo, "settings_apply", preview=packet, preview_id=packet["preview_id"]
        )
        assert not result["isError"], result
        assert json.loads(config.read_text())["connected_scopes"] == []


@pytest.mark.parametrize("relation", ["inside", "ancestor"])
def test_connected_namespace_child_fails_without_process_abort(tmp_path, relation):
    with case(tmp_path, namespaced=True) as (p, repo, other, state, config):
        nested = state / "nested" if relation == "inside" else state.parent
        if relation == "inside":
            nested.mkdir()
        config.write_text(json.dumps({"connected_scopes": [str(nested)]}))
        result = call(p, nested, "get_memory_status")
        assert result["isError"]
        assert p.poll() is None
        assert not call(p, repo, "settings_preview", patch={"connected_scopes": []})[
            "isError"
        ]


def test_revocation_then_hotexec_allows_explicit_fresh_link(tmp_path):
    with case(tmp_path) as (p, repo, other, state, config):
        assert not call(p, repo, "get_workflow_profile")["isError"]
        config.write_text(json.dumps({"connected_scopes": [], "workflow_depth": 70}))
        other.rename(tmp_path / "previous-connected")
        other.mkdir()
        (other / "source.py").write_text("def owner_reapproved(): return 4\n")
        stage = tmp_path / "replacement-native"
        shutil.copy2(tmp_path / "gem-core", stage)
        os.replace(stage, tmp_path / "gem-core")
        assert not call(p, repo, "get_workflow_profile")["isError"]
        config.write_text(
            json.dumps({"connected_scopes": [str(other)], "workflow_depth": 70})
        )
        result = call(
            p, other, "read_file_chunk", filepath="source.py", start_line=1, end_line=1
        )
        assert not result["isError"], result
        assert "owner_reapproved" in result["content"][0]["text"]


def test_connected_genesis_uses_target_default_and_restores_primary_namespace(tmp_path):
    def foundation(result):
        assert not result["isError"], result
        return json.loads(result["content"][0]["text"])["project_genesis"]

    with case(tmp_path, namespaced=True) as (p, repo, other, state, _config):
        primary_default = repo / ".agents/memory/project_genesis.md"
        primary_default.parent.mkdir(exist_ok=True)
        primary_default.write_text(
            "# Default origin\nprimary-default-genesis-marker.\n"
        )
        primary_genesis = state / "memory/project_genesis.md"
        primary_text = (
            "# Primary namespace origin\n"
            "genesisroute primary-namespace-private-marker.\n"
        )
        primary_genesis.write_text(primary_text)
        target_genesis = other / ".agents/memory/project_genesis.md"
        target_text = (
            "# Connected owner origin\ngenesisroute connected-owner-genesis-marker.\n"
        )
        target_genesis.write_text(target_text)
        before_primary = foundation(
            call(p, repo, "begin_session", response_mode="full")
        )
        assert before_primary["status"] == "available"
        assert before_primary["repo_scope"] == str(repo)
        assert before_primary["text"] == primary_text

        target_before = tree(other)
        target_startups = [
            foundation(call(p, other, "begin_session", response_mode=mode))
            for mode in ("compact", "full")
        ]
        assert target_startups[0] == target_startups[1]
        assert target_startups[0]["status"] == "available"
        assert target_startups[0]["repo_scope"] == str(other)
        assert target_startups[0]["text"] == target_text
        assert (
            target_startups[0]["sha256"]
            == hashlib.sha256(target_text.encode("utf-8")).hexdigest()
        )
        result = call(
            p,
            other,
            "query_memory",
            query="genesisroute",
            tier="genesis",
            retrieval_mode="lexical",
            response_mode="full",
        )
        assert not result["isError"], result
        evidence = result["content"][0]["text"]
        assert "connected-owner-genesis-marker" in evidence
        assert "primary-namespace-private-marker" not in evidence
        assert "primary-default-genesis-marker" not in evidence
        ack = result["_meta"]["live_settings"]
        assert ack["connected_read_only"] is True
        assert ack["retrieval_repo_scope"] == str(other)
        assert tree(other) == target_before
        assert (
            foundation(call(p, repo, "begin_session", response_mode="full"))
            == before_primary
        )

        # Removing this test-owned target record must not fall back to A's
        # namespace, and the temporary connected guard must still restore A.
        target_genesis.unlink()
        missing_before = tree(other)
        missing = foundation(call(p, other, "begin_session", response_mode="full"))
        assert missing["repo_scope"] == str(other)
        assert missing["status"] == "missing"
        assert "text" not in missing and "sha256" not in missing
        refused = call(
            p,
            other,
            "query_memory",
            query="genesisroute",
            tier="genesis",
            retrieval_mode="lexical",
            response_mode="full",
        )
        assert refused["isError"] is True
        response_text = json.dumps(refused)
        for marker in (
            "primary-namespace-private-marker",
            "primary-default-genesis-marker",
            "connected-owner-genesis-marker",
        ):
            assert marker not in response_text
        assert tree(other) == missing_before
        assert (
            foundation(call(p, repo, "begin_session", response_mode="compact"))
            == before_primary
        )
        assert primary_genesis.read_text() == primary_text
