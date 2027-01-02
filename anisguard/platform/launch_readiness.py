"""Bounded build readiness and corroborated local desktop backend ownership."""

import argparse
import errno
import hashlib
import http.client
import json
import os
import re
import select
import signal
import socket
import stat
import sys
import tempfile
import time
import urllib.error
import urllib.request
import uuid
from pathlib import Path

if __package__ in (None, ""):
    _repo_root = str(Path(__file__).resolve().parents[2])
    if _repo_root not in sys.path:
        sys.path.insert(0, _repo_root)

# Maintained runtime inputs, rather than mutable preferences, logs or memories.
# Optional platform inputs are represented explicitly when missing.
RUNTIME_FILES = (
    "server.py",
    "desktop_diagnostics.py",
    "anisguard/platform/launch_readiness.py",
    "launcher.py",
    "Workspace-Shield-Pro.sh",
    "anisguard_contract.py",
    "agent_launch.py",
    "agent_launch_contract.json",
    "anisguard/platform/antigravity_hooks.py",
    "anisguard/core/backup_manager.py",
    "anisguard/platform/client_binding.py",
    "anisguard/platform/client_capability.py",
    "client_capability_contract.json",
    "anisguard/platform/client_context.py",
    "anisguard/core/compaction_pipeline.py",
    "context_controller_lab.py",
    "anisguard/platform/context_estimator.py",
    "context_flow.py",
    "conversation_insights.py",
    "anisguard/platform/deployment_transaction.py",
    "anisguard/core/global_context.py",
    "global_context_contract.json",
    "anisguard/platform/guided_journey.py",
    "anisguard/core/hela_graph.py",
    "liaison.py",
    "anisguard/liaison/liaison_activity_launch.py",
    "anisguard/liaison/liaison_station.py",
    "anisguard/platform/antigravity_cli.py",
    "anisguard/core/live_settings.py",
    "anisguard/platform/plugin_context.py",
    "plugin_context_contract.json",
    "anisguard/platform/preference_transaction.py",
    "anisguard/platform/programme_verification.py",
    "anisguard/core/repository_library.py",
    "anisguard/core/repository_library_controls.py",
    "anisguard/platform/repository_onboarding.py",
    "anisguard/platform/repository_records.py",
    "anisguard/platform/runtime_registration.py",
    "anisguard/platform/runtime_resolver.py",
    "anisguard/platform/scheduler_transaction.py",
    "anisguard/platform/settings_optimizer.py",
    "anisguard/platform/settings_state.py",
    "anisguard/core/source_graph.py",
    "anisguard/sourcelens/source_lens_http.py",
    "anisguard/sourcelens/source_lens_workbench.py",
    "anisguard/core/task_guidance.py",
    "anisguard/core/workflow_profiles.py",
    "workflow_contract.json",
    "working_set.py",
    "working_set_contract.json",
    "gem-core",
    "gem-core.exe",
    "Deploy-Shield.sh",
    "Deploy-Shield.ps1",
    "Remove-Shield.sh",
    "Remove-Shield.ps1",
    "Enable-AutoShield.sh",
    "Enable-AutoShield.ps1",
    "scripts/audit_codex_session_context.py",
    "scripts/live_settings.py",
    "scripts/deployment_transaction.ps1",
    "scripts/runtime_transaction.ps1",
    "scripts/scheduler_transaction.ps1",
    "scripts/settings_state.ps1",
)
MAX_BUILD_FILES = 512
MAX_BUILD_BYTES = 64 * 1024 * 1024


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *_args, **_kwargs):
        return None


def _runtime_fingerprint_names(root):
    names = set(RUNTIME_FILES)
    ui = root / "ui"
    if ui.is_symlink():
        raise ValueError("UI runtime directory is a symlink")
    if ui.exists():
        for folder, directories, files in os.walk(ui, followlinks=False):
            directories[:] = [d for d in directories if d != "__pycache__"]
            if any((Path(folder) / d).is_symlink() for d in directories):
                raise ValueError("UI runtime directory contains a symlink")
            for name in files:
                if name.endswith((".pyc", ".pyo", ".bak")):
                    continue
                names.add((Path(folder) / name).relative_to(root).as_posix())
                if len(names) > MAX_BUILD_FILES:
                    raise ValueError("Runtime build exceeds bounded file count")
    return names


def _fingerprint_runtime_member(root, name, result, remaining):
    from anisguard.paths import resolve_runtime_script

    path = resolve_runtime_script(root, name)
    parent = path.parent
    while parent != root:
        if parent.is_symlink():
            raise ValueError("Runtime input directory is a symlink")
        parent = parent.parent
    result.update(name.encode("utf-8") + b"\0")
    try:
        before = path.lstat()
    except FileNotFoundError:
        result.update(b"missing\0")
        return 0
    if not stat.S_ISREG(before.st_mode):
        raise ValueError("Runtime input is not a regular file")
    if before.st_size > remaining:
        raise ValueError("Runtime build exceeds bounded byte count")
    content = hashlib.sha256()
    with path.open("rb") as handle:
        while chunk := handle.read(128 * 1024):
            content.update(chunk)
        after = os.fstat(handle.fileno())
    live = path.lstat()
    expected = (before.st_ino, before.st_size, before.st_mtime_ns)
    if expected != (after.st_ino, after.st_size, after.st_mtime_ns) or expected != (
        live.st_ino,
        live.st_size,
        live.st_mtime_ns,
    ):
        raise ValueError("Runtime input changed during fingerprinting")
    result.update(content.digest())
    return before.st_size


def build_fingerprint(runtime_root):
    """Hash bounded maintained runtime and UI bytes; never inspect saved state."""
    root = Path(runtime_root).resolve()
    names = _runtime_fingerprint_names(root)
    result = hashlib.sha256(b"anisguard-runtime-build-v1\0")
    total = 0
    for name in sorted(names):
        total += _fingerprint_runtime_member(
            root, name, result, MAX_BUILD_BYTES - total
        )
    return result.hexdigest()


def _process_start(pid):
    # The command name may contain spaces or parentheses; fields follow final ')'.
    fields = (Path("/proc") / str(pid) / "stat").read_text().rsplit(")", 1)[1].split()
    if fields[0] == "Z":
        raise ValueError("Process is a zombie")
    return fields[19]


def backend_identity(runtime_root, backend="python"):
    identity = {
        "product": "anisguard",
        "schema_version": 1,
        "backend": backend,
        "runtime_root": os.path.realpath(runtime_root),
    }
    if backend == "python":
        identity["build_fingerprint"] = build_fingerprint(runtime_root)
        identity["presentation"] = (
            "headless"
            if "--headless" in sys.argv
            else ("browser" if "--browser" in sys.argv else "app")
        )
        if sys.platform.startswith("linux"):
            identity["process"] = {
                "pid": os.getpid(),
                "start_ticks": _process_start(os.getpid()),
            }
    return identity


def _loopback_listener_state(port, timeout):
    """Check both address families; only refusal establishes an absent port."""
    # Windows TCP loopback SYN retries can exceed 2-4 s before returning
    # WSAECONNREFUSED; give Windows sockets enough headroom to fail cleanly.
    connect_timeout = max(timeout, 5.0) if sys.platform == "win32" else timeout
    addresses = [(socket.AF_INET, "127.0.0.1")]
    if socket.has_ipv6:
        addresses.append((socket.AF_INET6, "::1"))
    for family, host in addresses:
        try:
            with socket.socket(family, socket.SOCK_STREAM) as connection:
                connection.settimeout(connect_timeout)
                connection.connect((host, port))
                return "occupied_ipv4" if family == socket.AF_INET else "unverified"
        except OSError as exc:
            optional_ipv6 = family == socket.AF_INET6 and exc.errno in (
                errno.EAFNOSUPPORT,
                errno.EADDRNOTAVAIL,
            )
            refused = isinstance(exc, ConnectionRefusedError) or (
                exc.errno == errno.ECONNREFUSED
            )
            if not refused and not optional_ipv6:
                return "unverified"
    return "absent"


def inspect_backend(port, runtime_root, timeout=1):
    """Read-only build check: ready, stale, absent, or unverified and identity."""
    try:
        state = _loopback_listener_state(port, timeout)
        if state != "occupied_ipv4":
            return state, None
        opener = urllib.request.build_opener(
            urllib.request.ProxyHandler({}), _NoRedirect()
        )
        with opener.open(
            f"http://127.0.0.1:{port}/api/identity", timeout=timeout
        ) as response:
            if response.status != 200:
                return "unverified", None
            deadline = time.monotonic() + timeout
            raw = b""
            while True:
                chunk = response.read1(4097 - len(raw))
                if not chunk:
                    break
                raw += chunk
                if len(raw) > 4096 or time.monotonic() >= deadline:
                    return "unverified", None
            identity = json.loads(raw.decode("utf-8"))
        if (
            not isinstance(identity, dict)
            or identity.get("product") != "anisguard"
            or type(identity.get("schema_version")) is not int
            or identity["schema_version"] != 1
            or identity.get("backend") not in ("python", "powershell")
            or identity.get("runtime_root") != os.path.realpath(runtime_root)
        ):
            return "unverified", None
        fingerprint = identity.get("build_fingerprint")
        if fingerprint is None:
            return "stale", identity
        if not isinstance(fingerprint, str) or not re.fullmatch(
            r"[0-9a-f]{64}", fingerprint
        ):
            return "unverified", None
        return (
            "ready" if fingerprint == build_fingerprint(runtime_root) else "stale"
        ), identity
    except (
        OSError,
        ValueError,
        RecursionError,
        http.client.HTTPException,
        urllib.error.URLError,
    ):
        return "unverified", None


def probe_backend(port, runtime_root, timeout=1):
    """Read-only collision/build screening. An HTTP claim alone is not ownership."""
    return inspect_backend(port, runtime_root, timeout)[0]


def _lock_pid(state_dir, name):
    folder = Path(state_dir)
    for parent in (folder, *folder.parents):
        if parent.is_symlink():
            raise ValueError("State lock directory uses a symlink")
    if folder.stat().st_uid != os.getuid():
        raise ValueError("State lock directory belongs to another user")
    path = folder / name
    try:
        info = path.lstat()
    except FileNotFoundError:
        return None
    if (
        not stat.S_ISREG(info.st_mode)
        or info.st_uid != os.getuid()
        or info.st_size > 32
    ):
        raise ValueError("State lock is not a bounded same-user regular file")
    descriptor = os.open(path, os.O_RDONLY | os.O_NOFOLLOW)
    with os.fdopen(descriptor, "r", encoding="utf-8") as handle:
        opened = os.fstat(handle.fileno())
        if (opened.st_ino, opened.st_uid, opened.st_mode, opened.st_size) != (
            info.st_ino,
            info.st_uid,
            info.st_mode,
            info.st_size,
        ):
            raise ValueError("State lock changed while being read")
        raw = handle.read(33).strip()
    if not raw.isdecimal() or int(raw) <= 0:
        raise ValueError("State lock has no valid PID")
    return int(raw)


def _runtime_process(
    pid,
    runtime_root,
    allowed_scripts=("server.py", "launcher.py"),
    *,
    expected_executable=None,
):
    proc = Path("/proc") / str(pid)
    if proc.stat().st_uid != os.getuid():
        raise ValueError("Backend process belongs to another user")
    if os.path.realpath(proc / "cwd") != os.path.realpath(runtime_root):
        raise ValueError("Backend process has a different working directory")
    if os.path.realpath(proc / "exe") != os.path.realpath(
        expected_executable or sys.executable
    ):
        raise ValueError("Backend process uses a different executable")
    argv = (proc / "cmdline").read_bytes().decode("utf-8").rstrip("\0").split("\0")
    if len(argv) < 2:
        raise ValueError("Backend process has no script argument")
    script_path = os.path.realpath(os.path.join(runtime_root, argv[1]))
    approved_paths = {
        os.path.join(os.path.realpath(runtime_root), s) for s in allowed_scripts
    }
    if script_path not in approved_paths:
        raise ValueError("Backend process does not run this exact server or launcher")
    return argv, _process_start(pid)


def _owns_listener(pid, port):
    inodes = set()
    for name in ("tcp", "tcp6"):
        for line in (Path("/proc/net") / name).read_text().splitlines()[1:]:
            fields = line.split()
            if int(fields[1].rsplit(":", 1)[1], 16) == port and fields[3] == "0A":
                inodes.add(fields[9])
    return any(
        os.readlink(fd) in {f"socket:[{inode}]" for inode in inodes}
        for fd in (Path("/proc") / str(pid) / "fd").iterdir()
    )


def window_state(runtime_root, state_dir):
    """Preserve any live owner whose window role cannot be established."""
    if not sys.platform.startswith("linux"):
        return "unverified"
    try:
        for name in ("window.lock", "server.lock"):
            pid = _lock_pid(state_dir, name)
            if pid is None or not (Path("/proc") / str(pid)).exists():
                continue
            argv, _start = _runtime_process(pid, runtime_root)
            flags = argv[2:]
            if flags == ["--headless"]:
                continue
            if flags in ([], ["--app"], ["--app", "--reuse-server"]):
                return "visible"
            if flags == ["--browser"] and name == "server.lock":
                continue
            return "unverified"
        return "absent"
    except (OSError, ValueError, UnicodeError):
        return "unverified"


def _restart_receipt(runtime_root, evidence, receipt_path=None):
    """Atomic pending/final restart evidence inside this exact runtime root."""
    directory = Path(runtime_root) / ".codex" / "recovery" / "desktop-restarts"
    parent = Path(runtime_root)
    for part in (".codex", "recovery", "desktop-restarts"):
        parent = parent / part
        if parent.exists() or parent.is_symlink():
            info = parent.lstat()
            if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.getuid():
                raise ValueError("Restart recovery directory is not owned and regular")
        else:
            parent.mkdir(mode=0o700)
    target = receipt_path or directory / (str(uuid.uuid4()) + ".json")
    with tempfile.NamedTemporaryFile(mode="w", dir=directory, delete=False) as handle:
        staged = Path(handle.name)
        try:
            json.dump(evidence, handle, sort_keys=True, indent=2)
            handle.write("\n")
            handle.flush()
            os.fsync(handle.fileno())
            os.replace(staged, target)
        finally:
            if staged.exists():
                staged.unlink()
    return target


def _stale_headless_owner(identity, runtime_root):
    """Accept only the app's exact Linux headless invocation and start time."""
    process = identity.get("process", {})
    if not isinstance(process, dict):
        return None
    pid = process.get("pid")
    if (
        identity.get("backend") != "python"
        or identity.get("presentation") != "headless"
        or type(pid) is not int
        or pid <= 0
    ):
        return None
    argv, start = _runtime_process(pid, runtime_root)
    if argv[2:] != ["--headless"] or process.get("start_ticks") != start:
        return None
    return pid, argv, start


def _headless_listener_matches(pid, port, runtime_root, state_dir):
    return (
        _lock_pid(state_dir, "server.lock") == pid
        and window_state(runtime_root, state_dir) == "absent"
        and _owns_listener(pid, port)
    )


def _wait_for_stale_backend_exit(
    pidfd, port, runtime_root, timeout, evidence, receipt_path
):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if (
            select.select([pidfd], [], [], 0)[0]
            and _loopback_listener_state(port, 0.1) == "absent"
        ):
            evidence["status"] = "terminated_port_absent"
            _restart_receipt(runtime_root, evidence, receipt_path)
            return "absent"
        time.sleep(0.05)
    evidence["status"] = "signal_sent_port_still_occupied"
    _restart_receipt(runtime_root, evidence, receipt_path)
    return "stale"


def _record_restart_failure(runtime_root, evidence, receipt_path, exc):
    if receipt_path is None:
        return
    evidence["status"] = "failed"
    evidence["error"] = str(exc)[:200]
    try:
        _restart_receipt(runtime_root, evidence, receipt_path)
    except (OSError, ValueError):
        pass  # Preserve the last successfully saved restart receipt.


def prepare_backend(port, runtime_root, state_dir, timeout=4):
    """Launch-only preparation; stop only a corroborated owned stale headless PID.

    A pidfd binds SIGTERM to the verified process despite PID reuse. No lock or
    settings are deleted, and an unknown, foreign or visible owner is preserved.
    """
    state, identity = inspect_backend(port, runtime_root)
    if state != "stale":
        return state
    if (
        not sys.platform.startswith("linux")
        or not hasattr(os, "pidfd_open")
        or not hasattr(signal, "pidfd_send_signal")
    ):
        return "stale"
    pidfd = None
    receipt_path = None
    evidence = None
    try:
        owner = _stale_headless_owner(identity, runtime_root)
        if owner is None:
            return "stale"
        pid, argv, start = owner
        if not _headless_listener_matches(pid, port, runtime_root, state_dir):
            return "stale"
        pidfd = os.pidfd_open(pid)
        # Recheck all mutable ownership evidence after binding the process handle.
        repeated, repeated_identity = inspect_backend(port, runtime_root)
        if (
            repeated != "stale"
            or repeated_identity != identity
            or _runtime_process(pid, runtime_root) != (argv, start)
            or not _headless_listener_matches(pid, port, runtime_root, state_dir)
        ):
            return "stale"
        evidence = {
            "operation": "restart_owned_stale_headless_backend",
            "status": "pending",
            "repo_scope": os.path.realpath(runtime_root),
            "pid": pid,
            "start_ticks": start,
            "argv": argv,
            "port": port,
            "loaded_fingerprint": identity.get("build_fingerprint"),
            "disk_fingerprint": build_fingerprint(runtime_root),
            "lock_sha256": hashlib.sha256(
                (Path(state_dir) / "server.lock").read_bytes()
            ).hexdigest(),
            "recovery": (
                "Saved preferences remain intact; relaunch this exact runtime "
                "to start a backend. The terminated process cannot be restored."
            ),
        }
        receipt_path = _restart_receipt(runtime_root, evidence)
        # Recovery writes must not create a gap where lock or owner drift is ignored.
        if _runtime_process(pid, runtime_root) != (
            argv,
            start,
        ) or not _headless_listener_matches(pid, port, runtime_root, state_dir):
            evidence["status"] = "cancelled_ownership_drift"
            _restart_receipt(runtime_root, evidence, receipt_path)
            return "stale"
        signal.pidfd_send_signal(pidfd, signal.SIGTERM)
        evidence["status"] = "signal_sent"
        _restart_receipt(runtime_root, evidence, receipt_path)
        return _wait_for_stale_backend_exit(
            pidfd, port, runtime_root, timeout, evidence, receipt_path
        )
    except (OSError, ValueError, UnicodeError) as exc:
        _record_restart_failure(runtime_root, evidence, receipt_path, exc)
        return "stale"
    finally:
        if pidfd is not None:
            os.close(pidfd)


def wait_for_backend(port, runtime_root, timeout=8, *, allow_startup_wait=False):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        state = probe_backend(
            port, runtime_root, timeout=min(1, max(0.01, deadline - time.monotonic()))
        )
        if state == "ready":
            return True
        if state == "stale" or (state == "unverified" and not allow_startup_wait):
            return False
        time.sleep(0.15)
    return False


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, required=True)
    parser.add_argument("--root", required=True)
    parser.add_argument("--state-dir")
    actions = parser.add_mutually_exclusive_group()
    actions.add_argument("--prepare", action="store_true")
    actions.add_argument("--window-state", action="store_true")
    args = parser.parse_args()
    if (args.prepare or args.window_state) and not args.state_dir:
        parser.error("Launch preparation requires an explicit state directory")
    if args.window_state:
        result = window_state(args.root, args.state_dir)
        raise SystemExit({"visible": 0, "absent": 3, "unverified": 4}[result])
    result = (
        prepare_backend(args.port, args.root, args.state_dir)
        if args.prepare
        else probe_backend(args.port, args.root)
    )
    raise SystemExit({"ready": 0, "absent": 3, "unverified": 4, "stale": 5}[result])
