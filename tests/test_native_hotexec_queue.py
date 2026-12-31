"""Focused stdio hot-exec regressions; run with ANISGUARD_NATIVE_MCP_BINARY set."""

import importlib.util
import json
import os
import select
import shutil
import subprocess
import sys
import time
from pathlib import Path

import pytest

pytestmark = pytest.mark.skipif(
    sys.platform != "linux", reason="Linux in-place exec contract"
)
_SHARED_PATH = Path(__file__).with_name("test_native_mcp.py")
if _SHARED_PATH.exists():
    _SPEC = importlib.util.spec_from_file_location(
        "hotexec_native_shared", _SHARED_PATH
    )
    _SHARED = importlib.util.module_from_spec(_SPEC)
    _SPEC.loader.exec_module(_SHARED)
    native_mcp_binary = _SHARED.native_mcp_binary


@pytest.fixture(scope="module")
def native_binary(request):
    configured = os.environ.get("ANISGUARD_NATIVE_MCP_BINARY")
    if not configured:
        return request.getfixturevalue("native_mcp_binary")
    path = Path(configured).resolve()
    assert path.is_file() and os.access(path, os.X_OK), path
    return path


def _read_responses(process, buffered, expected, timeout=8):
    deadline = time.monotonic() + timeout
    responses = []
    while time.monotonic() < deadline and len(responses) < expected:
        while b"\n" in buffered:
            line, buffered = buffered.split(b"\n", 1)
            if line:
                responses.append(json.loads(line))
                if len(responses) == expected:
                    return responses, buffered
        remain = deadline - time.monotonic()
        ready, _, _ = select.select([process.stdout], [], [], max(0, remain))
        if not ready:
            break
        chunk = os.read(process.stdout.fileno(), 65536)
        if not chunk:
            break
        buffered += chunk
    while b"\n" in buffered:
        line, buffered = buffered.split(b"\n", 1)
        if line:
            responses.append(json.loads(line))
    return responses, buffered


def _send(process, messages):
    payload = b"".join(
        (json.dumps(message, separators=(",", ":")) + "\n").encode()
        for message in messages
    )
    view = memoryview(payload)
    while view:
        view = view[os.write(process.stdin.fileno(), view) :]


def _start(binary, tmp_path):
    install = tmp_path / "install"
    install.mkdir()
    executable = install / "gem-core"
    shutil.copy2(binary, executable)
    repo = tmp_path / "repo"
    (repo / ".agents").mkdir(parents=True)
    home = tmp_path / "home"
    home.mkdir()
    env = os.environ.copy()
    for key in tuple(env):
        if key.startswith(("ANISGUARD_", "GEM_CORE_")):
            env.pop(key)
    env.update(
        HOME=str(home),
        USERPROFILE=str(home),
        ANISGUARD_REPO_ROOT=str(repo),
        ANISGUARD_HELA_MODE="off",
        GEM_CORE_INDEX_PATH=str(repo / ".agents" / "index.bin"),
    )
    process = subprocess.Popen(
        [str(executable), "mcp"],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        cwd=repo,
        env=env,
    )
    buffered = b""
    _send(
        process,
        [
            {
                "jsonrpc": "2.0",
                "id": 1,
                "method": "initialize",
                "params": {
                    "protocolVersion": "2025-06-18",
                    "capabilities": {},
                    "clientInfo": {"name": "hotexec-queue-test", "version": "1"},
                },
            }
        ],
    )
    ready, buffered = _read_responses(process, buffered, 1)
    assert ready and ready[0].get("id") == 1
    return process, executable, install, buffered


def _replace(executable, install, source):
    staged = install / "gem-core.next"
    shutil.copy2(source, staged)
    previous = executable.stat()
    os.utime(staged, (previous.st_atime + 10, previous.st_mtime + 10))
    staged.replace(executable)


def _assert_hotexec(process, executable, original_pid, original_inode):
    assert process.pid == original_pid
    deadline = time.monotonic() + 5
    while time.monotonic() < deadline:
        if Path(f"/proc/{process.pid}/exe").stat().st_ino != original_inode:
            break
        time.sleep(0.01)
    current_inode = Path(f"/proc/{process.pid}/exe").stat().st_ino
    assert current_inode != original_inode
    assert current_inode == executable.stat().st_ino


def _close(process):
    if process.stdin and not process.stdin.closed:
        process.stdin.close()
    try:
        process.wait(timeout=8)
    except subprocess.TimeoutExpired:
        process.kill()
        process.wait(timeout=3)
        raise
    assert process.returncode == 0, process.stderr.read().decode(errors="replace")


def test_hotexec_preserves_batched_requests_once_after_atomic_replacement(
    native_binary, tmp_path
):
    process, executable, install, buffered = _start(native_binary, tmp_path)
    original_pid = process.pid
    original_inode = Path(f"/proc/{original_pid}/exe").stat().st_ino
    _replace(executable, install, native_binary)
    ids = list(range(10, 20))
    _send(
        process,
        [{"jsonrpc": "2.0", "id": i, "method": "ping", "params": {}} for i in ids],
    )
    responses, buffered = _read_responses(process, buffered, len(ids))
    assert sorted(r.get("id") for r in responses) == ids
    assert len({r.get("id") for r in responses}) == len(ids)
    _assert_hotexec(process, executable, original_pid, original_inode)
    _close(process)


def test_hotexec_waits_for_partial_newline_tail_then_preserves_it(
    native_binary, tmp_path
):
    process, executable, install, buffered = _start(native_binary, tmp_path)
    original_pid = process.pid
    original_inode = Path(f"/proc/{original_pid}/exe").stat().st_ino
    _replace(executable, install, native_binary)
    ids = list(range(30, 40))
    tail = json.dumps(
        {"jsonrpc": "2.0", "id": 40, "method": "ping", "params": {}},
        separators=(",", ":"),
    ).encode()
    batch = (
        b"".join(
            json.dumps(
                {"jsonrpc": "2.0", "id": i, "method": "ping", "params": {}},
                separators=(",", ":"),
            ).encode()
            + b"\n"
            for i in ids
        )
        + tail[:-1]
    )
    assert len(batch) <= os.fpathconf(process.stdin.fileno(), "PC_PIPE_BUF")
    assert os.write(process.stdin.fileno(), batch) == len(batch)
    responses, buffered = _read_responses(process, buffered, len(ids))
    assert sorted(r.get("id") for r in responses) == ids
    assert Path(f"/proc/{original_pid}/exe").stat().st_ino == original_inode
    os.write(process.stdin.fileno(), tail[-1:] + b"\n")
    tail_responses, buffered = _read_responses(process, buffered, 1)
    assert [r.get("id") for r in tail_responses] == [40]
    _assert_hotexec(process, executable, original_pid, original_inode)
    _close(process)


def test_mcp_exits_cleanly_when_stdin_reaches_eof(native_binary, tmp_path):
    process, _, _, _ = _start(native_binary, tmp_path)
    process.stdin.close()
    assert process.wait(timeout=5) == 0
