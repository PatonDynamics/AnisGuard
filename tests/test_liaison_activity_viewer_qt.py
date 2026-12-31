"""Native widget QA with synthetic snapshots; no user's desktop or jobs."""

import os
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest

pytest.importorskip("PyQt5")
from PyQt5 import QtCore, QtTest, QtWidgets

from anisguard.liaison import liaison_activity_viewer as viewer
from anisguard.paths import REPO_ROOT


def test_widget_controls_and_readonly_snapshot(monkeypatch, tmp_path):
    monkeypatch.setattr(QtCore.QProcess, "start", lambda *args: None)
    monkeypatch.setattr(
        QtWidgets.QSystemTrayIcon, "isSystemTrayAvailable", lambda: False
    )
    applications = []
    monkeypatch.setattr(
        QtWidgets.QApplication, "exec_", lambda self: applications.append(self) or 0
    )
    assert viewer.run_gui([str(tmp_path)]) == 0
    app = QtWidgets.QApplication.instance()
    window = app.activity_window
    try:
        window.timer.stop()
        window.deadline.stop()
        row = {
            "provider": "codex",
            "state": "reconciliation-required",
            "source": "Direct journal",
            "task": "closed-approval-fix",
            "lead": "peerworkstation",
            "model": "gpt-6.1-sol",
            "request": "review-a",
        }
        window.snapshots = {
            str(tmp_path): {
                "name": "workspace-shield",
                "repo": str(tmp_path),
                "observed_at": "2026-11-13T04:00:00Z",
                "station_active": False,
                "rows": [row] * 24,
                "events": [],
                "errors": [],
            }
        }
        window.render()
        app.processEvents()
        assert "Recorded: Codex" in window.summary.text()
        assert window.windowFlags() & QtCore.Qt.WindowStaysOnTopHint
        assert window.testAttribute(QtCore.Qt.WA_ShowWithoutActivating)
        assert not window.panel.isVisible()
        assert window.auto.isEnabled()
        assert window.windowFlags() & QtCore.Qt.WindowMinimizeButtonHint
        QtTest.QTest.mouseClick(window.minimize_button, QtCore.Qt.LeftButton)
        assert window.isMinimized()
        window.show_activity()
        assert not window.isMinimized()
        QtTest.QTest.mouseClick(window.expand_button, QtCore.Qt.LeftButton)
        app.processEvents()
        assert window.panel.isVisible()
        assert window.details.isReadOnly()
        assert "not a live heartbeat" in window.details.toPlainText()
        window.details.setFocus()
        QtTest.QTest.keyClick(
            window.details, QtCore.Qt.Key_End, QtCore.Qt.ControlModifier
        )
        app.processEvents()
        assert window.details.verticalScrollBar().value() > 0
        QtTest.QTest.keyClick(
            window.details, QtCore.Qt.Key_Home, QtCore.Qt.ControlModifier
        )
        assert window.details.verticalScrollBar().value() == 0
        evidence = os.environ.get("LIAISON_VIEWER_QA_DIR")
        if evidence:
            directory = Path(evidence)
            directory.mkdir(parents=True, exist_ok=True)
            window.grab().save(str(directory / "viewer-expanded.png"))
        QtTest.QTest.mouseClick(window.expand_button, QtCore.Qt.LeftButton)
        app.processEvents()
        assert not window.panel.isVisible()
        if evidence:
            window.grab().save(str(directory / "viewer-strip.png"))
        # Repeated expansion and short-window keyboard navigation remain usable.
        window.toggle_details()
        window.resize(430, 330)
        app.processEvents()
        assert window.details.verticalScrollBar().maximum() > 0
        QtTest.QTest.keyClick(window.details, QtCore.Qt.Key_Tab)
        assert app.focusWidget() is not None
    finally:
        window.pending = ["must-not-start"]
        window.close()
        assert window.closing and window.pending == []
        window.next_repo()
        assert window.pending == []
        app.processEvents()


def test_real_snapshot_subprocess_completes(tmp_path):
    import subprocess
    import sys

    script = """
import sys
from PyQt5 import QtCore, QtWidgets
import liaison_activity_viewer as viewer
original = QtWidgets.QApplication.exec_
def checked_exec(app):
    def check():
        w = app.activity_window
        if w.snapshots and w.process is None:
            snapshot = w.snapshots[sys.argv[1]]
            assert snapshot['rows'] == []
            assert snapshot['errors'] == []
            print('SNAPSHOT_VERIFIED', flush=True)
            w.close()
        else:
            QtCore.QTimer.singleShot(50, check)
    QtCore.QTimer.singleShot(50, check)
    QtCore.QTimer.singleShot(5000, app.quit)
    return original()
QtWidgets.QApplication.exec_ = checked_exec
viewer.run_gui([sys.argv[1]])
"""
    done = subprocess.run(
        [sys.executable, "-c", script, str(tmp_path)],
        cwd=REPO_ROOT,
        env={
            **os.environ,
            "QT_QPA_PLATFORM": "offscreen",
            "PYTHONDONTWRITEBYTECODE": "1",
        },
        capture_output=True,
        text=True,
        timeout=10,
    )
    assert done.returncode == 0, done.stderr
    assert "SNAPSHOT_VERIFIED" in done.stdout
    assert list(tmp_path.iterdir()) == []
