"""Focused actual-native regressions for runtime and memory boundaries."""

from __future__ import annotations

import importlib.util
import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
_SHARED_PATH = Path(__file__).with_name("test_native_mcp.py")
_SPEC = importlib.util.spec_from_file_location(
    "runtime_boundary_native_shared", _SHARED_PATH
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


def _repo(tmp_path: Path, *, memory: bool = False) -> Path:
    repo = tmp_path / "repo"
    agents = repo / ".agents"
    agents.mkdir(parents=True)
    (agents / "shield_config.json").write_text("{}\n", encoding="utf-8")
    (repo / "source.py").write_text(
        "def boundary_marker(): return 'native'\n", encoding="utf-8"
    )
    if memory:
        memory_dir = agents / "memory"
        memory_dir.mkdir()
        for name in ("core_memory.md", "episodic_memory.md", "archival_memory.md"):
            (memory_dir / name).write_text(f"# {name}\n", encoding="utf-8")
    return repo


def _cpu_seconds(pid: int) -> float:
    fields = Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split()
    ticks = int(fields[11]) + int(fields[12])
    return ticks / os.sysconf("SC_CLK_TCK")


def _start(binary: Path, repo: Path, tmp_path: Path, *, runtime: Path | None = None):
    return _SHARED._start_bound_native_process(
        binary,
        repo,
        tmp_path / "home",
        tmp_path / "index.bin",
        hela_process_mode="off",
        runtime_root=runtime or ROOT,
    )


def _call(process, name: str, repo: Path, arguments: dict | None = None):
    request = {
        "jsonrpc": "2.0",
        "id": 11,
        "method": "tools/call",
        "params": {
            "name": name,
            "arguments": {"repo_scope": str(repo), **(arguments or {})},
        },
    }
    return _SHARED._request(process, request)["result"]


@pytest.mark.skipif(
    not sys.platform.startswith("linux"), reason="CPU accounting uses Linux procfs"
)
def test_closed_python_stdout_waits_without_hup_busy_poll(native_mcp_binary, tmp_path):
    repo = _repo(tmp_path)
    runtime = tmp_path / "runtime"
    runtime.mkdir()
    (runtime / "repository_library_mcp.py").write_text(
        "import os, time\nos.close(1)\ntime.sleep(60)\n", encoding="utf-8"
    )
    process = _start(native_mcp_binary, repo, tmp_path, runtime=runtime)
    try:
        pid = process.pid
        cpu_before = _cpu_seconds(pid)
        started = time.monotonic()
        response = _call(
            process,
            "get_repository_dossier",
            repo,
            {"path": "source.py"},
        )
        elapsed = time.monotonic() - started
        cpu_used = _cpu_seconds(pid) - cpu_before
        assert response["isError"]
        assert 12 <= elapsed < 20, f"deadline was not bounded: {elapsed:.2f}s"
        assert cpu_used < 1.0, f"native process busy-polled EOF for {cpu_used:.2f}s CPU"
    finally:
        process.stdin.close()
        process.terminate()
        process.wait(timeout=5)


@pytest.mark.skipif(
    not sys.platform.startswith("linux"), reason="fault injection uses Linux LD_PRELOAD"
)
@pytest.mark.parametrize("tamper", ["truncate", "append"])
def test_checkpoint_requires_complete_bounded_readback(
    native_mcp_binary, tmp_path, monkeypatch, tamper
):
    compiler = shutil.which("cc")
    if not compiler:
        pytest.skip("cc is required for the private rename fault injector")
    source = r"""#define _GNU_SOURCE
#include <dlfcn.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/types.h>
#include <unistd.h>
static void maybe_tamper_target(const char *newpath) {
    const char *target = getenv("REVIEW_MUTATION_PATH");
    if (!target || !newpath) return;
    const char *base = strrchr(target, '/');
    const char *target_name = base ? base + 1 : target;
    if (strcmp(newpath, target) != 0 && strcmp(newpath, target_name) != 0) return;
    FILE *file = fopen(target, "r+");
    if (file) {
        char content[65536];
        size_t count = fread(content, 1, sizeof(content)-1, file);
        content[count] = 0;
        char *evidence = strstr(content, "- Evidence:");
        const char *mode = getenv("REVIEW_MUTATION_MODE");
        if (mode && strcmp(mode, "append") == 0) {
            fseek(file, 0, SEEK_END);
            fputs("unexpected readback tail\n", file);
        } else if (evidence) {
            ftruncate(fileno(file), (off_t)(evidence - content));
        }
        fclose(file);
    }
}
int rename(const char *oldpath, const char *newpath) {
    static int (*real_rename)(const char *, const char *) = NULL;
    if (!real_rename) real_rename = dlsym(RTLD_NEXT, "rename");
    int result = real_rename(oldpath, newpath);
    if (result == 0) maybe_tamper_target(newpath);
    return result;
}
int renameat(int olddirfd, const char *oldpath, int newdirfd, const char *newpath) {
    static int (*real_renameat)(int, const char *, int, const char *) = NULL;
    if (!real_renameat) real_renameat = dlsym(RTLD_NEXT, "renameat");
    int result = real_renameat(olddirfd, oldpath, newdirfd, newpath);
    if (result == 0) maybe_tamper_target(newpath);
    return result;
}
"""
    injector_source = tmp_path / "truncate_checkpoint.c"
    injector = tmp_path / "truncate_checkpoint.so"
    injector_source.write_text(source, encoding="utf-8")
    built = subprocess.run(
        [
            compiler,
            "-shared",
            "-fPIC",
            str(injector_source),
            "-ldl",
            "-o",
            str(injector),
        ],
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert built.returncode == 0, built.stdout + built.stderr

    repo = _repo(tmp_path, memory=True)
    episodic = repo / ".agents" / "memory" / "episodic_memory.md"
    monkeypatch.setenv("LD_PRELOAD", str(injector))
    monkeypatch.setenv("REVIEW_MUTATION_PATH", str(episodic))
    monkeypatch.setenv("REVIEW_MUTATION_MODE", tamper)
    process = _start(native_mcp_binary, repo, tmp_path)
    try:
        response = _call(
            process,
            "record_memory_checkpoint",
            repo,
            {
                "kind": "fix",
                "summary": "Complete checkpoint readback regression marker",
                "evidence": "Private deterministic truncation fixture",
                "confidence": "verified",
                "next_step": "Confirm complete record bytes",
            },
        )
        stored = episodic.read_text(encoding="utf-8")
        assert response["isError"]
        assert (
            "checkpoint readback verification failed" in response["content"][0]["text"]
        )
        assert "Complete checkpoint readback regression marker" in stored
        if tamper == "truncate":
            assert "- Evidence:" not in stored
            assert "- Next-step:" not in stored
        else:
            assert "- Evidence:" in stored and "- Next-step:" in stored
            assert stored.endswith("unexpected readback tail\n")
    finally:
        process.stdin.close()
        process.terminate()
        process.wait(timeout=5)


@pytest.mark.skipif(
    os.name != "posix", reason="connected source guards are POSIX-specific"
)
def test_connected_scope_cache_lifecycle_uses_live_revocation(
    native_mcp_binary, tmp_path
):
    """Exercise the real native cache consumer through warm, revoke and reapprove."""
    connected = importlib.util.spec_from_file_location(
        "runtime_boundary_connected_shared",
        Path(__file__).with_name("test_connected_scope_contract.py"),
    )
    module = importlib.util.module_from_spec(connected)
    connected.loader.exec_module(module)
    with module.case(tmp_path) as (process, repo, other, state, config):
        warmed = module.call(
            process,
            other,
            "query_memory",
            query="foreign_only_marker",
            tier="source",
            retrieval_mode="lexical",
        )
        assert not warmed["isError"]
        assert "foreign_only_marker" in warmed["content"][0]["text"]

        config.write_text(
            json.dumps({"connected_scopes": [], "workflow_depth": 70}),
            encoding="utf-8",
        )
        revoked = module.call(
            process,
            other,
            "query_memory",
            query="foreign_only_marker",
            tier="source",
            retrieval_mode="lexical",
        )
        assert revoked["isError"]

        config.write_text(
            json.dumps({"connected_scopes": [str(other)], "workflow_depth": 70}),
            encoding="utf-8",
        )
        (other / "source.py").write_text(
            "def replacement_marker(): return 'fresh_connected_record'\n",
            encoding="utf-8",
        )
        restored = module.call(
            process,
            other,
            "query_memory",
            query="fresh_connected_record",
            tier="source",
            retrieval_mode="lexical",
        )
        assert not restored["isError"]
        assert "fresh_connected_record" in restored["content"][0]["text"]
        assert "foreign_only_marker" not in restored["content"][0]["text"]


@pytest.mark.parametrize(
    "saved_state",
    ["complete", "archived", "inline_heading", "summary_only", "changed_next_step"],
)
def test_checkpoint_retry_never_acknowledges_missing_or_different_payload(
    native_mcp_binary, tmp_path, saved_state
):
    repo = _repo(tmp_path, memory=True)
    process = _start(native_mcp_binary, repo, tmp_path)
    args = {
        "kind": "fix",
        "summary": "Checkpoint duplicate integrity marker",
        "evidence": "Original complete evidence",
        "confidence": "verified",
        "next_step": "Retain the verified next action",
    }
    if saved_state == "inline_heading":
        args = {**args, "evidence": "Verified docs section ### Runtime checks"}
    try:
        assert not _call(process, "record_memory_checkpoint", repo, args)["isError"]
        episodic = repo / ".agents/memory/episodic_memory.md"
        if saved_state == "archived":
            for number in range(12):
                assert not _call(
                    process,
                    "record_memory_checkpoint",
                    repo,
                    {**args, "summary": f"Later rotation checkpoint {number}"},
                )["isError"]
            assert args["summary"] not in episodic.read_text(encoding="utf-8")
            assert args["summary"] in (
                repo / ".agents/memory/archival_memory.md"
            ).read_text(encoding="utf-8")
        if saved_state == "summary_only":
            data = episodic.read_text(encoding="utf-8")
            episodic.write_text(data[: data.index("- Evidence:")], encoding="utf-8")
        if saved_state == "changed_next_step":
            args = {**args, "next_step": "A later correction requires a new checkpoint"}
        before = episodic.read_bytes()
        response = _call(process, "record_memory_checkpoint", repo, args)
        assert response["isError"] is (
            saved_state not in {"complete", "archived", "inline_heading"}
        )
        if saved_state in {"complete", "archived", "inline_heading"}:
            assert "complete payload verified" in response["content"][0]["text"]
        else:
            assert "incomplete or different payload" in response["content"][0]["text"]
        assert episodic.read_bytes() == before
    finally:
        process.stdin.close()
        process.terminate()
        process.wait(timeout=5)
