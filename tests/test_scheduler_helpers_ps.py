"""Reviewed Windows helper flows use injected fake COM, never Task Scheduler."""

from __future__ import annotations

import importlib.util
import json
import os
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
_spec = importlib.util.spec_from_file_location(
    "scheduler_helper_fake", ROOT / "tests/test_scheduler_transaction_ps.py"
)
_fake = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_fake)
FAKE_COM, SID, NOW = _fake.FAKE_COM, _fake.SID, _fake.NOW
PWSH = shutil.which("pwsh")
pytestmark = pytest.mark.skipif(not PWSH, reason="PowerShell unavailable")


@pytest.fixture
def helper_workspace(tmp_path):
    root = tmp_path / "projects"
    root.mkdir()
    repo = root / "selected"
    repo.mkdir()
    (repo / "pyproject.toml").write_text('[project]\nname="example"\n')
    (repo / "AGENTS.md").write_text(
        (
            "User guidance\n"
            "<!-- ANISGUARD:BEGIN -->\n"
            "managed\n"
            "<!-- ANISGUARD:END -->\n"
            "Keep me\n"
        )
    )
    if os.name != "nt":
        (repo / "AGENTS.md").chmod(0o640)
    runtime = tmp_path / "runtime"
    runtime.mkdir()
    home = tmp_path / "home"
    home.mkdir()
    names = (
        "Remove-Shield.ps1",
        "Enable-AutoShield.ps1",
        "scripts/scheduler_transaction.ps1",
        "scripts/deployment_transaction.ps1",
        "Deploy-Shield.ps1",
        "workflow_contract.json",
        "global_context_contract.json",
    )
    from anisguard.paths import resolve_runtime_script

    for name in names:
        target = runtime / name
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(resolve_runtime_script(ROOT, name), target)
    return dict(
        root=str(root),
        repos=[str(repo)],
        runtime=str(runtime),
        user_root=str(home),
        now=NOW,
    )


# Public fixture seam for cross-platform deactivation tests: copy the sources
# above, import Remove with LibraryOnly and inject this transport at the boundary.
def helper_ps(w, body, helper="Remove-Shield.ps1"):
    quote = json.dumps(w, ensure_ascii=False).replace("'", "''")
    path = str(Path(w["runtime"]) / helper).replace("'", "''")
    harness = Path(w["runtime"]).parent / "helper-case.ps1"
    harness.write_text(
        (
            "$ErrorActionPreference='Stop'\n"
            ". '"
            f"{path}"
            "' -LibraryOnly\n"
            "Add-Type -TypeDefinition @'\n"
            f"{FAKE_COM}"
            "\n"
            "'@\n"
            "$w=Read-SchedulerJson '"
            f"{quote}"
            "'\n"
            "$service=[SchedulerFakeService]::new();$folder=$service.Fo"
            "lder\n"
            "$transport=New-SchedulerComTransport $service '"
            f"{SID}"
            "'\n"
            "function Preview-Removal {return "
            "Invoke-DeactivationReviewRequest "
            "@{action='preview';target=$w.root;repos=$w.repos;user_root"
            "=$w.user_root;sweep_strays=$false} $transport $w.now}\n"
            "function Apply-Removal($Packet) {return "
            "Invoke-DeactivationReviewRequest "
            "@{action='apply';target=$w.root;user_root=$w.user_root;exp"
            "ected_id=$Packet.private_plan.preview_id;plan=$Packet.priv"
            "ate_plan} $transport $w.now}\n"
            "function Seed-Owner($Root=$w.root,$Repos=$w.repos) "
            "{$p=Prepare-SchedulerTransaction $Root @($Repos) @{} "
            "$w.runtime $w.user_root $true 'windows_task' $transport "
            "$w.now;$folder.ReceiptPath=$p.receipt_dir;$r=Apply-Schedul"
            "erTransaction $p $p.preview_id $transport $w.now;if(-not "
            "$r.success){throw 'seed_failed'};$folder.ReceiptPath=$null"
            ";return $p}\n"
            f"{body}"
            "\n"
        ),
        encoding="utf-8",
    )
    result = subprocess.run(
        [PWSH, "-NoProfile", "-NonInteractive", "-File", str(harness)],
        capture_output=True,
        text=True,
        timeout=120,
    )
    assert result.returncode == 0, result.stderr + "\n" + result.stdout
    return json.loads(result.stdout)


def test_readonly_preview_stable_redacted_and_bound(helper_workspace):
    r = helper_ps(
        helper_workspace,
        (
            "$a=Preview-Removal;$b=Preview-Removal\n"
            "[Console]::Out.Write((ConvertTo-SchedulerCanonical "
            "@{same=($a.private_plan.preview_id -eq "
            "$b.private_plan.preview_id);public=$a.public;private=$a.pr"
            "ivate_plan;files_unchanged=([IO.File]::ReadAllText((Join-P"
            "ath $w.repos[0] 'AGENTS.md')).Contains('managed'));no_stor"
            "e=(-not(Test-Path (Join-Path $w.user_root "
            "'.anisguard')))}))"
        ),
    )
    assert r["same"] and r["files_unchanged"] and r["no_store"]
    assert r["private"]["sweep_strays"] is False
    assert len(r["private"]["payload_hash"]) == 64
    assert r["public"]["changed_files"] == 1
    assert r["public"]["scheduler"]["enable"] is False
    assert r["public"]["scheduler"]["source_hashes"]
    assert not any(
        s in json.dumps(r["public"])
        for s in ("base64", "sddl", "<Task", "before_payload")
    )


@pytest.mark.parametrize(
    "mutation,code",
    [
        (
            "[IO.File]::AppendAllText((Join-Path $w.repos[0] 'AGENTS.md'),'foreign')",
            "file_state_drift",
        ),
        (
            (
                "[IO.File]::AppendAllText((Join-Path $w.runtime "
                "'Enable-AutoShield.ps1'),'# foreign')"
            ),
            "source_drift",
        ),
        ("$a.private_plan.files[0].post_hash=('0'*64)", "review_hash_mismatch"),
        ("$a.private_plan.root=$w.repos[0]", "invalid_original_review"),
        ("$w.now='2026-10-06T09:10:00Z'", "preview_expired"),
    ],
)
def test_refuse_original_review_drift_before_writes(helper_workspace, mutation, code):
    r = helper_ps(
        helper_workspace,
        (
            "$a=Preview-Removal;"
            f"{mutation}"
            "\n"
            "$code='accepted';try{$null=Apply-Removal "
            "$a}catch{$code=$_.Exception.Message}\n"
            "[Console]::Out.Write((ConvertTo-SchedulerCanonical "
            "@{code=$code;calls=@($folder.Calls);no_receipt=(-not(Test-"
            "Path (Join-Path $w.root '.anisguard-deactivation-recovery'"
            ")))}))"
        ),
    )
    assert r["code"] == code and r["no_receipt"]
    assert not any(c.startswith(("register", "remove", "enabled:")) for c in r["calls"])


def test_removal_receipt_file_reverse_preserves_user_content_and_mode(helper_workspace):
    r = helper_ps(
        helper_workspace,
        (
            "$a=Preview-Removal;$applied=Apply-Removal $a\n"
            "$after=[IO.File]::ReadAllText((Join-Path $w.repos[0] "
            "'AGENTS.md'))\n"
            "$reverse=Invoke-DeactivationReviewRequest "
            "@{action='reverse-preview';target=$w.root;user_root=$w.use"
            "r_root;receipt_dir=$applied.public.receipt_dir} "
            "$transport $w.now\n"
            "$restored=Invoke-DeactivationReviewRequest "
            "@{action='reverse-apply';target=$w.root;user_root=$w.user_"
            "root;expected_id=$reverse.private_plan.preview_id;plan=$re"
            "verse.private_plan} $transport $w.now\n"
            "[Console]::Out.Write((ConvertTo-SchedulerCanonical "
            "@{applied=$applied;after=$after;reverse=$reverse.public;re"
            "stored=$restored;content=[IO.File]::ReadAllText((Join-Path"
            " $w.repos[0] 'AGENTS.md'));mode=(Get-DeactivationMode "
            "(Join-Path $w.repos[0] 'AGENTS.md'));calls=@($folder.Calls"
            ")}))"
        ),
    )
    assert r["applied"]["success"], r
    assert r["after"] == "User guidance\nKeep me\n"
    assert r["restored"]["success"] and r["restored"]["public"]["reversed"]
    assert "managed" in r["content"]
    assert r["restored"]["public"]["scheduler_applied"] is False
    if os.name != "nt":
        assert r["mode"] == 0o640
    assert not any(c.startswith(("register", "remove", "enabled:")) for c in r["calls"])


def test_owned_separate_schedule_scope_and_narrow_file_reverse(helper_workspace):
    r = helper_ps(
        helper_workspace,
        (
            "$other=Join-Path ([IO.Path]::GetDirectoryName($w.root)) "
            "'other-root';[void][IO.Directory]::CreateDirectory($other)"
            "\n"
            "$old=Seed-Owner $other @($other);$a=Preview-Removal;$folde"
            "r.Calls.Clear();$b=Apply-Removal $a\n"
            "$reverse=Invoke-DeactivationReviewRequest "
            "@{action='reverse-preview';target=$w.root;user_root=$w.use"
            "r_root;receipt_dir=$b.public.receipt_dir} $transport "
            "$w.now\n"
            "$c=Invoke-DeactivationReviewRequest "
            "@{action='reverse-apply';target=$w.root;user_root=$w.user_"
            "root;expected_id=$reverse.private_plan.preview_id;plan=$re"
            "verse.private_plan} $transport $w.now\n"
            "[Console]::Out.Write((ConvertTo-SchedulerCanonical "
            "@{preview=$a.public;result=$b;reverse=$c;task_absent=($nul"
            "l -eq $folder.Task);calls=@($folder.Calls)}))"
        ),
    )
    assert r["result"]["success"], r
    assert r["preview"]["scheduler"]["root"] != r["preview"]["target"]
    assert r["result"]["public"]["scheduler_applied"] is True
    assert (
        r["reverse"]["public"]["schedulerUndo"]["root"]
        == r["preview"]["scheduler"]["root"]
    )
    assert r["reverse"]["public"]["scheduler_applied"] is False and r["task_absent"]
    assert r["calls"].count("remove") == 1


@pytest.mark.parametrize("stage", ["remove"])
def test_scheduler_failure_has_separate_receipt_and_preserves_files(
    helper_workspace, stage
):
    r = helper_ps(
        helper_workspace,
        (
            "$null=Seed-Owner;$a=Preview-Removal;$folder.FailBefore='"
            f"{stage}"
            "';$b=Apply-Removal $a\n"
            "$receipt=Read-SchedulerJson ([IO.File]::ReadAllText((Join-"
            "Path $b.public.receipt_dir 'receipt.json')))\n"
            "[Console]::Out.Write((ConvertTo-SchedulerCanonical "
            "@{result=$b;receipt=$receipt;content=[IO.File]::ReadAllTex"
            "t((Join-Path $w.repos[0] 'AGENTS.md'))}))"
        ),
    )
    assert not r["result"]["success"]
    assert r["result"]["public"]["files_applied"] is False and "managed" in r["content"]
    assert r["receipt"]["scheduler_followup"]["state"] == "failed"
    assert (
        r["result"]["public"]["scheduler_receipt_dir"]
        != r["result"]["public"]["receipt_dir"]
    )


@pytest.mark.parametrize(
    "mutation,code",
    [
        (
            "$null=Seed-Owner;$folder.Task.Xml=$folder.Task.Xml.Replace('PT1H','PT2H')",
            "owned_task_drift",
        ),
        (
            (
                "$null=Seed-Owner;[IO.File]::AppendAllText((Join-Path "
                "(Get-SchedulerStore $w.user_root) "
                "('runs/'+$seed.run_id+'/manifest.json')),' ')"
            ),
            "owned_manifest_drift",
        ),
    ],
)
def test_unknown_or_drifted_schedule_cannot_be_stopped(
    helper_workspace, mutation, code
):
    # The seed variable keeps the manifest locator fixed, not guessed by task name.
    mutation = mutation.replace("$null=Seed-Owner", "$seed=Seed-Owner")
    r = helper_ps(
        helper_workspace,
        (
            f"{mutation}"
            ";$folder.Calls.Clear();$code='accepted';try{$null=Preview-"
            "Removal}catch{$code=$_.Exception.Message}\n"
            "[Console]::Out.Write((ConvertTo-SchedulerCanonical "
            "@{code=$code;calls=@($folder.Calls);content=[IO.File]::Rea"
            "dAllText((Join-Path $w.repos[0] 'AGENTS.md'))}))"
        ),
    )
    assert r["code"] == code and "managed" in r["content"]
    assert "remove" not in r["calls"]


def test_frozen_enable_settings_and_disable_ignores_broken_saved_config(
    helper_workspace,
):
    r = helper_ps(
        helper_workspace,
        (
            "$base=Join-Path $w.user_root '.anisguard';[void][IO.Direct"
            "ory]::CreateDirectory($base)\n"
            "$path=Join-Path $base 'config.json';[IO.File]::WriteAllTex"
            't($path,\'{"slider-context":0,"evidence-selection-mode":"au'
            "to\"}')\n"
            "$a=Invoke-AutoShieldReviewRequest "
            "@{action='preview';target=$w.root;repos=$w.repos;user_root"
            "=$w.user_root;enable=$true} $transport $w.now\n"
            "[IO.File]::WriteAllText($path,'{\"slider-context\":100}');$c"
            "ode='accepted';try{$null=Invoke-AutoShieldReviewRequest "
            "@{action='apply';target=$w.root;user_root=$w.user_root;exp"
            "ected_id=$a.private_plan.preview_id;plan=$a.private_plan} "
            "$transport $w.now}catch{$code=$_.Exception.Message}\n"
            "[IO.File]::WriteAllText($path,'broken');$d=Invoke-AutoShie"
            "ldReviewRequest @{action='preview';target=$w.root;repos=$w"
            ".repos;user_root=$w.user_root;enable=$false} $transport "
            "$w.now\n"
            "$off=Invoke-AutoShieldReviewRequest "
            "@{action='apply';target=$w.root;user_root=$w.user_root;exp"
            "ected_id=$d.private_plan.preview_id;plan=$d.private_plan} "
            "$transport $w.now\n"
            "[Console]::Out.Write((ConvertTo-SchedulerCanonical "
            "@{code=$code;initial=$a.private_plan.scheduler_plan.config"
            ";off=$off;calls=@($folder.Calls)}))"
        ),
        helper="Enable-AutoShield.ps1",
    )
    assert r["code"] == "consumed_config_drift"
    assert r["initial"]["slider-context"] == 0
    assert (
        r["off"]["public"]["no_change"]
        and r["off"]["public"]["scheduler_applied"] is False
    )
    assert not any(c.startswith(("register", "remove", "enabled:")) for c in r["calls"])


def test_private_review_file_retains_original_plan_and_refuses_overwrite(
    helper_workspace,
):
    r = helper_ps(
        helper_workspace,
        (
            "$a=Preview-Removal;$path=Join-Path $w.user_root "
            "'.anisguard/scheduler-reviews-v1/0123456789abcdef012345678"
            "9abcdef.json';$null=Save-CliReviewFile $path "
            "$a.private_plan\n"
            "$b=Read-CliReviewFile $path $w.user_root "
            "$transport;$code='accepted';try{$null=Save-CliReviewFile "
            "$path $a.private_plan}catch{$code=$_.Exception.Message}\n"
            "[Console]::Out.Write((ConvertTo-SchedulerCanonical "
            "@{same=((Get-SchedulerJsonHash $b) -eq "
            "(Get-SchedulerJsonHash $a.private_plan));code=$code;mode=$"
            "(if($env:OS -ne 'Windows_NT'){[int][IO.File]::GetUnixFileM"
            "ode($path)}else{$null})}))"
        ),
    )
    assert r["same"] and r["code"] == "review_file_exists"
    if os.name != "nt":
        assert r["mode"] == 0o600


@pytest.mark.parametrize(
    "payload",
    [
        '{"action":"preview","action":"apply"}',
        '{"action":"preview","target":null,"user_root":null,"transport":{}}',
        "[]",
        '{"action":"preview","x":NaN}',
        '{"action":"preview","x":1e999}',
        '"' + "x" * 524288 + '"',
    ],
    ids=[
        "duplicate",
        "unknown_field",
        "nonobject",
        "nonfinite",
        "overflow",
        "oversize",
    ],
)
def test_strict_machine_stdin_refuses_without_schedule_or_file_activity(
    helper_workspace, payload
):
    result = subprocess.run(
        [
            PWSH,
            "-NoProfile",
            "-NonInteractive",
            "-File",
            str(Path(helper_workspace["runtime"]) / "Remove-Shield.ps1"),
            "-ReviewJsonStdin",
        ],
        input=payload,
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert result.returncode == 1
    packet = json.loads(result.stdout)
    assert (
        packet["packet_kind"] == "anisguard_deactivation_review"
        and not packet["success"]
    )
    assert packet["private_plan"] is None
    assert not (Path(helper_workspace["user_root"]) / ".anisguard").exists()
    assert "managed" in (Path(helper_workspace["repos"][0]) / "AGENTS.md").read_text()


def test_runsweep_requires_exact_manifest_not_mutable_preferences(helper_workspace):
    result = subprocess.run(
        [
            PWSH,
            "-NoProfile",
            "-NonInteractive",
            "-File",
            str(Path(helper_workspace["runtime"]) / "Enable-AutoShield.ps1"),
            "-RunSweep",
            "-TargetDirectory",
            helper_workspace["root"],
            "-UserRoot",
            helper_workspace["user_root"],
        ],
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert result.returncode == 1
    assert "reviewed_run_manifest_required" in result.stdout
    assert not (Path(helper_workspace["user_root"]) / ".anisguard").exists()


def test_stray_audit_report_only_and_saved_boolean(helper_workspace):
    artifact = Path(helper_workspace["repos"][0]) / "skills.json"
    artifact.write_text("owner data")
    r = helper_ps(
        helper_workspace,
        (
            "$a=Invoke-DeactivationReviewRequest "
            "@{action='preview';target=$w.root;repos=$w.repos;user_root"
            "=$w.user_root;sweep_strays=$true} $transport $w.now\n"
            "[Console]::Out.Write((ConvertTo-SchedulerCanonical "
            "@{public=$a.public;retained=$a.private_plan.sweep_strays;c"
            "ontent=[IO.File]::ReadAllText((Join-Path $w.repos[0] "
            "'skills.json'))}))"
        ),
    )
    assert r["retained"] and r["public"]["stray_audit"]["requested"]
    assert str(artifact) in r["public"]["stray_audit"]["artifacts"]
    assert (
        r["public"]["stray_audit"]["deleted"] is False and r["content"] == "owner data"
    )


def test_import_preserves_cli_review_arguments(helper_workspace):
    r = helper_ps(
        helper_workspace,
        (
            ". (Join-Path $w.runtime 'Remove-Shield.ps1') -LibraryOnly "
            "-TargetDirectory $w.root -UserRoot $w.user_root -DryRun "
            "-ReviewJsonStdin -PlanFile 'original.json' "
            "-ExpectedPreviewId ('a'*64)\n"
            "[Console]::Out.Write((ConvertTo-SchedulerCanonical "
            "@{target=$TargetDirectory;home=$UserRoot;dry=[bool]$DryRun"
            ";json=[bool]$ReviewJsonStdin;library=[bool]$LibraryOnly;pa"
            "th=$PlanFile;expected=$ExpectedPreviewId}))"
        ),
    )
    assert r == dict(
        target=helper_workspace["root"],
        home=helper_workspace["user_root"],
        dry=True,
        json=True,
        library=True,
        path="original.json",
        expected="a" * 64,
    )


def test_unknown_fixed_task_refused_without_ownership_guess(helper_workspace):
    r = helper_ps(
        helper_workspace,
        (
            "$null=Seed-Owner;[IO.File]::Delete((Join-Path "
            "(Get-SchedulerStore $w.user_root) "
            "'ownership.json'));$folder.Calls.Clear()\n"
            "$code='accepted';try{$null=Preview-Removal}catch{$code=$_."
            "Exception.Message}\n"
            "[Console]::Out.Write((ConvertTo-SchedulerCanonical "
            "@{code=$code;calls=@($folder.Calls);content=[IO.File]::Rea"
            "dAllText((Join-Path $w.repos[0] 'AGENTS.md'))}))"
        ),
    )
    assert r["code"] == "unknown_task_collision" and "managed" in r["content"]
    assert "remove" not in r["calls"]


def test_partial_file_failure_keeps_receipt_and_restores_owned_preimages(
    helper_workspace,
):
    (Path(helper_workspace["repos"][0]) / "CLAUDE.md").write_text(
        (
            "Owner\n"
            "<!-- ANISGUARD:CLAUDE:BEGIN -->\n"
            "managed\n"
            "<!-- ANISGUARD:CLAUDE:END -->\n"
        )
    )
    r = helper_ps(
        helper_workspace,
        (
            "$a=Preview-Removal;$original=(Get-Command "
            "Write-DeactivationAtomic).ScriptBlock;$script:writeCount=0"
            "\n"
            "function Write-DeactivationAtomic([string]$Path,[byte[]]$B"
            "ytes,$Mode=$null){if(++$script:writeCount -eq "
            "2){Stop-Scheduler 'injected_file_write_failure'};& "
            "$original $Path $Bytes $Mode}\n"
            "$b=Apply-Removal $a;$receipt=Read-SchedulerJson "
            "([IO.File]::ReadAllText((Join-Path $b.public.receipt_dir "
            "'receipt.json')))\n"
            "Set-Item Function:Write-DeactivationAtomic $original\n"
            "$reverse=Invoke-DeactivationReviewRequest "
            "@{action='reverse-preview';target=$w.root;user_root=$w.use"
            "r_root;receipt_dir=$b.public.receipt_dir} $transport "
            "$w.now\n"
            "$c=Invoke-DeactivationReviewRequest "
            "@{action='reverse-apply';target=$w.root;user_root=$w.user_"
            "root;expected_id=$reverse.private_plan.preview_id;plan=$re"
            "verse.private_plan} $transport $w.now\n"
            "[Console]::Out.Write((ConvertTo-SchedulerCanonical "
            "@{result=$b;receipt=$receipt;reverse=$c;agents=[IO.File]::"
            "ReadAllText((Join-Path $w.repos[0] "
            "'AGENTS.md'));claude=[IO.File]::ReadAllText((Join-Path "
            "$w.repos[0] 'CLAUDE.md'))}))"
        ),
    )
    assert (
        not r["result"]["success"] and r["result"]["public"]["files_may_have_changed"]
    )
    assert r["receipt"]["state"] == "failed"
    assert (
        r["reverse"]["success"]
        and "managed" in r["agents"]
        and "managed" in r["claude"]
    )


@pytest.mark.parametrize(
    "mutation,code",
    [
        (
            "[IO.File]::AppendAllText((Join-Path $w.repos[0] 'AGENTS.md'),'foreign')",
            "file_state_drift",
        ),
        (
            (
                "[IO.File]::AppendAllText((Join-Path "
                "$b.public.receipt_dir 'receipt.json'),' ')"
            ),
            "source_receipt_drift",
        ),
    ],
)
def test_file_reverse_keeps_original_review_and_refuses_drift(
    helper_workspace, mutation, code
):
    r = helper_ps(
        helper_workspace,
        (
            "$a=Preview-Removal;$b=Apply-Removal $a\n"
            "$reverse=Invoke-DeactivationReviewRequest "
            "@{action='reverse-preview';target=$w.root;user_root=$w.use"
            "r_root;receipt_dir=$b.public.receipt_dir} $transport "
            "$w.now\n"
            f"{mutation}"
            ";$code='accepted';try{$null=Invoke-DeactivationReviewReque"
            "st @{action='reverse-apply';target=$w.root;user_root=$w.us"
            "er_root;expected_id=$reverse.private_plan.preview_id;plan="
            "$reverse.private_plan} $transport "
            "$w.now}catch{$code=$_.Exception.Message}\n"
            "[Console]::Out.Write((ConvertTo-SchedulerCanonical "
            "@{code=$code;content=[IO.File]::ReadAllText((Join-Path "
            "$w.repos[0] 'AGENTS.md'))}))"
        ),
    )
    assert r["code"] == code and "managed" not in r["content"]


def test_cli_ack_without_original_private_plan_refuses_before_com(helper_workspace):
    result = subprocess.run(
        [
            PWSH,
            "-NoProfile",
            "-NonInteractive",
            "-File",
            str(Path(helper_workspace["runtime"]) / "Remove-Shield.ps1"),
            "-TargetDirectory",
            helper_workspace["root"],
            "-UserRoot",
            helper_workspace["user_root"],
            "-NonInteractive",
            "-ExpectedPreviewId",
            "a" * 64,
        ],
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert result.returncode == 1 and "original_review_file_required" in result.stdout
    assert not (
        Path(helper_workspace["root"]) / ".anisguard-deactivation-recovery"
    ).exists()


def test_initial_off_no_managed_files_is_true_noop(helper_workspace):
    (Path(helper_workspace["repos"][0]) / "AGENTS.md").write_text("Owner only\n")
    r = helper_ps(
        helper_workspace,
        (
            "$a=Preview-Removal;$b=Apply-Removal $a\n"
            "[Console]::Out.Write((ConvertTo-SchedulerCanonical "
            "@{result=$b;no_home=(-not(Test-Path (Join-Path "
            "$w.user_root '.anisguard')));no_receipt=(-not(Test-Path "
            "(Join-Path $w.root '.anisguard-deactivation-recovery')))})"
            ")"
        ),
    )
    assert r["result"]["success"] and r["result"]["public"]["no_change"]
    assert (
        r["result"]["public"]["receipt_dir"] is None
        and r["no_home"]
        and r["no_receipt"]
    )


def test_scheduler_inspect_readonly_and_original_reverse_apply(helper_workspace):
    r = helper_ps(
        helper_workspace,
        (
            "$seed=Seed-Owner;$folder.Calls.Clear()\n"
            "$inspection=Invoke-AutoShieldReviewRequest "
            "@{action='inspect';user_root=$w.user_root} $transport "
            "$w.now\n"
            "$a=Invoke-AutoShieldReviewRequest "
            "@{action='reverse-preview';target=$w.root;user_root=$w.use"
            "r_root;receipt_dir=$seed.receipt_dir} $transport $w.now\n"
            "$still_registered=($null -ne $folder.Task)\n"
            "$preflight=Invoke-AutoShieldReviewRequest "
            "@{action='preflight';target=$w.root;user_root=$w.user_root"
            ";expected_id=$a.private_plan.preview_id;plan=$a.private_pl"
            "an} $transport $w.now\n"
            "$b=Invoke-AutoShieldReviewRequest "
            "@{action='reverse-apply';target=$w.root;user_root=$w.user_"
            "root;expected_id=$a.private_plan.preview_id;plan=$a.privat"
            "e_plan} $transport $w.now\n"
            "[Console]::Out.Write((ConvertTo-SchedulerCanonical "
            "@{inspect=$inspection;preview=$a.public;record=$a.private_"
            "plan;preflight=$preflight;applied=$b;still_registered=$sti"
            "ll_registered;now_absent=($null -eq "
            "$folder.Task);calls=@($folder.Calls)}))"
        ),
    )
    assert r["inspect"]["success"] and r["inspect"]["public"]["read_only"]
    assert r["inspect"]["public"]["registered"] and r["inspect"]["private_plan"] is None
    assert r["still_registered"] and r["now_absent"] and r["preflight"]["success"]
    assert (
        r["record"]["kind"] == "scheduler_reverse"
        and r["record"]["source_receipt_hash"]
    )
    assert r["applied"]["success"] and r["applied"]["public"]["reversed"]
    assert r["applied"]["public"]["scheduler_applied"] is True
    assert not any(s in json.dumps(r["preview"]) for s in ("base64", "sddl", "<Task"))
    assert r["calls"].count("remove") == 1


@pytest.mark.parametrize(
    "mutation,code",
    [
        ("$w.now='2026-10-06T09:10:00Z'", "preview_expired"),
        (
            (
                "[IO.File]::AppendAllText((Join-Path $seed.receipt_dir "
                "'receipt.json'),' ')"
            ),
            "source_receipt_drift",
        ),
        (
            "$folder.Task.Xml=$folder.Task.Xml.Replace('PT1H','PT2H')",
            "reverse_state_drift",
        ),
        (
            (
                "[IO.File]::AppendAllText((Join-Path $w.runtime "
                "'Enable-AutoShield.ps1'),'# foreign')"
            ),
            "source_drift",
        ),
    ],
)
def test_scheduler_reverse_refuses_original_record_drift(
    helper_workspace, mutation, code
):
    r = helper_ps(
        helper_workspace,
        (
            "$seed=Seed-Owner\n"
            "$a=Invoke-AutoShieldReviewRequest "
            "@{action='reverse-preview';target=$w.root;user_root=$w.use"
            "r_root;receipt_dir=$seed.receipt_dir} $transport $w.now\n"
            f"{mutation}"
            ";$folder.Calls.Clear();$code='accepted';try{$null=Invoke-A"
            "utoShieldReviewRequest @{action='reverse-apply';target=$w."
            "root;user_root=$w.user_root;expected_id=$a.private_plan.pr"
            "eview_id;plan=$a.private_plan} $transport "
            "$w.now}catch{$code=$_.Exception.Message}\n"
            "[Console]::Out.Write((ConvertTo-SchedulerCanonical "
            "@{code=$code;task_remains=($null -ne "
            "$folder.Task);calls=@($folder.Calls)}))"
        ),
    )
    assert r["code"] == code and r["task_remains"]
    assert not any(c.startswith(("register", "remove", "enabled:")) for c in r["calls"])


def test_cli_inspect_flag_conflicts_fail_before_com_and_canonical_prefix(
    helper_workspace,
):
    result = subprocess.run(
        [
            PWSH,
            "-NoProfile",
            "-NonInteractive",
            "-File",
            str(Path(helper_workspace["runtime"]) / "Enable-AutoShield.ps1"),
            "-Inspect",
            "-Disable",
            "-UserRoot",
            helper_workspace["user_root"],
        ],
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert result.returncode == 1 and "ambiguous_review_action" in result.stdout
    assert result.stdout.count("[SCHEDULER_RESULT] ") == 1
    assert "[AUTO_SHIELD_RESULT]" not in result.stdout
    assert not (Path(helper_workspace["user_root"]) / ".anisguard").exists()


@pytest.mark.parametrize("kind", ["file", "symlink"])
def test_preview_refuses_existing_recovery_collision_without_changes(
    helper_workspace, kind
):
    base = Path(helper_workspace["root"]) / ".anisguard-deactivation-recovery"
    if kind == "file":
        base.write_text("owner collision")
    else:
        outside = Path(helper_workspace["user_root"]) / "foreign-recovery"
        outside.mkdir()
        try:
            base.symlink_to(outside, target_is_directory=True)
        except OSError:
            pytest.skip("Symlinks unavailable")
    r = helper_ps(
        helper_workspace,
        (
            "$code='accepted';try{$null=Preview-Removal}catch{$code=$_."
            "Exception.Message}\n"
            "[Console]::Out.Write((ConvertTo-SchedulerCanonical "
            "@{code=$code;calls=@($folder.Calls);content=[IO.File]::Rea"
            "dAllText((Join-Path $w.repos[0] 'AGENTS.md'))}))"
        ),
    )
    assert (
        r["code"] in ("linked_path", "invalid_file_recovery_root")
        and "managed" in r["content"]
    )
    assert not any(c.startswith(("register", "remove", "enabled:")) for c in r["calls"])


def test_scheduler_pre_mutation_refusal_records_not_started(helper_workspace):
    r = helper_ps(
        helper_workspace,
        (
            "$null=Seed-Owner;$a=Preview-Removal;$folder.Calls.Clear()\n"
            "function Apply-SchedulerTransaction {Stop-Scheduler "
            "'injected_preflight_refusal'}\n"
            "$b=Apply-Removal $a;$receipt=Read-SchedulerJson "
            "([IO.File]::ReadAllText((Join-Path $b.public.receipt_dir "
            "'receipt.json')))\n"
            "$reverse=Invoke-DeactivationReviewRequest "
            "@{action='reverse-preview';target=$w.root;user_root=$w.use"
            "r_root;receipt_dir=$b.public.receipt_dir} $transport "
            "$w.now\n"
            "[Console]::Out.Write((ConvertTo-SchedulerCanonical "
            "@{result=$b;receipt=$receipt;reverse=$reverse.public;calls"
            "=@($folder.Calls);content=[IO.File]::ReadAllText((Join-Pat"
            "h $w.repos[0] 'AGENTS.md'))}))"
        ),
    )
    assert not r["result"]["success"] and "managed" in r["content"]
    assert r["receipt"]["scheduler_followup"]["state"] == "not_started"
    assert r["reverse"]["changed_files"] == 0
    assert not any(c.startswith(("register", "remove", "enabled:")) for c in r["calls"])


def test_owned_schedule_only_preview_refuses_recovery_collision(helper_workspace):
    (Path(helper_workspace["repos"][0]) / "AGENTS.md").write_text("Owner only\n")
    base = Path(helper_workspace["root"]) / ".anisguard-deactivation-recovery"
    base.write_text("Owner collision")
    r = helper_ps(
        helper_workspace,
        (
            "$null=Seed-Owner;$folder.Calls.Clear();$code='accepted';tr"
            "y{$null=Preview-Removal}catch{$code=$_.Exception.Message}\n"
            "[Console]::Out.Write((ConvertTo-SchedulerCanonical "
            "@{code=$code;task_exists=($null -ne "
            "$folder.Task);calls=@($folder.Calls)}))"
        ),
    )
    assert r["code"] == "invalid_file_recovery_root" and r["task_exists"]
    assert not any(c.startswith(("register", "remove", "enabled:")) for c in r["calls"])


def test_original_preflight_refuses_late_recovery_collision(helper_workspace):
    r = helper_ps(
        helper_workspace,
        (
            "$a=Preview-Removal;[IO.File]::WriteAllText((Join-Path "
            "$w.root '.anisguard-deactivation-recovery'),'Owner "
            "collision');$folder.Calls.Clear()\n"
            "$code='accepted';try{$null=Apply-Removal "
            "$a}catch{$code=$_.Exception.Message}\n"
            "[Console]::Out.Write((ConvertTo-SchedulerCanonical "
            "@{code=$code;calls=@($folder.Calls);content=[IO.File]::Rea"
            "dAllText((Join-Path $w.repos[0] 'AGENTS.md'))}))"
        ),
    )
    assert r["code"] == "invalid_file_recovery_root" and "managed" in r["content"]
    assert not any(c.startswith(("register", "remove", "enabled:")) for c in r["calls"])
