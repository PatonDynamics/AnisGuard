"""Explicit opt-in peer launch bindings. Never discovers a profile or enables one.

Hash bindings are drift checks, not signatures or authentication. Launching a
selected package and using its selected credential require operator authorization.
"""

from __future__ import annotations

import hashlib
import os
import stat
import tempfile
from contextlib import contextmanager
from pathlib import Path

import liaison
from anisguard.liaison.liaison_peer_process import PeerProcess

ACK = "ENABLE THIS BOUND PEER WORKSTATION PROVIDER"
FIELDS = {
    "version",
    "runtime",
    "bundle",
    "settings",
    "journal",
    "runtime_root",
    "xvfb",
    "inherit_desktop_session",
    "execution_ack",
}


def _canonical(value):
    if (
        not isinstance(value, str)
        or not Path(value).is_absolute()
        or str(Path(value).resolve()) != value
    ):
        raise liaison.LiaisonError("Peer launch path must be explicit and canonical")
    return Path(value)


def _private_directory(value):
    path = _canonical(value)
    info = path.stat()
    if (
        not stat.S_ISDIR(info.st_mode)
        or info.st_uid != os.geteuid()
        or info.st_mode & 0o077
    ):
        raise liaison.LiaisonError(
            "Peer state directory must be private and owner-controlled"
        )
    return path


def _file(binding, *, limit, executable=False, allow_group_write=False):
    liaison._keys(binding, {"path", "sha256"}, "peer launch file")
    path = _canonical(binding["path"])
    if not isinstance(binding["sha256"], str) or not liaison.HASH.fullmatch(
        binding["sha256"]
    ):
        raise liaison.LiaisonError("Peer file hash required")
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    try:
        before = os.fstat(fd)
        if (
            not stat.S_ISREG(before.st_mode)
            or not 0 < before.st_size <= limit
            or before.st_uid not in {0, os.geteuid()}
            or before.st_mode & (0o002 if allow_group_write else 0o022)
            or (executable and not before.st_mode & 0o111)
        ):
            raise liaison.LiaisonError("Peer launch file is unsafe or oversized")
        digest = hashlib.sha256()
        size = 0
        while chunk := os.read(fd, 1024 * 1024):
            size += len(chunk)
            if size > limit:
                raise liaison.LiaisonError("Peer launch file grew beyond bound")
            digest.update(chunk)
        after = os.fstat(fd)
        if (
            before.st_dev,
            before.st_ino,
            before.st_size,
            before.st_mtime_ns,
            before.st_ctime_ns,
        ) != (
            after.st_dev,
            after.st_ino,
            after.st_size,
            after.st_mtime_ns,
            after.st_ctime_ns,
        ) or digest.hexdigest() != binding["sha256"]:
            raise liaison.LiaisonError("Peer launch file binding drifted")
    finally:
        os.close(fd)
    return path


def _verify_launch_files(data, journal, runtime_root, verify_settings):
    _private_directory(str(journal))
    _private_directory(str(runtime_root))
    _file(data["runtime"], limit=512 * 1024 * 1024, executable=True)
    _file(data["bundle"], limit=16 * 1024 * 1024)
    if verify_settings:
        _file(data["settings"], limit=1024 * 1024, allow_group_write=True)
    if data["xvfb"] is not None:
        _file(data["xvfb"], limit=1024 * 1024, executable=True)


def validate(value, *, verify_files=True, verify_settings=True):
    data = liaison._parse_json(
        liaison._json(
            liaison._keys(
                value,
                FIELDS
                | ({"storage_app_name"} if "storage_app_name" in value else set()),
                "peer launch binding",
            )
        )
    )
    if (
        type(data["version"]) is not int
        or data["version"] != 1
        or data["execution_ack"] != ACK
        or type(data["inherit_desktop_session"]) is not bool
    ):
        raise liaison.LiaisonError(
            "Explicit peer launch version and execution acknowledgement required"
        )
    for key in ("runtime", "bundle", "settings"):
        liaison._keys(data[key], {"path", "sha256"}, "peer file binding")
        _canonical(data[key]["path"])
        if not isinstance(data[key]["sha256"], str) or not liaison.HASH.fullmatch(
            data[key]["sha256"]
        ):
            raise liaison.LiaisonError("Peer file hash required")
    if "storage_app_name" in data and data["storage_app_name"] not in {
        "desktop",
        "Peer Workstation",
    }:
        raise liaison.LiaisonError("Unsupported storage identity")
    if not data["bundle"]["path"].endswith(".asar"):
        raise liaison.LiaisonError("A complete peer ASAR bundle is required")
    journal = _canonical(data["journal"])
    runtime_root = _canonical(data["runtime_root"])
    profile = Path(data["settings"]["path"]).parent
    paths = [journal, runtime_root, profile]
    if any(
        a == b or a in b.parents or b in a.parents
        for index, a in enumerate(paths)
        for b in paths[index + 1 :]
    ):
        raise liaison.LiaisonError("Peer state and source profile must be separate")
    if data["xvfb"] is not None:
        liaison._keys(data["xvfb"], {"path", "sha256"}, "xvfb binding")
        _canonical(data["xvfb"]["path"])
        if not isinstance(data["xvfb"]["sha256"], str) or not liaison.HASH.fullmatch(
            data["xvfb"]["sha256"]
        ):
            raise liaison.LiaisonError("Xvfb launcher hash required")
    if verify_files:
        _verify_launch_files(data, journal, runtime_root, verify_settings)
    return data


@contextmanager
def connect(envelope, *, recovery=False):
    binding = validate(
        envelope["executable"]["launch_binding"], verify_settings=not recovery
    )
    # A fresh runtime directory per connection, stable durable peer journal.
    # Preserve runtime evidence rather than automatically deleting it after failure.
    folder = Path(tempfile.mkdtemp(prefix="peer-", dir=binding["runtime_root"]))
    home = folder / "home"
    home.mkdir(mode=0o700)
    settings = binding["settings"]["path"]
    if recovery:
        # Read/cancel control needs neither a profile nor a credential decoder.
        placeholder = folder / "recovery-profile"
        placeholder.mkdir(mode=0o700)
        settings = str(placeholder / "unused.json")
    command = [
        binding["runtime"]["path"],
        binding["bundle"]["path"],
        "--journal",
        binding["journal"],
        "--settings",
        settings,
        "--user-data",
        str(folder / "electron"),
    ]
    if not recovery:
        command.extend(
            [
                "--settings-sha256",
                binding["settings"]["sha256"],
                *(
                    ["--storage-app-name", binding["storage_app_name"]]
                    if "storage_app_name" in binding
                    else []
                ),
                "--enable-provider-execution",
            ]
        )
    environment = {
        "PATH": "/usr/bin:/bin",
        "HOME": str(home),
        "XDG_CONFIG_HOME": str(home / "config"),
        "XDG_CACHE_HOME": str(home / "cache"),
    }
    if binding["inherit_desktop_session"]:
        keys = (
            ("DISPLAY", "XAUTHORITY")
            if recovery
            else (
                "DISPLAY",
                "XAUTHORITY",
                "DBUS_SESSION_BUS_ADDRESS",
                "XDG_CURRENT_DESKTOP",
                "DESKTOP_SESSION",
                "XDG_SESSION_DESKTOP",
            )
        )
        for key in keys:
            if key in os.environ:
                environment[key] = os.environ[key]
    if binding["xvfb"] is not None:
        command = [binding["xvfb"]["path"], "-a", *command]
    with PeerProcess(
        command,
        cwd=folder,
        environment=environment,
        timeout=min(125, envelope["timeout_seconds"] + 5),
    ) as peer:
        yield peer
