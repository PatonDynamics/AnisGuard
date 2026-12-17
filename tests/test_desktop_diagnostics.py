"""Isolated tests for the authenticated desktop diagnostics adapter."""

import base64
import binascii
import importlib.util
import json
import os
import shutil
import socket
import struct
import subprocess
import urllib.error
import urllib.request
import zlib
from pathlib import Path

import pytest

_ROOT = Path(__file__).resolve().parents[1]
_SPEC = importlib.util.spec_from_file_location(
    "desktop_diagnostics_under_test", _ROOT / "desktop_diagnostics.py"
)
diagnostics = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(diagnostics)


@pytest.mark.parametrize("action", ["status", "snapshot", "console", "screenshot"])
def test_cli_unavailable_packet_retains_native_dispatch_identity(
    tmp_path, monkeypatch, capsys, action
):
    request = {
        "tool": "app_diagnostics",
        "arguments": {"repo_scope": str(tmp_path), "action": action},
    }
    monkeypatch.setattr(
        diagnostics.sys,
        "argv",
        [
            "desktop_diagnostics.py",
            "--repo",
            str(tmp_path),
            "--request-hex",
            json.dumps(request).encode().hex(),
        ],
    )

    def unavailable(*_args, **_kwargs):
        raise RuntimeError("desktop process is unavailable")

    monkeypatch.setattr(diagnostics, "run_sidecar", unavailable)
    diagnostics._cli()
    packet = json.loads(capsys.readouterr().out)
    assert packet["packet_kind"] == "bounded_app_diagnostics"
    assert packet["repo_scope"] == str(tmp_path)
    assert packet["tool"] == "app_diagnostics"
    assert packet["action"] == action
    assert packet["success"] is False
    assert packet["error"] == "desktop_diagnostic_unavailable"
    assert packet["message"] == "desktop process is unavailable"
    assert "image" not in packet


def _png_chunk(kind, payload):
    body = kind + payload
    return (
        struct.pack(">I", len(payload))
        + body
        + struct.pack(">I", binascii.crc32(body) & 0xFFFFFFFF)
    )


PNG = (
    b"\x89PNG\r\n\x1a\n"
    + _png_chunk(b"IHDR", struct.pack(">IIBBBBB", 1, 1, 8, 6, 0, 0, 0))
    + _png_chunk(b"IDAT", zlib.compress(b"\x00\xff\x00\x00\xff"))
    + _png_chunk(b"IEND", b"")
)


class FakeEvent:
    def __init__(self):
        self.callbacks = []
        self.loaded = False

    def __iadd__(self, callback):
        self.callbacks.append(callback)
        return self

    def is_set(self):
        return self.loaded


class FakeNative:
    def get_size(self):
        return 800, 600

    def get_visible(self):
        return True

    def get_mapped(self):
        return True


class FakeView:
    def get_uri(self):
        return "http://127.0.0.1:8488/"


class FakeGui:
    def __init__(self, uid):
        self.instances = {uid: type("Instance", (), {"webview": FakeView()})()}


class FakeWindow:
    uid = "fixture-window"
    title = "Fixture desktop"
    width = 800
    height = 600
    native = FakeNative()

    def __init__(self):
        self.url = "http://127.0.0.1:8488/"
        self.events = type("Events", (), {"loaded": FakeEvent()})()
        self.gui = FakeGui(self.uid)

    def get_current_url(self):
        return self.url

    def evaluate_js(self, script):
        if "initialActiveProjectScope" in script:
            return [10, 0]
        if "snapshotConsole" in script:
            return {"entries": [{"kind": "console.error", "text": "redacted"}]}
        return {"entries": [{"kind": "h1", "text": "Fixture"}]}


@pytest.fixture
def bridge(tmp_path, monkeypatch):
    repo = tmp_path / "repo"
    repo.mkdir()
    monkeypatch.setattr(
        diagnostics,
        "_validate_app_process",
        lambda _root: (os.getpid(), "fixture-start"),
    )
    monkeypatch.setattr(diagnostics, "_process_start", lambda _pid: "fixture-start")
    monkeypatch.setattr(diagnostics, "_verify_registered_process", lambda *_args: None)
    monkeypatch.setattr(diagnostics, "_verify_main_backend", lambda *_args: None)
    instance = diagnostics.start_bridge(FakeWindow(), repo, tmp_path / "state")
    try:
        yield instance, repo, tmp_path / "state"
    finally:
        instance.close()


def _request(bridge, request, *, origin=diagnostics.UI_ORIGIN, token=None):
    port = bridge.port
    req = urllib.request.Request(
        f"http://127.0.0.1:{port}/v1/diagnostics",
        data=json.dumps(request).encode(),
        method="POST",
        headers={
            "Host": f"127.0.0.1:{port}",
            "Origin": origin,
            diagnostics._TOKEN_HEADER: token if token is not None else bridge.nonce,
            "Content-Type": "application/json",
        },
    )
    with urllib.request.urlopen(req, timeout=2) as response:
        return json.loads(response.read())


def _payload(repo, action, **extra):
    return {
        "tool": "app_diagnostics",
        "arguments": {"repo_scope": str(repo), "action": action, **extra},
    }


def test_bridge_reports_actual_visible_window_and_fixed_snapshot(bridge):
    instance, repo, _state = bridge
    result = diagnostics.run_sidecar(
        repo, _payload(repo, "snapshot"), state_dir=instance.registry_path.parents[1]
    )
    assert result["success"] is True
    assert result["identity"]["window_id"] == "fixture-window"
    assert result["snapshot"]["entries"][0]["text"] == "Fixture"
    assert result["coverage"]["native_dialogs"] is False


def test_selected_project_status_uses_the_verified_app_registry(
    bridge, tmp_path, monkeypatch
):
    instance, app_repo, state = bridge
    selected = tmp_path / "Acme Studio & Co"
    selected.mkdir()
    monkeypatch.setenv("ANISGUARD_DESKTOP_APP_ROOT", str(app_repo))
    checked = []

    def evaluate(expression):
        checked.append(expression)
        if "initialActiveProjectScope" in expression:
            return None
        return json.dumps(str(selected)) in expression

    monkeypatch.setattr(instance.window, "evaluate_js", evaluate)
    with pytest.raises(RuntimeError, match="has not loaded"):
        diagnostics.run_sidecar(selected, _payload(selected, "status"), state_dir=state)
    assert not checked
    instance._loaded.set()
    status = diagnostics.run_sidecar(
        selected, _payload(selected, "status"), state_dir=state
    )
    assert status["repo_scope"] == str(selected)
    assert status["coverage"] == {"scope": "selected_project", "window_content": False}
    assert status["status"]["visible"]
    assert "title" not in status["status"]
    assert "url" not in status["status"]
    assert "active-project-select" in checked[0] and diagnostics.UI_ORIGIN in checked[0]
    assert not diagnostics._registry_path(str(selected), state).exists()

    other = tmp_path / "Other project"
    other.mkdir()
    with pytest.raises(RuntimeError, match="is not selected"):
        diagnostics.run_sidecar(other, _payload(other, "status"), state_dir=state)
    for action in ("snapshot", "console", "screenshot"):
        with pytest.raises(FileNotFoundError):
            diagnostics.run_sidecar(
                selected, _payload(selected, action), state_dir=state
            )
        with pytest.raises(urllib.error.HTTPError):
            _request(instance, _payload(selected, action))
        with pytest.raises(urllib.error.HTTPError):
            _request(instance, _payload(app_repo, action))


def test_window_content_is_discarded_if_project_changes(bridge, monkeypatch):
    instance, _repo, _state = bridge
    scope_checks = iter(([10, 0], None))

    def evaluate(expression):
        if "initialActiveProjectScope" in expression:
            return next(scope_checks)
        return {"entries": [{"text": "unexpected project content"}]}

    monkeypatch.setattr(instance.window, "evaluate_js", evaluate)
    with pytest.raises(RuntimeError, match="project changed"):
        instance.dispatch("snapshot", 100)


def test_main_backend_identity_requires_verified_listener(tmp_path, monkeypatch):
    from anisguard.platform import launch_readiness

    claim = {"process": {"pid": 123, "start_ticks": "matching"}}
    monkeypatch.setattr(
        launch_readiness, "inspect_backend", lambda *_: ("ready", claim)
    )

    def checked_process(pid, repo, *, expected_executable):
        assert (pid, repo) == (123, str(tmp_path))
        assert expected_executable == "/qualified-app-python"
        return [], "matching"

    monkeypatch.setattr(launch_readiness, "_runtime_process", checked_process)
    monkeypatch.setattr(launch_readiness, "_owns_listener", lambda *_: False)
    with pytest.raises(RuntimeError, match="listener owner"):
        diagnostics._verify_main_backend(str(tmp_path), "/qualified-app-python")


def test_native_desktop_project_deep_link_is_exact(tmp_path, monkeypatch):
    project = tmp_path / "Acme Studio & Co"
    project.mkdir()
    monkeypatch.setenv("ANISGUARD_DESKTOP_PROJECT", str(project))
    url = diagnostics.desktop_url(8488)
    assert diagnostics.parse_qsl(diagnostics.urlsplit(url).query) == [
        ("dir", str(project))
    ]
    alias = tmp_path / "alias"
    alias.symlink_to(project, target_is_directory=True)
    monkeypatch.setenv("ANISGUARD_DESKTOP_PROJECT", str(alias))
    with pytest.raises(ValueError, match="exact canonical"):
        diagnostics.desktop_url(8488)


def test_console_limit_and_request_scope_are_enforced(bridge):
    instance, repo, _state = bridge
    assert _request(instance, _payload(repo, "console", limit=1))["action"] == "console"
    for request in (
        _payload(repo, "console", limit=True),
        _payload(repo, "snapshot", limit=1),
        _payload(Path("/foreign"), "status"),
        {"tool": "other", "arguments": {"repo_scope": str(repo), "action": "status"}},
        _payload(repo, "status", arbitrary="url"),
    ):
        with pytest.raises(urllib.error.HTTPError):
            _request(instance, request)


def test_ipc_rejects_wrong_nonce_and_origin(bridge):
    instance, repo, _state = bridge
    for kwargs in ({"token": "wrong"}, {"origin": "http://127.0.0.1:1234"}):
        with pytest.raises(urllib.error.HTTPError):
            _request(instance, _payload(repo, "status"), **kwargs)


def test_ipc_request_body_read_is_bounded(bridge):
    instance, repo, _state = bridge
    connection = socket.create_connection(("127.0.0.1", instance.port), timeout=3)
    connection.settimeout(3)
    connection.sendall(
        (
            f"POST /v1/diagnostics HTTP/1.1\r\n"
            f"Host: 127.0.0.1:{instance.port}\r\n"
            f"Origin: {diagnostics.UI_ORIGIN}\r\n"
            f"{diagnostics._TOKEN_HEADER}: {instance.nonce}\r\n"
            "Content-Length: 64\r\nContent-Type: application/json\r\n\r\n{"
        ).encode()
    )
    response = connection.recv(2048)
    connection.close()
    assert b"503" in response or response == b""


def test_ipc_incomplete_headers_release_handler_slot(bridge):
    instance, _repo, _state = bridge
    connection = socket.create_connection(("127.0.0.1", instance.port), timeout=2)
    connection.settimeout(2)
    connection.sendall(b"POST /v1/diagnostics HTTP/1.1\r\nHost:")
    response = connection.recv(2048)
    connection.close()
    assert response == b""


def test_registry_rejects_symlinks_and_broad_permissions(bridge, tmp_path):
    instance, repo, state = bridge
    registry = instance.registry_path
    contents = registry.read_bytes()
    registry.unlink()
    target = tmp_path / "outside.json"
    target.write_bytes(contents)
    registry.symlink_to(target)
    with pytest.raises(ValueError, match="symlink"):
        diagnostics._read_registry(registry, str(repo.resolve()))
    registry.unlink()
    registry.write_bytes(contents)
    registry.chmod(0o644)
    with pytest.raises(ValueError, match="permissions"):
        diagnostics._read_registry(registry, str(repo.resolve()))


def test_safe_page_url_omits_userinfo():
    assert diagnostics._safe_page_url("http://user:pass@127.0.0.1:8488/app") == (
        "http://127.0.0.1:8488/app"
    )


def test_app_page_allows_only_bounded_known_route_parameters(bridge):
    instance, repo, _state = bridge
    instance.window.url = "http://127.0.0.1:8488/?dir=%2Ftmp%2Fproject&view=source-map"
    assert instance.dispatch("snapshot", 100)["success"]
    instance.window.url = "http://127.0.0.1:8488/?url=https%3A%2F%2Fevil.invalid"
    with pytest.raises(RuntimeError, match="origin"):
        instance.dispatch("snapshot", 100)
    assert diagnostics._allowed_ui_query("dir=%2Ftmp%2Fproject&view=source-map")
    assert not diagnostics._allowed_ui_query("dir=%2Ftmp&dir=%2Fother")
    assert not diagnostics._allowed_ui_query("view=unknown")


def test_gtk_status_and_snapshot_use_native_getter_inside_main_context(
    bridge, monkeypatch
):
    instance, _repo, _state = bridge

    class NativeOnlyWindow(FakeWindow):
        @property
        def width(self):
            raise AssertionError("public width getter blocks the GTK main context")

        @property
        def height(self):
            raise AssertionError("public height getter blocks the GTK main context")

    instance.window = NativeOnlyWindow()
    instance._calls.window = instance.window
    instance.window.gui.renderer = "gtkwebkit2"
    instance.window.get_current_url = lambda: (_ for _ in ()).throw(
        AssertionError("public blocking wrapper forbidden")
    )
    monkeypatch.setattr(
        diagnostics, "_gtk_invoke", lambda callback, **_kwargs: callback()
    )
    assert instance.dispatch("status", 100)["status"]["url"] == (
        "http://127.0.0.1:8488/"
    )
    assert instance.dispatch("snapshot", 100)["success"]


def test_sidecar_fails_closed_when_main_ui_backend_is_mismatched(bridge, monkeypatch):
    instance, repo, state = bridge

    def refuse(_repo, _executable):
        raise RuntimeError("AnisGuard main UI backend identity is not ready")

    monkeypatch.setattr(diagnostics, "_verify_main_backend", refuse)
    with pytest.raises(RuntimeError, match="main UI backend identity"):
        diagnostics.run_sidecar(repo, _payload(repo, "status"), state_dir=state)


def test_sidecar_ignores_proxy_environment_for_private_ipc(bridge, monkeypatch):
    instance, repo, state = bridge
    monkeypatch.setenv("http_proxy", "http://127.0.0.1:1")
    monkeypatch.setenv("HTTP_PROXY", "http://127.0.0.1:1")
    monkeypatch.setenv("no_proxy", "")
    monkeypatch.setenv("NO_PROXY", "")
    result = diagnostics.run_sidecar(repo, _payload(repo, "status"), state_dir=state)
    assert result["success"] is True


def test_sidecar_fails_closed_on_pid_reuse(bridge, monkeypatch):
    instance, repo, state = bridge
    monkeypatch.setattr(diagnostics, "_process_start", lambda _pid: "different-start")
    with pytest.raises(RuntimeError, match="stale or reused"):
        diagnostics.run_sidecar(repo, _payload(repo, "status"), state_dir=state)


def test_screenshot_enforces_png_and_size_cap(bridge, monkeypatch):
    instance, repo, _state = bridge
    monkeypatch.setattr(diagnostics, "_capture_screenshot", lambda *_args: PNG)
    result = instance.dispatch("screenshot", 100)
    image = result["image"]
    assert image["mime_type"] == "image/png"
    assert base64.b64decode(image["data"]) == PNG
    monkeypatch.setattr(diagnostics, "_capture_screenshot", lambda *_args: b"not-png")
    with pytest.raises(RuntimeError, match="not PNG"):
        instance.dispatch("screenshot", 100)
    monkeypatch.setattr(
        diagnostics,
        "_capture_screenshot",
        lambda *_args: PNG + b"x" * diagnostics.MAX_SCREENSHOT_BYTES,
    )
    with pytest.raises(RuntimeError, match="1 MiB"):
        instance.dispatch("screenshot", 100)


def test_default_no_flag_server_launch_remains_a_native_app(tmp_path, monkeypatch):
    from anisguard.platform import launch_readiness

    repo = tmp_path / "repo"
    repo.mkdir()
    script = str(repo / "server.py")
    monkeypatch.setattr(diagnostics.sys, "argv", [script])
    monkeypatch.setattr(
        launch_readiness,
        "_runtime_process",
        lambda _pid, _repo: (
            [diagnostics.sys.executable, script],
            "native-default-start",
        ),
    )
    assert diagnostics._validate_app_process(str(repo)) == (
        os.getpid(),
        "native-default-start",
    )


def test_launcher_process_is_accepted_as_approved_native_app(tmp_path, monkeypatch):
    from anisguard.platform import launch_readiness

    repo = tmp_path / "repo"
    repo.mkdir()
    script = str(repo / "launcher.py")
    monkeypatch.setattr(diagnostics.sys, "argv", [script])
    monkeypatch.setattr(
        launch_readiness,
        "_runtime_process",
        lambda _pid, _repo: (
            [diagnostics.sys.executable, script],
            "native-launcher-start",
        ),
    )
    assert diagnostics._validate_app_process(str(repo)) == (
        os.getpid(),
        "native-launcher-start",
    )


def test_unapproved_script_and_foreign_repo_are_refused(tmp_path, monkeypatch):

    repo = tmp_path / "repo"
    repo.mkdir()
    foreign_repo = tmp_path / "foreign"
    foreign_repo.mkdir()

    # Unapproved script name in valid repo
    unapproved = str(repo / "other.py")
    monkeypatch.setattr(diagnostics.sys, "argv", [unapproved])
    with pytest.raises(RuntimeError, match="server.py or launcher.py"):
        diagnostics._validate_app_process(str(repo))

    # Approved script name but from foreign repo
    foreign_launcher = str(foreign_repo / "launcher.py")
    monkeypatch.setattr(diagnostics.sys, "argv", [foreign_launcher])
    with pytest.raises(RuntimeError, match="server.py or launcher.py"):
        diagnostics._validate_app_process(str(repo))


def test_unqualified_platform_observer_does_not_block_app_start(tmp_path, monkeypatch):
    monkeypatch.setattr(diagnostics.sys, "platform", "win32")
    observer = diagnostics.start_bridge(FakeWindow(), tmp_path, tmp_path / "state")
    assert observer.available is False
    observer.close()
    assert not (tmp_path / "state").exists()


def test_headless_and_foreign_process_modes_are_refused(tmp_path, monkeypatch):
    repo = tmp_path / "repo"
    repo.mkdir()
    monkeypatch.setattr(
        diagnostics.sys, "argv", [str(repo / "server.py"), "--headless"]
    )
    with pytest.raises(RuntimeError, match="native app"):
        diagnostics._validate_app_process(str(repo))


@pytest.mark.skipif(shutil.which("node") is None, reason="Node.js is unavailable")
def test_frontend_console_capture_is_bounded_and_redacts_secrets():
    script_path = _ROOT / "ui" / "desktop-diagnostics.js"
    harness = r"""
      const fs=require('fs'), vm=require('vm');
      const output=[];
      const context={window:{}, console:{log:(...a)=>output.push(a),warn:(...a)=>output.push(a),error:(...a)=>output.push(a)},
        addEventListener:()=>{}, location:{href:'http://127.0.0.1:8488/',origin:'http://127.0.0.1:8488'},
        URL, performance:{getEntriesByType:()=>[]}, Date, Object, JSON, Error, Number, String};
      vm.runInNewContext(fs.readFileSync(process.argv[1],'utf8'), context);
      for(let i=0;i<120;i++) context.console.error('password=clear token=abc'+i+' access_token=xyz accessToken=camel clientSecret=secret');
      context.console.error({password:'alpha beta gamma',token:'one two three'});
      context.console.error('password=', 'SYNTHETIC_ALPHA_BETA');
      context.console.error('token', 'SYNTHETIC_TOKEN_VALUE');
      context.console.log('readable diagnostic');
      let getterCalls=0;
      const opaque=Object.defineProperty({}, 'password', {get:()=>{getterCalls++;return 'SYNTHETIC_GETTER';}});
      context.console.error(opaque);
      const error=new Error();
      Object.defineProperty(error, 'message', {get:()=>{getterCalls++;return 'SYNTHETIC_ERROR_GETTER';}});
      context.console.error(error);
      const snap=context.window.__ANISGUARD_DESKTOP_DIAGNOSTICS__.snapshotConsole(100);
      process.stdout.write(JSON.stringify({snap,getterCalls,immutable:Object.getOwnPropertyDescriptor(context.window,'__ANISGUARD_DESKTOP_DIAGNOSTICS__')}));
    """
    result = subprocess.run(
        ["node", "-e", harness, str(script_path)],
        check=True,
        capture_output=True,
        text=True,
    )
    value = json.loads(result.stdout)
    assert len(value["snap"]["entries"]) == 100
    assert value["snap"]["dropped_entries"] == 26
    assert value["getterCalls"] == 0
    serialized = json.dumps(value["snap"])
    assert "SYNTHETIC_" not in serialized
    assert "readable diagnostic" in serialized
    assert "clear" not in serialized
    assert (
        "xyz" not in serialized
        and "camel" not in serialized
        and "secret" not in serialized
    )
    assert "alpha" not in serialized and "beta" not in serialized
    assert "gamma" not in serialized and "one two three" not in serialized
    assert value["immutable"]["writable"] is False
    assert value["snap"]["coverage"]["workers"] == "not-captured"
