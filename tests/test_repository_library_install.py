"""Selected-project installer tests for the repository-library mode choice."""

import json
import os
import shutil
import subprocess
from pathlib import Path

import pytest

from scripts import package_release

ROOT = Path(__file__).resolve().parents[1]


def _selected_repo(tmp_path):
    target = tmp_path / "selected-workspaces"
    repo = target / "project with spaces"
    (repo / ".git").mkdir(parents=True)
    (repo / ".agents").mkdir()
    (repo / ".agents/shield_config.json").write_text(
        json.dumps({"owner_note": "keep me", "repository_library_mode": "off"}),
        encoding="utf-8",
    )
    selected = tmp_path / "selected-repositories.txt"
    selected.write_text(str(repo) + "\n", encoding="utf-8")
    return target, repo, selected


def test_linux_deployer_sets_library_mode_only_on_the_selected_repo(tmp_path):
    target, repo, selected = _selected_repo(tmp_path)
    user_home = tmp_path / "user-home"
    user_home.mkdir()
    env = os.environ.copy()
    env.update(
        HOME=str(user_home),
        ANISGUARD_USER_HOME=str(user_home),
        GIT_CONFIG_NOSYSTEM="1",
    )
    result = subprocess.run(
        [
            "bash",
            str(ROOT / "scripts" / "linux" / "Deploy-Shield.sh"),
            "-t",
            str(target),
            "-n",
            "-r",
            str(selected),
            "-L",
            "auto",
        ],
        cwd=ROOT,
        env=env,
        text=True,
        capture_output=True,
        timeout=45,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    config = json.loads(
        (repo / ".agents/shield_config.json").read_text(encoding="utf-8")
    )
    assert config["repository_library_mode"] == "auto"
    assert config["owner_note"] == "keep me"
    assert not (target / ".agents/shield_config.json").exists()


@pytest.mark.skipif(
    shutil.which("pwsh") is None and shutil.which("powershell") is None,
    reason="PowerShell runtime is not installed in this test environment",
)
def test_windows_deployer_sets_mode_for_exact_selected_repo_in_noninteractive_run(
    tmp_path,
):
    target, repo, selected = _selected_repo(tmp_path)
    user_home = tmp_path / "user-home"
    user_home.mkdir()
    shell = shutil.which("pwsh") or shutil.which("powershell")
    result = subprocess.run(
        [
            shell,
            "-NoLogo",
            "-NoProfile",
            "-File",
            str(ROOT / "scripts" / "windows" / "Deploy-Shield.ps1"),
            "-TargetDirectory",
            str(target),
            "-RepoListFile",
            str(selected),
            "-NonInteractive",
            "-RepositoryLibraryMode",
            "manual",
        ],
        cwd=ROOT,
        env={**os.environ, "USERPROFILE": str(user_home), "HOME": str(user_home)},
        text=True,
        capture_output=True,
        timeout=60,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    config = json.loads(
        (repo / ".agents/shield_config.json").read_text(encoding="utf-8")
    )
    assert config["repository_library_mode"] == "manual"
    assert config["owner_note"] == "keep me"


def test_release_allowlist_contains_library_runtime_modules():
    for relative in (
        "anisguard/core/repository_library.py",
        "anisguard/core/repository_library_controls.py",
        "repository_library_mcp.py",
    ):
        assert relative in package_release.COMMON_FILES


def test_release_refuses_native_with_prior_capabilities_but_no_library_tools(tmp_path):
    library_markers = (
        b"repository_library_inspect",
        b"get_repository_dossier",
        b"query_repository_library",
        b"record_repository_library_usage",
    )
    binary = tmp_path / "prior-native"
    binary.write_bytes(
        b"\0".join(
            value
            for value in package_release.NATIVE_CURRENT_MARKERS
            if value not in library_markers
        )
    )
    with pytest.raises(SystemExit) as caught:
        package_release.require_current_native_capabilities(binary)
    for marker in library_markers:
        assert marker.decode() in str(caught.value)
