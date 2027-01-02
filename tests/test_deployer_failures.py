"""Real deployer failures in isolated projects; Windows process path simulated.

PowerShell runs on Linux with an inert executable named gem-core.exe. This
checks adapter control flow, not native Windows filesystem or binary acceptance.
"""

import json
import os
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture(params=("linux", "powershell"))
def deployer(request, tmp_path):
    windows = request.param == "powershell"
    if windows and not shutil.which("pwsh"):
        pytest.skip("PowerShell unavailable")
    runtime = tmp_path / "runtime"
    runtime.mkdir()
    from anisguard.paths import resolve_runtime_script

    name = "Deploy-Shield.ps1" if windows else "Deploy-Shield.sh"
    shutil.copy2(resolve_runtime_script(ROOT, name), runtime / name)
    powershell_driver = runtime / "Deploy-Shield.ps1"
    if windows and os.name != "nt":
        # Linux pwsh lacks Get-Acl and WindowsIdentity. Replace only the SID
        # provider in this disposable copy; the production ownership comparison
        # and path checks still execute. ACL results reflect actual Linux owner
        # metadata, or an explicit foreign-owner fixture.
        source = powershell_driver.read_text(encoding="utf-8")
        caller_expression = "[Security.Principal.WindowsIdentity]::GetCurrent()"
        assert source.count(caller_expression) == 1
        powershell_driver.write_text(
            source.replace(caller_expression, "(Get-FixtureDeploymentCallerIdentity)"),
            encoding="utf-8",
        )
        powershell_driver = runtime / "linux-pwsh-driver.ps1"
        powershell_driver.write_text(
            """param(
    [string]$DeployerPath,
    [string]$TargetDirectory,
    [string]$RepoListFile,
    [switch]$ForeignOwner
)
$global:AnisGuardFixtureForeignOwner = $ForeignOwner
function Get-FixtureDeploymentCallerSid { return 'S-1-5-21-1000' }
function Get-FixtureDeploymentCallerIdentity {
    return [PSCustomObject]@{
        User  = [PSCustomObject]@{ Value = (Get-FixtureDeploymentCallerSid) }
        Owner = [PSCustomObject]@{ Value = (Get-FixtureDeploymentCallerSid) }
    }
}
function Get-Acl {
    param([string]$LiteralPath,[string]$ErrorAction)
    $item = Get-Item -LiteralPath $LiteralPath -Force -ErrorAction Stop
    $owned = $item.User -eq [Environment]::UserName
    $ownerSid = if (-not $global:AnisGuardFixtureForeignOwner -and $owned) {
        Get-FixtureDeploymentCallerSid
    } else { 'S-1-5-21-9999' }
    $acl = [PSCustomObject]@{ OwnerSid = $ownerSid }
    $acl | Add-Member ScriptMethod GetOwner {
        param($Type) return @{ Value = $this.OwnerSid }
    }
    return $acl
}
& $DeployerPath -TargetDirectory $TargetDirectory -RepoListFile $RepoListFile `
    -NonInteractive -DropAiExclude -ApplyIdentityFirewall
exit $LASTEXITCODE
""",
            encoding="utf-8",
        )
    binary = runtime / ("gem-core.exe" if windows else "gem-core")
    binary.write_text("#!/bin/sh\necho Complete\n")
    binary.chmod(0o755)
    home = tmp_path / "home"
    home.mkdir()
    projects = []
    for name in ("project-a", "project-b"):
        project = tmp_path / name
        (project / ".git").mkdir(parents=True)
        (project / ".agents").mkdir()
        (project / "AGENTS.md").write_text("Owner instructions\n")
        projects.append(project)
    selection = tmp_path / "selected.txt"
    selection.write_text("".join(str(p) + "\n" for p in projects))

    def run(*, foreign_owner=False):
        command = (
            [
                "pwsh",
                "-NoProfile",
                "-File",
                str(powershell_driver),
                "-TargetDirectory",
                str(tmp_path),
                "-NonInteractive",
                "-RepoListFile",
                str(selection),
                "-DropAiExclude",
                "-ApplyIdentityFirewall",
            ]
            if windows
            else [
                "bash",
                str(runtime / "Deploy-Shield.sh"),
                "-t",
                str(tmp_path),
                "-n",
                "-r",
                str(selection),
                "-a",
                "-f",
            ]
        )
        if windows and os.name != "nt":
            command = [
                "pwsh",
                "-NoProfile",
                "-File",
                str(powershell_driver),
                "-DeployerPath",
                str(runtime / "Deploy-Shield.ps1"),
                "-TargetDirectory",
                str(tmp_path),
                "-RepoListFile",
                str(selection),
            ]
            if foreign_owner:
                command.append("-ForeignOwner")
        return subprocess.run(
            command,
            capture_output=True,
            text=True,
            # Stops a hung program only. PowerShell can be slow on a busy machine.
            timeout=120,
            env=dict(
                os.environ, HOME=str(home), USERPROFILE=str(home), OS="Windows_NT"
            ),
        )

    return run, projects, binary, home, selection, windows


def snapshot(projects):
    return {
        str(p): p.read_bytes()
        for root in projects
        for p in root.rglob("*")
        if p.is_file()
    }


@pytest.mark.parametrize(
    "name,payload",
    [
        ("shield_config.json", "{broken"),
        ("shield_config.json", "[]"),
        ("shield_config.json", "[{}]"),
        ("mcp_config.json", "{broken"),
        ("mcp_config.json", "null"),
        ("mcp_config.json", "[{}]"),
        ("mcp_config.json", '{"mcpServers": []}'),
        ("mcp_config.json", '{"mcpServers": null}'),
    ],
)
def test_invalid_settings_refuse_entire_selection_before_writes(
    deployer, name, payload
):
    run, projects, *_ = deployer
    path = projects[1] / ".agents" / name
    path.write_text(payload)
    before = snapshot(projects)
    result = run()
    assert result.returncode != 0, result.stdout + result.stderr
    assert "DEPLOYMENT COMPLETE" not in result.stdout
    assert snapshot(projects) == before


@pytest.mark.parametrize("encoding", ("utf-8", "utf-8-sig"))
def test_unknown_configuration_keys_and_other_servers_survive(deployer, encoding):
    run, projects, *_ = deployer
    for project in projects:
        (project / ".agents/shield_config.json").write_text(
            '{"owner": "keep"}', encoding=encoding
        )
        (project / ".agents/mcp_config.json").write_text(
            json.dumps(
                {
                    "owner": "keep",
                    "mcpServers": {"other": {"command": "owner-tool"}},
                }
            ),
            encoding=encoding,
        )
    result = run()
    assert result.returncode == 0, result.stdout + result.stderr
    for project in projects:
        shield = json.loads(
            (project / ".agents/shield_config.json").read_text(encoding="utf-8-sig")
        )
        config = json.loads(
            (project / ".agents/mcp_config.json").read_text(encoding="utf-8-sig")
        )
        assert shield["owner"] == config["owner"] == "keep"
        assert config["mcpServers"]["other"] == {"command": "owner-tool"}
        assert "Owner instructions" in (project / "AGENTS.md").read_text(
            encoding="utf-8-sig"
        )


def test_linux_pwsh_acl_fixture_still_refuses_foreign_ownership(deployer):
    run, projects, _binary, _home, _selection, windows = deployer
    if not windows or os.name == "nt":
        pytest.skip("inert Linux PowerShell ownership fixture only")
    before = snapshot(projects)

    result = run(foreign_owner=True)

    assert result.returncode != 0, result.stdout + result.stderr
    assert "ownership is unverified" in result.stdout + result.stderr
    assert "DEPLOYMENT COMPLETE" not in result.stdout
    assert snapshot(projects) == before


def test_failed_index_is_not_success(deployer):
    run, _, binary, *_ = deployer
    binary.write_text("#!/bin/sh\necho Complete but failed >&2\nexit 17\n")
    result = run()
    assert result.returncode != 0, result.stdout + result.stderr
    assert "DEPLOYMENT COMPLETE" not in result.stdout


def test_large_index_output_cannot_deadlock_or_hide_failure(deployer):
    run, _, binary, *_ = deployer
    binary.write_text(
        "#!/usr/bin/env python3\nimport sys\n"
        "sys.stderr.write('diagnostic '*65536+'\\n')\n"
        "print('Complete\\n'*65536)\nsys.exit(17)\n"
    )
    result = run()
    assert result.returncode != 0
    assert "DEPLOYMENT COMPLETE" not in result.stdout


def test_backup_failure_stops_project_writes(deployer):
    run, projects, _, home, *_ = deployer
    (home / ".anisguard").mkdir()
    (home / ".anisguard/backups").write_text("Owner file blocks backup directory")
    before = snapshot(projects)
    result = run()
    assert result.returncode != 0, result.stdout + result.stderr
    assert "DEPLOYMENT COMPLETE" not in result.stdout
    assert snapshot(projects) == before


def test_failed_managed_file_write_stops_remaining_changes(deployer):
    run, projects, *_ = deployer
    (projects[0] / ".aiexclude").mkdir()
    (projects[0] / ".aiexclude/owner.txt").write_text("Owner data")
    before = snapshot(projects)
    result = run()
    assert result.returncode != 0, result.stdout + result.stderr
    assert "DEPLOYMENT COMPLETE" not in result.stdout
    assert snapshot(projects) == before


def test_shell_refuses_managed_target_symlink_without_reading_external_file(deployer):
    run, projects, _binary, _home, _selection, windows = deployer
    if windows:
        pytest.skip("shell deployer regression only")

    project = projects[0]
    external = project.parent / "external-instructions.md"
    private_bytes = b"PRIVATE_EXTERNAL_INSTRUCTIONS_7f3e1c\n"
    external.write_bytes(private_bytes)
    target = project / ".aiexclude"
    target.symlink_to(external)
    link_text = os.readlink(target)

    def tree_state(root):
        state = {}
        for current, directories, files in os.walk(root, followlinks=False):
            current_path = Path(current)
            for name in directories + files:
                path = current_path / name
                relative = str(path.relative_to(root))
                if path.is_symlink():
                    state[relative] = ("symlink", os.readlink(path))
                elif path.is_dir():
                    state[relative] = ("directory",)
                elif path.is_file():
                    state[relative] = ("file", path.read_bytes())
        return state

    before = {str(repo): tree_state(repo) for repo in projects}
    result = run()

    output = result.stdout + result.stderr
    assert result.returncode != 0, output
    assert "Refusing managed text target symlink" in output
    assert "move or replace the link" in output
    assert "DEPLOYMENT COMPLETE" not in output
    assert target.is_symlink()
    assert os.readlink(target) == link_text
    assert external.read_bytes() == private_bytes
    assert {str(repo): tree_state(repo) for repo in projects} == before
    assert not any(
        private_bytes in data
        for project_state in before.values()
        for kind, *values in project_state.values()
        if kind == "file"
        for data in values
    )


def test_exact_project_path_is_not_shell_tokenized(deployer):
    run, projects, _, _, selection, *_ = deployer
    renamed = projects[0].with_name("owner's  project")
    projects[0].rename(renamed)
    selection.write_text(str(renamed) + "\n")
    result = run()
    assert result.returncode == 0, result.stdout + result.stderr
    assert (renamed / ".agents/shield_config.json").is_file()
    assert not (projects[1] / ".agents/shield_config.json").exists()


@pytest.mark.parametrize("missing", ("list", "project"))
def test_invalid_explicit_selection_never_falls_back_to_scan(deployer, missing):
    run, projects, _, _, selection, *_ = deployer
    if missing == "list":
        selection.unlink()
    else:
        selection.write_text(
            str(projects[0]) + "\n" + str(selection.parent / "absent") + "\n"
        )
    before = snapshot(projects)
    result = run()
    assert result.returncode != 0
    assert snapshot(projects) == before


def test_invalid_backup_history_is_preserved_and_stops_writes(deployer):
    run, projects, binary, home, *_ = deployer
    backup = home / ".anisguard/backups"
    backup.mkdir(parents=True)
    name = "deploy-changelog.json" if binary.suffix == ".exe" else "changelog.json"
    history = backup / name
    history.write_text("{broken")
    before = snapshot(projects)
    result = run()
    assert result.returncode != 0, result.stdout + result.stderr
    assert snapshot(projects) == before
    assert history.read_text() == "{broken"
