"""Native file reads and cached excerpts retain their actual source boundary."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture(scope="module")
def scoped_reader_harness(tmp_path_factory):
    configured = os.environ.get("ANISGUARD_NATIVE_READER_HARNESS")
    if configured:
        return Path(configured).resolve(strict=True)
    directory = tmp_path_factory.mktemp("native-reader-harness")
    source = directory / "reader.cpp"
    source.write_text(
        '#define GEM_CORE_TEST\n#include "'
        + str(ROOT / "gem-core.cpp")
        + '"\n'
        + r"""
int main(int argc, char** argv) {
    if (argc != 6) return 2;
    const fs::path root = argv[1], path = argv[2], foreign = argv[3];
    const std::string mode = argv[4], operation = argv[5];
    const ScopedRepositoryFileReader reader(root);
    const fs::path checked = resolveScopedRepositoryFile(root, path.string());
    if (checked.empty()) return 3;
    if (mode == "leaf") {
        fs::remove(path); fs::create_symlink(foreign / "target.py", path);
    } else if (mode == "parent") {
        fs::rename(path.parent_path(), root / "original-src");
        fs::create_directory_symlink(foreign, path.parent_path());
    } else if (mode == "root_symlink") {
        fs::rename(root, root.string() + "-held");
        fs::create_directory_symlink(foreign, root);
    } else if (mode == "root_directory") {
        fs::rename(root, root.string() + "-held");
        fs::create_directories(root / "src");
        fs::copy_file(foreign / "target.py", root / "src" / "target.py");
    } else if (mode == "fifo") {
#ifndef _WIN32
        fs::remove(path); if (::mkfifo(path.c_str(), 0600) != 0) return 4;
#endif
    }
    std::cout << (operation == "chunk" ? boundedFileChunk(reader, checked, 1, 2)
                                        : boundedFileSkeleton(reader, checked));
}
""",
        encoding="utf-8",
    )
    binary = directory / "reader"
    built = subprocess.run(
        ["g++", "-std=c++17", "-O0", str(source), "-o", str(binary)],
        capture_output=True,
        text=True,
        timeout=180,
    )
    assert built.returncode == 0, built.stdout + built.stderr
    return binary


@pytest.mark.skipif(sys.platform != "linux", reason="Linux descriptor-bound race proof")
@pytest.mark.parametrize("reader", ["chunk", "skeleton"])
@pytest.mark.parametrize(
    "replacement", ["leaf", "parent", "root_symlink", "root_directory", "fifo"]
)
def test_replacement_after_validation_refuses_foreign_bytes(
    scoped_reader_harness, tmp_path, reader, replacement
):
    repo = tmp_path / "repo"
    source = repo / "src" / "target.py"
    source.parent.mkdir(parents=True)
    source.write_text("def local_function():\n    return 'LOCAL_WORKSPACE'\n")
    foreign = tmp_path / "foreign"
    foreign.mkdir()
    sentinel = foreign / "target.py"
    sentinel.write_text(
        "def FOREIGN_WORKSPACE_SENTINEL():\n    return 'FOREIGN_SECRET'\n"
    )
    before = sentinel.read_bytes(), sentinel.stat().st_ino
    result = subprocess.run(
        [
            str(scoped_reader_harness),
            str(repo),
            str(source),
            str(foreign),
            replacement,
            reader,
        ],
        capture_output=True,
        text=True,
        timeout=10,
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout.startswith("Error:")
    assert "FOREIGN_WORKSPACE_SENTINEL" not in result.stdout
    assert "FOREIGN_SECRET" not in result.stdout
    assert (sentinel.read_bytes(), sentinel.stat().st_ino) == before


def _environment(repo, directory):
    home = directory / "home"
    home.mkdir(exist_ok=True)
    env = dict(
        os.environ,
        HOME=str(home),
        USERPROFILE=str(home),
        ANISGUARD_REPO_ROOT=str(repo),
        GEM_CORE_INDEX_PATH=str(directory / "index.bin"),
        ANISGUARD_HELA_MODE="off",
    )
    env.pop("ANISGUARD_GLOBAL_MEMORY_ROOT", None)
    return env


def _call(binary, repo, directory, tool, **arguments):
    requests = [
        {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "initialize",
            "params": {
                "protocolVersion": "2024-11-05",
                "capabilities": {},
                "clientInfo": {"name": "scoped-reader-regression", "version": "1"},
            },
        },
        {"jsonrpc": "2.0", "method": "notifications/initialized", "params": {}},
        {
            "jsonrpc": "2.0",
            "id": 2,
            "method": "tools/call",
            "params": {
                "name": tool,
                "arguments": {"repo_scope": str(repo), **arguments},
            },
        },
    ]
    result = subprocess.run(
        [str(binary), "mcp"],
        cwd=repo,
        env=_environment(repo, directory),
        input="".join(json.dumps(row) + "\n" for row in requests),
        capture_output=True,
        text=True,
        timeout=20,
    )
    assert result.returncode == 0, result.stderr
    replies = [
        json.loads(line) for line in result.stdout.splitlines() if line.startswith("{")
    ]
    return next(row["result"] for row in replies if row.get("id") == 2)


def _text(result):
    return "\n".join(row["text"] for row in result["content"])


def test_ordinary_reads_keep_unicode_line_and_declaration_budgets(
    experimental_core_binary, tmp_path
):
    repo = tmp_path / "repo"
    repo.mkdir()
    source = repo / "source.py"
    source.write_text(
        "def café():\n    return 'λ condition retained'", encoding="utf-8"
    )
    result = _call(
        experimental_core_binary,
        repo,
        tmp_path,
        "read_file_chunk",
        filepath=str(source),
        start_line=1,
        end_line=2,
    )
    assert result["isError"] is False
    assert "1 | def café():" in _text(result)
    assert "2 |     return 'λ condition retained'" in _text(result)
    refused = _call(
        experimental_core_binary,
        repo,
        tmp_path,
        "read_file_chunk",
        filepath=str(source),
        start_line=1,
        end_line=81,
    )
    assert refused["isError"] is True
    source.write_text("def enormous_" + "x" * 7000 + "():\n")
    for tool in ("read_file_chunk", "get_file_skeleton"):
        args = {"start_line": 1, "end_line": 1} if tool == "read_file_chunk" else {}
        output = _text(
            _call(
                experimental_core_binary,
                repo,
                tmp_path,
                tool,
                filepath=str(source),
                **args,
            )
        )
        assert len(output.encode("utf-8")) <= 6000
        assert "x" * 100 not in output
        assert "budget" in output
        assert "No parser-free structural declarations found" not in output
    source.write_text(
        "".join(f"def declaration_{number}(): pass\n" for number in range(81))
    )
    output = _text(
        _call(
            experimental_core_binary,
            repo,
            tmp_path,
            "get_file_skeleton",
            filepath=str(source),
        )
    )
    assert "declaration_79" in output and "declaration_80" not in output
    assert len(output.encode("utf-8")) <= 6000


@pytest.mark.parametrize("tier", ["source", "all"])
@pytest.mark.parametrize("invalid_anchor", [False, True])
def test_serialized_chunk_cannot_supply_displayed_text_or_invalid_anchors(
    experimental_core_binary, tmp_path, tier, invalid_anchor
):
    repo = tmp_path / "repo"
    repo.mkdir()
    source = repo / "engine.py"
    original = "import localmodule\n\ndef scopedneedle():\n    return 'LOCAL_VALUE'\n"
    source.write_text(original)
    env = _environment(repo, tmp_path)
    built = subprocess.run(
        [str(experimental_core_binary), "index", str(repo)],
        cwd=repo,
        env=env,
        capture_output=True,
        text=True,
        timeout=20,
    )
    assert built.returncode == 0, built.stderr
    index = Path(env["GEM_CORE_INDEX_PATH"])
    before = index.read_text()
    tainted = before.replace(
        "return 'LOCAL_VALUE'", "return 'FOREIGN_CONTENT_SENTINEL'"
    ).replace("import localmodule", "import FOREIGN_MODULE_SENTINEL")
    assert tainted != before
    if invalid_anchor:
        tainted = tainted.replace(
            "[CHUNK]\n" + str(source) + "\n1\n",
            "[CHUNK]\n" + str(source) + "\n999999\n",
        )
    assert (
        tainted.split("[SOURCE_IDENTITIES_V1]", 1)[1]
        == before.split("[SOURCE_IDENTITIES_V1]", 1)[1]
    )
    index.write_text(tainted)
    result = _call(
        experimental_core_binary,
        repo,
        tmp_path,
        "query_memory",
        query="scopedneedle",
        tier=tier,
        retrieval_mode="lexical",
    )
    output = _text(result)
    assert "FOREIGN_CONTENT_SENTINEL" not in output
    assert "FOREIGN_MODULE_SENTINEL" not in output
    if invalid_anchor:
        assert "### Evidence:" not in output
        assert "Changed or unreadable source omitted" in output
    else:
        assert "LOCAL_VALUE" in output
    relationships = _text(
        _call(
            experimental_core_binary,
            repo,
            tmp_path,
            "query_relationships",
            filepath=str(source),
        )
    )
    assert "FOREIGN_MODULE_SENTINEL" not in relationships
    assert ("import localmodule" in relationships) is not invalid_anchor
    cli = subprocess.run(
        [str(experimental_core_binary), "query", "scopedneedle"],
        cwd=repo,
        env=env,
        capture_output=True,
        text=True,
        timeout=20,
    )
    assert cli.returncode == 0
    assert "FOREIGN_CONTENT_SENTINEL" not in cli.stdout
    assert ("LOCAL_VALUE" in cli.stdout) is not invalid_anchor
    assert source.read_text() == original
    assert index.read_text() == tainted, (
        "display validation must not silently rewrite ranking/cache state"
    )
