"""Private listeners and mocked desktop hosts; never the owner's port or GUI."""

import contextlib
import errno
import http.server
import importlib.util
import json
import os
import shutil
import socket
import subprocess
import sys
import threading
import time
import types
import urllib.error
import urllib.request
from pathlib import Path

import pytest

import server as srv
from anisguard.platform import launch_readiness as readiness
from tests.http_test_support import wait_for_console_marker, wait_for_http

ROOT = Path(__file__).resolve().parents[1]
PWSH = shutil.which("pwsh")


@pytest.fixture
def private_listener(monkeypatch):
    monkeypatch.setattr(readiness, "build_fingerprint", lambda *_args: "f" * 64)
    servers = []

    def start(body, status=200, delay=0, headers=None):
        requests = []

        class Handler(http.server.BaseHTTPRequestHandler):
            def log_message(self, *_args):
                pass

            def do_GET(self):
                requests.append(self.path)
                time.sleep(delay)
                self.send_response(status)
                for key, value in (headers or {}).items():
                    self.send_header(key, value)
                self.end_headers()
                with contextlib.suppress(BrokenPipeError, ConnectionResetError):
                    self.wfile.write(body)

        server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        servers.append((server, thread))
        return server.server_address[1], requests

    yield start
    for server, thread in servers:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


def identity_bytes(**changes):
    identity = readiness.backend_identity(ROOT)
    identity["build_fingerprint"] = "f" * 64
    identity.update(changes)
    return json.dumps(identity).encode()


def _body_from_spec(body_spec):
    if isinstance(body_spec, bytes):
        return body_spec
    return identity_bytes(**body_spec)


@pytest.mark.parametrize(
    "body_spec,status,delay,headers,expected",
    [
        ({}, 200, 0, None, "ready"),
        ({"backend": "powershell"}, 200, 0, None, "ready"),
        (b"foreign 404", 404, 0, None, "unverified"),
        ({}, 404, 0, None, "unverified"),
        (b"not json", 200, 0, None, "unverified"),
        (b"[]", 200, 0, None, "unverified"),
        ({"product": "foreign"}, 200, 0, None, "unverified"),
        ({"runtime_root": "/another/runtime"}, 200, 0, None, "unverified"),
        ({"schema_version": True}, 200, 0, None, "unverified"),
        ({"backend": "unknown"}, 200, 0, None, "unverified"),
        ({"build_fingerprint": "0" * 64}, 200, 0, None, "stale"),
        ({"build_fingerprint": None}, 200, 0, None, "stale"),
        ({"build_fingerprint": "malformed"}, 200, 0, None, "unverified"),
        (b"x" * 4097, 200, 0, None, "unverified"),
        ({}, 302, 0, {"Location": "/api/identity"}, "unverified"),
        ({}, 200, 0.3, None, "unverified"),
    ],
    ids=[
        "valid_python",
        "valid_powershell",
        "foreign_404",
        "identity_404",
        "not_json",
        "json_list",
        "foreign_product",
        "wrong_runtime_root",
        "bool_schema_version",
        "unknown_backend",
        "stale_fingerprint",
        "missing_fingerprint",
        "malformed_fingerprint",
        "oversized_body",
        "redirect_302",
        "slow_response",
    ],
)
def test_probe_requires_matching_bounded_identity(
    private_listener, body_spec, status, delay, headers, expected
):
    port, requests = private_listener(
        _body_from_spec(body_spec), status, delay, headers
    )
    assert readiness.probe_backend(port, ROOT, timeout=0.1) == expected
    assert requests == ["/api/identity"]


def test_refused_connection_is_absent():
    with socket.socket() as reservation:
        reservation.bind(("127.0.0.1", 0))
        port = reservation.getsockname()[1]
        # Bound but not listening: safe private fixture, no owner-port probe.
        assert readiness.probe_backend(port, ROOT, timeout=0.1) == "absent"


def test_socket_timeout_is_unverified(monkeypatch):
    def timed_out(*_args, **_kwargs):
        raise TimeoutError("private injected timeout")

    monkeypatch.setattr(readiness.socket, "socket", timed_out)
    assert readiness.probe_backend(19234, ROOT) == "unverified"


def test_wait_retries_only_absent_state(monkeypatch):
    states = iter(["absent", "ready"])
    monkeypatch.setattr(readiness, "probe_backend", lambda *_args, **_kw: next(states))
    assert readiness.wait_for_backend(19234, ROOT, timeout=0.5)
    monkeypatch.setattr(readiness, "probe_backend", lambda *_args, **_kw: "unverified")
    assert not readiness.wait_for_backend(19234, ROOT, timeout=5)


def test_identity_route_is_read_only_without_auth_or_scan(monkeypatch, tmp_path):
    state = tmp_path / "state"
    state.mkdir()
    sentinel = state / "config.json"
    sentinel.write_text('{"keep":"unchanged"}')
    monkeypatch.setenv("ANISGUARD_USER_HOME", str(tmp_path))
    monkeypatch.setenv("ANISGUARD_STATE_DIR", str(state))

    def forbidden(*_args, **_kwargs):
        pytest.fail("identity route must not scan or read/apply user settings")

    monkeypatch.setattr(srv.ShieldProHandler, "handle_api_scan", forbidden)
    monkeypatch.setattr(srv, "load_config", forbidden)
    monkeypatch.setattr(srv, "get_all_settings_paths", forbidden)
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), srv.ShieldProHandler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        address = (
            f"http://127.0.0.1:{server.server_address[1]}/api/identity?dir=/unrelated"
        )
        with urllib.request.urlopen(address, timeout=2) as response:
            assert response.status == 200
            assert json.load(response) == srv.RUNTIME_IDENTITY
        assert sentinel.read_text() == '{"keep":"unchanged"}'
        assert list(state.iterdir()) == [sentinel]
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


def test_standalone_launcher_refuses_foreign_tcp_listener(
    monkeypatch, private_listener
):
    monkeypatch.setitem(sys.modules, "webview", types.SimpleNamespace())
    spec = importlib.util.spec_from_file_location(
        "isolated_desktop_launcher", ROOT / "launcher.py"
    )
    launcher = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(launcher)
    port, _requests = private_listener(b"foreign", 404)
    assert not launcher.wait_for_server(port, timeout=1)


def test_desktop_refusal_starts_neither_backend_nor_window(monkeypatch):
    monkeypatch.setattr(readiness, "probe_backend", lambda *_args: "unverified")

    def forbidden(*_args, **_kwargs):
        pytest.fail("occupied unverified port must not start a backend or window")

    monkeypatch.setattr(srv, "_start_desktop_backend", forbidden)
    monkeypatch.setattr(srv, "_load_desktop_webview", forbidden)
    for mode in ("app", "browser"):
        with pytest.raises(RuntimeError, match="unverified"):
            srv.run_desktop(port=19234, mode=mode)


@pytest.mark.skipif(not PWSH, reason="PowerShell-on-Linux not available")
@pytest.mark.parametrize(
    "body_spec,status,delay,headers,expected",
    [
        ({}, 200, 0, None, 0),
        ({"backend": "powershell"}, 200, 0, None, 0),
        (b"foreign", 404, 0, None, 4),
        (b"not json", 200, 0, None, 4),
        ({"runtime_root": "/other/root"}, 200, 0, None, 4),
        ({"schema_version": True}, 200, 0, None, 4),
        (b"x" * 4097, 200, 0, None, 4),
        ({}, 200, 1.3, None, 4),
        ({}, 302, 0, {"Location": "/api/identity"}, 4),
    ],
    ids=[
        "valid_python",
        "valid_powershell",
        "foreign_404",
        "not_json",
        "wrong_runtime_root",
        "bool_schema_version",
        "oversized_body",
        "slow_response",
        "redirect_302",
    ],
)
def test_powershell_probe_matches_collision_boundary(
    private_listener, tmp_path, body_spec, status, delay, headers, expected
):
    port, requests = private_listener(
        _body_from_spec(body_spec), status, delay, headers
    )
    env = {**os.environ, "HOME": str(tmp_path), "USERPROFILE": str(tmp_path)}
    result = subprocess.run(
        [
            PWSH,
            "-NoProfile",
            "-NonInteractive",
            "-File",
            str(ROOT / "scripts/launch_readiness.ps1"),
            "-ProbeOnly",
            "-RuntimeRoot",
            str(ROOT),
            "-Port",
            str(port),
        ],
        env=env,
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert result.returncode == expected, result.stderr
    assert requests == ["/api/identity"]


@pytest.mark.skipif(not PWSH, reason="PowerShell-on-Linux not available")
def test_powershell_identity_and_collision_refusal(tmp_path, private_listener):
    home = tmp_path / "home"
    home.mkdir()
    state = tmp_path / "state"
    state.mkdir()
    config = state / "config.json"
    config.write_text('{"keep":"unchanged","cb-liveenforce":false}')
    with socket.socket() as reservation:
        reservation.bind(("127.0.0.1", 0))
        port = reservation.getsockname()[1]
    env = {
        **os.environ,
        "HOME": str(home),
        "USERPROFILE": str(home),
        "APPDATA": str(home / "AppData/Roaming"),
        "ANISGUARD_USER_HOME": str(home),
        "ANISGUARD_STATE_DIR": str(state),
        "ANISGUARD_PORT": str(port),
        "ANISGUARD_NO_BROWSER": "1",
    }
    with (tmp_path / "server.log").open("w+") as log:
        process = subprocess.Popen(
            [PWSH, "-NoProfile", "-NonInteractive", "-File", str(ROOT / "server.ps1")],
            env=env,
            stdout=log,
            stderr=log,
        )
        try:
            deadline = time.monotonic() + 120
            wait_for_console_marker(
                process,
                tmp_path / "server.log",
                "AnisGuard Pro GUI Server started.",
                deadline=deadline,
                message="PowerShell identity startup marker missing",
                interval=0.1,
            )
            identity = json.loads(
                wait_for_http(
                    process,
                    f"http://localhost:{port}/api/identity?dir=/unrelated",
                    tmp_path / "server.log",
                    deadline=deadline,
                    message="PowerShell identity listener did not start",
                    interval=0.1,
                )
            )
            loopback_identity = json.loads(
                wait_for_http(
                    process,
                    f"http://127.0.0.1:{port}/api/identity?dir=/unrelated",
                    tmp_path / "server.log",
                    deadline=deadline,
                    message="PowerShell IPv4 identity listener did not start",
                    interval=0.1,
                )
            )
            log.flush()
            log.seek(0)
            assert loopback_identity == identity, log.read()
            log.seek(0)
            assert identity == readiness.backend_identity(ROOT, "powershell"), (
                log.read()
            )
            # A second instance reuses this identity without serving/scanning anew.
            reuse = subprocess.run(
                [
                    PWSH,
                    "-NoProfile",
                    "-NonInteractive",
                    "-File",
                    str(ROOT / "server.ps1"),
                ],
                env=env,
                capture_output=True,
                text=True,
                timeout=60,
            )
            assert reuse.returncode == 0, reuse.stderr
            assert "already running" in reuse.stdout
            assert config.read_text() == '{"keep":"unchanged","cb-liveenforce":false}'
            assert list(state.iterdir()) == [config]
        finally:
            process.terminate()
            process.wait(timeout=10)
    foreign_port, _requests = private_listener(b"foreign 404", status=404)
    refused = subprocess.run(
        [PWSH, "-NoProfile", "-NonInteractive", "-File", str(ROOT / "server.ps1")],
        env={**env, "ANISGUARD_PORT": str(foreign_port)},
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert refused.returncode == 1
    assert "identity is unverified" in refused.stderr


def test_new_runtime_files_are_in_package_allowlist():
    spec = importlib.util.spec_from_file_location(
        "readiness_package_source", ROOT / "scripts/package_release.py"
    )
    package = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(package)
    assert "anisguard/platform/launch_readiness.py" in package.COMMON_FILES
    assert "scripts/launch_readiness.ps1" in package.PLATFORM_FILES["windows"]
    assert "docs/WINDOWS_AI_UPGRADE_RUNBOOK.md" in package.PLATFORM_FILES["windows"]


def test_windows_fallback_launchers_probe_before_start_and_open_once():
    for name in ("Workspace-Shield-Pro.bat", "START_HERE_WINDOWS.bat"):
        source = (ROOT / "scripts" / "windows" / name).read_text()
        assert "Invoke-WebRequest" not in source
        assert source.index("-ProbeOnly") < source.index(
            'powershell.exe -ExecutionPolicy Bypass -NoProfile -File "%APP_ROOT%server.ps1"'
        )
        assert 'if "!BACKEND_STATE!"=="3" (' in source
        assert 'set "ANISGUARD_NO_BROWSER=1"' in source
        assert source.count('start "" "http://127.0.0.1:8488"') == 1


@pytest.mark.skipif(not socket.has_ipv6, reason="IPv6 unavailable")
def test_ipv6_identity_cannot_accept_foreign_ipv4_window(monkeypatch):
    class V6Server(http.server.ThreadingHTTPServer):
        address_family = socket.AF_INET6

    def handler(body):
        class Handler(http.server.BaseHTTPRequestHandler):
            def log_message(self, *_args):
                pass

            def do_GET(self):
                self.send_response(200)
                self.end_headers()
                self.wfile.write(body)

        return Handler

    try:
        v6 = V6Server(("::1", 0), handler(identity_bytes()))
    except OSError:
        pytest.skip("IPv6 loopback unavailable")
    port = v6.server_address[1]
    v4 = http.server.ThreadingHTTPServer(("127.0.0.1", port), handler(b"foreign"))
    threads = [threading.Thread(target=s.serve_forever, daemon=True) for s in (v6, v4)]
    resolve = socket.getaddrinfo

    def prefer_ipv6(host, service, *args, **kwargs):
        return resolve("::1" if host == "localhost" else host, service, *args, **kwargs)

    monkeypatch.setattr(socket, "getaddrinfo", prefer_ipv6)
    for t in threads:
        t.start()
    try:
        assert readiness.probe_backend(port, ROOT) == "unverified"
    finally:
        for s, t in zip((v6, v4), threads, strict=True):
            s.shutdown()
            s.server_close()
            t.join(timeout=2)


def test_new_backend_waits_for_delayed_serving(monkeypatch):
    monkeypatch.setattr(readiness, "build_fingerprint", lambda *_args: "f" * 64)

    class Handler(http.server.BaseHTTPRequestHandler):
        def log_message(self, *_args):
            pass

        def do_GET(self):
            self.send_response(200)
            self.end_headers()
            with contextlib.suppress(BrokenPipeError, ConnectionResetError):
                self.wfile.write(identity_bytes())

    private = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)

    def delayed_serve():
        time.sleep(1.4)
        private.serve_forever()

    thread = threading.Thread(target=delayed_serve, daemon=True)
    thread.start()
    try:
        assert readiness.wait_for_backend(
            private.server_address[1], ROOT, timeout=4, allow_startup_wait=True
        )
    finally:
        private.shutdown()
        private.server_close()
        thread.join(timeout=2)


def test_unsupported_ipv6_constructor_does_not_block_unused_ipv4(monkeypatch):
    with socket.socket() as reservation:
        reservation.bind(("127.0.0.1", 0))
        port = reservation.getsockname()[1]
        real_socket = socket.socket

        def without_ipv6(family=socket.AF_INET, *args, **kwargs):
            if family == socket.AF_INET6:
                raise OSError(errno.EAFNOSUPPORT, "private unsupported IPv6 fixture")
            return real_socket(family, *args, **kwargs)

        monkeypatch.setattr(socket, "has_ipv6", True)
        monkeypatch.setattr(socket, "socket", without_ipv6)
        assert readiness.probe_backend(port, ROOT) == "absent"


def test_build_fingerprint_tracks_runtime_ui_native_not_saved_state(tmp_path):
    runtime = tmp_path / "runtime"
    runtime.mkdir()
    (runtime / "server.py").write_text("loaded source")
    (runtime / "anisguard" / "core").mkdir(parents=True, exist_ok=True)
    (runtime / "anisguard/core/source_graph.py").write_text("source graph v1")
    (runtime / "gem-core").write_bytes(b"native v1")
    (runtime / "ui").mkdir()
    (runtime / "ui" / "app.js").write_text("ui v1")
    initial = readiness.build_fingerprint(runtime)
    (runtime / "config.json").write_text('{"owner":"preserved"}')
    assert readiness.build_fingerprint(runtime) == initial
    for relative in (
        "server.py",
        "anisguard/core/source_graph.py",
        "gem-core",
        "ui/app.js",
    ):
        path = runtime / relative
        before = path.read_bytes()
        path.write_bytes(before + b"changed")
        assert readiness.build_fingerprint(runtime) != initial
        path.write_bytes(before)
    assert readiness.build_fingerprint(runtime) == initial


def test_frozen_identity_retains_loaded_fingerprint_after_source_changes(
    monkeypatch, tmp_path
):
    source = tmp_path / "server.py"
    source.write_text("loaded version")
    snapshot = readiness.backend_identity(tmp_path)
    source.write_text("new disk version")
    assert snapshot["build_fingerprint"] != readiness.build_fingerprint(tmp_path)
    monkeypatch.setattr(srv, "RUNTIME_IDENTITY", snapshot)
    sent = []
    handler = object.__new__(srv.ShieldProHandler)
    handler.send_json = sent.append
    monkeypatch.setattr(
        readiness,
        "backend_identity",
        lambda *_args: pytest.fail("identity must use loaded snapshot"),
    )
    handler.handle_api_identity()
    assert sent == [snapshot]


@pytest.fixture
def inert_owned_backend(tmp_path, monkeypatch):
    """Private harmless server processes; never owner ports, settings or GUI."""
    monkeypatch.setattr(readiness, "build_fingerprint", lambda *_args: "f" * 64)
    processes = []

    def start(*, mode="headless", identity_changes=None):
        runtime = tmp_path / str(len(processes))
        runtime.mkdir()
        state = runtime / "state"
        state.mkdir()
        config = state / "config.json"
        config.write_text('{"owner":"unchanged"}')
        script = runtime / "server.py"
        script.write_text("""import http.server,json,os,sys
from pathlib import Path
root=Path.cwd()
identity={"product":"anisguard","schema_version":1,"backend":"python",
 "runtime_root":str(root),"build_fingerprint":"0"*64,"presentation":sys.argv[1][2:],
 "process":{"pid":os.getpid(),"start_ticks":Path('/proc/self/stat').read_text().rsplit(')',1)[1].split()[19]}}
identity.update(json.loads(os.environ['PRIVATE_IDENTITY_CHANGES']))
body=json.dumps(identity).encode()
class Handler(http.server.BaseHTTPRequestHandler):
 def log_message(self,*args):pass
 def do_GET(self):
  self.send_response(200);self.end_headers();self.wfile.write(body)
server=http.server.HTTPServer(('127.0.0.1',0),Handler)
(root/'port.tmp').write_text(str(server.server_address[1]))
os.replace(root/'port.tmp', root/'port')
server.serve_forever()
""")
        child = subprocess.Popen(
            [sys.executable, str(script), f"--{mode}"],
            cwd=runtime,
            env={
                **os.environ,
                "PRIVATE_IDENTITY_CHANGES": json.dumps(identity_changes or {}),
            },
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        processes.append(child)
        (state / "server.lock").write_text(str(child.pid))
        deadline = time.monotonic() + 3
        while not (runtime / "port").exists():
            if child.poll() is not None or time.monotonic() > deadline:
                pytest.fail("Private backend fixture failed to start")
            time.sleep(0.01)
        return runtime, state, int((runtime / "port").read_text()), child, config

    yield start
    for child in processes:
        if child.poll() is None:
            child.terminate()
        child.wait(timeout=3)


def test_launch_prepare_restarts_only_proven_stale_headless(inert_owned_backend):
    runtime, state, port, child, config = inert_owned_backend()
    assert readiness.probe_backend(port, runtime) == "stale"
    assert child.poll() is None  # A read-only probe never signals a process.
    assert readiness.prepare_backend(port, runtime, state) == "absent"
    child.wait(timeout=3)
    assert child.returncode == -15
    assert config.read_text() == '{"owner":"unchanged"}'
    assert (state / "server.lock").read_text() == str(child.pid)
    receipts = list((runtime / ".codex/recovery/desktop-restarts").glob("*.json"))
    assert len(receipts) == 1
    receipt = json.loads(receipts[0].read_text())
    assert receipt["status"] == "terminated_port_absent"
    assert receipt["pid"] == child.pid
    assert receipt["lock_sha256"]


@pytest.mark.parametrize("mode", ["app", "browser"])
def test_launch_preserves_stale_visible_owner(inert_owned_backend, mode):
    runtime, state, port, child, config = inert_owned_backend(mode=mode)
    assert readiness.prepare_backend(port, runtime, state) == "stale"
    assert child.poll() is None
    assert config.read_text() == '{"owner":"unchanged"}'


@pytest.mark.parametrize(
    "change",
    [
        {"process": {}},
        {"process": None},
        {"process": []},
        {"process": {"pid": True, "start_ticks": "0"}},
        {"backend": "powershell"},
    ],
)
def test_launch_preserves_unproven_backend_process(inert_owned_backend, change):
    runtime, state, port, child, _config = inert_owned_backend(identity_changes=change)
    assert readiness.prepare_backend(port, runtime, state) == "stale"
    assert child.poll() is None


def test_launch_refuses_pid_start_drift(inert_owned_backend, monkeypatch):
    runtime, state, port, child, _config = inert_owned_backend()
    real_start = readiness._process_start
    monkeypatch.setattr(readiness, "_process_start", lambda pid: real_start(pid) + "0")
    assert readiness.prepare_backend(port, runtime, state) == "stale"
    assert child.poll() is None


@pytest.mark.parametrize("lock_kind", ["other_pid", "symlink", "window_owner"])
def test_launch_preserves_ambiguous_lock_ownership(inert_owned_backend, lock_kind):
    runtime, state, port, child, _config = inert_owned_backend()
    lock = state / "server.lock"
    if lock_kind == "other_pid":
        lock.write_text(str(os.getpid()))
    elif lock_kind == "symlink":
        saved = state / "owner-lock"
        lock.rename(saved)
        lock.symlink_to(saved)
    else:
        (state / "window.lock").write_text(str(os.getpid()))
    assert readiness.prepare_backend(port, runtime, state) == "stale"
    assert child.poll() is None


def test_launch_rechecks_identity_before_signal(inert_owned_backend, monkeypatch):
    runtime, state, port, child, _config = inert_owned_backend()
    inspect = readiness.inspect_backend
    calls = []

    def drift(*args, **kwargs):
        result, identity = inspect(*args, **kwargs)
        calls.append(1)
        if len(calls) > 1:
            identity = {**identity, "presentation": "app"}
        return result, identity

    monkeypatch.setattr(readiness, "inspect_backend", drift)
    assert readiness.prepare_backend(port, runtime, state) == "stale"
    assert child.poll() is None
    assert len(calls) == 2


def test_launch_preserves_cross_user_process(inert_owned_backend, monkeypatch):
    runtime, state, port, child, _config = inert_owned_backend()
    monkeypatch.setattr(readiness.os, "getuid", lambda: os.geteuid() + 1)
    assert readiness.prepare_backend(port, runtime, state) == "stale"
    assert child.poll() is None


def test_launch_preserves_process_with_unproven_socket(
    inert_owned_backend, monkeypatch
):
    runtime, state, port, child, _config = inert_owned_backend()
    monkeypatch.setattr(readiness, "_owns_listener", lambda *_args: False)
    assert readiness.prepare_backend(port, runtime, state) == "stale"
    assert child.poll() is None


def test_launch_requires_preserved_restart_receipt(inert_owned_backend):
    runtime, state, port, child, _config = inert_owned_backend()
    outside = runtime / "user-owned"
    outside.mkdir()
    (runtime / ".codex").symlink_to(outside)
    assert readiness.prepare_backend(port, runtime, state) == "stale"
    assert child.poll() is None
    assert not list(outside.iterdir())


def test_fingerprint_is_native_byte_evidence_without_native_execution(monkeypatch):
    def forbidden(*_args, **_kwargs):
        pytest.fail("Build fingerprint must never launch the native engine")

    monkeypatch.setattr(subprocess, "Popen", forbidden)
    assert len(readiness.build_fingerprint(ROOT)) == 64


def test_standalone_launcher_uses_verified_origin_and_preserves_storage(
    monkeypatch, tmp_path
):
    created = []
    started = []
    injected = []
    window = types.SimpleNamespace(evaluate_js=injected.append)

    def create_window(**kwargs):
        created.append(kwargs)
        return window

    def start(callback, **kwargs):
        started.append(kwargs)
        callback()

    fake_webview = types.SimpleNamespace(
        screens=[], create_window=create_window, start=start
    )
    monkeypatch.setitem(sys.modules, "webview", fake_webview)
    spec = importlib.util.spec_from_file_location(
        "storage_desktop_launcher", ROOT / "launcher.py"
    )
    launcher = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(launcher)
    monkeypatch.setattr(launcher, "find_free_port", lambda: 19234)
    monkeypatch.setattr(readiness, "probe_backend", lambda *_args: "absent")
    backends = []
    monkeypatch.setattr(launcher, "start_backend", backends.append)
    monkeypatch.setattr(launcher, "wait_for_server", lambda *_args: True)
    monkeypatch.setattr(srv, "state_dir", lambda: str(tmp_path))
    storage = tmp_path / "webview-data"
    storage.mkdir()
    sentinel = storage / "owner-data"
    sentinel.write_text("preserved")
    launcher.main()
    assert backends == [19234]
    assert created[0]["url"] == "http://127.0.0.1:19234"
    assert started == [
        {"debug": False, "private_mode": False, "storage_path": str(storage)}
    ]
    assert len(injected) == 1
    assert sentinel.read_text() == "preserved"
