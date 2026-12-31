"""Bounded, authenticated diagnostics for the owning AnisGuard desktop window.

This module is intentionally a small loopback adapter, not an MCP server. The
existing MCP process invokes :func:`run_sidecar`; the app process owns the live
pywebview window and answers only four fixed diagnostic actions.
"""

from __future__ import annotations

import argparse
import base64
import binascii
import ctypes
import hashlib
import http.server
import json
import os
import re
import secrets
import stat
import struct
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path
from urllib.parse import parse_qsl, urlencode, urlsplit

MAX_REQUEST_BYTES = 16 * 1024
MAX_RESPONSE_BYTES = 2 * 1024 * 1024
MAX_SCREENSHOT_BYTES = 1024 * 1024
CALL_TIMEOUT_SECONDS = 3.0
UI_ORIGIN = "http://127.0.0.1:8488"
_ACTIONS = {"status", "snapshot", "console", "screenshot"}
_TOKEN_HEADER = "X-AnisGuard-Token"
_SAFE_PROJECT_SCOPE = re.compile(r"^[^\x00-\x1f\x7f]{1,2048}$")


def _canonical_repo(repo_root: str | os.PathLike[str]) -> str:
    return str(Path(repo_root).resolve(strict=True))


def desktop_url(port: int) -> str:
    """Use the existing project deep link when the native launcher is scoped."""
    origin = f"http://127.0.0.1:{port}"
    project = os.environ.get("ANISGUARD_DESKTOP_PROJECT")
    if not project:
        return origin
    if (
        not _SAFE_PROJECT_SCOPE.fullmatch(project)
        or not Path(project).is_absolute()
        or _canonical_repo(project) != project
        or not Path(project).is_dir()
    ):
        raise ValueError("desktop project must be an exact canonical directory")
    return origin + "/?" + urlencode({"dir": project})


def _registry_path(repo_root: str, state_dir: str | os.PathLike[str]) -> Path:
    digest = hashlib.sha256(repo_root.encode("utf-8")).hexdigest()
    return Path(state_dir) / "desktop-diagnostics" / f"{digest}.json"


def _process_start(pid: int) -> str:
    if sys.platform.startswith("linux"):
        fields = (
            (Path("/proc") / str(pid) / "stat").read_text().rsplit(")", 1)[1].split()
        )
        if fields[0] == "Z":
            raise ValueError("desktop process is a zombie")
        return fields[19]
    if os.name == "nt":
        kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel.OpenProcess.argtypes = [ctypes.c_ulong, ctypes.c_int, ctypes.c_ulong]
        kernel.OpenProcess.restype = ctypes.c_void_p
        kernel.GetProcessTimes.argtypes = [
            ctypes.c_void_p,
            ctypes.c_void_p,
            ctypes.c_void_p,
            ctypes.c_void_p,
            ctypes.c_void_p,
        ]
        kernel.CloseHandle.argtypes = [ctypes.c_void_p]
        handle = kernel.OpenProcess(0x1000, False, pid)  # QUERY_LIMITED_INFORMATION
        if not handle:
            raise ValueError("desktop process is unavailable")
        try:
            creation = ctypes.c_ulonglong()
            exited = ctypes.c_ulonglong()
            kernel_time = ctypes.c_ulonglong()
            user_time = ctypes.c_ulonglong()
            if not kernel.GetProcessTimes(
                handle,
                ctypes.byref(creation),
                ctypes.byref(exited),
                ctypes.byref(kernel_time),
                ctypes.byref(user_time),
            ):
                raise ValueError("desktop process start time is unavailable")
            return str(creation.value)
        finally:
            kernel.CloseHandle(handle)
    raise RuntimeError("desktop process identity is unsupported on this platform")


def _owner_controlled(path: Path, info) -> bool:
    if hasattr(os, "getuid"):
        return info.st_uid == os.getuid()
    if os.name == "nt":
        user_home = (
            Path(os.environ.get("ANISGUARD_USER_HOME", str(Path.home())))
            .expanduser()
            .resolve()
        )
        resolved = path.resolve()
        return resolved == user_home or user_home in resolved.parents
    return False


def _validate_app_process(repo_root: str) -> tuple[int, str]:
    if "--headless" in sys.argv or "--browser" in sys.argv:
        raise RuntimeError("desktop diagnostics require the native app launch")
    flags = [arg for arg in sys.argv[1:] if arg.startswith("--")]
    if flags not in ([], ["--app"], ["--reuse-server"], ["--app", "--reuse-server"]):
        raise RuntimeError("desktop launch arguments are not an approved app mode")
    script = Path(sys.argv[0]).resolve()
    approved_scripts = (
        Path(repo_root, "server.py").resolve(),
        Path(repo_root, "launcher.py").resolve(),
    )
    if script not in approved_scripts:
        raise RuntimeError(
            "desktop process is not this repository's server.py or launcher.py"
        )
    if sys.platform.startswith("linux"):
        from anisguard.platform import launch_readiness

        argv, ticks = launch_readiness._runtime_process(os.getpid(), repo_root)
        proc_flags = [arg for arg in argv[2:] if arg.startswith("--")]
        if proc_flags not in (
            [],
            ["--app"],
            ["--reuse-server"],
            ["--app", "--reuse-server"],
        ):
            raise RuntimeError("desktop process identity changed")
        if Path(argv[1]).resolve() not in approved_scripts:
            raise RuntimeError("desktop process script identity changed")
        return os.getpid(), ticks
    return os.getpid(), _process_start(os.getpid())


def _secure_directory(path: Path) -> None:
    if path.is_symlink():
        raise ValueError("desktop diagnostics state directory may not be a symlink")
    path.mkdir(mode=0o700, parents=True, exist_ok=True)
    info = path.lstat()
    if not stat.S_ISDIR(info.st_mode) or not _owner_controlled(path, info):
        raise ValueError("desktop diagnostics state directory is not owner controlled")
    if os.name != "nt":
        os.chmod(path, 0o700)


def _atomic_registry(path: Path, record: dict) -> None:
    _secure_directory(path.parent)
    fd, staged_name = tempfile.mkstemp(prefix=".registry-", dir=path.parent)
    staged = Path(staged_name)
    try:
        if hasattr(os, "fchmod"):
            os.fchmod(fd, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(record, handle, separators=(",", ":"), sort_keys=True)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(staged, path)
        if os.name != "nt":
            os.chmod(path, 0o600)
    finally:
        staged.unlink(missing_ok=True)


def _read_registry(path: Path, repo_root: str) -> dict:
    if path.is_symlink():
        raise ValueError("desktop diagnostics registry may not be a symlink")
    info = path.lstat()
    if not stat.S_ISREG(info.st_mode) or not _owner_controlled(path, info):
        raise ValueError("desktop diagnostics registry is not owner controlled")
    if os.name != "nt" and info.st_mode & 0o077:
        raise ValueError("desktop diagnostics registry permissions are too broad")
    if info.st_size > 8192:
        raise ValueError("desktop diagnostics registry is oversized")
    record = json.loads(path.read_text(encoding="utf-8"))
    if record.get("repo_root") != repo_root:
        raise ValueError("desktop diagnostics repository scope mismatch")
    return record


def _validate_request(request: object, repo_root: str) -> tuple[str, int]:
    if not isinstance(request, dict) or set(request) != {"tool", "arguments"}:
        raise ValueError("invalid desktop diagnostics request")
    if request["tool"] != "app_diagnostics" or not isinstance(
        request["arguments"], dict
    ):
        raise ValueError("unknown desktop diagnostics tool")
    args = request["arguments"]
    if set(args) - {"repo_scope", "action", "limit"}:
        raise ValueError("unknown desktop diagnostics argument")
    if args.get("repo_scope") != repo_root:
        raise ValueError("desktop diagnostics repository scope mismatch")
    action = args.get("action")
    if action not in _ACTIONS:
        raise ValueError("unknown desktop diagnostics action")
    limit = args.get("limit", 100)
    if action == "console":
        if (
            isinstance(limit, bool)
            or not isinstance(limit, int)
            or not 1 <= limit <= 100
        ):
            raise ValueError("console limit must be between 1 and 100")
    elif "limit" in args:
        raise ValueError("limit is only valid for console diagnostics")
    return action, limit


class _SerialWindowCalls:
    """At most one renderer call, including calls that outlive the wait."""

    def __init__(self, window):
        self.window = window
        self.lock = threading.Lock()
        self.worker = None

    def call(
        self,
        action: str,
        limit: int = 100,
        *,
        project_scope=None,
        timeout=CALL_TIMEOUT_SECONDS,
    ):
        if timeout <= 0 or not self.lock.acquire(blocking=False):
            raise TimeoutError("desktop renderer is busy or unavailable")
        finished = threading.Event()
        result = {}

        def run():
            try:
                result["value"] = self._observe(action, limit, project_scope)
            except BaseException as exc:  # returned as a bounded failure, not hidden
                result["error"] = type(exc).__name__
            finally:
                self.lock.release()
                finished.set()

        self.worker = threading.Thread(
            target=run, name="anisguard-desktop-diagnostics", daemon=True
        )
        self.worker.start()
        if not finished.wait(timeout):
            raise TimeoutError("desktop renderer diagnostic timed out")
        if "error" in result:
            raise RuntimeError("desktop renderer diagnostic failed: " + result["error"])
        return result.get("value")

    def _observe(self, action, limit, project_scope):
        if action == "screenshot":
            return _capture_screenshot(self.window, CALL_TIMEOUT_SECONDS)
        if action == "status":
            return _window_status(self.window)
        if action in ("project_match", "content_scope"):
            scope = json.dumps(project_scope)
            predicate = (
                "(() => location.origin === "
                + json.dumps(UI_ORIGIN)
                + " && location.pathname === '/' && !location.hash"
                + " && document.getElementById('active-project-select')"
                + "?.value === "
                + scope
            )
            if action == "content_scope":
                # Console and visible logs can survive scope switches.
                predicate += (
                    " && typeof initialActiveProjectScope === 'string'"
                    " && (initialActiveProjectScope === "
                    + scope
                    + " || (!initialActiveProjectScope"
                    " && activeProjectGeneration === 1))"
                    " && activeProjectGeneration"
                    " <= (initialActiveProjectScope ? 0 : 1)"
                    " ? [performance.timeOrigin, activeProjectGeneration]"
                    " : null"
                )
            return self.window.evaluate_js(predicate + ")()")
        if action == "console":
            return self.window.evaluate_js(
                "window.__ANISGUARD_DESKTOP_DIAGNOSTICS__ ? "
                f"window.__ANISGUARD_DESKTOP_DIAGNOSTICS__.snapshotConsole({limit}) : null"
            )
        return self.window.evaluate_js(_SNAPSHOT_SCRIPT)


_SNAPSHOT_SCRIPT = r"""(() => {
 const out={title:document.title, url:location.origin+location.pathname,
   viewport:{width:innerWidth,height:innerHeight}, entries:[], omissions:0};
 const nodes=[...document.querySelectorAll(
   'h1,h2,h3,button,[role="button"],[role="status"],[aria-live]')];
 for (const n of nodes) {
  if (out.entries.length>=120) { out.omissions++; continue; }
  const tag=n.tagName.toLowerCase();
  const text=n.innerText||n.getAttribute('aria-label')||n.getAttribute('title')||'';
  const r=n.getBoundingClientRect();
  if (!text.trim() || r.width<=0 || r.height<=0) continue;
  out.entries.push({kind:tag, text:text.trim().slice(0,240),
    bounds:{x:Math.round(r.x),y:Math.round(r.y),
      width:Math.round(r.width),height:Math.round(r.height)}});
 }
 const project=document.querySelector('#active-project-select');
 if (project) {
  const rect=project.getBoundingClientRect();
  if (rect.width>0 && rect.height>0 && project.selectedOptions.length) {
   out.entries.push({kind:'active-project',
     text:project.selectedOptions[0].textContent.trim().slice(0,240)});
  }
 }
 while (JSON.stringify(out).length>32000 && out.entries.length) {
   out.entries.pop(); out.omissions++;
 }
 return out;
})()"""


def _window_status(window, timeout=CALL_TIMEOUT_SECONDS) -> dict:
    if getattr(getattr(window, "gui", None), "renderer", None) == "gtkwebkit2":
        return _gtk_invoke(lambda: _window_status_on_gtk(window), timeout=timeout)
    return _window_status_on_gtk(window)


def _window_status_on_gtk(window) -> dict:
    native = getattr(window, "native", None)
    view = _webkit_view(window)
    visible = False
    try:
        visible = bool(native and native.get_visible() and native.get_mapped())
    except (AttributeError, RuntimeError):
        pass
    current_url = None
    try:
        current_url = view.get_uri() if view is not None else None
    except (AttributeError, RuntimeError):
        # silent-fallback-allow: gui-probe native webview may have no active URI during lifecycle transition
        pass
    # pywebview width/height queue a GTK callback and wait. This function is
    # already on that main context, so use the native getter directly.
    width, height = native.get_size() if native is not None else (0, 0)
    return {
        "state": "visible_window_attached"
        if visible and view is not None
        else "desktop_window_unavailable",
        "visible": visible,
        "window_id": str(getattr(window, "uid", ""))[:32],
        "title": str(getattr(window, "title", ""))[:160],
        "url": _safe_page_url(current_url),
        "dimensions": {
            "width": int(width),
            "height": int(height),
        },
        "renderer": (
            str(getattr(getattr(window, "gui", None), "renderer", "webkitgtk"))
            if view is not None
            else "unknown"
        ),
        "coverage": {
            "actual_window": view is not None and visible,
            "headless_substitute": False,
        },
    }


def _webkit_view(window):
    gui = getattr(window, "gui", None)
    if gui is None:
        return None
    instances = getattr(gui, "instances", None)
    if instances is None:
        instances = getattr(getattr(gui, "BrowserView", None), "instances", {})
    return getattr(instances.get(getattr(window, "uid", "")), "webview", None)


def _safe_page_url(value) -> str | None:
    if not isinstance(value, str):
        return None
    parsed = urlsplit(value)
    if parsed.scheme != "http" or parsed.hostname not in {"127.0.0.1", "localhost"}:
        return "[non-local page omitted]"
    authority = parsed.hostname
    if parsed.port is not None:
        authority += f":{parsed.port}"
    return f"{parsed.scheme}://{authority}{parsed.path[:200]}"


def _allowed_ui_query(query: str) -> bool:
    if not query:
        return True
    try:
        pairs = parse_qsl(query, keep_blank_values=True, strict_parsing=True)
    except ValueError:
        return False
    if len(pairs) > 2 or len({key for key, _value in pairs}) != len(pairs):
        return False
    for key, value in pairs:
        if key == "dir":
            if not _SAFE_PROJECT_SCOPE.fullmatch(value):
                return False
        elif key == "view":
            if value != "source-map":
                return False
        else:
            return False
    return True


def _gtk_invoke(callback, timeout=CALL_TIMEOUT_SECONDS):
    try:
        import gi

        gi.require_version("Gtk", "3.0")
        from gi.repository import GLib
    except Exception as exc:
        raise RuntimeError("GTK main-context dispatch is unavailable") from exc
    done = threading.Event()
    result = {}

    def invoke():
        try:
            result["value"] = callback()
        except BaseException as exc:
            result["error"] = type(exc).__name__
        finally:
            done.set()
        return False

    GLib.idle_add(invoke)
    if not done.wait(timeout):
        raise TimeoutError("GTK main-context operation timed out")
    if "error" in result:
        raise RuntimeError("GTK main-context operation failed: " + result["error"])
    return result.get("value")


def _validate_snapshot_surface(surface) -> None:
    if surface is None:
        raise RuntimeError("empty WebKitGTK snapshot")
    width, height = surface.get_width(), surface.get_height()
    if width <= 0 or height <= 0 or width * height > 8_000_000:
        raise RuntimeError("screenshot dimensions exceed the bound")


def _validate_snapshot_bytes(data: bytes) -> None:
    if len(data) > MAX_SCREENSHOT_BYTES:
        raise RuntimeError("screenshot exceeds the 1 MiB bound")
    if not _valid_png(data):
        raise RuntimeError("WebKitGTK returned invalid PNG screenshot data")


def _capture_screenshot(window, timeout: float) -> bytes:
    view = _webkit_view(window)
    if view is None or not _window_status(window)["visible"]:
        raise RuntimeError("visible WebKitGTK window is unavailable")
    try:
        import gi

        gi.require_version("WebKit2", "4.1")
        gi.require_foreign("cairo")
        from gi.repository import GLib, WebKit2
    except Exception as exc:
        raise RuntimeError("WebKitGTK screenshot API is unavailable") from exc

    done = threading.Event()
    result = {}

    def begin_capture():
        try:
            region = WebKit2.SnapshotRegion.VISIBLE
            options = WebKit2.SnapshotOptions.NONE
            view.get_snapshot(region, options, None, complete)
        except BaseException as exc:
            result["error"] = type(exc).__name__
            done.set()
        return False

    def complete(webview, task, *_args):
        try:
            surface = webview.get_snapshot_finish(task)
            _validate_snapshot_surface(surface)
            output = tempfile.SpooledTemporaryFile(max_size=256 * 1024)
            surface.write_to_png(output)
            output.seek(0)
            data = output.read(MAX_SCREENSHOT_BYTES + 1)
            _validate_snapshot_bytes(data)
            result["data"] = data
        except BaseException as exc:
            result["error"] = type(exc).__name__
        finally:
            done.set()

    GLib.idle_add(begin_capture)
    if not done.wait(timeout):
        raise TimeoutError("WebKitGTK screenshot timed out")
    if "error" in result:
        raise RuntimeError("WebKitGTK screenshot failed: " + result["error"])
    return result["data"]


def _read_png_chunk(data: bytes, offset: int) -> tuple[bytes, int, int] | None:
    length = struct.unpack_from(">I", data, offset)[0]
    chunk_end = offset + 12 + length
    if length > MAX_SCREENSHOT_BYTES or chunk_end > len(data):
        return None
    chunk_type = data[offset + 4 : offset + 8]
    chunk = data[offset + 4 : offset + 8 + length]
    expected_crc = struct.unpack_from(">I", data, offset + 8 + length)[0]
    if (binascii.crc32(chunk) & 0xFFFFFFFF) != expected_crc:
        return None
    return chunk_type, length, chunk_end


def _valid_png(data: bytes) -> bool:
    if not isinstance(data, bytes) or not data.startswith(b"\x89PNG\r\n\x1a\n"):
        return False
    offset = 8
    seen_header = seen_data = seen_end = False
    while offset + 12 <= len(data):
        chunk = _read_png_chunk(data, offset)
        if chunk is None:
            return False
        chunk_type, length, chunk_end = chunk
        if not seen_header:
            if chunk_type != b"IHDR" or length != 13:
                return False
            width, height = struct.unpack_from(">II", data, offset + 8)
            if width <= 0 or height <= 0 or width * height > 8_000_000:
                return False
            seen_header = True
        elif chunk_type == b"IDAT":
            seen_data = True
        elif chunk_type == b"IEND":
            if length != 0 or chunk_end != len(data):
                return False
            seen_end = True
            break
        offset = chunk_end
    return seen_header and seen_data and seen_end


class _BridgeHandler(http.server.BaseHTTPRequestHandler):
    server_version = "AnisGuardDesktopDiagnostics/1"
    sys_version = ""

    def log_message(self, *_args):
        return

    def do_POST(self):
        bridge = self.server.bridge
        if self.path != "/v1/diagnostics":
            self.send_error(404)
            return
        try:
            body = self._read_request_body(bridge)
            response = self._dispatch_request_body(bridge, body)
            encoded = json.dumps(response, separators=(",", ":")).encode("utf-8")
            if len(encoded) > MAX_RESPONSE_BYTES:
                raise ValueError("diagnostic response is oversized")
            self.send_response(200)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(encoded)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(encoded)
        except (ValueError, json.JSONDecodeError):
            self.send_error(400)
        except (TimeoutError, RuntimeError) as exc:
            self._json_error("desktop_diagnostic_unavailable", str(exc)[:200])
        except Exception:
            self._json_error("desktop_diagnostic_failed", "diagnostic request failed")

    def _read_request_body(self, bridge) -> bytes:
        if self.headers.get("Host") != f"127.0.0.1:{bridge.port}":
            raise ValueError("invalid host")
        if self.headers.get("Origin") != bridge.ui_origin:
            raise ValueError("invalid origin")
        if not secrets.compare_digest(
            self.headers.get(_TOKEN_HEADER, ""), bridge.nonce
        ):
            raise ValueError("invalid token")
        raw_length = self.headers.get("Content-Length", "")
        if not raw_length.isdecimal() or int(raw_length) > MAX_REQUEST_BYTES:
            raise ValueError("invalid request size")
        self.connection.settimeout(0.75)
        body = self.rfile.read(int(raw_length))
        if len(body) != int(raw_length):
            raise ValueError("truncated request")
        return body

    def _dispatch_request_body(self, bridge, body):
        request = json.loads(body)
        if not isinstance(request, dict) or not isinstance(
            request.get("arguments"), dict
        ):
            raise ValueError("invalid desktop diagnostics request")
        requested = request["arguments"].get("repo_scope")
        if (
            not isinstance(requested, str)
            or not _SAFE_PROJECT_SCOPE.fullmatch(requested)
            or not Path(requested).is_absolute()
        ):
            raise ValueError("invalid desktop diagnostics repository scope")
        action, limit = _validate_request(request, requested)
        if requested == bridge.repo_root:
            return bridge.dispatch(action, limit)
        if action == "status" and _canonical_repo(requested) == requested:
            return bridge.project_status(requested)
        raise ValueError("desktop diagnostics repository scope mismatch")

    def _json_error(self, code, message):
        body = json.dumps(
            {"success": False, "error": code, "message": message}
        ).encode()
        self.send_response(503)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


class _NoRedirectHandler(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *_args, **_kwargs):
        return None


class _BoundedThreadingHTTPServer(http.server.ThreadingHTTPServer):
    """Keep the IPC listener from creating an unbounded number of handlers."""

    daemon_threads = True
    request_queue_size = 8

    def __init__(self, *args, **kwargs):
        self._request_slots = threading.BoundedSemaphore(2)
        super().__init__(*args, **kwargs)

    def get_request(self):
        request, client_address = super().get_request()
        request.settimeout(0.75)
        return request, client_address

    def process_request(self, request, client_address):
        if not self._request_slots.acquire(blocking=False):
            self.shutdown_request(request)
            return
        try:
            super().process_request(request, client_address)
        except BaseException:
            self._request_slots.release()
            raise

    def process_request_thread(self, request, client_address):
        try:
            super().process_request_thread(request, client_address)
        finally:
            self._request_slots.release()


class DesktopDiagnosticsBridge:
    def __init__(self, window, repo_root, state_dir, ui_origin=UI_ORIGIN):
        self.repo_root = _canonical_repo(repo_root)
        self.pid, self.start_ticks = _validate_app_process(self.repo_root)
        self.window = window
        self.ui_origin = ui_origin
        if ui_origin != UI_ORIGIN:
            raise ValueError("UI origin must match the registered AnisGuard origin")
        self.nonce = secrets.token_urlsafe(32)
        self.session_id = secrets.token_hex(16)
        self.created_at = int(time.time())
        self._calls = _SerialWindowCalls(window)
        self._httpd = _BoundedThreadingHTTPServer(("127.0.0.1", 0), _BridgeHandler)
        self.port = self._httpd.server_address[1]
        self._httpd.bridge = self
        self.registry_path = _registry_path(self.repo_root, state_dir)
        self._closed = False
        self._loaded = threading.Event()
        self._hook_loaded_event()
        _atomic_registry(
            self.registry_path,
            {
                "schema": 1,
                "repo_root": self.repo_root,
                "pid": self.pid,
                "start_ticks": self.start_ticks,
                "executable": os.path.realpath(sys.executable),
                "port": self.port,
                "nonce": self.nonce,
                "window_id": str(getattr(window, "uid", ""))[:32],
                "session_id": self.session_id,
                "ui_origin": ui_origin,
                "created_at": self.created_at,
            },
        )
        self._thread = threading.Thread(
            target=self._httpd.serve_forever, name="anisguard-desktop-ipc", daemon=True
        )
        self._thread.start()

    def _hook_loaded_event(self):
        events = getattr(self.window, "events", None)
        loaded = getattr(events, "loaded", None)
        if loaded is not None and hasattr(loaded, "__iadd__"):
            loaded += self._loaded.set
        else:
            self._loaded.set()

    def dispatch(self, action, limit):
        if self._closed or _process_start(self.pid) != self.start_ticks:
            raise RuntimeError("desktop process identity changed")
        if action == "status":
            status = _window_status(self.window)
            status["loaded"] = bool(
                self._loaded.is_set()
                or getattr(getattr(self.window, "events", None), "loaded", None)
                and self.window.events.loaded.is_set()
            )
            return self._envelope(
                action,
                status=status,
                coverage={
                    "console_bootstrap": "reported by the console action",
                    "native_network_details": False,
                    "workers": False,
                },
            )
        self._verify_content_window()
        deadline = time.monotonic() + CALL_TIMEOUT_SECONDS - 0.1

        def checked_scope():
            return self._calls.call(
                "content_scope",
                project_scope=self.repo_root,
                timeout=deadline - time.monotonic(),
            )

        scope = checked_scope()
        if not isinstance(scope, list) or len(scope) != 2:
            raise RuntimeError(
                "desktop window content requires a fresh view of the app repository"
            )
        value = self._calls.call(action, limit, timeout=deadline - time.monotonic())
        if checked_scope() != scope:
            raise RuntimeError("desktop project changed during the diagnostic")
        if action == "screenshot":
            return self._screenshot_envelope(action, value)
        if action == "console":
            if not isinstance(value, dict):
                value = {"entries": [], "coverage": {"bootstrap": "not installed"}}
            return self._envelope(action, **value)
        return self._envelope(
            action,
            snapshot=value,
            coverage={
                "fields": "visible headings, buttons, live status and selected project only",
                "native_dialogs": False,
            },
        )

    def _verify_content_window(self):
        status = _window_status(self.window)
        if getattr(getattr(self.window, "gui", None), "renderer", None) == "gtkwebkit2":
            current_url = _gtk_invoke(lambda: _webkit_view(self.window).get_uri())
        else:
            current_url = self.window.get_current_url()
        parsed_url = urlsplit(current_url or "")
        current_origin = f"{parsed_url.scheme}://{parsed_url.netloc}"
        if (
            current_origin != self.ui_origin
            or parsed_url.path not in ("", "/")
            or parsed_url.fragment
            or not _allowed_ui_query(parsed_url.query)
        ):
            raise RuntimeError("desktop page origin does not match the registered UI")
        if not status["visible"]:
            raise RuntimeError("visible desktop window is unavailable")

    def _screenshot_envelope(self, action, value):
        if not isinstance(value, bytes) or not value.startswith(b"\x89PNG\r\n\x1a\n"):
            raise RuntimeError("desktop screenshot is not PNG data")
        if len(value) > MAX_SCREENSHOT_BYTES:
            raise RuntimeError("desktop screenshot exceeds the 1 MiB bound")
        if not _valid_png(value):
            raise RuntimeError("desktop screenshot is not valid PNG data")
        return self._envelope(
            action,
            image={
                "mime_type": "image/png",
                "data": base64.b64encode(value).decode("ascii"),
            },
            coverage={"screenshot": "visible WebKit renderer pixels"},
        )

    def project_status(self, repo_scope):
        if self._closed or _process_start(self.pid) != self.start_ticks:
            raise RuntimeError("desktop process identity changed")
        if not self._loaded.is_set():
            raise RuntimeError("AnisGuard Desktop has not loaded its project view")
        deadline = time.monotonic() + CALL_TIMEOUT_SECONDS - 0.1
        status = _window_status(self.window, timeout=deadline - time.monotonic())
        if not status["visible"]:
            raise RuntimeError("visible desktop window is unavailable")
        if (
            self._calls.call(
                "project_match",
                project_scope=repo_scope,
                timeout=deadline - time.monotonic(),
            )
            is not True
        ):
            raise RuntimeError(
                "requested repository is not selected in AnisGuard Desktop"
            )
        return self._envelope(
            "status",
            repo_scope=repo_scope,
            status={key: status[key] for key in ("state", "visible", "renderer")},
            coverage={"scope": "selected_project", "window_content": False},
        )

    def _envelope(self, action, *, repo_scope=None, **fields):
        return {
            "packet_kind": "bounded_app_diagnostics",
            "tool": "app_diagnostics",
            "repo_scope": repo_scope or self.repo_root,
            "success": True,
            "action": action,
            "identity": {
                "pid": self.pid,
                "start_ticks": self.start_ticks,
                "window_id": str(getattr(self.window, "uid", ""))[:32],
                "session_id": self.session_id,
            },
            **fields,
        }

    def close(self):
        if self._closed:
            return
        self._closed = True
        self._httpd.shutdown()
        self._httpd.server_close()
        self._thread.join(timeout=1)
        try:
            record = _read_registry(self.registry_path, self.repo_root)
            if record.get("session_id") == self.session_id:
                self.registry_path.unlink()
        except (OSError, ValueError, json.JSONDecodeError):
            pass


class UnavailableDesktopDiagnostics:
    """An unqualified observer must not prevent the existing app from opening."""

    available = False

    def __init__(self, reason):
        self.reason = reason
        print(f"AnisGuard desktop diagnostics unavailable: {reason}", file=sys.stderr)

    def close(self):
        pass


def start_bridge(window, repo_root, state_dir, ui_origin=UI_ORIGIN):
    """Attach one bounded local diagnostic endpoint to the actual pywebview window."""
    if not sys.platform.startswith("linux") or getattr(sys, "frozen", False):
        return UnavailableDesktopDiagnostics(
            "native adapter not qualified on this platform/build"
        )
    if ui_origin != UI_ORIGIN:
        return UnavailableDesktopDiagnostics(
            "diagnostics require the verified port 8488 app"
        )
    try:
        _validate_app_process(_canonical_repo(repo_root))
    except RuntimeError as exc:
        return UnavailableDesktopDiagnostics(str(exc))
    return DesktopDiagnosticsBridge(window, repo_root, state_dir, ui_origin)


def _default_state_dir() -> Path:
    if os.environ.get("ANISGUARD_STATE_DIR"):
        return Path(os.environ["ANISGUARD_STATE_DIR"]).expanduser()
    user_home = Path(
        os.environ.get("ANISGUARD_USER_HOME", str(Path.home()))
    ).expanduser()
    return user_home / ".anisguard"


def _verify_windows_registered_process(record: dict, pid: int) -> None:
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.OpenProcess.argtypes = [ctypes.c_ulong, ctypes.c_int, ctypes.c_ulong]
    kernel.OpenProcess.restype = ctypes.c_void_p
    kernel.QueryFullProcessImageNameW.argtypes = [
        ctypes.c_void_p,
        ctypes.c_ulong,
        ctypes.c_wchar_p,
        ctypes.POINTER(ctypes.c_ulong),
    ]
    kernel.CloseHandle.argtypes = [ctypes.c_void_p]
    handle = kernel.OpenProcess(0x1000, False, pid)
    if not handle:
        raise RuntimeError("desktop process is unavailable")
    try:
        buffer = ctypes.create_unicode_buffer(32768)
        size = ctypes.c_ulong(len(buffer))
        if not kernel.QueryFullProcessImageNameW(handle, 0, buffer, ctypes.byref(size)):
            raise RuntimeError("desktop executable identity is unavailable")
        if os.path.normcase(os.path.realpath(buffer.value)) != os.path.normcase(
            record.get("executable", "")
        ):
            raise RuntimeError("desktop executable identity changed")
    finally:
        kernel.CloseHandle(handle)


def _verify_registered_process(record: dict, repo_root: str, port: int) -> None:
    pid = record["pid"]
    if not sys.platform.startswith("linux"):
        if os.name == "nt":
            _verify_windows_registered_process(record, pid)
        return
    from anisguard.platform import launch_readiness

    proc = Path("/proc") / str(pid)
    if hasattr(os, "getuid") and proc.stat().st_uid != os.getuid():
        raise RuntimeError("desktop process belongs to another user")
    if os.path.realpath(proc / "cwd") != repo_root:
        raise RuntimeError("desktop process belongs to another repository")
    if os.path.realpath(proc / "exe") != record.get("executable"):
        raise RuntimeError("desktop process executable identity changed")
    argv = (
        proc.joinpath("cmdline").read_bytes().decode("utf-8").rstrip("\0").split("\0")
    )
    flags = [arg for arg in argv[2:] if arg.startswith("--")]
    if launch_readiness._process_start(pid) != record["start_ticks"] or flags not in (
        [],
        ["--app"],
        ["--reuse-server"],
        ["--app", "--reuse-server"],
    ):
        raise RuntimeError("desktop app launch identity does not match the registry")
    scripts = {Path(repo_root, name).resolve() for name in ("server.py", "launcher.py")}
    if len(argv) < 2 or Path(argv[1]).resolve() not in scripts:
        raise RuntimeError("desktop app script identity does not match the registry")
    if not launch_readiness._owns_listener(pid, port):
        raise RuntimeError("desktop IPC listener is not owned by the registered app")


def _verify_main_backend(repo_root: str, executable: str) -> None:
    from anisguard.platform import launch_readiness

    state, identity = launch_readiness.inspect_backend(8488, repo_root)
    if state not in ("ready", "stale") or not isinstance(identity, dict):
        raise RuntimeError("AnisGuard main UI backend identity is not ready")
    process = identity.get("process")
    if not isinstance(process, dict) or type(process.get("pid")) is not int:
        raise RuntimeError("AnisGuard main UI backend process identity is missing")
    pid = process["pid"]
    _argv, start = launch_readiness._runtime_process(
        pid, repo_root, expected_executable=executable
    )
    if process.get("start_ticks") != start or not launch_readiness._owns_listener(
        pid, 8488
    ):
        raise RuntimeError(
            "AnisGuard main UI listener owner does not match the backend"
        )


def _sidecar_registry(canonical, action, directory):
    app_root = canonical
    try:
        record = _read_registry(_registry_path(app_root, directory), app_root)
    except FileNotFoundError:
        configured_app = os.environ.get("ANISGUARD_DESKTOP_APP_ROOT")
        if not configured_app or action != "status":
            raise
        app_root = _canonical_repo(configured_app)
        if configured_app != app_root or app_root == canonical:
            raise ValueError(
                "desktop application root must be an exact canonical path"
            ) from None
        try:
            record = _read_registry(_registry_path(app_root, directory), app_root)
        except FileNotFoundError as exc:
            raise RuntimeError(
                "Open AnisGuard Desktop and select the requested project"
            ) from exc
    return app_root, record


def _verify_sidecar_registry(record: dict, app_root: str) -> int:
    pid = record.get("pid")
    if (
        isinstance(pid, bool)
        or not isinstance(pid, int)
        or _process_start(pid) != record.get("start_ticks")
    ):
        raise RuntimeError("desktop process identity is stale or reused")
    port = record.get("port")
    if isinstance(port, bool) or not isinstance(port, int) or not 1 <= port <= 65535:
        raise RuntimeError("desktop diagnostics registry has an invalid port")
    if not isinstance(record.get("session_id"), str) or len(record["session_id"]) != 32:
        raise RuntimeError("desktop diagnostics session identity is invalid")
    if record.get("ui_origin") != UI_ORIGIN:
        raise RuntimeError("desktop diagnostics UI origin does not match")
    _verify_registered_process(record, app_root, port)
    _verify_main_backend(app_root, record["executable"])
    return port


def _send_sidecar_request(req, timeout, *, selected_project):
    try:
        opener = urllib.request.build_opener(
            urllib.request.ProxyHandler({}), _NoRedirectHandler()
        )
        with opener.open(req, timeout=timeout) as response:
            raw = response.read(MAX_RESPONSE_BYTES + 1)
    except urllib.error.HTTPError as exc:
        if selected_project and exc.code == 503:
            try:
                failure = json.loads(exc.read(1024))
                message = failure.get("message")
                if (
                    failure.get("error") == "desktop_diagnostic_unavailable"
                    and isinstance(message, str)
                    and 0 < len(message) <= 200
                ):
                    raise RuntimeError(message) from exc
            except (OSError, UnicodeDecodeError, ValueError, AttributeError):
                pass
        raise RuntimeError("desktop diagnostics IPC rejected the request") from exc
    return raw


def run_sidecar(repo_root, request, state_dir=None, timeout=CALL_TIMEOUT_SECONDS):
    """Forward one fixed-schema request to the owning app and return its envelope."""
    canonical = _canonical_repo(repo_root)
    action, _limit = _validate_request(request, canonical)
    directory = state_dir or _default_state_dir()
    app_root, record = _sidecar_registry(canonical, action, directory)
    port = _verify_sidecar_registry(record, app_root)
    body = json.dumps(request, separators=(",", ":")).encode("utf-8")
    if len(body) > MAX_REQUEST_BYTES:
        raise ValueError("desktop diagnostics request exceeds the bound")
    req = urllib.request.Request(
        f"http://127.0.0.1:{port}/v1/diagnostics",
        data=body,
        method="POST",
        headers={
            "Host": f"127.0.0.1:{port}",
            "Origin": UI_ORIGIN,
            _TOKEN_HEADER: record["nonce"],
            "Content-Type": "application/json",
        },
    )
    raw = _send_sidecar_request(req, timeout, selected_project=app_root != canonical)
    if len(raw) > MAX_RESPONSE_BYTES:
        raise ValueError("desktop diagnostics response exceeds the bound")
    envelope = json.loads(raw)
    if (
        envelope.get("repo_scope") != canonical
        or envelope.get("identity", {}).get("session_id") != record["session_id"]
    ):
        raise RuntimeError("desktop diagnostics response identity mismatch")
    if (
        envelope.get("action") != action
        or envelope.get("packet_kind") != "bounded_app_diagnostics"
    ):
        raise RuntimeError("desktop diagnostics response schema mismatch")
    return envelope


def _cli():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", required=True)
    parser.add_argument("--request-hex")
    parser.add_argument("--request-file")
    args = parser.parse_args()
    if bool(args.request_hex) == bool(args.request_file):
        parser.error("provide exactly one of --request-hex or --request-file")
    if args.request_hex:
        try:
            raw = bytes.fromhex(args.request_hex)
        except ValueError as exc:
            parser.error(f"invalid request hex: {exc}")
    else:
        request_path = Path(args.request_file)
        if request_path.is_symlink() or not request_path.is_file():
            parser.error("request file must be a regular non-symlink file")
        if request_path.stat().st_size > MAX_REQUEST_BYTES:
            parser.error("request file exceeds the bound")
        raw = request_path.read_bytes()
    if len(raw) > MAX_REQUEST_BYTES:
        parser.error("request exceeds the bound")
    action = ""
    try:
        request = json.loads(raw.decode("utf-8"))
        action, _limit = _validate_request(request, _canonical_repo(args.repo))
        result = run_sidecar(args.repo, request)
    except Exception as exc:
        result = {
            "packet_kind": "bounded_app_diagnostics",
            "tool": "app_diagnostics",
            "repo_scope": str(Path(args.repo).resolve()),
            "success": False,
            "action": action,
            "error": "desktop_diagnostic_unavailable",
            "message": str(exc)[:240],
        }
    sys.stdout.write(json.dumps(result, separators=(",", ":")) + "\n")


if __name__ == "__main__":
    _cli()
