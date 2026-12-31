"""Preference commits through actual routes, failures and backend processes."""

import concurrent.futures
import json
import os
import shutil
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

import pytest

import server as srv
from anisguard.platform import preference_transaction as transactions
from tests import test_deployment_http as http_fixtures

backend = http_fixtures.backend
ROOT = Path(__file__).resolve().parents[1]
SAVES = (
    ("save-config", {"private-unknown": {"date": "2026-10-12", "nested": [1, None]}}),
    (
        "save-local-preferences",
        {"slider-context": "60", "continuity-packet-bytes": "8192"},
    ),
    ("save-workflow-preference", {"workflow": {"depth": 30}}),
    ("save-global-context-preference", {"global_context": {"mode": "off"}}),
    ("save-codex-context-preference", {"codex_context": {"mode": "host_default"}}),
)


def request(backend, route, params=None):
    _, url, token, _, _, _ = backend
    req = urllib.request.Request(
        url + "/api/" + route,
        data=json.dumps(params).encode() if params is not None else None,
        headers={"Content-Type": "application/json", "X-AnisGuard-Token": token},
    )
    try:
        response = urllib.request.urlopen(req, timeout=20)
    except urllib.error.HTTPError as exc:
        response = exc
    with response:
        return response.status, json.load(response)


def test_all_save_routes_reopen_unknowns_and_removal(backend):
    path = backend[-1] / "config.json"
    deep = "leaf"
    for _ in range(12):
        deep = {"nested": deep}
    preserved = {
        "unknown": {"k": [True, None, "2026-10-12"]},
        "cb-telemetry": False,
        "": "empty-key",
        "Case": "upper",
        "case": "lower",
        "deep": deep,
    }
    path.write_text(json.dumps(preserved))
    for route, params in SAVES:
        status, result = request(backend, route, params)
        assert status == 200 and result["success"], (route, status, result)
        assert result["side_effects"] == "preference_store_only"
    status, result = request(
        backend, "save-local-preferences", {"continuity-packet-bytes": None}
    )
    assert status == 200 and result["success"], result
    reopened = request(backend, "get-config")[1]["config"]
    assert "continuity-packet-bytes" not in reopened
    assert reopened["workflow"]["depth"] == 30
    assert reopened["global_context"]["mode"] == "off"
    assert reopened["codex_context"]["mode"] == "host_default"
    for key, value in preserved.items():
        assert reopened[key] == value
    assert reopened["private-unknown"] == SAVES[0][1]["private-unknown"]
    check = subprocess.run(
        [
            sys.executable,
            "-c",
            (
                "import json,sys;"
                "from anisguard.platform import preference_transaction;"
                "print(json.dumps(preference_transaction.read(sys.argv[1])))"
            ),
            str(path),
        ],
        cwd=ROOT,
        text=True,
        capture_output=True,
        check=True,
    )
    assert json.loads(check.stdout) == reopened


@pytest.mark.parametrize(
    "raw", [b'{"x":1,"x":2}', b"[]", b"{", b'{"x":NaN}', b'{"x":1e999}', b"\xff"]
)
def test_invalid_existing_store_refuses_every_writer(backend, raw, monkeypatch):
    path = backend[-1] / "config.json"
    path.write_bytes(raw)
    if backend[0] == "python":
        monkeypatch.setattr(srv, "get_all_settings_paths", lambda: [])
    for route, params in (
        *SAVES,
        (
            "optimize-vscode",
            {"enableCompletions": True, "config": {"cb-telemetry": False}},
        ),
    ):
        status, result = request(backend, route, params)
        assert status >= 400 and not result["success"], (route, status, result)
        assert path.read_bytes() == raw
    assert request(backend, "get-config")[0] >= 400
    assert path.read_bytes() == raw


def test_optimizer_writer_preserves_unrelated_choices(backend, monkeypatch):
    if backend[0] == "python":
        monkeypatch.setattr(srv, "get_all_settings_paths", lambda: [])
    path = backend[-1] / "config.json"
    path.write_text('{"unknown":"preserve","workflow":{"depth":70}}')
    status, result = request(
        backend,
        "optimize-vscode",
        {"enableCompletions": True, "config": {"cb-telemetry": False}},
    )
    assert result["preferences_saved"], (status, result)
    data = request(backend, "get-config")[1]["config"]
    assert data["unknown"] == "preserve" and data["workflow"]["depth"] == 70
    assert data["cb-telemetry"] is False and data["cb-manualcompletions"] is False


@pytest.mark.parametrize("same_key", [False, True])
def test_overlapping_http_handlers_serialize_full_merge(backend, monkeypatch, same_key):
    if backend[0] != "python":
        pytest.skip(
            "PowerShell listener is serial; process contention tested separately"
        )
    started, release = threading.Event(), threading.Event()
    original = srv.atomic_write_json
    calls = []

    def paused(path, data, *, pre_replace=None):
        calls.append(dict(data))
        if len(calls) == 1:
            started.set()
            assert release.wait(5)
        original(path, data, pre_replace=pre_replace)

    monkeypatch.setattr(srv, "atomic_write_json", paused)
    second = ("save-config", {"winner": "second"}) if same_key else SAVES[2]
    with concurrent.futures.ThreadPoolExecutor(2) as pool:
        a = pool.submit(request, backend, "save-config", {"winner": "first"})
        assert started.wait(5)
        b = pool.submit(request, backend, *second)
        try:
            time.sleep(0.1)
            assert not b.done(), "second handler bypassed transaction lock"
        finally:
            release.set()
        for future in (a, b):
            status, result = future.result(timeout=10)
            assert status == 200 and result["success"], result
    final = request(backend, "get-config")[1]["config"]
    assert final["winner"] == ("second" if same_key else "first")
    if not same_key:
        assert final["workflow"]["depth"] == 30
        assert calls[1]["winner"] == "first"


def test_failed_commit_preserves_bytes_and_next_save_works(backend, monkeypatch):
    if backend[0] != "python":
        pytest.skip("PowerShell failure injected in separate helper process")
    path = backend[-1] / "config.json"
    original = path.read_bytes()
    writer = srv.atomic_write_json

    def refused(*_args, **_kwargs):
        raise OSError("injected disk failure")

    monkeypatch.setattr(srv, "atomic_write_json", refused)
    for route, params in SAVES:
        status, result = request(backend, route, params)
        assert status == 500 and not result["success"], result
        assert path.read_bytes() == original
    monkeypatch.setattr(srv, "atomic_write_json", writer)
    assert request(backend, *SAVES[0])[0] == 200


def test_external_drift_refuses_replace_and_preserves_changed_bytes(tmp_path):
    path = tmp_path / "config.json"
    path.write_text('{"unknown":"before"}')

    def drift(path, value, *, pre_replace):
        Path(path).write_text('{"unknown":"external"}')
        srv.atomic_write_json(path, value, pre_replace=pre_replace)

    with pytest.raises(transactions.PreferenceError, match="changed during save"):
        transactions.update(path, lambda data: {**data, "saved": True}, writer=drift)
    assert path.read_text() == '{"unknown":"external"}'
    assert not list(tmp_path.glob(".anisguard-*.tmp"))


@pytest.mark.parametrize("link_kind", ["symlink", "hardlink"])
def test_linked_store_is_preserved(tmp_path, link_kind):
    original = tmp_path / "original.json"
    original.write_text('{"unknown":"preserve"}')
    path = tmp_path / "config.json"
    if link_kind == "symlink":
        path.symlink_to(original)
    else:
        os.link(original, path)
    with pytest.raises(ValueError, match="[Ll]ink"):
        transactions.update(
            path, lambda data: {**data, "new": True}, writer=srv.atomic_write_json
        )
    assert original.read_text() == '{"unknown":"preserve"}'


def test_deploy_materialization_cannot_erase_overlapping_save(backend, monkeypatch):
    if backend[0] != "python":
        pytest.skip("Windows deploy does not materialize missing preference store")
    path = backend[-1] / "config.json"
    path.unlink()
    entered, release = threading.Event(), threading.Event()
    writer = srv.atomic_write_json

    def paused(path, data, *, pre_replace=None):
        if not data:
            entered.set()
            assert release.wait(5)
        writer(path, data, pre_replace=pre_replace)

    monkeypatch.setattr(srv, "atomic_write_json", paused)
    with concurrent.futures.ThreadPoolExecutor(2) as pool:
        deployment = pool.submit(http_fixtures.deploy, backend)
        assert entered.wait(5)
        save = pool.submit(request, backend, *SAVES[0])
        try:
            time.sleep(0.1)
            assert not save.done()
        finally:
            release.set()
        assert save.result(timeout=10)[0] == 200
        deployment.result(timeout=15)
    assert (
        request(backend, "get-config")[1]["config"]["private-unknown"]
        == SAVES[0][1]["private-unknown"]
    )


# Stops a hung program only. PowerShell can take many seconds to start on a busy
# machine, and the first process must keep its lock until the second has started.
HANG_LIMIT = 120


def _wait(path):
    deadline = time.monotonic() + HANG_LIMIT
    while not path.exists():
        assert time.monotonic() < deadline, str(path)
        time.sleep(0.02)


def _process(tmp_path, platform, *, hold=False, value="second", fail=False):
    env = {
        **os.environ,
        "ANISGUARD_STATE_DIR": str(tmp_path),
        "ANISGUARD_USER_HOME": str(tmp_path),
        "PYTHONPATH": str(ROOT),
    }
    if platform == "python":
        script = """import pathlib,sys,time,server
root=pathlib.Path(sys.argv[1]);hold=sys.argv[2]=='True';value=sys.argv[3]
def merge(data):
    if hold:
        (root/'entered').write_text('entered')
        end=time.monotonic()+int(sys.argv[4])
        while not (root/'release').exists():
            if time.monotonic()>end: raise TimeoutError('test timeout')
            time.sleep(.02)
    data[value]=True
    data['winner']=value
    return data
(root/('attempt-'+value)).write_text('attempt')
server.update_config(merge)
(root/('done-'+value)).write_text('done')
"""
        args = [sys.executable, "-c", script, str(tmp_path), str(hold), value]
        args.append(str(HANG_LIMIT))
    else:
        if not shutil.which("pwsh"):
            pytest.skip("PowerShell unavailable")
        script = tmp_path / (value + ".ps1")
        script.write_text("""param([string]$Repo,[string]$State,[string]$Hold,[string]$Value,[string]$Fail,[int]$HangLimit)
$ErrorActionPreference='Stop'
. (Join-Path $Repo 'scripts/scheduler_transaction.ps1') -LibraryOnly
$configPath=Join-Path $State 'config.json'
$tokens=$null;$errors=$null
$source=Join-Path $Repo 'server.ps1'
$ast=[Management.Automation.Language.Parser]::ParseFile(
    $source,[ref]$tokens,[ref]$errors)
if ($errors.Count) {throw ($errors | Out-String)}
$isFunction={param($node)
    $node -is [Management.Automation.Language.FunctionDefinitionAst]}
foreach($function in $ast.FindAll($isFunction,$false)) {
    . ([scriptblock]::Create($function.Extent.Text))
}
if($Fail -eq 'True') {
    function Write-AnisGuardPreferenceJson {throw 'injected_disk_failure'}
}
[IO.File]::WriteAllText((Join-Path $State ('attempt-'+$Value)),'attempt')
$null=Update-AnisGuardConfig {
    param($data)
    if ($Hold -eq 'True') {
        [IO.File]::WriteAllText((Join-Path $State 'entered'),'entered')
        $end=[DateTime]::UtcNow.AddSeconds($HangLimit)
        while(-not [IO.File]::Exists((Join-Path $State 'release'))) {
            if([DateTime]::UtcNow -gt $end) {throw 'test_timeout'}
            Start-Sleep -Milliseconds 20
        }
    }
    $data[$Value]=$true
    $data['winner']=$Value
    return ,$data
}
[IO.File]::WriteAllText((Join-Path $State ('done-'+$Value)),'done')
""")
        args = [
            "pwsh",
            "-NoProfile",
            "-File",
            str(script),
            str(ROOT),
            str(tmp_path),
            str(hold),
            value,
            str(fail),
            str(HANG_LIMIT),
        ]
    return subprocess.Popen(
        args,
        cwd=ROOT,
        env=env,
        text=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )


@pytest.mark.parametrize(
    "first,second",
    [
        ("python", "python"),
        ("powershell", "powershell"),
        ("python", "powershell"),
        ("powershell", "python"),
    ],
)
def test_process_and_cross_backend_lock_contention(tmp_path, first, second):
    path = tmp_path / "config.json"
    path.write_text('{"unknown":{"2026-10-12":[true,null]},"winner":"before"}')
    a = _process(tmp_path, first, hold=True, value="first")
    b = None
    try:
        _wait(tmp_path / "entered")
        b = _process(tmp_path, second, value="second")
        _wait(tmp_path / "attempt-second")
        time.sleep(0.1)
        assert not (tmp_path / "done-second").exists(), "second process bypassed lock"
        (tmp_path / "release").write_text("release")
        for process in (a, b):
            out, err = process.communicate(timeout=HANG_LIMIT)
            assert process.returncode == 0, (out, err)
        result = transactions.read(path)
        assert result["unknown"] == {"2026-10-12": [True, None]}
        assert result["first"] is True and result["second"] is True
        assert result["winner"] == "second"
    finally:
        for process in (a, b):
            if process is not None and process.poll() is None:
                process.kill()
                process.communicate()


def test_powershell_failed_commit_preserves_and_unlocks(tmp_path):
    path = tmp_path / "config.json"
    path.write_text('{"unknown":"keep"}')
    before = path.read_bytes()
    process = _process(tmp_path, "powershell", value="failed", fail=True)
    out, err = process.communicate(timeout=HANG_LIMIT)
    assert process.returncode != 0 and "injected_disk_failure" in err, (out, err)
    assert path.read_bytes() == before
    process = _process(tmp_path, "python", value="recovered")
    out, err = process.communicate(timeout=HANG_LIMIT)
    assert process.returncode == 0, (out, err)
    assert transactions.read(path) == {
        "unknown": "keep",
        "recovered": True,
        "winner": "recovered",
    }


def test_atomic_replace_failure_preserves_previous_file_and_unlocks(
    tmp_path, monkeypatch
):
    path = tmp_path / "config.json"
    path.write_text('{"unknown":"keep"}')
    before = path.read_bytes()
    original = os.replace

    def refuse(_source, _target):
        raise OSError("injected replace failure")

    monkeypatch.setattr(os, "replace", refuse)
    with pytest.raises(OSError, match="replace failure"):
        transactions.update(
            path, lambda data: {**data, "new": True}, writer=srv.atomic_write_json
        )
    assert path.read_bytes() == before
    assert not list(tmp_path.glob(".anisguard-*.tmp"))
    monkeypatch.setattr(os, "replace", original)
    transactions.update(
        path, lambda data: {**data, "new": True}, writer=srv.atomic_write_json
    )
    assert transactions.read(path) == {"unknown": "keep", "new": True}


def test_corrupt_startup_preserves_store_and_keeps_inspection_available(
    tmp_path, monkeypatch
):
    path = tmp_path / "config.json"
    path.write_bytes(b'{"bad":NaN}')
    monkeypatch.setenv("ANISGUARD_STATE_DIR", str(tmp_path))
    monkeypatch.setattr(srv, "_run_update_check_in_background", lambda: None)

    class DormantServer:
        editor_startup_refusal = None
        served = False
        closed = False

        def start_editor_live_enforcement(self, *_args):
            pytest.fail("corrupt policy must never start an editor worker")

        def serve_forever(self):
            self.served = True

        def server_close(self):
            self.closed = True

    server = DormantServer()
    monkeypatch.setattr(srv, "ForkingHTTPServer", lambda *_args: server)
    srv.run_server(port=12345)
    assert server.served and server.closed
    assert server.editor_startup_refusal == "saved_editor_policy_refused"
    assert path.read_bytes() == b'{"bad":NaN}'
