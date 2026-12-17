"""Regression checks for the maintained-source Windows compatibility gate."""

import importlib.util
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


def _checker():
    path = ROOT / "scripts" / "check_windows_compat.py"
    spec = importlib.util.spec_from_file_location("check_windows_compat", path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _source_graph():
    from anisguard.core import source_graph

    return source_graph


def test_windows_compatibility_gate():
    """Every existing source/platform contract must still return true."""
    checker = _checker()
    failed = [check.__name__ for check in checker.WINDOWS_COMPAT_CHECKS if not check()]
    assert not failed, f"Windows compatibility failures: {', '.join(failed)}"


def test_source_scan_prunes_history_and_excludes_fixture_strings(tmp_path):
    checker = _checker()
    checker.REPO_ROOT = tmp_path
    source = tmp_path / "current.py"
    source.write_text("import os\nvalue = os.stat('owner').st_uid\n", encoding="utf-8")
    for name in (
        "logs",
        "drafts",
        ".handoffs",
        ".plebalt",
        "release-bundle",
        "test-results",
    ):
        directory = tmp_path / name
        directory.mkdir()
        (directory / "legacy.py").write_text("historical", encoding="utf-8")
    fixtures = tmp_path / "tests"
    fixtures.mkdir()
    (fixtures / "test_fixture.py").write_text("host fixture", encoding="utf-8")

    assert list(checker.repository_paths("*.py")) == [source]
    assert checker.check_stat_uid_gid_usage() is False


def test_uid_checks_preserve_guarded_helpers_and_reject_new_unguarded_callers(tmp_path):
    checker = _checker()
    checker.REPO_ROOT = tmp_path
    source = tmp_path / "state.py"
    guarded = """import os

def _worker(path):
    return path.stat().st_uid

def observer(path):
    if os.name != 'posix':
        return None
    return _worker(path)

def direct(path):
    if hasattr(os, 'getuid') and path.stat().st_uid != os.getuid():
        return None
"""
    source.write_text(guarded, encoding="utf-8")
    assert checker.check_stat_uid_gid_usage() is True
    source.write_text(
        guarded + "\ndef unguarded(path):\n    return _worker(path)\n", encoding="utf-8"
    )
    assert checker.check_stat_uid_gid_usage() is False


def test_uid_checker_follows_platform_refusal_helpers(tmp_path):
    checker = _checker()
    checker.REPO_ROOT = tmp_path
    source = tmp_path / "state.py"
    source.write_text(
        """import os
import sys

def _scope():
    if os.name != 'posix':
        raise RuntimeError('unsupported')

def _linux_only():
    if not sys.platform.startswith('linux'):
        raise RuntimeError('unsupported')

def _worker(path):
    return path.stat().st_uid

def inspect(path):
    _scope()
    _linux_only()
    return _worker(path)
""",
        encoding="utf-8",
    )
    assert checker.check_stat_uid_gid_usage() is True
    source.write_text(
        source.read_text(encoding="utf-8")
        + "\ndef unguarded(path):\n    return _worker(path)\n",
        encoding="utf-8",
    )
    assert checker.check_stat_uid_gid_usage() is False


@pytest.mark.parametrize("windows_location", ("COMMON_FILES", "windows"))
def test_linux_boundary_requires_runtime_to_stay_out_of_windows_package(
    tmp_path, windows_location
):
    checker = _checker()
    checker.REPO_ROOT = tmp_path
    checker.LINUX_RUNTIME_SOURCES = {"station.py": "test boundary"}
    (tmp_path / "scripts").mkdir()
    source = tmp_path / "station.py"
    source.write_text(
        "import os\nvalue = os.stat('state').st_uid\n"
        'os.rename("previous", "next")\npath="/tmp/state"\n'
        'configuration = "/etc/service"\n',
        encoding="utf-8",
    )
    checks = (
        checker.check_stat_uid_gid_usage,
        checker.check_posix_absolute_paths,
        checker.check_hardcoded_tmp_usage,
        checker.check_os_rename_overwrites,
    )
    package = tmp_path / "scripts" / "package_release.py"
    assert not any(check() for check in checks)
    package.write_text(
        'COMMON_FILES = ("server.py",)\n'
        'PLATFORM_FILES = {"linux": ("station.py",), "windows": ()}\n',
        encoding="utf-8",
    )
    assert all(check() for check in checks)
    common = ("server.py", "station.py") if windows_location == "COMMON_FILES" else ()
    windows = ("station.py",) if windows_location == "windows" else ()
    package.write_text(
        f"COMMON_FILES = {common!r}\n"
        f"PLATFORM_FILES = {{'linux': ('station.py',), 'windows': {windows!r}}}\n",
        encoding="utf-8",
    )
    assert not any(check() for check in checks)


@pytest.mark.parametrize("route", ["/api/editor-live", "/api/presence"])
def test_route_contract_detects_a_removed_windows_dispatcher(tmp_path, route):
    import shutil

    checker = _checker()
    checker.REPO_ROOT = tmp_path
    (tmp_path / "ui").mkdir()
    (tmp_path / "ui/app.js").write_bytes((ROOT / "ui/app.js").read_bytes())
    if (ROOT / "ui/modules").is_dir():
        shutil.copytree(ROOT / "ui/modules", tmp_path / "ui/modules")
    (tmp_path / "server.py").write_bytes((ROOT / "server.py").read_bytes())
    windows = (ROOT / "server.ps1").read_text(encoding="utf-8")
    (tmp_path / "server.ps1").write_text(windows, encoding="utf-8")
    assert checker.check_frontend_backend_route_contract() is True
    (tmp_path / "server.ps1").write_text(
        windows.replace(route, "/api/removed-fixture"), encoding="utf-8"
    )
    assert checker.check_frontend_backend_route_contract() is False


def test_route_inventory_normalizes_templates_and_keeps_dynamic_prefixes():
    checker = _checker()
    routes = checker._frontend_api_routes(
        'fetch("/api/identity"); '
        'fetch(`/api/antigravity-cli${operation ? `/${operation}` : ""}`); '
        "fetch(`/api/runtime/${action}`); "
        "fetch(`/api/live-settings?dir=${encodeURIComponent(dir)}`); "
        'fetch("/api/undo/preview");'
    )
    assert routes == {
        "/api/identity",
        "/api/antigravity-cli",
        "/api/runtime/preview",
        "/api/runtime/apply",
        "/api/runtime/reverse",
        "/api/runtime/reverse-preview",
        "/api/live-settings",
        "/api/undo/preview",
    }


def test_source_graph_reports_windows_as_an_unqualified_boundary(monkeypatch):
    source_graph = _source_graph()
    monkeypatch.setattr(source_graph.os, "name", "nt")
    calls = (
        lambda: source_graph.inspect("/tmp/project"),
        lambda: source_graph.analyze("/tmp/project"),
        lambda: source_graph.read_source("/tmp/project", "main.py", "0" * 64),
    )
    for call in calls:
        with pytest.raises(source_graph.SourceGraphError) as error:
            call()
        assert error.value.http_status == 501
        assert "Windows access is not qualified" in str(error.value)


@pytest.mark.parametrize(
    "finder",
    [
        'path.glob("*.sh")',
        'path.rglob("scripts/*.ps1")',
        'path.glob(pattern="Missing.ps1")',
        'glob.glob(pathname="*.sh")',
    ],
)
def test_script_reference_scan_distinguishes_literal_finder_patterns(tmp_path, finder):
    checker = _checker()
    checker.REPO_ROOT = tmp_path
    (tmp_path / "app.py").write_text(f"{finder}\n", encoding="utf-8")
    assert checker.check_missing_referenced_scripts() is True


@pytest.mark.parametrize("missing", ["Missing.ps1", "*.sh"])
def test_script_reference_scan_still_refuses_missing_literal_programs(
    tmp_path, capsys, missing
):
    checker = _checker()
    checker.REPO_ROOT = tmp_path
    # A finder pattern elsewhere cannot hide an equal concrete program literal.
    (tmp_path / "app.py").write_text(
        f'path.rglob("{missing}")\nsubprocess.run(["{missing}"])\n',
        encoding="utf-8",
    )
    assert checker.check_missing_referenced_scripts() is False
    assert missing in capsys.readouterr().out


def test_pattern_mask_uses_utf8_ast_offsets_and_retains_other_script_arguments(
    tmp_path,
):
    checker = _checker()
    checker.REPO_ROOT = tmp_path
    (tmp_path / "app.py").write_text(
        'label="🐍"; path.glob("*.sh"); subprocess.run(["Known.sh"])\n',
        encoding="utf-8",
    )
    (tmp_path / "Known.sh").write_text("#!/bin/sh\n", encoding="utf-8")
    assert checker.check_missing_referenced_scripts() is True
    (tmp_path / "app.py").write_text(
        'path.glob(subprocess.check_output(["Missing.sh"]))\n', encoding="utf-8"
    )
    assert checker.check_missing_referenced_scripts() is False


def test_script_reference_scan_fails_closed_on_unparseable_source(tmp_path):
    checker = _checker()
    checker.REPO_ROOT = tmp_path
    (tmp_path / "app.py").write_text('path.glob("*.sh"\n', encoding="utf-8")
    assert checker.check_missing_referenced_scripts() is False


@pytest.mark.parametrize(
    "unportable_use",
    [
        'open("/dev/null")',
        'subprocess.run("program >/dev/null", shell=True)',
        'difflib.unified_diff([], [], fromfile=open("/dev/null").read())',
        'difflib.unified_diff(["/dev/null"], [], fromfile="/dev/null")',
        "difflib.unified_diff([], [], "
        'fromfile="/dev/null" if Path("/dev/null").exists() else "a/file")',
        'other.unified_diff([], [], fromfile="/dev/null")',
    ],
)
def test_null_device_check_exempts_only_unified_diff_file_labels(
    tmp_path, unportable_use
):
    checker = _checker()
    checker.REPO_ROOT = tmp_path
    source = tmp_path / "current.py"
    portable = """import difflib, subprocess
subprocess.run(["program"], stdout=subprocess.DEVNULL)
name = "🐍"; difflib.unified_diff([], [], fromfile=name if exists else "/dev/null")
difflib.unified_diff([], [], "a/file", "/dev/null")
"""
    source.write_text(portable, encoding="utf-8")
    assert checker.check_dev_null_redirection() is True
    source.write_text(portable + unportable_use + "\n", encoding="utf-8")
    assert checker.check_dev_null_redirection() is False


if __name__ == "__main__":
    _checker().main()
