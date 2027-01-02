#!/usr/bin/env python3
"""Reviewed scheduler snapshots, immutable run manifests and exact recovery.

OS state is not a file transaction. The transport is injectable for fault tests;
production calls use a fixed local command set. Locks coordinate cooperating
callers only. Cron has no compare-and-swap, and restoration cannot undo work
that an already executed scheduled job performed. No function starts itself.
"""

from __future__ import annotations

import argparse
import base64
import copy
import hashlib
import json
import os
import re
import shlex
import shutil
import signal
import stat
import subprocess
import sys
import tempfile
import threading
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

if __package__ in (None, ""):
    import sys as _sys
    from pathlib import Path as _Path

    _sys.path.insert(0, str(_Path(__file__).resolve().parents[2]))

import working_set
from anisguard.core import global_context, workflow_profiles
from anisguard.paths import REPO_ROOT as ROOT
from anisguard.platform import deployment_transaction as files

BASE = ".anisguard/scheduler-v1"
OWNER = "anisguard-scheduler-ownership-v1"
PLAN_OWNER = "anisguard-scheduler-v1"
RUN_OWNER = "anisguard-scheduler-run-v1"
RECEIPT_OWNER = "anisguard-scheduler-receipt-v1"
SNAPSHOT_OWNER = "anisguard-scheduler-snapshot-v1"
UNIT = "anisguard-autoshield"
TIMER = UNIT + ".timer"
SERVICE = UNIT + ".service"
MAX_BYTES = 256 * 1024
MAX_SOURCE_BYTES = 16 * 1024 * 1024
MAX_RECEIPTS = 256
MAX_PREVIEW_SECONDS = 600
MAX_JOB_SECONDS = 600
MAX_LOG_BYTES = 8 * 1024 * 1024
HEX32 = re.compile(r"^[a-f0-9]{32}$")
SHA = re.compile(r"^[a-f0-9]{64}$")
TAG = re.compile(r"#\s*anisguard-(?:autoshield|librarian)\b", re.I)
SOURCE_NAMES = (
    "anisguard/__init__.py",
    "anisguard/paths.py",
    "anisguard/platform/__init__.py",
    "anisguard/core/__init__.py",
    "anisguard/platform/scheduler_transaction.py",
    "anisguard/platform/deployment_transaction.py",
    "working_set.py",
    "Enable-AutoShield.sh",
    "Deploy-Shield.sh",
    "anisguard/core/workflow_profiles.py",
    "anisguard/core/global_context.py",
    "agent_launch.py",
    "anisguard/core/storage_layout.py",
    "scripts/librarian.py",
    "gem-core",
)
BOOL_KEYS = (
    "cb-aiexclude",
    "cb-copilotignore",
    "cb-claudemd",
    "cb-repomemory",
    "cb-globalmemory",
    "cb-globalhook",
    "cb-reasoning",
    "cb-autosweep",
)


class SchedulerError(ValueError):
    """Unsafe, unknown, expired, drifted or incomplete scheduler operation."""

    def __init__(self, message, *, receipt_dir=None, state="refused"):
        super().__init__(message)
        self.receipt_dir = receipt_dir
        self.state = state
        self.outcome = {
            "success": False,
            "state": state,
            "receipt_dir": receipt_dir,
            "scheduler_applied": False,
            "recovery_required": receipt_dir is not None,
        }


class SchedulerDrift(SchedulerError):
    """An observed external change cannot be treated as owned recovery state."""


def _encoded(value: Any) -> bytes:
    try:
        data = (
            json.dumps(
                value,
                sort_keys=True,
                separators=(",", ":"),
                ensure_ascii=False,
                allow_nan=False,
            )
            + "\n"
        ).encode("utf-8")
    except (ValueError, TypeError, RecursionError) as exc:
        raise SchedulerError("Invalid structured scheduler JSON") from exc
    if len(data) > MAX_BYTES:
        raise SchedulerError("Scheduler payload exceeds its byte bound")
    return data


def _hash(data: bytes | None) -> str | None:
    return hashlib.sha256(data).hexdigest() if data is not None else None


def _digest(value: Any) -> str:
    return str(_hash(_encoded(value)))


def _parse(raw: bytes) -> Any:
    if len(raw) > MAX_BYTES:
        raise SchedulerError("Scheduler JSON exceeds its byte bound")

    def unique(pairs):
        result = {}
        for key, value in pairs:
            if key in result:
                raise SchedulerError("Duplicate scheduler JSON field")
            result[key] = value
        return result

    def constant(value):
        raise SchedulerError("Nonfinite scheduler JSON refused")

    try:
        return json.loads(
            raw.decode("utf-8"), object_pairs_hook=unique, parse_constant=constant
        )
    except (ValueError, UnicodeError, RecursionError) as exc:
        raise SchedulerError("Invalid scheduler JSON") from exc


def _owned(value: dict, owner: str) -> bytes:
    body = dict(value)
    if body.pop("generated_by", None) != owner:
        raise SchedulerError("Generated ownership marker missing")
    return ('{"generated_by":"' + owner + '",\n').encode() + _encoded(body)[1:]


def _now(value=None):
    value = value or datetime.now(timezone.utc)
    if not isinstance(value, datetime) or value.tzinfo is None:
        raise SchedulerError("Timezone-aware time required")
    return value.astimezone(timezone.utc)


def _stamp(value):
    return value.isoformat().replace("+00:00", "Z")


def _time(value):
    try:
        return _now(datetime.fromisoformat(value.replace("Z", "+00:00")))
    except (ValueError, AttributeError, TypeError) as exc:
        raise SchedulerError("Invalid scheduler timestamp") from exc


def _path(value, *, directory=False):
    if (
        not isinstance(value, (str, os.PathLike))
        or not str(value)
        or len(str(value)) > 4096
    ):
        raise SchedulerError("Bounded absolute path required")
    if any(ord(c) < 32 for c in str(value)) or not Path(value).is_absolute():
        raise SchedulerError("Absolute path without control characters required")
    try:
        p = files.safe(value)
        if directory and not p.is_dir():
            raise SchedulerError("Existing directory required")
        return p
    except (OSError, ValueError) as exc:
        raise SchedulerError("Unsafe or unavailable scheduler path") from exc


def _read(path, maximum=MAX_BYTES):
    path = _path(path)
    try:
        fd = os.open(
            path,
            os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0),
        )
    except OSError as exc:
        raise SchedulerError("Scheduler file unavailable") from exc
    try:
        before = os.fstat(fd)
        if not stat.S_ISREG(before.st_mode) or before.st_size > maximum:
            raise SchedulerError("Scheduler file is not regular or exceeds its bound")
        with os.fdopen(fd, "rb", closefd=False) as stream:
            data = stream.read(maximum + 1)
        after = os.fstat(fd)
        live = path.stat(follow_symlinks=False)

        def signature(s):
            return (s.st_dev, s.st_ino, s.st_size, s.st_mtime_ns, s.st_ctime_ns)

        if (
            len(data) > maximum
            or signature(before) != signature(after)
            or signature(after) != signature(live)
        ):
            raise SchedulerError("Live scheduler file drift refused")
        return data
    finally:
        os.close(fd)


def _file(path):
    path = _path(path)
    if not path.exists():
        return {"sha256": None, "mode": None, "base64": None}
    raw = _read(path)
    return {
        "sha256": _hash(raw),
        "mode": stat.S_IMODE(path.stat().st_mode),
        "base64": base64.b64encode(raw).decode("ascii"),
    }


def _payload(state):
    if not isinstance(state, dict) or set(state) != {"sha256", "mode", "base64"}:
        raise SchedulerError("Invalid private file snapshot")
    if state["sha256"] is None:
        if state["mode"] is not None or state["base64"] is not None:
            raise SchedulerError("Inconsistent absent file snapshot")
        return None
    if not isinstance(state["sha256"], str) or not SHA.fullmatch(state["sha256"]):
        raise SchedulerError("Invalid snapshot hash")
    if type(state["mode"]) is not int or not 0 <= state["mode"] <= 0o777:
        raise SchedulerError("Invalid snapshot mode")
    try:
        raw = base64.b64decode(state["base64"], validate=True)
    except (ValueError, TypeError) as exc:
        raise SchedulerError("Invalid snapshot bytes") from exc
    if len(raw) > MAX_BYTES or _hash(raw) != state["sha256"]:
        raise SchedulerError("Snapshot payload hash drift")
    return raw


def _create(path, data):
    path = _path(path)
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    _path(path)
    fd, name = tempfile.mkstemp(prefix=".scheduler-stage-", dir=path.parent)
    try:
        with os.fdopen(fd, "wb") as stream:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        _path(path)
        os.link(name, path)
    except FileExistsError as exc:
        raise SchedulerError("Unknown owned-target collision preserved") from exc
    finally:
        Path(name).unlink(missing_ok=True)


def _write(path, data, mode=0o600):
    _path(path)
    files.atomic(path, data, mode)
    _path(path)


def _base(home):
    return _path(home / BASE)


def _load_owned(path, owner):
    raw = _read(path)
    if not raw.startswith(('{"generated_by":"' + owner + '",\n').encode()):
        raise SchedulerError("Unknown generated-state collision preserved")
    value = _parse(raw)
    if (
        not isinstance(value, dict)
        or value.get("schema_version") != 1
        or value.get("generated_by") != owner
    ):
        raise SchedulerError("Unknown generated-state schema preserved")
    return value


def _is_windows():
    return os.name == "nt"


def _windows_host():
    system = os.environ.get("SystemRoot")
    if not system:
        raise SchedulerError("Windows PowerShell host unavailable")
    host = _path(Path(system) / "System32/WindowsPowerShell/v1.0/powershell.exe")
    if not host.is_file():
        raise SchedulerError("Windows PowerShell host unavailable")
    return str(host)


def _windows(action, payload, transport=None):
    # The adapter and host are fixed. Private plans travel on structured UTF-8
    # stdin; no temporary ACL-bearing snapshot file or user text in shell code.
    script = _path(ROOT / "scripts/scheduler_transaction.ps1")
    if not script.is_file():
        raise SchedulerError("Windows scheduler adapter unavailable")
    argv = [
        _windows_host(),
        "-NoProfile",
        "-NonInteractive",
        "-ExecutionPolicy",
        "Bypass",
        "-File",
        str(script),
        "-JsonStdin",
    ]
    request = {"action": action, **payload}
    for key in tuple(request):
        if request[key] is None:
            request.pop(key)
    result = _call(
        transport or LinuxTransport(), argv, _encoded(request).decode("utf-8")
    )
    value = _parse(result.stdout.encode("utf-8"))
    if not isinstance(value, dict) or type(value.get("success")) is not bool:
        raise SchedulerError("Invalid Windows scheduler response")
    if not value["success"]:
        raise _windows_failure(value, payload)
    if result.returncode:
        raise SchedulerError("Windows scheduler process failed despite success packet")
    return value


def _windows_failure(value, payload):
    error = value.get("error", "scheduler_refused")
    if not isinstance(error, str) or not re.fullmatch("[a-z_]{1,96}", error):
        error = "scheduler_refused"
    state = value.get("state", "refused")
    if state not in ("refused", "failed", "pending", "reverse_failed"):
        state = "refused"
    directory = value.get("receipt_dir")
    if directory is not None:
        plan = payload.get("plan", {})
        home = payload.get("user_root") or plan.get("user_root")
        directory = _path(directory)
        if (
            home is None
            or directory.parent != _base(_path(home)) / "receipts"
            or not HEX32.fullmatch(directory.name)
        ):
            raise SchedulerError("Foreign Windows scheduler recovery scope refused")
        directory = str(directory)
    failure = SchedulerError(
        "Windows scheduler refused: " + error, receipt_dir=directory, state=state
    )
    failure.outcome["real_os_acceptance"] = False
    for key in ("recovery_requires_inspection", "real_os_acceptance"):
        if key in value:
            if type(value[key]) is not bool:
                failure.outcome["recovery_requires_inspection"] = True
                invalid = SchedulerError(
                    "Invalid Windows failure metadata",
                    receipt_dir=directory,
                    state=state,
                )
                invalid.outcome.update(
                    recovery_requires_inspection=True, real_os_acceptance=False
                )
                raise invalid
            failure.outcome[key] = value[key]
    return failure


def _identity():
    if os.name != "posix":
        raise SchedulerError("Linux adapter unavailable on this platform")
    return {"uid_or_sid": str(os.getuid())}


def source_identity(runtime):
    from anisguard.paths import resolve_runtime_script

    runtime = _path(runtime, directory=True)
    names = set(SOURCE_NAMES)
    names.update(
        p.relative_to(runtime).as_posix() for p in runtime.glob("*_contract.json")
    )
    required = {
        "anisguard/platform/scheduler_transaction.py",
        "Deploy-Shield.sh",
        "workflow_contract.json",
        "global_context_contract.json",
    }
    if any(not resolve_runtime_script(runtime, name).is_file() for name in required):
        raise SchedulerError("Required scheduler source is unavailable")
    result = {}
    total = 0
    for name in sorted(names):
        path = _path(resolve_runtime_script(runtime, name))
        if path.exists():
            raw = _read(path, MAX_SOURCE_BYTES)
            total += len(raw)
            if total > 64 * 1024 * 1024:
                raise SchedulerError("Scheduler source fingerprint exceeds its bound")
            result[name] = _hash(raw)
    return result


def consumed_config(config, runtime):
    if not isinstance(config, dict) or len(_encoded(config)) > 16384:
        raise SchedulerError("Saved choices must be a bounded object")
    for key in BOOL_KEYS:
        if key in config and type(config[key]) is not bool:
            raise SchedulerError("Consumed feature switch must be boolean")
    if "workflow" in config and not isinstance(config["workflow"], dict):
        raise SchedulerError("Workflow preference must be an object")
    try:
        contract = workflow_profiles.load_workflow_contract(str(runtime))
        evidence = workflow_profiles.saved_evidence_preference(config, contract)
        workflow, _ = workflow_profiles.resolve_config(config, contract)
        global_contract = global_context.load_global_context_contract(runtime)
        global_pref, _ = global_context.saved_preference(config, global_contract)
    except (ValueError, KeyError, TypeError) as exc:
        raise SchedulerError("Invalid consumed workflow or context preference") from exc
    legacy = config.get("cb-globalhook", True)
    result = {key: config.get(key, True) for key in BOOL_KEYS[:3]}
    result.update(
        {
            "cb-repomemory": config.get("cb-repomemory", legacy),
            "cb-globalmemory": config.get("cb-globalmemory", legacy),
            "slider-context": evidence["percent"],
            "workflow": workflow_profiles.storage_value(workflow),
            "global_context": global_context.storage_value(global_pref),
        }
    )
    if "evidence-selection-mode" in config:
        result["evidence-selection-mode"] = evidence["mode"]
    if "continuity-packet-bytes" in config:
        result["continuity-packet-bytes"] = evidence["continuity_packet_max_bytes"]
    return result


def _bounded_process(argv, input=None, *, log_fd=None, timeout=15):
    """Finite argv transport with capped pipes and no locale-dependent protocol."""
    request = (
        None
        if input is None
        else input
        if isinstance(input, bytes)
        else input.encode("utf-8")
    )
    if request is not None and len(request) > MAX_BYTES:
        raise SchedulerError("Scheduler process input exceeds its bound")
    try:
        process = subprocess.Popen(
            argv,
            stdin=subprocess.PIPE if request is not None else subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT if log_fd is not None else subprocess.PIPE,
            shell=False,
            start_new_session=os.name == "posix",
            env={**os.environ, "LC_ALL": "C"},
        )
    except OSError as exc:
        raise SchedulerError("Scheduler process unavailable") from exc

    pipes = _ProcessPipes(process, request, log_fd)
    pipes.start()
    try:
        code = process.wait(timeout=timeout)
        return pipes.finish(argv, code)
    except subprocess.TimeoutExpired as exc:
        _stop_process(process)
        try:
            process.wait(timeout=5)
        except subprocess.TimeoutExpired:
            raise SchedulerError(
                "Scheduler process cleanup incomplete after timeout"
            ) from exc
        raise SchedulerError("Scheduler process timeout; inspect diagnostics") from exc
    finally:
        if process.poll() is None:
            _stop_process(process)


def _stop_process(process):
    if os.name == "posix":
        try:
            os.killpg(process.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
    else:
        try:
            process.kill()
        except OSError:
            pass


class _ProcessPipes:
    """Drain child input/output concurrently with one shared output budget."""

    def __init__(self, process, request, log_fd):
        self.process = process
        self.request = request
        self.log_fd = log_fd
        self.buffers = {"stdout": bytearray(), "stderr": bytearray()}
        self.errors = []
        self.lock = threading.Lock()
        self.count = 0
        self.threads = []

    def read(self, stream, name):
        try:
            while True:
                data = os.read(stream.fileno(), 4096)
                if not data:
                    break
                with self.lock:
                    if self.count + len(data) > MAX_BYTES:
                        self.errors.append("output_bound")
                        _stop_process(self.process)
                        break
                    self.count += len(data)
                    if self.log_fd is None:
                        self.buffers[name].extend(data)
                    else:
                        _append_log(self.log_fd, data)
        except (OSError, SchedulerError):
            self.errors.append("pipe_failed")
            _stop_process(self.process)
        finally:
            stream.close()

    def write(self):
        try:
            self.process.stdin.write(self.request)
            self.process.stdin.flush()
        except OSError:
            self.errors.append("stdin_failed")
            _stop_process(self.process)
        finally:
            self.process.stdin.close()

    def start(self):
        for name in ("stdout", "stderr"):
            stream = getattr(self.process, name)
            if stream is not None:
                thread = threading.Thread(
                    target=self.read, args=(stream, name), daemon=True
                )
                thread.start()
                self.threads.append(thread)
        if self.request is not None:
            thread = threading.Thread(target=self.write, daemon=True)
            thread.start()
            self.threads.append(thread)

    def finish(self, argv, code):
        deadline = time.monotonic() + 2
        for thread in self.threads:
            thread.join(max(0, deadline - time.monotonic()))
        if any(thread.is_alive() for thread in self.threads):
            self.errors.append("pipe_not_closed")
            _stop_process(self.process)
        if self.errors:
            raise SchedulerError(
                "Scheduler process transport refused: " + self.errors[0]
            )
        try:
            stdout = bytes(self.buffers["stdout"]).decode("utf-8")
            stderr = bytes(self.buffers["stderr"]).decode("utf-8")
        except UnicodeError as exc:
            raise SchedulerError("Scheduler process output is not UTF-8") from exc
        return subprocess.CompletedProcess(argv, code, stdout, stderr)


class LinuxTransport:
    """Fixed local execution; constructing a transport performs no OS command."""

    def available(self, command):
        return shutil.which(command) is not None

    def run(self, argv, input=None):
        return _bounded_process(argv, input)

    def run_job(self, argv, log_fd):
        return _bounded_process(argv, log_fd=log_fd, timeout=MAX_JOB_SECONDS)


def _append_log(fd, data):
    info = os.fstat(fd)
    if (
        not stat.S_ISREG(info.st_mode)
        or info.st_nlink != 1
        or info.st_size + len(data) > MAX_LOG_BYTES
    ):
        raise SchedulerError(
            "Existing diagnostic log is unsafe or reached its bound; preserved"
        )
    remaining = memoryview(data)
    while remaining:
        written = os.write(fd, remaining)
        if written <= 0:
            raise SchedulerError("Diagnostic append incomplete")
        remaining = remaining[written:]


def _run_logged(transport, argv, home, job_id):
    # These pre-existing product log locations are derived, never caller-selected.
    path = _path(
        home
        / ".anisguard"
        / ("autoshield.log" if job_id == "autosweep" else "librarian.log")
    )
    flags = (
        os.O_WRONLY
        | os.O_APPEND
        | os.O_CREAT
        | getattr(os, "O_NOFOLLOW", 0)
        | getattr(os, "O_NONBLOCK", 0)
    )
    try:
        fd = os.open(path, flags, 0o600)
    except OSError as exc:
        raise SchedulerError("Diagnostic log unavailable; preserved") from exc
    try:
        _append_log(
            fd,
            ("\n[AnisGuard reviewed " + job_id + " " + _stamp(_now()) + "]\n").encode(),
        )
        if hasattr(transport, "run_job"):
            result = transport.run_job(argv, fd)
        else:
            result = _call(transport, argv)
            _append_log(fd, (result.stdout + result.stderr).encode("utf-8"))
        _append_log(fd, ("[exit " + str(result.returncode) + "]\n").encode())
        os.fsync(fd)
        if result.returncode:
            raise SchedulerError("Reviewed scheduled job failed; inspect " + path.name)
        if path.stat(follow_symlinks=False).st_ino != os.fstat(fd).st_ino:
            raise SchedulerError("Diagnostic log changed during append")
        return str(path)
    finally:
        os.close(fd)


def _call(transport, argv, input=None):
    result = transport.run(list(argv), input=input)
    if (
        not isinstance(result.returncode, int)
        or not isinstance(result.stdout, str)
        or not isinstance(result.stderr, str)
    ):
        raise SchedulerError("Invalid scheduler transport result")
    if len((result.stdout + result.stderr).encode("utf-8")) > MAX_BYTES:
        raise SchedulerError("Scheduler transport output exceeds its bound")
    return result


def _checked(transport, argv, input=None):
    result = _call(transport, argv, input)
    if result.returncode:
        raise SchedulerError("Scheduler command failed; inspect step receipt")
    return result


def _mechanism(transport, requested):
    if requested not in ("auto", "systemd", "cron"):
        raise SchedulerError("Unsupported Linux scheduler mechanism")
    if requested == "auto":
        if (
            transport.available("systemctl")
            and _call(transport, ["systemctl", "--user", "show-environment"]).returncode
            == 0
        ):
            return "systemd"
        if transport.available("crontab"):
            return "cron"
        raise SchedulerError("No inspectable user scheduler is available")
    if not transport.available("systemctl" if requested == "systemd" else "crontab"):
        raise SchedulerError("Requested scheduler mechanism is unavailable")
    return requested


def _systemd(transport, home):
    if not transport.available("systemctl"):
        return {
            "load_state": "not-found",
            "fragment_path": "",
            "drop_in_paths": "",
            "unit_file_state": "not-found",
            "active_state": "inactive",
            "service_active": "inactive",
            "service_load_state": "not-found",
            "service_fragment_path": "",
            "service_drop_in_paths": "",
            "service_unit_file_state": "not-found",
        }

    def show(unit, properties):
        result = _call(
            transport,
            ["systemctl", "--user", "show", unit, "--property=" + ",".join(properties)],
        )
        values = dict(
            line.split("=", 1) for line in result.stdout.splitlines() if "=" in line
        )
        if result.returncode and values.get("LoadState") != "not-found":
            raise SchedulerError("Cannot inspect systemd state")
        if any(key not in values for key in properties):
            raise SchedulerError("Incomplete systemd state inspection")
        if (
            values.get("UnitFileState") == ""
            and values.get("LoadState") == "not-found"
            and values.get("ActiveState") == "inactive"
            and not values.get("FragmentPath")
            and not values.get("DropInPaths")
        ):
            values["UnitFileState"] = "not-found"
        return values

    values = show(
        TIMER,
        ["LoadState", "FragmentPath", "DropInPaths", "UnitFileState", "ActiveState"],
    )
    service = show(
        SERVICE,
        ["LoadState", "FragmentPath", "DropInPaths", "UnitFileState", "ActiveState"],
    )
    result = {
        "load_state": values["LoadState"],
        "fragment_path": values["FragmentPath"],
        "drop_in_paths": values["DropInPaths"],
        "unit_file_state": values["UnitFileState"],
        "active_state": values["ActiveState"],
        "service_active": service["ActiveState"],
        "service_load_state": service["LoadState"],
        "service_fragment_path": service["FragmentPath"],
        "service_drop_in_paths": service["DropInPaths"],
        "service_unit_file_state": service["UnitFileState"],
    }
    expected = str(home / ".config/systemd/user" / TIMER)
    if (
        result["load_state"] not in ("loaded", "not-found")
        or result["drop_in_paths"]
        or result["unit_file_state"] not in ("enabled", "disabled", "not-found")
        or result["active_state"] not in ("active", "inactive")
        or result["service_active"] != "inactive"
        or result["fragment_path"] not in ("", expected)
        or result["service_load_state"] not in ("loaded", "not-found")
        or result["service_drop_in_paths"]
        or result["service_unit_file_state"] not in ("static", "disabled", "not-found")
        or result["service_fragment_path"]
        not in ("", str(home / ".config/systemd/user" / SERVICE))
    ):
        raise SchedulerError(
            "Running, foreign, masked or unsupported systemd state preserved"
        )
    return result


def _links(home):
    directory = _path(home / ".config/systemd/user")
    result = {}
    if directory.exists():
        for pattern in (
            "*.wants/" + TIMER,
            "*.requires/" + TIMER,
            "*.wants/" + SERVICE,
            "*.requires/" + SERVICE,
        ):
            for p in directory.glob(pattern):
                if len(result) >= 16:
                    raise SchedulerError("Systemd link bound exceeded")
                _path(p.parent)
                if not p.is_symlink():
                    raise SchedulerError("Unknown systemd enablement object preserved")
                target = os.readlink(p)
                if p != directory / "timers.target.wants" / TIMER or target not in (
                    "../" + TIMER,
                    str(directory / TIMER),
                ):
                    raise SchedulerError("Custom systemd enablement links preserved")
                result[str(p)] = target
    return result


def _restore_links(home, wanted):
    existing = _links(home)
    for name in sorted(set(existing) | set(wanted)):
        p = Path(name)
        _path(p.parent)
        if existing.get(name) == wanted.get(name):
            continue
        if _links(home) != existing:
            raise SchedulerDrift("Enablement links changed before restoration")
        if name not in wanted:
            p.unlink()
            existing.pop(name)
            continue
        p.parent.mkdir(parents=True, exist_ok=True)
        temporary = p.parent / (".scheduler-link-" + os.urandom(8).hex())
        try:
            os.symlink(wanted[name], temporary)
            if _links(home) != existing:
                raise SchedulerDrift("Enablement links changed before restoration")
            os.replace(temporary, p)
        finally:
            temporary.unlink(missing_ok=True)
        existing[name] = wanted[name]


def _snapshot(home, transport):
    base = _base(home)
    ownership = _file(base / "ownership.json")
    if ownership["sha256"] is not None:
        owner = _load_owned(base / "ownership.json", OWNER)
        _validate_owner(owner, home)
    unitdir = _path(home / ".config/systemd/user")
    units = {name: _file(unitdir / name) for name in (SERVICE, TIMER)}
    if transport.available("crontab"):
        result = _call(transport, ["crontab", "-l"])
        if result.returncode == 0:
            cron = {"exists": True, "text": result.stdout}
        elif result.returncode == 1 and result.stderr.startswith("no crontab for "):
            cron = {"exists": False, "text": ""}
        else:
            raise SchedulerError("Cannot read existing cron table; state preserved")
    else:
        cron = {"exists": False, "text": None}
    state = {
        "generated_by": SNAPSHOT_OWNER,
        "schema_version": 1,
        "user_root": str(home),
        "user_identity": _identity(),
        "units": units,
        "links": _links(home),
        "systemd": _systemd(transport, home),
        "cron": cron,
        "ownership": ownership,
    }
    _encoded(state)
    return state


def _validate_owner(owner, home):
    expected = {
        "generated_by",
        "schema_version",
        "user_root",
        "user_identity",
        "run_id",
        "manifest_hash",
        "workflow_hash",
        "platform",
        "mechanism",
        "root",
        "runtime",
        "enabled",
        "cron_lines",
        "unit_hashes",
        "payload_hash",
    }
    if (
        not isinstance(owner, dict)
        or set(owner) != expected
        or owner["user_root"] != str(home)
        or owner["user_identity"] != _identity()
        or owner["platform"] != "linux"
        or type(owner["enabled"]) is not bool
        or owner["mechanism"] not in ("systemd", "cron")
        or not isinstance(owner["run_id"], str)
        or not HEX32.fullmatch(owner["run_id"])
        or owner["payload_hash"]
        != _digest({k: v for k, v in owner.items() if k != "payload_hash"})
    ):
        raise SchedulerError("Unknown scheduler ownership schema or scope preserved")
    if (
        not isinstance(owner["cron_lines"], list)
        or len(owner["cron_lines"]) > 2
        or not all(isinstance(x, str) and "\n" not in x for x in owner["cron_lines"])
    ):
        raise SchedulerError("Invalid owned cron records")
    if not isinstance(owner["unit_hashes"], dict) or set(owner["unit_hashes"]) != {
        SERVICE,
        TIMER,
    }:
        raise SchedulerError("Invalid owned unit fingerprint")
    for key in ("manifest_hash", "workflow_hash"):
        if not isinstance(owner[key], str) or not SHA.fullmatch(owner[key]):
            raise SchedulerError("Invalid ownership artifact fingerprint")
    if any(
        v is not None and (not isinstance(v, str) or not SHA.fullmatch(v))
        for v in owner["unit_hashes"].values()
    ):
        raise SchedulerError("Invalid owned unit hash")
    _path(owner["root"], directory=True)
    _path(owner["runtime"], directory=True)


def _ownership_check(state, home):
    for target in [*state["units"].values(), state["ownership"]]:
        if target["sha256"] is not None and not target["mode"] & 0o222:
            raise SchedulerError("Read-only owned scheduler target preserved")
    raw = _payload(state["ownership"])
    owner = _parse(raw) if raw is not None else None
    known = [] if owner is None else owner["cron_lines"]
    text = state["cron"]["text"] or ""
    tagged = [line for line in text.splitlines() if TAG.search(line)]
    if tagged != known or any(text.splitlines().count(line) != 1 for line in known):
        raise SchedulerError("Unknown or drifted cron tag collision preserved")
    for name, unit in state["units"].items():
        expected = None if owner is None else owner["unit_hashes"][name]
        if unit["sha256"] != expected:
            raise SchedulerError("Unknown or drifted named unit collision preserved")
    if owner is None and (
        state["links"]
        or state["systemd"]["load_state"] != "not-found"
        or state["systemd"]["service_load_state"] != "not-found"
    ):
        raise SchedulerError("Unknown registered scheduler collision preserved")
    if owner is not None:
        expected_enabled = owner["enabled"] and owner["mechanism"] == "systemd"
        actual = state["systemd"]["unit_file_state"] == "enabled"
        if expected_enabled != actual:
            raise SchedulerError("Owned scheduler enablement drifted")
    return owner


def _runner_argv(manifest_path, manifest, job):
    return [
        manifest["python_executable"],
        str(Path(manifest["runtime"]) / "anisguard/platform/scheduler_transaction.py"),
        "run",
        "--manifest",
        str(manifest_path),
        "--job",
        job,
    ]


def _unit_argument(value):
    if any(ord(c) < 32 for c in value):
        raise SchedulerError("Unsafe systemd argument")
    return (
        '"'
        + value.replace("\\", "\\\\")
        .replace('"', '\\"')
        .replace("$", "$$")
        .replace("%", "%%")
        + '"'
    )


def _cron_command(argv):
    # Cron consumes escaped percent before /bin/sh parses the command, even
    # inside single quotes. Backslashes adjacent to percent need shell-safe
    # quote separation so cron never sees a second preceding backslash.
    parts = []
    for value in argv:
        if any(ord(c) < 32 for c in value):
            raise SchedulerError("Control character in cron argument refused")
        pieces = value.split("%")
        parts.append("\\%".join(shlex.quote(piece) for piece in pieces))
    return " ".join(parts)


def _definition(manifest, home, mechanism, enable, before):
    run_dir = _base(home) / "runs" / manifest["run_id"]
    manifest_path = run_dir / "manifest.json"
    units = {SERVICE: None, TIMER: None}
    lines = []
    if enable:
        sweep = _runner_argv(manifest_path, manifest, "autosweep")
        if mechanism == "systemd":
            units[SERVICE] = (
                "[Unit]\nDescription=AnisGuard reviewed only-new sweep\n"
                "[Service]\nType=oneshot\nExecStart="
                + " ".join(_unit_argument(x) for x in sweep)
                + "\n"
            ).encode()
            units[TIMER] = (
                b"[Unit]\nDescription=AnisGuard reviewed hourly sweep\n"
                b"[Timer]\nOnCalendar=hourly\nPersistent=true\n"
                b"[Install]\nWantedBy=timers.target\n"
            )
        else:
            lines.append(
                "0 * * * * "
                + _cron_command(sweep)
                + " # anisguard-autoshield "
                + manifest["run_id"]
            )
        if any(j["job_id"] == "librarian" for j in manifest["jobs"]):
            lines.append(
                "0 * * * * "
                + _cron_command(_runner_argv(manifest_path, manifest, "librarian"))
                + " # anisguard-librarian "
                + manifest["run_id"]
            )
    old_owner = (
        _parse(_payload(before["ownership"]))
        if before["ownership"]["sha256"] is not None
        else None
    )
    old_lines = [] if old_owner is None else old_owner["cron_lines"]
    prior = before["cron"]["text"]
    table = prior
    if prior is not None:
        # Preserve unrelated blank lines and environment settings byte for byte.
        table = "".join(
            line
            for line in prior.splitlines(keepends=True)
            if line.rstrip("\r\n") not in old_lines
        )
        if lines:
            if table and not table.endswith("\n"):
                raise SchedulerError(
                    "Existing cron table lacks final newline; preserved"
                )
            table += "".join(line + "\n" for line in lines)
    elif lines:
        raise SchedulerError("Requested cron job is unavailable")
    owner = {
        "generated_by": OWNER,
        "schema_version": 1,
        "user_root": str(home),
        "user_identity": _identity(),
        "run_id": manifest["run_id"],
        "manifest_hash": _hash(_owned(manifest, RUN_OWNER)),
        "workflow_hash": _hash(_encoded(manifest["config"])),
        "platform": "linux",
        "mechanism": mechanism,
        "root": manifest["root"],
        "runtime": manifest["runtime"],
        "enabled": enable,
        "cron_lines": lines,
        "unit_hashes": {name: _hash(raw) for name, raw in units.items()},
    }
    owner["payload_hash"] = _digest(owner)
    return {
        "units": {
            name: None if raw is None else base64.b64encode(raw).decode()
            for name, raw in units.items()
        },
        "cron": {"exists": before["cron"]["exists"] or bool(lines), "text": table},
        "ownership": owner,
    }


def _disabled_definition(before):
    owner = (
        _parse(_payload(before["ownership"]))
        if before["ownership"]["sha256"] is not None
        else None
    )
    known = [] if owner is None else owner["cron_lines"]
    prior = before["cron"]["text"]
    table = (
        None
        if prior is None
        else "".join(
            line
            for line in prior.splitlines(keepends=True)
            if line.rstrip("\r\n") not in known
        )
    )
    if owner is not None:
        owner = copy.deepcopy(owner)
        owner["enabled"] = False
        owner["cron_lines"] = []
        owner["unit_hashes"] = {SERVICE: None, TIMER: None}
        owner["payload_hash"] = _digest(
            {k: v for k, v in owner.items() if k != "payload_hash"}
        )
    return {
        "units": {SERVICE: None, TIMER: None},
        "cron": {"exists": before["cron"]["exists"], "text": table},
        "ownership": owner,
    }


def _preview_identity(plan):
    return _digest(
        {
            k: v
            for k, v in plan.items()
            if k
            not in (
                "preview_id",
                "created_at",
                "valid_until",
                "receipt_id",
                "receipt_dir",
            )
        }
    )


def prepare(
    root,
    repos,
    config,
    runtime,
    user_root=None,
    *,
    enable=None,
    mechanism="auto",
    transport=None,
    now=None,
):
    if _is_windows():
        return _prepare_windows(
            root, repos, config, runtime, user_root, enable, mechanism, transport, now
        )
    root = _path(root, directory=True)
    runtime = _path(runtime, directory=True)
    home = _path(user_root or Path.home(), directory=True)
    now = _now(now)
    if not isinstance(repos, (list, tuple)) or not 1 <= len(repos) <= 32:
        raise SchedulerError("One to 32 exact selected repositories required")
    selected = sorted({str(_path(p, directory=True)) for p in repos})
    if any(not Path(p).is_relative_to(root) for p in selected):
        raise SchedulerError("Selected repository escapes reviewed parent")
    if enable is None:
        enable = config.get("cb-autosweep", False) if isinstance(config, dict) else None
    if type(enable) is not bool:
        raise SchedulerError("Scheduler enable must be boolean")
    transport = transport or LinuxTransport()
    _storage_check(home)
    sources = source_identity(runtime)
    before = _snapshot(home, transport)
    prior_owner = _ownership_check(before, home)
    if not enable and prior_owner is not None and prior_owner["root"] != str(root):
        raise SchedulerError(
            "Owned schedule belongs to another parent; review its exact scope"
        )
    chosen = (
        _mechanism(transport, mechanism)
        if enable
        else prior_owner["mechanism"]
        if prior_owner is not None
        else mechanism
        if mechanism in ("systemd", "cron")
        else "cron"
    )
    normalized = {}
    manifest = None
    if enable:
        normalized = consumed_config(config, runtime)
        jobs = [{"job_id": "autosweep", "kind": "only_new_deploy", "scope": str(root)}]
        if (runtime / "scripts/librarian.py").is_file() and transport.available(
            "crontab"
        ):
            jobs.append(
                {
                    "job_id": "librarian",
                    "kind": "librarian_report",
                    "scope": str(runtime),
                }
            )
        manifest = {
            "generated_by": RUN_OWNER,
            "schema_version": 1,
            "root": str(root),
            "repos": selected,
            "user_root": str(home),
            "user_identity": _identity(),
            "runtime": str(runtime),
            "platform": "linux",
            "config": normalized,
            "sources": sources,
            "jobs": jobs,
            "python_executable": str(Path(sys.executable).resolve(strict=True)),
            "bash_executable": str(Path("/bin/bash").resolve(strict=True)),
        }
        manifest["run_id"] = _digest(manifest)[:32]
    desired = (
        _definition(manifest, home, chosen, True, before)
        if enable
        else _disabled_definition(before)
    )
    if source_identity(runtime) != sources:
        raise SchedulerError("Scheduler source changed during preview")
    plan = {
        "generated_by": PLAN_OWNER,
        "schema_version": 1,
        "operation": "scheduler_update",
        "platform": "linux",
        "root": str(root),
        "repos": selected,
        "user_root": str(home),
        "user_identity": _identity(),
        "runtime": str(runtime),
        "enable": enable,
        "mechanism": chosen,
        "config": normalized,
        "sources": sources,
        "manifest": manifest,
        "before": before,
        "before_hash": _digest(before),
        "desired": desired,
        "created_at": _stamp(now),
        "valid_until": _stamp(now + timedelta(seconds=MAX_PREVIEW_SECONDS)),
        "receipt_id": os.urandom(16).hex(),
    }
    plan["receipt_dir"] = str(_base(home) / "receipts" / plan["receipt_id"])
    plan["preview_id"] = _preview_identity(plan)
    return plan


def _prepare_windows(
    root, repos, config, runtime, user_root, enable, mechanism, transport, now
):
    if enable is None:
        enable = config.get("cb-autosweep", False) if isinstance(config, dict) else None
    if type(enable) is not bool:
        raise SchedulerError("Scheduler enable must be boolean")
    result = _windows(
        "preview",
        {
            "root": str(root),
            "repos": [str(p) for p in repos],
            "config": config,
            "runtime": str(runtime),
            "user_root": str(user_root or Path.home()),
            "enable": enable,
            "mechanism": "windows_task" if mechanism == "auto" else mechanism,
            "now": None if now is None else _stamp(_now(now)),
        },
        transport,
    )
    if not isinstance(result.get("plan"), dict):
        raise SchedulerError("Windows preview lacks private plan")
    return result["plan"]


def public_preview(plan, *, transport=None):
    if _is_windows():
        return _windows("public-preview", {"plan": plan}, transport)
    _validate_plan(plan)
    manifest = plan["manifest"]
    path = (
        Path(plan["user_root"]) / BASE / "runs" / manifest["run_id"] / "manifest.json"
        if manifest is not None
        else None
    )
    return {
        "success": True,
        "schema_version": 1,
        "preview_id": plan["preview_id"],
        "valid_until": plan["valid_until"],
        "root": plan["root"],
        "repos": plan["repos"],
        "user_root": plan["user_root"],
        "user_identity": plan["user_identity"],
        "platform": "linux",
        "mechanism": plan["mechanism"],
        "enable": plan["enable"],
        "config": plan["config"],
        "jobs": [
            {**job, "command": _runner_argv(path, manifest, job["job_id"])}
            for job in ([] if manifest is None else manifest["jobs"])
        ],
        "maintenance": _maintenance_health(
            planned=manifest is not None
            and any(job["job_id"] == "librarian" for job in manifest["jobs"]),
            runtime=plan["runtime"],
        ),
        "saved_settings_consumed": plan["enable"],
        "project_discovery": {
            "kind": "only_new_parent_discovery",
            "root": plan["root"],
            "includes_future_projects": True,
            "immediate_deployment_repos": plan["repos"],
        },
        "prior_schedule": {
            "unit_targets": [
                {
                    "path": str(Path(plan["user_root"]) / ".config/systemd/user" / n),
                    "sha256": v["sha256"],
                }
                for n, v in plan["before"]["units"].items()
            ],
            "owned_cron_lines": []
            if plan["before"]["ownership"]["sha256"] is None
            else _parse(_payload(plan["before"]["ownership"]))["cron_lines"],
            "enabled": plan["before"]["systemd"]["unit_file_state"] == "enabled",
            "active": plan["before"]["systemd"]["active_state"] == "active",
        },
        "source_hashes": plan["sources"],
        "before_hash": plan["before_hash"],
        "recovery_root": str(Path(plan["user_root"]) / BASE / "receipts"),
        "policy": "reviewed_settings_snapshot_until_explicit_apply",
        "is_memory_tier": False,
        "side_effects": "none_preview_only",
        "scope": (
            "current user; only-new parent sweep and disclosed "
            "runtime-repository librarian report"
        ),
        "external_writer_cas": False,
        "already_executed_jobs_reversible": False,
    }


def _validate_manifest(manifest):
    keys = {
        "generated_by",
        "schema_version",
        "root",
        "repos",
        "user_root",
        "user_identity",
        "runtime",
        "platform",
        "config",
        "sources",
        "jobs",
        "python_executable",
        "bash_executable",
        "run_id",
    }
    if (
        not isinstance(manifest, dict)
        or set(manifest) != keys
        or manifest["generated_by"] != RUN_OWNER
        or manifest["schema_version"] != 1
        or manifest["platform"] != "linux"
        or manifest["user_identity"] != _identity()
        or manifest["run_id"]
        != _digest({k: v for k, v in manifest.items() if k != "run_id"})[:32]
    ):
        raise SchedulerError("Unknown or drifted run manifest")
    root = _path(manifest["root"], directory=True)
    runtime = _path(manifest["runtime"], directory=True)
    _path(manifest["user_root"], directory=True)
    repos = manifest["repos"]
    if (
        not isinstance(repos, list)
        or not 1 <= len(repos) <= 32
        or sorted(set(repos)) != repos
        or any(not _path(p, directory=True).is_relative_to(root) for p in repos)
    ):
        raise SchedulerError("Run repository scope invalid")
    if consumed_config(manifest["config"], runtime) != manifest["config"]:
        raise SchedulerError("Run consumed settings invalid")
    sources = manifest["sources"]
    if (
        not isinstance(sources, dict)
        or len(sources) > 64
        or not sources
        or any(
            not isinstance(k, str)
            or Path(k).is_absolute()
            or ".." in Path(k).parts
            or not isinstance(v, str)
            or not SHA.fullmatch(v)
            for k, v in sources.items()
        )
    ):
        raise SchedulerError("Invalid source fingerprints")
    jobs = [{"job_id": "autosweep", "kind": "only_new_deploy", "scope": str(root)}]
    librarian = {
        "job_id": "librarian",
        "kind": "librarian_report",
        "scope": str(runtime),
    }
    if manifest["jobs"] not in (jobs, jobs + [librarian]):
        raise SchedulerError("Unknown scheduled job or foreign scope")
    if (
        librarian in manifest["jobs"]
        and not (runtime / "scripts/librarian.py").is_file()
    ):
        raise SchedulerError("Reviewed librarian source unavailable")
    if manifest["python_executable"] != str(
        Path(sys.executable).resolve(strict=True)
    ) or manifest["bash_executable"] != str(Path("/bin/bash").resolve(strict=True)):
        raise SchedulerError("Arbitrary or changed run executable refused")


def _validate_snapshot(state, home):
    keys = {
        "generated_by",
        "schema_version",
        "user_root",
        "user_identity",
        "units",
        "links",
        "systemd",
        "cron",
        "ownership",
    }
    if (
        not isinstance(state, dict)
        or set(state) != keys
        or state["generated_by"] != SNAPSHOT_OWNER
        or state["schema_version"] != 1
        or state["user_root"] != str(home)
        or state["user_identity"] != _identity()
        or not isinstance(state["units"], dict)
        or set(state["units"]) != {SERVICE, TIMER}
    ):
        raise SchedulerError("Invalid private scheduler snapshot scope")
    for value in state["units"].values():
        _payload(value)
    raw = _payload(state["ownership"])
    if raw is not None:
        _validate_owner(_parse(raw), home)
    links = state["links"]
    link = str(home / ".config/systemd/user/timers.target.wants" / TIMER)
    if (
        not isinstance(links, dict)
        or set(links) - {link}
        or any(
            v not in ("../" + TIMER, str(home / ".config/systemd/user" / TIMER))
            for v in links.values()
        )
    ):
        raise SchedulerError("Invalid private enablement link scope")
    systemd = state["systemd"]
    expected = {
        "load_state",
        "fragment_path",
        "drop_in_paths",
        "unit_file_state",
        "active_state",
        "service_active",
        "service_load_state",
        "service_fragment_path",
        "service_drop_in_paths",
        "service_unit_file_state",
    }
    if (
        not isinstance(systemd, dict)
        or set(systemd) != expected
        or systemd["load_state"] not in ("loaded", "not-found")
        or systemd["drop_in_paths"]
        or systemd["unit_file_state"] not in ("enabled", "disabled", "not-found")
        or systemd["active_state"] not in ("active", "inactive")
        or systemd["service_active"] != "inactive"
        or systemd["fragment_path"]
        not in ("", str(home / ".config/systemd/user" / TIMER))
        or systemd["service_load_state"] not in ("loaded", "not-found")
        or systemd["service_drop_in_paths"]
        or systemd["service_unit_file_state"] not in ("static", "disabled", "not-found")
        or systemd["service_fragment_path"]
        not in ("", str(home / ".config/systemd/user" / SERVICE))
    ):
        raise SchedulerError("Invalid or unsupported private systemd snapshot")
    cron = state["cron"]
    if (
        not isinstance(cron, dict)
        or set(cron) != {"exists", "text"}
        or type(cron["exists"]) is not bool
        or (cron["text"] is not None and not isinstance(cron["text"], str))
        or (not cron["exists"] and cron["text"] not in ("", None))
        or (cron["exists"] and cron["text"] is None)
    ):
        raise SchedulerError("Invalid private cron snapshot")
    _encoded(state)


def _validate_plan(plan):
    keys = {
        "generated_by",
        "schema_version",
        "operation",
        "platform",
        "root",
        "repos",
        "user_root",
        "user_identity",
        "runtime",
        "enable",
        "mechanism",
        "config",
        "sources",
        "manifest",
        "before",
        "before_hash",
        "desired",
        "created_at",
        "valid_until",
        "preview_id",
        "receipt_id",
        "receipt_dir",
    }
    if (
        not isinstance(plan, dict)
        or set(plan) != keys
        or plan["generated_by"] != PLAN_OWNER
        or plan["schema_version"] != 1
        or plan["operation"] != "scheduler_update"
        or plan["platform"] != "linux"
        or plan["user_identity"] != _identity()
        or type(plan["enable"]) is not bool
        or plan["mechanism"] not in ("systemd", "cron")
        or plan["preview_id"] != _preview_identity(plan)
        or plan["before_hash"] != _digest(plan["before"])
    ):
        raise SchedulerError("Unknown or tampered scheduler plan")
    root = _path(plan["root"], directory=True)
    runtime = _path(plan["runtime"], directory=True)
    home = _path(plan["user_root"], directory=True)
    if (
        not isinstance(plan["receipt_id"], str)
        or not HEX32.fullmatch(plan["receipt_id"])
        or plan["receipt_dir"] != str(_base(home) / "receipts" / plan["receipt_id"])
    ):
        raise SchedulerError("Invalid planned scheduler receipt scope")
    if (
        not isinstance(plan["repos"], list)
        or not 1 <= len(plan["repos"]) <= 32
        or any(not _path(p, directory=True).is_relative_to(root) for p in plan["repos"])
    ):
        raise SchedulerError("Plan repository scope invalid")
    _validate_snapshot(plan["before"], home)
    desired = _planned_definition(plan, root, runtime, home)
    if plan["desired"] != desired:
        raise SchedulerError("Desired scheduler bytes drifted")
    if _time(plan["valid_until"]) - _time(plan["created_at"]) != timedelta(
        seconds=MAX_PREVIEW_SECONDS
    ):
        raise SchedulerError("Invalid preview lifetime")


def _planned_definition(plan, root, runtime, home):
    if plan["enable"]:
        if consumed_config(plan["config"], runtime) != plan["config"]:
            raise SchedulerError("Plan consumed preferences drifted")
        manifest = plan["manifest"]
        _validate_manifest(manifest)
        for key in (
            "root",
            "repos",
            "runtime",
            "user_root",
            "user_identity",
            "config",
            "sources",
            "platform",
        ):
            if manifest.get(key) != plan[key]:
                raise SchedulerError("Manifest and plan scope disagree")
        desired = _definition(manifest, home, plan["mechanism"], True, plan["before"])
    else:
        if plan["manifest"] is not None or plan["config"] != {}:
            raise SchedulerError(
                "Disable must not consume a new run manifest or saved preferences"
            )
        desired = _disabled_definition(plan["before"])
        if desired["ownership"] is not None and desired["ownership"]["root"] != str(
            root
        ):
            raise SchedulerError("Owned disable scope differs from reviewed parent")
    return desired


def _save_receipt(directory, receipt):
    _write(directory / "receipt.json", _owned(receipt, RECEIPT_OWNER))


def _store_payload(directory, name, snapshot, receipt):
    raw = _owned(snapshot, SNAPSHOT_OWNER)
    _write(directory / name, raw)
    receipt["payload_hashes"][name] = _hash(raw)


def _step(directory, receipt, operation, callback, home, transport):
    item = {
        "operation": operation,
        "state": "pending",
        "before_hash": None,
        "after_hash": None,
        "error": None,
    }
    receipt["steps"].append(item)
    _save_receipt(directory, receipt)
    try:
        observed_before = _snapshot(home, transport)
        item["before_hash"] = _digest(observed_before)
        if item["before_hash"] != (receipt["post_hash"] or receipt["before_hash"]):
            raise SchedulerDrift("Scheduler state drifted before next mutation step")
        callback()
        observed = _snapshot(home, transport)
        _known_apply_state(observed, receipt, directory)
        _store_payload(directory, "after.json", observed, receipt)
        receipt["post_hash"] = _digest(observed)
        item.update(state="applied", after_hash=receipt["post_hash"])
    except (SchedulerError, OSError, ValueError) as exc:
        item.update(state="failed", error=type(exc).__name__)
        raise
    finally:
        _save_receipt(directory, receipt)


def _known_apply_state(state, receipt, directory):
    # Hashes identify bytes; this only recognises planned cooperative changes.
    desired = receipt["desired"]
    before = _load_owned(directory / "before.json", SNAPSHOT_OWNER)
    for name, payload in desired["units"].items():
        expected = (
            {"sha256": None, "mode": None, "base64": None}
            if payload is None
            else {
                "sha256": _hash(base64.b64decode(payload)),
                "mode": 0o600,
                "base64": payload,
            }
        )
        if state["units"][name] not in (before["units"][name], expected):
            raise SchedulerDrift("Named unit changed outside reviewed mutation")
    if state["cron"] not in (before["cron"], desired["cron"]):
        raise SchedulerDrift("Cron changed outside reviewed mutation")
    provisional = copy.deepcopy(desired["ownership"])
    provisional["enabled"] = False
    provisional["payload_hash"] = _digest(
        {k: v for k, v in provisional.items() if k != "payload_hash"}
    )
    if _payload(state["ownership"]) not in (
        _payload(before["ownership"]),
        _owned(provisional, OWNER),
        _owned(desired["ownership"], OWNER),
    ):
        raise SchedulerDrift("Run admission changed outside reviewed mutation")


def _restore_file(path, state):
    raw = _payload(state)
    if raw is None:
        if path.exists():
            _path(path).unlink()
    else:
        _write(path, raw, state["mode"])


def _install_cron(transport, cron):
    if cron["text"] is None:
        return
    if cron["exists"]:
        _checked(transport, ["crontab", "-"], cron["text"])
    else:
        current = _call(transport, ["crontab", "-l"])
        if current.returncode == 1 and current.stderr.startswith("no crontab for "):
            return
        _checked(transport, ["crontab", "-r"])


def _ensure_run(home, manifest):
    directory = _base(home) / "runs" / manifest["run_id"]
    raw = _owned(manifest, RUN_OWNER)
    workflow = _encoded(manifest["config"])
    if directory.exists():
        names = set(p.name for p in directory.iterdir())
        if names - {"manifest.json", "workflow.json"} or "manifest.json" not in names:
            raise SchedulerError("Unknown run directory collision preserved")
        if _read(directory / "manifest.json") != raw:
            raise SchedulerError("Immutable run manifest collision preserved")
        if "workflow.json" in names:
            if _read(directory / "workflow.json") != workflow:
                raise SchedulerError("Immutable run manifest collision preserved")
        else:
            # Exact owned manifest bytes prove an interrupted staging operation.
            _create(directory / "workflow.json", workflow)
        return
    directory.mkdir(parents=True, mode=0o700)
    _create(directory / "manifest.json", raw)
    _create(directory / "workflow.json", workflow)


def _storage_check(home):
    base = _base(home)
    if not base.exists():
        return
    if not base.is_dir():
        raise SchedulerError("Unknown scheduler storage collision preserved")
    allowed = {"ownership.json", "runs", "receipts", "lock"}
    if any(p.name not in allowed for p in base.iterdir()):
        raise SchedulerError("Unknown scheduler storage entry preserved")
    for name in ("runs", "receipts"):
        p = _path(base / name)
        if p.exists() and not p.is_dir():
            raise SchedulerError("Unknown scheduler storage directory collision")
    receipts = base / "receipts"
    if receipts.exists() and sum(1 for _ in receipts.iterdir()) >= MAX_RECEIPTS:
        raise SchedulerError("Scheduler receipt capacity reached; preserve history")


def preflight(plan, expected_id, *, transport=None, now=None, current_config=None):
    if _is_windows():
        return _windows(
            "preflight",
            {
                "plan": plan,
                "expected_id": expected_id,
                "current_config": current_config,
                "now": None if now is None else _stamp(_now(now)),
            },
            transport,
        )
    _validate_plan(plan)
    now = _now(now)
    if expected_id != plan["preview_id"]:
        raise SchedulerError("Exact scheduler preview acknowledgement required")
    if now < _time(plan["created_at"]) or now >= _time(plan["valid_until"]):
        raise SchedulerError("Scheduler preview expired; review again")
    runtime = _path(plan["runtime"], directory=True)
    home = _path(plan["user_root"], directory=True)
    if (
        plan["enable"]
        and current_config is not None
        and consumed_config(current_config, runtime) != plan["config"]
    ):
        raise SchedulerError("Consumed saved choices changed after review")
    if source_identity(runtime) != plan["sources"]:
        raise SchedulerError("Scheduler consumer source changed after review")
    state = _snapshot(home, transport or LinuxTransport())
    if _digest(state) != plan["before_hash"]:
        raise SchedulerError("Scheduler state drifted after review")
    _ownership_check(state, home)
    return {
        "success": True,
        "preview_id": plan["preview_id"],
        "receipt_dir": plan["receipt_dir"],
        "before_hash": plan["before_hash"],
        "side_effects": "none_preflight_only",
    }


def apply(plan, expected_id, *, transport=None, now=None, current_config=None):
    if _is_windows():
        return _windows(
            "apply",
            {
                "plan": plan,
                "expected_id": expected_id,
                "current_config": current_config,
                "now": None if now is None else _stamp(_now(now)),
            },
            transport,
        )
    preflight(
        plan, expected_id, transport=transport, now=now, current_config=current_config
    )
    now = _now(now)
    if not plan["enable"] and plan["before"]["ownership"]["sha256"] is None:
        return {
            "success": True,
            "schema_version": 1,
            "state": "unchanged",
            "no_change": True,
            "receipt_dir": None,
            "scheduler_applied": False,
            "registered": False,
            "enabled": False,
            "running": False,
            "source_only": True,
            "real_os_acceptance": False,
        }
    if expected_id != plan["preview_id"]:
        raise SchedulerError("Exact scheduler preview acknowledgement required")
    if now < _time(plan["created_at"]) or now >= _time(plan["valid_until"]):
        raise SchedulerError("Scheduler preview expired; review again")
    home = _path(plan["user_root"], directory=True)
    runtime = _path(plan["runtime"], directory=True)
    transport = transport or LinuxTransport()
    _storage_check(home)
    if source_identity(runtime) != plan["sources"]:
        raise SchedulerError("Scheduler consumer source changed after review")
    receipt_id = plan["receipt_id"]
    base = _base(home)
    try:
        with working_set._transaction_lock(base / "lock", receipt_id):
            before = _snapshot(home, transport)
            if _digest(before) != plan["before_hash"]:
                raise SchedulerError("Scheduler state drifted after review")
            _ownership_check(before, home)
            directory, receipt = _begin_apply_receipt(plan, now, home, before)

            def step(name, callback):
                _step(directory, receipt, name, callback, home, transport)

            try:
                _apply_schedule(plan, before, home, runtime, transport, step)
                observed = _snapshot(home, transport)
                _verify_desired(
                    observed, plan["desired"], plan["mechanism"], plan["enable"]
                )
                _store_payload(directory, "after.json", observed, receipt)
                receipt.update(state="applied", post_hash=_digest(observed))
            except (SchedulerError, OSError, ValueError) as exc:
                _record_apply_failure(directory, receipt, home, transport, exc)
                raise SchedulerError(
                    "Scheduler apply incomplete; recovery receipt: " + str(directory),
                    receipt_dir=str(directory),
                    state="failed",
                ) from exc
            _save_receipt(directory, receipt)
            return {
                "success": True,
                "schema_version": 1,
                "receipt_dir": str(directory),
                "scheduler_applied": True,
                "files_applied": False,
                "state": "applied",
                "post_hash": receipt["post_hash"],
                "run_id": receipt["run_id"],
                "real_os_acceptance": False,
                "already_executed_jobs_reversible": False,
            }
    except working_set.WorkingSetError as exc:
        raise SchedulerError("Scheduler busy or stale lock requires review") from exc


def _begin_apply_receipt(plan, now, home, before):
    """Preserve the preimage and pending receipt before scheduler mutations."""
    base = _base(home)
    receipt_id = plan["receipt_id"]
    directory = base / "receipts" / receipt_id
    if directory.exists():
        raise SchedulerError("Existing scheduler receipt collision preserved")
    directory.mkdir(parents=True, mode=0o700)
    receipt = {
        "generated_by": RECEIPT_OWNER,
        "schema_version": 1,
        "operation": "scheduler_update",
        "root": plan["root"],
        "repos": plan["repos"],
        "user_root": str(home),
        "user_identity": _identity(),
        "platform": "linux",
        "mechanism": plan["mechanism"],
        "preview_id": plan["preview_id"],
        "run_id": (
            plan["manifest"]["run_id"]
            if plan["manifest"] is not None
            else plan["desired"]["ownership"]["run_id"]
        ),
        "state": "pending",
        "before_hash": plan["before_hash"],
        "post_hash": None,
        "steps": [],
        "created_at": _stamp(now),
        "error": None,
        "payload_hashes": {
            "before.json": None,
            "after.json": None,
            "displaced.json": None,
        },
        "desired": plan["desired"],
        "reverse_observed": None,
    }
    _store_payload(directory, "before.json", before, receipt)
    _save_receipt(directory, receipt)

    return directory, receipt


def _record_apply_failure(directory, receipt, home, transport, exc):
    receipt.update(state="failed", error=type(exc).__name__)
    try:
        observed = _snapshot(home, transport)
        _store_payload(directory, "after.json", observed, receipt)
        receipt["post_hash"] = _digest(observed)
        try:
            _known_apply_state(observed, receipt, directory)
        except SchedulerDrift:
            receipt["error"] = "SchedulerDrift"
    except (SchedulerError, OSError):
        receipt["post_hash"] = None
    _save_receipt(directory, receipt)


def _apply_schedule(plan, before, home, runtime, transport, step):
    """Suspend admission, install definitions, then publish and activate."""
    base = _base(home)
    if plan["manifest"] is not None:
        step(
            "stage_immutable_run_manifest",
            lambda: _ensure_run(home, plan["manifest"]),
        )
    # Suspend admission before definitions move; queued old runners refuse.
    provisional = copy.deepcopy(plan["desired"]["ownership"])
    provisional["enabled"] = False
    provisional["payload_hash"] = _digest(
        {k: v for k, v in provisional.items() if k != "payload_hash"}
    )
    step(
        "suspend_run_admission",
        lambda: _write(base / "ownership.json", _owned(provisional, OWNER)),
    )
    if before["systemd"]["active_state"] == "active":
        step(
            "stop_timer",
            lambda: _checked(transport, ["systemctl", "--user", "stop", TIMER]),
        )
    if before["systemd"]["unit_file_state"] == "enabled":
        step(
            "disable_timer",
            lambda: _checked(transport, ["systemctl", "--user", "disable", TIMER]),
        )
    _replace_schedule_definitions(plan, before, home, transport, step)
    if plan["enable"] and plan["mechanism"] == "systemd":
        step(
            "enable_timer",
            lambda: _checked(transport, ["systemctl", "--user", "enable", TIMER]),
        )
    if source_identity(runtime) != plan["sources"]:
        raise SchedulerError(
            "Scheduler source drifted during apply; admission remains suspended"
        )
    step(
        "publish_run_admission",
        lambda: _write(
            base / "ownership.json",
            _owned(plan["desired"]["ownership"], OWNER),
        ),
    )
    if plan["enable"] and plan["mechanism"] == "systemd":
        step(
            "start_timer",
            lambda: _checked(transport, ["systemctl", "--user", "start", TIMER]),
        )


def _replace_schedule_definitions(plan, before, home, transport, step):
    """Replace reviewed unit bytes and cron state with admission suspended."""
    unitdir = home / ".config/systemd/user"
    for name, payload in plan["desired"]["units"].items():
        state = (
            {"sha256": None, "mode": None, "base64": None}
            if payload is None
            else {
                "sha256": _hash(base64.b64decode(payload)),
                "mode": 0o600,
                "base64": payload,
            }
        )
        if state != before["units"][name]:
            step(
                "write_" + name,
                lambda n=name, s=state: _restore_file(unitdir / n, s),
            )
    units_changed = any(
        before["units"][n]["base64"] != payload
        for n, payload in plan["desired"]["units"].items()
    )
    if units_changed and transport.available("systemctl"):
        step(
            "reload_units",
            lambda: _checked(transport, ["systemctl", "--user", "daemon-reload"]),
        )
    if before["cron"] != plan["desired"]["cron"]:
        step(
            "install_cron",
            lambda: _install_cron(transport, plan["desired"]["cron"]),
        )


def _verify_desired(state, desired, mechanism, enable):
    if (
        _payload(state["ownership"]) != _owned(desired["ownership"], OWNER)
        or state["cron"] != desired["cron"]
    ):
        raise SchedulerError("Scheduler post-state verification failed")
    for name, payload in desired["units"].items():
        if state["units"][name]["base64"] != payload:
            raise SchedulerError("Scheduler unit verification failed")
    should_enable = enable and mechanism == "systemd"
    if (state["systemd"]["unit_file_state"] == "enabled") != should_enable or (
        state["systemd"]["active_state"] == "active"
    ) != should_enable:
        raise SchedulerError("Scheduler enabled or active verification failed")


def _receipt(home, directory):
    base = _base(home)
    directory = _path(directory, directory=True)
    if directory.parent != base / "receipts" or not HEX32.fullmatch(directory.name):
        raise SchedulerError("Receipt belongs to another user storage scope")
    if set(p.name for p in directory.iterdir()) - {
        "receipt.json",
        "before.json",
        "after.json",
        "displaced.json",
    }:
        raise SchedulerError("Unknown scheduler recovery entry preserved")
    value = _load_owned(directory / "receipt.json", RECEIPT_OWNER)
    keys = {
        "generated_by",
        "schema_version",
        "operation",
        "root",
        "repos",
        "user_root",
        "user_identity",
        "platform",
        "mechanism",
        "preview_id",
        "run_id",
        "state",
        "before_hash",
        "post_hash",
        "steps",
        "created_at",
        "error",
        "payload_hashes",
        "desired",
        "reverse_observed",
    }
    if (
        set(value) != keys
        or value["user_root"] != str(home)
        or value["user_identity"] != _identity()
        or value["platform"] != "linux"
        or value["operation"] != "scheduler_update"
        or value["mechanism"] not in ("systemd", "cron")
        or value["state"]
        not in ("pending", "applied", "failed", "reversing", "reverse_failed")
        or not isinstance(value["run_id"], str)
        or not HEX32.fullmatch(value["run_id"])
        or not isinstance(value["preview_id"], str)
        or not SHA.fullmatch(value["preview_id"])
    ):
        raise SchedulerError("Receipt not eligible for scheduler restoration")
    root = _path(value["root"], directory=True)
    if (
        not isinstance(value["repos"], list)
        or not 1 <= len(value["repos"]) <= 32
        or any(
            not _path(p, directory=True).is_relative_to(root) for p in value["repos"]
        )
    ):
        raise SchedulerError("Invalid receipt repository scope")
    _validate_receipt_targets(value, home, root)
    _validate_recovery_journal(value)
    snapshots = _recovery_snapshots(value, home, directory)
    if value["reverse_observed"] is not None:
        _validate_snapshot(value["reverse_observed"], home)
    return value, snapshots


def _validate_receipt_targets(value, home, root):
    desired = value["desired"]
    if (
        not isinstance(desired, dict)
        or set(desired) != {"units", "cron", "ownership"}
        or not isinstance(desired["units"], dict)
        or set(desired["units"]) != {SERVICE, TIMER}
    ):
        raise SchedulerError("Invalid receipt desired target scope")
    _validate_owner(desired["ownership"], home)
    if (
        desired["ownership"]["root"] != str(root)
        or desired["ownership"]["run_id"] != value["run_id"]
    ):
        raise SchedulerError("Receipt desired ownership scope disagrees")
    for name, payload in desired["units"].items():
        _payload(
            {
                "sha256": desired["ownership"]["unit_hashes"][name],
                "mode": None if payload is None else 0o600,
                "base64": payload,
            }
        )


def _validate_recovery_journal(value):
    steps = value["steps"]
    if (
        not isinstance(steps, list)
        or len(steps) > 128
        or any(
            not isinstance(x, dict)
            or set(x) != {"operation", "state", "before_hash", "after_hash", "error"}
            or not isinstance(x["operation"], str)
            or len(x["operation"]) > 80
            or x["state"] not in ("pending", "applied", "failed")
            for x in steps
        )
    ):
        raise SchedulerError("Invalid recovery step journal")


def _recovery_snapshots(value, home, directory):
    hashes = value["payload_hashes"]
    if not isinstance(hashes, dict) or set(hashes) != {
        "before.json",
        "after.json",
        "displaced.json",
    }:
        raise SchedulerError("Invalid recovery payload index")
    snapshots = {}
    for name in ("before.json", "after.json", "displaced.json"):
        expected = hashes[name]
        if expected is None:
            if (directory / name).exists():
                raise SchedulerError("Unrecorded recovery payload preserved")
            if name == "before.json" or (
                name == "after.json" and value["post_hash"] is not None
            ):
                raise SchedulerError(
                    "Receipt lacks verified scheduler post-state; inspect recovery"
                )
            continue
        if not isinstance(expected, str) or not SHA.fullmatch(expected):
            raise SchedulerError("Invalid recovery payload fingerprint")
        raw = _read(directory / name)
        if _hash(raw) != expected:
            raise SchedulerError("Scheduler recovery payload drifted")
        snapshot = _load_owned(directory / name, SNAPSHOT_OWNER)
        _validate_snapshot(snapshot, home)
        snapshots[name] = snapshot
    _ownership_check(snapshots["before.json"], home)
    if _digest(snapshots["before.json"]) != value["before_hash"]:
        raise SchedulerError("Scheduler receipt prior snapshot hash disagrees")
    if (
        "after.json" in snapshots
        and _digest(snapshots["after.json"]) != value["post_hash"]
    ):
        raise SchedulerError("Scheduler receipt post snapshot hash disagrees")
    return snapshots


def _restoration_state(current, before, post, receipt):
    # A reviewed retry can recognise interrupted restoration component by
    # component. It never accepts a third file/cron payload or arbitrary link.
    known = [before, post]
    for name in (SERVICE, TIMER):
        if not any(current["units"][name] == x["units"][name] for x in known):
            raise SchedulerError("Scheduler unit drifted during restoration")
    for key in ("cron", "ownership", "links"):
        values = [x[key] for x in known]
        if key == "links":
            values.append({})
        if current[key] not in values:
            raise SchedulerError("Scheduler state drifted during restoration")
    for key, value in current["systemd"].items():
        allowed = [x["systemd"][key] for x in known]
        if key == "active_state":
            allowed.append("inactive")
        if key == "unit_file_state":
            allowed.extend(("disabled", "not-found"))
        if value not in allowed:
            raise SchedulerError("Scheduler registration drifted during restoration")


def _reverse_step(directory, receipt, operation, callback, home, transport, expected):
    item = {
        "operation": "reverse_" + operation,
        "state": "pending",
        "before_hash": _digest(expected),
        "after_hash": None,
        "error": None,
    }
    receipt["steps"].append(item)
    _save_receipt(directory, receipt)
    try:
        if _snapshot(home, transport) != expected:
            raise SchedulerError("Scheduler state drifted before restoration step")
        callback()
        observed = _snapshot(home, transport)
        receipt["reverse_observed"] = observed
        item.update(state="applied", after_hash=_digest(observed))
        return observed
    except (SchedulerError, OSError, ValueError) as exc:
        item.update(state="failed", error=type(exc).__name__)
        # Record the actual partial state when inspection is still possible.
        # Later review validates its scope and bounds before offering a retry.
        try:
            receipt["reverse_observed"] = _snapshot(home, transport)
        except (SchedulerError, OSError):
            pass
        raise
    finally:
        _save_receipt(directory, receipt)


def reverse(
    root, receipt_dir, expected_id=None, user_root=None, *, transport=None, now=None
):
    if _is_windows():
        return _windows(
            "reverse",
            {
                "root": str(root),
                "receipt_dir": str(receipt_dir),
                "expected_id": expected_id,
                "user_root": str(user_root or Path.home()),
                "now": None if now is None else _stamp(_now(now)),
            },
            transport,
        )
    root = _path(root, directory=True)
    home = _path(user_root or Path.home(), directory=True)
    directory = _path(receipt_dir, directory=True)
    transport = transport or LinuxTransport()
    receipt, snapshots, current, result = _restoration_preview(
        root, home, directory, transport
    )
    if expected_id is None:
        return result
    if expected_id != result["preview_id"]:
        raise SchedulerError("Exact scheduler restoration acknowledgement required")
    try:
        with working_set._transaction_lock(
            _base(home) / "lock", "reverse-" + directory.name
        ):
            if _snapshot(home, transport) != current:
                raise SchedulerError("Scheduler changed after restoration preview")
            if "displaced.json" not in snapshots:
                _store_payload(directory, "displaced.json", current, receipt)
            receipt["state"] = "reversing"
            receipt["reverse_observed"] = current
            _save_receipt(directory, receipt)

            restoration = _ScheduleRestoration(
                directory, receipt, home, transport, current
            )

            try:
                restoration.restore(snapshots["before.json"])
                receipt["state"] = "reversed"
            except (SchedulerError, OSError, ValueError) as exc:
                receipt.update(state="reverse_failed", error=type(exc).__name__)
                raise SchedulerError(
                    "Scheduler reverse incomplete; receipt preserved",
                    receipt_dir=str(directory),
                    state="reverse_failed",
                ) from exc
            finally:
                _save_receipt(directory, receipt)
    except working_set.WorkingSetError as exc:
        raise SchedulerError("Scheduler busy or stale lock requires review") from exc
    return {**result, "reversed": True, "state": "reversed"}


def _restoration_preview(root, home, directory, transport):
    """Validate recovery payloads and disclose the exact current restoration."""
    receipt, snapshots = _receipt(home, directory)
    if receipt["error"] == "SchedulerDrift":
        raise SchedulerError(
            "External scheduler drift requires separate ownership review; "
            "reverse refused"
        )
    if receipt["root"] != str(root):
        raise SchedulerError("Scheduler receipt belongs to another reviewed parent")
    before = snapshots["before.json"]
    post = snapshots.get("after.json", before)
    current = _snapshot(home, transport)
    if receipt["state"] in ("reversing", "reverse_failed"):
        _restoration_state(current, before, post, receipt)
    elif current != post:
        raise SchedulerError("Scheduler post-state drifted; reverse refused")
    prior_owner = (
        _parse(_payload(before["ownership"]))
        if before["ownership"]["sha256"] is not None
        else None
    )
    restoration = {
        "targets": [
            {
                "path": str(home / ".config/systemd/user" / name),
                "sha256": state["sha256"],
                "mode": state["mode"],
                "present": state["sha256"] is not None,
            }
            for name, state in before["units"].items()
        ],
        "prior_enabled": before["systemd"]["unit_file_state"] == "enabled",
        "prior_active": before["systemd"]["active_state"] == "active",
        "enablement_links": [
            {"path": k, "target": v} for k, v in sorted(before["links"].items())
        ],
        "owned_cron_lines": [] if prior_owner is None else prior_owner["cron_lines"],
        "ownership_root": None if prior_owner is None else prior_owner["root"],
        "cron_export_restore": {
            "before_hash": _digest(before["cron"]),
            "whole_state_drift_required": True,
            "unrelated_entries_disclosed": False,
        },
    }
    reverse_id = _digest({"receipt": receipt, "current_hash": _digest(current)})
    result = {
        "success": True,
        "schema_version": 1,
        "preview_id": reverse_id,
        "receipt_dir": str(directory),
        "root": str(root),
        "user_root": str(home),
        "reversed": False,
        "state": receipt["state"],
        "restoration": restoration,
        "scope": (
            "receipt-bound scheduler definitions and enabled/active state; "
            "executed jobs remain separate"
        ),
        "external_writer_cas": False,
        "already_executed_jobs_reversible": False,
    }
    return receipt, snapshots, current, result


class _ScheduleRestoration:
    """Journal each restoration phase against its latest observed state."""

    def __init__(self, directory, receipt, home, transport, current):
        self.directory = directory
        self.receipt = receipt
        self.home = home
        self.transport = transport
        self.current = current

    def step(self, name, callback):
        self.current = _reverse_step(
            self.directory,
            self.receipt,
            name,
            callback,
            self.home,
            self.transport,
            self.current,
        )

    def definitions(self, before):
        units_changed = self.current["units"] != before["units"]
        for name, state in before["units"].items():
            if self.current["units"][name] != state:
                self.step(
                    "restore_" + name,
                    lambda n=name, s=state: _restore_file(
                        self.home / ".config/systemd/user" / n, s
                    ),
                )
        if units_changed and self.transport.available("systemctl"):
            self.step(
                "reload_units",
                lambda: _checked(
                    self.transport, ["systemctl", "--user", "daemon-reload"]
                ),
            )
        if self.current["cron"] != before["cron"]:
            self.step(
                "restore_cron", lambda: _install_cron(self.transport, before["cron"])
            )

    def restore(self, before):
        if self.current["systemd"]["active_state"] == "active":
            self.step(
                "stop_timer",
                lambda: _checked(
                    self.transport, ["systemctl", "--user", "stop", TIMER]
                ),
            )
        if self.current["systemd"]["unit_file_state"] == "enabled":
            self.step(
                "disable_timer",
                lambda: _checked(
                    self.transport, ["systemctl", "--user", "disable", TIMER]
                ),
            )
        self.definitions(before)
        self.step(
            "restore_admission",
            lambda: _restore_file(
                _base(self.home) / "ownership.json", before["ownership"]
            ),
        )
        if before["systemd"]["unit_file_state"] == "enabled":
            self.step(
                "enable_timer",
                lambda: _checked(
                    self.transport, ["systemctl", "--user", "enable", TIMER]
                ),
            )
        if self.current["links"] != before["links"]:
            self.step(
                "restore_enablement_links",
                lambda: _restore_links(self.home, before["links"]),
            )
        if before["systemd"]["active_state"] == "active":
            self.step(
                "start_timer",
                lambda: _checked(
                    self.transport, ["systemctl", "--user", "start", TIMER]
                ),
            )
        if self.current != before:
            raise SchedulerError("Scheduler restoration verification failed")


def _maintenance_health(*, planned=False, registered=False, runtime=None):
    """Disclose the report job separately from sweeps and unobserved run history."""
    return {
        "schema_version": 1,
        "mode": "report_only",
        "supported": True,
        "planned": planned,
        "registered": registered,
        "repo_scope": runtime,
        "schedule": {
            "mechanism": "cron" if planned or registered else None,
            "expression": "0 * * * *" if planned or registered else None,
            "timezone": "scheduler_environment_not_observed",
            "last_run": None,
            "next_run": None,
            "run_history_observed": False,
        },
        "candidate_changes": None,
        "failures": None,
        "report_command": None
        if runtime is None
        else [
            sys.executable,
            str(Path(runtime) / "scripts/librarian.py"),
            "--json",
            "--repo",
            runtime,
        ],
        "reversal": {
            "report_changes_memory": False,
            "schedule_requires_reviewed_receipt": True,
            "already_executed_jobs_reversible": False,
        },
    }


def inspect(user_root=None, *, transport=None):
    if _is_windows():
        return _windows(
            "inspect", {"user_root": str(user_root or Path.home())}, transport
        )
    home = _path(user_root or Path.home(), directory=True)
    transport = transport or LinuxTransport()
    state = _snapshot(home, transport)
    owner = _ownership_check(state, home)
    registered = owner is not None and (
        any(v["sha256"] is not None for v in state["units"].values())
        or bool(owner["cron_lines"])
    )
    return {
        "success": True,
        "schema_version": 1,
        "user_root": str(home),
        "user_identity": _identity(),
        "state": "inactive" if owner is None or not owner["enabled"] else "enabled",
        "registered": registered,
        "bookkeeping_present": owner is not None,
        "enabled": False if owner is None else owner["enabled"],
        "active": None
        if owner is not None and owner["mechanism"] == "cron"
        else state["systemd"]["active_state"] == "active",
        "mechanism": None if owner is None else owner["mechanism"],
        "root": None if owner is None else owner["root"],
        "state_hash": _digest(state),
        "lock_present": os.path.lexists(_base(home) / "lock"),
        "policy": "reviewed_settings_snapshot_until_explicit_apply",
        "source_only": True,
        "real_os_acceptance": False,
        "is_memory_tier": False,
        "external_writer_cas": False,
        "maintenance": _maintenance_health(
            registered=owner is not None
            and owner["enabled"]
            and any("# anisguard-librarian " in line for line in owner["cron_lines"]),
            runtime=None if owner is None else owner["runtime"],
        ),
    }


def run_manifest(manifest_path, job_id, *, transport=None):
    if _is_windows():
        return _windows(
            "run", {"manifest_path": str(manifest_path), "job_id": job_id}, transport
        )
    manifest, home, runtime, root, workflow = _admitted_run(manifest_path)
    jobs = manifest.get("jobs")
    allowed = [{"job_id": "autosweep", "kind": "only_new_deploy", "scope": str(root)}]
    if (runtime / "scripts/librarian.py").is_file():
        allowed.append(
            {"job_id": "librarian", "kind": "librarian_report", "scope": str(runtime)}
        )
    if not isinstance(jobs, list) or any(job not in allowed for job in jobs):
        raise SchedulerError("Unknown scheduled job or scope")
    job = next((j for j in jobs if j["job_id"] == job_id), None)
    if job is None:
        raise SchedulerError("Requested reviewed job is absent")
    config = manifest["config"]
    transport = transport or LinuxTransport()
    if job_id == "autosweep":
        from anisguard.paths import resolve_runtime_script

        argv = [
            manifest["bash_executable"],
            str(resolve_runtime_script(runtime, "Deploy-Shield.sh")),
            "-n",
            "-o",
            "-t",
            str(root),
            "-w",
            str(workflow),
            "-l",
            str(config["slider-context"]),
        ]
        for key, flag in (
            ("cb-aiexclude", "-a"),
            ("cb-copilotignore", "-c"),
            ("cb-claudemd", "-d"),
            ("cb-repomemory", "-m"),
            ("cb-globalmemory", "-g"),
        ):
            if config[key]:
                argv.append(flag)
    else:
        argv = [
            manifest["python_executable"],
            str(runtime / "scripts/librarian.py"),
            "--json",
            "--repo",
            str(runtime),
        ]
    if source_identity(runtime) != manifest["sources"]:
        raise SchedulerError("Run consumer source drifted before invocation")
    log_path = _run_logged(transport, argv, home, job_id)
    return {
        "success": True,
        "schema_version": 1,
        "run_id": manifest["run_id"],
        "job_id": job_id,
        "log_path": log_path,
        "scope": job["scope"],
        "settings_source": "reviewed_manifest",
        "semantic_outcome_verified": False,
    }


def _admitted_run(manifest_path):
    path = _path(manifest_path)
    manifest = _load_owned(path, RUN_OWNER)
    _validate_manifest(manifest)
    if not isinstance(manifest.get("run_id"), str) or not HEX32.fullmatch(
        manifest["run_id"]
    ):
        raise SchedulerError("Invalid run manifest identity")
    home = _path(manifest.get("user_root"), directory=True)
    expected = _base(home) / "runs" / manifest["run_id"] / "manifest.json"
    if (
        path != expected
        or manifest.get("run_id")
        != _digest({k: v for k, v in manifest.items() if k != "run_id"})[:32]
    ):
        raise SchedulerError("Run manifest path or content drifted")
    owner = _load_owned(_base(home) / "ownership.json", OWNER)
    _validate_owner(owner, home)
    if (
        not owner["enabled"]
        or owner["run_id"] != manifest["run_id"]
        or owner["manifest_hash"] != _hash(_read(path))
        or manifest.get("user_identity") != _identity()
    ):
        raise SchedulerError("Run admission inactive or manifest drifted")
    runtime = _path(manifest.get("runtime"), directory=True)
    root = _path(manifest.get("root"), directory=True)
    if source_identity(runtime) != manifest.get("sources"):
        raise SchedulerError("Run consumer source drifted; reviewed apply required")
    workflow = path.parent / "workflow.json"
    if (
        _hash(_read(workflow)) != owner["workflow_hash"]
        or _parse(_read(workflow)) != manifest["config"]
    ):
        raise SchedulerError("Frozen workflow payload drifted")
    return manifest, home, runtime, root, workflow


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=("run",))
    parser.add_argument("--manifest", required=True)
    parser.add_argument("--job", required=True)
    args = parser.parse_args(argv)
    try:
        result = run_manifest(args.manifest, args.job)
        sys.stdout.buffer.write(_encoded(result))
        return 0
    except (SchedulerError, OSError, ValueError) as exc:
        sys.stdout.buffer.write(
            _encoded({"success": False, "state": "refused", "error": str(exc)})
        )
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
