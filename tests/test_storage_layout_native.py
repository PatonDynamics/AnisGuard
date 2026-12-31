"""Executable source/state isolation; every repository and record is test-authored."""

import json
import os
import subprocess
from pathlib import Path

import pytest

from anisguard.controller.context_controller_native import (
    NativeEvidence,
    NativeEvidenceError,
)

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture
def binary(request):
    configured = os.environ.get("ANISGUARD_STORAGE_TEST_BINARY")
    if configured is None:
        return request.getfixturevalue("experimental_core_binary")
    binary = Path(configured).expanduser().resolve()
    assert binary.is_file() and os.access(binary, os.X_OK), (
        "ANISGUARD_STORAGE_TEST_BINARY must name an executable file"
    )
    return binary


def memory(root, marker):
    folder = root / "memory"
    folder.mkdir(parents=True)
    for tier in ("core", "episodic", "archival"):
        (folder / (tier + "_memory.md")).write_text(
            f"# {tier} memory\n\n### Isolation fixture\n- Summary: {marker} {tier} namespace evidence\n"
        )
    return folder


def test_native_same_real_source_two_state_roots_no_cross_read(
    binary, tmp_path, monkeypatch
):
    repo = tmp_path / "source"
    repo.mkdir()
    (repo / "engine.py").write_text("namespace_engine = 'source-real'\n")
    memory(repo / ".agents", "developer_private_unique_marker")
    for relative in (
        "working/private.json",
        "experimental-controller/learning/private.json",
    ):
        path = repo / ".agents" / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text('{"private":"developer_private_unique_marker"}')
    for label in ("product", "other-product"):
        state = tmp_path / label
        memory(state, "selected_" + label)
        monkeypatch.setenv("ANISGUARD_STATE_ROOT", str(state))
        monkeypatch.setenv("ANISGUARD_REPO_ROOT", str(repo))
        with NativeEvidence(binary, repo) as native:
            assert native.repo == repo
            candidates = native.retrieve(
                "namespace evidence", tier="all", memory_only=True
            )
            assert candidates
            assert all("selected_" + label in item["content"] for item in candidates)
            assert "developer_private_unique_marker" not in json.dumps(
                native.retrieve("developer_private_unique_marker", tier="all")
            )
            assert not native.retrieve("developer_private_unique_marker", tier="source")
            rendered = native.render("namespace evidence", [candidates[0]["id"]])
            assert "selected_" + label in rendered["packet"]
            with pytest.raises(NativeEvidenceError, match="unknown request field"):
                native._request(
                    {
                        "op": "retrieve",
                        "query": "namespace",
                        "state_root": str(repo / ".agents"),
                    }
                )


def test_native_default_layout_memory_compatibility(binary, tmp_path, monkeypatch):
    monkeypatch.delenv("ANISGUARD_STATE_ROOT", raising=False)
    memory(tmp_path / ".agents", "default_namespace_marker")
    with NativeEvidence(binary, tmp_path) as native:
        candidates = native.retrieve(
            "default_namespace_marker", tier="all", memory_only=True
        )
        assert candidates
        assert all("default_namespace_marker" in item["content"] for item in candidates)


def test_native_mcp_queries_and_checkpoints_write_only_selected_namespace(
    binary, tmp_path
):
    repo = tmp_path / "source"
    repo.mkdir()
    (repo / "engine.py").write_text("namespace_engine = True\n")
    dev = memory(repo / ".agents", "developer_private_unique_marker")
    before = {p.name: p.read_bytes() for p in dev.iterdir()}
    state = tmp_path / "product"
    chosen = memory(state, "selected_product_marker")
    env = dict(
        os.environ,
        ANISGUARD_REPO_ROOT=str(repo),
        ANISGUARD_STATE_ROOT=str(state),
        ANISGUARD_HELA_MODE="off",
        HOME=str(tmp_path / "home"),
        USERPROFILE=str(tmp_path / "home"),
    )
    for key in (
        "GEM_CORE_INDEX_PATH",
        "ANISGUARD_HELA_STATE_PATH",
        "ANISGUARD_GLOBAL_MEMORY_ROOT",
    ):
        env.pop(key, None)
    messages = [
        {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "initialize",
            "params": {
                "protocolVersion": "2025-06-18",
                "capabilities": {},
                "clientInfo": {"name": "authored-storage-fixture", "version": "1"},
            },
        }
    ]

    def call(number, name, **arguments):
        messages.append(
            {
                "jsonrpc": "2.0",
                "id": number,
                "method": "tools/call",
                "params": {
                    "name": name,
                    "arguments": {"repo_scope": str(repo), **arguments},
                },
            }
        )

    call(
        2,
        "record_memory_checkpoint",
        kind="fix",
        summary="selected_checkpoint_marker",
        evidence="Authored isolated fixture",
        confidence="verified",
        state_root=str(repo / ".agents"),
    )
    call(3, "query_memory", query="namespace engine", tier="source")
    call(4, "get_memory_status")
    call(
        5,
        "read_file_chunk",
        filepath=".agents/memory/core_memory.md",
        start_line=1,
        end_line=10,
    )
    foreign = tmp_path / "foreign/memory/core_memory.md"
    foreign.parent.mkdir(parents=True)
    foreign.write_text("foreign_private_marker")
    call(6, "query_memory", query="selected_product_marker", tier="core")
    call(
        7,
        "read_file_chunk",
        filepath=str(chosen / "core_memory.md"),
        start_line=1,
        end_line=10,
    )
    call(8, "read_file_chunk", filepath=str(foreign), start_line=1, end_line=10)
    call(
        9,
        "read_file_chunk",
        filepath=str(dev / "core_memory.md"),
        start_line=1,
        end_line=10,
    )
    result = subprocess.run(
        [str(binary), "mcp"],
        input="".join(json.dumps(m) + "\n" for m in messages),
        cwd=repo,
        env=env,
        text=True,
        capture_output=True,
        timeout=30,
    )
    assert result.returncode == 0, result.stderr
    rows = {
        row["id"]: row
        for row in map(json.loads, result.stdout.splitlines())
        if "id" in row
    }
    assert "checkpoint recorded" in rows[2]["result"]["content"][0]["text"].lower()
    assert "selected_checkpoint_marker" in (chosen / "episodic_memory.md").read_text()
    assert {p.name: p.read_bytes() for p in dev.iterdir()} == before
    assert (state / "gem_index.bin").is_file()
    assert "developer_private_unique_marker" not in json.dumps(rows)
    assert "error" in rows[5]["result"]["content"][0]["text"].lower()
    memory_query = rows[6]["result"]["content"][0]["text"]
    actual_pointer = str(chosen / "core_memory.md")
    assert actual_pointer in memory_query
    assert "selected_product_marker" in memory_query
    assert "selected_product_marker" in rows[7]["result"]["content"][0]["text"]
    for denied in (8, 9):
        assert "error" in rows[denied]["result"]["content"][0]["text"].lower()
    assert "foreign_private_marker" not in json.dumps(rows)
    assert str(state) in json.dumps(rows[1])
    assert str(repo) in json.dumps(rows[1])


@pytest.mark.parametrize("kind", ["relative", "symlink"])
def test_native_refuses_invalid_process_root(binary, tmp_path, kind):
    state = tmp_path / "state"
    state.mkdir()
    linked = tmp_path / "linked"
    linked.symlink_to(state, target_is_directory=True)
    env = dict(
        os.environ,
        ANISGUARD_STATE_ROOT="relative" if kind == "relative" else str(linked),
    )
    result = subprocess.run(
        [str(binary), "experimental-controller", str(tmp_path)],
        input="",
        env=env,
        text=True,
        capture_output=True,
        timeout=10,
    )
    assert result.returncode != 0
    assert "state root" in result.stdout.lower()
    assert not list(state.iterdir())


def test_packaged_electron_output_excluded_while_maintained_html_remains(
    binary, tmp_path, monkeypatch
):
    monkeypatch.delenv("ANISGUARD_STATE_ROOT", raising=False)
    bundle = tmp_path / "apps/desktop/release/linux-unpacked"
    (bundle / "resources").mkdir(parents=True)
    (bundle / "resources/app.asar").write_bytes(b"authored fixture")
    (bundle / "LICENSES.chromium.html").write_bytes(b"x" * (8 * 1024 * 1024 + 1))
    (tmp_path / "release").mkdir()
    (tmp_path / "release/maintained.html").write_text(
        "<h1>maintained_html_marker</h1>\n"
    )
    with NativeEvidence(binary, tmp_path) as native:
        candidates = native.retrieve("maintained_html_marker")
        assert candidates
        assert all(item["path"] == "release/maintained.html" for item in candidates)


def test_external_memory_graph_hashes_and_render_drift_use_same_process_namespace(
    binary, tmp_path
):
    repo = tmp_path / "source"
    repo.mkdir()
    state = tmp_path / "product"
    memory(state, "selected_graph_marker")
    env = dict(
        os.environ,
        PYTHONPATH=str(ROOT),
        PYTHONDONTWRITEBYTECODE="1",
        ANISGUARD_STATE_ROOT=str(state),
        ANISGUARD_REPO_ROOT=str(repo),
    )
    program = r"""
import copy, sys
from pathlib import Path
from anisguard.controller.context_controller_native import NativeEvidence, NativeEvidenceError
from tests.test_context_controller_native_configurable import _build_native_graph
repo = Path(sys.argv[2])
with NativeEvidence(sys.argv[1], repo) as native:
    assert native.storage_layout['state_root'] == sys.argv[3]
    candidates = native.retrieve('namespace evidence', tier='all', memory_only=True)
    assert candidates
    request = {'schema_version':1, 'request_id':'namespace-graph', 'repo_scope':str(repo), 'text':'Explain namespace evidence', 'project_purpose':'Authored fixture', 'observations':[], 'constraints':[]}
    graph = _build_native_graph(request, {}, [], candidates)
    forged = copy.deepcopy(graph)
    next(node for node in forged['nodes'] if node['type'] == 'candidate')['source_identity']['source_sha256'] = '0' * 64
    try:
        native.prepare_graph(forged)
    except NativeEvidenceError as error:
        assert 'identity drifted' in str(error)
    else:
        raise AssertionError('forged memory hash accepted')
    native.prepare_graph(graph)
    for record in (Path(sys.argv[3]) / 'memory').iterdir():
        record.write_text(record.read_text() + '\nchanged_after_snapshot\n')
    try:
        native.render('namespace evidence', [candidates[0]['id']])
    except NativeEvidenceError as error:
        assert 'drift' in str(error)
    else:
        raise AssertionError('drifted namespace record rendered')
"""
    result = subprocess.run(
        [os.sys.executable, "-c", program, str(binary), str(repo), str(state)],
        env=env,
        text=True,
        capture_output=True,
        timeout=30,
    )
    assert result.returncode == 0, result.stderr


def test_explicit_namespace_refuses_hardlinked_curated_memory(binary, tmp_path):
    repo = tmp_path / "source"
    repo.mkdir()
    dev = memory(repo / ".agents", "developer_hardlink_private_marker")
    state = tmp_path / "product"
    chosen = state / "memory"
    chosen.mkdir(parents=True)
    before = {}
    for record in dev.iterdir():
        before[record.name] = record.read_bytes()
        os.link(record, chosen / record.name)
    env = dict(
        os.environ, ANISGUARD_STATE_ROOT=str(state), ANISGUARD_REPO_ROOT=str(repo)
    )
    query = {
        "op": "retrieve",
        "query": "developer_hardlink_private_marker",
        "tier": "all",
        "memory_only": True,
    }
    result = subprocess.run(
        [str(binary), "experimental-controller", str(repo)],
        input=json.dumps(query) + "\n",
        env=env,
        text=True,
        capture_output=True,
        timeout=20,
    )
    assert result.returncode != 0, "hard-linked namespace memory was accepted"
    assert "hard-link" in result.stdout.lower()
    assert "developer_hardlink_private_marker" not in result.stdout
    assert {p.name: p.read_bytes() for p in dev.iterdir()} == before
