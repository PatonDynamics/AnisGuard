"""Real backend/child I/O with inert deployers and isolated user state."""

import json
import os
import re
import shlex
import shutil
import socket
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

import pytest

import server as srv
from tests.http_test_support import wait_for_console_marker, wait_for_http

ROOT = Path(__file__).resolve().parents[1]
PREFIX = "[DEPLOYMENT_RESULT] "


@pytest.fixture(params=("python", "powershell"))
def backend(request, tmp_path, monkeypatch):
    platform = request.param
    if platform == "powershell" and not shutil.which("pwsh"):
        pytest.skip("PowerShell unavailable")
    runtime = tmp_path / "runtime"
    runtime.mkdir()
    home = tmp_path / "home"
    home.mkdir()
    state = home / ".anisguard"
    state.mkdir()
    project = tmp_path / "project"
    (project / ".git").mkdir(parents=True)
    memory = project / ".agents/memory"
    memory.mkdir(parents=True)
    (memory / "episodic_memory.md").write_text("User-owned memory\n")
    (runtime / "exit-code").write_text("0")
    (runtime / "scheduler-exit").write_text("0")
    (runtime / "rotation-exit").write_text("0")
    config = {"cb-rotate": False, "cb-autosweep": False}
    (state / "config.json").write_text(json.dumps(config))
    monkeypatch.setenv("ANISGUARD_USER_HOME", str(home))
    monkeypatch.setenv("ANISGUARD_STATE_DIR", str(state))
    if platform == "python":
        deploy = runtime / "deploy.py"
        deploy.write_text(
            "import pathlib,sys\np=pathlib.Path(__file__).parent\n"
            "(p/'deployment-started').write_text('started')\n"
            "if (p/'disconnect-test').exists(): print('x'*4194304,flush=True)\n"
            "print('inert deployer',flush=True)\n"
            "sys.stderr.write('stderr diagnostic\\n' + 'x'*131072+'\\n')\n"
            "sys.exit(int((p/'exit-code').read_text()))\n"
        )
        scheduler = runtime / "Enable-AutoShield.sh"
        scheduler.write_text(
            '#!/bin/sh\np="$(dirname "$0")"\n'
            'printf called >> "$p/scheduler-calls"\n'
            'printf \'[SCHEDULER_RESULT] {"success":true,"no_change":true,'
            '"state":"unchanged","scheduler_applied":false}\\n\'\n'
            'exit "$(cat "$p/scheduler-exit")"\n'
        )
        scheduler.chmod(0o755)
        rotation = runtime / "compress_memory.py"
        rotation.write_text(
            "import pathlib,sys\np=pathlib.Path(__file__).parent\n"
            "(p/'rotation-calls').write_text('called')\n"
            "sys.exit(int((p/'rotation-exit').read_text()))\n"
        )
        monkeypatch.setattr(
            srv, "_deployment_command", lambda *_args: [sys.executable, str(deploy)]
        )
        monkeypatch.setattr(
            srv, "find_script_path", lambda name: str(runtime / Path(name).name)
        )
        httpd = srv.ForkingHTTPServer(("localhost", 0), srv.ShieldProHandler)
        thread = threading.Thread(target=httpd.serve_forever, daemon=True)
        thread.start()
        try:
            yield (
                platform,
                f"http://localhost:{httpd.server_address[1]}",
                srv.API_TOKEN,
                runtime,
                project,
                state,
            )
        finally:
            httpd.shutdown()
            httpd.server_close()
            thread.join(timeout=5)
        return

    shutil.copy2(ROOT / "server.ps1", runtime / "server.ps1")
    # The HTTP backend now imports the scheduler before listening. These tests
    # use Off + absent state; any attempted schedule mutation is a test failure.
    (runtime / "scripts").mkdir()
    for name in (
        "launch_readiness.ps1",
        "scheduler_transaction.ps1",
        "deployment_transaction.ps1",
    ):
        shutil.copy2(ROOT / "scripts" / name, runtime / "scripts" / name)
    with (runtime / "scripts/scheduler_transaction.ps1").open("a") as library:
        library.write(
            "\nfunction New-SchedulerComTransport {\n"
            "  $absent={param($Name);return @{exists=$false;enabled=$false;"
            "state=0;instances=0}}\n"
            "  $identity={return @{uid_or_sid='S-1-5-21-1000'}}\n"
            "  $refuse={throw 'test_forbids_os_scheduler_mutation'}\n"
            "  return @{identity=$identity;snapshot=$absent;register=$refuse;"
            "set_security=$refuse;set_enabled=$refuse;remove=$refuse;run=$refuse}\n"
            "}\n"
        )
    for contract in ROOT.glob("*_contract.json"):
        shutil.copy2(contract, runtime / contract.name)
    (runtime / "ui").mkdir()
    (runtime / "ui/index.html").write_text(
        "<html><head></head><body>isolated backend</body></html>"
    )
    (runtime / "Deploy-Shield.ps1").write_text(
        "Set-Content (Join-Path $PSScriptRoot 'deployment-started') 'started'\n"
        "if (Test-Path (Join-Path $PSScriptRoot 'disconnect-test')) { "
        "[Console]::Out.WriteLine(('x' * 4194304)) }\n"
        "Write-Output 'inert deployer'\n"
        "[Console]::Error.WriteLine('stderr diagnostic')\n"
        "[Console]::Error.WriteLine(('x' * 131072))\n"
        "exit [int](Get-Content (Join-Path $PSScriptRoot 'exit-code'))\n"
    )
    (runtime / "Enable-AutoShield.ps1").write_text(
        "Add-Content (Join-Path $PSScriptRoot 'scheduler-calls') 'called'\n"
        'Write-Output \'[SCHEDULER_RESULT] {"success":true,"no_change":true,'
        '"state":"unchanged","scheduler_applied":false}\'\n'
        "exit [int](Get-Content (Join-Path $PSScriptRoot 'scheduler-exit'))\n"
    )
    powershell = runtime / "powershell.exe"
    powershell.write_text(f'#!/bin/sh\nexec {shlex.quote(shutil.which("pwsh"))} "$@"\n')
    powershell.chmod(0o755)
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    env = {
        **os.environ,
        "PATH": str(runtime) + os.pathsep + os.environ["PATH"],
        "ANISGUARD_PORT": str(port),
        "ANISGUARD_NO_BROWSER": "1",
        "USERPROFILE": str(home),
    }
    url = f"http://localhost:{port}"
    with (
        (runtime / "server.log").open("w") as log,
        subprocess.Popen(
            ["pwsh", "-NoProfile", "-File", str(runtime / "server.ps1")],
            env=env,
            stdout=log,
            stderr=subprocess.STDOUT,
        ) as process,
    ):
        try:
            deadline = time.monotonic() + 120
            wait_for_console_marker(
                process,
                runtime / "server.log",
                "AnisGuard Pro GUI Server started.",
                deadline=deadline,
                message="PowerShell HTTP startup marker missing",
                interval=0.1,
            )
            html = wait_for_http(
                process,
                url,
                runtime / "server.log",
                deadline=deadline,
                message="PowerShell HTTP backend did not start",
                interval=0.1,
            ).decode()
            token = re.search(r'__ANISGUARD_TOKEN__="([a-f0-9]+)"', html).group(1)
            yield platform, url, token, runtime, project, state
        finally:
            process.terminate()
            process.wait(timeout=10)


def deploy(backend):
    _, url, token, _, project, _ = backend
    request = urllib.request.Request(
        url + "/api/deploy",
        data=json.dumps({"dir": str(project.parent), "repos": [str(project)]}).encode(),
        headers={"Content-Type": "application/json", "X-AnisGuard-Token": token},
        method="POST",
    )
    with urllib.request.urlopen(request, timeout=20) as response:
        assert response.status == 200
        output = response.read().decode()
    lines = output.splitlines()
    assert sum(line.startswith(PREFIX) for line in lines) == 1, output[-2000:]
    assert lines[-1].startswith(PREFIX), output[-2000:]
    return json.loads(lines[-1][len(PREFIX) :]), output


@pytest.mark.parametrize("exit_code", [0, 7])
def test_real_deployer_exit_and_large_stderr_are_reported(backend, exit_code):
    _, _, _, runtime, project, _ = backend
    (runtime / "exit-code").write_text(str(exit_code))
    before = (project / ".agents/memory/episodic_memory.md").read_bytes()
    result, output = deploy(backend)
    assert result["script_exit_code"] == exit_code
    assert result["success"] is (exit_code == 0)
    assert result["followups_completed"] is (exit_code == 0)
    assert result["running_client_verified"] is False
    assert "stderr diagnostic" in output
    assert (runtime / "scheduler-calls").exists() is (exit_code == 0)
    assert (project / ".agents/memory/episodic_memory.md").read_bytes() == before


def test_scheduler_failure_cannot_be_hidden_by_successful_deployer(backend):
    (backend[3] / "scheduler-exit").write_text("9")
    result, output = deploy(backend)
    assert result["script_exit_code"] == 0
    assert result["success"] is False
    assert result["followups_completed"] is False
    assert "sync failed" in output


def test_requested_rotation_must_complete_or_report_unavailable(backend):
    platform, _, _, runtime, _, state = backend
    (state / "config.json").write_text(json.dumps({"cb-rotate": True}))
    (runtime / "rotation-exit").write_text("8")
    result, output = deploy(backend)
    assert result["success"] is False
    assert result["script_exit_code"] == 0
    assert result["followups_completed"] is False
    assert (
        "Rotation failed" if platform == "python" else "rotation is unavailable"
    ) in output


def test_disconnected_client_does_not_deadlock_the_backend(backend):
    _, url, token, runtime, project, _ = backend
    (runtime / "disconnect-test").touch()
    port = int(url.rsplit(":", 1)[1])
    body = json.dumps({"dir": str(project.parent), "repos": [str(project)]}).encode()
    with socket.create_connection(("localhost", port), timeout=5) as connection:
        request = (
            f"POST /api/deploy HTTP/1.1\r\nHost: localhost:{port}\r\n"
            f"X-AnisGuard-Token: {token}\r\nContent-Type: application/json\r\n"
            f"Content-Length: {len(body)}\r\nConnection: close\r\n\r\n"
        ).encode() + body
        connection.sendall(request)
        deadline = time.monotonic() + 10
        while not (runtime / "deployment-started").exists():
            assert time.monotonic() < deadline, "deployer never started"
            time.sleep(0.02)
        connection.shutdown(socket.SHUT_RDWR)
    with urllib.request.urlopen(url + "/api/get-config", timeout=10) as response:
        assert response.status == 200


def test_rotation_cli_propagates_an_error(tmp_path):
    # Missing memory is a normal NOOP; unreadable structured storage is not.
    memory = tmp_path / ".agents/memory"
    (memory / "episodic_memory.md").mkdir(parents=True)
    (memory / "archival_memory.md").write_text("Preserve archive\n")
    result = subprocess.run(
        [sys.executable, str(ROOT / "scripts/compress_memory.py"), "5", str(tmp_path)],
        capture_output=True,
        text=True,
        timeout=10,
    )
    assert result.returncode != 0
    assert "Error compressing memory" in result.stdout
