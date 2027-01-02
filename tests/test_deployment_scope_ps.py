"""Actual Windows deploy paths in disposable workspaces; native execution deferred."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
PWSH = shutil.which("pwsh")
pytestmark = pytest.mark.skipif(not PWSH, reason="PowerShell unavailable")


class Workspace:
    def __init__(self, tmp_path):
        self.base = tmp_path
        self.root = tmp_path / "projects"
        self.runtime = tmp_path / "runtime"
        self.home = tmp_path / "home"
        for path in (self.root, self.runtime, self.home):
            path.mkdir()
        shutil.copy2(
            ROOT / "scripts" / "windows" / "Deploy-Shield.ps1",
            self.runtime / "Deploy-Shield.ps1",
        )
        # File presence exercises MCP generation; RenderMap prevents execution
        # on every host, including Windows. No real native engine is called.
        (self.runtime / "gem-core.exe").write_bytes(b"inert fixture; never execute")
        self.environment = dict(os.environ, USERPROFILE=str(self.home))

    def project(self, name, kind="manifest", root=None):
        path = (root or self.root) / name
        path.mkdir(parents=True)
        if kind == "git":
            (path / ".git").mkdir()
        elif kind == "worktree":
            (path / ".git").write_text("gitdir: /inert/owner-worktree\n")
        else:
            (path / "pyproject.toml").write_text('[project]\nname="owner"\n')
        return path

    def run(self, *args, target=None, only_new=True):
        mapping = self.base / "render-map.json"
        repositories = {
            str(p.parent): str(p.parent) for p in self.root.rglob("pyproject.toml")
        }
        repositories.update(
            {str(p.parent): str(p.parent) for p in self.root.rglob(".git")}
        )
        if target is not None:
            repositories[str(target)] = str(target)
        mapping.write_text(
            json.dumps(
                {
                    "repositories": repositories,
                    "global_root": str(self.home / ".anisguard/memory/global"),
                }
            )
        )
        command = [
            PWSH,
            "-NoProfile",
            "-NonInteractive",
            "-File",
            str(self.runtime / "Deploy-Shield.ps1"),
            "-TargetDirectory",
            str(target or self.root),
            "-NonInteractive",
            "-RenderMap",
            str(mapping),
        ]
        if only_new:
            command.append("-OnlyNew")
        return subprocess.run(
            [*command, *map(str, args)],
            env=self.environment,
            capture_output=True,
            text=True,
            timeout=90,
        )

    def functions(
        self,
        body,
        names=(
            "Assert-DeploymentPath",
            "Assert-DeploymentUserPath",
            "Get-DeploymentProjectFolders",
            "Read-DeploymentChangelog",
            "Backup-AndTrackFile",
            "Set-ManagedTextFile",
        ),
    ):
        source = str(self.runtime / "Deploy-Shield.ps1").replace("'", "''")
        data = self.base / "function-request.json"
        data.write_text(json.dumps({"root": str(self.root), "home": str(self.home)}))
        driver = self.base / "exact-functions.ps1"
        selected = ",".join("'" + name + "'" for name in names)
        driver.write_text(
            f"""$ErrorActionPreference='Stop'
$parseErrors=$null;$tokens=$null
$ast=[Management.Automation.Language.Parser]::ParseFile('{source}',[ref]$tokens,[ref]$parseErrors)
if($parseErrors.Count){{throw 'source_parse_failure'}}
$names=@({selected})
$definitions=$ast.FindAll({{param($node)
    $node -is [Management.Automation.Language.FunctionDefinitionAst]
}},$true)
foreach($definition in $definitions){{
    if($names -contains $definition.Name){{
        . ([ScriptBlock]::Create($definition.Extent.Text))
    }}
}}
$w=Get-Content -LiteralPath '{str(data).replace("'", "''")}' -Raw | ConvertFrom-Json
$targetDir=$w.root
{body}
""",
            encoding="utf-8",
        )
        return subprocess.run(
            [PWSH, "-NoProfile", "-NonInteractive", "-File", str(driver)],
            env=self.environment,
            capture_output=True,
            text=True,
            timeout=90,
        )


@pytest.fixture
def w(tmp_path):
    return Workspace(tmp_path)


def snapshot(root):
    return {
        str(p.relative_to(root)): p.read_bytes() for p in root.rglob("*") if p.is_file()
    }


def test_parent_discovery_deploys_future_projects_and_worktrees_once(w):
    future = w.project("future")
    worktree = w.project("worktree", "worktree")
    old = w.project("shielded", "git")
    (old / ".agents").mkdir()
    (old / ".agents/shield_config.json").write_bytes(b'{"owner":"keep"}\r\n')
    (old / "AGENTS.md").write_bytes(b"older owner bytes\r\n")
    before = snapshot(old)
    result = w.run("-DropCopilotIgnore", "-DeployCognitiveMemory")
    assert result.returncode == 0, result.stdout + result.stderr
    assert "2 new unshielded project(s) out of 3" in result.stdout
    for project in (future, worktree):
        assert (project / ".agents/shield_config.json").exists()
        assert (project / ".agents/memory/core_memory.md").exists()
        assert (project / ".copilotignore").exists()
    assert snapshot(old) == before
    second = w.run("-DropCopilotIgnore", "-DeployCognitiveMemory")
    assert second.returncode == 0 and "Nothing new to shield" in second.stdout


def test_linked_discovery_candidate_is_reported_and_outside_bytes_preserved(w):
    inside = w.project("future")
    outside = w.project("outside", root=w.base / "external")
    linked = w.root / "linked"
    linked.symlink_to(outside, target_is_directory=True)
    before = snapshot(outside)
    result = w.run("-DropCopilotIgnore")
    assert result.returncode == 0, result.stdout + result.stderr
    assert "Skipped linked deployment candidate" in result.stdout
    assert (inside / ".copilotignore").exists()
    assert snapshot(outside) == before and not (outside / ".agents").exists()
    assert linked.is_symlink()


def _selected_write_collision(case, bad, external, preserved):
    """Build the container, managed-file and staging collision fixtures."""
    if case == "agents_link":
        (bad / ".agents").symlink_to(external, target_is_directory=True)
    elif case == "agents_file":
        (bad / ".agents").write_bytes(b"owner container collision")
    elif case == "managed_link":
        (bad / ".copilotignore").symlink_to(preserved)
    elif case == "managed_hardlink":
        os.link(preserved, bad / ".copilotignore")
    elif case == "config_hardlink":
        (bad / ".agents").mkdir()
        preserved.write_bytes(b'{"owner":"keep"}')
        os.link(preserved, bad / ".agents/shield_config.json")
    elif case in ("staging_link", "staging_collision"):
        (bad / ".agents").mkdir()
        stage = bad / ".agents/shield_config.json.anisguard-tmp"
        if case == "staging_link":
            stage.symlink_to(preserved)
        else:
            stage.write_bytes(b"unknown staging bytes")
    else:
        (bad / ".agents").mkdir()
        (bad / ".agents/memory").symlink_to(external, target_is_directory=True)


@pytest.mark.parametrize(
    "case",
    (
        "root_link",
        "explicit_link",
        "explicit_outside",
        "agents_link",
        "agents_file",
        "managed_link",
        "managed_hardlink",
        "config_hardlink",
        "staging_link",
        "staging_collision",
        "memory_link",
    ),
)
def test_unsafe_selected_write_set_refuses_before_any_mutation(w, case):
    first = w.project("first")
    bad = w.project("last")
    external = w.base / "external"
    external.mkdir()
    preserved = external / "owner.txt"
    preserved.write_bytes(b"external owner bytes\r\n")
    args = ["-DropCopilotIgnore", "-DeployCognitiveMemory"]
    target = None
    if case == "root_link":
        target = w.base / "root-alias"
        target.symlink_to(w.root, target_is_directory=True)
    elif case in ("explicit_link", "explicit_outside"):
        chosen = w.project("outside", root=external)
        if case == "explicit_link":
            alias = w.root / "alias"
            alias.symlink_to(chosen, target_is_directory=True)
            chosen = alias
        selection = w.base / "selection.txt"
        selection.write_text(str(first) + "\n" + str(chosen) + "\n")
        args += ["-RepoListFile", selection]
    else:
        _selected_write_collision(case, bad, external, preserved)
    before, outside = snapshot(w.root), snapshot(external)
    result = w.run(*args, target=target)
    assert result.returncode != 0, result.stdout + result.stderr
    assert snapshot(w.root) == before and snapshot(external) == outside
    assert not (first / ".agents").exists()
    assert snapshot(w.home) == {}


def test_scope_boundary_does_not_accept_a_parent_prefix_sibling(w):
    other = w.base / "projects-other"
    other.mkdir()
    data = w.base / "outside.json"
    data.write_text(json.dumps(str(other)))
    result = w.functions(
        f"$outside=Get-Content -LiteralPath '{str(data)}' -Raw | ConvertFrom-Json\n"
        "[void](Assert-DeploymentPath $outside $w.root Directory)"
    )
    assert (
        result.returncode != 0
        and "Outside the selected deployment parent" in result.stderr
    )


def test_actual_writer_rechecks_links_and_preserves_merge_contract(w):
    project = w.project("writer")
    path = project / ".copilotignore"
    before = b"owner-before\n# BEGIN\nold managed\n# END\nowner-after\n"
    path.write_bytes(before)
    request = w.base / "writer.json"
    request.write_text(json.dumps({"repo": str(project), "file": str(path)}))
    request_path = str(request).replace("'", "''")
    result = w.functions(f"""
$p=Get-Content -LiteralPath '{request_path}' -Raw | ConvertFrom-Json
Set-ManagedTextFile $p.repo $p.file '# BEGIN' '# END' "# BEGIN`nnew managed`n# END"
""")
    assert result.returncode == 0, result.stdout + result.stderr
    assert "owner-before" in path.read_text() and "owner-after" in path.read_text()
    assert path.read_text().count("# BEGIN") == 1
    assert next((w.home / ".anisguard/backups").glob("*.bak")).read_bytes() == before
    outside = w.base / "owner.txt"
    outside.write_bytes(b"outside unchanged")
    path.unlink()
    path.symlink_to(outside)
    preserved = snapshot(w.home)
    refused = w.functions(
        f"$p=Get-Content -LiteralPath '{request_path}' -Raw | ConvertFrom-Json\n"
        "Set-ManagedTextFile $p.repo $p.file '# BEGIN' '# END' '# BEGIN new # END'"
    )
    assert refused.returncode != 0 and "Linked deployment path" in refused.stderr
    assert (
        outside.read_bytes() == b"outside unchanged" and snapshot(w.home) == preserved
    )


def test_shared_memory_remains_a_separate_owned_user_scope(w):
    project = w.project("future")
    result = w.run("-EnableGlobalMemory", "-DeployCognitiveMemory")
    assert result.returncode == 0, result.stdout + result.stderr
    assert (project / ".agents/memory/core_memory.md").exists()
    for name in ("global_core", "global_episodic", "global_archival"):
        assert (w.home / f".anisguard/memory/global/{name}.md").exists()
    assert not (w.root / ".anisguard").exists()


def test_linked_user_global_container_is_refused_before_project_writes(w):
    project = w.project("future")
    outside = w.base / "outside-user-data"
    outside.mkdir()
    (outside / "keep").write_bytes(b"owner global data")
    (w.home / ".anisguard").symlink_to(outside, target_is_directory=True)
    before = snapshot(outside)
    result = w.run("-EnableGlobalMemory", "-DropCopilotIgnore")
    assert result.returncode != 0 and "Linked deployment path" in result.stderr
    assert snapshot(outside) == before and not (project / ".agents").exists()


def test_real_discovery_preserves_depth_and_exclusion_rules(w):
    included = w.project("a/b/c/d/e/f/seventh")
    excluded = w.project("a/b/c/d/e/f/g/eighth")
    cache = w.project("node_modules/cache")
    hidden = w.project(".owner-hidden/project")
    stray = w.root / "tutorial"
    stray.mkdir()
    (stray / "example.py").write_text("print('preserved')")
    result = w.run()
    assert result.returncode == 0, result.stdout + result.stderr
    assert (included / ".agents/shield_config.json").exists()
    for path in (excluded, cache, hidden, stray):
        assert not (path / ".agents").exists()


def test_discovery_allowance_refuses_incomplete_scan_before_any_writes(w):
    # Real lazy directory enumeration reaches the fixed production allowance.
    # Metadata/project probes are inert to keep this bound regression cheap.
    for i in range(16385):
        (w.root / f"candidate-{i}").mkdir()
    result = w.functions("""
function Get-Item {
    param($LiteralPath,[switch]$Force,$ErrorAction)
    return [pscustomobject]@{Name=[IO.Path]::GetFileName($LiteralPath);
        FullName=$LiteralPath;Attributes=[IO.FileAttributes]::Directory;LinkType=$null}
}
function Assert-DeploymentPath {param($Path,$Root,$Kind) return $Path}
function Test-Path {param($LiteralPath,$PathType) return $false}
$ErrorActionPreference='Stop'
$null=@(Get-DeploymentProjectFolders $w.root)
[IO.File]::WriteAllText((Join-Path $w.root 'unexpected-write'),'unsafe')
""")
    assert result.returncode != 0
    assert "Incomplete deployment discovery" in result.stderr
    assert not (w.root / "unexpected-write").exists()
    assert snapshot(w.home) == {}


def test_explicit_selected_repo_preserves_existing_user_fields_and_other_repos(w):
    first = w.project("selected", "worktree")
    other = w.project("unselected")
    (first / ".agents").mkdir()
    (first / ".agents/shield_config.json").write_text('{"owner":"keep"}')
    (first / ".agents/mcp_config.json").write_text(
        json.dumps(
            {"mcpServers": {"user-server": {"command": "preserved"}}, "owner": "keep"}
        )
    )
    memory = first / ".agents/memory"
    memory.mkdir()
    legacy = first / ".agents/AGENTS.md"
    legacy.write_bytes(b"legacy user bytes\r\n")
    core = memory / "core_memory.md"
    core.write_bytes(b"existing evolved memory\r\n")
    selection = w.base / "selected.txt"
    selection.write_text(str(first) + "\n")
    before = snapshot(other)
    result = w.run(
        "-RepoListFile",
        selection,
        "-DeployCognitiveMemory",
        "-ContextLimitPercent",
        "35",
        only_new=False,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert snapshot(other) == before and not (other / ".agents").exists()
    config = json.loads((first / ".agents/shield_config.json").read_text())
    assert config["owner"] == "keep" and config["context_limit_percent"] == 35
    binding = json.loads((first / ".agents/mcp_config.json").read_text())
    assert binding["owner"] == "keep" and binding["mcpServers"]["user-server"] == {
        "command": "preserved"
    }
    assert legacy.read_bytes() == b"legacy user bytes\r\n"
    assert core.read_bytes() == b"existing evolved memory\r\n"


def test_user_root_requires_the_current_owner_without_creating_state(w):
    if os.name == "nt":
        # Actual Windows SID/ACL acceptance is a target-OS gate. This tests the
        # production ownership comparison using a fixed foreign ACL result.
        body = """
function Get-Acl {
    param($LiteralPath,$ErrorAction)
    $acl=New-Object PSObject
    $acl | Add-Member ScriptMethod GetOwner {
        param($Type) return @{Value='S-1-5-21-999999'}
    }
    return $acl
}
[void](Assert-DeploymentUserPath (Join-Path $w.home '.anisguard/backups') Directory)
"""
    else:
        # /tmp belongs to root here; only read its metadata, never write there.
        if Path("/tmp").owner() == os.environ.get("USER"):
            pytest.skip("No distinct-owner inert root fixture is available")
        body = (
            "$env:USERPROFILE='/tmp';"
            "[void](Assert-DeploymentUserPath '/tmp/.anisguard/backups' Directory)"
        )
    result = w.functions(body)
    assert result.returncode != 0 and "ownership is unverified" in result.stderr
    assert snapshot(w.home) == {}


def test_bracketed_project_and_home_preserve_preimages_and_user_merges(w):
    original_home = w.home
    w.home = w.base / "home[owner]"
    original_home.rename(w.home)
    w.environment["USERPROFILE"] = str(w.home)
    original_runtime = w.runtime
    w.runtime = w.base / "runtime[owner]"
    original_runtime.rename(w.runtime)
    project = w.project("project[owner]", "worktree")
    (project / ".agents").mkdir()
    managed = project / ".copilotignore"
    managed.write_bytes(
        b"owner rules\r\n# ANISGUARD:COPILOTIGNORE:BEGIN\r\nold/\r\n"
        b"# ANISGUARD:COPILOTIGNORE:END\r\nkeep/\r\n"
    )
    contract = project / "AGENTS.md"
    contract.write_bytes(b"owner contract\r\n")
    ignore = project / ".gitignore"
    ignore.write_bytes(b"owner-private/\r\n")
    binding = project / ".agents/mcp_config.json"
    binding.write_text(
        json.dumps(
            {"owner": "keep", "mcpServers": {"user-server": {"command": "keep"}}}
        )
    )
    before = {p: p.read_bytes() for p in (managed, contract, ignore, binding)}
    result = w.run("-DropCopilotIgnore", "-DeployCognitiveMemory")
    assert result.returncode == 0, result.stdout + result.stderr
    assert "owner rules" in managed.read_text() and "keep/" in managed.read_text()
    assert "owner contract" in contract.read_text()
    assert ignore.read_bytes().startswith(before[ignore])
    merged = json.loads(binding.read_text())
    assert merged["owner"] == "keep"
    assert merged["mcpServers"]["user-server"] == {"command": "keep"}
    assert merged["mcpServers"]["anisguard-memory"]["command"] == str(
        w.runtime / "gem-core.exe"
    )
    log_path = w.home / ".anisguard/backups/deploy-changelog.json"
    log = json.loads(log_path.read_text())
    modifications = {
        entry["relativeFile"]: entry for entry in log if entry["operation"] == "MODIFY"
    }
    for path, payload in before.items():
        relative = str(path.relative_to(project))
        assert relative in modifications
        assert Path(modifications[relative]["backupPath"]).read_bytes() == payload
    assert not any(
        entry["operation"] == "CREATE" and entry["relativeFile"] in modifications
        for entry in log
    )
    # Reapply must read the literal bracketed changelog rather than resetting it.
    previous = len(log)
    second = w.run("-DropCopilotIgnore", only_new=False)
    assert second.returncode == 0, second.stdout + second.stderr
    current = json.loads(log_path.read_text())
    assert len(current) > previous and current[:previous] == log


@pytest.mark.parametrize(
    "historical",
    [
        '[{"timestamp":"2026-10-12T18:00:34.4576220+10:00",'
        '"prior":"2001-01-01T00:00:00.0000000-07:30","unknown":{"keep":[[],true,false]}}]\n',
        '[{"timestamp":"2026-10-12T18:00:34.4576220+10:00",'
        '"prior":"2001-01-01T00:00:00.0000000-07:30",'
        '"":null,"Key":"upper","key":"lower","large":123456789012345678901234567890,'
        '"precision":0.123456789012345678901234567890,"nested":{"items":[[],true,false]},'
        '"escaped":"owner\\\\rules\\nkeep"}]\n',
    ],
    ids=["timestamp_precision_and_offset", "unknown_json_values"],
)
def test_changelog_append_preserves_historical_json_values(w, historical):
    project = w.project("selected")
    target = project / "AGENTS.md"
    target.write_bytes(b"owner bytes")
    log_path = w.home / ".anisguard/backups/deploy-changelog.json"
    log_path.parent.mkdir(parents=True)
    log_path.write_text(historical)
    request = w.base / "backup-request.json"
    request.write_text(json.dumps({"repo": str(project), "path": str(target)}))
    result = w.functions(
        f"$r=Get-Content -LiteralPath '{str(request)}' -Raw | ConvertFrom-Json\n"
        "Backup-AndTrackFile $r.repo $r.path"
    )
    assert result.returncode == 0, result.stdout + result.stderr
    current = log_path.read_text()
    assert current.startswith(historical[: historical.rfind("]")])
    records = json.loads(current)
    assert records[:-1] == json.loads(historical)
    assert records[-1]["operation"] == "MODIFY"
    assert Path(records[-1]["backupPath"]).read_bytes() == b"owner bytes"
    assert target.read_bytes() == b"owner bytes"


@pytest.mark.parametrize(
    "raw",
    [
        '[{"timestamp":"valid"},]',
        '[{"key":1,"\\u006bey":2}]',
        '[{"broken":"\\q"}]',
        '[{"value":NaN}]',
        '[{"trailing":true}] false',
        '{"unknown":"object"}',
    ],
)
def test_invalid_changelog_is_preserved_before_backup(w, raw):
    project = w.project("selected")
    target = project / "AGENTS.md"
    target.write_bytes(b"owner bytes")
    log_path = w.home / ".anisguard/backups/deploy-changelog.json"
    log_path.parent.mkdir(parents=True)
    log_path.write_text(raw)
    request = w.base / "backup-request.json"
    request.write_text(json.dumps({"repo": str(project), "path": str(target)}))
    before = snapshot(w.home)
    result = w.functions(
        f"$r=Get-Content -LiteralPath '{str(request)}' -Raw | ConvertFrom-Json\n"
        "Backup-AndTrackFile $r.repo $r.path"
    )
    assert result.returncode != 0
    assert "Preserved unreadable deployment changelog" in result.stderr
    assert snapshot(w.home) == before
    assert target.read_bytes() == b"owner bytes"
