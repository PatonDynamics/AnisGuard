"""Optional, receipt-bound Linux user supervision for one Liaison station.

Installation enables the station at the user manager's default target. Objective
approval remains in the station and host journals. A user manager's lifetime is
controlled by the operating system. This module never changes login or linger.
"""

from __future__ import annotations

import argparse
import base64
import os
import stat
import sys
import uuid
from contextlib import contextmanager
from pathlib import Path
from typing import Any

if __package__ in (None, ""):
    import sys as _sys
    from pathlib import Path as _Path

    _sys.path.insert(0, str(_Path(__file__).resolve().parents[2]))

import liaison
from anisguard.liaison import liaison_host as host
from anisguard.liaison import liaison_station as station
from anisguard.platform import deployment_transaction as files
from anisguard.platform import scheduler_transaction as scheduler

OWNER = "anisguard-liaison-station-service-v1"
BASE = ".agents/working/liaison-station-service-v1"
SOURCES = (
    "anisguard/paths.py",
    "anisguard/platform/deployment_transaction.py",
    "anisguard/core/storage_layout.py",
    "working_set.py",
    "liaison.py",
    "anisguard/liaison/liaison_host.py",
    "anisguard/liaison/liaison_adapter.py",
    "anisguard/platform/antigravity_cli.py",
    "anisguard/liaison/liaison_antigravity.py",
    "anisguard/liaison/liaison_peer_process.py",
    "anisguard/liaison/liaison_peer_launch.py",
    "anisguard/liaison/liaison_peerworkstation.py",
    "anisguard/liaison/liaison_station.py",
)
PROPERTIES = (
    "LoadState",
    "FragmentPath",
    "DropInPaths",
    "UnitFileState",
    "ActiveState",
    "MainPID",
    "Transient",
    "NeedDaemonReload",
)
STOP_PROPERTIES = ("ExecStop", "ExecStopPost")
_AUDIT_FIELDS = {
    "repo_scope",
    "objective_id",
    "objective_sha256",
    "request_id",
    "result_sha256",
}
_MAX_AUDIT_REQUEST_BYTES = 8192
# The verified gate lives in the unit itself, so a changed repository script
# cannot skip the startup check. Execute the exact checked source bytes and
# avoid adding the checkout to Python's search path for other imports.
BOOTSTRAP = """import hashlib, importlib.util, json, os, pathlib, socket, stat, sys, types
b = json.loads(sys.argv[1])
def require(matches):
    if not matches:
        raise ValueError("Liaison service binding differs")
try:
    repo = pathlib.Path(b["repo_scope"])
    require(str(repo.resolve(strict=True)) == str(repo))
    info = repo.stat()
    require([info.st_dev, info.st_ino] == b["repository_identity"])
    require(os.getuid() == b["uid"])
    require(str(pathlib.Path(sys.executable).resolve()) == b["python"])
    sources = {}
    for name, digest in b["hashes"].items():
        path = pathlib.Path(name)
        require(str(path.resolve(strict=True)) == name)
        actual = hashlib.sha256()
        descriptor = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        with os.fdopen(descriptor, "rb") as source:
            require(stat.S_ISREG(os.fstat(source.fileno()).st_mode))
            if name in b["sources"]:
                data = source.read(16777217)
                require(len(data) <= 16777216)
                actual.update(data)
                sources[name] = data
            else:
                total = 0
                while chunk := source.read(1048576):
                    total += len(chunk)
                    require(total <= 536870912)
                    actual.update(chunk)
        require(actual.hexdigest() == digest)
except (OSError, ValueError):
    print("Liaison service binding drift refused", file=sys.stderr)
    raise SystemExit(78)
os.chdir(repo)
for name in b["sources"]:
    path = pathlib.Path(name)
    parts = path.parts
    if "anisguard" in parts:
        idx = len(parts) - 1 - parts[::-1].index("anisguard")
        dotted = ".".join((*parts[idx:-1], path.stem))
    else:
        dotted = path.stem
    segs = dotted.split(".")
    for depth in range(1, len(segs)):
        pkg_name = ".".join(segs[:depth])
        if pkg_name not in sys.modules:
            pkg = types.ModuleType(pkg_name)
            pkg.__path__ = []
            sys.modules[pkg_name] = pkg
            if depth > 1:
                setattr(sys.modules[".".join(segs[:depth - 1])], segs[depth - 1], pkg)
    spec = importlib.util.spec_from_file_location(dotted, name)
    module = importlib.util.module_from_spec(spec)
    sys.modules[dotted] = module
    if len(segs) > 1:
        setattr(sys.modules[".".join(segs[:-1])], segs[-1], module)
    exec(compile(sources[name], name, "exec"), module.__dict__)
def ready(executable):
    if (executable["codex_executable"] != b["codex"] or
            executable["codex_executable_sha256"] != b["hashes"][b["codex"]]):
        print("Liaison service Codex binding drift refused", file=sys.stderr)
        raise SystemExit(78)
    address = os.environ.pop("NOTIFY_SOCKET")
    if address.startswith("@"):
        address = "\\0" + address[1:]
    with socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM) as channel:
        channel.connect(address)
        channel.sendall(b"READY=1")
sys.modules["anisguard.liaison.liaison_station"].serve(repo, codex_path=b["codex"], _on_ready=ready)
"""


class ServiceError(ValueError):
    """Unknown ownership, drift, or a partially applied service operation."""


def _digest(value):
    return liaison._sha(liaison._json(value))


def _file_image(raw):
    if raw is None:
        return {"sha256": None, "mode": None, "base64": None}
    return {
        "sha256": liaison._sha(raw),
        "mode": 0o600,
        "base64": base64.b64encode(raw).decode(),
    }


def _owned(path):
    raw = scheduler._read(path)
    marker = ('{"generated_by":"' + OWNER + '",\n').encode()
    if not raw.startswith(marker):
        raise ServiceError("Unknown service ownership preserved")
    data = liaison._parse_json(raw)
    if not isinstance(data, dict) or data.get("generated_by") != OWNER:
        raise ServiceError("Unknown service ownership preserved")
    return data


def _process_argv(pid):
    path = Path("/proc") / str(pid)
    if path.stat().st_uid != os.getuid():
        raise ServiceError("Service MainPID has a different owner; preserved")
    with (path / "cmdline").open("rb") as command_line:
        return command_line.read(64 * 1024 + 1)


@contextmanager
def _directory_fd(path):
    flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
    descriptor = os.open(path.anchor, flags)
    try:
        for component in path.parts[1:]:
            child = os.open(component, flags, dir_fd=descriptor)
            os.close(descriptor)
            descriptor = child
        yield descriptor
    finally:
        os.close(descriptor)


def _detach(path, expected, recovery):
    """Rename aside first so a concurrent replacement's bytes survive."""
    flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
    with _directory_fd(path.parent) as parent:
        os.mkdir(recovery, mode=0o700, dir_fd=parent)
        displaced = os.open(recovery, flags | os.O_DIRECTORY, dir_fd=parent)
        try:
            os.rename(path.name, path.name, src_dir_fd=parent, dst_dir_fd=displaced)
            if isinstance(expected, str):
                observed = os.readlink(path.name, dir_fd=displaced)
            else:
                descriptor = os.open(path.name, flags, dir_fd=displaced)
                with os.fdopen(descriptor, "rb") as stream:
                    info = os.fstat(stream.fileno())
                    if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
                        raise ServiceError("Displaced service is not a regular file")
                    data = stream.read(scheduler.MAX_BYTES + 1)
                observed = {**_file_image(data), "mode": stat.S_IMODE(info.st_mode)}
            if observed != expected:
                raise ServiceError("Displaced service differs from reviewed preimage")
            os.unlink(path.name, dir_fd=displaced)
            os.fsync(displaced)
        except (ValueError, OSError) as exc:
            raise ServiceError(
                f"Service detach needs recovery review at {path.parent / recovery}"
            ) from exc
        finally:
            os.close(displaced)
        os.rmdir(recovery, dir_fd=parent)
        os.fsync(parent)


def _binding(repo, codex_path):
    executable = host.executable_binding(codex_path)
    python = Path(sys.executable).resolve(strict=True)
    python_binding = host.executable_binding(str(python))
    info = repo.stat()
    hashes = {
        str(repo / name): liaison._sha(
            liaison._read(files.safe(repo / name), liaison.MAX_SOURCE_BYTES)
        )
        for name in SOURCES
    }
    hashes[str(python)] = python_binding["codex_executable_sha256"]
    hashes[executable["codex_executable"]] = executable["codex_executable_sha256"]
    environment = {"HOME": _account_home()}
    for name in ("CODEX_HOME", "ANISGUARD_STATE_ROOT"):
        if name in os.environ:
            value = os.environ[name]
            if not value or not Path(value).is_absolute():
                raise ServiceError(f"{name} must be an explicit absolute path")
            environment[name] = str(files.safe(value))
    return {
        "repo_scope": str(repo),
        "repository_identity": [info.st_dev, info.st_ino],
        "uid": os.getuid(),
        "python": str(python),
        "codex": executable["codex_executable"],
        "sources": [str(repo / name) for name in SOURCES],
        "hashes": hashes,
        "environment": environment,
    }


def _account_home():
    import pwd

    return pwd.getpwuid(os.getuid()).pw_dir


def worker_argv(binding):
    return [
        binding["python"],
        "-I",
        "-S",
        "-B",
        "-c",
        "exec(" + repr(BOOTSTRAP) + ")",
        liaison._json(binding).decode(),
    ]


def render_unit(binding):
    """Render the exact reviewed command and its immutable startup checks."""
    lines = [
        "# " + OWNER,
        "[Unit]",
        "Description=AnisGuard repository Liaison station",
        "StartLimitIntervalSec=60",
        "StartLimitBurst=3",
        "[Service]",
        "Type=notify",
        "NotifyAccess=main",
        "ExecStart="
        + " ".join(scheduler._unit_argument(arg) for arg in worker_argv(binding)),
        "Restart=on-failure",
        "RestartSec=2",
        "RestartPreventExitStatus=78",
        "TimeoutStartSec=12",
        "TimeoutStopSec=10",
        "KillMode=control-group",
        "UMask=0077",
        "StandardOutput=null",
        "StandardError=journal",
    ]
    # Environment= does not perform shell-style dollar substitution.
    for name, value in sorted(binding["environment"].items()):
        argument = scheduler._unit_argument(name + "=" + value).replace("$$", "$")
        lines.append("Environment=" + argument)
    unset = {"CODEX_HOME", "ANISGUARD_STATE_ROOT"} - set(binding["environment"])
    if unset:
        lines.append("UnsetEnvironment=" + " ".join(sorted(unset)))
    lines.extend(("[Install]", "WantedBy=default.target"))
    return ("\n".join(lines) + "\n").encode()


class UserService:
    """One exact repository registration and its bounded user-manager transport."""

    def __init__(self, repo_scope, *, _transport=None, _user_home=None):
        if sys.platform != "linux":
            raise ServiceError("Liaison user supervision requires Linux systemd")
        self.repo = liaison._repo(repo_scope)
        self.transport = _transport or scheduler.LinuxTransport()
        if not self.transport.available("systemctl"):
            raise ServiceError("Local systemctl is unavailable")
        home = _user_home or _account_home()
        self.home = scheduler._path(home, directory=True)
        self.unit = "anisguard-liaison-" + _digest(str(self.repo))[:20] + ".service"
        config = Path(os.environ.get("XDG_CONFIG_HOME", self.home / ".config"))
        self.directory = scheduler._path(config / "systemd/user")
        paths = self._call(["show", "--property=UnitPath", "--value"]).stdout
        if str(self.directory) not in paths.strip().split(" "):
            raise ServiceError(
                "Selected configuration directory is absent from user manager UnitPath"
            )
        self.target = self.directory / self.unit
        self.link = self.directory / "default.target.wants" / self.unit
        self.base = scheduler._path(self.repo / BASE)
        self.registration = self.base / "registration.json"

    def _call(self, argv):
        result = scheduler._call(self.transport, ["systemctl", "--user", *argv])
        if result.returncode:
            raise ServiceError(
                f"systemctl --user {argv[0]} failed ({result.returncode})"
            )
        return result

    def _status(self):
        result = scheduler._call(
            self.transport,
            [
                "systemctl",
                "--user",
                "show",
                self.unit,
                "--property=" + ",".join(PROPERTIES + STOP_PROPERTIES),
            ],
        )
        status = dict(
            line.split("=", 1) for line in result.stdout.splitlines() if "=" in line
        )
        if not set(PROPERTIES) <= set(status):
            raise ServiceError("Incomplete user service inspection")
        if result.returncode and status["LoadState"] != "not-found":
            raise ServiceError("User manager service inspection failed")
        if (
            status["LoadState"] not in {"loaded", "not-found"}
            or status["FragmentPath"] not in {"", str(self.target)}
            or status["DropInPaths"]
            or any(status.get(key) for key in STOP_PROPERTIES)
            or status["Transient"] != "no"
            or status["UnitFileState"] not in {"", "not-found", "disabled", "enabled"}
            or status["ActiveState"]
            not in {"active", "inactive", "failed", "activating", "deactivating"}
        ):
            raise ServiceError("Foreign, masked or overridden user service preserved")
        return {key: status[key] for key in PROPERTIES}

    def _snapshot(self):
        target = scheduler._file(self.target)
        registration = scheduler._file(self.registration)
        scheduler._path(self.link.parent)
        # Only the one reviewed enablement link is managed. Other target links
        # imply additional owner intent and make automatic detachment ambiguous.
        links = list(self.directory.glob("*.*" + "/" + self.unit))
        if any(path != self.link for path in links):
            raise ServiceError("Additional user service target links preserved")
        link = None
        if os.path.lexists(self.link):
            if not self.link.is_symlink() or os.readlink(self.link) != str(self.target):
                raise ServiceError("Unknown service enablement object preserved")
            link = str(self.target)
        owned = None
        if registration["sha256"] is not None:
            owned = _owned(self.registration)
            if (
                set(owned)
                != {
                    "generated_by",
                    "repo_scope",
                    "unit_path",
                    "binding",
                    "argv",
                    "unit_sha256",
                    "unit_text",
                }
                or owned["repo_scope"] != str(self.repo)
                or owned["unit_path"] != str(self.target)
                or registration["mode"] != 0o600
                or not isinstance(owned["unit_text"], str)
                or not isinstance(owned["argv"], list)
                or not all(isinstance(arg, str) for arg in owned["argv"])
                or not owned["unit_text"].startswith("# " + OWNER + "\n")
                or liaison._sha(owned["unit_text"].encode()) != owned["unit_sha256"]
            ):
                raise ServiceError("Service registration receipt is inconsistent")
        if target["sha256"] is not None and (
            owned is None
            or target["sha256"] != owned["unit_sha256"]
            or target["mode"] != 0o600
        ):
            raise ServiceError("Service unit ownership or bytes drifted; preserved")
        if link and owned is None:
            raise ServiceError("Unreceipted service enablement link preserved")
        status = self._status()
        if target["sha256"] is None and status["ActiveState"] != "inactive":
            raise ServiceError("Unbound active user service preserved")
        return {
            "unit": target,
            "registration": registration,
            "link": link,
            "manager": status,
        }

    def _prove_running(self, status):
        if status["NeedDaemonReload"] != "no":
            raise ServiceError("Loaded user service differs from disk; preserved")
        try:
            pid = int(status["MainPID"])
            if pid <= 0:
                raise ValueError
            argv = _owned(self.registration)["argv"]
            reviewed = b"\0".join(os.fsencode(argument) for argument in argv) + b"\0"
            actual = _process_argv(pid)
        except (ValueError, OSError) as exc:
            raise ServiceError(
                "Running service identity unavailable; preserved"
            ) from exc
        if actual != reviewed:
            raise ServiceError(
                "Running service differs from reviewed command; preserved"
            )

    def _disable_worker(self, status):
        if status["LoadState"] == "loaded" and status["NeedDaemonReload"] != "no":
            raise ServiceError("Loaded user service differs from disk; preserved")
        active = status["ActiveState"]
        if active == "inactive":
            return
        if active == "failed" and status["MainPID"] == "0":
            self._call(["reset-failed", self.unit])
            return
        self._prove_running(status)
        self._call(["stop", self.unit])

    def inspect(self):
        snapshot = self._snapshot()
        return {
            "repo_scope": str(self.repo),
            "unit": self.unit,
            "unit_path": str(self.target),
            "enablement_path": str(self.link),
            "installed": snapshot["unit"]["sha256"] is not None,
            "enabled": snapshot["link"] is not None,
            "manager": snapshot["manager"],
            "registration_path": str(self.registration),
            "objective_authorization": "unchanged_station_and_host_approval_required",
            "startup_scope": "user_manager_default_target",
            "linger_modified": False,
        }

    def preview(self, action, *, codex_path=None):
        if action not in {"install", "disable"}:
            raise ServiceError("Unknown service action")
        before = self._snapshot()
        if action == "disable":
            status = before["manager"]
            if status["LoadState"] == "loaded" and status["NeedDaemonReload"] != "no":
                raise ServiceError("Loaded user service differs from disk; preserved")
            if status["ActiveState"] not in {"inactive", "failed"}:
                self._prove_running(status)
        binding = _binding(self.repo, codex_path) if action == "install" else None
        unit = render_unit(binding) if binding else None
        if unit and before["unit"]["sha256"] not in {None, liaison._sha(unit)}:
            raise ServiceError(
                "Disable the current reviewed service before replacing its binding"
            )
        plan = {
            "generated_by": OWNER,
            "action": action,
            "repo_scope": str(self.repo),
            "unit_path": str(self.target),
            "link_path": str(self.link),
            "before": before,
            "binding": binding,
            "unit_text": unit.decode() if unit else None,
            "startup_scope": "user_manager_default_target",
            "linger_modified": False,
        }
        # PID changes caused by a supervised restart do not change ownership.
        fingerprint = {
            **plan,
            "before": {
                **before,
                "manager": {
                    key: value
                    for key, value in before["manager"].items()
                    if key != "MainPID"
                },
            },
        }
        plan["preview_id"] = "service-" + _digest(fingerprint)[:32]
        return plan

    def _save_receipt(self, path, receipt):
        scheduler._write(path, liaison._owned_bytes(receipt, OWNER))
        host._sync_directory(path.parent)

    def _install_reviewed(self, plan, expected_files, verify, step):
        if plan["before"]["manager"]["ActiveState"] == "active":
            self._prove_running(plan["before"]["manager"])
        unit = plan["unit_text"].encode()
        registration = {
            "generated_by": OWNER,
            "repo_scope": str(self.repo),
            "unit_path": str(self.target),
            "binding": plan["binding"],
            "argv": worker_argv(plan["binding"]),
            "unit_sha256": liaison._sha(unit),
            "unit_text": plan["unit_text"],
        }
        raw = liaison._owned_bytes(registration, OWNER)
        if expected_files["registration"] != _file_image(raw):
            step(
                "record-binding",
                lambda: files.atomic(
                    self.registration,
                    raw,
                    pre_replace=lambda: verify(expected_files),
                ),
                registration=_file_image(raw),
            )
        if expected_files["unit"]["sha256"] is None:
            step(
                "write-unit",
                lambda: scheduler._create(self.target, unit),
                unit=_file_image(unit),
            )
        step("reload-unit", lambda: self._call(["daemon-reload"]))
        if expected_files["link"] is None:
            step(
                "enable-link",
                self._enable,
                link=str(self.target),
            )
        step("reload-enablement", lambda: self._call(["daemon-reload"]))
        current = verify(expected_files)["manager"]
        if (
            current["LoadState"] != "loaded"
            or current["FragmentPath"] != str(self.target)
            or current["NeedDaemonReload"] != "no"
            or current["UnitFileState"] != "enabled"
        ):
            raise ServiceError("Reviewed service load and enablement unconfirmed")
        if current["ActiveState"] == "active":
            self._prove_running(current)
        step("start", lambda: self._call(["start", self.unit]))
        after = verify(expected_files)
        if (
            after["manager"]["ActiveState"] != "active"
            or not after["manager"]["MainPID"].isdigit()
            or after["manager"]["MainPID"] == "0"
        ):
            raise ServiceError("Service did not reach station readiness")
        self._prove_running(after["manager"])
        return after

    def _disable_reviewed(self, receipt_path, expected_files, verify, step):
        step(
            "stop",
            lambda: self._disable_worker(verify(expected_files)["manager"]),
        )
        current = verify(expected_files)
        if current["manager"]["ActiveState"] != "inactive":
            raise ServiceError("User service stop is unconfirmed")
        displaced = ".anisguard-detached-" + receipt_path.stem
        if current["link"]:
            step(
                "detach-enablement",
                lambda: _detach(self.link, current["link"], displaced),
                recovery_path=self.link.parent / displaced,
                link=None,
            )
        if current["unit"]["sha256"] is not None:
            step(
                "detach-unit",
                lambda: _detach(self.target, current["unit"], displaced),
                recovery_path=self.target.parent / displaced,
                unit=_file_image(None),
            )
        step("reload-detachment", lambda: self._call(["daemon-reload"]))
        after = verify(expected_files)
        if after["manager"]["LoadState"] != "not-found":
            raise ServiceError("User service detachment is unconfirmed")
        return after

    def _record_failed_apply(self, receipt_path, receipt, error):
        receipt.update(
            state="failed", error=type(error).__name__, detail=str(error)[:500]
        )
        try:
            receipt["after"] = self._snapshot()
        except Exception as observed:
            receipt["observation_error"] = type(observed).__name__
        self._save_receipt(receipt_path, receipt)

    def apply(self, action, acknowledge_preview, *, codex_path=None):
        with station._lock(
            self.repo, BASE + "/transaction.lock", create=True, wait_seconds=0.1
        ) as held:
            if not held:
                raise ServiceError("Liaison service transaction is busy")
            plan = self.preview(action, codex_path=codex_path)
            if acknowledge_preview != plan["preview_id"]:
                raise ServiceError(
                    "Exact current service preview acknowledgement required"
                )
            receipts = scheduler._path(self.base / "receipts")
            if receipts.exists() and len(list(receipts.iterdir())) >= 256:
                raise ServiceError("Service receipt capacity reached; preserve history")
            receipt_path = receipts / (uuid.uuid4().hex + ".json")
            receipt = {
                "generated_by": OWNER,
                "state": "pending",
                "plan": plan,
                "steps": [],
                "after": None,
            }
            self._save_receipt(receipt_path, receipt)
            expected_files = {
                key: plan["before"][key] for key in ("unit", "registration", "link")
            }

            def verify(expected):
                observed = self._snapshot()
                if any(observed[key] != value for key, value in expected.items()):
                    raise ServiceError(
                        "Service files changed during apply; drift preserved"
                    )
                return observed

            def step(name, operation, *, recovery_path=None, **changes):
                entry = {"operation": name, "state": "pending"}
                if recovery_path is not None:
                    entry["recovery_path"] = str(recovery_path)
                receipt["steps"].append(entry)
                self._save_receipt(receipt_path, receipt)
                verify(expected_files)
                operation()
                expected_files.update(changes)
                verify(expected_files)
                receipt["steps"][-1]["state"] = "applied"
                self._save_receipt(receipt_path, receipt)

            try:
                if action == "install":
                    after = self._install_reviewed(plan, expected_files, verify, step)
                else:
                    after = self._disable_reviewed(
                        receipt_path, expected_files, verify, step
                    )
                receipt.update(state="applied", after=after)
            except Exception as exc:
                self._record_failed_apply(receipt_path, receipt, exc)
                raise ServiceError(
                    f"Service operation incomplete; recovery receipt {receipt_path}"
                ) from exc
            self._save_receipt(receipt_path, receipt)
            return {
                "state": "applied",
                "receipt_path": str(receipt_path),
                **self.inspect(),
            }

    def _enable(self):
        self.link.parent.mkdir(parents=True, exist_ok=True)
        with _directory_fd(self.link.parent) as descriptor:
            os.symlink(str(self.target), self.link.name, dir_fd=descriptor)
            os.fsync(descriptor)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "action",
        choices=(
            "inspect",
            "preview-install",
            "install",
            "preview-disable",
            "disable",
            "audit-objective",
        ),
    )
    parser.add_argument("--repo")
    parser.add_argument("--codex-path")
    parser.add_argument("--acknowledge-preview")
    parser.add_argument("--stdin-json", action="store_true")
    args = parser.parse_args(argv)
    if args.action == "audit-objective":
        if not args.stdin_json or any(
            value is not None
            for value in (args.repo, args.codex_path, args.acknowledge_preview)
        ):
            parser.error("audit-objective requires only --stdin-json")
        return _audit_stdin()
    if args.stdin_json or args.repo is None:
        parser.error("service management requires --repo")
    try:
        service = UserService(args.repo)
        if args.codex_path and args.action not in {"preview-install", "install"}:
            raise ServiceError("--codex-path applies only to install")
        if args.action == "inspect":
            result = service.inspect()
        elif args.action.startswith("preview-"):
            result = service.preview(
                args.action.removeprefix("preview-"), codex_path=args.codex_path
            )
        else:
            result = service.apply(
                args.action, args.acknowledge_preview, codex_path=args.codex_path
            )
        print(liaison._json(result).decode())
        return 0
    except (ValueError, OSError, TypeError) as exc:
        print(
            liaison._json({"error": str(exc), "automatic_retry": False}).decode(),
            file=sys.stderr,
        )
        return 2


def audit_and_apply_objective(
    repo_scope: str | Path,
    objective_id: str,
    objective_sha256: str,
    request_id: str,
    result_sha256: str,
) -> dict[str, Any]:
    """Apply a scoped Station audit without changing its service registration."""
    return station.audit_and_apply_objective(
        repo_scope, objective_id, objective_sha256, request_id, result_sha256
    )


def dialogue(repo_scope, objective_id, objective_sha256):
    """Read the scoped Station timeline without starting or opening a provider."""
    return station.dialogue(repo_scope, objective_id, objective_sha256)


def preview_candidate_reverse(
    repo_scope, objective_id, objective_sha256, request_id, request_sha256, receipt_id
):
    return station.preview_candidate_reverse(
        repo_scope,
        objective_id,
        objective_sha256,
        request_id,
        request_sha256,
        receipt_id,
    )


def reverse_candidate(
    repo_scope,
    objective_id,
    objective_sha256,
    request_id,
    request_sha256,
    receipt_id,
    acknowledge_preview_id,
):
    return station.reverse_candidate(
        repo_scope,
        objective_id,
        objective_sha256,
        request_id,
        request_sha256,
        receipt_id,
        acknowledge_preview_id,
    )


def _audit_stdin():
    try:
        raw = sys.stdin.buffer.read(_MAX_AUDIT_REQUEST_BYTES + 1)
        if len(raw) > _MAX_AUDIT_REQUEST_BYTES:
            raise station.StationError("Station audit request exceeds its byte bound")
        request = liaison._keys(
            liaison._parse_json(raw), _AUDIT_FIELDS, "station audit request"
        )
        reply = {"success": True, "audit": audit_and_apply_objective(**request)}
        outcome = 0
    except liaison.LiaisonError as exc:
        reply = {"success": False, "error": str(exc)}
        outcome = 2
    except OSError:
        reply = {"success": False, "error": "Station audit storage is unavailable"}
        outcome = 3
    print(liaison._json(reply).decode())
    return outcome


if __name__ == "__main__":
    raise SystemExit(main())
