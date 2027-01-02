"""Execute the shortcut helper with mock COM in private PowerShell/Linux profiles.

Profile folder declarations are redirected in a disposable helper copy. The IO
fault fixtures replace one syscall boundary, while running the real receipt,
ownership, staging, apply, and recovery logic. These do not prove Windows COM,
ACL, Desktop redirection, or native interrupt behavior.
"""

import hashlib
import json
import shutil
import subprocess
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
PWSH = shutil.which("pwsh")
pytestmark = pytest.mark.skipif(PWSH is None, reason="PowerShell is unavailable")
NAMES = ("AnisGuard", "AnisGuard - Remove Shield", "AnisGuard - Visual Work Tree")

MOCK_COM = r"""
$global:saveCount = 0
function New-Object {
    param([string]$TypeName, [object[]]$ArgumentList, [string]$ComObject)
    if ($ComObject) {
        if ($env:SHORTCUT_FAULT -eq 'com') {
            throw 'injected COM initialization failure'
        }
        $shell = [pscustomobject]@{}
        $shell | Add-Member ScriptMethod CreateShortcut {
            param($path)
            $link = [pscustomobject]@{
                Path=$path;TargetPath='';Arguments=''
                WorkingDirectory='';Description=''
            }
            if ([IO.File]::Exists($path)) {
                $data = [IO.File]::ReadAllText($path) | ConvertFrom-Json
                $fields = 'TargetPath','Arguments','WorkingDirectory','Description'
                foreach ($field in $fields) {
                    $link.$field = $data.$field
                }
            }
            $link | Add-Member ScriptMethod Save {
                $global:saveCount++
                if ($env:SHORTCUT_FAULT -eq "save-$global:saveCount") {
                    throw 'injected shortcut Save failure'
                }
                $fields = 'TargetPath','Arguments','WorkingDirectory','Description'
                $payload = $this | Select-Object -Property $fields | ConvertTo-Json
                [IO.File]::WriteAllText($this.Path, $payload)
            }
            return $link
        }
        return $shell
    }
    Microsoft.PowerShell.Utility\New-Object @PSBoundParameters
}
try {
    $result = & $env:SHORTCUT_HELPER @args
    if ($result) {
        Write-Output ('RESULT_JSON:' + ($result | ConvertTo-Json -Compress))
    }
} catch { Write-Output ('FAILURE:' + $_.Exception.Message); exit 1 }
"""


def ps_literal(value):
    return "'" + str(value).replace("'", "''") + "'"


@pytest.fixture
def profile(tmp_path):
    root = tmp_path / "private [profile]"
    runtime = root / "runtime [app]"
    desktop = root / "Desktop [literal]"
    appdata = root / "AppData [literal]"
    for path in (runtime, desktop, appdata):
        path.mkdir(parents=True)
    start_menu = appdata / "Microsoft/Windows/Start Menu/Programs/AnisGuard"
    start_menu.parent.mkdir(parents=True)
    (runtime / "server.ps1").write_text("# inert fixture\n")
    source = (REPO / "scripts" / "windows" / "Create-Desktop-Shortcuts.ps1").read_text()
    source = source.replace(
        "$desktop = [Environment]::GetFolderPath('Desktop')",
        "$desktop = " + ps_literal(desktop),
    ).replace(
        "$applicationData = [Environment]::GetFolderPath('ApplicationData')",
        "$applicationData = " + ps_literal(appdata),
    )
    helper = runtime / "Create-Desktop-Shortcuts.ps1"
    helper.write_text(source)
    driver = root / "mock-com.ps1"
    driver.write_text(MOCK_COM)
    return {
        "root": root,
        "runtime": runtime,
        "desktop": desktop,
        "appdata": appdata,
        "start_menu": start_menu,
        "helper": helper,
        "driver": driver,
        "source": source,
    }


def run(profile, *args, fault=""):
    import os

    env = os.environ.copy()
    env.update(SHORTCUT_HELPER=str(profile["helper"]), SHORTCUT_FAULT=fault)
    return subprocess.run(
        [
            PWSH,
            "-NoProfile",
            "-NonInteractive",
            "-File",
            str(profile["driver"]),
            *map(str, args),
        ],
        capture_output=True,
        text=True,
        timeout=90,
        env=env,
    )


def link_bytes(
    profile, *, managed=True, target=None, arguments=None, working_directory=None
):
    return json.dumps(
        {
            "TargetPath": target
            or ("powershell.exe" if managed else "owner-editor.exe"),
            "Arguments": arguments
            or (
                "-ExecutionPolicy Bypass -NoProfile -WindowStyle Hidden "
                f'-File "{profile["runtime"] / "server.ps1"}"'
            ),
            "WorkingDirectory": working_directory or str(profile["runtime"]),
            "Description": "AnisGuard Workspace Shield",
            "owner_extra": "preserve these exact original bytes",
        },
        indent=1,
    ).encode()


def seed(profile, *, legacy=True):
    profile["start_menu"].mkdir(exist_ok=True)
    for folder in (profile["desktop"], profile["start_menu"]):
        for name in NAMES if legacy else NAMES[:1]:
            (folder / f"{name}.lnk").write_bytes(link_bytes(profile))
    return snapshot(profile)


def snapshot(profile):
    return {
        str(path.relative_to(profile["root"])): path.read_bytes()
        for folder in (profile["desktop"], profile["start_menu"])
        if folder.exists()
        for path in folder.rglob("*")
        if path.is_file()
    }


def receipts(profile):
    return sorted(
        (profile["appdata"] / "AnisGuard/shortcut-recovery").glob("*/receipt.json")
    )


def success_receipt(profile, result):
    assert result.returncode == 0, result.stdout + result.stderr
    line = next(
        line for line in result.stdout.splitlines() if line.startswith("RESULT_JSON:")
    )
    value = json.loads(line.removeprefix("RESULT_JSON:"))
    assert value["status"] == "applied"
    path = Path(value["receipt_path"])
    assert path in receipts(profile)
    return path, json.loads(path.read_text())


def inject_write_fault(profile, *, interrupt=False, drift=False):
    boundary = (
        "    if ($null -ne $ExpectedHash) { "
        "[IO.File]::Replace($Source, $Target, [NullString]::Value) }"
    )
    injected = """    if ($Source -like '*.anisguard-stage-*') {
        $global:writeCount++
        if ($global:writeCount -eq 2) { throw 'injected second atomic write failure' }
    }
"""
    source = profile["source"].replace(boundary, injected + boundary)
    if interrupt or drift:
        after = "    else { [IO.File]::Move($Source, $Target) }"
        code = (
            "    if ($Source -like '*.anisguard-stage-*' "
            "-and $global:writeCount -eq 1) { "
        )
        code += (
            "[Environment]::Exit(77)"
            if interrupt
            else "[IO.File]::WriteAllText($Target, 'owner drift after apply')"
        )
        source = source.replace(after, after + "\n" + code + " }")
    assert source != profile["source"]
    profile["helper"].write_text(source)


def test_first_install_and_receipt_bound_reverse(profile):
    path, receipt = success_receipt(profile, run(profile))
    assert len(snapshot(profile)) == 2
    assert [e["action"] for e in receipt["entries"]] == [
        "replace",
        "preserve",
        "preserve",
    ] * 2
    for entry in receipt["entries"]:
        if entry["action"] == "replace":
            assert (
                hashlib.sha256(Path(entry["path"]).read_bytes()).hexdigest()
                == entry["post_sha256"]
            )
    result = run(profile, "-RecoverReceipt", path)
    assert result.returncode == 0, result.stdout + result.stderr
    assert snapshot(profile) == {}
    assert profile["start_menu"].is_dir()
    assert json.loads(path.read_text())["status"] == "reversed"
    assert len(list(path.parent.glob("displaced-*.lnk"))) == 2
    assert run(profile, "-RecoverReceipt", path).returncode == 0


@pytest.mark.parametrize("fault", ["com", "save-1", "save-2"])
@pytest.mark.parametrize("existing", [False, True])
def test_com_and_each_save_failure_preserve_all_original_links(
    profile, fault, existing
):
    before = seed(profile) if existing else {}
    result = run(profile, fault=fault)
    assert result.returncode == 1
    assert "injected" in result.stdout
    assert snapshot(profile) == before
    if fault != "com":
        assert json.loads(receipts(profile)[0].read_text())["status"] == "failed"


@pytest.mark.parametrize("index", range(6))
def test_unknown_named_collision_refuses_before_any_link_change(profile, index):
    before = seed(profile)
    folder = profile["desktop"] if index < 3 else profile["start_menu"]
    (folder / f"{NAMES[index % 3]}.lnk").write_bytes(link_bytes(profile, managed=False))
    before = snapshot(profile)
    result = run(profile)
    assert result.returncode == 1
    assert "shortcut_unknown_collision" in result.stdout
    assert snapshot(profile) == before
    assert not receipts(profile)


@pytest.mark.parametrize(
    "field,value",
    [
        ("target", "evil/powershell.exe"),
        ("arguments", '-File "other/server.ps1"'),
        ("working_directory", "other/runtime"),
    ],
)
def test_description_and_name_do_not_override_runtime_scope(profile, field, value):
    path = profile["desktop"] / "AnisGuard.lnk"
    path.write_bytes(link_bytes(profile, **{field: value}))
    before = snapshot(profile)
    result = run(profile)
    assert "shortcut_unknown_collision" in result.stdout
    assert snapshot(profile) == before


def test_successful_upgrade_keeps_one_primary_and_exact_recoverable_preimages(profile):
    before = seed(profile)
    path, receipt = success_receipt(profile, run(profile))
    assert len(snapshot(profile)) == 2
    for i, entry in enumerate(receipt["entries"]):
        backup = path.parent / f"before-{i}.lnk"
        assert (
            backup.read_bytes()
            == before[str(Path(entry["path"]).relative_to(profile["root"]))]
        )
        assert hashlib.sha256(backup.read_bytes()).hexdigest() == entry["before_sha256"]
    assert run(profile, "-RecoverReceipt", path).returncode == 0
    assert snapshot(profile) == before


def test_remove_preserves_unknown_named_links_and_mixed_start_menu_then_reverses(
    profile,
):
    seed(profile, legacy=False)
    (profile["desktop"] / f"{NAMES[1]}.lnk").write_bytes(
        link_bytes(profile, managed=False)
    )
    (profile["start_menu"] / "owner-notes.txt").write_bytes(b"keep\x00owner")
    nested = profile["start_menu"] / "Owner folder"
    nested.mkdir()
    (nested / "AnisGuard.lnk").write_bytes(b"nested owner link is outside exact scope")
    before = snapshot(profile)
    path, _ = success_receipt(profile, run(profile, "-Remove"))
    after = snapshot(profile)
    assert len(after) == len(before) - 2
    assert all(value == before[key] for key, value in after.items())
    assert nested.is_dir()
    assert run(profile, "-RecoverReceipt", path).returncode == 0
    assert snapshot(profile) == before


@pytest.mark.parametrize("existing", [False, True])
def test_second_atomic_write_failure_restores_exact_layout(profile, existing):
    before = seed(profile) if existing else {}
    inject_write_fault(profile)
    result = run(profile)
    assert result.returncode == 1
    assert "injected second atomic write failure" in result.stdout
    assert snapshot(profile) == before
    receipt = json.loads(receipts(profile)[0].read_text())
    assert receipt["status"] == "reversed"
    assert receipt["recovery_errors"] == []


def test_legacy_cleanup_failure_restores_primary_and_already_detached_links(profile):
    before = seed(profile)
    boundary = (
        "                if ((Get-ShortcutState $entry.path) "
        '-cne $entry.before_sha256) { throw "shortcut_drift: $($entry.path)" }\n'
        "                [IO.File]::Delete($entry.path)"
    )
    injected = (
        "                $global:detachCount++\n"
        "                if ($global:detachCount -eq 2) { "
        "throw 'injected legacy cleanup failure' }\n"
    )
    assert profile["source"].count(boundary) == 1
    profile["helper"].write_text(
        profile["source"].replace(boundary, injected + boundary)
    )
    result = run(profile)
    assert result.returncode == 1
    assert "injected legacy cleanup failure" in result.stdout
    assert snapshot(profile) == before
    assert json.loads(receipts(profile)[0].read_text())["status"] == "reversed"


def test_automatic_rollback_preserves_drift_and_retains_original_bytes(profile):
    before = seed(profile)
    inject_write_fault(profile, drift=True)
    result = run(profile)
    assert result.returncode == 1
    assert "shortcut_recovery_requires_inspection" in result.stdout
    drifted = profile["desktop"] / "AnisGuard.lnk"
    assert drifted.read_bytes() == b"owner drift after apply"
    after = snapshot(profile)
    key = str(drifted.relative_to(profile["root"]))
    assert {k: v for k, v in after.items() if k != key} == {
        k: v for k, v in before.items() if k != key
    }
    path = receipts(profile)[0]
    assert (path.parent / "before-0.lnk").read_bytes() == before[key]
    assert json.loads(path.read_text())["status"] == "recovery_requires_inspection"


def test_interruption_before_receipt_progress_update_recovers_from_pending_hashes(
    profile,
):
    before = seed(profile)
    inject_write_fault(profile, interrupt=True)
    result = run(profile)
    assert result.returncode == 77
    path = receipts(profile)[0]
    assert json.loads(path.read_text())["status"] == "pending"
    profile["helper"].write_text(profile["source"])
    result = run(profile, "-RecoverReceipt", path)
    assert result.returncode == 0, result.stdout + result.stderr
    assert snapshot(profile) == before


@pytest.mark.parametrize("existing", [False, True])
def test_interruption_immediately_after_live_stage_copy_is_receipt_bound(
    profile, existing
):
    before = seed(profile) if existing else {}
    boundary = "        [IO.File]::Copy($prepared, $temp, $false)"
    assert profile["source"].count(boundary) == 1
    profile["helper"].write_text(
        profile["source"].replace(
            boundary, boundary + "\n        [Environment]::Exit(77)"
        )
    )
    assert run(profile).returncode == 77
    path = receipts(profile)[0]
    receipt = json.loads(path.read_text())
    assert receipt["status"] == "pending"
    assert len(receipt["local_stages"]) == 1
    stage = receipt["local_stages"][0]
    assert (
        hashlib.sha256(Path(stage["path"]).read_bytes()).hexdigest() == stage["sha256"]
    )
    profile["helper"].write_text(profile["source"])
    result = run(profile, "-RecoverReceipt", path)
    assert result.returncode == 0, result.stdout + result.stderr
    assert snapshot(profile) == before


def test_explicit_recovery_preflights_all_drift_before_any_reverse(profile):
    seed(profile)
    path, _ = success_receipt(profile, run(profile))
    (profile["desktop"] / "AnisGuard.lnk").write_bytes(b"owner changed shortcut")
    before = snapshot(profile)
    result = run(profile, "-RecoverReceipt", path)
    assert result.returncode == 1
    assert "shortcut_recovery_drift" in result.stdout
    assert snapshot(profile) == before
    assert json.loads(path.read_text())["status"] == "applied"


def test_interruption_immediately_after_restore_copy_is_receipt_bound(profile):
    before = seed(profile)
    path, _ = success_receipt(profile, run(profile))
    boundary = "                    [IO.File]::Copy($backup, $temp, $false)"
    assert profile["source"].count(boundary) == 1
    profile["helper"].write_text(
        profile["source"].replace(
            boundary, boundary + "\n                    [Environment]::Exit(77)"
        )
    )
    assert run(profile, "-RecoverReceipt", path).returncode == 77
    profile["helper"].write_text(profile["source"])
    result = run(profile, "-RecoverReceipt", path)
    assert result.returncode == 0, result.stdout + result.stderr
    assert snapshot(profile) == before


@pytest.mark.parametrize(
    "tamper",
    [
        "target",
        "backup",
        "scope",
        "outside_location",
        "missing_hash",
        "missing_stages",
        "absent_original",
        "staged_hash",
    ],
)
def test_tampered_or_out_of_scope_receipts_fail_closed(profile, tamper):
    seed(profile)
    path, receipt = success_receipt(profile, run(profile))
    if tamper == "target":
        receipt["entries"][0]["path"] = str(profile["root"] / "owner.txt")
        path.write_text(json.dumps(receipt))
    elif tamper == "backup":
        (path.parent / "before-0.lnk").write_bytes(b"tampered backup")
    elif tamper == "scope":
        receipt["runtime"] = str(profile["root"] / "foreign")
        path.write_text(json.dumps(receipt))
    elif tamper == "missing_hash":
        del receipt["entries"][0]["before_sha256"]
        path.write_text(json.dumps(receipt))
    elif tamper == "missing_stages":
        del receipt["local_stages"]
        path.write_text(json.dumps(receipt))
    elif tamper == "absent_original":
        receipt["entries"][0]["before_sha256"] = None
        path.write_text(json.dumps(receipt))
    elif tamper == "staged_hash":
        (path.parent / "staged-0.lnk").write_bytes(b"tampered staged snapshot")
    else:
        outside = profile["root"] / "receipt.json"
        outside.write_bytes(path.read_bytes())
        path = outside
    before = snapshot(profile)
    result = run(profile, "-RecoverReceipt", path)
    assert result.returncode == 1
    assert "shortcut_" in result.stdout
    assert snapshot(profile) == before


@pytest.mark.parametrize("kind", ["directory", "symlink"])
def test_unsafe_named_target_refuses_without_following_it(profile, kind):
    owner = profile["root"] / "owner-data.txt"
    owner.write_bytes(b"owner target")
    target = profile["desktop"] / "AnisGuard.lnk"
    if kind == "directory":
        target.mkdir()
    else:
        target.symlink_to(owner)
    result = run(profile)
    assert result.returncode == 1
    assert "shortcut_unsafe_target" in result.stdout
    assert owner.read_bytes() == b"owner target"
    assert target.is_dir() if kind == "directory" else target.is_symlink()
