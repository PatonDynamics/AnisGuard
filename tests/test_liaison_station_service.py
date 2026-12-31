"""Exact user-service ownership and real isolated worker startup regressions."""

from __future__ import annotations

import json
import os
import shutil
import socket
import subprocess
import sys
from pathlib import Path

import pytest

from anisguard.liaison import liaison_station as station
from anisguard.liaison import liaison_station_service as service
from anisguard.paths import REPO_ROOT


class Manager:
    def __init__(self, directory):
        self.directory = directory
        self.loaded = False
        self.active = False
        self.commands = []
        self.failure = None
        self.drop_ins = ""
        self.main_pid = "101"
        self.needs_reload = "no"
        self.exec_stop = ""

    def available(self, name):
        return name == "systemctl"

    def run(self, argv, input=None):
        self.commands.append(argv)
        arguments = argv[2:]
        if arguments == ["show", "--property=UnitPath", "--value"]:
            output = str(self.directory)
        elif arguments[0] == "show":
            unit = arguments[1]
            linked = self.directory / "default.target.wants" / unit
            data = {
                "LoadState": "loaded" if self.loaded else "not-found",
                "FragmentPath": str(self.directory / unit) if self.loaded else "",
                "DropInPaths": self.drop_ins,
                "UnitFileState": "enabled"
                if linked.is_symlink()
                else "disabled"
                if self.loaded
                else "",
                "ActiveState": "active" if self.active else "inactive",
                "MainPID": self.main_pid if self.active else "0",
                "Transient": "no",
                "NeedDaemonReload": self.needs_reload,
                "ExecStop": self.exec_stop,
            }
            output = "\n".join(key + "=" + value for key, value in data.items())
        elif arguments[0] == self.failure:
            self.failure = None
            return subprocess.CompletedProcess(argv, 1, "", "injected failure")
        elif arguments == ["daemon-reload"]:
            self.loaded = bool(list(self.directory.glob("*.service")))
            output = ""
        elif arguments[0] == "start":
            self.active = True
            output = ""
        elif arguments[0] == "stop":
            self.active = False
            output = ""
        else:
            raise AssertionError(argv)
        return subprocess.CompletedProcess(argv, 0, output, "")


@pytest.fixture
def registration(tmp_path, monkeypatch):
    for name in ("XDG_CONFIG_HOME", "CODEX_HOME", "ANISGUARD_STATE_ROOT"):
        monkeypatch.delenv(name, raising=False)
    repo = tmp_path / "repository"
    repo.mkdir()
    source = REPO_ROOT
    for name in service.SOURCES:
        dest = repo / name
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source / name, dest)
    binary = repo / "inert-codex"
    binary.write_text('#!/bin/sh\necho invoked >> "$(dirname "$0")/turns"\n')
    binary.chmod(0o700)
    home = tmp_path / "home"
    home.mkdir()
    directory = home / ".config/systemd/user"
    manager = Manager(directory)
    managed = service.UserService(repo, _transport=manager, _user_home=home)
    monkeypatch.setattr(
        service,
        "_process_argv",
        lambda pid: (
            b"\0".join(
                os.fsencode(arg)
                for arg in json.loads(managed.registration.read_text())["argv"]
            )
            + b"\0"
        ),
    )
    return managed, binary, manager


def install(registration):
    managed, binary, _ = registration
    preview = managed.preview("install", codex_path=str(binary))
    return managed.apply("install", preview["preview_id"], codex_path=str(binary))


def test_preview_has_no_writes_and_binds_exact_worker(registration):
    managed, binary, manager = registration
    preview = managed.preview("install", codex_path=str(binary))
    assert not managed.base.exists()
    assert not managed.directory.exists()
    assert preview["binding"]["codex"] == str(binary)
    assert preview["binding"]["python"] == str(Path(sys.executable).resolve())
    assert (
        str(managed.repo / "anisguard/liaison/liaison_station.py")
        in preview["binding"]["hashes"]
    )
    assert (
        str(managed.repo / "anisguard/liaison/liaison_antigravity.py")
        in preview["binding"]["hashes"]
    )
    assert "Type=notify" in preview["unit_text"]
    assert "RestartPreventExitStatus=78" in preview["unit_text"]
    assert all(command[2] == "show" for command in manager.commands)


def test_install_disable_and_reinstall_preserve_receipts(registration):
    managed, binary, manager = registration
    installed = install(registration)
    assert installed["installed"] and installed["enabled"]
    assert installed["manager"]["ActiveState"] == "active"
    unit = managed.target.read_bytes()
    preview = managed.preview("disable")
    disabled = managed.apply("disable", preview["preview_id"])
    assert not disabled["installed"] and not disabled["enabled"]
    assert not manager.active
    assert managed.registration.exists()
    receipt = json.loads(Path(disabled["receipt_path"]).read_text())
    assert receipt["state"] == "applied"
    assert receipt["plan"]["before"]["unit"]["sha256"]
    assert receipt["plan"]["before"]["unit"]["base64"]
    installed_again = install(registration)
    assert managed.target.read_bytes() == unit
    assert Path(installed["receipt_path"]).exists()
    assert Path(installed_again["receipt_path"]).exists()
    assert not (managed.repo / "turns").exists()


def test_source_drift_refuses_stale_install_preview_but_allows_disable(registration):
    managed, binary, _ = registration
    preview = managed.preview("install", codex_path=str(binary))
    with (managed.repo / "anisguard/liaison/liaison_station.py").open("a") as stream:
        stream.write("\n# changed\n")
    with pytest.raises(service.ServiceError, match="preview"):
        managed.apply("install", preview["preview_id"], codex_path=str(binary))
    assert not managed.target.exists()
    install(registration)
    binary.write_text(binary.read_text() + "# update\n")
    preview = managed.preview("disable")
    assert managed.apply("disable", preview["preview_id"])["enabled"] is False


@pytest.mark.parametrize(
    "target", ["unit", "link", "registration", "parent-link", "hard-link"]
)
def test_unknown_and_drifted_objects_preserved(registration, target, tmp_path):
    managed, _, _ = registration
    install(registration)
    if target == "unit":
        managed.target.write_text("owner content\n")
    elif target == "link":
        managed.link.unlink()
        managed.link.write_text("owner link substitute")
    elif target == "registration":
        managed.registration.write_text("{}")
    elif target == "parent-link":
        managed.link.unlink()
        managed.link.parent.rmdir()
        destination = tmp_path / "foreign"
        destination.mkdir()
        managed.link.parent.symlink_to(destination, target_is_directory=True)
    else:
        os.link(managed.target, tmp_path / "second-link")
    with pytest.raises(ValueError):
        managed.preview("disable")
    assert managed.target.exists()


def test_foreign_dropins_and_extra_enablement_are_preserved(registration):
    managed, _, manager = registration
    install(registration)
    manager.drop_ins = "/owner/override.conf"
    with pytest.raises(service.ServiceError, match="overridden"):
        managed.preview("disable")
    manager.drop_ins = ""
    foreign = managed.directory / "custom.target.wants" / managed.unit
    foreign.parent.mkdir()
    foreign.symlink_to(managed.target)
    with pytest.raises(service.ServiceError, match="Additional"):
        managed.preview("disable")
    assert manager.active and foreign.is_symlink()


def test_disable_refuses_drifted_cached_commands_and_foreign_main_pid(
    registration, monkeypatch
):
    managed, _, manager = registration
    install(registration)
    manager.needs_reload = "yes"
    with pytest.raises(service.ServiceError, match="differs from disk"):
        managed.preview("disable")
    manager.needs_reload = "no"
    manager.exec_stop = "foreign stop command"
    with pytest.raises(service.ServiceError, match="overridden"):
        managed.preview("disable")
    manager.exec_stop = ""
    monkeypatch.setattr(service, "_process_argv", lambda pid: b"foreign\0")
    with pytest.raises(service.ServiceError, match="reviewed command"):
        managed.preview("disable")
    assert managed.target.exists() and managed.link.is_symlink() and manager.active
    assert all(command[2] != "stop" for command in manager.commands)


def test_replacement_during_detach_is_preserved_in_receipted_location(
    registration, monkeypatch
):
    managed, _, _ = registration
    install(registration)
    plan = managed.preview("disable")
    rename = os.rename

    def replace_then_rename(source, target, **kwargs):
        if (
            source == managed.unit
            and managed.target.exists()
            and not managed.link.exists()
        ):
            managed.target.write_text("foreign replacement bytes")
        rename(source, target, **kwargs)

    monkeypatch.setattr(os, "rename", replace_then_rename)
    with pytest.raises(service.ServiceError, match="recovery receipt") as failure:
        managed.apply("disable", plan["preview_id"])
    path = Path(str(failure.value).split()[-1])
    receipt = json.loads(path.read_text())
    displaced = Path(receipt["steps"][-1]["recovery_path"]) / managed.unit
    assert displaced.read_text() == "foreign replacement bytes"


def test_interrupted_install_keeps_pending_preimages_and_can_disable(registration):
    managed, binary, manager = registration
    preview = managed.preview("install", codex_path=str(binary))
    manager.failure = "daemon-reload"
    with pytest.raises(service.ServiceError, match="recovery receipt"):
        managed.apply("install", preview["preview_id"], codex_path=str(binary))
    receipts = list((managed.base / "receipts").glob("*.json"))
    receipt = json.loads(receipts[0].read_text())
    assert receipt["state"] == "failed"
    assert receipt["plan"]["before"]["unit"]["sha256"] is None
    assert receipt["steps"][-1] == {"operation": "reload-unit", "state": "pending"}
    assert managed.target.exists() and not manager.active
    preview = managed.preview("disable")
    managed.apply("disable", preview["preview_id"])
    assert not managed.target.exists()


def test_mid_apply_drift_is_preserved(registration, monkeypatch):
    managed, binary, manager = registration
    preview = managed.preview("install", codex_path=str(binary))
    original = managed._save_receipt

    def sabotage(path, receipt):
        original(path, receipt)
        if receipt["steps"] and receipt["steps"][-1] == {
            "operation": "write-unit",
            "state": "applied",
        }:
            managed.target.write_text("concurrent owner content")

    monkeypatch.setattr(managed, "_save_receipt", sabotage)
    with pytest.raises(service.ServiceError, match="recovery receipt"):
        managed.apply("install", preview["preview_id"], codex_path=str(binary))
    assert managed.target.read_text() == "concurrent owner content"
    assert not manager.active


def _gate(binding, environment):
    return subprocess.Popen(
        [
            binding["python"],
            "-I",
            "-S",
            "-B",
            "-c",
            "exec(" + repr(service.BOOTSTRAP) + ")",
            json.dumps(binding),
        ],
        env=environment,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )


@pytest.mark.parametrize(
    "changed",
    [
        "source",
        "codex",
        "repository",
        "anisguard/liaison/liaison_peerworkstation.py",
        "anisguard/liaison/liaison_peer_launch.py",
        "anisguard/liaison/liaison_peer_process.py",
    ],
)
def test_real_startup_refuses_drift_without_readiness_or_turn(registration, changed):
    managed, binary, _ = registration
    binding = managed.preview("install", codex_path=str(binary))["binding"]
    if changed == "source":
        (managed.repo / "anisguard/liaison/liaison_station.py").write_text(
            "raise RuntimeError('unreviewed')"
        )
    elif changed in {
        "anisguard/liaison/liaison_peerworkstation.py",
        "anisguard/liaison/liaison_peer_launch.py",
        "anisguard/liaison/liaison_peer_process.py",
    }:
        (managed.repo / changed).write_text("raise RuntimeError('unreviewed')")
    elif changed == "codex":
        binary.write_text("#!/bin/sh\nexit 0\n")
    else:
        binding["repository_identity"][1] += 1
    process = _gate(binding, dict(os.environ))
    _, error = process.communicate(timeout=5)
    assert process.returncode == 78, error
    assert b"binding drift refused" in error
    assert not (managed.repo / "turns").exists()


def test_real_worker_notifies_after_lease_and_remains_idle(registration, tmp_path):
    managed, binary, _ = registration
    binding = managed.preview("install", codex_path=str(binary))["binding"]
    (managed.repo / "fcntl.py").write_text("raise RuntimeError('unexpected import')")
    notify = tmp_path / "notify.socket"
    with socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM) as channel:
        channel.bind(str(notify))
        channel.settimeout(5)
        process = _gate(
            binding,
            {**os.environ, "NOTIFY_SOCKET": str(notify), "PYTHONPATH": "/foreign"},
        )
        try:
            assert channel.recv(4096) == b"READY=1"
            with station._lock(managed.repo, station.WORKER_LOCK, create=False) as held:
                assert held is False
            with pytest.raises(subprocess.TimeoutExpired):
                process.wait(timeout=0.15)
            assert not (managed.repo / "turns").exists()
            assert not (managed.repo / station.STATE_RELATIVE).exists()
        finally:
            process.terminate()
            process.communicate(timeout=5)


def test_ready_callback_waits_for_executable_binding(registration, monkeypatch):
    managed, _, _ = registration
    ready = []

    def refuse(_):
        raise station.StationError("binding unavailable")

    monkeypatch.setattr(station.host, "executable_binding", refuse)
    with pytest.raises(station.StationError, match="binding unavailable"):
        station.serve(managed.repo, _on_ready=ready.append)
    assert ready == []


@pytest.mark.parametrize("orphan", [True, False])
def test_ready_callback_refuses_corrupt_or_orphaned_station_state(registration, orphan):
    managed, binary, _ = registration
    path = managed.repo / station.STATE_RELATIVE
    path.parent.mkdir(parents=True)
    ready = []
    if orphan:
        path.write_text(json.dumps(station._new_state(managed.repo)))
        error = "lock is absent"
    else:
        with station._lock(managed.repo, station.STATE_LOCK, create=True):
            path.write_text("broken json")
        error = "Invalid JSON"
    with pytest.raises(ValueError, match=error):
        station.serve(managed.repo, codex_path=str(binary), _on_ready=ready.append)
    assert ready == []
