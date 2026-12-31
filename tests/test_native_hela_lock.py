"""Exercise native HeLa writer exclusion and process-death recovery on Linux."""

import json
import os
import select
import shutil
import signal
import stat
import subprocess
import sys
import time
from contextlib import contextmanager

import pytest

pytestmark = pytest.mark.skipif(
    sys.platform != "linux", reason="Linux flock crash probe"
)
TIMEOUT = 10
QUERY = "bridge calibration"


@pytest.fixture
def graph_workspace(tmp_path):
    repo = tmp_path / "repo"
    memory = repo / ".agents" / "memory"
    memory.mkdir(parents=True)
    (tmp_path / "home").mkdir()
    (tmp_path / "tmp").mkdir()
    for tier in ("core", "episodic", "archival"):
        (memory / f"{tier}_memory.md").write_text(f"# {tier}\n", encoding="utf-8")
    for path, result in (
        ("cue.py", "target"),
        ("associated.py", "associated evidence"),
    ):
        (repo / path).write_text(
            f"def find_evidence():\n    return 'bridge calibration {result}'\n",
            encoding="utf-8",
        )
    graph = repo / ".agents" / "anisguard-hela-state-v2.txt"
    return repo, graph, graph.with_suffix(".txt.lock")


@pytest.fixture
def stop_after_graph_flock(tmp_path):
    compiler = shutil.which("cc")
    if compiler is None:
        pytest.skip("C compiler unavailable for the Linux flock interposer")
    source = tmp_path / "stop_after_graph_flock.c"
    source.write_text(
        """\
#include <dlfcn.h>
#include <errno.h>
#include <signal.h>
#include <stdlib.h>
#include <sys/file.h>
#include <sys/stat.h>

int flock(int fd, int operation) {
    int (*original)(int, int) = dlsym(RTLD_NEXT, "flock");
    if (!original) {
        errno = ENOSYS;
        return -1;
    }
    int result = original(fd, operation);
    int saved_errno = errno;
    const char *lock = getenv("ANISGUARD_TEST_HELA_LOCK");
    struct stat descriptor, named_path;
    if (result == 0 && operation == (LOCK_EX | LOCK_NB) && lock &&
        fstat(fd, &descriptor) == 0 && lstat(lock, &named_path) == 0 &&
        descriptor.st_dev == named_path.st_dev &&
        descriptor.st_ino == named_path.st_ino) {
        raise(SIGSTOP);
    }
    errno = saved_errno;
    return result;
}
""",
        encoding="utf-8",
    )
    library = tmp_path / "stop_after_graph_flock.so"
    subprocess.run(
        [compiler, "-shared", "-fPIC", str(source), "-o", str(library), "-ldl"],
        check=True,
        capture_output=True,
        text=True,
        timeout=TIMEOUT,
    )
    return library


class _NativeRequests:
    def __init__(self, process, repo):
        self.process = process
        self.repo = repo
        self.request_id = 0
        self.buffer = b""

    def _send(self, message):
        self.process.stdin.write(
            json.dumps({"jsonrpc": "2.0", **message}).encode() + b"\n"
        )
        self.process.stdin.flush()

    def _start(self, method, params):
        self.request_id += 1
        self._send({"id": self.request_id, "method": method, "params": params})

    def _receive(self):
        deadline = time.monotonic() + TIMEOUT
        stdout = self.process.stdout
        while b"\n" not in self.buffer:
            wait = max(deadline - time.monotonic(), 0)
            assert select.select([stdout], [], [], wait)[0], (
                "native MCP response timed out"
            )
            block = os.read(stdout.fileno(), 65536)
            assert block, "native MCP closed before sending a response"
            self.buffer += block
        line, self.buffer = self.buffer.split(b"\n", 1)
        response = json.loads(line)
        assert response.get("id") == self.request_id and "error" not in response, (
            response
        )
        return response["result"]

    def initialize(self):
        self._start(
            "initialize",
            {
                "protocolVersion": "2025-06-18",
                "capabilities": {},
                "clientInfo": {"name": "hela-lock-test", "version": "1"},
            },
        )
        identity = self._receive()["capabilities"]["experimental"]["anisguard"]
        assert identity["bound_repository"] == str(self.repo)
        self._send({"method": "notifications/initialized", "params": {}})

    def start_call(self, name, **arguments):
        self._start(
            "tools/call",
            {
                "name": name,
                "arguments": {"repo_scope": str(self.repo), **arguments},
            },
        )

    def call(self, name, **arguments):
        self.start_call(name, **arguments)
        result = self._receive()
        return result["isError"], result["content"][0]["text"]

    def start_query(self):
        self.start_call(
            "query_memory", query=QUERY, tier="source", retrieval_mode="associative"
        )

    def query(self):
        self.start_query()
        result = self._receive()
        assert not result["isError"], result
        packet = result["content"][0]["text"]
        assert "cue.py" in packet and "associated.py" in packet, packet
        return packet

    def status(self, tool="get_memory_status", **arguments):
        is_error, text = self.call(tool, **arguments)
        assert not is_error, text
        status = json.loads(text)
        return (status["memory"] if tool == "begin_session" else status)[
            "association_memory"
        ]


@contextmanager
def _native(binary, repo, graph, *, interposer=None):
    directory = repo.parent
    env = {
        "PATH": os.defpath,
        "LANG": "C",
        "HOME": str(directory / "home"),
        "USERPROFILE": str(directory / "home"),
        "TMPDIR": str(directory / "tmp"),
        "ANISGUARD_REPO_ROOT": str(repo),
        "ANISGUARD_HELA_STATE_PATH": str(graph),
        "ANISGUARD_HELA_MODE": "learn",
        "GEM_CORE_INDEX_PATH": str(directory / "index.bin"),
    }
    if interposer is not None:
        env.update(
            {
                "LD_PRELOAD": str(interposer),
                "ANISGUARD_TEST_HELA_LOCK": str(graph) + ".lock",
            }
        )
    with (
        (directory / "native.stderr.log").open("ab") as stderr,
        subprocess.Popen(
            [str(binary), "mcp"],
            cwd=repo,
            env=env,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=stderr,
        ) as process,
    ):
        client = _NativeRequests(process, repo)
        try:
            client.initialize()
            yield client
        finally:
            process.stdin.close()
            try:
                process.wait(timeout=1 if interposer else TIMEOUT)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait(timeout=TIMEOUT)


def _await_stopped(process):
    deadline = time.monotonic() + TIMEOUT
    while time.monotonic() < deadline:
        pid, status = os.waitpid(process.pid, os.WNOHANG | os.WUNTRACED)
        if pid:
            if not os.WIFSTOPPED(status):
                process.returncode = os.waitstatus_to_exitcode(status)
                pytest.fail(
                    f"native writer exited before acquiring the graph lock: {status}"
                )
            assert os.WSTOPSIG(status) == signal.SIGSTOP
            return
        time.sleep(0.01)
    pytest.fail("native writer did not reach the successful graph flock syscall")


def _identity(path):
    stat = path.lstat()
    return stat.st_dev, stat.st_ino


def _seed_graph(binary, repo, graph):
    with _native(binary, repo, graph) as native:
        assert "learning=persisted" in native.query()
        assert native.status()["retrievals"] == 1
    initial_graph = graph.read_bytes()
    node_id = next(
        line.split()[1]
        for line in initial_graph.decode().splitlines()
        if line.startswith("node ")
    )
    return initial_graph, node_id


def _assert_readable_but_write_blocked(native, node_id, lock_state, reason):
    for status in (
        native.status(),
        native.status("begin_session", response_mode="compact"),
    ):
        assert status["state"] == "ready" and status["retrievals"] == 1
        assert status["association_retrieval_enabled"] is True
        assert status["learning_configured"] is True
        assert status["learning_enabled"] is False
        assert status["write_lock_state"] == lock_state
        assert status["learning_reason"] == f"write_lock_{lock_state}"
    packet = native.query()
    assert "effective=associative" in packet and "learning=not_persisted" in packet, (
        packet
    )
    assert reason in packet, packet
    for name, arguments in (
        ("review_hela_lifecycle", {"node_id": node_id, "decision": "retire"}),
        ("reverse_hela_lifecycle", {"receipt_id": "hela-receipt-000001"}),
    ):
        is_error, text = native.call(name, **arguments)
        assert is_error and reason in text, text


def test_native_hela_lock_recovers_after_sigkill(
    experimental_core_binary, graph_workspace, stop_after_graph_flock
):
    repo, graph, lock = graph_workspace
    with _native(experimental_core_binary, repo, graph) as native:
        assert native.status()["write_lock_state"] == "available"
        assert not lock.exists(), (
            "reading status must not create the advisory lock file"
        )
    initial_graph, node_id = _seed_graph(experimental_core_binary, repo, graph)
    assert lock.is_file() and not lock.is_symlink()
    lock_identity = _identity(lock)

    with _native(
        experimental_core_binary, repo, graph, interposer=stop_after_graph_flock
    ) as writer:
        writer.start_query()
        _await_stopped(writer.process)
        assert _identity(lock) == lock_identity
        assert not select.select([writer.process.stdout], [], [], 0)[0]
        with _native(experimental_core_binary, repo, graph) as contender:
            _assert_readable_but_write_blocked(contender, node_id, "busy", "busy")
        assert graph.read_bytes() == initial_graph
        writer.process.kill()
        assert writer.process.wait(timeout=TIMEOUT) == -signal.SIGKILL

    assert _identity(lock) == lock_identity and graph.read_bytes() == initial_graph
    with _native(experimental_core_binary, repo, graph) as restarted:
        status = restarted.status()
        assert (
            status["write_lock_state"] == "available"
            and status["learning_enabled"] is True
        )
        assert status["learning_reason"] == "enabled_process_mode_learn"
        assert "learning=persisted" in restarted.query()
        assert restarted.status()["retrievals"] == 2
    assert _identity(lock) == lock_identity
    assert graph.read_bytes().splitlines()[1] == b"retrievals 2"


@pytest.mark.parametrize(
    ("obstruction", "lock_state", "reason"),
    [
        ("empty-directory", "legacy_directory", "legacy"),
        ("occupied-directory", "legacy_directory", "legacy"),
        ("symlink", "unsafe", "unsafe"),
        ("hardlink", "unsafe", "unsafe"),
    ],
)
def test_native_hela_lock_preserves_obstructions(
    experimental_core_binary, graph_workspace, obstruction, lock_state, reason
):
    repo, graph, lock = graph_workspace
    initial_graph, node_id = _seed_graph(experimental_core_binary, repo, graph)
    # No native writer is alive and this entire graph workspace is private to the test.
    lock.unlink()
    protected = repo.parent / "protected.txt"
    if obstruction.endswith("directory"):
        lock.mkdir()
    if obstruction == "occupied-directory":
        protected = lock / "keep.txt"
    # Link targets are otherwise valid lock files, so rejection depends on link safety.
    protected_contents = (
        b"user-owned contents\n" if obstruction.endswith("directory") else b""
    )
    protected.write_bytes(protected_contents)
    protected.chmod(0o600)
    if obstruction == "symlink":
        lock.symlink_to(protected)
    elif obstruction == "hardlink":
        os.link(protected, lock)
    lock_before = lock.lstat()
    protected_before = protected.stat()

    with _native(experimental_core_binary, repo, graph) as native:
        _assert_readable_but_write_blocked(native, node_id, lock_state, reason)

    # Inspecting an existing lock directory can advance its access time.
    preserved = (
        "st_dev",
        "st_ino",
        "st_mode",
        "st_nlink",
        "st_uid",
        "st_gid",
        "st_size",
        "st_mtime_ns",
        "st_ctime_ns",
    )
    for observed, before in (
        (lock.lstat(), lock_before),
        (protected.stat(), protected_before),
    ):
        assert all(getattr(observed, key) == getattr(before, key) for key in preserved)
    assert protected.read_bytes() == protected_contents
    if obstruction == "empty-directory":
        assert list(lock.iterdir()) == []
    assert graph.read_bytes() == initial_graph


@pytest.mark.parametrize(
    "keep_marker", [False, True], ids=["absent-marker", "existing-marker"]
)
def test_native_hela_lock_reports_read_only_parent(
    experimental_core_binary, graph_workspace, keep_marker
):
    repo, graph, lock = graph_workspace
    initial_graph, node_id = _seed_graph(experimental_core_binary, repo, graph)
    if not keep_marker:
        lock.unlink()
    marker_before = lock.lstat() if keep_marker else None
    parent_mode = stat.S_IMODE(graph.parent.stat().st_mode)
    try:
        graph.parent.chmod(0o555)
        if os.access(graph.parent, os.W_OK, effective_ids=True):
            pytest.skip("effective user can still write to the graph directory")
        with _native(experimental_core_binary, repo, graph) as native:
            _assert_readable_but_write_blocked(
                native, node_id, "unavailable", "unavailable"
            )
        assert graph.read_bytes() == initial_graph
        if keep_marker:
            assert lock.lstat() == marker_before
        else:
            with pytest.raises(FileNotFoundError):
                lock.lstat()
    finally:
        graph.parent.chmod(parent_mode)


def test_native_hela_lock_accepts_write_and_search_without_directory_read(
    experimental_core_binary, graph_workspace
):
    repo, graph, _ = graph_workspace
    _seed_graph(experimental_core_binary, repo, graph)
    parent_mode = stat.S_IMODE(graph.parent.stat().st_mode)
    try:
        graph.parent.chmod(0o300)
        if os.access(graph.parent, os.R_OK, effective_ids=True):
            pytest.skip("effective user can still list the graph directory")
        with _native(experimental_core_binary, repo, graph) as native:
            assert native.status()["learning_enabled"] is True
            assert "learning=persisted" in native.query()
            assert native.status()["retrievals"] == 2
    finally:
        graph.parent.chmod(parent_mode)


def test_native_hela_status_distinguishes_unsafe_graph_from_available_lock(
    experimental_core_binary, graph_workspace
):
    repo, graph, lock = graph_workspace
    before, _ = _seed_graph(experimental_core_binary, repo, graph)
    alias = graph.parent / "same-graph.txt"
    os.link(graph, alias)
    lock_identity = _identity(lock)

    with _native(experimental_core_binary, repo, graph) as native:
        status = native.status()
        assert status["state"] == "ready"
        assert status["write_lock_state"] == "available"
        assert status["learning_enabled"] is False
        assert status["learning_reason"] == "graph_write_unsafe"
        assert "learning=not_persisted" in native.query()

    assert alias.read_bytes() == graph.read_bytes() == before
    assert _identity(lock) == lock_identity
