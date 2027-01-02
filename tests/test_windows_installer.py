"""Installer preservation in disposable PowerShell fixtures; native Windows separate."""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
PWSH = shutil.which("pwsh")
pytestmark = pytest.mark.skipif(not PWSH, reason="PowerShell unavailable")
FIXED_STAMP = "20261006-120000"


def snapshot(root: Path) -> dict[str, bytes]:
    return {
        str(path.relative_to(root)): path.read_bytes()
        for path in root.rglob("*")
        if path.is_file()
    }


class InstallerFixture:
    def __init__(self, base: Path, *, literal_paths: bool = False, real_helper=False):
        self.base = base
        self.stage = base / ("release [stage]" if literal_paths else "release")
        self.profile = base / ("owner [profile]" if literal_paths else "profile")
        self.install = self.profile / "AnisGuard"
        self.backups = self.profile / ".anisguard" / "upgrade-backups"
        self.stage.mkdir(parents=True)
        self.profile.mkdir()
        shutil.copy2(ROOT / "scripts" / "windows" / "Setup-AnisGuard.ps1", self.stage)
        # Installation IO is real, while OS detection, COM and app activation
        # are replaced with inert fixture implementations below.
        (self.stage / "Create-Desktop-Shortcuts.ps1").write_text(
            r"""param([string]$RecoverReceipt)
if ($RecoverReceipt) {
    $global:helperReverseAttempted = $true
    if ($fixture.fail_reverse) { throw 'injected shortcut reverse failure' }
    $receipt = Get-Content -LiteralPath $RecoverReceipt -Raw | ConvertFrom-Json
    $receipt.status = 'reversed'
    $receipt | ConvertTo-Json -Depth 8 | Set-Content -LiteralPath $RecoverReceipt
    [pscustomobject]@{receipt_path=$RecoverReceipt;status='reversed'}
    return
}
if ($fixture.fail_helper) { throw 'injected shortcut helper failure' }
$receiptDir = Join-Path $env:USERPROFILE 'fixture-shortcuts'
[IO.Directory]::CreateDirectory($receiptDir) | Out-Null
$receiptPath = Join-Path $receiptDir 'receipt.json'
$desktop = Join-Path $env:USERPROFILE 'fixture-desktop'
$startMenu = Join-Path $env:USERPROFILE 'fixture-startmenu'
$entries = @()
foreach ($folder in @($desktop, $startMenu)) {
    $names = @('AnisGuard', 'AnisGuard - Remove Shield',
        'AnisGuard - Visual Work Tree')
    foreach ($name in $names) {
        $entries += @{path=(Join-Path $folder "$name.lnk"); action='preserve';
            before_sha256=$null; post_sha256=$null}
    }
}
$receipt = @{schema_version=1; runtime=$PSScriptRoot; desktop=$desktop;
    start_menu=$startMenu; operation='install'; status='applied'; entries=$entries}
$receipt | ConvertTo-Json -Depth 8 | Set-Content -LiteralPath $receiptPath
if ($fixture.post_helper_drift) {
    $extra = Join-Path $PSScriptRoot 'after-helper-user-bytes.txt'
    [IO.File]::WriteAllText($extra, 'retained failed app bytes')
}
if ($fixture.fake_failure_metadata) {
    $error = [IO.IOException]::new('injected untrusted failure metadata')
    $error.Data['anisguard_shortcut_failure_schema'] = 1
    $error.Data['anisguard_shortcut_receipt_path'] = $receiptPath
    $error.Data['anisguard_shortcut_receipt_sha256'] = 'c' * 64
    $error.Data['anisguard_shortcut_status'] = $fixture.fake_failure_metadata
    $error.Data['anisguard_shortcut_runtime'] = $PSScriptRoot
    $error.Data['anisguard_shortcut_failure_stage'] = 'apply'
    throw $error
}
if ($fixture.fake_helper) { [pscustomobject]@{status='applied'}; return }
[pscustomobject]@{receipt_path=$receiptPath;status='applied'}
"""
        )
        self.real_helper = real_helper
        self.desktop = self.profile / "Desktop [fixture]"
        self.appdata = self.profile / "AppData [fixture]"
        self.start_menu = (
            self.appdata / "Microsoft/Windows/Start Menu/Programs/AnisGuard"
        )
        if real_helper:
            self.desktop.mkdir()
            self.appdata.mkdir()
            helper = (
                ROOT / "scripts" / "windows" / "Create-Desktop-Shortcuts.ps1"
            ).read_text()

            def literal(path):
                return "'" + str(path).replace("'", "''") + "'"

            helper = helper.replace(
                "$desktop = [Environment]::GetFolderPath('Desktop')",
                "$desktop = " + literal(self.desktop),
            ).replace(
                "$applicationData = [Environment]::GetFolderPath('ApplicationData')",
                "$applicationData = " + literal(self.appdata),
            )
            (self.stage / "Create-Desktop-Shortcuts.ps1").write_text(helper)
            setup = (self.stage / "Setup-AnisGuard.ps1").read_text()
            setup = setup.replace(
                "$shortcutApplicationData = "
                "[Environment]::GetFolderPath('ApplicationData')",
                "$shortcutApplicationData = " + literal(self.appdata),
            ).replace(
                "$shortcutDesktop = [Environment]::GetFolderPath('Desktop')",
                "$shortcutDesktop = " + literal(self.desktop),
            )
            (self.stage / "Setup-AnisGuard.ps1").write_text(setup)
        (self.stage / "server.ps1").write_bytes(b"# inert fixture; never execute\n")
        (self.stage / "new [data].bin").write_bytes(b"new app\x00\xff")
        folder = self.stage / "module [one]"
        folder.mkdir()
        (folder / "payload [two].txt").write_bytes(b"new module\r\n")
        self.write_release_manifest()

    def write_release_manifest(self):
        files = []
        for path in sorted(self.stage.rglob("*")):
            if not path.is_file() or path.name == "RELEASE_MANIFEST.json":
                continue
            relative = path.relative_to(self.stage).as_posix()
            digest = hashlib.sha256(path.read_bytes()).hexdigest()
            files.append(
                {
                    "path": relative,
                    "source_sha256": digest,
                    "packaged_sha256": digest,
                    "derived": False,
                }
            )
        manifest = {
            "schema_version": 1,
            "platform": "windows",
            "profile": "personal",
            "build_provenance": {"fixture": True},
            "scope": "runtime_allowlist_only",
            "files": files,
        }
        (self.stage / "RELEASE_MANIFEST.json").write_text(
            json.dumps(manifest, indent=2) + "\n", encoding="utf-8"
        )

    def old_install(self):
        self.install.mkdir()
        (self.install / "owner [notes].txt").write_bytes(b"owner data\x00\xfe\r\n")
        (self.install / ".agents").mkdir()
        (self.install / ".agents" / "episodic_memory.md").write_bytes(
            b"mixed owner continuity\r\n"
        )
        return snapshot(self.install)

    def receipts(self):
        return [
            json.loads(path.read_text()) for path in self.backups.glob("Install-*.json")
        ]

    def run(
        self,
        *,
        fail_copy=False,
        forced_backup=None,
        hide_collision=False,
        fail_helper=False,
        post_helper_drift=False,
        fail_reverse=False,
        interrupt_copy=False,
        source_drift=False,
        backup_drift=False,
        no_launch=False,
        fake_helper=False,
        competing_install=False,
        real_helper_fault="",
        real_helper_post_drift=False,
        receipt_drift=False,
        receipt_postwrite_drift=False,
        real_helper_recovery_drift=False,
        real_helper_cleanup_drift=False,
        fake_failure_metadata="",
    ):
        if real_helper_recovery_drift:
            from tests.test_windows_shortcuts import inject_write_fault

            helper = self.stage / "Create-Desktop-Shortcuts.ps1"
            inject_write_fault(
                {"helper": helper, "source": helper.read_text()}, drift=True
            )
        if real_helper_cleanup_drift:
            helper = self.stage / "Create-Desktop-Shortcuts.ps1"
            content = helper.read_text()
            marker = "    $receipt.status = 'applied'\n"
            assert content.count(marker) == 1
            content = content.replace(
                marker,
                marker + "    [IO.File]::WriteAllText($localStages[0].path, "
                "'owner staging bytes')\n",
            )
            helper.write_text(content)
        if real_helper_recovery_drift or real_helper_cleanup_drift:
            self.write_release_manifest()
        request = self.base / "fixture-request.json"
        request.write_text(
            json.dumps(
                {
                    "setup": str(self.stage / "Setup-AnisGuard.ps1"),
                    "backup_root": str(self.backups),
                    "forced_backup": str(forced_backup) if forced_backup else None,
                    "hide_collision": hide_collision,
                    "fail_copy": fail_copy,
                    "fail_helper": fail_helper,
                    "post_helper_drift": post_helper_drift,
                    "fail_reverse": fail_reverse,
                    "interrupt_copy": interrupt_copy,
                    "source_drift": source_drift,
                    "backup_drift": backup_drift,
                    "no_launch": no_launch,
                    "fake_helper": fake_helper,
                    "competing_install": competing_install,
                    "install": str(self.install),
                    "real_helper_post_drift": real_helper_post_drift,
                    "receipt_drift": receipt_drift,
                    "receipt_postwrite_drift": receipt_postwrite_drift,
                    "fake_failure_metadata": fake_failure_metadata,
                }
            )
        )
        driver = self.base / "fixture-driver.ps1"
        driver_source = r"""param([string]$Request)
$ErrorActionPreference = 'Stop'
$fixture = Get-Content -LiteralPath $Request -Raw | ConvertFrom-Json
function Get-CimInstance { [pscustomobject]@{Caption='isolated fixture'} }
function py { 'Python fixture' }
function Unblock-File {
    param([Parameter(ValueFromPipeline=$true)]$InputObject)
    process {}
}
function Start-Process { $global:launchAttempted = $true }
function Start-Sleep {}
function Get-Date { param([string]$Format); '20261006-120000' }
function Join-Path {
    [CmdletBinding()]
    param([Parameter(Position=0)][string]$Path,
          [Parameter(Position=1)][string]$ChildPath)
    if ($fixture.forced_backup -and $Path -eq $fixture.backup_root -and
        $ChildPath -like 'AnisGuard-20261006-120000*') {
        return $fixture.forced_backup
    }
    Microsoft.PowerShell.Management\Join-Path @PSBoundParameters
}
function Test-Path {
    [CmdletBinding()]
    param([Parameter(Position=0)][string]$Path, [string]$LiteralPath, [string]$PathType)
    $selected = if ($PSBoundParameters.ContainsKey('LiteralPath')) {
        $LiteralPath
    } else { $Path }
    if ($fixture.hide_collision -and $selected -eq $fixture.forced_backup) {
        return $false
    }
    Microsoft.PowerShell.Management\Test-Path @PSBoundParameters
}
function Get-FileHash {
    [CmdletBinding()]
    param([string]$LiteralPath, [string]$Algorithm)
    if ($fixture.receipt_postwrite_drift -and
        (Split-Path -Leaf $LiteralPath) -like 'Install-AnisGuard-*.json' -and
        -not $global:receiptChanged) {
        [IO.File]::WriteAllText($LiteralPath, 'owner changed receipt')
        $global:receiptChanged = $true
    }
    Microsoft.PowerShell.Utility\Get-FileHash @PSBoundParameters
}
function Copy-Item {
    [CmdletBinding()]
    param([Parameter(Position=0)][string]$Path, [string]$LiteralPath,
          [string]$Destination, [switch]$Recurse, [switch]$Force)
    if ($fixture.interrupt_copy) { [Environment]::Exit(37) }
    if ($fixture.source_drift -and -not $global:sourceChanged) {
        $changed = Join-Path (Split-Path -Parent $fixture.setup) 'source-drift.txt'
        [IO.File]::WriteAllText($changed, 'changed release')
        $global:sourceChanged = $true
    }
    if ($fixture.backup_drift -and -not $global:backupChanged) {
        $previous = Get-ChildItem -LiteralPath $fixture.backup_root -Directory |
            Where-Object Name -like 'AnisGuard-*' | Select-Object -First 1
        $changed = Join-Path $previous.FullName 'owner-added.txt'
        [IO.File]::WriteAllText($changed, 'new backup bytes')
        $global:backupChanged = $true
    }
    if ($fixture.competing_install -and -not $global:competingCreated) {
        [IO.Directory]::CreateDirectory($fixture.install) | Out-Null
        $changed = Join-Path $fixture.install 'foreign-app.txt'
        [IO.File]::WriteAllText($changed, 'competing owner bytes')
        $global:competingCreated = $true
    }
    if ($fixture.receipt_drift -and -not $global:receiptChanged) {
        $receipt = Get-ChildItem -LiteralPath $fixture.backup_root |
            Where-Object Name -like 'Install-AnisGuard-*.json' | Select-Object -First 1
        [IO.File]::WriteAllText($receipt.FullName, 'owner changed receipt')
        $global:receiptChanged = $true
    }
    if ($fixture.fail_copy) { throw 'injected copy failure' }
    Microsoft.PowerShell.Management\Copy-Item @PSBoundParameters
}
$global:launchAttempted = $false
$global:helperReverseAttempted = $false
$errorText = $null
try {
    if ($fixture.no_launch) { & $fixture.setup -NoLaunch } else { & $fixture.setup }
} catch { $errorText = $_.Exception.Message }
$result = @{ error=$errorText; launch_attempted=$global:launchAttempted;
    helper_reverse_attempted=$global:helperReverseAttempted }
Write-Output ('FIXTURE_RESULT=' + ($result | ConvertTo-Json -Compress))
"""

        if self.real_helper:
            from tests.test_windows_shortcuts import MOCK_COM

            definitions = MOCK_COM.split("try {\n    $result =", 1)[0]
            definitions = definitions.replace(
                "$global:saveCount++",
                "$global:saveCount++; if ($fixture.real_helper_post_drift "
                "-and $global:saveCount -eq 2) { "
                "$extra = Join-Path $fixture.install 'real-helper-added.txt'; "
                "[IO.File]::WriteAllText($extra,'retained real helper failure') }",
            )
            driver_source = driver_source.replace(
                "function Get-CimInstance",
                definitions + "\nfunction Get-CimInstance",
                1,
            )
        driver.write_text(driver_source, encoding="utf-8")
        completed = subprocess.run(
            [PWSH, "-NoProfile", "-NonInteractive", "-File", str(driver), str(request)],
            env=dict(
                os.environ,
                USERPROFILE=str(self.profile),
                SHORTCUT_FAULT=real_helper_fault,
            ),
            capture_output=True,
            text=True,
            timeout=90,
        )
        if interrupt_copy:
            assert completed.returncode == 37, completed.stderr
            return {"interrupted": True}
        assert completed.returncode == 0, completed.stderr
        encoded = completed.stdout.rsplit("FIXTURE_RESULT=", 1)[-1].strip()
        return json.loads(encoded)


def test_existing_timestamp_backup_preserves_current_layout_on_copy_failure(tmp_path):
    fixture = InstallerFixture(tmp_path)
    before = fixture.old_install()
    prior = fixture.backups / f"AnisGuard-{FIXED_STAMP}"
    prior.mkdir(parents=True)
    (prior / "older-app.bin").write_bytes(b"older preserved app")
    prior_before = snapshot(prior)

    result = fixture.run(fail_copy=True)

    assert result["error"] == "injected copy failure"
    assert not result["launch_attempted"]
    assert snapshot(fixture.install) == before
    assert snapshot(prior) == prior_before
    assert [p for p in fixture.backups.glob("AnisGuard-*")] == [prior]


@pytest.mark.parametrize("hide_collision", [False, True])
def test_selected_existing_backup_refuses_without_mutating_either_app(
    tmp_path, hide_collision
):
    fixture = InstallerFixture(tmp_path)
    before = fixture.old_install()
    prior = fixture.backups / "existing-backup"
    prior.mkdir(parents=True)
    (prior / "older-app.bin").write_bytes(b"older preserved app")
    prior_before = snapshot(prior)

    result = fixture.run(forced_backup=prior, hide_collision=hide_collision)

    assert result["error"]
    assert not result["launch_attempted"]
    assert snapshot(fixture.install) == before
    assert snapshot(prior) == prior_before
    assert [p for p in fixture.backups.iterdir() if p.is_dir()] == [prior]


@pytest.mark.parametrize("existing_install", [False, True])
def test_successful_install_uses_literal_source_profile_and_payload_paths(
    tmp_path, existing_install
):
    fixture = InstallerFixture(tmp_path, literal_paths=True)
    before = fixture.old_install() if existing_install else None

    result = fixture.run()

    assert result["error"] is None
    assert result["launch_attempted"]
    expected = snapshot(fixture.stage)
    expected.pop("Setup-AnisGuard.ps1")
    assert snapshot(fixture.install) == expected
    assert fixture.receipts()[0]["phase"] == "complete"
    if existing_install:
        backups = list(fixture.backups.glob("AnisGuard-*"))
        assert len(backups) == 1
        assert snapshot(backups[0]) == before
    else:
        assert not list(fixture.backups.glob("AnisGuard-*"))


def test_copy_failure_restores_literal_profile_and_mixed_user_files(tmp_path):
    fixture = InstallerFixture(tmp_path, literal_paths=True)
    before = fixture.old_install()

    result = fixture.run(fail_copy=True)

    assert result["error"] == "injected copy failure"
    assert not result["launch_attempted"]
    assert snapshot(fixture.install) == before
    assert not list(fixture.backups.glob("AnisGuard-*"))
    assert len(list(fixture.backups.glob("Failed-AnisGuard-*"))) == 1
    assert fixture.receipts()[0]["phase"] == "restored"


@pytest.mark.parametrize("existing_install", [False, True])
def test_helper_failure_restores_prior_app_and_retains_failed_candidate(
    tmp_path, existing_install
):
    fixture = InstallerFixture(tmp_path)
    before = fixture.old_install() if existing_install else None
    expected_failed = snapshot(fixture.stage)
    expected_failed.pop("Setup-AnisGuard.ps1")

    result = fixture.run(fail_helper=True)

    assert result["error"] == "injected shortcut helper failure"
    assert not result["launch_attempted"]
    assert snapshot(fixture.install) == (before or {})
    assert fixture.install.exists() is existing_install
    failed = list(fixture.backups.glob("Failed-AnisGuard-*"))
    assert len(failed) == 1
    assert snapshot(failed[0]) == expected_failed
    receipt = fixture.receipts()[0]
    assert receipt["phase"] == "restored"
    assert receipt["failed_app"] == str(failed[0])
    assert receipt["failed_inventory"]


def test_post_helper_verification_failure_reverses_links_before_restoring_app(tmp_path):
    fixture = InstallerFixture(tmp_path)
    before = fixture.old_install()

    result = fixture.run(post_helper_drift=True)

    assert "Inventory drift: app after shortcuts" in result["error"]
    assert result["helper_reverse_attempted"]
    assert not result["launch_attempted"]
    assert snapshot(fixture.install) == before
    failed = list(fixture.backups.glob("Failed-AnisGuard-*"))[0]
    assert (
        failed / "after-helper-user-bytes.txt"
    ).read_bytes() == b"retained failed app bytes"
    assert fixture.receipts()[0]["phase"] == "restored"
    shortcut = json.loads(
        (fixture.profile / "fixture-shortcuts/receipt.json").read_text()
    )
    assert shortcut["status"] == "reversed"


def test_shortcut_reverse_failure_keeps_both_apps_and_receipt_for_inspection(tmp_path):
    fixture = InstallerFixture(tmp_path)
    before = fixture.old_install()

    result = fixture.run(post_helper_drift=True, fail_reverse=True)

    assert "injected shortcut reverse failure" in result["error"]
    assert "Inventory drift: app after shortcuts" in result["error"]
    assert result["helper_reverse_attempted"]
    assert fixture.install.exists()
    assert (fixture.install / "after-helper-user-bytes.txt").exists()
    previous = list(fixture.backups.glob("AnisGuard-*"))[0]
    assert snapshot(previous) == before
    assert fixture.receipts()[0]["phase"] == "recovery_requires_inspection"


def test_interrupted_copy_has_pending_plan_and_blocks_unreviewed_retry(tmp_path):
    fixture = InstallerFixture(tmp_path)
    before = fixture.old_install()

    assert fixture.run(interrupt_copy=True)["interrupted"]
    receipt = fixture.receipts()[0]
    assert receipt["phase"] == "copying"
    assert snapshot(Path(receipt["previous_app"])) == before
    assert receipt["source_inventory"]
    assert receipt["previous_inventory"]
    assert receipt["expected_installed"]
    assert not Path(receipt["failed_app"]).exists()
    current = snapshot(fixture.install)

    retry = fixture.run()

    assert "Pending install requires inspection" in retry["error"]
    assert not retry["launch_attempted"]
    assert snapshot(fixture.install) == current
    assert snapshot(Path(receipt["previous_app"])) == before


def test_source_drift_refuses_completion_and_preserves_old_app(tmp_path):
    fixture = InstallerFixture(tmp_path)
    before = fixture.old_install()

    result = fixture.run(source_drift=True)

    assert "Inventory drift: release after copy" in result["error"]
    assert not result["launch_attempted"]
    assert snapshot(fixture.install) == before
    assert fixture.receipts()[0]["phase"] == "restored"


def test_backup_drift_refuses_restore_without_overwriting_new_owner_bytes(tmp_path):
    fixture = InstallerFixture(tmp_path)
    before = fixture.old_install()

    result = fixture.run(fail_copy=True, backup_drift=True)

    assert "Inventory drift: previous app before recovery" in result["error"]
    assert "injected copy failure" in result["error"]
    assert not fixture.install.exists()
    previous = list(fixture.backups.glob("AnisGuard-*"))[0]
    assert snapshot(previous) == {**before, "owner-added.txt": b"new backup bytes"}
    assert len(list(fixture.backups.glob("Failed-AnisGuard-*"))) == 1
    assert fixture.receipts()[0]["phase"] == "recovery_requires_inspection"


def test_no_launch_verifies_install_and_receipts_without_activation(tmp_path):
    fixture = InstallerFixture(tmp_path)

    result = fixture.run(no_launch=True)

    assert result["error"] is None
    assert not result["launch_attempted"]
    receipt = fixture.receipts()[0]
    assert receipt["phase"] == "complete"
    assert receipt["no_launch"] is True
    assert receipt["shortcut_receipt_path"]
    assert len(receipt["shortcut_receipt_sha256"]) == 64


def test_helper_fake_success_cannot_complete_install(tmp_path):
    fixture = InstallerFixture(tmp_path)
    fixture.old_install()

    result = fixture.run(fake_helper=True)

    assert "Shortcut helper did not return one applied receipt" in result["error"]
    assert not result["launch_attempted"]
    assert fixture.receipts()[0]["phase"] != "complete"


def test_source_symlink_is_refused_before_old_app_mutation(tmp_path):
    fixture = InstallerFixture(tmp_path)
    before = fixture.old_install()
    external = tmp_path / "external.txt"
    external.write_bytes(b"protected external")
    (fixture.stage / "external-link.txt").symlink_to(external)

    result = fixture.run()

    assert "Reparse point requires reviewed preservation" in result["error"]
    assert not result["launch_attempted"]
    assert snapshot(fixture.install) == before
    assert external.read_bytes() == b"protected external"
    assert not fixture.backups.exists()


@pytest.mark.parametrize(
    "producer_state,expected_error",
    [
        ("private_with_matching_manifest", "Private producer path requires review"),
        ("unlisted_file", "Producer file inventory does not match"),
        ("unlisted_empty_directory", "Producer directory inventory does not match"),
        ("changed_file_hash", "Producer file hash differs from release manifest"),
        ("missing_manifest", "A reviewed Windows RELEASE_MANIFEST.json is required"),
        ("invalid_manifest", "Release manifest is invalid JSON"),
    ],
)
def test_unreviewed_or_private_producer_state_is_refused_before_install_mutation(
    tmp_path, producer_state, expected_error
):
    fixture = InstallerFixture(tmp_path)
    before_install = fixture.old_install()
    if producer_state == "private_with_matching_manifest":
        private = fixture.stage / ".codex"
        private.mkdir()
        (private / "owner.toml").write_text("private checkout state")
        fixture.write_release_manifest()
    elif producer_state == "unlisted_file":
        (fixture.stage / "debug.log").write_text("unexpected producer file")
    elif producer_state == "unlisted_empty_directory":
        (fixture.stage / "unexpected-empty").mkdir()
    elif producer_state == "changed_file_hash":
        (fixture.stage / "new [data].bin").write_bytes(b"changed after manifest")
    elif producer_state == "missing_manifest":
        (fixture.stage / "RELEASE_MANIFEST.json").unlink()
    elif producer_state == "invalid_manifest":
        (fixture.stage / "RELEASE_MANIFEST.json").write_text("{")
    source_before = snapshot(fixture.stage)

    result = fixture.run()

    assert expected_error in result["error"]
    assert not result["launch_attempted"]
    assert snapshot(fixture.install) == before_install
    assert snapshot(fixture.stage) == source_before
    assert not fixture.backups.exists()


@pytest.mark.parametrize("existing_install", [False, True])
def test_competing_install_directory_is_never_merged_or_overwritten(
    tmp_path, existing_install
):
    fixture = InstallerFixture(tmp_path)
    before = fixture.old_install() if existing_install else None

    result = fixture.run(competing_install=True)

    assert result["error"]
    assert not result["launch_attempted"]
    assert snapshot(fixture.install) == {"foreign-app.txt": b"competing owner bytes"}
    failed = list(fixture.backups.glob("Failed-AnisGuard-*"))
    assert len(failed) == 1
    assert (failed[0] / "new [data].bin").read_bytes() == b"new app\x00\xff"
    if existing_install:
        previous = list(fixture.backups.glob("AnisGuard-*"))[0]
        assert snapshot(previous) == before
    assert fixture.receipts()[0]["phase"] == "recovery_requires_inspection"


def seed_real_shortcuts(fixture):
    fixture.start_menu.mkdir(parents=True)
    for folder in (fixture.desktop, fixture.start_menu):
        for name in (
            "AnisGuard",
            "AnisGuard - Remove Shield",
            "AnisGuard - Visual Work Tree",
        ):
            (folder / f"{name}.lnk").write_text(
                json.dumps(
                    {
                        "TargetPath": "powershell.exe",
                        "Arguments": (
                            "-ExecutionPolicy Bypass -NoProfile -WindowStyle Hidden "
                            f'-File "{fixture.install / "server.ps1"}"'
                        ),
                        "WorkingDirectory": str(fixture.install),
                        "Description": "owner bytes retained exactly",
                    }
                )
            )
    return {
        **snapshot(fixture.desktop),
        **{f"start/{k}": v for k, v in snapshot(fixture.start_menu).items()},
    }


def real_shortcut_snapshot(fixture):
    return {
        **snapshot(fixture.desktop),
        **{f"start/{k}": v for k, v in snapshot(fixture.start_menu).items()},
    }


def test_actual_helper_install_receipt_is_linked_to_completed_app_receipt(tmp_path):
    fixture = InstallerFixture(tmp_path, literal_paths=True, real_helper=True)
    fixture.old_install()
    seed_real_shortcuts(fixture)

    result = fixture.run(no_launch=True)

    assert result["error"] is None
    assert not result["launch_attempted"]
    receipt = fixture.receipts()[0]
    assert receipt["phase"] == "complete"
    shortcut = json.loads(Path(receipt["shortcut_receipt_path"]).read_text())
    assert shortcut["status"] == "applied"
    assert shortcut["runtime"] == str(fixture.install)
    assert len(shortcut["entries"]) == 6
    assert len(real_shortcut_snapshot(fixture)) == 2


def test_actual_helper_save_failure_restores_old_app_and_exact_links(tmp_path):
    fixture = InstallerFixture(tmp_path, real_helper=True)
    before = fixture.old_install()
    links_before = seed_real_shortcuts(fixture)

    result = fixture.run(real_helper_fault="save-2")

    assert "injected shortcut Save failure" in result["error"]
    assert not result["launch_attempted"]
    assert snapshot(fixture.install) == before
    assert real_shortcut_snapshot(fixture) == links_before
    receipt = fixture.receipts()[0]
    assert receipt["phase"] == "restored"
    assert receipt["app_recovery_status"] == "restored"
    assert receipt["shortcut_recovery_status"] == "failed"
    assert receipt["shortcut_receipt_path"]
    shortcut = json.loads(Path(receipt["shortcut_receipt_path"]).read_text())
    assert shortcut["status"] == "failed"
    assert len(list(fixture.backups.glob("Failed-AnisGuard-*"))) == 1


def test_actual_helper_receipt_reverse_precedes_old_app_restoration(tmp_path):
    fixture = InstallerFixture(tmp_path, real_helper=True)
    before = fixture.old_install()
    links_before = seed_real_shortcuts(fixture)

    result = fixture.run(real_helper_post_drift=True)

    assert "Inventory drift: app after shortcuts" in result["error"]
    assert not result["launch_attempted"]
    assert snapshot(fixture.install) == before
    assert real_shortcut_snapshot(fixture) == links_before
    receipt = fixture.receipts()[0]
    assert receipt["phase"] == "restored"
    shortcut = json.loads(Path(receipt["shortcut_receipt_path"]).read_text())
    assert shortcut["status"] == "reversed"
    failed = list(fixture.backups.glob("Failed-AnisGuard-*"))[0]
    assert (
        failed / "real-helper-added.txt"
    ).read_bytes() == b"retained real helper failure"


def test_release_stage_inside_existing_install_is_refused_before_mutation(tmp_path):
    fixture = InstallerFixture(tmp_path)
    fixture.old_install()
    embedded = fixture.install / "embedded-release"
    fixture.stage.rename(embedded)
    fixture.stage = embedded
    before = snapshot(fixture.install)

    result = fixture.run()

    assert "Release stage must be disjoint" in result["error"]
    assert not result["launch_attempted"]
    assert snapshot(fixture.install) == before
    assert not fixture.backups.exists()


def test_receipt_drift_refuses_overwrite_and_preserves_displaced_app(tmp_path):
    fixture = InstallerFixture(tmp_path)
    before = fixture.old_install()

    result = fixture.run(fail_copy=True, receipt_drift=True)

    assert "Install receipt drift" in result["error"]
    assert "injected copy failure" in result["error"]
    assert not result["launch_attempted"]
    receipt_path = list(fixture.backups.glob("Install-*.json"))[0]
    assert receipt_path.read_bytes() == b"owner changed receipt"
    previous = list(fixture.backups.glob("AnisGuard-*"))[0]
    assert snapshot(previous) == before
    assert len(list(fixture.backups.glob("New-AnisGuard-*"))) == 1
    assert not fixture.install.exists()


def test_receipt_postwrite_mismatch_stops_before_prior_app_rename(tmp_path):
    fixture = InstallerFixture(tmp_path)
    before = fixture.old_install()

    result = fixture.run(receipt_postwrite_drift=True)

    assert "Install receipt postwrite hash mismatch" in result["error"]
    assert not result["launch_attempted"]
    assert snapshot(fixture.install) == before
    assert not list(fixture.backups.glob("AnisGuard-*"))
    assert not list(fixture.backups.glob("New-AnisGuard-*"))
    receipt_path = list(fixture.backups.glob("Install-*.json"))[0]
    assert receipt_path.read_bytes() == b"owner changed receipt"


def test_real_helper_unresolved_drift_links_failure_and_blocks_blind_retry(tmp_path):
    fixture = InstallerFixture(tmp_path, real_helper=True)
    before = fixture.old_install()
    seed_real_shortcuts(fixture)

    result = fixture.run(real_helper_recovery_drift=True)

    assert "shortcut_post_hash_mismatch" in result["error"]
    assert not result["launch_attempted"]
    assert snapshot(fixture.install) == before
    drifted = fixture.desktop / "AnisGuard.lnk"
    assert drifted.read_bytes() == b"owner drift after apply"
    helper_paths = list(
        (fixture.appdata / "AnisGuard/shortcut-recovery").glob("*/receipt.json")
    )
    assert len(helper_paths) == 1
    helper_receipt = json.loads(helper_paths[0].read_text())
    assert helper_receipt["status"] == "recovery_requires_inspection"
    receipt = fixture.receipts()[0]
    assert receipt["shortcut_receipt_path"] == str(helper_paths[0])
    assert receipt["shortcut_recovery_status"] == "recovery_requires_inspection"
    assert receipt["app_recovery_status"] == "restored"
    assert receipt["phase"] == "recovery_requires_inspection"
    assert receipt["recovery_errors"]
    assert len(receipt["shortcut_receipt_sha256"]) == 64
    links_after_failure = real_shortcut_snapshot(fixture)

    retry = fixture.run()

    assert "Pending install requires inspection" in retry["error"]
    assert not retry["launch_attempted"]
    assert snapshot(fixture.install) == before
    assert real_shortcut_snapshot(fixture) == links_after_failure
    assert drifted.read_bytes() == b"owner drift after apply"


@pytest.mark.parametrize("status", ["reversed", "unsupported_status"])
def test_untrusted_failure_metadata_cannot_link_arbitrary_receipt_or_close_recovery(
    tmp_path, status
):
    fixture = InstallerFixture(tmp_path)
    before = fixture.old_install()

    result = fixture.run(fake_failure_metadata=status)

    assert "injected untrusted failure metadata" in result["error"]
    assert "Shortcut failure" in result["error"]
    assert not result["launch_attempted"]
    assert snapshot(fixture.install) == before
    receipt = fixture.receipts()[0]
    assert receipt["shortcut_receipt_path"] is None
    assert receipt["shortcut_recovery_status"] == "unverified_failure"
    assert receipt["app_recovery_status"] == "restored"
    assert receipt["phase"] == "recovery_requires_inspection"
    assert "Pending install requires inspection" in fixture.run()["error"]


def test_real_helper_finally_cleanup_failure_retains_receipt_and_owner_stage(tmp_path):
    fixture = InstallerFixture(tmp_path, real_helper=True)
    before = fixture.old_install()
    seed_real_shortcuts(fixture)

    result = fixture.run(real_helper_cleanup_drift=True)

    assert "shortcut_staging_cleanup_requires_inspection" in result["error"]
    assert not result["launch_attempted"]
    assert snapshot(fixture.install) == before
    receipt = fixture.receipts()[0]
    assert receipt["phase"] == "recovery_requires_inspection"
    assert receipt["app_recovery_status"] == "restored"
    assert receipt["shortcut_recovery_status"] == "applied"
    helper = json.loads(Path(receipt["shortcut_receipt_path"]).read_text())
    assert helper["status"] == "applied"
    assert helper["staging_cleanup_errors"]
    owned_drift = Path(helper["local_stages"][0]["path"])
    assert owned_drift.read_bytes() == b"owner staging bytes"
    links_after_failure = real_shortcut_snapshot(fixture)

    assert "Pending install requires inspection" in fixture.run()["error"]
    assert snapshot(fixture.install) == before
    assert real_shortcut_snapshot(fixture) == links_after_failure
    assert owned_drift.read_bytes() == b"owner staging bytes"
