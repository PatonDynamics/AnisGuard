"""Native launcher checks use a separate virtual display, never the user's GUI."""

import json
import os
import shutil
import subprocess

import pytest

import liaison
from anisguard.liaison import liaison_activity_launch as launch
from anisguard.paths import REPO_ROOT


def test_missing_desktop_is_honest(monkeypatch, tmp_path):
    monkeypatch.delenv("DISPLAY", raising=False)
    with pytest.raises(liaison.LiaisonError, match="No local desktop"):
        launch.show(str(tmp_path))


def test_new_native_window_ready_reuse_and_cleanup(tmp_path):
    if not shutil.which("xvfb-run"):
        pytest.skip("Xvfb is unavailable")
    check = subprocess.run(
        ["/usr/bin/python3", "-c", "import PyQt5"], capture_output=True
    )
    if check.returncode:
        pytest.skip("System PyQt5 is unavailable")
    script = """
import json, sys
from anisguard.liaison import liaison_activity_launch as launch
first = launch.show(sys.argv[1])
process = launch._CHILDREN[sys.argv[1]]
second = launch.show(sys.argv[1])
assert launch._CHILDREN[sys.argv[1]] is process
launch.close_owned_viewers()
print(json.dumps({'first':first,'second':second,'exit':process.poll(),
                  'empty':not launch._CHILDREN}))
"""
    result = subprocess.run(
        ["xvfb-run", "-a", "/usr/bin/python3", "-c", script, str(tmp_path)],
        cwd=REPO_ROOT,
        env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1"},
        capture_output=True,
        text=True,
        timeout=15,
    )
    assert result.returncode == 0, result.stderr
    report = json.loads(result.stdout)
    assert report["first"]["viewer"] == "ready"
    assert report["second"]["viewer"] == "show-requested"
    assert report["exit"] is not None and report["empty"]
    assert list(tmp_path.iterdir()) == []


def test_viewer_survives_backend_exit_and_reopens_without_duplicate(tmp_path):
    if not shutil.which("xvfb-run") or not shutil.which("xwininfo"):
        pytest.skip("Xvfb and xwininfo are required")
    check = subprocess.run(
        ["/usr/bin/python3", "-c", "import PyQt5"], capture_output=True
    )
    if check.returncode:
        pytest.skip("System PyQt5 is unavailable")
    script = """
import json, os, signal, subprocess, sys
from anisguard.liaison import liaison_activity_launch as launch
repo = sys.argv[1]
starter = (
    'import sys; from anisguard.liaison import liaison_activity_launch as l; '
    'l.show(sys.argv[1]); print(l._CHILDREN[sys.argv[1]].pid)'
)
pid = int(subprocess.check_output([sys.executable, '-c', starter, repo]))
try:
    os.kill(pid, 0)
    assert launch.show(repo)['viewer'] == 'show-requested'
    assert not launch._CHILDREN
    windows = subprocess.check_output(['xwininfo', '-root', '-tree'], text=True)
    assert windows.count('"AnisGuard · Liaison activity"') == 1
    print(json.dumps({'reused': True, 'parent_exited': True}))
finally:
    os.killpg(pid, signal.SIGTERM)
"""
    result = subprocess.run(
        ["xvfb-run", "-a", "/usr/bin/python3", "-c", script, str(tmp_path)],
        cwd=REPO_ROOT,
        env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1"},
        capture_output=True,
        text=True,
        timeout=15,
    )
    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout) == {"reused": True, "parent_exited": True}
    assert not list(tmp_path.iterdir())
