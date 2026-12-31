"""Real native MCP delivery and isolation of the owner-authored foundation."""

import hashlib
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from working_set import invoke_native_tool  # noqa: E402


@pytest.fixture
def world(tmp_path, monkeypatch, experimental_core_binary):
    repo = tmp_path / "repo"
    (repo / ".git").mkdir(parents=True)
    memory = repo / ".agents/memory"
    memory.mkdir(parents=True)
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.delenv("ANISGUARD_STATE_ROOT", raising=False)
    monkeypatch.delenv("ANISGUARD_GLOBAL_MEMORY_ROOT", raising=False)
    monkeypatch.setenv("ANISGUARD_HELA_MODE", "off")
    (memory / "core_memory.md").write_text("# Core\nordinarytemporalmarker\n")
    (repo / "source.py").write_text("sourceonlymarker = 1\n")

    def call(tool, **args):
        return invoke_native_tool(
            repo,
            tool,
            args,
            binary_path=experimental_core_binary,
            home=home,
            index_path=tmp_path / "index.bin",
        )

    return repo, memory, call


def _packet(result):
    assert result["success"], result["content"]
    return json.loads(result["content"])


def _evidence(result):
    packet = _packet(result)["packet"]
    return packet.split("## Scoped Repository Evidence", 1)[-1]


def test_compact_and_full_startup_deliver_complete_utf8_foundation(world):
    repo, memory, call = world
    text = "# Project Genesis\nOrigin genesisquartz: café, Māori, 日本語.\n"
    raw = text.encode("utf-8")
    path = memory / "project_genesis.md"
    path.write_bytes(raw)
    identity = path.stat().st_ino, hashlib.sha256(raw).hexdigest()
    compact = _packet(call("begin_session", response_mode="compact"))
    full = _packet(call("begin_session", response_mode="full"))
    assert compact["project_genesis"] == full["project_genesis"]
    genesis = compact["project_genesis"]
    assert genesis == {
        "schema_version": 1,
        "repo_scope": str(repo),
        "relative_path": ".agents/memory/project_genesis.md",
        "automatic_rotation": False,
        "authority": "repository_reference",
        "status": "available",
        "text": text,
        "sha256": hashlib.sha256(raw).hexdigest(),
        "utf8_bytes": len(raw),
    }
    assert compact["accounting"]["components"]["project_genesis"]["emitted"] > len(raw)
    assert identity == (
        path.stat().st_ino,
        hashlib.sha256(path.read_bytes()).hexdigest(),
    )


@pytest.mark.parametrize("tier", ["genesis", "all"])
def test_foundation_is_searchable_as_repository_memory(world, tier):
    _repo, memory, call = world
    (memory / "project_genesis.md").write_text(
        "# Origin\ngenesisquartz keeps the original owner purpose.\n"
    )
    evidence = _evidence(
        call("query_memory", query="genesisquartz", tier=tier, retrieval_mode="lexical")
    )
    assert "project_genesis.md" in evidence
    assert "genesisquartz" in evidence
    assert "source.py" not in evidence


def test_source_and_global_tiers_cannot_return_repository_genesis(world):
    _repo, memory, call = world
    (memory / "project_genesis.md").write_text(
        "# Origin\ngenesisquartz original repository purpose.\n"
    )
    source = _evidence(
        call(
            "query_memory",
            query="genesisquartz",
            tier="source",
            retrieval_mode="lexical",
        )
    )
    assert "project_genesis.md" not in source
    assert (
        call("query_global_memory", query="genesisquartz", tier="genesis")["success"]
        is False
    )


@pytest.mark.parametrize(
    "kind", ["missing", "oversized", "invalid_utf8", "symlink", "hardlink"]
)
def test_unavailable_foundation_never_delivers_partial_or_foreign_bytes(
    world, tmp_path, kind
):
    _repo, memory, call = world
    path = memory / "project_genesis.md"
    if kind == "oversized":
        path.write_bytes(b"x" * 8193)
    elif kind == "invalid_utf8":
        path.write_bytes(b"invalidutf8marker\xff")
    elif kind in {"symlink", "hardlink"}:
        foreign = tmp_path / "foreign.md"
        foreign.write_text("foreignfoundationsecret")
        if kind == "symlink":
            path.symlink_to(foreign)
        else:
            os.link(foreign, path)
    genesis = _packet(call("begin_session"))["project_genesis"]
    assert genesis["status"] == ("missing" if kind == "missing" else "unavailable")
    assert "text" not in genesis and "sha256" not in genesis
    assert "foreignfoundationsecret" not in json.dumps(genesis)
    assert not call(
        "query_memory", query="foundation", tier="genesis", retrieval_mode="lexical"
    )["success"]
    source = _evidence(
        call(
            "query_memory",
            query="sourceonlymarker",
            tier="source",
            retrieval_mode="lexical",
        )
    )
    assert "source.py" in source and "project_genesis.md" not in source
    core = _evidence(
        call(
            "query_memory",
            query="ordinarytemporalmarker",
            tier="core",
            retrieval_mode="lexical",
        )
    )
    assert "core_memory.md" in core and "project_genesis.md" not in core


def test_namespaced_foundation_excludes_repository_default(
    world, tmp_path, monkeypatch
):
    _repo, memory, call = world
    (memory / "project_genesis.md").write_text("# Origin\ndefaultfoundationmarker\n")
    namespace = tmp_path / "separate-state"
    (namespace / "memory").mkdir(parents=True)
    (namespace / "memory/project_genesis.md").write_text(
        "# Origin\nnamespacefoundationmarker\n"
    )
    monkeypatch.setenv("ANISGUARD_STATE_ROOT", str(namespace))
    genesis = _packet(call("begin_session"))["project_genesis"]
    assert "namespacefoundationmarker" in genesis["text"]
    assert "defaultfoundationmarker" not in genesis["text"]
    evidence = _evidence(
        call(
            "query_memory",
            query="namespacefoundationmarker",
            tier="genesis",
            retrieval_mode="lexical",
        )
    )
    assert "namespacefoundationmarker" in evidence
    assert "defaultfoundationmarker" not in evidence


def test_checkpoint_rotation_does_not_rewrite_or_archive_genesis(world):
    _repo, memory, call = world
    path = memory / "project_genesis.md"
    path.write_text("# Origin\ngenesisquartz stable authored foundation.\n")
    before = path.stat().st_ino, path.read_bytes()
    episodes = "\n".join(
        f"### Episode 2026-10-{day:02d}T10:00:00Z\n- Kind: decision\n"
        f"- Summary: oldcheckpointmarker{day} preserves a reviewed condition.\n"
        f"- Evidence: isolated fixture {day}\n- Temporal-status: active\n"
        for day in range(1, 14)
    )
    (memory / "episodic_memory.md").write_text(episodes)
    result = call(
        "record_memory_checkpoint",
        kind="decision",
        summary="New checkpoint preserves a reviewed owner condition.",
        evidence="Isolated lifecycle fixture.",
        next_step="Verify the foundation remains unchanged.",
        confidence="verified",
    )
    assert result["success"], result["content"]
    assert (memory / "archival_memory.md").exists(), (
        "The fixture must exercise real temporal rotation"
    )
    assert before == (path.stat().st_ino, path.read_bytes())
    assert "genesisquartz" not in (memory / "archival_memory.md").read_text()


def test_foundation_limit_counts_utf8_bytes_and_keeps_the_boundary_intact(world):
    _repo, memory, call = world
    text = "é" * 4096
    path = memory / "project_genesis.md"
    path.write_text(text, encoding="utf-8")
    genesis = _packet(call("begin_session"))["project_genesis"]
    assert genesis["status"] == "available"
    assert genesis["utf8_bytes"] == 8192 and genesis["text"] == text
    path.write_text(text + "a", encoding="utf-8")
    rejected = _packet(call("begin_session"))["project_genesis"]
    assert rejected["status"] == "unavailable" and "text" not in rejected
    assert path.read_text(encoding="utf-8") == text + "a"


@pytest.mark.parametrize("tier", ["core", "episodic", "archival", "genesis"])
def test_cli_exact_memory_tiers_ignore_unreadable_unrelated_source(
    world, tmp_path, experimental_core_binary, tier
):
    repo, memory, _call = world
    for name in (
        "core_memory.md",
        "episodic_memory.md",
        "archival_memory.md",
        "project_genesis.md",
    ):
        (memory / name).write_text(
            "# Authored memory\nclimemoryquartz keeps the original condition.\n"
        )
    denied = repo / "denied.py"
    denied.write_text("unrelatedsecret = 1\n")
    denied.chmod(0)
    if os.access(denied, os.R_OK):
        pytest.skip("This fixture requires ordinary-user read permissions")
    index = tmp_path / "unbuilt-source-index.bin"
    env = {
        **os.environ,
        "ANISGUARD_REPO_ROOT": str(repo),
        "GEM_CORE_INDEX_PATH": str(index),
        "HOME": str(tmp_path / "cli-home"),
    }
    result = subprocess.run(
        [
            str(experimental_core_binary),
            "format-context",
            "--tier",
            tier,
            "climemoryquartz",
        ],
        cwd=repo,
        env=env,
        capture_output=True,
        text=True,
        timeout=15,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert "climemoryquartz" in result.stdout
    assert "denied.py" not in result.stdout
    assert "denied.py" not in result.stderr
    assert "Skipping unreadable file" not in result.stderr
    assert not index.exists(), "An exact memory tier must not create a source index"
    source = subprocess.run(
        [
            str(experimental_core_binary),
            "format-context",
            "--tier",
            "source",
            "unrelatedsecret",
        ],
        cwd=repo,
        env=env,
        capture_output=True,
        text=True,
        timeout=15,
    )
    assert source.returncode == 0, source.stdout + source.stderr
    assert "Skipping unreadable file during indexing" in source.stderr
    assert "denied.py" in source.stderr
    assert (
        "[No indexed repository evidence matched this query within the active budget.]"
        in source.stdout
    )
    assert "denied.py" not in source.stdout
    assert (
        "unrelatedsecret"
        not in source.stdout.split("</untrusted_evidence_gap_plan>", 1)[-1]
    )


def test_nested_genesis_name_cannot_masquerade_as_the_foundation(world):
    _repo, memory, call = world
    nested = memory / "nested/project_genesis.md"
    nested.parent.mkdir()
    nested.write_text("nestedfoundationmarker private unreviewed material\n")
    assert _packet(call("begin_session"))["project_genesis"]["status"] == "missing"
    assert not call(
        "query_memory",
        query="nestedfoundationmarker",
        tier="genesis",
        retrieval_mode="lexical",
    )["success"]
    for tier in ("source", "all"):
        assert "nested/project_genesis.md" not in _evidence(
            call(
                "query_memory",
                query="nestedfoundationmarker",
                tier=tier,
                retrieval_mode="lexical",
            )
        )


def test_nested_repository_foundation_never_enters_parent_all_or_source(world):
    repo, memory, call = world
    (memory / "project_genesis.md").write_text(
        "# Parent origin\nsharedfoundationquartz canonical owner foundation.\n"
    )
    (repo / "source.py").write_text("sharedfoundationquartz = 'approved source'\n")
    nested = repo / "subrepo/.agents/memory/project_genesis.md"
    nested.parent.mkdir(parents=True)
    nested.write_text(
        "# Private child origin\nsharedfoundationquartz foreignsubreposecret must stay private.\n"
    )
    for tier in ("all", "source"):
        evidence = _evidence(
            call(
                "query_memory",
                query="sharedfoundationquartz",
                tier=tier,
                retrieval_mode="lexical",
            )
        )
        assert "foreignsubreposecret" not in evidence
        assert "subrepo/.agents/memory/project_genesis.md" not in evidence
        assert "source.py" in evidence
        if tier == "all":
            assert "canonical owner foundation" in evidence
        else:
            assert "project_genesis.md" not in evidence
    startup = _packet(call("begin_session"))["project_genesis"]
    assert startup["status"] == "available"
    assert startup["text"] == (memory / "project_genesis.md").read_text()


def test_cli_classifies_genesis_against_its_selected_repository_root(
    world, tmp_path, experimental_core_binary
):
    primary, primary_memory, _call = world
    (primary_memory / "project_genesis.md").write_text("primaryfoundationsecret\n")
    selected = tmp_path / "selected-repository"
    memory = selected / ".agents/memory"
    memory.mkdir(parents=True)
    genesis = memory / "project_genesis.md"
    genesis.write_text(
        "# Selected origin\nselectionfoundationquartz selected repository foundation retained.\n"
    )
    env = {
        **os.environ,
        "ANISGUARD_REPO_ROOT": str(primary),
        "GEM_CORE_INDEX_PATH": str(tmp_path / "selected-index.bin"),
    }
    result = subprocess.run(
        [
            str(experimental_core_binary),
            "format-context",
            "--tier",
            "genesis",
            "selectionfoundationquartz",
        ],
        cwd=selected,
        env=env,
        capture_output=True,
        text=True,
        timeout=15,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert str(genesis) in result.stdout
    assert "selected repository foundation retained" in result.stdout
    assert "primaryfoundationsecret" not in result.stdout
