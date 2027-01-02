"Windows scheduler source exercised via injected COM; no OS task registration."

from __future__ import annotations

import base64
import json
import os
import shutil
import subprocess
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
PWSH = shutil.which("pwsh")
pytestmark = pytest.mark.skipif(not PWSH, reason="PowerShell unavailable")
SID = "S-1-5-21-1000"
if os.name == "nt" and PWSH:
    # Use the scratch-directory owner's identity; Task Scheduler stays entirely fake.
    SID = subprocess.run(
        [
            PWSH,
            "-NoProfile",
            "-NonInteractive",
            "-Command",
            (
                "[Console]::Out.Write([Security.Principal.WindowsIdenti"
                "ty]::GetCurrent().User.Value)"
            ),
        ],
        capture_output=True,
        text=True,
        check=True,
        timeout=60,
    ).stdout
NOW = "2026-10-06T09:00:00Z"

FAKE_COM = (
    "\n"
    "using System;\n"
    "using System.IO;\n"
    "using System.Collections.Generic;\n"
    "using System.Xml;\n"
    "public class SchedulerFakePrincipal { public string UserId; "
    'public string GroupId=""; public int LogonType=3; public int '
    "RunLevel=0; }\n"
    "public class SchedulerFakeDefinition { public "
    "SchedulerFakePrincipal Principal=new SchedulerFakePrincipal(); }\n"
    "public class SchedulerFakeInstances { public int Count; }\n"
    "public class SchedulerFakeTask {\n"
    '    public string Name="AnisGuard Auto-Shield";\n'
    "    public string Xml;\n"
    "    public string Sddl;\n"
    "    public int State=1;\n"
    "    public int InstanceCount;\n"
    "    public SchedulerFakeDefinition Definition=new "
    "SchedulerFakeDefinition();\n"
    "    public SchedulerFakeFolder Folder;\n"
    "    private bool enabled;\n"
    "    public bool Enabled {get{return enabled;} set{\n"
    '        Folder.Calls.Add("enabled:"+value.ToString().ToLowerInvari'
    'ant()); Folder.Before("enable");\n'
    "        enabled=value; State=value?3:1;\n"
    "        var doc=new XmlDocument();doc.PreserveWhitespace=true;doc."
    "LoadXml(Xml);\n"
    "        doc.SelectSingleNode(\"/*[local-name()='Task']/*[local-name"
    "()='Settings']/*[local-name()='Enabled']\").InnerText=value?\"true\":"
    '"false";\n'
    '        Xml=doc.OuterXml;Folder.After("enable");\n'
    "    }}\n"
    "    public void Load(string xml,string sddl,bool enabledValue) {\n"
    "        Xml=xml;Sddl=sddl;enabled=enabledValue;State=enabled?3:1;\n"
    "        var doc=new XmlDocument();doc.PreserveWhitespace=true;doc."
    "LoadXml(Xml);\n"
    "        var principal=doc.SelectSingleNode(\"/*[local-name()='Task'"
    "]/*[local-name()='Principals']/*[local-name()='Principal']\");\n"
    '        Definition.Principal.UserId=principal.SelectSingleNode("*['
    "local-name()='UserId']\").InnerText;\n"
    "    }\n"
    "    public string GetSecurityDescriptor(int flags) {\n"
    '        Folder.Calls.Add("get_security:"+flags);\n'
    "        if(Folder.SecurityReadFails || flags!=15)throw new "
    'Exception("injected_security_read_failure");return Sddl;\n'
    "    }\n"
    "    public SchedulerFakeInstances GetInstances(int flags){return "
    "new SchedulerFakeInstances{Count=InstanceCount};}\n"
    "    public void SetSecurityDescriptor(string sddl,int flags) {\n"
    '        Folder.Calls.Add("set_security:"+flags);Folder.Before("sec'
    'urity");Sddl=sddl;Folder.After("security");\n'
    "    }\n"
    "}\n"
    "public class SchedulerFakeFolder {\n"
    "    public SchedulerFakeTask Task;\n"
    "    public List<string> Calls=new List<string>();\n"
    "    public string FailBefore;\n"
    "    public string FailAfter;\n"
    "    public bool SecurityReadFails;\n"
    "    public bool EnumerationFails;\n"
    "    public string ReceiptPath;\n"
    "    public bool PendingBeforeMutation;\n"
    "    public void Before(string action){if(FailBefore==action){FailB"
    'efore=null;throw new Exception("injected_before_"+action);}}\n'
    "    public void After(string action){if(FailAfter==action){FailAft"
    'er=null;throw new Exception("injected_after_"+action);}}\n'
    "    public SchedulerFakeTask[] GetTasks(int "
    'flags){Calls.Add("enumerate:"+flags);if(EnumerationFails)throw '
    'new Exception("injected_enumeration_failure");return '
    "Task==null?new SchedulerFakeTask[0]:new[]{Task};}\n"
    "    public SchedulerFakeTask GetTask(string name){if(Task==null "
    '|| Task.Name!=name)throw new Exception("missing_fake_task");return'
    " Task;}\n"
    "    public SchedulerFakeTask RegisterTask(string name,string "
    "xml,int flags,string userId,object password,int logonType,string "
    "sddl){\n"
    '        Calls.Add("register:"+flags);Before("register");\n'
    "        if(ReceiptPath!=null){var receipt=Path.Combine(ReceiptPath"
    ',"receipt.json");PendingBeforeMutation=File.Exists(Path.Combine(Re'
    'ceiptPath,"before.json")) && File.Exists(receipt) && '
    '(File.ReadAllText(receipt).Contains("\\"state\\":\\"pending\\"")||File'
    '.ReadAllText(receipt).Contains("\\"state\\":\\"reversing\\""));if(!Pen'
    'dingBeforeMutation)throw new Exception("missing_pending_receipt");'
    "}\n"
    "        if(logonType!=3 || password!=null || (flags&8)==0 || "
    "(flags&16)==0 || (flags&32)==0)throw new "
    'Exception("unsafe_registration_protocol");\n'
    "        var doc=new XmlDocument();doc.PreserveWhitespace=true;doc."
    "LoadXml(xml);doc.SelectSingleNode(\"/*[local-name()='Task']/*[local"
    "-name()='Settings']/*[local-name()='Enabled']\").InnerText=\"false\";"
    "\n"
    "        Task=new SchedulerFakeTask{Folder=this,Name=name};Task.Loa"
    'd(doc.OuterXml,sddl,false);After("register");return Task;\n'
    "    }\n"
    "    public void DeleteTask(string name,int "
    'flags){Calls.Add("remove");Before("remove");Task=null;After("remov'
    'e");}\n'
    "}\n"
    "public class SchedulerFakeService {public SchedulerFakeFolder "
    "Folder=new SchedulerFakeFolder();public SchedulerFakeFolder "
    'GetFolder(string path){if(path!="\\\\")throw new '
    'Exception("wrong_fake_folder");return Folder;}}\n'
)


@pytest.fixture
def workspace(tmp_path):
    root = tmp_path / "projects"
    root.mkdir()
    repo = root / "selected"
    repo.mkdir()
    runtime = tmp_path / "runtime"
    runtime.mkdir()
    home = tmp_path / "home"
    home.mkdir()
    names = [
        "scripts/scheduler_transaction.ps1",
        "scripts/deployment_transaction.ps1",
        "Enable-AutoShield.ps1",
        "Deploy-Shield.ps1",
        "workflow_contract.json",
        "global_context_contract.json",
    ]
    from anisguard.paths import resolve_runtime_script

    for name in names:
        target = runtime / name
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(resolve_runtime_script(ROOT, name), target)
    return {
        "root": str(root),
        "repos": [str(repo)],
        "runtime": str(runtime),
        "user_root": str(home),
        "config": {},
        "now": NOW,
    }


def ps(workspace, body, *, config=None):
    request = dict(workspace)
    if config is not None:
        request["config"] = config
    harness = Path(workspace["runtime"]).parent / "case.ps1"
    quoted = json.dumps(request, ensure_ascii=False).replace("'", "''")
    adapter = str(ROOT / "scripts/scheduler_transaction.ps1").replace("'", "''")
    script = (
        "$ErrorActionPreference='Stop'\n"
        ". '"
        f"{adapter}"
        "' -LibraryOnly\n"
        "Add-Type -TypeDefinition @'\n"
        f"{FAKE_COM}"
        "\n"
        "'@\n"
        "$w=Read-SchedulerJson '"
        f"{quoted}"
        "'\n"
        "$service=[SchedulerFakeService]::new();$folder=$service.Folder"
        "\n"
        "$transport=New-SchedulerComTransport $service '"
        f"{SID}"
        "'\n"
        "function New-TestPlan($Config=$w.config,[bool]$Enable=$true,$T"
        "ime=$w.now) {return Prepare-SchedulerTransaction $w.root "
        "@($w.repos) $Config $w.runtime $w.user_root $Enable "
        "'windows_task' $transport $Time}\n"
        "function Apply-TestPlan($Plan) {$folder.ReceiptPath=$Plan.rece"
        "ipt_dir;return Apply-SchedulerTransaction $Plan "
        "$Plan.preview_id $transport $w.now}\n"
        "function Read-TestReceipt($Result) {return Read-SchedulerJson "
        "([IO.File]::ReadAllText((Join-Path $Result.receipt_dir "
        "'receipt.json')))}\n"
        "function Reverse-TestApply($Result) "
        "{$preview=Reverse-SchedulerTransaction $w.root "
        "$Result.receipt_dir '' $w.user_root $transport $w.now;return "
        "Reverse-SchedulerTransaction $w.root $Result.receipt_dir "
        "$preview.preview_id $w.user_root $transport $w.now}\n"
        "try {\n"
        f"{body}"
        "\n"
        "[Console]::Out.WriteLine((ConvertTo-SchedulerCanonical "
        "$result))\n"
        "} catch {\n"
        "[Console]::Out.WriteLine((ConvertTo-SchedulerCanonical "
        "@{error=$_.Exception.Message;line=$_.InvocationInfo.ScriptLine"
        "Number;detail=$_.ScriptStackTrace;calls=@($folder.Calls)}))\n"
        "exit 3\n"
        "}\n"
    )
    harness.write_text(script)
    done = subprocess.run(
        [PWSH, "-NoProfile", "-NonInteractive", "-File", str(harness)],
        capture_output=True,
        text=True,
        timeout=120,
    )
    assert done.stdout.strip(), done.stderr
    try:
        packet = json.loads(done.stdout)
    except json.JSONDecodeError:
        pytest.fail(
            f"Non-JSON adapter output: {done.stdout[:3000]} / {done.stderr[:1000]}"
        )
    return packet


def test_prepare_stable_redacted_and_no_writes(workspace):
    value = ps(
        workspace,
        (
            "$first=New-TestPlan;$second=New-TestPlan $w.config $true "
            "'2026-10-06T09:00:02Z'\n"
            "$result=@{first=$first;second=$second;public=(Get-Schedule"
            "rPublicPreview $first);created=(Test-Path (Join-Path "
            "$w.user_root '.anisguard'));calls=@($folder.Calls)}"
        ),
    )
    assert "error" not in value, value
    assert value["first"]["preview_id"] == value["second"]["preview_id"]
    assert value["first"]["manifest"]["run_id"] == value["second"]["manifest"]["run_id"]
    assert value["first"]["receipt_dir"] != value["second"]["receipt_dir"]
    assert value["first"]["valid_until"].startswith("2026-10-06T09:10:00")
    job = value["public"]["jobs"][0]
    assert {key: job[key] for key in ("job_id", "kind", "scope")} == {
        "job_id": "autosweep",
        "kind": "only_new_deploy",
        "scope": workspace["root"],
    }
    assert job["command"][0] == "powershell.exe" and "-RunManifest" in job["command"]
    public = value["public"]
    assert public["user_root"] == workspace["user_root"] and public[
        "user_identity"
    ] == {"uid_or_sid": SID}
    assert (
        public["enable"] is True
        and public["source_hashes"] == value["first"]["sources"]
    )
    assert public["valid_until"] == value["first"]["valid_until"]
    assert public["recovery_root"] == str(
        Path(workspace["user_root"]) / ".anisguard/scheduler-v1/receipts"
    )
    assert public["prior_schedule"]["task"]["exists"] is False
    assert (
        public["prior_schedule"]["enabled"] is False
        and public["prior_schedule"]["active"] is False
    )
    assert (
        public["policy"] == "reviewed_settings_snapshot_until_explicit_apply"
        and public["is_memory_tier"] is False
    )
    assert "before" not in value["public"] and "sddl" not in json.dumps(value["public"])
    assert value["created"] is False
    assert all(call == "enumerate:1" for call in value["calls"])


def test_apply_and_reverse_absent_with_pending_receipt(workspace):
    value = ps(
        workspace,
        (
            "$plan=New-TestPlan;$applied=Apply-TestPlan $plan\n"
            "$receipt=Read-TestReceipt $applied;$inspection=Get-Schedul"
            "erInspection $w.user_root $transport\n"
            "$xml=$folder.Task.Xml;$security=$folder.Task.Sddl;$pending"
            "=$folder.PendingBeforeMutation\n"
            "$preview=Reverse-SchedulerTransaction $w.root "
            "$applied.receipt_dir '' $w.user_root $transport $w.now\n"
            "$reversed=Reverse-TestApply $applied\n"
            "$result=@{applied=$applied;receipt=$receipt;inspection=$in"
            "spection;xml=$xml;security=$security;pending=$pending;prev"
            "iew=$preview;reversed=$reversed;final=(Get-SchedulerSnapsh"
            "ot $w.user_root $transport);calls=@($folder.Calls)}"
        ),
    )
    assert "error" not in value, value
    assert value["applied"]["success"] is True, value
    assert (
        value["applied"]["scheduler_applied"] is True
        and value["applied"]["files_applied"] is False
    )
    assert (
        value["applied"]["real_os_acceptance"] is False
        and value["applied"]["already_executed_jobs_reversible"] is False
    )
    assert value["pending"] is True
    assert value["receipt"]["state"] == "applied"
    assert all(
        step["state"] == "applied" and step["after_hash"]
        for step in value["receipt"]["steps"]
    )
    assert (
        value["inspection"]["registered"] is True
        and value["inspection"]["running"] is False
    )
    assert value["inspection"]["ownership_verified"] is True
    assert "register:58" in value["calls"] and "set_security:16" in value["calls"]
    assert all(call != "get_security:7" for call in value["calls"])
    assert (
        value["reversed"]["success"] is True and value["reversed"]["reversed"] is True
    ), value
    assert (
        value["final"]["task"]["exists"] is False
        and value["final"]["ownership"]["exists"] is False
    )
    xml = ET.fromstring(value["xml"])
    ns = {"t": "http://schemas.microsoft.com/windows/2004/02/mit/task"}
    trigger = xml.find("t:Triggers/t:CalendarTrigger", ns)
    assert [child.tag.rsplit("}", 1)[1] for child in trigger] == [
        "Enabled",
        "StartBoundary",
        "Repetition",
        "ScheduleByDay",
    ]
    assert trigger.find("t:StartBoundary", ns).text == "2000-01-01T00:00:00"
    assert trigger.find("t:Repetition/t:Interval", ns).text == "PT1H"
    assert trigger.find("t:Repetition/t:Duration", ns).text == "P1D"
    assert xml.find("t:Settings/t:StartWhenAvailable", ns).text == "false"
    assert (
        xml.find("t:Principals/t:Principal/t:LogonType", ns).text == "InteractiveToken"
    )
    encoded = xml.find("t:Actions/t:Exec/t:Arguments", ns).text.split(
        "-EncodedCommand ", 1
    )[1]
    invocation = base64.b64decode(encoded).decode("utf-16-le")
    assert "-RunManifest" in invocation and "-JobId 'autosweep'" in invocation
    assert "Run(" not in invocation and "librarian" not in invocation


def test_existing_owned_task_exact_restore_and_review_hashes(workspace):
    value = ps(
        workspace,
        (
            "$first=Apply-TestPlan (New-TestPlan)\n"
            "$prior=Get-SchedulerSnapshot $w.user_root $transport\n"
            "$plan=New-TestPlan @{workflow=@{depth=70};'slider-context'"
            "=80};$second=Apply-TestPlan $plan\n"
            "$preview=Reverse-SchedulerTransaction $w.root "
            "$second.receipt_dir '' $w.user_root $transport $w.now\n"
            "$reversed=Reverse-TestApply $second\n"
            "$after=Get-SchedulerSnapshot $w.user_root $transport\n"
            "$result=@{first=$first;second=$second;reversed=$reversed;p"
            "rior=$prior;after=$after;preview=$preview;receipt=(Read-Te"
            "stReceipt $second);calls=@($folder.Calls)}"
        ),
    )
    assert "error" not in value, value
    assert value["second"]["success"] is True, value
    assert value["reversed"]["success"] is True, value
    assert value["prior"] == value["after"]
    restoration = value["preview"]["restoration"]
    assert restoration["task"]["xml_sha256"] and restoration["task"]["security_sha256"]
    assert (
        restoration["task"]["prior_enabled"] is True
        and restoration["task"]["prior_running"] is False
    )
    assert restoration["task"]["command"]["job_id"] == "autosweep"
    assert "sddl" not in json.dumps(value["preview"]) and "<Task" not in json.dumps(
        value["preview"]
    )
    assert "register:60" in value["calls"]
    assert value["receipt"]["state"] == "reversed"


@pytest.mark.parametrize("operation", ["register", "security", "enable"])
def test_observed_partial_failure_has_recovery_link(workspace, operation):
    value = ps(
        workspace,
        (
            "$plan=New-TestPlan;$folder.FailAfter='"
            f"{operation}"
            "';$failed=Apply-TestPlan $plan\n"
            "$receipt=Read-TestReceipt $failed;$after=Read-SchedulerJso"
            "n ([IO.File]::ReadAllText((Join-Path $failed.receipt_dir "
            "'after.json')))\n"
            "$reverse=Reverse-TestApply $failed\n"
            "$result=@{failed=$failed;receipt=$receipt;after=$after;rev"
            "erse=$reverse;final=(Get-SchedulerSnapshot $w.user_root "
            "$transport);calls=@($folder.Calls)}"
        ),
    )
    assert "error" not in value, value
    assert value["failed"]["success"] is False and value["failed"]["state"] == "failed"
    assert value["failed"]["receipt_dir"]
    assert value["failed"]["recovery_requires_inspection"] is False
    assert value["receipt"]["state"] == "failed" and value["receipt"]["post_hash"]
    assert value["after"]["task"]["exists"] is True
    assert any(step["state"] == "failed" for step in value["receipt"]["steps"])
    assert value["reverse"]["success"] is True, value
    assert value["final"]["task"]["exists"] is False


@pytest.mark.parametrize(
    "change,expected",
    [
        ("$folder.Task.State=4", "task_running_or_state_unsupported"),
        ("$folder.Task.InstanceCount=1", "task_running_or_state_unsupported"),
        (
            "$folder.Task.Definition.Principal.LogonType=1",
            "task_principal_unrecoverable",
        ),
        (
            "$folder.Task.Definition.Principal.UserId='S-1-5-21-9999'",
            "task_principal_unrecoverable",
        ),
        (
            "$folder.Task.Definition.Principal.RunLevel=1",
            "task_principal_unrecoverable",
        ),
        (
            "$folder.Task.Definition.Principal.GroupId='S-1-5-32-544'",
            "task_principal_unrecoverable",
        ),
        ("$folder.Task.Sddl='D:P(A;;FA;;;SY)'", "task_security_unrecoverable"),
        (
            (
                "$folder.Task.Xml=$folder.Task.Xml.Replace('<CalendarTr"
                "igger>','<RegistrationTrigger><Enabled>true</Enabled><"
                "/RegistrationTrigger><CalendarTrigger>')"
            ),
            "registration_trigger_unsupported",
        ),
        ("$folder.SecurityReadFails=$true", "task_security_inspection_failed"),
        ("$folder.EnumerationFails=$true", "task_enumeration_failed"),
    ],
)
def test_unsupported_existing_state_refuses_before_mutation(
    workspace, change, expected
):
    value = ps(
        workspace,
        (
            "$plan=New-TestPlan;$xml=New-SchedulerTaskXml $plan "
            "'C:\\private\\manifest.json'\n"
            "$folder.Task=[SchedulerFakeTask]::new();$folder.Task.Folde"
            "r=$folder;$folder.Task.Load($xml,'O:"
            f"{SID}"
            "G:"
            f"{SID}"
            "D:P(A;;FA;;;SY)', $false)\n"
            f"{change}"
            "\n"
            "$folder.Calls.Clear();$result=New-TestPlan"
        ),
    )
    assert expected in value.get("error", ""), value
    assert not any(
        call.startswith(("register:", "set_security:", "enabled:", "remove"))
        for call in value["calls"]
    )
    assert not (Path(workspace["user_root"]) / ".anisguard").exists()
    assert "get_security:7" not in value["calls"]


def test_unknown_collision_no_adoption(workspace):
    value = ps(
        workspace,
        (
            "$plan=New-TestPlan;$xml=New-SchedulerTaskXml $plan "
            "'C:\\private\\manifest.json'\n"
            "$folder.Task=[SchedulerFakeTask]::new();$folder.Task.Folde"
            "r=$folder;$folder.Task.Load($xml,'O:"
            f"{SID}"
            "G:"
            f"{SID}"
            "D:P(A;;FA;;;SY)',$false)\n"
            "$result=New-TestPlan"
        ),
    )
    assert value["error"] == "unknown_task_collision", value
    assert not (Path(workspace["user_root"]) / ".anisguard").exists()


@pytest.mark.parametrize(
    "config,error",
    [
        ({"cb-aiexclude": "true"}, "invalid_config_boolean"),
        ({"slider-context": True}, "invalid_config_integer"),
        ({"slider-context": 101}, "invalid_config_integer"),
        ({"continuity-packet-bytes": None}, "invalid_config_integer"),
        ({"continuity-packet-bytes": 1023}, "invalid_config_integer"),
        ({"evidence-selection-mode": "compact"}, "invalid_evidence_mode"),
        ({"workflow": {"overrides": {"unknown": 1}}}, "unknown_workflow_override"),
        ({"global_context": {"mode": "all"}}, "invalid_global_context"),
    ],
)
def test_invalid_consumed_preferences_refuse(workspace, config, error):
    value = ps(workspace, "$result=New-TestPlan", config=config)
    assert value["error"] == error, value
    assert not (Path(workspace["user_root"]) / ".anisguard").exists()


def test_consumed_config_frozen_and_unknown_keys_excluded(workspace):
    value = ps(
        workspace,
        (
            "$plan=New-TestPlan;$result=@{config=$plan.config;public=(G"
            "et-SchedulerPublicPreview $plan)}"
        ),
        config={
            "slider-context": "0",
            "cb-globalhook": False,
            "cb-reasoning": True,
            "owner_private_unrelated": "must not copy",
            "evidence-selection-mode": "auto",
            "continuity-packet-bytes": 2048,
        },
    )
    assert "error" not in value, value
    config = value["config"]
    assert config["slider-context"] == 0 and config["workflow"]["depth"] == 70
    assert config["cb-repomemory"] is False and config["cb-globalmemory"] is False
    assert (
        config["continuity-packet-bytes"] == 2048
        and config["evidence-selection-mode"] == "auto"
    )
    assert "owner_private_unrelated" not in json.dumps(value)


@pytest.mark.parametrize(
    "change,error",
    [
        ("$plan.config.'slider-context'=50", "preview_id_mismatch"),
        (
            (
                "[IO.File]::AppendAllText((Join-Path $w.runtime "
                "'Deploy-Shield.ps1'),'# drift')"
            ),
            "source_drift",
        ),
        ("$w.now='2026-10-06T09:10:01Z'", "preview_expired"),
        ("$w.now='2026-10-06T08:59:59Z'", "preview_expired"),
        (
            "$plan.receipt_dir=Join-Path $w.user_root 'outside'",
            "invalid_planned_receipt",
        ),
    ],
)
def test_preflight_drift_refusal_is_read_only(workspace, change, error):
    value = ps(
        workspace,
        (
            "$plan=New-TestPlan;"
            f"{change}"
            ";$result=Preflight-SchedulerTransaction $plan "
            "$plan.preview_id $null $transport $w.now"
        ),
    )
    assert value["error"] == error, value
    assert not (Path(workspace["user_root"]) / ".anisguard").exists()


def test_current_consumed_config_drift(workspace):
    value = ps(
        workspace,
        (
            "$plan=New-TestPlan;$result=Preflight-SchedulerTransaction "
            "$plan $plan.preview_id @{'slider-context'=80} $transport "
            "$w.now"
        ),
    )
    assert value["error"] == "consumed_config_drift", value


def test_fixed_runner_uses_frozen_reviewed_settings(workspace):
    value = ps(
        workspace,
        (
            "$plan=New-TestPlan @{'slider-context'=0;workflow=@{depth=7"
            "0};'evidence-selection-mode'='auto';'continuity-packet-byt"
            "es'=4096};$applied=Apply-TestPlan $plan\n"
            "$script:captured=$null;$transport.run={param($job);$script"
            ":captured=$job;return [int]0}\n"
            "$result=@{run=(Invoke-SchedulerRunManifest (Join-Path "
            "(Get-SchedulerStore $w.user_root) "
            "('runs/'+$plan.manifest.run_id+'/manifest.json')) "
            "'autosweep' $transport);job=$script:captured;applied=$appl"
            "ied}"
        ),
    )
    assert "error" not in value, value
    assert value["run"]["success"] is True, value
    assert value["job"]["command"] == str(
        Path(workspace["runtime"]) / "Deploy-Shield.ps1"
    )
    args = value["job"]["arguments"]
    assert "-OnlyNew" in args and args[args.index("-ContextLimitPercent") + 1] == "0"
    assert args[args.index("-WorkflowConfigFile") + 1].endswith("workflow.json")
    assert value["run"]["settings_source"] == "reviewed_run_manifest"


@pytest.mark.parametrize(
    "text,error",
    [
        ("{}", "unknown_action"),
        ("[]", "invalid_request"),
        ('{"action":"inspect","action":"run"}', "duplicate_json_key"),
        ('{"action":"inspect","executable":"bad"}', "unknown_request_field"),
        ("not json", "invalid_json"),
    ],
)
def test_strict_stdin_dispatch_refuses_without_com(text, error):
    done = subprocess.run(
        [
            PWSH,
            "-NoProfile",
            "-NonInteractive",
            "-File",
            str(ROOT / "scripts/scheduler_transaction.ps1"),
            "-JsonStdin",
        ],
        input=text,
        text=True,
        capture_output=True,
        timeout=60,
    )
    assert done.returncode == 1
    assert json.loads(done.stdout) == {"success": False, "error": error}
    assert "Scheduler request refused" in done.stderr


def test_initial_off_is_persistent_no_op(workspace):
    value = ps(
        workspace, "$plan=New-TestPlan $w.config $false;$result=Apply-TestPlan $plan"
    )
    assert (
        value["success"] is True
        and value["no_change"] is True
        and value["state"] == "unchanged"
    ), value
    assert value["receipt_dir"] is None and value["scheduler_applied"] is False
    assert not (Path(workspace["user_root"]) / ".anisguard").exists()


def test_owned_disable_is_recoverable_and_does_not_run(workspace):
    value = ps(
        workspace,
        (
            "$first=Apply-TestPlan (New-TestPlan);$prior=Get-SchedulerS"
            "napshot $w.user_root $transport\n"
            "$off=Apply-TestPlan (New-TestPlan $w.config "
            "$false);$inspection=Get-SchedulerInspection $w.user_root "
            "$transport\n"
            "$restored=Reverse-TestApply $off\n"
            "$result=@{off=$off;inspection=$inspection;restored=$restor"
            "ed;prior=$prior;after=(Get-SchedulerSnapshot $w.user_root "
            "$transport);calls=@($folder.Calls)}"
        ),
    )
    assert "error" not in value, value
    assert value["off"]["success"] is True and value["off"]["registered"] is False
    assert (
        value["inspection"]["registered"] is False
        and value["inspection"]["ownership_verified"] is True
    )
    assert value["restored"]["success"] is True and value["prior"] == value["after"]
    assert "remove" in value["calls"] and not any(
        "run" in call for call in value["calls"]
    )


def test_reverse_failure_retry_preserves_displaced_history(workspace):
    value = ps(
        workspace,
        (
            "$applied=Apply-TestPlan (New-TestPlan);$folder.FailAfter='"
            "remove'\n"
            "$failed=Reverse-TestApply $applied;$failedReceipt=Read-Tes"
            "tReceipt $applied\n"
            "$retry=Reverse-TestApply $applied\n"
            "$displaced=Read-SchedulerJson ([IO.File]::ReadAllText((Joi"
            "n-Path $applied.receipt_dir 'displaced.json')))\n"
            "$result=@{failed=$failed;failed_receipt=$failedReceipt;ret"
            "ry=$retry;history_count=@($displaced.snapshots).Count;rece"
            "ipt=(Read-TestReceipt $applied)}"
        ),
    )
    assert "error" not in value, value
    assert (
        value["failed"]["success"] is False
        and value["failed"]["state"] == "reverse_failed"
    )
    assert value["failed_receipt"]["post_hash"] and value["failed"]["receipt_dir"]
    assert value["retry"]["success"] is True and value["retry"]["reversed"] is True
    assert value["history_count"] == 2 and value["receipt"]["state"] == "reversed"


def test_reverse_drift_refuses_before_mutation(workspace):
    value = ps(
        workspace,
        (
            "$applied=Apply-TestPlan (New-TestPlan);$folder.Task.Enable"
            "d=$false;$folder.Calls.Clear()\n"
            "$result=Reverse-SchedulerTransaction $w.root "
            "$applied.receipt_dir '' $w.user_root $transport $w.now"
        ),
    )
    assert value["error"] == "reverse_state_drift", value
    assert not any(
        call.startswith(("register:", "set_security:", "enabled:", "remove"))
        for call in value["calls"]
    )


def test_failed_observation_never_invents_post_state(workspace):
    value = ps(
        workspace,
        (
            "$plan=New-TestPlan;$register=$transport.register\n"
            "$transport.register={param($name,$xml,$sddl,$exists);& "
            "$register $name $xml $sddl $exists;$folder.SecurityReadFai"
            "ls=$true;throw 'injected_after_register'}.GetNewClosure()\n"
            "$failed=Apply-TestPlan $plan\n"
            "$result=@{failed=$failed;receipt=(Read-TestReceipt "
            "$failed);task_exists=($null -ne "
            "$folder.Task);calls=@($folder.Calls)}"
        ),
    )
    assert "error" not in value, value
    assert value["failed"]["success"] is False and value["task_exists"] is True
    assert value["failed"]["recovery_requires_inspection"] is True
    assert (
        value["receipt"]["post_hash"] is None
        and value["receipt"]["payload_hashes"]["after.json"] is None
    )
    assert "get_security:7" not in value["calls"]


def test_case_alias_collision_is_not_absence(workspace):
    value = ps(
        workspace,
        (
            "$plan=New-TestPlan;$folder.Task=[SchedulerFakeTask]::new()"
            ";$folder.Task.Folder=$folder\n"
            "$folder.Task.Load((New-SchedulerTaskXml $plan "
            "'C:\\private\\manifest.json'),'O:"
            f"{SID}"
            "G:"
            f"{SID}"
            "D:P(A;;FA;;;SY)',$false)\n"
            "$folder.Task.Name='anisguard auto-shield';$result=New-Test"
            "Plan"
        ),
    )
    assert value["error"] == "task_name_case_collision", value
    assert not (Path(workspace["user_root"]) / ".anisguard").exists()


def test_user_wide_lock_refuses_without_schedule_change(workspace):
    value = ps(
        workspace,
        """$plan=New-TestPlan;$store=Get-SchedulerStore $w.user_root
$held=Enter-SchedulerLock $store $plan.user_identity.uid_or_sid
try {$result=Apply-TestPlan $plan} finally {Exit-SchedulerLock $held}""",
    )
    assert value["error"] == "scheduler_lock_held", value
    assert not any(
        call.startswith(("register:", "set_security:", "enabled:", "remove"))
        for call in value["calls"]
    )


@pytest.mark.parametrize(
    "change,error",
    [
        (
            (
                "$plan.manifest.jobs[0].command='evil';$plan.preview_id"
                "=Get-SchedulerPlanIdentity $plan"
            ),
            "unknown_payload_field",
        ),
        (
            "$plan.repos=$w.root;$plan.preview_id=Get-SchedulerPlanIdentity $plan",
            "invalid_plan_repositories",
        ),
        (
            "$plan.extra='evil';$plan.preview_id=Get-SchedulerPlanIdentity $plan",
            "unknown_payload_field",
        ),
    ],
)
def test_rehashed_private_plan_does_not_expand_execution(workspace, change, error):
    value = ps(
        workspace,
        (
            "$plan=New-TestPlan;"
            f"{change}"
            ";$result=Preflight-SchedulerTransaction $plan "
            "$plan.preview_id $null $transport $w.now"
        ),
    )
    assert value["error"] == error, value
    assert not (Path(workspace["user_root"]) / ".anisguard").exists()


@pytest.mark.parametrize(
    "change,error",
    [
        ("[IO.File]::AppendAllText($workflow,'# drift')", "run_payload_mismatch"),
        (
            (
                "[IO.File]::AppendAllText((Join-Path $w.runtime "
                "'Deploy-Shield.ps1'),'# drift')"
            ),
            "source_drift",
        ),
        ("$transport.run={return [int]7}", "scheduled_job_failed"),
    ],
)
def test_runner_refuses_drift_or_failure(workspace, change, error):
    value = ps(
        workspace,
        (
            "$plan=New-TestPlan;$applied=Apply-TestPlan "
            "$plan;$runDir=Join-Path (Get-SchedulerStore $w.user_root) "
            "('runs/'+$plan.manifest.run_id)\n"
            "$workflow=Join-Path $runDir 'workflow.json';$transport.run"
            "={return [int]0}\n"
            f"{change}"
            "\n"
            "$result=Invoke-SchedulerRunManifest (Join-Path $runDir "
            "'manifest.json') 'autosweep' $transport"
        ),
    )
    assert value["error"] == error, value


def test_logged_process_streams_both_pipes_append_only(workspace):
    value = ps(
        workspace,
        (
            "$logDir=Join-Path $w.user_root "
            "'.anisguard';[void][IO.Directory]::CreateDirectory($logDir"
            ")\n"
            "$log=Join-Path $logDir 'autoshield.log';[IO.File]::WriteAl"
            "lText($log,'prior owner diagnostics')\n"
            "$script:seen=$null\n"
            "$start={param($info);$script:seen=$info.FileName;$info.Fil"
            "eName=(Get-Command pwsh).Source;$info.Arguments='-NoProfil"
            "e -NonInteractive -Command \"[Console]::Out.WriteLine(''out"
            " proof''); [Console]::Error.WriteLine(''err "
            "proof'')\"';return [Diagnostics.Process]::Start($info)}\n"
            "$job=@{command=(Join-Path $w.runtime "
            "'Deploy-Shield.ps1');arguments=@('-OnlyNew');working_direc"
            "tory=$w.runtime;user_root=$w.user_root}\n"
            "$exitCode=Invoke-SchedulerLoggedProcess $job $start\n"
            "$result=@{exit_code=$exitCode;log=[IO.File]::ReadAllText($"
            "log);requested_executable=$script:seen;logs=@(Get-ChildIte"
            "m -LiteralPath $logDir -File | ForEach-Object {$_.Name})}"
        ),
    )
    assert "error" not in value, value
    assert value["exit_code"] == 0 and value["requested_executable"] == (
        "powershell.exe"
    )
    assert value["log"].startswith("prior owner diagnostics")
    assert (
        "out proof" in value["log"]
        and "err proof" in value["log"]
        and "[exit 0]" in value["log"]
    )
    assert value["logs"] == ["autoshield.log"]


@pytest.mark.parametrize(
    "mode,error",
    [
        ("full", "scheduled_diagnostic_log_limit"),
        ("output", "scheduled_diagnostic_output_limit"),
        ("timeout", "scheduled_job_timeout"),
    ],
)
def test_logged_process_is_finite_and_preserves_log(workspace, mode, error):
    commands = {
        "full": "Write-Output unused",
        "output": "[Console]::Out.Write(('x'*300000))",
        "timeout": "Start-Sleep -Seconds 10",
    }
    command = commands[mode].replace("'", "''")
    setup = (
        "$stream=[IO.File]::Create($log);$stream.SetLength(8388608);$stream.Dispose()"
        if mode == "full"
        else "[IO.File]::WriteAllText($log,'preserve')"
    )
    timeout = 1 if mode == "timeout" else 15
    value = ps(
        workspace,
        (
            "$logDir=Join-Path $w.user_root "
            "'.anisguard';[void][IO.Directory]::CreateDirectory($logDir"
            ");$log=Join-Path $logDir 'autoshield.log';"
            f"{setup}"
            "\n"
            "$start={param($info);$info.FileName=(Get-Command "
            "pwsh).Source;$info.Arguments='-NoProfile -NonInteractive "
            '-Command "'
            f"{command}"
            "\"';return [Diagnostics.Process]::Start($info)}\n"
            "$job=@{command=(Join-Path $w.runtime "
            "'Deploy-Shield.ps1');arguments=@('-OnlyNew');working_direc"
            "tory=$w.runtime;user_root=$w.user_root}\n"
            "$result=Invoke-SchedulerLoggedProcess $job $start "
            f"{timeout}"
        ),
    )
    assert value["error"] == error, value
    log = Path(workspace["user_root"]) / ".anisguard/autoshield.log"
    assert log.exists()
    assert log.stat().st_size <= 8388608
    if mode != "full":
        assert log.read_bytes().startswith(b"preserve")


@pytest.mark.parametrize("kind", ["symlink", "hardlink"])
def test_diagnostic_link_refuses_and_target_is_unchanged(workspace, kind):
    directory = Path(workspace["user_root"]) / ".anisguard"
    directory.mkdir()
    protected = Path(workspace["user_root"]) / "protected.txt"
    protected.write_bytes(b"protected owner bytes")
    log = directory / "autoshield.log"
    if kind == "symlink":
        log.symlink_to(protected)
    else:
        log.hardlink_to(protected)
    value = ps(
        workspace,
        (
            "$result=Invoke-SchedulerLoggedProcess @{command='not "
            "executed';arguments=@();working_directory=$w.runtime;user_"
            "root=$w.user_root}"
        ),
    )
    assert value["error"] == "linked_path", value
    assert protected.read_bytes() == b"protected owner bytes"


def test_unicode_json_stdin_and_array_types_without_com(workspace):
    plan = ps(workspace, "$result=New-TestPlan")
    plan["root"] += "/Résumé 工程"
    request = json.dumps({"action": "public-preview", "plan": plan}, ensure_ascii=False)
    done = subprocess.run(
        [
            PWSH,
            "-NoProfile",
            "-NonInteractive",
            "-File",
            str(ROOT / "scripts/scheduler_transaction.ps1"),
            "-JsonStdin",
        ],
        input=request.encode("utf-8"),
        capture_output=True,
        timeout=60,
    )
    assert done.returncode == 0, done.stderr
    packet = json.loads(done.stdout.decode("utf-8"))
    assert packet["root"] == plan["root"]
    assert isinstance(packet["repos"], list) and isinstance(packet["jobs"], list)


@pytest.mark.parametrize(
    "text,error",
    [
        ('{"action":"inspect",}', "invalid_json"),
        ("[1,]", "invalid_json"),
        ('{"Action":"inspect"}', "unknown_action"),
        ('{"action":"inspect","User_root":"bad"}', "unknown_request_field"),
    ],
)
def test_strict_json_case_and_trailing_comma(text, error):
    done = subprocess.run(
        [
            PWSH,
            "-NoProfile",
            "-NonInteractive",
            "-File",
            str(ROOT / "scripts/scheduler_transaction.ps1"),
            "-JsonStdin",
        ],
        input=text,
        text=True,
        capture_output=True,
        timeout=60,
    )
    assert done.returncode == 1 and json.loads(done.stdout) == {
        "success": False,
        "error": error,
    }


def test_disable_with_malformed_settings_keeps_prior_run(workspace):
    value = ps(
        workspace,
        (
            "$first=Apply-TestPlan (New-TestPlan);$prior=Get-SchedulerS"
            "napshot $w.user_root $transport\n"
            "$runs=Join-Path (Get-SchedulerStore $w.user_root) "
            "'runs';$beforeRuns=@(Get-ChildItem -LiteralPath $runs "
            "-Directory | ForEach-Object {$_.Name})\n"
            "$off=New-TestPlan @{'slider-context'='broken';workflow=@{d"
            "epth='broken'};'cb-aiexclude'='bad'} $false\n"
            "$folder.ReceiptPath=$off.receipt_dir\n"
            "$disabled=Apply-SchedulerTransaction $off $off.preview_id "
            "$transport $w.now @{'slider-context'='bad'}\n"
            "$owner=Read-SchedulerJson ([IO.File]::ReadAllText((Join-Pa"
            "th (Get-SchedulerStore $w.user_root) 'ownership.json')))\n"
            "$result=@{off_plan=$off;disabled=$disabled;owner=$owner;pr"
            "ior_owner=(Read-SchedulerJson ($script:schedulerUtf8.GetSt"
            "ring([Convert]::FromBase64String($prior.ownership.base64))"
            "));before_runs=$beforeRuns;after_runs=@(Get-ChildItem "
            "-LiteralPath $runs -Directory | ForEach-Object "
            "{$_.Name});public=(Get-SchedulerPublicPreview $off)}"
        ),
    )
    assert "error" not in value, value
    assert value["off_plan"]["manifest"] is None and value["off_plan"]["config"] == {}
    assert value["disabled"]["success"] is True and value["owner"]["enabled"] is False
    for key in ("run_id", "manifest_hash", "workflow_hash", "root", "runtime"):
        assert value["owner"][key] == value["prior_owner"][key]
    assert value["before_runs"] == value["after_runs"]
    assert value["public"]["jobs"] == [] and value["public"]["manifest_path"] is None


def test_registered_definition_is_proved_before_enable(workspace):
    value = ps(
        workspace,
        (
            "$plan=New-TestPlan;$register=$transport.register\n"
            "$transport.register={param($name,$xml,$sddl,$exists);& "
            "$register $name $xml $sddl $exists;$folder.Task.Xml=$folde"
            "r.Task.Xml.Replace('<Command>powershell.exe</Command>','<C"
            "ommand>cmd.exe</Command>')}.GetNewClosure()\n"
            "$failed=Apply-TestPlan $plan;try{$reverse=Reverse-TestAppl"
            "y $failed}catch{$reverse=@{error=$_.Exception.Message}}\n"
            "$result=@{failed=$failed;reverse=$reverse;calls=@($folder."
            "Calls);receipt=(Read-TestReceipt $failed)}"
        ),
    )
    assert "error" not in value, value
    assert (
        value["failed"]["success"] is False
        and value["failed"]["recovery_requires_inspection"] is True
    )
    assert value["reverse"]["error"] == "recovery_state_requires_inspection"
    assert "enabled:true" not in value["calls"]


def test_prior_definition_is_proved_before_restore_enable(workspace):
    value = ps(
        workspace,
        (
            "$first=Apply-TestPlan (New-TestPlan);$second=Apply-TestPla"
            "n (New-TestPlan @{'slider-context'=80})\n"
            "$register=$transport.register;$transport.register={param($"
            "name,$xml,$sddl,$exists);& $register $name $xml $sddl "
            "$exists;$folder.Task.Xml=$folder.Task.Xml.Replace('<Comman"
            "d>powershell.exe</Command>','<Command>cmd.exe</Command>')}"
            ".GetNewClosure()\n"
            "$folder.Calls.Clear();$failed=Reverse-TestApply "
            "$second;$calls=@($folder.Calls)\n"
            "$transport.register=$register;try{$retry=Reverse-TestApply"
            " $second}catch{$retry=@{error=$_.Exception.Message}}\n"
            "$result=@{failed=$failed;retry=$retry;calls=$calls}"
        ),
    )
    assert "error" not in value, value
    assert (
        value["failed"]["success"] is False
        and value["failed"]["state"] == "reverse_failed"
    )
    assert "enabled:true" not in value["calls"]
    assert value["failed"]["recovery_requires_inspection"] is True
    assert value["retry"]["error"] == "recovery_state_requires_inspection"


@pytest.mark.parametrize("prior_enabled", [False, True])
def test_complete_sacl_and_enabled_state_are_restored_distinctly(
    workspace, prior_enabled
):
    enabled = "$true" if prior_enabled else "$false"
    value = ps(
        workspace,
        (
            "$first=Apply-TestPlan (New-TestPlan)\n"
            "$folder.Task.Sddl+='S:(AU;SAFA;FA;;;WD)';$folder.Task.Enab"
            "led="
            f"{enabled}"
            "\n"
            "$store=Get-SchedulerStore $w.user_root;$path=Join-Path "
            "$store 'ownership.json'\n"
            "$owner=Read-SchedulerJson ([IO.File]::ReadAllText($path));"
            "$owner.enabled="
            f"{enabled}"
            ";$owner.task_hash=Get-SchedulerTaskBindingHash "
            "((Get-SchedulerSnapshot $w.user_root $transport).task)\n"
            "Remove-SchedulerProperty $owner "
            "'payload_hash';$owner.payload_hash=Get-SchedulerJsonHash "
            "$owner;Write-SchedulerAtomic $path "
            "(ConvertTo-SchedulerBytes $owner)\n"
            "$prior=Get-SchedulerSnapshot $w.user_root $transport\n"
            "$second=Apply-TestPlan (New-TestPlan "
            "@{'slider-context'=80});$restored=Reverse-TestApply "
            "$second\n"
            "$result=@{second=$second;restored=$restored;prior=$prior;a"
            "fter=(Get-SchedulerSnapshot $w.user_root $transport)}"
        ),
    )
    assert "error" not in value, value
    assert value["second"]["success"] is True and value["restored"]["success"] is True
    assert (
        value["prior"] == value["after"]
        and value["after"]["task"]["enabled"] is prior_enabled
    )
    assert value["after"]["task"]["security"]["sacl"] == "captured"


def test_inspection_running_state_is_read_only_and_runner_rechecks_owned_task(
    workspace,
):
    value = ps(
        workspace,
        (
            "$applied=Apply-TestPlan (New-TestPlan);$folder.Task.State="
            "4;$folder.Task.InstanceCount=1;$folder.Calls.Clear()\n"
            "$inspection=Get-SchedulerInspection $w.user_root "
            "$transport;$transport.run={return [int]0}\n"
            "$run=Invoke-SchedulerRunManifest (Join-Path "
            "(Get-SchedulerStore $w.user_root) "
            "('runs/'+$applied.run_id+'/manifest.json')) 'autosweep' "
            "$transport\n"
            "$result=@{inspection=$inspection;run=$run;calls=@($folder."
            "Calls)}"
        ),
    )
    assert "error" not in value, value
    assert (
        value["inspection"]["running"] is True
        and value["inspection"]["registered"] is True
    )
    assert value["inspection"]["read_only"] is True and value["run"]["success"] is True
    maintenance = value["inspection"]["maintenance"]
    assert maintenance["supported"] is False
    assert not maintenance["planned"] and not maintenance["registered"]
    assert maintenance["schedule"]["last_run"] is None
    assert maintenance["schedule"]["next_run"] is None
    assert maintenance["candidate_changes"] is None and maintenance["failures"] is None
    assert all(
        call.startswith(("enumerate:", "get_security:")) for call in value["calls"]
    )


def test_windows_preview_discloses_unsupported_maintenance_without_registration(
    workspace,
):
    value = ps(
        workspace,
        "$plan=New-TestPlan;$result=@{preview=(Get-SchedulerPublicPreview $plan);"
        "calls=@($folder.Calls);task_present=($null -ne $folder.Task)}",
    )
    assert "error" not in value, value
    maintenance = value["preview"]["maintenance"]
    assert maintenance["reason"] == "windows_scheduler_has_no_librarian_job"
    assert maintenance["supported"] is False
    assert not maintenance["planned"] and not maintenance["registered"]
    assert maintenance["schedule"]["last_run"] is None
    assert maintenance["schedule"]["next_run"] is None
    assert not value["task_present"]
    assert all(
        call.startswith(("enumerate:", "get_security:")) for call in value["calls"]
    )


@pytest.mark.parametrize(
    "after_step,target",
    [
        ("register_disabled", "task"),
        ("restore_security", "ownership"),
        ("write_ownership", "task"),
    ],
)
def test_external_drift_between_apply_steps_is_preserved_and_not_adopted(
    workspace, after_step, target
):
    mutation = (
        (
            "$folder.Task.Xml=$folder.Task.Xml.Replace('<Description>',"
            "'<Description>foreign edit ')"
        )
        if target == "task"
        else (
            "[IO.File]::WriteAllText((Join-Path (Get-SchedulerStore "
            "$w.user_root) 'ownership.json'),'foreign ownership bytes')"
        )
    )
    value = ps(
        workspace,
        (
            "$plan=New-TestPlan;$snapshot=$transport.snapshot;$injectio"
            "n=[pscustomobject]@{done=$false}\n"
            "$transport.snapshot={param($name)\n"
            "$receiptFile=if($folder.ReceiptPath){Join-Path "
            "$folder.ReceiptPath 'receipt.json'}else{$null}\n"
            "if(-not $injection.done -and $receiptFile -and "
            "[IO.File]::Exists($receiptFile)){$receipt=Read-SchedulerJs"
            "on ([IO.File]::ReadAllText($receiptFile));if(@($receipt.st"
            "eps).Count -and $receipt.steps[-1].operation -eq '"
            f"{after_step}"
            "' -and $receipt.steps[-1].state -eq 'applied'){"
            f"{mutation}"
            ";$injection.done=$true}}\n"
            "return & $snapshot $name\n"
            "}.GetNewClosure()\n"
            "$failed=Apply-TestPlan $plan;try{$reverse=Reverse-TestAppl"
            "y $failed}catch{$reverse=@{error=$_.Exception.Message}}\n"
            "$result=@{failed=$failed;receipt=(Read-TestReceipt "
            "$failed);reverse=$reverse;injected=$injection.done;calls=@"
            "($folder.Calls);task_xml=$folder.Task.Xml;owner_bytes=$(if"
            "([IO.File]::Exists((Join-Path (Get-SchedulerStore "
            "$w.user_root) 'ownership.json'))){[IO.File]::ReadAllText(("
            "Join-Path (Get-SchedulerStore $w.user_root) "
            "'ownership.json'))}else{$null})}"
        ),
    )
    assert "error" not in value, value
    assert value["injected"] is True and value["failed"]["success"] is False
    assert (
        value["receipt"]["recovery_state_owned"] is False
        and value["receipt"]["drift_refused"] is True
    )
    assert value["failed"]["recovery_requires_inspection"] is True
    assert value["reverse"]["error"] == "recovery_state_requires_inspection"
    assert "enabled:true" not in value["calls"]
    if target == "ownership":
        assert value["owner_bytes"] == "foreign ownership bytes"
    else:
        assert "foreign edit" in value["task_xml"]


def test_external_drift_between_reverse_steps_refuses_further_restore(workspace):
    value = ps(
        workspace,
        (
            "$first=Apply-TestPlan (New-TestPlan);$second=Apply-TestPla"
            "n (New-TestPlan @{'slider-context'=80})\n"
            "$snapshot=$transport.snapshot;$injection=[pscustomobject]@"
            "{done=$false};$folder.ReceiptPath=$second.receipt_dir\n"
            "$transport.snapshot={param($name)\n"
            "$receipt=Read-SchedulerJson ([IO.File]::ReadAllText((Join-"
            "Path $folder.ReceiptPath 'receipt.json')))\n"
            "if(-not $injection.done -and @($receipt.steps).Count -and "
            "$receipt.steps[-1].operation -eq 'restore_prior_task' "
            "-and $receipt.steps[-1].state -eq "
            "'applied'){$folder.Task.Xml=$folder.Task.Xml.Replace('<Des"
            "cription>','<Description>foreign reverse edit "
            "');$injection.done=$true}\n"
            "return & $snapshot $name\n"
            "}.GetNewClosure()\n"
            "$failed=Reverse-TestApply $second;try{$retry=Reverse-TestA"
            "pply $second}catch{$retry=@{error=$_.Exception.Message}}\n"
            "$result=@{failed=$failed;retry=$retry;receipt=(Read-TestRe"
            "ceipt $second);injected=$injection.done;task_xml=$folder.T"
            "ask.Xml}"
        ),
    )
    assert "error" not in value, value
    assert value["injected"] is True and value["failed"]["success"] is False
    assert (
        value["receipt"]["drift_refused"] is True
        and value["receipt"]["recovery_state_owned"] is False
    )
    assert "foreign reverse edit" in value["task_xml"]
    assert value["retry"]["error"] == "recovery_state_requires_inspection"


def test_exact_expiry_boundary_is_refused(workspace):
    value = ps(
        workspace,
        (
            "$plan=New-TestPlan;$result=Preflight-SchedulerTransaction "
            "$plan $plan.preview_id $null $transport "
            "'2026-10-06T09:10:00Z'"
        ),
    )
    assert value["error"] == "preview_expired", value


def test_finite_numeric_saved_values_hash_without_widening_controls(workspace):
    value = ps(
        workspace,
        (
            '$values=Read-SchedulerJson \'{"owner_decimal":1.125,"owner_'
            "small\":1e-10}'\n"
            "$result=@{canonical=(ConvertTo-SchedulerCanonical "
            "$values);hash=(Get-SchedulerJsonHash "
            "$values);decimal=(ConvertTo-SchedulerCanonical "
            "([decimal]1.125));config=(Resolve-SchedulerConfig $values "
            "$w.runtime)}"
        ),
    )
    assert "error" not in value, value
    assert json.loads(value["canonical"]) == {
        "owner_decimal": 1.125,
        "owner_small": 1e-10,
    }
    assert value["decimal"] == "1.125" and len(value["hash"]) == 64
    assert "owner_decimal" not in value["config"]


@pytest.mark.parametrize(
    "text",
    ['{"action":"inspect","user_root":1e999}', '{"action":"inspect","user_root":NaN}'],
)
def test_nonfinite_json_numbers_refuse_before_com(text):
    done = subprocess.run(
        [
            PWSH,
            "-NoProfile",
            "-NonInteractive",
            "-File",
            str(ROOT / "scripts/scheduler_transaction.ps1"),
            "-JsonStdin",
        ],
        input=text,
        text=True,
        capture_output=True,
        timeout=60,
    )
    assert done.returncode == 1 and json.loads(done.stdout) == {
        "success": False,
        "error": "invalid_json",
    }


def test_public_parent_discovery_is_derived_without_private_schema_change(workspace):
    value = ps(
        workspace,
        (
            "$plan=New-TestPlan;$copy=Get-SchedulerJsonHash "
            "$plan;$public=Get-SchedulerPublicPreview $plan\n"
            "$result=@{public=$public;unchanged=($copy -eq "
            "(Get-SchedulerJsonHash $plan));private_keys=@(Get-Schedule"
            "rKeys $plan)}"
        ),
    )
    assert "error" not in value, value
    assert value["unchanged"] and "project_discovery" not in value["private_keys"]
    assert value["public"]["project_discovery"] == {
        "kind": "only_new_parent_discovery",
        "root": workspace["root"],
        "includes_future_projects": True,
        "immediate_deployment_repos": workspace["repos"],
    }


def test_runner_parent_discovery_keeps_immediate_selection_separate(workspace):
    value = ps(
        workspace,
        (
            "$plan=New-TestPlan;$applied=Apply-TestPlan "
            "$plan;$script:captured=$null\n"
            "$transport.run={param($job);$script:captured=$job;return "
            "[int]0}\n"
            "$result=@{run=(Invoke-SchedulerRunManifest (Join-Path "
            "(Get-SchedulerStore $w.user_root) "
            "('runs/'+$plan.run_id+'/manifest.json')) 'autosweep' "
            "$transport);job=$script:captured;public=(Get-SchedulerPubl"
            "icPreview $plan)}"
        ),
    )
    assert "error" not in value and value["run"]["success"], value
    args = value["job"]["arguments"]
    assert args[args.index("-TargetDirectory") + 1] == workspace["root"]
    assert (
        "-OnlyNew" in args
        and "-RepoListFile" not in args
        and "-ForceTarget" not in args
    )
    assert (
        value["public"]["project_discovery"]["immediate_deployment_repos"]
        == workspace["repos"]
    )
