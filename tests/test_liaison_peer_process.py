"""Local protocol tests; opt-in actual Electron uses fake providers only."""

import hashlib
import json
import os
import shutil
import subprocess
import sys
from contextlib import contextmanager
from pathlib import Path

import pytest

from anisguard.liaison import liaison_peer_launch as launch_binding
from anisguard.liaison import liaison_peer_process as transport
from anisguard.liaison import liaison_peerworkstation as adapter
from tests.test_liaison_peerworkstation import prepared as peer_prepared

prepared = peer_prepared


def launch(tmp_path, code, timeout=1):
    return transport.PeerProcess(
        [sys.executable, "-c", code], cwd=tmp_path, environment={}, timeout=timeout
    )


def test_bounded_chromium_diagnostic_before_valid_json(tmp_path):
    with launch(
        tmp_path,
        "import sys,json;"
        "print('[123:1113/114148.123:ERROR:dbus.cc:1] inert fixture');"
        "m=json.loads(input());"
        "print(json.dumps({'version':1,'ok':True,'record':m}))",
    ) as peer:
        assert peer.request({"test": "value"})["record"] == {"test": "value"}
        assert peer.diagnostics > 0


@pytest.mark.parametrize(
    "code",
    [
        "input();print('unexpected prose')",
        "input();print('x'*300000)",
        "input();__import__('time').sleep(2)",
        "input();__import__('os')._exit(0)",
    ],
)
def test_invalid_lost_oversized_and_timeout_fail_without_retry(tmp_path, code):
    with launch(tmp_path, code, timeout=0.1) as peer:
        with pytest.raises(transport.PeerProcessError):
            peer.request({"operation": "get"})


def test_blocked_input_delivery_times_out(tmp_path):
    with launch(tmp_path, "__import__('time').sleep(3)", timeout=0.1) as peer:
        with pytest.raises(transport.PeerProcessError, match="timed out"):
            peer.request({"input": "x" * 90000})


@pytest.mark.skipif(
    not os.environ.get("PEERWORKSTATION_ELECTRON_FIXTURE_BUILD"),
    reason="actual Electron fake-provider lane requires explicit fixture build",
)
@pytest.mark.parametrize("package_mode", ["source", "asar", "bound-asar"])
def test_actual_electron_adapter_round_trip_with_fake_provider(
    prepared, monkeypatch, package_mode
):
    repo, packet = prepared
    build = Path(os.environ["PEERWORKSTATION_ELECTRON_FIXTURE_BUILD"]).resolve()
    pleb = Path(os.environ["PEERWORKSTATION_FIXTURE_REPO"]).resolve()
    root = repo / "isolated-peer"
    root.mkdir()
    home = root / "home"
    home.mkdir()
    profile = root / "profile"
    profile.mkdir()
    settings = profile / "config.json"
    settings.write_text(
        json.dumps(
            {
                "settings": {
                    "model": "deepseek-flash",
                    "providerProfile": "deepseek-chat",
                    "apiUrl": "https://api.deepseek.com",
                },
                "encryptedSecrets": {"apiKey": "Zml4dHVyZS1jaXBoZXJ0ZXh0"},
            }
        )
    )
    entry = pleb / "apps/desktop/tests/fixtures/liaison-peer-electron.cjs"
    selected_build = build
    if package_mode in {"asar", "bound-asar"}:
        stage = root / "package"
        (stage / "main").mkdir(parents=True)
        for name in ("journal", "worker", "provider", "headless"):
            shutil.copyfile(
                build / f"liaison-peer-{name}.js",
                stage / "main" / f"liaison-peer-{name}.js",
            )
        shutil.copyfile(entry, stage / "fixture.cjs")
        (stage / "package.json").write_text(
            json.dumps(
                {
                    "name": "peer-workstation-peer-fixture",
                    "version": "1.0.0",
                    "main": "fixture.cjs",
                }
            )
        )
        entry = root / "fixture.asar"
        subprocess.run(
            [
                shutil.which("node"),
                "-e",
                "require('@electron/asar').createPackage(process.argv[1],process.argv[2]).catch(()=>process.exit(2))",
                str(stage),
                str(entry),
            ],
            cwd=pleb,
            check=True,
            timeout=10,
            capture_output=True,
        )
        selected_build = entry / "main"
    settings.chmod(0o600)
    if package_mode in {"asar", "bound-asar"}:
        entry.chmod(0o600)
    before = settings.read_bytes()
    launches = []

    @contextmanager
    def connect(envelope, **_options):
        runtime = root / f"runtime-{len(launches)}"
        launches.append(runtime)
        command = [
            shutil.which("xvfb-run"),
            "-a",
            str(pleb / "node_modules/electron/dist/electron"),
            str(entry),
            "--journal",
            str(root / "journal"),
            "--settings",
            str(settings),
            "--user-data",
            str(runtime),
            "--enable-provider-execution",
        ]
        environment = {
            "PATH": os.environ["PATH"],
            "HOME": str(home),
            "XDG_CONFIG_HOME": str(home / "config"),
            "XDG_CACHE_HOME": str(home / "cache"),
            "PEER_FIXTURE_BUILD": str(selected_build),
        }
        with transport.PeerProcess(
            command, cwd=root, environment=environment, timeout=10
        ) as peer:
            yield peer

    if package_mode == "bound-asar":
        journal = root / "journal"
        journal.mkdir(mode=0o700)
        runtimes = root / "runtimes"
        runtimes.mkdir(mode=0o700)

        def file_binding(file):
            return {
                "path": str(file.resolve()),
                "sha256": hashlib.sha256(file.read_bytes()).hexdigest(),
            }

        manifest = {
            "version": 1,
            "runtime": file_binding(pleb / "node_modules/electron/dist/electron"),
            "bundle": file_binding(entry),
            "settings": file_binding(settings),
            "journal": str(journal),
            "runtime_root": str(runtimes),
            "xvfb": file_binding(Path(shutil.which("xvfb-run"))),
            "inherit_desktop_session": False,
            "execution_ack": launch_binding.ACK,
        }
        request = {key: packet["envelope"][key] for key in adapter.REQUEST_FIELDS}
        packet = adapter.prepare(repo, request, launch_binding=manifest)
    else:
        monkeypatch.setattr(adapter, "_connect", connect)
    row = adapter.start(repo, packet, packet["preview"]["preview_id"])["records"][0]
    assert row["state"] == "completed"
    assert row["result"]["answer"] == "actual Electron, fake provider"
    assert row["model_metadata"]["observed_model"] == "fake-model"
    if package_mode == "bound-asar":
        settings.unlink()  # own synthetic profile; recovery must not read credentials
    recovered = adapter.reconcile(repo, "peer-one")["records"][0]
    assert recovered == row
    if package_mode == "bound-asar":
        assert len(list(runtimes.iterdir())) == 2
        assert not settings.exists()
    else:
        assert len(launches) == 2
        assert settings.read_bytes() == before


def test_cleanup_stops_remaining_owned_descendant_after_leader_eof(tmp_path):
    code = (
        "import subprocess,sys,json;"
        "p=subprocess.Popen([sys.executable,'-c','import time;time.sleep(30)']);"
        "input();print(json.dumps({'child':p.pid}),flush=True);sys.stdin.read()"
    )
    with launch(tmp_path, code) as peer:
        child = peer.request({"operation": "fixture"})["child"]
    # A killed child may briefly remain a zombie until the init subreaper collects it.
    status = Path(f"/proc/{child}/stat")
    assert not status.exists() or status.read_text().split()[2] == "Z"
    peer.close()  # idempotent, no further group signals after reaping
    with pytest.raises(transport.PeerProcessError, match="closed"):
        peer.request({})


@pytest.mark.skipif(
    not os.environ.get("PEERWORKSTATION_ELECTRON_FIXTURE_BUILD"),
    reason="explicit actual Electron fixture lane",
)
def test_standalone_production_bundle_boots_disabled_and_cannot_overwrite(tmp_path):
    pleb = Path(os.environ["PEERWORKSTATION_FIXTURE_REPO"]).resolve()
    output = tmp_path / "production-peer.asar"
    builder = [
        shutil.which("node"),
        str(pleb / "apps/desktop/scripts/build-liaison-peer.cjs"),
        str(output),
    ]
    subprocess.run(builder, cwd=pleb, check=True, capture_output=True, timeout=15)
    original = output.read_bytes()
    assert (
        subprocess.run(builder, cwd=pleb, capture_output=True, timeout=15).returncode
        != 0
    )
    assert output.read_bytes() == original
    assert output.stat().st_mode & 0o777 == 0o600
    profile = tmp_path / "profile"
    profile.mkdir()
    home = tmp_path / "home"
    home.mkdir()
    command = [
        shutil.which("xvfb-run"),
        "-a",
        str(pleb / "node_modules/electron/dist/electron"),
        str(output),
        "--journal",
        str(tmp_path / "journal"),
        "--settings",
        str(profile / "nonexistent.json"),
        "--user-data",
        str(tmp_path / "runtime"),
    ]
    environment = {
        "PATH": os.environ["PATH"],
        "HOME": str(home),
        "XDG_CONFIG_HOME": str(home / "config"),
        "XDG_CACHE_HOME": str(home / "cache"),
    }
    with transport.PeerProcess(
        command, cwd=tmp_path, environment=environment, timeout=10
    ) as peer:
        response = peer.request({"version": 1, "operation": "get", "jobId": "unknown"})
        assert response["ok"] and response["record"] is None
        assert response["executionAvailable"] is False
        assert not peer.request({"version": 1, "operation": "run", "jobId": "unknown"})[
            "ok"
        ]
    assert not (profile / "nonexistent.json").exists()
