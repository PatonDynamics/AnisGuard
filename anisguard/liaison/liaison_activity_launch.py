"""Explicit UI-only launcher for the existing Liaison read-only viewer.

No service installation, provider calls or global defaults. A per-user desktop
socket lets a new backend find a surviving viewer for the same repository.
"""

from __future__ import annotations

import errno
import hashlib
import os
import selectors
import signal
import socket
import struct
import subprocess
import sys
import threading
from pathlib import Path

import liaison

_CHILDREN: dict[str, subprocess.Popen] = {}
_LOCK = threading.Lock()
_GUI_ENV = {
    "HOME",
    "DISPLAY",
    "XAUTHORITY",
    "DBUS_SESSION_BUS_ADDRESS",
    "XDG_RUNTIME_DIR",
    "XDG_SESSION_TYPE",
    "LANG",
    "LC_ALL",
    "LC_CTYPE",
}


def viewer_address(repo):
    scope = f"{os.getuid()}\0{os.environ['DISPLAY']}\0{repo}"
    return "\0anisguard-liaison-" + hashlib.sha256(scope.encode()).hexdigest()


def reserve_viewer_slot():
    """Keep the per-display viewer limit even after a backend restart."""
    slot = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    for number in range(4):
        try:
            slot.bind(viewer_address(f"slot-{number}"))
        except OSError as exc:
            if exc.errno == errno.EADDRINUSE:
                continue
            slot.close()
            raise
        return slot
    slot.close()
    raise liaison.LiaisonError("Close an existing floating view before opening another")


def owned_peer(connection):
    credentials = connection.getsockopt(
        socket.SOL_SOCKET, socket.SO_PEERCRED, struct.calcsize("3i")
    )
    return struct.unpack("3i", credentials)[1] == os.getuid()


def request_show(repo):
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as connection:
        connection.settimeout(0.75)
        try:
            connection.connect(viewer_address(repo))
        except ConnectionRefusedError:
            return False
        if not owned_peer(connection):
            raise liaison.LiaisonError("Floating view belongs to another user")
        connection.sendall(b"S")
        if connection.recv(1) != b"1":
            raise liaison.LiaisonError("Floating view did not acknowledge reopening")
    return True


def _stop(process):
    if process.poll() is None:
        try:
            os.killpg(process.pid, signal.SIGTERM)
        except ProcessLookupError:
            pass
        try:
            process.wait(timeout=1)
        except subprocess.TimeoutExpired:
            os.killpg(process.pid, signal.SIGKILL)
            process.wait(timeout=1)
    if process.stdout:
        process.stdout.close()


def close_owned_viewers():
    with _LOCK:
        for process in _CHILDREN.values():
            _stop(process)
        _CHILDREN.clear()


def _wait_for_viewer_start(repo, process):
    selector = selectors.DefaultSelector()
    try:
        selector.register(process.stdout, selectors.EVENT_READ)
        if not selector.select(timeout=3):
            raise liaison.LiaisonError("Floating view did not confirm startup")
        marker = os.read(process.stdout.fileno(), 128)
        if marker == b"LIAISON_VIEWER_LIMIT\n":
            raise liaison.LiaisonError(
                "Close an existing floating view before opening another"
            )
        if marker != b"LIAISON_VIEWER_READY\n":
            if request_show(repo):
                _stop(process)
                return False
            raise liaison.LiaisonError(
                "Floating view could not start; system Python needs "
                "PyQt5 and desktop access"
            )
    except (OSError, ValueError):
        _stop(process)
        raise
    finally:
        selector.close()
    return True


def show(repo_scope):
    """Called only by the token-protected local station UI operation."""
    if not sys.platform.startswith("linux"):
        raise liaison.LiaisonError("Floating activity view currently requires Linux")
    repo = str(liaison._repo(repo_scope))
    if not os.environ.get("DISPLAY"):
        raise liaison.LiaisonError("No local desktop display is available")
    with _LOCK:
        if request_show(repo):
            return {"repo_scope": repo, "viewer": "show-requested", "read_only": True}
        for scope in list(_CHILDREN):
            if _CHILDREN[scope].poll() is not None:
                _stop(_CHILDREN.pop(scope))
        if len(_CHILDREN) >= 4:
            raise liaison.LiaisonError(
                "Close an existing floating view before opening another"
            )
        script = Path(__file__).with_name("liaison_activity_viewer.py")
        environment = {
            key: value for key, value in os.environ.items() if key in _GUI_ENV
        }
        environment.update(PATH="/usr/bin:/bin", PYTHONDONTWRITEBYTECODE="1")
        process = subprocess.Popen(
            ["/usr/bin/python3", str(script), "--repo", repo],
            cwd=str(script.parent),
            env=environment,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            start_new_session=True,
            close_fds=True,
        )
        if not _wait_for_viewer_start(repo, process):
            return {"repo_scope": repo, "viewer": "show-requested", "read_only": True}
        process.stdout.close()
        _CHILDREN[repo] = process
        threading.Thread(target=process.wait, daemon=True).start()
        return {"repo_scope": repo, "viewer": "ready", "read_only": True}
