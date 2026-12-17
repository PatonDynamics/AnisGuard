"""PowerShell profile transactions under injected foreign edits.

Loads the production functions and optimizer route from its AST without starting
the HTTP server. pwsh on Linux qualifies these fixtures, not Windows acceptance.
"""

import hashlib
import json
import os
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
PWSH = shutil.which("pwsh")
pytestmark = pytest.mark.skipif(PWSH is None, reason="pwsh unavailable")

DRIVER = r"""
param([string]$Repo,[string]$Fixture,[string]$Surface,[string]$Injection)
$ErrorActionPreference='Stop'
. (Join-Path $Repo 'scripts/scheduler_transaction.ps1') -LibraryOnly
$stateRoot=Join-Path $Fixture 'state'
$userRoot=Join-Path $Fixture 'home'
$configPath=Join-Path $stateRoot 'config.json'
$env:APPDATA=Join-Path $userRoot 'AppData/Roaming'
$tokens=$null;$errors=$null
$ast=[Management.Automation.Language.Parser]::ParseFile(
    (Join-Path $Repo 'server.ps1'),[ref]$tokens,[ref]$errors)
if($errors.Count){throw ($errors | Out-String)}
foreach($function in $ast.FindAll({param($node)
    $node -is [Management.Automation.Language.FunctionDefinitionAst]},$false)) {
    . ([scriptblock]::Create($function.Extent.Text))
}
$route=$ast.FindAll({param($node)
    $node -is [Management.Automation.Language.IfStatementAst]},$true) |
    ForEach-Object {$_.Clauses} |
    Where-Object {$_.Item1.Extent.Text -eq '$path -ceq "/api/optimize-vscode"'} |
    Select-Object -First 1
if(-not $route){throw 'optimizer route absent'}
. ([scriptblock]::Create('function Invoke-OptimizerFixture '+$route.Item2.Extent.Text))
function Update-AnisGuardConfig([scriptblock]$Transform) {
    $script:savedChoices=& $Transform @{}
    return ,$script:savedChoices
}
function Send-JsonResponse($Response,$Value,[int]$Status=200) {
    $script:result=$Value
    $script:status=$Status
}
$script:target=if($Surface -like 'optimizer*') {
    $profile=if($Surface -eq 'optimizer_partial'){'VSCodium'}else{'Code'}
    Join-Path $env:APPDATA ($profile+'/User/settings.json')
} elseif($Surface -like 'prompt*') {
    Join-Path $userRoot '.gemini/GEMINI.md'
} else {Join-Path $userRoot '.gemini/config/config.json'}
$script:foreign='{"foreign":"keep concurrent owner edit",'+
    '"userSettings":{"useAiCredits":true}}'
$script:injected=$false
$script:actualWriter=(Get-Command Write-AtomicText).ScriptBlock
$script:actualStart=(Get-Command Start-AnisGuardTrackedChange).ScriptBlock
$script:actualHash=(Get-Command Get-AnisGuardFileHash).ScriptBlock
function Set-ForeignFixture {
    if($Injection -eq 'removed') {[IO.File]::Delete($script:target)}
    elseif($Injection -eq 'same_bytes') {
        $copy=$script:target+'.foreign'
        [IO.File]::WriteAllBytes($copy,[IO.File]::ReadAllBytes($script:target))
        [IO.File]::Move($copy,$script:target,$true)
    } else {[IO.File]::WriteAllText($script:target,$script:foreign)}
    $script:injected=$true
}
function Start-AnisGuardTrackedChange([string]$Path,$Snapshot=$null) {
    if($Path -eq $script:target -and $Injection -eq 'before_backup') {
        Set-ForeignFixture
    }
    & $script:actualStart $Path $Snapshot
}
function Get-AnisGuardFileHash([string]$Path) {
    if($Injection -eq 'during_backup' -and -not $script:injected -and
        $Path.EndsWith('.bak')) {
        Set-ForeignFixture
    }
    & $script:actualHash $Path
}
function Write-AtomicText(
    $Path,[string]$Content,[scriptblock]$BeforeReplace=$null,
    [Text.Encoding]$Encoding=$null
) {
    if($Path -eq $script:target -and
        $Injection -in @('before_replace','removed','same_bytes')) {
        $script:guard=$BeforeReplace
        $wrapped={
            $staged=@(Get-ChildItem -LiteralPath (Split-Path $script:target -Parent) `
                -Force -Filter '.anisguard-runtime-*.tmp')
            if(-not $staged.Count) {
                throw 'fixture expected staged bytes before guard'
            }
            Set-ForeignFixture
            & $script:guard
        }
        & $script:actualWriter $Path $Content $wrapped $Encoding
    } elseif($Path -eq $script:target -and $Injection -eq 'write_failure') {
        throw 'injected write failure'
    } else {
        & $script:actualWriter $Path $Content $BeforeReplace $Encoding
        if($Path -eq $script:target -and $Injection -eq 'postwrite') {
            Set-ForeignFixture
        }
    }
}
if($Surface -like 'optimizer*') {
    $bytes=[Text.Encoding]::UTF8.GetBytes('{"enableCompletions":false,"config":{"cb-telemetry":true}}')
    $request=[pscustomobject]@{
        HttpMethod='POST'
        ContentEncoding=[Text.Encoding]::UTF8
        InputStream=(New-Object IO.MemoryStream(,$bytes))
    }
    $response=$null
    Invoke-OptimizerFixture
} else {
    $wantPrompt=$Surface -in @('prompt_add','prompt_partial','prompt_already_on')
    $config=[pscustomobject]@{'cb-aicredits'=$false;'cb-jsscraper'=$true;'cb-globalprompt'=$wantPrompt}
    $script:result=Invoke-AnisGuardSavedAntigravityPreferences $config $userRoot
    $script:status=200
}
@{result=$script:result;status=$script:status;injected=$script:injected} |
    ConvertTo-Json -Depth 100 -Compress
"""


def _run(
    tmp_path,
    surface,
    injection="none",
    original=None,
    linked=None,
    missing_parent=False,
):
    home = tmp_path / "home"
    state = tmp_path / "state"
    state.mkdir()
    relative = (
        "AppData/Roaming/VSCodium/User/settings.json"
        if surface == "optimizer_partial"
        else "AppData/Roaming/Code/User/settings.json"
        if surface == "optimizer"
        else ".gemini/GEMINI.md"
        if surface.startswith("prompt")
        else ".gemini/config/config.json"
    )
    target = home / relative
    if not missing_parent:
        target.parent.mkdir(parents=True)
    if original is not None:
        target.write_bytes(original)
    if linked:
        owner = target.with_name("owner.json")
        target.rename(owner)
        if linked == "symlink":
            target.symlink_to(owner)
        else:
            os.link(owner, target)
    if surface == "optimizer_partial":
        first = home / "AppData/Roaming/Code/User/settings.json"
        first.parent.mkdir(parents=True)
        first.write_bytes(original)
    if surface == "prompt_partial":
        config = home / ".gemini/config/config.json"
        config.parent.mkdir(parents=True)
        config.write_bytes(ORIGINAL)
    driver = tmp_path / "profile-driver.ps1"
    driver.write_text(DRIVER, encoding="utf-8")
    completed = subprocess.run(
        [
            PWSH,
            "-NoProfile",
            "-NonInteractive",
            "-File",
            str(driver),
            str(ROOT),
            str(tmp_path),
            surface,
            injection,
        ],
        cwd=ROOT,
        env={
            **os.environ,
            "ANISGUARD_STATE_DIR": str(state),
            "ANISGUARD_USER_HOME": str(home),
        },
        text=True,
        capture_output=True,
        timeout=90,
    )
    assert completed.returncode == 0, completed.stdout + completed.stderr
    result = json.loads(completed.stdout.strip().splitlines()[-1])
    history = state / "backups/changelog.json"
    entries = json.loads(history.read_text()) if history.exists() else []
    if isinstance(entries, dict):
        entries = [entries]
    assert not list(target.parent.glob(".anisguard-runtime-*"))
    return result, target, entries


ORIGINAL = (
    b'{"owner":{"nested":{"keep":[1,false,"value"]}},'
    b'"userSettings":{"useAiCredits":true,"other":"retain"}}\n'
)


@pytest.mark.parametrize("surface", ["optimizer", "antigravity"])
@pytest.mark.parametrize(
    "injection",
    [
        "before_backup",
        "during_backup",
        "before_replace",
        "removed",
        "same_bytes",
        "postwrite",
        "write_failure",
    ],
)
def test_profile_foreign_edit_or_write_failure_retains_preimage(
    tmp_path, surface, injection
):
    public, target, entries = _run(tmp_path, surface, injection, ORIGINAL)
    assert public["injected"] is (injection != "write_failure")
    assert public["result"]["success"] is False
    assert public["result"]["outcome"] == "failed"
    if surface == "optimizer":
        assert public["status"] == 500
        assert public["result"]["optimized_count"] == 0
        assert public["result"]["preferences_saved"] is True
    if injection == "removed":
        assert not target.exists()
    elif injection in ("same_bytes", "write_failure"):
        assert target.read_bytes() == ORIGINAL
    else:
        assert (
            json.loads(target.read_bytes())["foreign"] == "keep concurrent owner edit"
        )
    if injection == "before_backup":
        assert entries == []
    else:
        assert len(entries) == 1
        entry = entries[0]
        assert entry["status"] == "cancelled"
        assert entry["pre_hash"] == hashlib.sha256(ORIGINAL).hexdigest()
        assert Path(entry["backup_path"]).read_bytes() == ORIGINAL
        assert "post_hash" not in entry
        if injection == "postwrite":
            assert "readback differs" in entry["cancel_reason"]
        elif injection != "write_failure":
            assert "changed" in entry["cancel_reason"]


@pytest.mark.parametrize("surface", ["optimizer", "antigravity"])
@pytest.mark.parametrize("encoding", ["utf8", "utf8-bom", "utf16"])
def test_profile_success_binds_receipt_and_preserves_unknown_values(
    tmp_path, surface, encoding
):
    original = {
        "utf8": ORIGINAL,
        "utf8-bom": b"\xef\xbb\xbf" + ORIGINAL,
        "utf16": ORIGINAL.decode().encode("utf-16"),
    }[encoding]
    public, target, entries = _run(tmp_path, surface, original=original)
    assert public["result"]["success"] is True
    assert public["result"]["outcome"] == "applied"
    data = json.loads(target.read_bytes())
    assert data["owner"] == json.loads(ORIGINAL)["owner"]
    assert data["userSettings"]["other"] == "retain"
    assert len(entries) == 1
    entry = entries[0]
    assert entry["status"] == "ready"
    assert entry["pre_hash"] == hashlib.sha256(original).hexdigest()
    assert entry["post_hash"] == hashlib.sha256(target.read_bytes()).hexdigest()
    assert Path(entry["backup_path"]).read_bytes() == original


@pytest.mark.parametrize("injection", ["none", "before_replace"])
def test_absent_optimizer_refuses_foreign_creation(tmp_path, injection):
    public, target, entries = _run(tmp_path, "optimizer", injection)
    assert public["result"]["success"] is (injection == "none")
    assert entries[0]["operation"] == "CREATE"
    assert entries[0]["pre_hash"] is None
    assert entries[0]["backup_path"] is None
    if injection == "before_replace":
        assert public["injected"] is True
        assert (
            json.loads(target.read_bytes())["foreign"] == "keep concurrent owner edit"
        )
        assert entries[0]["status"] == "cancelled"
    else:
        assert entries[0]["status"] == "ready"


def test_later_profile_drift_reports_partial_apply(tmp_path):
    public, target, entries = _run(
        tmp_path, "optimizer_partial", "before_replace", ORIGINAL
    )
    result = public["result"]
    assert result["success"] is False
    assert result["outcome"] == "partial"
    assert result["optimized_count"] == 1
    assert result["detected_count"] == 2
    assert result["optimized_paths"] == [
        str(tmp_path / "home/AppData/Roaming/Code/User/settings.json")
    ]
    assert json.loads(target.read_bytes())["foreign"] == "keep concurrent owner edit"
    assert [entry["status"] for entry in entries] == ["ready", "cancelled"]
    assert all(Path(entry["backup_path"]).read_bytes() == ORIGINAL for entry in entries)


@pytest.mark.parametrize("surface", ["optimizer", "antigravity"])
@pytest.mark.parametrize("linked", ["symlink", "hardlink"])
def test_linked_profile_preserves_owner_file(tmp_path, surface, linked):
    public, target, entries = _run(tmp_path, surface, original=ORIGINAL, linked=linked)
    assert public["result"]["success"] is False
    assert target.read_bytes() == ORIGINAL
    assert target.with_name("owner.json").read_bytes() == ORIGINAL
    assert entries == []


def test_missing_antigravity_config_is_not_created(tmp_path):
    public, target, entries = _run(tmp_path, "antigravity")
    assert public["result"]["success"] is True
    assert public["result"]["outcome"] == "no_change"
    assert not target.exists()
    assert entries == []


@pytest.mark.parametrize(
    "surface, original",
    [
        ("optimizer", b'{"owner":invalid}'),
        ("optimizer", b"[]"),
        ("antigravity", b'{"owner":invalid}'),
        ("antigravity", b"[]"),
        ("antigravity", b'{"userSettings":null}'),
    ],
)
def test_invalid_profiles_are_preserved(tmp_path, surface, original):
    public, target, entries = _run(tmp_path, surface, original=original)
    assert public["result"]["success"] is False
    assert target.read_bytes() == original
    assert all(entry["status"] == "cancelled" for entry in entries)


OWNER_TEXT = (
    b"\r\n  # Owner rules\r\n\tRetain leading whitespace and trailing blanks.  \n"
)
MANAGED_PROMPT = (
    b"<!-- ANISGUARD:GLOBAL-PROMPT-OPT:BEGIN -->\n"
    b"managed formatting rules\n"
    b"<!-- ANISGUARD:GLOBAL-PROMPT-OPT:END -->\n"
)


@pytest.mark.parametrize("surface", ["prompt_add", "prompt_remove"])
@pytest.mark.parametrize(
    "injection", ["before_backup", "during_backup", "before_replace"]
)
def test_prompt_drift_preserves_foreign_text_and_recovery(tmp_path, surface, injection):
    original = OWNER_TEXT + (MANAGED_PROMPT if surface == "prompt_remove" else b"")
    public, target, entries = _run(tmp_path, surface, injection, original)
    result = public["result"]
    assert public["injected"] is True
    assert result["success"] is False
    assert result["outcome"] == "failed"
    assert result["saved_config_applied"] is False
    assert b"keep concurrent owner edit" in target.read_bytes()
    if injection == "before_backup":
        assert entries == []
    else:
        assert len(entries) == 1
        assert entries[0]["status"] == "cancelled"
        assert entries[0]["pre_hash"] == hashlib.sha256(original).hexdigest()
        assert Path(entries[0]["backup_path"]).read_bytes() == original
        assert "changed" in entries[0]["cancel_reason"]


@pytest.mark.parametrize("surface", ["prompt_add", "prompt_remove"])
@pytest.mark.parametrize("encoding", ["utf8", "utf8-bom", "utf16"])
def test_prompt_success_preserves_owner_text_and_raw_recovery(
    tmp_path, surface, encoding
):
    original = OWNER_TEXT
    if surface == "prompt_remove":
        original = (
            b"owner before\r\n" + MANAGED_PROMPT.replace(b"\n", b"\r\n") + OWNER_TEXT
        )
    if encoding == "utf8-bom":
        original = b"\xef\xbb\xbf" + original
    elif encoding == "utf16":
        original = original.decode().encode("utf-16")
    public, target, entries = _run(tmp_path, surface, original=original)
    result = public["result"]
    assert result["success"] is True
    assert result["outcome"] == "applied"
    assert result["saved_config_applied"] is True
    payload = target.read_bytes()
    if encoding == "utf8-bom":
        assert payload.startswith(b"\xef\xbb\xbf")
        text = payload.decode("utf-8-sig")
    elif encoding == "utf16":
        assert payload.startswith(b"\xff\xfe")
        text = payload.decode("utf-16")
    else:
        text = payload.decode()
    if surface == "prompt_add":
        assert text.endswith(OWNER_TEXT.decode())
        assert text.count("ANISGUARD:GLOBAL-PROMPT-OPT:BEGIN") == 1
    else:
        assert text == "owner before\r\n" + OWNER_TEXT.decode()
    assert len(entries) == 1
    assert entries[0]["status"] == "ready"
    assert entries[0]["pre_hash"] == hashlib.sha256(original).hexdigest()
    assert entries[0]["post_hash"] == hashlib.sha256(target.read_bytes()).hexdigest()
    assert Path(entries[0]["backup_path"]).read_bytes() == original


@pytest.mark.parametrize("surface", ["prompt_already_on", "prompt_already_off"])
def test_prompt_no_change_writes_no_file_or_receipt(tmp_path, surface):
    original = OWNER_TEXT
    if surface == "prompt_already_on":
        original += MANAGED_PROMPT
    public, target, entries = _run(tmp_path, surface, "write_failure", original)
    assert public["result"]["success"] is True
    assert public["result"]["outcome"] == "no_change"
    assert target.read_bytes() == original
    assert entries == []


def test_prompt_drift_after_config_apply_reports_partial(tmp_path):
    public, target, entries = _run(
        tmp_path, "prompt_partial", "before_replace", OWNER_TEXT
    )
    result = public["result"]
    assert result["success"] is False
    assert result["outcome"] == "partial"
    assert result["saved_config_applied"] is False
    assert b"keep concurrent owner edit" in target.read_bytes()
    assert [entry["status"] for entry in entries] == ["ready", "cancelled"]
    assert Path(entries[0]["backup_path"]).read_bytes() == ORIGINAL
    assert Path(entries[1]["backup_path"]).read_bytes() == OWNER_TEXT


def test_absent_prompt_refuses_foreign_creation(tmp_path):
    public, target, entries = _run(tmp_path, "prompt_add", "before_replace")
    assert public["result"]["success"] is False
    assert public["result"]["outcome"] == "failed"
    assert b"keep concurrent owner edit" in target.read_bytes()
    assert entries[0]["operation"] == "CREATE"
    assert entries[0]["pre_hash"] is None
    assert entries[0]["backup_path"] is None
    assert entries[0]["status"] == "cancelled"


def test_prompt_first_creation_with_missing_parent(tmp_path):
    public, target, entries = _run(tmp_path, "prompt_add", missing_parent=True)
    assert public["result"]["success"] is True
    assert public["result"]["outcome"] == "applied"
    assert target.read_bytes().count(b"ANISGUARD:GLOBAL-PROMPT-OPT:BEGIN") == 1
    assert entries[0]["operation"] == "CREATE"
    assert entries[0]["pre_hash"] is None
    assert entries[0]["post_hash"] == hashlib.sha256(target.read_bytes()).hexdigest()


@pytest.mark.parametrize("surface", ["prompt_add", "prompt_remove"])
@pytest.mark.parametrize(
    "markers",
    [
        MANAGED_PROMPT + MANAGED_PROMPT,
        b"<!-- ANISGUARD:GLOBAL-PROMPT-OPT:BEGIN -->\nowner text",
        b"<!-- ANISGUARD:GLOBAL-PROMPT-OPT:END -->\nowner text",
        (
            b"<!-- ANISGUARD:GLOBAL-PROMPT-OPT:END -->\n"
            b"<!-- ANISGUARD:GLOBAL-PROMPT-OPT:BEGIN -->"
        ),
    ],
)
def test_prompt_ambiguous_markers_preserve_owner_text(tmp_path, surface, markers):
    original = OWNER_TEXT + markers
    public, target, entries = _run(tmp_path, surface, original=original)
    assert public["result"]["success"] is False
    assert public["result"]["outcome"] == "failed"
    assert "Ambiguous" in public["result"]["global_prompt_log"]
    assert target.read_bytes() == original
    assert entries == []
