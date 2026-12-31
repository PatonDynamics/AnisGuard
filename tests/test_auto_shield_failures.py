"""Actual reviewed helpers, immutable runs and injected transports; no OS schedules."""

from __future__ import annotations

import importlib.util
import json
import os
import subprocess
from pathlib import Path

import pytest

from anisguard.platform import scheduler_transaction as scheduler_core

ROOT = Path(__file__).resolve().parents[1]


def fixture_module(name):
    spec = importlib.util.spec_from_file_location(
        "auto_failure_" + name, ROOT / "tests" / f"{name}.py"
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


LINUX = fixture_module("test_scheduler_helpers")
WINDOWS = fixture_module("test_scheduler_helpers_ps")
CORE = fixture_module("test_scheduler_transaction")


@pytest.fixture
def linux(tmp_path):
    if os.name == "nt":
        pytest.skip("Linux helper execution requires a Linux host")
    return LINUX.Harness(tmp_path)


@pytest.fixture
def windows(tmp_path):
    if not WINDOWS.PWSH:
        pytest.skip("PowerShell unavailable")
    return WINDOWS.helper_workspace.__wrapped__(tmp_path)


def retained_apply(h, disable=False, ok=True):
    path = h.review_file(2 if disable else 1)
    flags = ["-d"] if disable else []
    review = h.enable(*flags, "--plan-file", path)
    return h.enable(*flags, "--plan-file", path, "--apply", review["preview_id"], ok=ok)


def linux_state(h):
    return json.loads(h.state.read_text())


def load_transport(h):
    transport = CORE.FakeTransport(h.home)
    for key, value in linux_state(h).items():
        if hasattr(transport, key) and key not in ("home", "calls", "hook"):
            setattr(transport, key, value)
    return transport


def windows_ps(w, body):
    return WINDOWS.helper_ps(w, body)


@pytest.mark.parametrize(
    "failure", ["enable", "daemon-reload", "cron_read", "cron_write"]
)
def test_linux_enable_propagates_failure(linux, failure):
    if failure == "cron_read":
        linux.fake(cron_read_error=True)
        result = linux.enable("--plan-file", linux.review_file(), ok=False)
        assert not linux.mutations() and not result["scheduler_applied"]
    else:
        linux.fake(failure="-" if failure == "cron_write" else failure)
        result = retained_apply(linux, ok=False)
        assert result["state"] == "failed" and not result["scheduler_applied"]
        receipt = Path(result["receipt_dir"])
        assert (receipt / "before.json").is_file()
        assert json.loads((receipt / "receipt.json").read_text())["state"] == "failed"
    assert "owner-command # preserve" in linux_state(linux)["cron"]


@pytest.mark.parametrize(
    "failure", ["show", "stop", "disable", "daemon-reload", "cron_write"]
)
def test_linux_disable_does_not_claim_success(linux, failure):
    linux.install()
    unit = linux.home / ".config/systemd/user/anisguard-autoshield.timer"
    before = unit.read_bytes()
    linux.fake(failure="-" if failure == "cron_write" else failure)
    mutations = len(linux.mutations())
    if failure == "show":
        result = linux.enable("-d", "--plan-file", linux.review_file(2), ok=False)
        assert len(linux.mutations()) == mutations
    else:
        result = retained_apply(linux, disable=True, ok=False)
    assert not result["success"] and not result["scheduler_applied"]
    assert "owner-command # preserve" in linux_state(linux)["cron"]
    if failure in ("show", "stop", "disable"):
        assert unit.read_bytes() == before


@pytest.mark.parametrize("systemd", [True, False])
def test_linux_enable_preserves_cron_and_both_requested_jobs(linux, systemd):
    linux.fake(systemd=systemd)
    result = retained_apply(linux)
    assert result["scheduler_applied"] and result["state"] == "applied"
    cron = linux_state(linux)["cron"]
    assert "owner-command # preserve" in cron
    assert cron.count("# anisguard-librarian") == 1
    assert cron.count("# anisguard-autoshield") == (0 if systemd else 1)
    owner = json.loads(
        (linux.home / scheduler_core.BASE / "ownership.json").read_text()
    )
    manifest = json.loads(
        (
            linux.home
            / scheduler_core.BASE
            / "runs"
            / owner["run_id"]
            / "manifest.json"
        ).read_text()
    )
    assert {j["job_id"] for j in manifest["jobs"]} == {"autosweep", "librarian"}
    assert next(j for j in manifest["jobs"] if j["job_id"] == "librarian")[
        "scope"
    ] == str(linux.runtime)


def test_linux_disable_empty_table_and_missing_unit_succeeds(linux):
    linux.fake(cron=None, empty_absent_states=True)
    result = linux.enable("-d")
    assert result["success"] and result["no_change"] and not result["scheduler_applied"]
    assert not linux.mutations() and not (linux.home / scheduler_core.BASE).exists()


@pytest.mark.parametrize("failure", ["inspection", "remove", "register"])
def test_windows_scheduler_errors_are_not_success(windows, failure):
    setup = (
        "$folder.EnumerationFails=$true"
        if failure == "inspection"
        else "$null=Seed-Owner;$folder.FailBefore='remove'"
        if failure == "remove"
        else "$folder.FailBefore='register'"
    )
    enable = failure == "register"
    r = windows_ps(
        windows,
        (
            f"{setup}"
            ";$folder.Calls.Clear();$result=$null;$failureCode=$null\n"
            "try{$a=Invoke-AutoShieldReviewRequest "
            "@{action='preview';target=$w.root;repos=$w.repos;user_root=$w.user_root;"
            "enable=$"
            f"{str(enable).lower()}"
            "} $transport $w.now\n"
            "$result=Invoke-AutoShieldReviewRequest "
            "@{action='apply';target=$w.root;user_root=$w.user_root;expected_id=$a.pr"
            "ivate_plan.preview_id;plan=$a.private_plan} $transport "
            "$w.now}catch{$failureCode=$_.Exception.Message}\n"
            "[Console]::Out.Write((ConvertTo-SchedulerCanonical "
            "@{result=$result;error=$failureCode;calls=@($folder.Calls)}))"
        ),
    )
    if failure == "inspection":
        assert r["error"] == "task_enumeration_failed" and not any(
            c.startswith(("remove", "register", "enabled:")) for c in r["calls"]
        )
    else:
        assert not r["result"]["success"] and r["result"]["public"]["state"] == "failed"
        assert Path(r["result"]["public"]["receipt_dir"], "before.json").exists()
        assert r["result"]["public"].get("scheduler_applied") is not True


@pytest.mark.parametrize("present", [True, False])
def test_windows_disable_distinguishes_absence_from_failure(windows, present):
    r = windows_ps(
        windows,
        (
            f"{('$null=Seed-Owner;' if present else '')}"
            "$folder.Calls.Clear()\n"
            "$a=Invoke-AutoShieldReviewRequest @{action='preview';target=$w.root;repo"
            "s=$w.repos;user_root=$w.user_root;enable=$false} $transport $w.now\n"
            "$b=Invoke-AutoShieldReviewRequest @{action='apply';target=$w.root;user_r"
            "oot=$w.user_root;expected_id=$a.private_plan.preview_id;plan=$a.private_"
            "plan} $transport $w.now\n"
            "[Console]::Out.Write((ConvertTo-SchedulerCanonical "
            "@{result=$b;calls=@($folder.Calls)}))"
        ),
    )
    assert r["result"]["success"]
    assert ("remove" in r["calls"]) is present
    assert r["result"]["public"]["scheduler_applied"] is present
    if not present:
        assert (
            r["result"]["public"]["no_change"]
            and r["result"]["public"]["receipt_dir"] is None
        )


def test_windows_sweep_propagates_deployer_failure(windows):
    r = windows_ps(
        windows,
        (
            "$seed=Seed-Owner;$script:captured=$null\n"
            "$transport.run={param($job);$script:captured=$job;return "
            "Invoke-SchedulerLoggedProcess $job {param($info);$info.FileName=(Get-Pro"
            "cess -Id $PID).Path;$info.Arguments='-NoProfile -NonInteractive "
            "-Command \"[Console]::Out.WriteLine(''inert deploy failure'');exit "
            "7\"';return [Diagnostics.Process]::Start($info)}}\n"
            "$code='accepted';try{$null=Invoke-SchedulerRunManifest (Join-Path "
            "(Get-SchedulerStore $w.user_root) ('runs/'+$seed.run_id+'/manifest.json'"
            ")) 'autosweep' $transport}catch{$code=$_.Exception.Message}\n"
            "[Console]::Out.Write((ConvertTo-SchedulerCanonical "
            "@{code=$code;job=$script:captured;log=[IO.File]::ReadAllText((Join-Path "
            "$w.user_root '.anisguard/autoshield.log'))}))"
        ),
    )
    assert r["code"] == "scheduled_job_failed" and "-OnlyNew" in r["job"]["arguments"]
    assert "inert deploy failure" in r["log"] and "[exit 7]" in r["log"]
    assert "[exit 0]" not in r["log"]


def test_linux_cron_fallback_refuses_failed_install(linux):
    linux.fake(systemd=False, failure="-")
    result = retained_apply(linux, ok=False)
    assert result["state"] == "failed" and not result["scheduler_applied"]
    assert "owner-command # preserve" in linux_state(linux)["cron"]


def test_windows_registration_success_is_reported(windows):
    r = windows_ps(
        windows,
        (
            "$a=Invoke-AutoShieldReviewRequest @{action='preview';target=$w.root;repo"
            "s=$w.repos;user_root=$w.user_root;enable=$true} $transport $w.now\n"
            "$before=($null -eq $folder.Task);$b=Invoke-AutoShieldReviewRequest "
            "@{action='apply';target=$w.root;user_root=$w.user_root;expected_id=$a.pr"
            "ivate_plan.preview_id;plan=$a.private_plan} $transport $w.now\n"
            "[Console]::Out.Write((ConvertTo-SchedulerCanonical "
            "@{preview=$a.public;result=$b;before=$before;calls=@($folder.Calls)}))"
        ),
    )
    assert r["before"] and not r["preview"]["scheduler_applied"]
    assert (
        r["result"]["success"]
        and r["result"]["public"]["registered"]
        and r["result"]["public"]["enabled"]
    )
    assert (
        r["result"]["public"]["scheduler_applied"]
        and not r["result"]["public"]["real_os_acceptance"]
    )
    assert "register:58" in r["calls"] and not any(
        c.startswith("Run") for c in r["calls"]
    )


INVALID = [
    "{broken",
    "[]",
    "null",
    '{"cb-aiexclude":"false"}',
    '{"cb-repomemory":null}',
    '{"cb-globalhook":0}',
    '{"slider-context":true}',
    '{"slider-context":1.5}',
    '{"slider-context":-1}',
    '{"slider-context":101}',
    '{"slider-context":"20; unexpected-command"}',
]


@pytest.mark.parametrize("contents", INVALID)
@pytest.mark.parametrize("platform", ["linux", "windows"])
def test_invalid_preferences_refuse_before_scheduler_or_sweep(
    request, platform, contents
):
    fixture = request.getfixturevalue(platform)
    home = fixture.home if platform == "linux" else Path(fixture["user_root"])
    path = home / ".anisguard/config.json"
    path.parent.mkdir(exist_ok=True)
    path.write_text(contents)
    if platform == "linux":
        result = fixture.enable("--plan-file", fixture.review_file(), ok=False)
        assert not result["scheduler_applied"] and not fixture.mutations()
        assert "owner-command # preserve" in linux_state(fixture)["cron"]
    else:
        r = windows_ps(
            fixture,
            (
                "$code='accepted';try{$null=Invoke-AutoShieldReviewRequest "
                "@{action='preview';target=$w.root;repos=$w.repos;user_root=$w.user_r"
                "oot;enable=$true} $transport $w.now}catch{$code=$_.Exception.Message"
                "}\n"
                "[Console]::Out.Write((ConvertTo-SchedulerCanonical "
                "@{code=$code;calls=@($folder.Calls)}))"
            ),
        )
        assert r["code"] != "accepted" and r["calls"] == []
    assert (
        path.read_text() == contents
        and not (home / ".anisguard/autoshield.log").exists()
    )


@pytest.mark.parametrize("platform", ["linux", "windows"])
def test_non_file_preferences_are_not_missing_preferences(request, platform):
    fixture = request.getfixturevalue(platform)
    home = fixture.home if platform == "linux" else Path(fixture["user_root"])
    (home / ".anisguard/config.json").mkdir(parents=True)
    if platform == "linux":
        fixture.enable("--plan-file", fixture.review_file(), ok=False)
        assert not fixture.mutations()
    else:
        r = windows_ps(
            fixture,
            (
                "$code='accepted';try{$null=Invoke-AutoShieldReviewRequest "
                "@{action='preview';target=$w.root;repos=$w.repos;user_root=$w.user_r"
                "oot;enable=$true} $transport $w.now}catch{$code=$_.Exception.Message"
                "}\n"
                "[Console]::Out.Write((ConvertTo-SchedulerCanonical "
                "@{code=$code;calls=@($folder.Calls)}))"
            ),
        )
        assert r["code"] == "not_regular_file" and r["calls"] == []


@pytest.mark.parametrize("platform", ["linux", "windows"])
def test_broken_preferences_do_not_prevent_explicit_disable(request, platform):
    fixture = request.getfixturevalue(platform)
    if platform == "linux":
        fixture.install()
        (fixture.home / ".anisguard/config.json").write_text("{broken")
        result = retained_apply(fixture, disable=True)
        assert (
            result["scheduler_applied"]
            and not fixture.enable("--inspect")["registered"]
        )
    else:
        r = windows_ps(
            fixture,
            (
                "$null=Seed-Owner;[IO.File]::WriteAllText((Join-Path $w.user_root "
                "'.anisguard/config.json'),'{broken')\n"
                "$a=Invoke-AutoShieldReviewRequest @{action='preview';target=$w.root;"
                "repos=$w.repos;user_root=$w.user_root;enable=$false} $transport "
                "$w.now\n"
                "$b=Invoke-AutoShieldReviewRequest @{action='apply';target=$w.root;us"
                "er_root=$w.user_root;expected_id=$a.private_plan.preview_id;plan=$a."
                "private_plan} $transport $w.now\n"
                "[Console]::Out.Write((ConvertTo-SchedulerCanonical "
                "@{result=$b;absent=($null -eq $folder.Task)}))"
            ),
        )
        assert (
            r["result"]["success"]
            and r["absent"]
            and r["result"]["public"]["scheduler_applied"]
        )


FALSE_CHOICES = {
    "cb-aiexclude": False,
    "cb-copilotignore": False,
    "cb-claudemd": False,
    "cb-repomemory": False,
    "cb-globalmemory": False,
    "cb-globalhook": True,
}


@pytest.mark.parametrize("slider_value", [0, "0", 100, "100"])
def test_windows_sweep_preserves_explicit_bounds_and_false_choices(
    windows, slider_value
):
    path = Path(windows["user_root"]) / ".anisguard/config.json"
    path.parent.mkdir()
    path.write_text(json.dumps({"slider-context": slider_value, **FALSE_CHOICES}))
    r = windows_ps(
        windows,
        (
            "$a=Invoke-AutoShieldReviewRequest @{action='preview';target=$w.root;repo"
            "s=$w.repos;user_root=$w.user_root;enable=$true} $transport $w.now\n"
            "$b=Invoke-AutoShieldReviewRequest @{action='apply';target=$w.root;user_r"
            "oot=$w.user_root;expected_id=$a.private_plan.preview_id;plan=$a.private_"
            "plan} $transport $w.now\n"
            "[IO.File]::WriteAllText((Join-Path $w.user_root "
            '\'.anisguard/config.json\'),\'{"slider-context":50,"cb-aiexclude":true}'
            "')\n"
            "$script:captured=$null;$transport.run={param($job);$script:captured=$job"
            ";return [int]0}\n"
            "$run=Invoke-SchedulerRunManifest (Join-Path (Get-SchedulerStore "
            "$w.user_root) ('runs/'+$a.private_plan.scheduler_plan.run_id+'/manifest."
            "json')) 'autosweep' $transport\n"
            "[Console]::Out.Write((ConvertTo-SchedulerCanonical "
            "@{run=$run;job=$script:captured;config=$a.private_plan.scheduler_plan.co"
            "nfig}))"
        ),
    )
    args = r["job"]["arguments"]
    assert r["run"]["success"] and args[args.index("-ContextLimitPercent") + 1] == str(
        slider_value
    )
    assert "-OnlyNew" in args and "-RepoListFile" not in args
    assert not set(args) & {
        "-DropAiExclude",
        "-DropCopilotIgnore",
        "-DropClaudeMd",
        "-DeployCognitiveMemory",
        "-EnableGlobalMemory",
    }


@pytest.mark.parametrize("slider_value", [0, "0", 100, "100"])
def test_linux_registration_preserves_explicit_bounds_and_false_choices(
    linux, slider_value
):
    path = linux.home / ".anisguard/config.json"
    path.parent.mkdir()
    path.write_text(
        json.dumps({"slider-context": slider_value, **FALSE_CHOICES}),
        encoding="utf-8-sig",
    )
    retained_apply(linux)
    owner = json.loads(
        (linux.home / scheduler_core.BASE / "ownership.json").read_text()
    )
    manifest = (
        linux.home / scheduler_core.BASE / "runs" / owner["run_id"] / "manifest.json"
    )
    path.write_text('{"slider-context":50,"cb-aiexclude":true}')
    transport = load_transport(linux)
    result = scheduler_core.run_manifest(manifest, "autosweep", transport=transport)
    args = next(
        argv
        for argv, _ in transport.calls
        if len(argv) > 1 and argv[1] == str(linux.runtime / "Deploy-Shield.sh")
    )
    assert result["success"] and args[args.index("-l") + 1] == str(slider_value)
    assert "-o" in args and not set(args) & {"-a", "-c", "-d", "-m", "-g"}


def test_windows_saved_bom_is_compatible_but_stdin_remains_strict(windows):
    path = Path(windows["user_root"]) / ".anisguard/config.json"
    path.parent.mkdir()
    path.write_text('{"slider-context":0,"cb-aiexclude":false}', encoding="utf-8-sig")
    r = windows_ps(
        windows,
        (
            "$a=Invoke-AutoShieldReviewRequest @{action='preview';target=$w.root;repo"
            "s=$w.repos;user_root=$w.user_root;enable=$true} $transport $w.now\n"
            "[Console]::Out.Write((ConvertTo-SchedulerCanonical "
            "@{config=$a.private_plan.scheduler_plan.config;calls=@($folder.Calls)}))"
        ),
    )
    assert r["config"]["slider-context"] == 0 and r["config"]["cb-aiexclude"] is False
    assert not any(c.startswith(("register", "remove", "enabled:")) for c in r["calls"])
    result = subprocess.run(
        [
            WINDOWS.PWSH,
            "-NoProfile",
            "-NonInteractive",
            "-File",
            str(Path(windows["runtime"]) / "Enable-AutoShield.ps1"),
            "-ReviewJsonStdin",
        ],
        input=b'\xef\xbb\xbf{"action":"inspect"}',
        capture_output=True,
        timeout=60,
    )
    assert (
        result.returncode == 1
        and json.loads(result.stdout)["public"]["error"] == "invalid_json"
    )


def test_windows_unknown_owned_name_cannot_be_force_disabled(windows):
    r = windows_ps(
        windows,
        (
            "$null=Seed-Owner;[IO.File]::Delete((Join-Path (Get-SchedulerStore "
            "$w.user_root) 'ownership.json'));$folder.Calls.Clear()\n"
            "$code='accepted';try{$null=Invoke-AutoShieldReviewRequest "
            "@{action='preview';target=$w.root;repos=$w.repos;user_root=$w.user_root;"
            "enable=$false} $transport $w.now}catch{$code=$_.Exception.Message}\n"
            "[Console]::Out.Write((ConvertTo-SchedulerCanonical "
            "@{code=$code;calls=@($folder.Calls);task_exists=($null -ne "
            "$folder.Task)}))"
        ),
    )
    assert (
        r["code"] == "unknown_task_collision"
        and r["task_exists"]
        and "remove" not in r["calls"]
    )


@pytest.mark.parametrize("contents", INVALID)
def test_windows_run_keeps_frozen_preferences_when_latest_saved_json_is_invalid(
    windows, contents
):
    # A scheduled run consumes its admitted immutable workflow, so invalid latest
    # choices affect a new review and do not rewrite an already admitted job.
    encoded = json.dumps(contents).replace("'", "''")
    r = windows_ps(
        windows,
        (
            "$seed=Seed-Owner;[IO.File]::WriteAllText((Join-Path $w.user_root "
            "'.anisguard/config.json'),(Read-SchedulerJson '"
            f"{encoded}"
            "'))\n"
            "$script:captured=$null;$transport.run={param($job);$script:captured=$job"
            ";return [int]0}\n"
            "$run=Invoke-SchedulerRunManifest (Join-Path (Get-SchedulerStore "
            "$w.user_root) ('runs/'+$seed.run_id+'/manifest.json')) 'autosweep' "
            "$transport\n"
            "[Console]::Out.Write((ConvertTo-SchedulerCanonical "
            "@{run=$run;job=$script:captured}))"
        ),
    )
    assert (
        r["run"]["success"] and r["run"]["settings_source"] == "reviewed_run_manifest"
    )
    args = r["job"]["arguments"]
    assert args[args.index("-ContextLimitPercent") + 1] == "20"
    assert args[args.index("-WorkflowConfigFile") + 1].endswith("workflow.json")


def test_windows_run_refuses_mutated_immutable_workflow_before_deployer(windows):
    r = windows_ps(
        windows,
        (
            "$seed=Seed-Owner;$path=Join-Path (Get-SchedulerStore $w.user_root) "
            "('runs/'+$seed.run_id+'/workflow.json');[IO.File]::AppendAllText($path,'"
            " ')\n"
            "$script:invoked=$false;$transport.run={param($job);$script:invoked=$true"
            ";return [int]0}\n"
            "$code='accepted';try{$null=Invoke-SchedulerRunManifest (Join-Path "
            "(Get-SchedulerStore $w.user_root) ('runs/'+$seed.run_id+'/manifest.json'"
            ")) 'autosweep' $transport}catch{$code=$_.Exception.Message}\n"
            "[Console]::Out.Write((ConvertTo-SchedulerCanonical "
            "@{code=$code;invoked=$script:invoked}))"
        ),
    )
    assert r["code"] == "run_payload_mismatch" and not r["invoked"]
