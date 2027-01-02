"""PowerShell HTTP helpers with owned scratch data and an inert scheduler."""

# ruff: noqa: E501 -- Embedded PowerShell retains complete adapter calls.

from __future__ import annotations

import contextlib
import hashlib
import importlib.util
import json
import os
import re
import shutil
import socket
import subprocess
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

import pytest

from tests.http_test_support import wait_for_console_marker, wait_for_http

ROOT = Path(__file__).resolve().parents[1]
PWSH = shutil.which("pwsh")
pytestmark = pytest.mark.skipif(not PWSH, reason="PowerShell unavailable")


def _fake_com():
    spec = importlib.util.spec_from_file_location(
        "scheduler_http_inert_fixture", ROOT / "tests/test_scheduler_transaction_ps.py"
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.FAKE_COM, module.SID


@pytest.fixture
def windows_scope(tmp_path):
    runtime = tmp_path / "runtime"
    home = tmp_path / "home"
    root = tmp_path / "projects"
    repo = root / "selected"
    for path in (runtime, home, repo):
        path.mkdir(parents=True)
    from anisguard.paths import resolve_runtime_script

    for name in (
        "scripts/launch_readiness.ps1",
        "scripts/scheduler_transaction.ps1",
        "scripts/deployment_transaction.ps1",
        "Enable-AutoShield.ps1",
        "Deploy-Shield.ps1",
        "Remove-Shield.ps1",
        "workflow_contract.json",
        "global_context_contract.json",
        "server.ps1",
        "plugin_context_contract.json",
    ):
        target = runtime / name
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(resolve_runtime_script(ROOT, name), target)
    config = home / "config.json"
    config.write_text('{"cb-autosweep":true}')
    return dict(
        runtime=str(runtime),
        home=str(home),
        root=str(root),
        repo=str(repo),
        config=str(config),
    )


def invoke(windows_scope, body):
    fake, sid = _fake_com()
    quoted = json.dumps(windows_scope).replace("'", "''")
    script = r"""$ErrorActionPreference='Stop'
$w=ConvertFrom-Json '__SCOPE__'
. (Join-Path $w.runtime 'scripts/deployment_transaction.ps1') -LibraryOnly
. (Join-Path $w.runtime 'scripts/scheduler_transaction.ps1') -LibraryOnly
$userRoot=$w.home;$configPath=$w.config
$schedulerReviews=@{};$testReviewTime=0;$testNow='2026-10-06T09:00:00Z'
$tokens=$null;$errors=$null
$ast=[Management.Automation.Language.Parser]::ParseFile((Join-Path $w.runtime 'server.ps1'),[ref]$tokens,[ref]$errors)
if($errors.Count){throw 'server_parse_failed'}
$names=@('New-AnisGuardChildFailure','Get-AnisGuardSavedConfigItem','Initialize-AnisGuardConfigHandleIdentity','Get-AnisGuardSavedConfigPathState','Read-AnisGuardSavedConfigBuffer','Assert-AnisGuardSavedOptions','Get-AnisGuardDeploymentSavedConfig','New-AnisGuardSchedulerReview','Use-AnisGuardSchedulerReview','New-AnisGuardSchedulerLink','Invoke-AnisGuardDeploymentTransaction','Set-AnisGuardDeploymentSchedulerLink','Invoke-AnisGuardSchedulerRestore','Invoke-AnisGuardDeploymentPlan','Get-AnisGuardObjectValue','Get-AnisGuardFileHash')
foreach($name in $names){$definition=@($ast.FindAll({param($node)$node -is [Management.Automation.Language.FunctionDefinitionAst] -and $node.Name -ceq $name},$true));if($definition.Count -ne 1){throw 'missing_source_function'};Invoke-Expression $definition[0].Extent.Text.Replace('$PSScriptRoot','$w.runtime')}
Add-Type -TypeDefinition @'
__FAKE__
'@
$service=[SchedulerFakeService]::new();$folder=$service.Folder
$transport=New-SchedulerComTransport $service '__SID__'
$indexCalls=0;$fileCalls=0;$indexExit=0;$expireDuringIndex=$false
function Get-AnisGuardConfig {return Read-UniqueJson ([IO.File]::ReadAllText($configPath))}
function Find-AnisGuardProjects($Target){return @{projects=@(@{Path=$w.repo})}}
function Get-AnisGuardSchedulerTransport {return $transport}
function Get-AnisGuardSchedulerNow {return $testNow}
function Get-AnisGuardSchedulerReviewTime {return $testReviewTime}
function New-TestFilePlan($Request){
    $path=Join-Path $w.repo 'AGENTS.md';$before=Get-FileState $path
    $bytes=[Text.Encoding]::UTF8.GetBytes('reviewed test bytes');$after=@{sha256=(Get-Hash $bytes);readonly=$false}
    $plan=[ordered]@{schema_version=1;operation=$receiptOperation;root=$Request.root;repos=@($w.repo);home=$Request.home;sources=(Get-SourceIdentity);config=$Request.config;identity_firewall=$Request.identity_firewall;files=@(@{path=$path;scope='project';before=$before;before_base64=$(if($before.sha256){[Convert]::ToBase64String((Read-SafeBytes $path ''))}else{$null});after=$after;after_base64=[Convert]::ToBase64String($bytes)})}
    $plan.preview_id=Get-JsonHash $plan
    return $plan
}
function Invoke-AnisGuardDeploymentChild($Script,$Parameters,$Scratch){
    if([IO.Path]::GetFileName($Script) -ceq 'Deploy-Shield.ps1'){
        $script:indexCalls++;if($expireDuringIndex){$script:testNow='2026-10-06T09:10:00Z'}
        return @{exit_code=$indexExit;stdout='inert index';stderr=''}
    }
    $request=Read-UniqueJson ([IO.File]::ReadAllText($Parameters.RequestFile))
    try{
        switch -CaseSensitive ($request.action){
            'preview' {$r=Get-PublicPreview (New-TestFilePlan $request)}
            'apply' {$script:fileCalls++;$plan=New-TestFilePlan $request;$plan.scheduler_followup=$request.scheduler_followup;$r=@{success=$true;receipt_dir=(Apply-DeploymentPlan $plan $request.preview_id)}}
            'scheduler-followup' {$r=Get-DeploymentSchedulerFollowup $request}
            'set-scheduler-followup' {$r=Set-DeploymentSchedulerFollowup $request}
            'reverse-preview' {$r=Reverse-Deployment $request}
            'reverse' {$r=Reverse-Deployment $request}
            default {throw 'unknown_test_action'}
        }
        return @{exit_code=0;stdout=(ConvertTo-Json $r -Depth 100 -Compress);stderr=''}
    }catch{return @{exit_code=1;stdout=(ConvertTo-Json @{success=$false;error=$_.Exception.Message} -Compress);stderr=''}}
}
function New-TestPreview {return Invoke-AnisGuardDeploymentPlan ([pscustomobject]@{dir=$w.root;repos=@($w.repo);action='preview'})}
function Apply-TestPreview($Preview){$folder.ReceiptPath=$Preview.scheduler.receipt_dir;return Invoke-AnisGuardDeploymentPlan ([pscustomobject]@{dir=$w.root;repos=@($w.repo);action='apply';preview_id=$Preview.preview_id;scheduler_review_token=$Preview.scheduler_review_token})}
try{
__BODY__
[Console]::Out.WriteLine((ConvertTo-Json $result -Depth 100 -Compress))
}catch{[Console]::Out.WriteLine((ConvertTo-Json @{error=$_.Exception.Message;detail=$_.ScriptStackTrace;line=$_.InvocationInfo.ScriptLineNumber} -Compress));exit 3}
"""
    for marker, value in (
        ("__SCOPE__", quoted),
        ("__FAKE__", fake),
        ("__SID__", sid),
        ("__BODY__", body),
    ):
        script = script.replace(marker, value)
    harness = Path(windows_scope["runtime"]) / "http-case.ps1"
    harness.write_text(script)
    done = subprocess.run(
        [PWSH, "-NoProfile", "-NonInteractive", "-File", str(harness)],
        capture_output=True,
        text=True,
        timeout=120,
    )
    assert done.stdout.strip(), done.stderr
    result = json.loads(done.stdout)
    assert done.returncode == 0, result
    return result


def test_retains_exact_plan_and_separate_receipts(windows_scope):
    result = invoke(
        windows_scope,
        """$p=New-TestPreview;$retained=$schedulerReviews[$p.scheduler_review_token].plan
$a=Apply-TestPreview $p
$file=Read-UniqueJson ([IO.File]::ReadAllText((Join-Path $a.receipt_dir 'receipt.json')))
$schedule=Read-SchedulerJson ([IO.File]::ReadAllText((Join-Path $a.scheduler_receipt_dir 'receipt.json')))
$result=@{preview=$p;applied=$a;file=$file;schedule_preview_id=$schedule.preview_id;created_at=$retained.created_at;valid_until=$retained.valid_until;calls=@($folder.Calls);file_calls=$fileCalls;index_calls=$indexCalls;reviews=$schedulerReviews.Count}""",
    )
    assert result["applied"]["success"] is True
    assert result["applied"]["scheduler_applied"] is True
    assert result["file"]["scheduler_followup"]["state"] == "applied"
    assert result["schedule_preview_id"] == result["preview"]["scheduler"]["preview_id"]
    assert result["valid_until"].startswith("2026-10-06T09:10:00")
    assert result["file_calls"] == result["index_calls"] == 1
    assert result["reviews"] == 0
    public = json.dumps(result["preview"])
    assert '"xml"' not in public and '"sddl"' not in public
    assert "before_base64" not in public


@pytest.mark.parametrize("damage", ("missing", "choices", "source", "state", "expired"))
def test_preflight_refuses_before_files_and_index(windows_scope, damage):
    mutations = {
        "missing": "$p.scheduler_review_token='f'*48",
        "choices": "[IO.File]::WriteAllText($configPath,'{\"cb-autosweep\":false}')",
        "source": "[IO.File]::AppendAllText((Join-Path $w.runtime 'Enable-AutoShield.ps1'),'# drift')",
        "state": "$folder.Task=[SchedulerFakeTask]::new()",
        "expired": "$testReviewTime=600",
    }
    result = invoke(
        windows_scope,
        "$p=New-TestPreview;"
        + mutations[damage]
        + ";$caseFailure='';try{$null=Apply-TestPreview $p}catch{$caseFailure=$_.Exception.Message};"
        "$result=@{error=$caseFailure;file_calls=$fileCalls;index_calls=$indexCalls;"
        "file_exists=[IO.File]::Exists((Join-Path $w.repo 'AGENTS.md'));"
        "recovery_exists=[IO.Directory]::Exists((Join-Path $w.root '.anisguard-deployment-recovery'))}",
    )
    assert result["error"]
    assert result["file_calls"] == result["index_calls"] == 0
    assert result["file_exists"] is result["recovery_exists"] is False


@pytest.mark.parametrize(
    "mode", ("index_failure", "expiry_during_index", "scheduler_failure")
)
def test_followup_failure_keeps_file_only_undo(windows_scope, mode):
    setup = {
        "index_failure": "$indexExit=7",
        "expiry_during_index": "$expireDuringIndex=$true",
        "scheduler_failure": "$folder.FailAfter='register'",
    }
    result = invoke(
        windows_scope,
        "$p=New-TestPreview;" + setup[mode] + ";$a=Apply-TestPreview $p;"
        "$r=Invoke-AnisGuardDeploymentPlan ([pscustomobject]@{dir=$w.root;action='reverse-preview';receipt_dir=$a.receipt_dir});"
        "$undo=Invoke-AnisGuardDeploymentPlan ([pscustomobject]@{dir=$w.root;action='reverse';receipt_dir=$a.receipt_dir;preview_id=$r.preview_id});"
        "$result=@{applied=$a;undo=$undo;file_exists=[IO.File]::Exists((Join-Path $w.repo 'AGENTS.md'));calls=@($folder.Calls)}",
    )
    assert result["applied"]["success"] is False
    assert result["applied"]["files_applied"] is True
    assert result["undo"]["reversed"] is True
    assert result["file_exists"] is False
    assert result["undo"]["scheduler_followup"]["state"] == (
        "failed" if mode == "scheduler_failure" else "not_started"
    )


def test_schedule_undo_after_file_undo_and_parent_hash_binding(windows_scope):
    result = invoke(
        windows_scope,
        """$p=New-TestPreview;$a=Apply-TestPreview $p
$r=Invoke-AnisGuardDeploymentPlan ([pscustomobject]@{dir=$w.root;action='reverse-preview';receipt_dir=$a.receipt_dir})
$null=Invoke-AnisGuardDeploymentPlan ([pscustomobject]@{dir=$w.root;action='reverse';receipt_dir=$a.receipt_dir;preview_id=$r.preview_id})
$s=Invoke-AnisGuardDeploymentPlan ([pscustomobject]@{dir=$w.root;action='scheduler-reverse-preview';receipt_dir=$a.receipt_dir})
$path=Join-Path $a.receipt_dir 'receipt.json';$receipt=Read-UniqueJson ([IO.File]::ReadAllText($path));$receipt | Add-Member -MemberType NoteProperty -Name owner_note -Value 'foreign';Save-DeploymentReceipt $a.receipt_dir $receipt
$caseFailure='';try{$null=Invoke-AnisGuardDeploymentPlan ([pscustomobject]@{dir=$w.root;action='scheduler-reverse';receipt_dir=$a.receipt_dir;preview_id=$s.preview_id;scheduler_review_token=$s.scheduler_review_token})}catch{$caseFailure=$_.Exception.Message}
$fresh=Invoke-AnisGuardDeploymentPlan ([pscustomobject]@{dir=$w.root;action='scheduler-reverse-preview';receipt_dir=$a.receipt_dir})
$undo=Invoke-AnisGuardDeploymentPlan ([pscustomobject]@{dir=$w.root;action='scheduler-reverse';receipt_dir=$a.receipt_dir;preview_id=$fresh.preview_id;scheduler_review_token=$fresh.scheduler_review_token})
$result=@{preview=$s;error=$caseFailure;undo=$undo;task_exists=($null -ne $folder.Task);file_exists=[IO.File]::Exists((Join-Path $w.repo 'AGENTS.md'));receipt=(Read-UniqueJson ([IO.File]::ReadAllText($path)))}""",
    )
    assert result["error"]
    assert result["undo"]["reversed"] is True
    assert result["undo"]["files_restored"] is False
    assert result["task_exists"] is result["file_exists"] is False
    assert result["receipt"]["scheduler_followup"]["state"] == "reversed"
    assert result["receipt"]["owner_note"] == "foreign"
    assert result["preview"]["prior_state_redacted"] is True
    public = json.dumps(result["preview"])
    assert '"xml"' not in public and '"sddl"' not in public


def test_corrupt_saved_preferences_refuse_before_preparation(windows_scope):
    cases = [
        "{",
        '{"cb-autosweep":true,"cb-autosweep":false}',
        '{"a":1,"\\u0061":2}',
        "[]",
        "null",
        "true",
        '{"owner":NaN}',
        '{"owner":Infinity}',
    ]
    encoded = json.dumps(cases).replace("'", "''")
    result = invoke(
        windows_scope,
        "$cases=Read-SchedulerJson '"
        + encoded
        + "';$outcomes=@();foreach($text in $cases){"
        "[IO.File]::WriteAllText($configPath,$text);$caseFailure='';"
        "try{$null=New-TestPreview}catch{$caseFailure=$_.Exception.Message};"
        "$outcomes+=@{error=$caseFailure;preserved=([IO.File]::ReadAllText($configPath) -ceq $text)}};"
        "$result=@{outcomes=$outcomes;file_calls=$fileCalls;index_calls=$indexCalls;reviews=$schedulerReviews.Count}",
    )
    assert len(result["outcomes"]) == len(cases)
    assert all(row["error"] and row["preserved"] for row in result["outcomes"])
    assert result["file_calls"] == result["index_calls"] == result["reviews"] == 0


def test_saved_preferences_snapshot_links_budget_and_raw_byte_binding(windows_scope):
    result = invoke(
        windows_scope,
        """$p=New-TestPreview
[IO.File]::WriteAllText($configPath,'{ "cb-autosweep" : true }')
$rawFailure='';try{$null=Apply-TestPreview $p}catch{$rawFailure=$_.Exception.Message}
$original=[IO.File]::ReadAllBytes($configPath);$held=$configPath+'.held'
[IO.File]::Move($configPath,$held)
$missing=Get-AnisGuardDeploymentSavedConfig
$linkFailure='';New-Item -ItemType SymbolicLink -Path $configPath -Target $held | Out-Null
try{$null=Get-AnisGuardDeploymentSavedConfig}catch{$linkFailure=$_.Exception.Message}
[IO.File]::Delete($configPath)
$hardlinkFailure='';New-Item -ItemType HardLink -Path $configPath -Target $held | Out-Null
try{$null=Get-AnisGuardDeploymentSavedConfig}catch{$hardlinkFailure=$_.Exception.Message}
[IO.File]::Delete($configPath)
[IO.File]::WriteAllBytes($configPath,(New-Object byte[] 524289))
$budgetFailure='';try{$null=Get-AnisGuardDeploymentSavedConfig}catch{$budgetFailure=$_.Exception.Message}
[IO.File]::WriteAllBytes($configPath,$original)
$originalReader=${function:Read-AnisGuardSavedConfigBuffer};$mutatedRead=$false
function Read-AnisGuardSavedConfigBuffer($Stream){$bytes=& $originalReader $Stream;if(-not $mutatedRead){$script:mutatedRead=$true;[IO.File]::WriteAllText($configPath,'{"cb-autosweep":false}')}return ,$bytes}
$driftFailure='';try{$null=Get-AnisGuardDeploymentSavedConfig}catch{$driftFailure=$_.Exception.Message}
$result=@{raw_failure=$rawFailure;link_failure=$linkFailure;hardlink_failure=$hardlinkFailure;budget_failure=$budgetFailure;drift_failure=$driftFailure;missing=$missing;file_calls=$fileCalls;index_calls=$indexCalls;held_hash=(Get-SchedulerHash ([IO.File]::ReadAllBytes($held)));original_hash=(Get-SchedulerHash $original)}""",
    )
    for key in (
        "raw_failure",
        "link_failure",
        "hardlink_failure",
        "budget_failure",
        "drift_failure",
    ):
        assert result[key]
    assert result["held_hash"] == result["original_hash"]
    assert result["missing"] == dict(
        config={}, sha256=None, source="missing_file_defaults"
    )
    assert result["file_calls"] == result["index_calls"] == 0


def test_windows_handle_identity_declaration_compiles(windows_scope):
    result = invoke(
        windows_scope,
        "Initialize-AnisGuardConfigHandleIdentity;"
        "$result=@{compiled=($null -ne ('AnisGuardSavedConfigHandle' -as [type]))}",
    )
    assert result["compiled"] is True


@pytest.mark.skipif(
    os.name == "nt", reason="Uses disposable Unix directory permissions"
)
def test_unavailable_saved_preferences_do_not_become_missing_defaults(windows_scope):
    result = invoke(
        windows_scope,
        """$prior=[IO.File]::GetUnixFileMode($w.home);$caseFailure='';$snapshot=$null
try {
    [IO.File]::SetUnixFileMode($w.home,[IO.UnixFileMode]'None')
    $ErrorActionPreference='Continue'
    try {$snapshot=Get-AnisGuardDeploymentSavedConfig}
    catch {$caseFailure=$_.Exception.Message}
} finally {[IO.File]::SetUnixFileMode($w.home,$prior)}
$result=@{error=$caseFailure;snapshot=$snapshot;file_calls=$fileCalls;index_calls=$indexCalls;config_preserved=([IO.File]::ReadAllText($configPath) -ceq '{"cb-autosweep":true}')}""",
    )
    assert result["error"] == "saved_config_unavailable"
    assert result["snapshot"] is None
    assert result["config_preserved"] is True
    assert result["file_calls"] == result["index_calls"] == 0


def test_http_editor_live_authentication_and_honest_unavailable(tmp_path):
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    env = dict(os.environ)
    env.update(
        ANISGUARD_PORT=str(port),
        ANISGUARD_USER_HOME=str(tmp_path / "home"),
        ANISGUARD_STATE_DIR=str(tmp_path / "state"),
        ANISGUARD_NO_BROWSER="1",
    )
    log_path = tmp_path / "http-editor-server.log"
    log = log_path.open("w", encoding="utf-8")
    process = subprocess.Popen(
        [PWSH, "-NoProfile", "-NonInteractive", "-File", str(ROOT / "server.ps1")],
        env=env,
        stdout=log,
        stderr=subprocess.STDOUT,
    )
    base = f"http://localhost:{port}"
    try:
        deadline = time.monotonic() + 120
        wait_for_console_marker(
            process,
            log_path,
            "AnisGuard Pro GUI Server started.",
            deadline=deadline,
            message="Isolated PowerShell HTTP listener startup marker missing",
        )
        page = wait_for_http(
            process,
            base,
            log_path,
            deadline=deadline,
            message="Isolated PowerShell HTTP listener did not start",
        ).decode()
        token = re.search(r'window\.__ANISGUARD_TOKEN__="([a-f0-9]+)"', page)[1]
        for method, headers, expected in (
            ("POST", {}, 403),
            ("GET", {}, 405),
            ("POST", {"X-AnisGuard-Token": token}, 501),
        ):
            request = urllib.request.Request(
                base + "/api/editor-live",
                data=b'{"action":"apply","transport":"caller_fake"}'
                if method == "POST"
                else None,
                headers=headers,
                method=method,
            )
            with pytest.raises(urllib.error.HTTPError) as failure:
                urllib.request.urlopen(request, timeout=5)
            assert failure.value.code == expected
            if expected == 501:
                packet = json.loads(failure.value.read())
                assert packet["state"] == "unavailable_on_powershell_fallback"
                assert packet["editor_files_written"] is False
                assert packet["running_client_verified"] is False
    finally:
        process.terminate()
        try:
            process.wait(timeout=5)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait(timeout=5)
        log.close()


def test_http_spatial_and_skill_routes_on_powershell(tmp_path):
    (tmp_path / ".git").mkdir()
    repo = str(tmp_path.resolve())
    modules = tmp_path / ".agents/skills/example"
    refs = modules / "references"
    refs.mkdir(parents=True)
    main = "# Fixture\n- Read the café note\n".encode()
    check = b"1. Verify the fixture\n"
    (modules / "SKILL.md").write_bytes(main)
    (refs / "check.md").write_bytes(check)
    (refs / "oversized.md").write_bytes(b"x" * (256 * 1024 + 1))
    source_path = tmp_path / "source.py"
    source = "\n".join(f"# line {line}" for line in range(1, 91)).encode()
    source_path.write_bytes(source)

    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    env = dict(os.environ)
    env.update(
        ANISGUARD_PORT=str(port),
        ANISGUARD_USER_HOME=str(tmp_path / "home"),
        ANISGUARD_STATE_DIR=str(tmp_path / "state"),
        ANISGUARD_NO_BROWSER="1",
    )
    log_path = tmp_path / "http-spatial.log"
    with log_path.open("w", encoding="utf-8") as log:
        process = subprocess.Popen(
            [PWSH, "-NoProfile", "-NonInteractive", "-File", str(ROOT / "server.ps1")],
            env=env,
            stdout=log,
            stderr=subprocess.STDOUT,
        )
        base = f"http://localhost:{port}"
        try:
            deadline = time.monotonic() + 120
            wait_for_console_marker(
                process,
                log_path,
                "AnisGuard Pro GUI Server started.",
                deadline=deadline,
                message="Isolated PowerShell listener did not start",
            )
            page = wait_for_http(
                process,
                base,
                log_path,
                deadline=deadline,
                message="Isolated PowerShell listener did not answer",
            ).decode()
            token = re.search(r'window\.__ANISGUARD_TOKEN__="([a-f0-9]+)"', page)[1]

            def call(path, method="GET", data=None, *, authorized=True):
                headers = {"X-AnisGuard-Token": token} if authorized else {}
                if data is not None:
                    headers["Content-Type"] = "application/json"
                    data = (
                        data if isinstance(data, bytes) else json.dumps(data).encode()
                    )
                request = urllib.request.Request(
                    base + path, data=data, headers=headers, method=method
                )
                try:
                    response = urllib.request.urlopen(request, timeout=12)
                except urllib.error.HTTPError as error:
                    response = error
                with response:
                    return response.code, json.load(response), response.headers

            with urllib.request.urlopen(
                base + "/learning-lab.html", timeout=12
            ) as response:
                assert (
                    f'window.__ANISGUARD_TOKEN__="{token}"' in response.read().decode()
                )
                assert "no-store" in response.headers["Cache-Control"]

            query = "?" + urllib.parse.urlencode({"dir": repo})
            graph = "/api/hela-graph" + query
            assert call(graph, authorized=False)[0] == 501
            spatial_query = graph + "&view=spatial"
            assert call(spatial_query, authorized=False)[0] == 403
            assert call(spatial_query + "&view=legacy")[0] == 400
            assert call(spatial_query, "POST", {})[0] == 405
            status, graph_packet, headers = call(spatial_query)
            assert status == 501 and headers["Cache-Control"] == "no-store"
            assert graph_packet["repo_scope"] == repo
            assert (
                graph_packet["nodes"]
                == graph_packet["edges"]
                == graph_packet["clusters"]
                == []
            )
            assert graph_packet["spatial"] == {
                "status": "unavailable",
                "dimensions": 64,
                "reason": graph_packet["reason"],
            }

            spatial = "/api/project-flow/spatial"
            selected = {
                "dir": repo,
                "selection": ".",
                "graph_id": "0" * 64,
                "node_ids": ["source.py"],
            }
            assert call(spatial)[0] == 405
            assert call(spatial, "POST", selected, authorized=False)[0] == 403
            assert (
                call(spatial, "POST", {**selected, "node_ids": "source.py"})[0] == 400
            )
            assert call(spatial, "POST", {**selected, "node_ids": ["x", "x"]})[0] == 400
            assert call(spatial, "POST", {**selected, "selection": ".."})[0] == 400
            status, packet, headers = call(spatial, "POST", selected)
            assert status == 501 and headers["Cache-Control"] == "no-store"
            assert packet["repo_scope"] == repo
            assert (
                packet["graph_id"] == selected["graph_id"]
                and packet["requested_nodes"] == 1
            )
            assert (
                packet["runtime_verified"] is False
                and packet["clusters"] == packet["edges"] == []
            )
            assert packet["spatial"] == {
                "status": "unavailable",
                "dimensions": 64,
                "reason": packet["reason"],
            }

            bench = "/api/learning-lab/skills-bench"
            assert call(bench + query, authorized=False)[0] == 403
            assert call(bench + query, "POST", {})[0] == 405
            assert call(bench + query + "&dir=foreign")[0] == 400
            status, inventory, headers = call(bench + query)
            assert headers["Cache-Control"] == "no-store"
            assert inventory["repo_scope"] == repo
            if os.name == "nt":
                assert status == 200 and inventory["success"] is True
                assert inventory["truncated"] is False
                module_hashes = "".join(
                    hashlib.sha256(raw).hexdigest() for raw in (main, check)
                )
                assert inventory["skills"] == [
                    {
                        "skill": "example",
                        "module_count": 2,
                        "bytes": len(main) + len(check),
                        "estimated_tokens": (len(main) + len(check) + 3) // 4,
                        "instruction_list_items": 2,
                        "instruction_list_items_per_kib": round(
                            2048 / (len(main) + len(check)), 2
                        ),
                        "footprint": "2_or_3_modules",
                        "content_sha256": hashlib.sha256(
                            module_hashes.encode()
                        ).hexdigest(),
                    }
                ]
            else:
                assert status == 501 and inventory["skills"] == []
                assert "safe Windows file handles" in inventory["reason"]

            compare = bench + "/compare"
            assert call(compare)[0] == 405
            assert (
                call(compare, "POST", {"repo_scope": repo}, authorized=False)[0] == 403
            )
            assert (
                call(compare, "POST", b'{"repo_scope":"one","repo_scope":"two"}')[0]
                == 400
            )
            assert call(compare, "POST", {"repo_scope": [repo]})[0] == 400
            status, comparison, headers = call(compare, "POST", {"repo_scope": repo})
            assert status == 501 and headers["Cache-Control"] == "no-store"
            assert comparison["repo_scope"] == repo
            assert (
                comparison["results"] == []
                and comparison["all_final_gates_pass"] is None
            )
            assert comparison["status"] == "unavailable"

            tree = "/api/work-tree"
            assert call(tree + query, "POST", {})[0] == 405
            status, tree_packet, _ = call(tree + query, authorized=False)
            if os.name == "nt":
                assert status == 200 and tree_packet["success"] is True
                assert any(
                    item["path"] == "source.py" for item in tree_packet["entries"]
                )
            else:
                assert (
                    status == 400
                    and "Safe Windows file handles" in tree_packet["error"]
                )
            excerpt = (
                tree
                + "/source?"
                + urllib.parse.urlencode(
                    {
                        "dir": repo,
                        "path": "source.py",
                        "sha256": hashlib.sha256(source).hexdigest(),
                    }
                )
            )
            assert call(excerpt, authorized=False)[0] == 403
            assert call(excerpt, "POST", {})[0] == 405
            assert call(excerpt + "&line=0")[0] == 400
            if os.name == "nt":
                status, packet, _ = call(excerpt)
                assert status == 200 and (packet["start_line"], packet["end_line"]) == (
                    1,
                    61,
                )
                status, packet, _ = call(excerpt + "&line=72")
                assert status == 200 and (packet["start_line"], packet["end_line"]) == (
                    52,
                    90,
                )
                assert "# line 72" in packet["text"]
                assert call(excerpt + "&line=91")[0] == 400
            else:
                assert call(excerpt)[0] == call(excerpt + "&line=72")[0] == 409
        finally:
            process.terminate()
            try:
                process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait(timeout=5)


@contextlib.contextmanager
def removal_http(scope):
    """Run the real HTTP/IPC path; only the owned helper copy has an inert transport."""
    runtime = Path(scope["runtime"])
    repo = Path(scope["repo"])
    (repo / ".git").mkdir()
    before = b"owner before\n<!-- ANISGUARD:BEGIN -->\nmanaged\n<!-- ANISGUARD:END -->\nowner after\n"
    (repo / "AGENTS.md").write_bytes(before)
    clock = runtime / "test-clock.json"
    clock.write_text('{"elapsed":0}')
    control = runtime / "test-control.json"
    control.write_text("{}")
    helper = runtime / "Remove-Shield.ps1"
    source = helper.read_text()
    sid = _fake_com()[1].replace("'", "''")
    injection = r"""
# Test-owned inert transport; no HTTP or environment field selects it.
$testControl=Read-SchedulerJson ([IO.File]::ReadAllText((Join-Path $PSScriptRoot 'test-control.json')))
$testNow=[DateTimeOffset]::UtcNow.AddSeconds([double]$testControl.time_delta).ToString('o')
$testTransport=@{
    identity={return @{uid_or_sid='__SID__'}}
    snapshot={
        if($testControl.collision){return @{exists=$true;enabled=$false;state=0;instances=0}}
        return @{exists=$false;enabled=$false;state=0;instances=0}
    }
    register={throw 'forbidden_scheduler_register'}
    set_security={throw 'forbidden_scheduler_security'}
    set_enabled={throw 'forbidden_scheduler_enable'}
    remove={throw 'forbidden_scheduler_remove'}
    run={throw 'forbidden_process_run'}
}
$script:testWriter=${function:Write-DeactivationAtomic}
function Write-DeactivationAtomic([string]$Path,[byte[]]$Bytes,$Mode=$null){
    if($testControl.second_file_failure -and [IO.Path]::GetFileName($Path) -ceq '.copilotignore'){throw 'injected_second_file_failure'}
    & $script:testWriter $Path $Bytes $Mode
}
""".replace("__SID__", sid)
    assert source.count("if(-not $LibraryOnly){") == 1
    source = source.replace(
        "if(-not $LibraryOnly){", injection + "\nif(-not $LibraryOnly){", 1
    )
    assert source.count("Invoke-DeactivationReviewRequest (Read-CliReviewStdin)") == 1
    helper.write_text(
        source.replace(
            "Invoke-DeactivationReviewRequest (Read-CliReviewStdin)",
            "Invoke-DeactivationReviewRequest (Read-CliReviewStdin) $testTransport $testNow; if($testControl.after_apply_bad_envelope -and $packet.action -ceq 'apply'){[Console]::Out.Write('RAW_PRIVATE_TEST_OUTPUT malformed envelope');exit 1}",
            1,
        )
    )
    server = runtime / "server.ps1"
    source = server.read_text()
    assert (
        source.count(
            "function Get-AnisGuardSchedulerReviewTime { return $schedulerReviewClock.Elapsed.TotalSeconds }"
        )
        == 1
    )
    server.write_text(
        source.replace(
            "function Get-AnisGuardSchedulerReviewTime { return $schedulerReviewClock.Elapsed.TotalSeconds }",
            "function Get-AnisGuardSchedulerReviewTime { return (Read-SchedulerJson ([IO.File]::ReadAllText((Join-Path $PSScriptRoot 'test-clock.json')))).elapsed }",
            1,
        )
    )
    (runtime / "ui").mkdir()
    (runtime / "ui/index.html").write_text(
        "<html><head></head><body>isolated test</body></html>"
    )
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    env = dict(os.environ)
    env.update(
        ANISGUARD_PORT=str(port),
        ANISGUARD_USER_HOME=scope["home"],
        ANISGUARD_STATE_DIR=str(runtime / "state"),
        ANISGUARD_NO_BROWSER="1",
    )
    log_path = runtime / "remove-http-server.log"
    log = log_path.open("w", encoding="utf-8")
    process = subprocess.Popen(
        [PWSH, "-NoProfile", "-NonInteractive", "-File", str(server)],
        env=env,
        stdout=log,
        stderr=subprocess.STDOUT,
    )
    base = f"http://localhost:{port}"
    try:
        deadline = time.monotonic() + 120
        wait_for_console_marker(
            process,
            log_path,
            "AnisGuard Pro GUI Server started.",
            deadline=deadline,
            message="Isolated Remove HTTP startup marker missing",
        )
        page = wait_for_http(
            process,
            base,
            log_path,
            deadline=deadline,
            message="Isolated Remove HTTP listener did not start",
        ).decode()
        token = re.search(r'window\.__ANISGUARD_TOKEN__="([a-f0-9]+)"', page)[1]

        def call(
            payload=None,
            *,
            raw=None,
            authenticated=True,
            method="POST",
            path="/api/remove",
        ):
            request = urllib.request.Request(
                base + path,
                data=(raw if raw is not None else json.dumps(payload).encode())
                if method == "POST"
                else None,
                headers={"X-AnisGuard-Token": token} if authenticated else {},
                method=method,
            )
            try:
                response = urllib.request.urlopen(request, timeout=90)
            except urllib.error.HTTPError as error:
                response = error
            with response:
                body = response.read().decode()
                if response.status == 200:
                    assert body.count("[DEACTIVATION_RESULT]") == 1
                    assert len(body.splitlines()) == 2
                    result = json.loads(body.split("[DEACTIVATION_RESULT] ")[1])
                else:
                    result = json.loads(body)
                # Neither original private payloads nor captured pipe output enters HTTP.
                for forbidden in (
                    "before_base64",
                    '"private_plan"',
                    '"payload_hash"',
                    '"xml"',
                    '"sddl"',
                    "RAW_PRIVATE_TEST_OUTPUT",
                ):
                    assert forbidden not in body
                return response.status, result

        yield call, before, clock, control
    finally:
        process.terminate()
        try:
            process.wait(timeout=5)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait(timeout=5)
        log.close()


def removal_apply(scope, preview, **choices):
    return dict(
        dir=scope["root"],
        previewId=preview["preview_id"],
        review_token=preview["review_token"],
        **choices,
    )


def test_remove_http_original_review_apply_and_file_reverse(windows_scope):
    with removal_http(windows_scope) as (call, before, _, __):
        status, preview = call(dict(dir=windows_scope["root"], preview=True))
        assert (
            status == 200 and preview["success"] is True and preview["preview"] is True
        )
        assert re.fullmatch("[a-f0-9]{48}", preview["review_token"])
        path = Path(windows_scope["repo"]) / "AGENTS.md"
        assert path.read_bytes() == before
        status, applied = call(removal_apply(windows_scope, preview))
        assert (
            status == 200 and applied["success"] is True and applied["preview"] is False
        )
        assert applied["script_exit_code"] == 0 and applied["files_applied"] is True
        assert (
            applied["scheduler_applied"] is False
            and applied["real_os_acceptance"] is False
        )
        assert (
            b"owner before" in path.read_bytes()
            and b"ANISGUARD" not in path.read_bytes()
        )
        receipt = Path(applied["receipt_dir"])
        private = json.loads((receipt / "receipt.json").read_text())
        assert (
            private["preview_id"] == preview["preview_id"]
            and private["state"] == "applied"
        )
        assert private["scheduler_followup"] is None
        status, again = call(removal_apply(windows_scope, preview))
        assert status == 409 and again["success"] is False
        status, reverse = call(
            dict(
                dir=windows_scope["root"],
                action="reverse-preview",
                receipt_dir=str(receipt),
            )
        )
        assert (
            status == 200 and reverse["success"] is True and reverse["preview"] is True
        )
        assert reverse["schedulerUndo"] is None
        status, undone = call(
            removal_apply(
                windows_scope, reverse, action="reverse-apply", receipt_dir=str(receipt)
            )
        )
        assert (
            status == 200 and undone["success"] is True and undone["reversed"] is True
        )
        assert undone["scheduler_applied"] is False and path.read_bytes() == before


@pytest.mark.parametrize(
    "damage",
    (
        "target",
        "audit",
        "action",
        "expired",
        "private_expired",
        "source",
        "file",
        "collision",
    ),
)
def test_remove_http_review_scope_and_preflight_refusal(windows_scope, damage):
    with removal_http(windows_scope) as (call, before, clock, control):
        status, preview = call(dict(dir=windows_scope["root"], preview=True))
        assert status == 200 and preview["success"] is True
        payload = removal_apply(windows_scope, preview)
        path = Path(windows_scope["repo"]) / "AGENTS.md"
        expected = before
        if damage == "target":
            payload["dir"] = windows_scope["repo"]
        elif damage == "audit":
            payload["sweepStrays"] = True
        elif damage == "action":
            payload.update(action="reverse-apply", receipt_dir=windows_scope["root"])
        elif damage == "expired":
            clock.write_text('{"elapsed":600}')
        elif damage == "private_expired":
            control.write_text('{"time_delta":600}')
        elif damage == "source":
            with (Path(windows_scope["runtime"]) / "Enable-AutoShield.ps1").open(
                "a"
            ) as stream:
                stream.write("\n# source drift\n")
        elif damage == "file":
            expected = before + b"owner subsequent edit\n"
            path.write_bytes(expected)
        else:
            control.write_text('{"collision":true}')
        status, refused = call(payload)
        assert status == 409 and refused["success"] is False
        assert path.read_bytes() == expected
        assert not (
            Path(windows_scope["root"]) / ".anisguard-deactivation-recovery"
        ).exists()
        if damage in ("private_expired", "source", "file", "collision"):
            assert refused["script_exit_code"] == 1
            assert refused["receipt_dir"] is None
            assert refused["files_may_have_changed"] is False
            status, used = call(payload)
            assert status == 409 and used["success"] is False


def test_remove_http_partial_failure_preserves_receipt_and_reverse(windows_scope):
    with removal_http(windows_scope) as (call, before, _, control):
        path = Path(windows_scope["repo"]) / "AGENTS.md"
        second = Path(windows_scope["repo"]) / ".copilotignore"
        second_before = b"owner ignore\n# ANISGUARD:COPILOTIGNORE:BEGIN\nmanaged\n# ANISGUARD:COPILOTIGNORE:END\n"
        second.write_bytes(second_before)
        status, preview = call(dict(dir=windows_scope["root"], preview=True))
        assert status == 200 and preview["success"] is True
        control.write_text('{"second_file_failure":true}')
        status, failed = call(removal_apply(windows_scope, preview))
        assert (
            status == 200
            and failed["success"] is False
            and failed["script_exit_code"] == 1
        )
        assert (
            failed["files_applied"] is True and failed["files_may_have_changed"] is True
        )
        receipt = Path(failed["receipt_dir"])
        assert json.loads((receipt / "receipt.json").read_text())["state"] == "failed"
        assert (
            b"ANISGUARD" not in path.read_bytes()
            and second.read_bytes() == second_before
        )
        control.write_text("{}")
        status, reverse = call(
            dict(
                dir=windows_scope["root"],
                action="reverse-preview",
                receipt_dir=str(receipt),
            )
        )
        assert status == 200 and reverse["success"] is True
        status, undone = call(
            removal_apply(
                windows_scope, reverse, action="reverse-apply", receipt_dir=str(receipt)
            )
        )
        assert status == 200 and undone["success"] is True
        assert path.read_bytes() == before and second.read_bytes() == second_before


def test_remove_http_auth_and_strict_bounded_request(windows_scope):
    with removal_http(windows_scope) as (call, before, _, __):
        good = dict(dir=windows_scope["root"], preview=True)
        assert call(good, authenticated=False)[0] == 403
        assert call(method="GET")[0] == 405
        for raw in (
            b"[]",
            b'{"dir":"a","dir":"b"}',
            b'{"preview":NaN}',
            b'{"preview":Infinity}',
            b"\xff",
            b'"' + b"x" * 524288 + b'"',
        ):
            status, refused = call(raw=raw)
            assert status == 400 and refused["success"] is False
        for bad in (
            dict(good, preview=1),
            dict(good, sweepStrays="false"),
            dict(good, action="APPLY"),
            dict(dir=windows_scope["root"], previewId="1" * 64),
        ):
            status, refused = call(bad)
            assert status in (400, 409) and refused["success"] is False
        assert (Path(windows_scope["repo"]) / "AGENTS.md").read_bytes() == before
        status, preview = call(good, path="/api/panic-reset")
        assert status == 200 and preview["success"] is True
        assert (Path(windows_scope["repo"]) / "AGENTS.md").read_bytes() == before


def test_legacy_scheduler_completion_requires_authoritative_apply(windows_scope):
    # Exercise the exact source predicate used by the legacy /api/deploy followup.
    runtime = Path(windows_scope["runtime"])
    script = r"""$ErrorActionPreference='Stop'
. '__RUNTIME__/scripts/scheduler_transaction.ps1' -LibraryOnly
$tokens=$null;$errors=$null
$ast=[Management.Automation.Language.Parser]::ParseFile('__RUNTIME__/server.ps1',[ref]$tokens,[ref]$errors)
$definition=@($ast.FindAll({param($node)$node -is [Management.Automation.Language.FunctionDefinitionAst] -and $node.Name -ceq 'Test-AnisGuardSchedulerCompletion'},$true))
Invoke-Expression $definition[0].Extent.Text
$cases=Read-SchedulerJson '__CASES__'
$result=@(foreach($case in $cases){Test-AnisGuardSchedulerCompletion $case.stdout $case.exit_code})
[Console]::Out.WriteLine((ConvertTo-Json $result -Compress))
"""
    prefix = "[SCHEDULER_RESULT] "
    valid = prefix + '{"success":true,"scheduler_applied":true}'
    cases = [
        (valid, 0, True),
        (prefix + '{"success":true,"no_change":true,"state":"unchanged"}', 0, True),
        (prefix + '{"success":true,"state":"preview"}', 0, False),
        (valid, 1, False),
        (valid + "\n" + valid, 0, False),
        (prefix + '{"success":1,"scheduler_applied":true}', 0, False),
        (prefix + '{"success":true,"scheduler_applied":1}', 0, False),
        (prefix + '{"success":true,"no_change":true,"state":"preview"}', 0, False),
        (
            prefix + '{"success":true,"success":false,"scheduler_applied":true}',
            0,
            False,
        ),
        (prefix + "[]", 0, False),
        ("unmarked helper output", 0, False),
    ]
    script = script.replace("__RUNTIME__", str(runtime).replace("'", "''")).replace(
        "__CASES__",
        json.dumps(
            [dict(stdout=stdout, exit_code=code) for stdout, code, _ in cases]
        ).replace("'", "''"),
    )
    path = runtime / "scheduler-completion-case.ps1"
    path.write_text(script)
    done = subprocess.run(
        [PWSH, "-NoProfile", "-NonInteractive", "-File", str(path)],
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert done.returncode == 0, done.stderr
    assert json.loads(done.stdout) == [expected for _, __, expected in cases]


def _deactivation_ipc_output(damage):
    """Packet corruption fixtures independent of the real child transport."""
    packet = dict(
        packet_kind="anisguard_deactivation_review",
        schema_version=1,
        success=True,
        action="preflight",
        public=dict(success=True),
        private_plan=None,
    )
    mutations = {
        "extra_field": dict(extra=True),
        "wrong_action": dict(action="apply"),
        "boolean_schema": dict(schema_version=True),
        "numeric_success": dict(success=1, public=dict(success=1)),
        "public_disagreement": dict(public=dict(success=False)),
        "private_nonobject": dict(private_plan="RAW_PRIVATE_TEST_OUTPUT"),
        "private_after_preview": dict(
            private_plan=dict(payload_hash="RAW_PRIVATE_TEST_OUTPUT")
        ),
        "successful_refused": dict(action="refused"),
        "typed_refused": dict(
            action="refused",
            success=False,
            public=dict(
                success=False,
                receipt_dir="reviewed-recovery-receipt",
                files_may_have_changed=True,
            ),
        ),
    }
    packet.update(mutations.get(damage, {}))
    stdout = json.dumps(packet)
    if damage == "duplicate_key":
        return stdout.replace('"success": true', '"success": true, "success": false', 1)
    if damage == "nonfinite":
        return stdout.replace('"schema_version": 1', '"schema_version": NaN')
    if damage == "nonobject":
        return "[]"
    return stdout


@pytest.mark.parametrize(
    "damage",
    (
        "extra_field",
        "duplicate_key",
        "nonfinite",
        "nonobject",
        "wrong_action",
        "boolean_schema",
        "numeric_success",
        "public_disagreement",
        "private_nonobject",
        "private_after_preview",
        "successful_refused",
        "stdout_budget",
        "stderr_budget",
        "invalid_utf8",
        "input_budget",
        "typed_refused",
    ),
)
def test_remove_fixed_ipc_strict_envelope_and_active_pipe_bounds(windows_scope, damage):
    runtime = Path(windows_scope["runtime"])
    stdout = _deactivation_ipc_output(damage)
    control = dict(stdout=stdout, damage=damage)
    (runtime / "ipc-output.json").write_text(json.dumps(control))
    (runtime / "Remove-Shield.ps1").write_text(
        r"""param([switch]$ReviewJsonStdin)
$ErrorActionPreference='Stop'
$null=[Console]::In.ReadToEnd()
[IO.File]::WriteAllText((Join-Path $PSScriptRoot 'child-started'),'started')
$c=ConvertFrom-Json ([IO.File]::ReadAllText((Join-Path $PSScriptRoot 'ipc-output.json')))
[Console]::Error.WriteLine('RAW_PRIVATE_TEST_OUTPUT')
if($c.damage -eq 'stdout_budget'){[Console]::Out.Write(('x'*524289));exit 0}
if($c.damage -eq 'stderr_budget'){[Console]::Error.Write(('x'*524289));exit 0}
if($c.damage -eq 'invalid_utf8'){$s=[Console]::OpenStandardOutput();$s.WriteByte(255);$s.Flush();exit 0}
[Console]::Out.Write($c.stdout)
if($c.damage -eq 'typed_refused'){exit 1}
"""
    )
    harness = runtime / "ipc-boundary.ps1"
    harness.write_text(
        r"""$ErrorActionPreference='Stop'
. '__RUNTIME__/scripts/scheduler_transaction.ps1' -LibraryOnly
$tokens=$null;$errors=$null
$ast=[Management.Automation.Language.Parser]::ParseFile('__RUNTIME__/server.ps1',[ref]$tokens,[ref]$errors)
foreach($name in @('New-AnisGuardChildFailure','Invoke-AnisGuardBoundedChild','Invoke-AnisGuardDeactivationReview')){
$definition=@($ast.FindAll({param($node)$node -is [Management.Automation.Language.FunctionDefinitionAst] -and $node.Name -ceq $name},$true))
Invoke-Expression $definition[0].Extent.Text.Replace('$PSScriptRoot',"'__RUNTIME__'")
}
$request=@{action='preflight'}
if('__DAMAGE__' -eq 'input_budget'){$request.padding='x'*524288}
try{$r=Invoke-AnisGuardDeactivationReview $request;$result=@{refused=$false;public=$r.public;exit_code=$r.exit_code;private_plan=$r.private_plan}}
catch{$result=@{refused=$true;error=$_.Exception.Message}}
[Console]::Out.WriteLine((ConvertTo-Json $result -Depth 100 -Compress))
""".replace("__RUNTIME__", str(runtime).replace("'", "''")).replace(
            "__DAMAGE__", damage
        )
    )
    done = subprocess.run(
        [PWSH, "-NoProfile", "-NonInteractive", "-File", str(harness)],
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert done.returncode == 0, done.stderr
    result = json.loads(done.stdout)
    assert "RAW_PRIVATE_TEST_OUTPUT" not in done.stdout
    if damage == "typed_refused":
        assert result["refused"] is False and result["public"]["success"] is False
        assert result["exit_code"] == result["public"]["script_exit_code"] == 1
        assert result["public"]["receipt_dir"] == "reviewed-recovery-receipt"
        assert (
            result["public"]["files_may_have_changed"] is True
            and result["private_plan"] is None
        )
    else:
        assert result["refused"] is True
        assert result["error"] in (
            "deactivation_request_too_large",
            "deactivation_transport_or_envelope_failure",
        )
        if damage == "input_budget":
            assert not (runtime / "child-started").exists()


def test_remove_http_lost_apply_result_requires_inspection(windows_scope):
    with removal_http(windows_scope) as (call, before, _, control):
        status, preview = call(dict(dir=windows_scope["root"], preview=True))
        assert status == 200 and preview["success"] is True
        control.write_text('{"after_apply_bad_envelope":true}')
        status, unverified = call(removal_apply(windows_scope, preview))
        assert status == 409 and unverified["success"] is False
        assert unverified["outcome"] == "unverified_requires_inspection"
        assert unverified["inspection_required"] is True
        assert unverified["recovery_requires_inspection"] is True
        assert unverified["files_may_have_changed"] is True
        path = Path(windows_scope["repo"]) / "AGENTS.md"
        assert path.read_bytes() != before and b"ANISGUARD" not in path.read_bytes()
        receipts = list(
            (Path(windows_scope["root"]) / ".anisguard-deactivation-recovery").glob(
                "*/receipt.json"
            )
        )
        assert len(receipts) == 1
        assert json.loads(receipts[0].read_text())["state"] == "applied"
        status, used = call(removal_apply(windows_scope, preview))
        assert status == 409 and used["inspection_required"] is False
        control.write_text("{}")
        status, reverse = call(
            dict(
                dir=windows_scope["root"],
                action="reverse-preview",
                receipt_dir=str(receipts[0].parent),
            )
        )
        assert status == 200 and reverse["success"] is True
        status, restored = call(
            removal_apply(
                windows_scope,
                reverse,
                action="reverse-apply",
                receipt_dir=str(receipts[0].parent),
            )
        )
        assert (
            status == 200
            and restored["success"] is True
            and path.read_bytes() == before
        )


@pytest.mark.parametrize(
    "case",
    (
        "unicode",
        "nonzero",
        "timeout",
        "stdout_limit",
        "stderr_limit",
        "utf8_error",
        "boundary",
        "input_limit",
        "missing_program",
    ),
)
def test_actual_bounded_deployment_child_contract(windows_scope, case):
    runtime = Path(windows_scope["runtime"])
    scratch = runtime / "child-scratch"
    scratch.mkdir()
    marker = scratch / "child-pid"
    script = runtime / "disposable-child.ps1"
    script.write_text(
        r"""param([string]$Case,[string]$Text,[string]$PidFile)
[IO.File]::WriteAllText($PidFile,[string]$PID)
switch -CaseSensitive ($Case){
    'unicode' {[Console]::Out.Write($Text);[Console]::Error.Write([char]0x00e9)}
    'nonzero' {[Console]::Out.Write('finite stdout');[Console]::Error.Write('finite stderr');exit 7}
    'timeout' {Start-Sleep -Seconds 30}
    'stdout_limit' {[Console]::Out.Write(('x'*524289))}
    'stderr_limit' {[Console]::Error.Write(('x'*524289))}
    'utf8_error' {$s=[Console]::OpenStandardOutput();$s.WriteByte(255);$s.Flush()}
    'boundary' {[Console]::Out.Write(('x'*524288))}
}
"""
    )
    data = dict(
        case=case,
        script=str(script),
        scratch=str(scratch),
        marker=str(marker),
        text="é 中 🔒 literal ' $(ignored) ` backslash\\",
    )
    (runtime / "child-case.json").write_text(json.dumps(data))
    harness = runtime / "actual-bounded-child.ps1"
    harness.write_text(
        r"""$ErrorActionPreference='Stop'
. '__RUNTIME__/scripts/scheduler_transaction.ps1' -LibraryOnly
$case=Read-SchedulerJson ([IO.File]::ReadAllText('__RUNTIME__/child-case.json'))
$tokens=$null;$errors=$null
$ast=[Management.Automation.Language.Parser]::ParseFile('__RUNTIME__/server.ps1',[ref]$tokens,[ref]$errors)
foreach($name in @('New-AnisGuardChildFailure','Invoke-AnisGuardBoundedChild','Invoke-AnisGuardDeploymentChild')){
    $d=@($ast.FindAll({param($n)$n -is [Management.Automation.Language.FunctionDefinitionAst] -and $n.Name -ceq $name},$true))
    # Successful cold PowerShell launches can exceed 4s on a loaded machine.
    # Only the intentional timeout keeps a short deadline.
    $limit=if($case.case -ceq 'timeout'){'4'}else{'30'}
    Invoke-Expression $d[0].Extent.Text.Replace('[double]$TimeoutSeconds=600',('[double]$TimeoutSeconds='+$limit))
}
$timer=[Diagnostics.Stopwatch]::StartNew()
try{
    if($case.case -ceq 'missing_program'){
        $info=New-Object Diagnostics.ProcessStartInfo
        $info.FileName=Join-Path $case.scratch 'absent-executable'
        $info.UseShellExecute=$false;$info.RedirectStandardOutput=$true;$info.RedirectStandardError=$true
        $r=Invoke-AnisGuardBoundedChild $info
    } else {
        $args=@{Case=$case.case;Text=$case.text;PidFile=$case.marker}
        if($case.case -ceq 'input_limit'){$args.Text='x'*524288}
        $r=Invoke-AnisGuardDeploymentChild $case.script $args $case.scratch
    }
    $result=@{refused=$false;exit_code=$r.exit_code;stdout=$r.stdout;stderr=$r.stderr}
}catch{$result=@{refused=$true;error=$_.Exception.Message;metadata_keys=@($_.Exception.Data.Keys | Sort-Object);error_code=$_.Exception.Data['error_code'];child_started=$_.Exception.Data['child_started']}}
$result.elapsed=$timer.Elapsed.TotalSeconds
$result.child_alive=$false
if([IO.File]::Exists($case.marker)){
    try{$child=[Diagnostics.Process]::GetProcessById([int][IO.File]::ReadAllText($case.marker));$result.child_alive=-not $child.HasExited;$child.Dispose()}catch{}
}
$result.argument_files=@(Get-ChildItem -LiteralPath $case.scratch -Filter '*.json').Count
[Console]::Out.WriteLine((ConvertTo-Json $result -Compress))
""".replace("__RUNTIME__", str(runtime).replace("'", "''"))
    )
    done = subprocess.run(
        [PWSH, "-NoProfile", "-NonInteractive", "-File", str(harness)],
        capture_output=True,
        text=True,
        timeout=90,
    )
    assert done.returncode == 0, done.stderr
    result = json.loads(done.stdout)
    assert result["child_alive"] is False and result["argument_files"] == 0
    if case in ("unicode", "nonzero", "boundary"):
        assert result["refused"] is False
        assert result["exit_code"] == (7 if case == "nonzero" else 0)
        assert result["stdout"] == (
            data["text"]
            if case == "unicode"
            else "finite stdout"
            if case == "nonzero"
            else "x" * 524288
        )
        assert result["stderr"] == (
            "é" if case == "unicode" else "finite stderr" if case == "nonzero" else ""
        )
    else:
        expected = {
            "timeout": "child_timeout",
            "stdout_limit": "child_output_limit",
            "stderr_limit": "child_output_limit",
            "utf8_error": "child_io_failure",
            "input_limit": "child_input_limit",
            "missing_program": "child_io_failure",
        }[case]
        assert (
            result["refused"] is True
            and result["error"] == result["error_code"] == expected
        )
        assert result["metadata_keys"] == ["child_started", "error_code"]
        assert result["child_started"] is (
            case not in ("input_limit", "missing_program")
        )
        assert result["elapsed"] < 9


def test_deployment_lost_apply_output_preserves_recovery_without_retry(windows_scope):
    result = invoke(
        windows_scope,
        r"""$modulePath=Join-Path $w.runtime 'scripts/deployment_transaction.ps1'
[IO.File]::WriteAllText($modulePath,@'
param([string]$RequestFile)
$r=ConvertFrom-Json ([IO.File]::ReadAllText($RequestFile))
if($r.action -eq 'preview'){[Console]::Out.WriteLine((ConvertTo-Json @{success=$true;preview_id=('a'*64);paths=@()} -Compress));exit 0}
if($r.action -eq 'apply'){
    [IO.File]::AppendAllText((Join-Path $r.root 'apply-calls'),'apply')
    $recovery=Join-Path $r.root 'preserved-test-receipt';[void][IO.Directory]::CreateDirectory($recovery)
    [IO.File]::WriteAllText((Join-Path $recovery 'receipt.json'),'{"state":"applied","preserved":true}')
    [IO.File]::WriteAllText((Join-Path $r.repos[0] 'AGENTS.md'),'child changed bytes')
    [Console]::Out.Write('RAW_PRIVATE_TEST_OUTPUT malformed apply output');exit 0
}
throw 'unexpected test action'
'@)
foreach($name in @('Invoke-AnisGuardBoundedChild','Invoke-AnisGuardDeploymentChild')){
    $d=@($ast.FindAll({param($n)$n -is [Management.Automation.Language.FunctionDefinitionAst] -and $n.Name -ceq $name},$true))
    Invoke-Expression $d[0].Extent.Text
}
$p=New-TestPreview
$a=Apply-TestPreview $p
$retry='';try{$null=Apply-TestPreview $p}catch{$retry='refused'}
$result=@{applied=$a;retry=$retry;reviews=$schedulerReviews.Count;bytes=[IO.File]::ReadAllText((Join-Path $w.repo 'AGENTS.md'));receipt=Read-SchedulerJson ([IO.File]::ReadAllText((Join-Path $w.root 'preserved-test-receipt/receipt.json')));apply_calls=[IO.File]::ReadAllText((Join-Path $w.root 'apply-calls'));scheduler_calls=@($folder.Calls)}""",
    )
    assert result["applied"]["success"] is False
    assert result["applied"]["inspection_required"] is True
    assert result["applied"]["files_may_have_changed"] is True
    assert result["applied"]["outcome"] == "unverified_requires_inspection"
    assert result["applied"]["receipt_dir"] is None
    assert result["retry"] == "refused" and result["reviews"] == 0
    assert result["apply_calls"] == "apply" and result["bytes"] == "child changed bytes"
    assert result["receipt"] == dict(state="applied", preserved=True)
    assert not any(
        call in ("register", "remove", "set_enabled")
        for call in result["scheduler_calls"]
    )
    assert "RAW_PRIVATE_TEST_OUTPUT" not in json.dumps(result)


def test_deployment_actual_index_budget_retains_known_receipt_link(windows_scope):
    result = invoke(
        windows_scope,
        r"""$realChild=@($ast.FindAll({param($n)$n -is [Management.Automation.Language.FunctionDefinitionAst] -and $n.Name -ceq 'Invoke-AnisGuardDeploymentChild'},$true))[0].Extent.Text.Replace('function Invoke-AnisGuardDeploymentChild','function Invoke-TestActualChild')
Invoke-Expression $realChild
$d=@($ast.FindAll({param($n)$n -is [Management.Automation.Language.FunctionDefinitionAst] -and $n.Name -ceq 'Invoke-AnisGuardBoundedChild'},$true));Invoke-Expression $d[0].Extent.Text
$script:originalTestChild=${function:Invoke-AnisGuardDeploymentChild}
function Invoke-AnisGuardDeploymentChild($Script,$Parameters,$Scratch){
    if([IO.Path]::GetFileName($Script) -ceq 'Deploy-Shield.ps1'){return Invoke-TestActualChild $Script $Parameters $Scratch}
    return & $script:originalTestChild $Script $Parameters $Scratch
}
[IO.File]::WriteAllText((Join-Path $w.runtime 'Deploy-Shield.ps1'),@'
param([string]$TargetDirectory,[switch]$NonInteractive,[string]$RepoListFile,[switch]$IndexOnly)
[IO.File]::AppendAllText((Join-Path $TargetDirectory 'index-calls'),'index')
[Console]::Error.Write(('x'*524289))
'@)
$p=New-TestPreview;$a=Apply-TestPreview $p
$file=Read-UniqueJson ([IO.File]::ReadAllText((Join-Path $a.receipt_dir 'receipt.json')))
$result=@{outcome=$a;file=$file;file_calls=$fileCalls;index_calls=[IO.File]::ReadAllText((Join-Path $w.root 'index-calls'));scheduler_calls=@($folder.Calls)}""",
    )
    assert (
        result["outcome"]["success"] is False
        and result["outcome"]["files_applied"] is True
    )
    assert result["outcome"]["inspection_required"] is True
    assert result["outcome"]["scheduler_applied"] is False
    assert result["file"]["state"] == "applied"
    assert result["file"]["scheduler_followup"]["state"] == "pending"
    assert result["file_calls"] == 1 and result["index_calls"] == "index"
    assert not any(
        call in ("register", "remove", "set_enabled")
        for call in result["scheduler_calls"]
    )
    assert len(result["outcome"]["log"]) < 256


def test_deployment_lost_final_link_keeps_verified_schedule_receipt(windows_scope):
    result = invoke(
        windows_scope,
        r"""$script:originalTestChild=${function:Invoke-AnisGuardDeploymentChild};$linkCalls=0
function Invoke-AnisGuardDeploymentChild($Script,$Parameters,$Scratch){
    $r=& $script:originalTestChild $Script $Parameters $Scratch
    if([IO.Path]::GetFileName($Script) -ceq 'deployment_transaction.ps1'){
        $request=Read-UniqueJson ([IO.File]::ReadAllText($Parameters.RequestFile))
        if($request.action -ceq 'set-scheduler-followup'){$script:linkCalls++;if($script:linkCalls -eq 2){throw (New-AnisGuardChildFailure 'child_output_limit' $true)}}
    }
    return $r
}
$p=New-TestPreview;$a=Apply-TestPreview $p
$file=Read-UniqueJson ([IO.File]::ReadAllText((Join-Path $a.receipt_dir 'receipt.json')))
$schedule=Read-SchedulerJson ([IO.File]::ReadAllText((Join-Path $a.scheduler_receipt_dir 'receipt.json')))
$result=@{outcome=$a;file=$file;schedule_state=$schedule.state;link_calls=$linkCalls;file_calls=$fileCalls;index_calls=$indexCalls}""",
    )
    assert result["outcome"]["success"] is False
    assert result["outcome"]["inspection_required"] is True
    assert result["outcome"]["scheduler_applied"] is True
    assert result["outcome"]["scheduler"]["success"] is True
    assert result["schedule_state"] == "applied"
    assert result["file"]["scheduler_followup"]["state"] == "applied"
    assert result["link_calls"] == 2
    assert result["file_calls"] == result["index_calls"] == 1


@pytest.mark.parametrize("case", ("timeout", "output"))
def test_child_cleanup_failure_keeps_original_started_evidence(windows_scope, case):
    runtime = Path(windows_scope["runtime"])
    scratch = runtime / "cleanup-child"
    scratch.mkdir()
    child = runtime / "cleanup-producer.ps1"
    child.write_text(
        "Start-Sleep -Seconds 30"
        if case == "timeout"
        else "[Console]::Out.Write(('x'*524289))"
    )
    harness = runtime / "cleanup-child-case.ps1"
    harness.write_text(
        r"""$ErrorActionPreference='Stop'
. '__RUNTIME__/scripts/scheduler_transaction.ps1' -LibraryOnly
$tokens=$null;$errors=$null
$ast=[Management.Automation.Language.Parser]::ParseFile('__RUNTIME__/server.ps1',[ref]$tokens,[ref]$errors)
foreach($name in @('New-AnisGuardChildFailure','Invoke-AnisGuardBoundedChild','Invoke-AnisGuardDeploymentChild')){
    $d=@($ast.FindAll({param($n)$n -is [Management.Automation.Language.FunctionDefinitionAst] -and $n.Name -ceq $name},$true))
    $text=$d[0].Extent.Text.Replace('[double]$TimeoutSeconds=600','[double]$TimeoutSeconds=__LIMIT__')
    if($name -ceq 'Invoke-AnisGuardDeploymentChild'){
        if(($text.Split('[IO.File]::Delete($argumentFile)').Count-1) -ne 1){throw 'cleanup_injection_mismatch'}
        $text=$text.Replace('[IO.File]::Delete($argumentFile)',"throw 'injected_owned_argument_cleanup_failure'")
    }
    Invoke-Expression $text
}
try{$null=Invoke-AnisGuardDeploymentChild '__RUNTIME__/cleanup-producer.ps1' @{} '__RUNTIME__/cleanup-child';throw 'expected_child_failure'}
catch{$result=@{error=$_.Exception.Message;code=$_.Exception.Data['error_code'];started=$_.Exception.Data['child_started'];keys=@($_.Exception.Data.Keys | Sort-Object);remaining=@(Get-ChildItem -LiteralPath '__RUNTIME__/cleanup-child' -Filter '*.json').Count}}
[Console]::Out.WriteLine((ConvertTo-Json $result -Compress))
""".replace("__RUNTIME__", str(runtime).replace("'", "''")).replace(
            "__LIMIT__", "4" if case == "timeout" else "30"
        )
    )
    done = subprocess.run(
        [PWSH, "-NoProfile", "-NonInteractive", "-File", str(harness)],
        capture_output=True,
        text=True,
        timeout=90,
    )
    assert done.returncode == 0, done.stderr
    result = json.loads(done.stdout)
    expected = "child_timeout" if case == "timeout" else "child_output_limit"
    assert result["error"] == result["code"] == expected
    assert result["started"] is True and result["keys"] == [
        "child_started",
        "error_code",
    ]
    assert result["remaining"] == 1
    # The test owns this intentionally retained transport file.
    for path in scratch.glob("*.json"):
        path.unlink()


@pytest.mark.parametrize("unknown", (False, True))
def test_scratch_cleanup_failure_preserves_known_receipt_outcome(
    windows_scope, unknown
):
    setup = r"""$definition=@($ast.FindAll({param($n)$n -is [Management.Automation.Language.FunctionDefinitionAst] -and $n.Name -ceq 'Invoke-AnisGuardDeploymentPlan'},$true))[0].Extent.Text
if(($definition.Split('[IO.Directory]::Delete($scratch,$true)').Count-1) -ne 1){throw 'cleanup_injection_mismatch'}
$definition=$definition.Replace('[IO.Directory]::Delete($scratch,$true)',"throw 'injected_owned_scratch_cleanup_failure'")
Invoke-Expression $definition.Replace('$PSScriptRoot','$w.runtime')
$script:originalTestChild=${function:Invoke-AnisGuardDeploymentChild}
$script:testScratchPaths=New-Object 'Collections.Generic.List[string]'
function Invoke-AnisGuardDeploymentChild($Script,$Parameters,$Scratch){
    if(-not $script:testScratchPaths.Contains($Scratch)){$script:testScratchPaths.Add($Scratch)}
    return & $script:originalTestChild $Script $Parameters $Scratch
}
$p=New-TestPreview;$a=Apply-TestPreview $p
"""
    if unknown:
        setup += r"""$r=Invoke-AnisGuardDeploymentPlan ([pscustomobject]@{dir=$w.root;action='reverse-preview';receipt_dir=$a.receipt_dir})
$script:priorTrackedChild=${function:Invoke-AnisGuardDeploymentChild}
function Invoke-AnisGuardDeploymentChild($Script,$Parameters,$Scratch){
    $child=& $script:priorTrackedChild $Script $Parameters $Scratch
    if([IO.Path]::GetFileName($Script) -ceq 'deployment_transaction.ps1'){
        $request=Read-UniqueJson ([IO.File]::ReadAllText($Parameters.RequestFile))
        if($request.action -ceq 'reverse'){throw (New-AnisGuardChildFailure 'child_output_limit' $true)}
    }
    return $child
}
$a=Invoke-AnisGuardDeploymentPlan ([pscustomobject]@{dir=$w.root;action='reverse';receipt_dir=$a.receipt_dir;preview_id=$r.preview_id})
"""
    setup += r"""$file=Read-UniqueJson ([IO.File]::ReadAllText((Join-Path $a.receipt_dir 'receipt.json')))
$result=@{outcome=$a;file=$file;scratch_count=$script:testScratchPaths.Count;file_exists=[IO.File]::Exists((Join-Path $w.repo 'AGENTS.md'))}
foreach($ownedPath in $script:testScratchPaths){[IO.Directory]::Delete($ownedPath,$true)}
"""
    result = invoke(windows_scope, setup)
    assert result["outcome"]["scratch_cleanup_pending"] is True
    assert result["outcome"]["cleanup_error"] == "owned_request_cleanup_failed"
    assert result["outcome"]["inspection_required"] is True
    assert result["outcome"]["receipt_dir"]
    assert result["scratch_count"] >= 2
    if unknown:
        assert result["outcome"]["success"] is False
        assert result["outcome"]["files_may_have_changed"] is True
        assert result["outcome"]["outcome"] == "unverified_requires_inspection"
        assert result["file"]["state"] == "reversed" and result["file_exists"] is False
    else:
        assert result["outcome"]["success"] is True
        assert result["outcome"]["scheduler_applied"] is True
        assert result["outcome"]["scheduler_receipt_dir"]
        assert result["file"]["state"] == "applied" and result["file_exists"] is True


@pytest.mark.parametrize("malformed", (False, True))
def test_actual_ps_http_optimizer_jsonc_and_advanced_preservation(
    windows_scope, malformed
):
    runtime = Path(windows_scope["runtime"])
    appdata = runtime / "appdata"
    settings = appdata / "Code/User/settings.json"
    settings.parent.mkdir(parents=True)
    advanced = (
        "false"
        if malformed
        else '{"authPermissions":"minimal","custom":{"owner":"keep"},"workspaceIndexing":true}'
    )
    before = (
        '// owner comment\n{\n"url":"https://example.test/a//b",\n/* owner block */\n"quoted":"// literal /* keep */",\n"github.copilot.advanced":'
        + advanced
        + "\n}\n"
    ).encode()
    settings.write_bytes(before)
    original_mtime = settings.stat().st_mtime_ns
    (runtime / "ui").mkdir()
    (runtime / "ui/index.html").write_text(
        "<html><head></head><body>owned optimizer gate</body></html>"
    )
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    env = dict(os.environ)
    env.update(
        ANISGUARD_PORT=str(port),
        ANISGUARD_USER_HOME=windows_scope["home"],
        ANISGUARD_STATE_DIR=str(runtime / "optimizer-state"),
        ANISGUARD_NO_BROWSER="1",
        APPDATA=str(appdata),
        USERPROFILE=windows_scope["home"],
    )
    log_path = runtime / "optimizer-http-server.log"
    log = log_path.open("w", encoding="utf-8")
    process = subprocess.Popen(
        [PWSH, "-NoProfile", "-NonInteractive", "-File", str(runtime / "server.ps1")],
        env=env,
        stdout=log,
        stderr=subprocess.STDOUT,
    )
    base = f"http://localhost:{port}"
    try:
        deadline = time.monotonic() + 120
        wait_for_console_marker(
            process,
            log_path,
            "AnisGuard Pro GUI Server started.",
            deadline=deadline,
            message="Owned optimizer HTTP startup marker missing",
        )
        page = wait_for_http(
            process,
            base,
            log_path,
            deadline=deadline,
            message="Owned optimizer HTTP listener did not start",
        ).decode()
        token = re.search(r'window\.__ANISGUARD_TOKEN__="([a-f0-9]+)"', page)[1]
        request = urllib.request.Request(
            base + "/api/optimize-vscode",
            data=json.dumps(
                dict(enableCompletions=True, config={"cb-wsindex": True})
            ).encode(),
            headers={"X-AnisGuard-Token": token, "Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(request, timeout=15) as response:
            result = json.loads(response.read())
        assert result["client_acceptance"] == "unverified"
        if malformed:
            assert result["success"] is False and result["outcome"] == "not_applied"
            assert result["optimized_count"] == 0 and result["skipped_count"] == 1
            assert (
                settings.read_bytes() == before
                and settings.stat().st_mtime_ns == original_mtime
            )
        else:
            assert result["success"] is True and result["outcome"] == "applied"
            assert result["optimized_count"] == 1 and result["skipped_count"] == 0
            current = json.loads(settings.read_text())
            assert (
                current["url"] == "https://example.test/a//b"
                and current["quoted"] == "// literal /* keep */"
            )
            assert current["github.copilot.advanced"] == dict(
                authPermissions="minimal",
                custom=dict(owner="keep"),
                workspaceIndexing=False,
            )
        backups = list((runtime / "optimizer-state/backups").glob("*.bak"))
        assert len(backups) == 1 and backups[0].read_bytes() == before
    finally:
        process.terminate()
        try:
            process.wait(timeout=5)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait(timeout=5)
        log.close()
