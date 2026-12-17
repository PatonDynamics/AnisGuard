"""
AnisGuard Desktop Launcher — pywebview 6.x compatible
Opens the UI as a native desktop window. No browser chrome.
Cross-platform: Linux (GTK/WebKit), Windows 11 (Edge WebView2).
"""

import os
import socket
import sys
import threading

import desktop_diagnostics
from anisguard.platform import launch_readiness

# ── Must import gi BEFORE webview on Linux ──────────────────────
try:
    import gi

    gi.require_version("Gtk", "3.0")
    gi.require_version("WebKit2", "4.1")
except (ImportError, ValueError):
    # silent-fallback-allow: platform-probe GTK/WebKit2 bindings optional outside GTK Linux hosts
    pass

import webview

import server as backend_server

# ── Path resolution ──────────────────────────────────────────────
if getattr(sys, "frozen", False):
    BASE_DIR = sys._MEIPASS
else:
    BASE_DIR = os.path.dirname(os.path.abspath(__file__))

UI_DIR = os.path.join(BASE_DIR, "ui")


# ── Port helpers ─────────────────────────────────────────────────
def find_free_port():
    preferred = backend_server.PORT
    try:
        if (
            launch_readiness.probe_backend(preferred, backend_server.BASE_DIR)
            == "absent"
        ):
            with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
                s.bind(("127.0.0.1", preferred))
                return preferred
    except OSError:
        pass
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def wait_for_server(port, timeout=8):
    return launch_readiness.wait_for_backend(
        port, backend_server.BASE_DIR, timeout, allow_startup_wait=True
    )


# ── Start backend server ─────────────────────────────────────────
def start_backend(port):
    """Run the Python backend in-process on a background thread. A plain
    subprocess.Popen([sys.executable, 'server.py']) does NOT work once this
    app is frozen by PyInstaller, because sys.executable then points at
    AnisGuard itself (no bundled python.exe interpreter exists to run a
    separate .py file) - it would just relaunch the whole app. Running the
    server directly in this process sidesteps that entirely."""
    thread = threading.Thread(
        target=backend_server.run_server, args=(port,), daemon=True
    )
    thread.start()
    return thread


# ── JS injected after page load ──────────────────────────────────
def make_bridge_js(port):
    return f"""
window.__ANISGUARD_PORT__ = {port};
window.__ANISGUARD_TOKEN__ = '{backend_server.API_TOKEN}';
(function() {{
    var base = 'http://127.0.0.1:{port}';
    var _f = window.fetch.bind(window);
    window.fetch = function(url, opts) {{
        if (typeof url === 'string' && url.startsWith('/')) url = base + url;
        return _f(url, opts);
    }};
}})();
console.log('[AnisGuard] Desktop mode — port {port}');
"""


# ── Main ─────────────────────────────────────────────────────────
def main():
    port = find_free_port()
    url = desktop_diagnostics.desktop_url(port)
    if launch_readiness.probe_backend(port, backend_server.BASE_DIR) != "absent":
        raise RuntimeError(
            "Selected backend port is occupied or unverified; launch refused"
        )

    backend_server.DESKTOP_APP_MODE = True
    start_backend(port)
    if not wait_for_server(port):
        raise RuntimeError(
            "Backend identity could not be verified; desktop launch refused"
        )

    geometry = backend_server.desktop_window_geometry(webview)
    window = webview.create_window(
        title="AnisGuard  ·  Workspace Shield Pro",
        url=url,
        width=geometry["width"],
        height=geometry["height"],
        min_size=geometry["min_size"],
        resizable=True,
        background_color="#040704",
    )

    # pywebview 6.x: pass functions into start(), not event hooks.
    # Use run_js (not evaluate_js) so strict no-unsafe-eval CSP is respected.
    def inject_bridge():
        runner = getattr(window, "run_js", None) or window.evaluate_js
        runner(make_bridge_js(port))

    storage = os.path.join(backend_server.state_dir(), "webview-data")
    os.makedirs(storage, exist_ok=True)
    bridge = desktop_diagnostics.start_bridge(
        window,
        BASE_DIR,
        backend_server.state_dir(),
        ui_origin=f"http://127.0.0.1:{port}",
    )
    try:
        webview.start(
            inject_bridge, debug=False, private_mode=False, storage_path=storage
        )
    finally:
        bridge.close()
    # Backend runs on a daemon thread - it exits automatically with the process.


if __name__ == "__main__":
    main()
