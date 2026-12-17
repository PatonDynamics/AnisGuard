"""Repository memory stays available while its ordinary source index is unavailable."""

from __future__ import annotations

import json
import os
import select
import subprocess
from contextlib import contextmanager

import pytest


def _memory(repo):
    directory = repo / ".agents" / "memory"
    directory.mkdir(parents=True)
    (directory / "core_memory.md").write_text(
        "# Core Memory\n\n## Decisions\nThe corequartz decision preserves the original owner condition.\n"
    )
    (directory / "episodic_memory.md").write_text(
        "### Episode 2026-10-23T10:00:00Z\n- Kind: decision\n- Summary: episodicquartz retains the reviewed exception.\n- Evidence: isolated native fixture\n- Confidence: verified\n- Temporal-status: active\n- Observed-at: 2026-10-23T10:00:00Z\n"
    )
    (directory / "archival_memory.md").write_text(
        "### Archived episode 2026-10-22T10:00:00Z\n- Summary: archivalquartz preserves historical context.\n- Temporal-status: archived\n"
    )
    return directory


@contextmanager
def _native(binary, repo, tmp_path):
    home = tmp_path / "isolated-home"
    home.mkdir(exist_ok=True)
    # A directory cannot be replaced by the ordinary serialized source index.
    # Memory queries must neither require nor remove this existing artifact.
    unavailable_index = repo / ".agents" / "unavailable-source-index"
    unavailable_index.mkdir()
    env = dict(
        os.environ,
        ANISGUARD_REPO_ROOT=str(repo),
        GEM_CORE_INDEX_PATH=str(unavailable_index),
        ANISGUARD_HELA_MODE="off",
    )
    env["HOME"] = str(home)
    env["USERPROFILE"] = str(home)
    env.pop("ANISGUARD_GLOBAL_MEMORY_ROOT", None)
    proc = subprocess.Popen(
        [str(binary), "mcp"],
        cwd=repo,
        env=env,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    try:
        answer = _request(
            proc,
            {
                "jsonrpc": "2.0",
                "id": 1,
                "method": "initialize",
                "params": {
                    "protocolVersion": "2024-11-05",
                    "capabilities": {},
                    "clientInfo": {"name": "memory-independence", "version": "1"},
                },
            },
        )
        assert "capabilities" in answer["result"]
        proc.stdin.write(
            json.dumps(
                {"jsonrpc": "2.0", "method": "notifications/initialized", "params": {}}
            )
            + "\n"
        )
        proc.stdin.flush()
        yield proc, unavailable_index
    finally:
        proc.stdin.close()
        try:
            proc.wait(timeout=3)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait(timeout=3)
        proc.stdout.close()
        proc.stderr.close()


def _request(proc, request):
    proc.stdin.write(json.dumps(request) + "\n")
    proc.stdin.flush()
    ready, _, _ = select.select([proc.stdout], [], [], 10)
    assert ready, (
        "native memory operation did not complete within its bounded fixture deadline"
    )
    line = proc.stdout.readline()
    assert line, "native process closed before returning memory evidence"
    return json.loads(line)


def _query(proc, repo, tier, text):
    return _request(
        proc,
        {
            "jsonrpc": "2.0",
            "id": 2,
            "method": "tools/call",
            "params": {
                "name": "query_memory",
                "arguments": {
                    "repo_scope": str(repo),
                    "tier": tier,
                    "query": text,
                    "retrieval_mode": "lexical",
                },
            },
        },
    )["result"]


@pytest.mark.parametrize(
    "tier,marker",
    [
        ("core", "corequartz"),
        ("episodic", "episodicquartz"),
        ("archival", "archivalquartz"),
    ],
)
def test_memory_tier_does_not_depend_on_writable_source_index(
    experimental_core_binary, tmp_path, tier, marker
):
    repo = tmp_path / "repo"
    _memory(repo)
    (repo / "source.py").write_text("def unrelated_source(): return 'source-only'\n")
    with _native(experimental_core_binary, repo, tmp_path) as (proc, index):
        result = _query(proc, repo, tier, marker)
        assert result["isError"] is False
        evidence = result["content"][0]["text"].split(
            "## Scoped Repository Evidence", 1
        )[1]
        assert marker in evidence
        assert "source.py" not in evidence
        assert index.is_dir() and list(index.iterdir()) == []


def test_same_process_reads_current_memory_without_source_rebuild(
    experimental_core_binary, tmp_path
):
    repo = tmp_path / "repo"
    memory = _memory(repo)
    with _native(experimental_core_binary, repo, tmp_path) as (proc, index):
        assert _query(proc, repo, "episodic", "episodicquartz")["isError"] is False
        path = memory / "episodic_memory.md"
        path.write_text(path.read_text().replace("episodicquartz", "updatedquartz"))
        result = _query(proc, repo, "episodic", "updatedquartz")
        evidence = result["content"][0]["text"].split(
            "## Scoped Repository Evidence", 1
        )[1]
        assert result["isError"] is False and "updatedquartz" in evidence
        assert "episodicquartz" not in evidence
        assert index.is_dir()


def test_memory_snapshot_refuses_foreign_symlink(experimental_core_binary, tmp_path):
    repo = tmp_path / "repo"
    memory = _memory(repo)
    foreign = tmp_path / "foreign.md"
    foreign.write_text("# Core\nforeignsecretquartz must never cross repositories\n")
    path = memory / "core_memory.md"
    path.unlink()
    path.symlink_to(foreign)
    with _native(experimental_core_binary, repo, tmp_path) as (proc, _):
        result = _query(proc, repo, "core", "foreignsecretquartz")
        assert result["isError"] is True
        assert "must never cross repositories" not in result["content"][0]["text"]
