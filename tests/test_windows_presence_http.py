"""Exercise the fallback presence route on its real PowerShell listener."""

import json
import os
import re
import shutil
import socket
import subprocess
import time
import urllib.error
import urllib.request
from pathlib import Path

import pytest

from tests.http_test_support import wait_for_console_marker, wait_for_http

ROOT = Path(__file__).resolve().parents[1]
PWSH = shutil.which("powershell.exe" if os.name == "nt" else "pwsh")
pytestmark = pytest.mark.skipif(not PWSH, reason="PowerShell unavailable")


@pytest.fixture
def presence_http(tmp_path):
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    env = dict(
        os.environ,
        ANISGUARD_PORT=str(port),
        ANISGUARD_USER_HOME=str(tmp_path / "home"),
        ANISGUARD_STATE_DIR=str(tmp_path / "state"),
        ANISGUARD_NO_BROWSER="1",
    )
    base = f"http://127.0.0.1:{port}"
    log_path = tmp_path / "server.log"
    policy = ["-ExecutionPolicy", "Bypass"] if os.name == "nt" else []
    with log_path.open("w", encoding="utf-8") as log:
        process = subprocess.Popen(
            [
                PWSH,
                "-NoProfile",
                "-NonInteractive",
                *policy,
                "-File",
                str(ROOT / "server.ps1"),
            ],
            env=env,
            cwd=tmp_path,
            stdout=log,
            stderr=subprocess.STDOUT,
        )
        try:
            deadline = time.monotonic() + 120
            wait_for_console_marker(
                process,
                log_path,
                "AnisGuard Pro GUI Server started.",
                deadline=deadline,
                message="PowerShell presence startup marker missing",
            )
            page = wait_for_http(
                process,
                base,
                log_path,
                deadline=deadline,
                message="PowerShell presence HTTP listener did not start",
            ).decode()
            token = re.search(r'window\.__ANISGUARD_TOKEN__="([a-f0-9]+)"', page)[1]
            yield base, token
        finally:
            process.terminate()
            try:
                process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait(timeout=5)


def test_powershell_presence_uses_independent_bounded_leases(presence_http):
    base, token = presence_http

    def request(payload=None, query="", *, header=True, path="/api/presence"):
        headers = {"Content-Type": "application/json"}
        if header:
            headers["X-AnisGuard-Token"] = token
        data = payload
        if payload is not None and not isinstance(payload, bytes):
            data = json.dumps(payload).encode()
        return urllib.request.Request(base + path + query, data=data, headers=headers)

    def status(*args, **kwargs):
        with urllib.request.urlopen(request(*args, **kwargs), timeout=5) as response:
            result = json.load(response)
        assert result["success"] is True
        return result["presence"]

    assert status(header=False) == {
        "is_active": False,
        "is_online": False,
        "state": "offline",
        "focused": False,
        "client": "none",
        "seconds_since_heartbeat": None,
        "lease_seconds_remaining": 0.0,
        "repo_scope": None,
        "active_sessions_count": 0,
    }
    close = {"session_id": "Values", "action": "closing"}
    for query, path in (
        ("", "/api/presence"),
        (f"?Token={token}", "/api/presence"),
        (f"??token={token}", "/api/presence"),
        (f"?token=invalid&token={token}", "/api/presence"),
        (f"?token={token}", "/api/PRESENCE"),
        (f"?token={token}", "/api/save-config"),
    ):
        with pytest.raises(urllib.error.HTTPError) as failure:
            urllib.request.urlopen(
                request(close, query, header=False, path=path), timeout=5
            )
        assert failure.value.code == 403

    for payload in (
        b"[]",
        b"{invalid}",
        b'"\xff"',
        b'{"extra":"' + b"x" * 524288 + b'"}',
    ):
        with pytest.raises(urllib.error.HTTPError) as failure:
            urllib.request.urlopen(request(payload), timeout=5)
        assert failure.value.code == 400
    assert status(header=False)["seconds_since_heartbeat"] is None

    desktop = status(
        {"session_id": "Values", "client": "desktop", "repo_scope": "C:/A"}
    )
    assert desktop["state"] == "active"
    assert desktop["is_active"] and desktop["is_online"] and desktop["focused"]
    assert desktop["client"] == "desktop"
    assert desktop["repo_scope"] == "C:/A"
    assert desktop["lease_seconds_remaining"] == 45.0

    combined = status(
        {
            "session_id": "values",
            "state": "idle",
            "focused": False,
            "repo_scope": "C:/B",
        }
    )
    assert combined["active_sessions_count"] == 2
    assert combined["state"] == "active" and combined["client"] == "desktop"
    assert combined["repo_scope"] == "C:/B"
    remaining = status(close, f"?token=&%74oken={token}", header=False)
    assert remaining["active_sessions_count"] == 1
    assert remaining["state"] == "idle" and remaining["is_online"]
    assert not remaining["is_active"] and not remaining["focused"]
    assert remaining["client"] == "browser" and remaining["repo_scope"] == "C:/B"

    background = status({"session_id": "values", "state": "background"})
    assert background["state"] == "background"
    assert background["repo_scope"] == "C:/B"
    offline = status(
        {"session_id": "values", "action": "closing", "repo_scope": "C:/C"}
    )
    assert offline["state"] == "offline" and not offline["is_online"]
    assert offline["lease_seconds_remaining"] == 0.0 and offline["repo_scope"] == "C:/B"

    for index in range(33):
        latest = status({"session_id": f"tab-{index}", "repo_scope": f"C:/tab-{index}"})
    assert latest["active_sessions_count"] == 32
    reopened = status({"session_id": "tab-0"})
    assert reopened["active_sessions_count"] == 32
    assert reopened["repo_scope"] is None
    last_close = status({"session_id": "tab-32", "action": "closing"})
    assert last_close["active_sessions_count"] == 31
