"""Legacy detector imports share the maintained server implementation."""

import inspect
import os
import subprocess
import sys
from pathlib import Path

import pytest

import project_detector
import server

EXPORTS = (
    "PROJECT_MANIFEST_FILES",
    "EXCLUDED_DIR_NAMES",
    "SYSTEM_SKIP_NAMES",
    "_UNIX_SYSTEM_ROOTS",
    "_MIN_PATH_DEPTH",
    "_validate_manual_target",
    "ProjectScan",
    "detect_projects",
    "os",
    "time",
)


def test_legacy_exports_resolve_to_canonical_server_objects():
    for name in EXPORTS:
        assert getattr(project_detector, name) is getattr(server, name)
    assert set(EXPORTS) <= set(dir(project_detector))
    assert inspect.signature(project_detector.detect_projects) == inspect.signature(
        server.detect_projects
    )
    with pytest.raises(AttributeError, match="not_a_detector_export"):
        _ = project_detector.not_a_detector_export


def test_target_validation_rejects_the_explicit_user_home(tmp_path, monkeypatch):
    selected_home = tmp_path / "selected home"
    selected_home.mkdir()
    monkeypatch.setenv("ANISGUARD_USER_HOME", str(selected_home))
    assert selected_home != Path(os.path.expanduser("~"))
    ok, reason = project_detector._validate_manual_target(str(selected_home))
    assert ok is False
    assert "home directory" in reason
    project = selected_home / "working project"
    project.mkdir()
    assert project_detector._validate_manual_target(str(project)) == (True, "")


def test_legacy_scan_keeps_results_metadata_and_bounds(tmp_path):
    project = tmp_path / "project"
    project.mkdir()
    (project / "package.json").write_text("{}")
    ignored = tmp_path / "node_modules" / "not a project"
    ignored.mkdir(parents=True)
    (ignored / "package.json").write_text("{}")
    result = project_detector.detect_projects(str(tmp_path))
    assert isinstance(result, project_detector.ProjectScan)
    assert result == [{"path": str(project), "reason": "package.json"}]
    assert result.scanned_directories >= 1
    assert result.truncated is False
    assert project_detector.detect_projects(str(tmp_path), max_depth=0) == []
    bounded = project_detector.detect_projects(str(tmp_path), max_directories=0)
    assert bounded == [] and bounded.truncated is True


def test_import_and_dir_alone_do_not_load_the_backend(tmp_path):
    root = str(Path(__file__).resolve().parents[1])
    code = (
        "import sys; sys.path.insert(0, sys.argv[1]); "
        "import project_detector; "
        "assert 'server' not in sys.modules; "
        "assert 'detect_projects' in dir(project_detector); "
        "assert 'server' not in sys.modules"
    )
    completed = subprocess.run(
        [sys.executable, "-I", "-c", code, root],
        cwd=tmp_path,
        capture_output=True,
        text=True,
        timeout=10,
    )
    assert completed.returncode == 0, completed.stderr
