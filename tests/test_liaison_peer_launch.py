"""Synthetic launcher binding and drift tests; no credentials or provider calls."""

import copy
import hashlib

import pytest

import liaison
from anisguard.liaison import liaison_peer_launch as launch
from anisguard.liaison import liaison_peerworkstation as adapter
from tests.test_liaison_peerworkstation import prepared as peer_prepared

prepared = peer_prepared


def binding(tmp_path):
    profile = tmp_path / "profile"
    profile.mkdir()
    journal = tmp_path / "journal"
    journal.mkdir(mode=0o700)
    runtimes = tmp_path / "runtimes"
    runtimes.mkdir(mode=0o700)

    def file(name, content, executable=False):
        p = tmp_path / name
        p.write_bytes(content)
        p.chmod(0o600)
        if executable:
            p.chmod(0o700)
        return {"path": str(p), "sha256": hashlib.sha256(content).hexdigest()}

    return {
        "version": 1,
        "runtime": file("runtime", b"inert executable fixture", True),
        "bundle": file("peer.asar", b"inert bundle fixture"),
        "settings": file("profile/config.json", b"{}"),
        "journal": str(journal),
        "runtime_root": str(runtimes),
        "xvfb": None,
        "inherit_desktop_session": False,
        "execution_ack": launch.ACK,
    }


def test_explicit_ack_hashes_and_separate_private_state(tmp_path):
    value = binding(tmp_path)
    assert launch.validate(value) == value
    for key, replacement in [
        ("execution_ack", ""),
        ("inherit_desktop_session", "yes"),
        ("journal", value["runtime_root"]),
    ]:
        bad = copy.deepcopy(value)
        bad[key] = replacement
        with pytest.raises(liaison.LiaisonError):
            launch.validate(bad)
    (tmp_path / "runtime").write_bytes(b"changed")
    with pytest.raises(liaison.LiaisonError, match="drifted"):
        launch.validate(value)


def test_binding_drift_refused_before_adapter_reservation(prepared):
    repo, packet = prepared
    value = binding(repo)
    request = {key: packet["envelope"][key] for key in adapter.REQUEST_FIELDS}
    packet = adapter.prepare(repo, request, launch_binding=value)
    (repo / "profile/config.json").write_text('{"changed":true}')
    with pytest.raises(liaison.LiaisonError, match="drifted"):
        adapter.start(repo, packet, packet["preview"]["preview_id"])
    assert not (repo / adapter.JOURNAL_RELATIVE).exists()


def test_recovery_binding_does_not_require_source_profile_file(tmp_path):
    value = binding(tmp_path)
    (tmp_path / "profile/config.json").unlink()
    assert launch.validate(value, verify_settings=False) == value
    with pytest.raises(OSError):
        launch.validate(value)


def test_symlinks_and_nonprivate_runtime_directories_refused(tmp_path):
    value = binding(tmp_path)
    (tmp_path / "runtimes").chmod(0o755)
    with pytest.raises(liaison.LiaisonError, match="private"):
        launch.validate(value)
    (tmp_path / "runtimes").chmod(0o700)
    (tmp_path / "alias").symlink_to(tmp_path / "runtime")
    value["runtime"]["path"] = str(tmp_path / "alias")
    with pytest.raises(liaison.LiaisonError, match="canonical"):
        launch.validate(value)


def test_desktop_recovery_keeps_display_but_not_credential_session(
    tmp_path, monkeypatch
):
    value = binding(tmp_path)
    value["inherit_desktop_session"] = True
    monkeypatch.setenv("DISPLAY", ":fixture")
    monkeypatch.setenv("XAUTHORITY", "/fixture/authority")
    monkeypatch.setenv("DBUS_SESSION_BUS_ADDRESS", "fixture-session")
    observed = []

    class Capture:
        def __init__(self, command, **kwargs):
            observed.append((command, kwargs))

        def __enter__(self):
            return self

        def __exit__(self, *args):
            pass

    monkeypatch.setattr(launch, "PeerProcess", Capture)
    (tmp_path / "profile/config.json").unlink()
    with launch.connect(
        {"executable": {"launch_binding": value}, "timeout_seconds": 5}, recovery=True
    ):
        pass
    command, kwargs = observed[0]
    assert kwargs["environment"]["DISPLAY"] == ":fixture"
    assert kwargs["environment"]["XAUTHORITY"] == "/fixture/authority"
    assert "DBUS_SESSION_BUS_ADDRESS" not in kwargs["environment"]
    assert "--enable-provider-execution" not in command
    assert "--settings-sha256" not in command
    assert value["settings"]["path"] not in command
