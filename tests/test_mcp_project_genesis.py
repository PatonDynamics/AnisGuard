"""Reference gateway foundation startup and repository-tier dispatch contract."""

import asyncio
import hashlib
import json
import os
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import mcp_server as gateway  # noqa: E402
from anisguard.core import storage_layout  # noqa: E402


@pytest.fixture
def repo(tmp_path, monkeypatch):
    root = tmp_path / "repo"
    (root / ".agents/memory").mkdir(parents=True)
    monkeypatch.setenv("ANISGUARD_REPO_ROOT", str(root))
    monkeypatch.setattr(storage_layout, "_PROCESS_STATE_ROOT", None)
    return root


def _call(root, **args):
    result = asyncio.run(
        gateway.call_tool("begin_session", {"repo_scope": str(root), **args})
    )
    return result.content[0].text


def test_reference_startup_delivers_exact_foundation_and_declares_limits(repo):
    text = "# Project Genesis\nreferencequartz original café purpose.\n"
    raw = text.encode()
    path = repo / ".agents/memory/project_genesis.md"
    path.write_bytes(raw)
    before = path.stat().st_ino, path.read_bytes()
    compact = json.loads(_call(repo))
    full = json.loads(_call(repo, response_mode="full"))
    assert compact["project_genesis"] == full["project_genesis"]
    genesis = compact["project_genesis"]
    assert genesis["status"] == "available" and genesis["text"] == text
    assert genesis["sha256"] == hashlib.sha256(raw).hexdigest()
    assert genesis["utf8_bytes"] == len(raw)
    assert compact["server"]["implementation"] == "python_reference_gateway"
    assert compact["memory"]["state"] == "unavailable"
    assert compact["conversation_context"]["status"] == "unavailable"
    assert before == (path.stat().st_ino, path.read_bytes())


def test_reference_missing_foundation_stays_explicit_and_is_not_created(repo):
    assert json.loads(_call(repo))["project_genesis"]["status"] == "missing"
    assert not (repo / ".agents/memory/project_genesis.md").exists()


def test_reference_startup_requires_exact_bound_scope(repo):
    result = asyncio.run(
        gateway.call_tool("begin_session", {"repo_scope": str(repo / ".." / "repo")})
    )
    assert result.isError is True
    assert result.content[0].text.startswith("Error:")


def test_reference_namespace_foundation_uses_only_declared_state_root(
    repo, tmp_path, monkeypatch
):
    (repo / ".agents/memory/project_genesis.md").write_text("defaultmarker")
    state = tmp_path / "separate-state"
    (state / "memory").mkdir(parents=True)
    path = state / "memory/project_genesis.md"
    path.write_text("namespacegenesis")
    monkeypatch.setattr(storage_layout, "_PROCESS_STATE_ROOT", str(state))
    packet = json.loads(_call(repo))
    assert packet["project_genesis"]["text"] == "namespacegenesis"
    assert gateway._path_allowed_for_scope(str(path), str(repo))
    assert not gateway._path_allowed_for_scope(
        str(repo / ".agents/memory/project_genesis.md"), str(repo)
    )
    (state / "memory/work_journal.md").write_text("unreviewed namespace journal")
    assert not gateway._path_allowed_for_scope(
        str(state / "memory/work_journal.md"), str(repo)
    )
    assert gateway._index_path_for_scope_root(str(repo)) == str(
        state / "anisguard-index.bin"
    )


def test_reference_genesis_query_passes_explicit_tier_to_real_native_cli(
    repo, monkeypatch
):
    calls = []
    monkeypatch.setattr(gateway.os.path, "exists", lambda _p: True)
    monkeypatch.setattr(gateway, "_ensure_index_fresh", lambda *_a: (True, "current"))

    def invoke(args, **kwargs):
        calls.append((args, kwargs))
        return SimpleNamespace(returncode=0, stdout="native fixture output", stderr="")

    monkeypatch.setattr(gateway.subprocess, "run", invoke)
    ready, _ = gateway._run_native_query(
        str(repo),
        "genesisquartz",
        False,
        {
            name: None
            for name in (
                "preliminary_query_id",
                "gap_source_question_id",
                "gap_query",
                "gap_reason",
                "gap_cycle",
            )
        },
        tier="genesis",
    )
    assert ready
    assert calls[0][0][1:4] == ["format-context", "--tier", "genesis"]
    assert calls[0][1]["cwd"] == str(repo)


def test_reference_schema_and_validation_expose_only_repository_genesis(repo):
    tools = {tool.name: tool for tool in gateway.get_registered_tools()}
    assert tools["begin_session"].inputSchema["required"] == ["repo_scope"]
    assert "genesis" in tools["query_memory"].inputSchema["properties"]["tier"]["enum"]
    assert gateway._query_memory_output(
        {"query": "genesis", "tier": "invented"}, str(repo)
    ).startswith("Error:")
    with pytest.raises(ValueError, match=str(gateway.CONTINUITY_PACKET_MAX_BYTES)):
        gateway._repository_evidence_settings(
            {"continuity_packet_max_bytes": gateway.CONTINUITY_PACKET_MAX_BYTES + 1}
        )


@pytest.mark.parametrize("tier", ["core", "episodic", "archival", "genesis"])
def test_reference_exact_memory_query_uses_native_snapshot_without_source_refresh(
    repo, tmp_path, monkeypatch, experimental_core_binary, tier
):
    memory = repo / ".agents/memory"
    for name in (
        "core_memory.md",
        "episodic_memory.md",
        "archival_memory.md",
        "project_genesis.md",
    ):
        (memory / name).write_text(
            "# Authored memory\ngatewaymemoryquartz preserves owner intent.\n"
        )
    denied = repo / "denied.py"
    denied.write_text("unrelatedsecret = 1\n")
    denied.chmod(0)
    if os.access(denied, os.R_OK):
        pytest.skip("This fixture requires ordinary-user read permissions")
    backend = tmp_path / "reference-backend"
    backend.mkdir()
    (backend / "gem-core").symlink_to(experimental_core_binary)
    monkeypatch.setattr(gateway, "__file__", str(backend / "mcp_server.py"))

    def source_refresh_forbidden(*_args, **_kwargs):
        raise AssertionError("Exact memory tiers must not refresh the source index")

    monkeypatch.setattr(gateway, "_ensure_index_fresh", source_refresh_forbidden)
    gaps = {
        name: None
        for name in (
            "preliminary_query_id",
            "gap_source_question_id",
            "gap_query",
            "gap_reason",
            "gap_cycle",
        )
    }
    ready, output = gateway._run_native_query(
        str(repo), "gatewaymemoryquartz", False, gaps, tier=tier
    )
    assert ready, output
    assert "gatewaymemoryquartz" in output
    assert "denied.py" not in output
    assert not (repo / ".agents/anisguard-index.bin").exists()


@pytest.mark.parametrize(
    "relative",
    [
        "subrepo/.agents/memory/project_genesis.md",
        "subrepo/.agents/memory/PROJECT_GENESIS.md",
        "subrepo/.AGENTS/MEMORY/project_genesis.md",
        "subrepo/.AGENTS/MEMORY/PROJECT_GENESIS.md",
        ".agents/memory/PROJECT_GENESIS.md",
        ".AGENTS/MEMORY/project_genesis.md",
    ],
)
def test_reference_filter_excludes_nested_repository_foundation(repo, relative):
    canonical = repo / ".agents/memory/project_genesis.md"
    canonical.write_text("canonical owner foundation")
    nested = repo / relative
    nested.parent.mkdir(parents=True, exist_ok=True)
    nested.write_text("foreignsubreposecret")
    assert gateway._path_allowed_for_scope(str(canonical), str(repo))
    assert not gateway._path_allowed_for_scope(str(nested), str(repo))
    assert not gateway._path_allowed_for_scope(nested.as_uri(), str(repo))
    outlines = (
        "### [Tier 2: Outlines & Surrounding Logic]\n\n"
        f"*   **File:** `{nested}` — *Max Score: 100.0*\n"
        "    * `foreignsubreposecret`\n\n"
        f"*   **File:** `{canonical}` — *Max Score: 10.0*\n"
        "    * `canonical owner foundation`\n"
    )
    filtered = gateway._filter_tier2_to_scope(outlines, str(repo))
    assert "foreignsubreposecret" not in filtered
    assert str(nested) not in filtered
    assert "canonical owner foundation" in filtered
    assert str(canonical) in filtered
