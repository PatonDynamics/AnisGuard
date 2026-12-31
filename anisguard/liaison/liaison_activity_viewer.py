"""Read-only local Liaison activity strip. No provider calls or job controls.

Run with explicit --repo paths. --auto-show watches active station work;
closing/hiding this window never cancels work. Raw briefs, answers, approval
commands and credentials are deliberately excluded from the display projection.
"""

from __future__ import annotations

import argparse
import importlib
import json
import os
import re
import socket
import sys
from datetime import datetime, timezone
from pathlib import Path

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

import liaison  # noqa: E402
from anisguard.liaison.liaison_activity_launch import (  # noqa: E402
    owned_peer,
    reserve_viewer_slot,
    viewer_address,
)

MAX_ROWS = 24
MAX_BYTES = 128 * 1024
PROVIDERS = {
    "codex": "liaison_host",
    "antigravity": "liaison_antigravity",
    "peerworkstation": "liaison_peerworkstation",
}
_LIAISON_MODULES = {
    "liaison_station": "anisguard.liaison.liaison_station",
    "liaison_host": "anisguard.liaison.liaison_host",
    "liaison_antigravity": "anisguard.liaison.liaison_antigravity",
    "liaison_peerworkstation": "anisguard.liaison.liaison_peerworkstation",
}
LABELS = {
    "codex": "Codex",
    "antigravity": "Antigravity",
    "peerworkstation": "Peer Workstation",
}
TOKEN = re.compile(r"^[a-zA-Z0-9_.:@/+ -]{1,120}$")
STATES = {
    "armed",
    "working",
    "paused",
    "needs-reconciliation",
    "reconciling",
    "awaiting-review",
    "completed",
    "needs-work",
    "failed",
    "stopping",
    "stop-unconfirmed",
    "stopped",
    "expired",
    "reserved",
    "uncertain",
    "cancelled",
    "prepared",
    "running",
    "awaiting-approval",
    "reconciliation-required",
    "dispatching",
    "sent-uncertain",
    "cancel-requested",
    "pending",
}
WORK_STATES = {"working", "reconciling", "stopping"}
TERMINAL_STATES = {"completed", "cancelled", "failed", "stopped", "expired"}
RECOVERY_STATES = {
    "needs-reconciliation",
    "reconciliation-required",
    "stop-unconfirmed",
    "uncertain",
}


def token(value):
    """Do not render control codes, markup or arbitrary structured data."""
    return value if isinstance(value, str) and TOKEN.fullmatch(value) else "unverified"


def state_label(value):
    return value if value in STATES else "unknown"


def station_attention_flags(row):
    """Return active attention flags from a public station worker row."""
    state = row["state"]
    flags = {}
    if (
        row.get("approval_pending") is True
        or row.get("approval_available") is True
        or state == "awaiting-approval"
    ):
        flags["approval_pending"] = True
    if state in RECOVERY_STATES or row.get("objective_state") in RECOVERY_STATES:
        flags["recovery_required"] = True
    if row.get("review_pending") is True:
        flags["review_pending"] = True
    return flags


def _reader(module, repo):
    return importlib.import_module(_LIAISON_MODULES.get(module, module)).inspect(repo)


def circuit_audit_summary(audit):
    if not isinstance(audit, dict) or audit.get("status") not in {
        "PASS",
        "APPROVED",
        "TRIPPED",
        "UNKNOWN",
    }:
        return None
    states = {
        row.get("gate"): row.get("status")
        for row in audit.get("gates", [])
        if isinstance(row, dict) and type(row.get("gate")) is int
    }
    return {
        "status": audit["status"],
        "gates": [
            states.get(gate)
            if states.get(gate) in {"pass", "fail", "unknown"}
            else "unknown"
            for gate in range(1, 5)
        ],
    }


def _append_station_objective(objective, active, rows, working_objectives):
    objective_id = token(objective.get("objective_id"))
    execution_state = objective.get("execution_state", objective.get("state"))
    if active and execution_state in WORK_STATES:
        working_objectives.append(objective_id)
    objective_state = objective.get("state")
    for worker in objective.get("workers", []):
        host_state = worker.get("host_state")
        state = worker.get("state")
        if (
            host_state is None
            and state == "pending"
            and objective_state in {"paused", "stopped", "expired"}
        ):
            state = objective_state
        rows.append(
            {
                "source": "Station",
                "provider": token(worker.get("execution_provider")),
                "task": token(worker.get("task_id")),
                "request": token(worker.get("request_id")),
                "state": state_label(host_state or state),
                "model": token(worker.get("model")),
                "lead": token(worker.get("lead")),
                "at": "",
                "objective": objective_id,
                "objective_state": state_label(objective_state),
                "approval_pending": worker.get("approval_pending") is True,
                "approval_available": isinstance(worker.get("approval"), dict),
                "review_pending": worker.get("review_pending") is True,
                "circuit_audit": circuit_audit_summary(worker.get("circuit_audit")),
                "circuit_audit_ready": bool(
                    worker.get("review_pending")
                    and worker.get("execution_provider") == "codex"
                    and worker.get("circuit_test_paths")
                ),
            }
        )


def _append_direct_rows(provider, records, seen, rows):
    for record in records[-MAX_ROWS:]:
        env = record.get("envelope", {})
        request = token(env.get("request_id", record.get("request_id")))
        if (provider, request) in seen:
            continue
        rows.append(
            {
                "source": "Direct journal",
                "provider": provider,
                "task": token(env.get("task_id")),
                "request": request,
                "state": state_label(record.get("state")),
                "model": token(env.get("model")),
                "lead": token(env.get("lead")),
                "at": token(record.get("updated_at", record.get("created_at"))),
                "objective": "—",
            }
        )


def collect_snapshot(repo, reader=_reader, *, station_only=False):
    """Build an allow-listed public projection. Read operations only."""
    root = Path(repo).resolve(strict=True)
    if not root.is_dir():
        raise ValueError("Repository must be a directory")
    rows, events, errors = [], [], []
    source_omissions = 0
    event_omissions = 0
    active = False
    working_objectives = []
    try:
        station = reader("liaison_station", root)
        if station.get("repo_scope") != str(root):
            raise ValueError("Scope mismatch")
        active = station.get("worker_active") is True
        for objective in station.get("objectives", []):
            _append_station_objective(objective, active, rows, working_objectives)
        event_omissions = station.get("events_omitted", 0) + max(
            0, len(station.get("events", [])) - MAX_ROWS
        )
        for event in station.get("events", [])[-MAX_ROWS:]:
            events.append(
                {
                    "at": token(event.get("at")),
                    "event": token(event.get("event")),
                    "objective": token(event.get("objective_id")),
                    "request": (
                        token(event["request_id"]) if event.get("request_id") else None
                    ),
                }
            )
    except (OSError, ValueError, RuntimeError):
        errors.append("Station unavailable; activity cannot be verified")
        working_objectives = None
    seen = {(row["provider"], row["request"]) for row in rows}
    for provider, module in () if station_only else PROVIDERS.items():
        try:
            packet = reader(module, root)
            if packet.get("repo_scope") != str(root):
                raise ValueError("Scope mismatch")
            records = packet.get("records", [])
            records = sorted(records, key=lambda row: str(row.get("updated_at", "")))
            source_omissions += max(0, len(records) - MAX_ROWS)
            _append_direct_rows(provider, records, seen, rows)
        except (OSError, ValueError, RuntimeError):
            errors.append(f"{LABELS[provider]} journal unavailable")
    rows.sort(
        key=lambda row: (
            station_only and bool(station_attention_flags(row)),
            bool(row.get("approval_available") or row.get("review_pending")),
            row["state"] not in TERMINAL_STATES,
            active
            and row["source"] == "Station"
            and row["state"] not in TERMINAL_STATES,
            row["at"],
        ),
        reverse=True,
    )
    omitted = source_omissions + max(0, len(rows) - MAX_ROWS)
    return {
        "repo": str(root),
        "name": root.name,
        "observed_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "station_active": active,
        "working_objectives": working_objectives,
        "rows": rows[:MAX_ROWS],
        "events": events,
        "errors": errors,
        "omitted": omitted,
        "events_omitted": event_omissions,
    }


class AutoVisibility:
    """Manual hide wins until the next observed start of station work."""

    def __init__(self, enabled=False):
        self.enabled = enabled
        self.previous = {}

    def observe(self, observations):
        # An already observed objective stays suppressed if the user hides the view.
        started = False
        for repo, objectives in observations.items():
            if objectives is None:
                continue
            current = set(objectives)
            started |= bool(current - self.previous.get(repo, set()))
            self.previous[repo] = current
        return self.enabled and started


def _activity_summary(snapshots):
    active = any(s.get("station_active") for s in snapshots)
    rows = [r for snap in snapshots for r in snap.get("rows", [])]
    error = any(s.get("errors") for s in snapshots)
    pending = [
        r for r in rows if r.get("review_pending") or r["state"] not in TERMINAL_STATES
    ]
    pending.sort(
        key=lambda row: bool(
            row.get("approval_available") or row.get("review_pending")
        ),
        reverse=True,
    )
    if error:
        summary = "Partial / unavailable — details"
    elif pending:
        row = pending[0]
        provider = LABELS.get(row["provider"], "Unverified")
        state = row["state"]
        if row.get("approval_available"):
            state = "approval available"
        elif row.get("review_pending"):
            state = "review requested"
        summary = f"Recorded: {provider} · {state} · {row['task']}"
    else:
        status = "worker running" if active else "worker idle"
        summary = f"Station {status} · {len(rows)} recorded jobs"
    return summary


def _snapshot_lines(snap):
    lines = [
        snap["name"],
        snap["repo"],
        "Observed: " + snap["observed_at"],
    ]
    lines += snap.get("errors", [])
    for row in snap.get("rows", []):
        name = LABELS.get(row["provider"], "Unverified provider")
        lines += [
            f"  {name} · {row['state']} · {row['source']}",
            f"  Task {row['task']} · Lead {row['lead']}",
            f"  Requested {row['model']} · Request {row['request']}",
        ]
        if row.get("approval_available"):
            lines.append("  Approval available in Liaison station.")
        if row.get("review_pending"):
            lines.append("  Review requested in Liaison station.")
    if not snap.get("rows"):
        lines.append("  No recorded jobs in the available sources.")
    if snap.get("omitted"):
        lines.append(f"  {snap['omitted']} additional rows omitted.")
    if snap.get("events"):
        lines.append("Station lifecycle:")
        lines += [
            f"  {e['at']} · {e['event']} · {e['objective']}"
            + (f" · {e['request']}" if e.get("request") else "")
            for e in snap["events"]
        ]
    if snap.get("events_omitted"):
        lines.append(f"  {snap['events_omitted']} earlier station events omitted.")
    lines.append("")
    return lines


def _activity_details(snapshots):
    lines = [
        "LOCAL RECORDS — not a view into proprietary app chats",
        "Requested model ≠ verified execution model.",
        "Status is a journal record, not a live heartbeat.",
        "No prompts, answers, private reasoning or credentials shown.",
        "",
    ]
    for snap in snapshots:
        lines.extend(_snapshot_lines(snap))
    return "\n".join(lines)


class _ActivityWindow:
    """Activity view behavior bound to QWidget when Qt is available."""

    def __init__(self, repos, auto_show, qt_core, qt_widgets):
        super().__init__()
        self._repos = repos
        self._qt_core = qt_core
        self._qt_widgets = qt_widgets
        self.setWindowTitle("AnisGuard · Liaison activity")
        self.setWindowFlags(
            self._qt_core.Qt.Window
            | self._qt_core.Qt.WindowStaysOnTopHint
            | self._qt_core.Qt.WindowMinimizeButtonHint
            | self._qt_core.Qt.WindowCloseButtonHint
        )
        self.setAttribute(self._qt_core.Qt.WA_ShowWithoutActivating)
        self.setMinimumWidth(400)
        self.visibility = AutoVisibility(auto_show)
        self.snapshots = {}
        self.pending = []
        self.process = None
        self.expanded = False
        self.closing = False
        self._apply_theme()
        self._build_controls(auto_show)
        self._attach_tray()
        self.timer = self._qt_core.QTimer(self)
        self.timer.timeout.connect(self.refresh)
        self.timer.start(5000)
        self.deadline = self._qt_core.QTimer(self)
        self.deadline.setSingleShot(True)
        self.deadline.timeout.connect(self.timeout)
        screen = self._qt_widgets.QApplication.primaryScreen().availableGeometry()
        self.resize(490, 82)
        self.move(max(screen.left(), screen.right() - 510), screen.top() + 20)
        if auto_show:
            self.showMinimized()
        else:
            self.show()
        self.refresh()

    def _apply_theme(self):
        from anisguard.paths import REPO_ROOT

        tokens = (REPO_ROOT / "ui/theme-tokens.css").read_text()
        colors = dict(re.findall(r"--([\w-]+):\s*(#[0-9a-fA-F]{6});", tokens))
        stylesheet = """
                QWidget { background:var(--bg-1); color:var(--text-1);
                    font:10pt 'Sans'; }
                QLabel#brand { color:var(--accent); font-weight:bold; }
                QLabel#note { color:var(--text-2); font-size:9pt; }
                QPushButton { background:var(--steel-2);
                    border:1px solid var(--steel-1);
                    border-radius:6px; padding:5px 9px; }
                QPushButton:focus { border:1px solid var(--accent); }
                QPushButton:hover { background:var(--steel-1); }
                QPlainTextEdit { background:var(--bg-0);
                    border:1px solid var(--steel-1);
                    border-radius:8px; padding:8px; font:9pt 'Monospace'; }
            """
        self.setStyleSheet(
            re.sub(r"var\(--([\w-]+)\)", lambda match: colors[match[1]], stylesheet)
        )

    def _build_controls(self, auto_show):
        layout = self._qt_widgets.QVBoxLayout(self)
        layout.setContentsMargins(12, 9, 12, 9)
        header = self._qt_widgets.QHBoxLayout()
        brand = self._qt_widgets.QLabel("LIAISON")
        brand.setObjectName("brand")
        self.summary = self._qt_widgets.QLabel("Checking local records…")
        self.summary.setTextFormat(self._qt_core.Qt.PlainText)
        self.summary.setMinimumWidth(120)
        self.summary.setSizePolicy(
            self._qt_widgets.QSizePolicy.Ignored, self._qt_widgets.QSizePolicy.Preferred
        )
        header.addWidget(brand)
        header.addWidget(self.summary, 1)
        self.expand_button = self._qt_widgets.QPushButton("Details")
        self.expand_button.clicked.connect(self.toggle_details)
        header.addWidget(self.expand_button)
        self.minimize_button = self._qt_widgets.QPushButton("Minimize")
        self.minimize_button.clicked.connect(self.showMinimized)
        header.addWidget(self.minimize_button)
        layout.addLayout(header)
        self.note = self._qt_widgets.QLabel(
            "Read-only · close this viewer without stopping jobs"
        )
        self.note.setObjectName("note")
        self.note.setWordWrap(True)
        layout.addWidget(self.note)
        self.panel = self._qt_widgets.QWidget()
        panel_layout = self._qt_widgets.QVBoxLayout(self.panel)
        panel_layout.setContentsMargins(0, 6, 0, 0)
        self.details = self._qt_widgets.QPlainTextEdit()
        self.details.setReadOnly(True)
        self.details.setTextInteractionFlags(
            self._qt_core.Qt.TextSelectableByMouse
            | self._qt_core.Qt.TextSelectableByKeyboard
        )
        self.details.setAccessibleName("Verified local Liaison activity")
        self.details.setMinimumHeight(200)
        panel_layout.addWidget(self.details)
        self.auto = self._qt_widgets.QCheckBox("Show when the station starts work")
        self.auto.setChecked(auto_show)
        self.auto.toggled.connect(self.set_auto)
        panel_layout.addWidget(self.auto)
        controls = self._qt_widgets.QHBoxLayout()
        refresh = self._qt_widgets.QPushButton("Refresh")
        refresh.clicked.connect(self.refresh)
        controls.addWidget(refresh)
        self.hide_button = self._qt_widgets.QPushButton("Hide to tray")
        self.hide_button.clicked.connect(self.hide_view)
        controls.addWidget(self.hide_button)
        quit_button = self._qt_widgets.QPushButton("Close viewer")
        quit_button.clicked.connect(self.close)
        controls.addWidget(quit_button)
        panel_layout.addLayout(controls)
        layout.addWidget(self.panel)
        self.panel.hide()

    def _attach_tray(self):
        self.tray = None
        if self._qt_widgets.QSystemTrayIcon.isSystemTrayAvailable():
            icon = self.style().standardIcon(self._qt_widgets.QStyle.SP_ComputerIcon)
            self.tray = self._qt_widgets.QSystemTrayIcon(icon, self)
            self.tray.setToolTip("Liaison activity · read-only")
            menu = self._qt_widgets.QMenu(self)
            menu.addAction("Show activity", self.show_activity)
            menu.addAction("Hide activity", self.hide_view)
            menu.addAction("Close viewer", self.close)
            self.tray.setContextMenu(menu)
            self.tray.activated.connect(
                lambda reason: (
                    self.show_activity()
                    if reason == self._qt_widgets.QSystemTrayIcon.Trigger
                    else None
                )
            )
            self.tray.show()
        else:
            self.hide_button.setEnabled(False)
            self.note.setText("Minimize to the taskbar while Liaison runs")

    def toggle_details(self):
        self.expanded = not self.expanded
        self.panel.setVisible(self.expanded)
        self.expand_button.setText("Less" if self.expanded else "Details")
        self.resize(620 if self.expanded else 490, 450 if self.expanded else 82)
        self.layout().activate()
        self.resize(620 if self.expanded else 490, 450 if self.expanded else 82)

    def set_auto(self, enabled):
        self.visibility.enabled = enabled

    def hide_view(self):
        if self.tray is not None:
            self.hide()

    def refresh(self):
        if self.closing or self.process is not None:
            return
        self.pending = list(self._repos)
        self.next_repo()

    def next_repo(self):
        if self.closing:
            return
        if not self.pending:
            self.render()
            return
        repo = self.pending.pop(0)
        process = self._qt_core.QProcess(self)
        self.process = process
        self.current_repo = repo
        self.buffer = bytearray()
        self.failure = False
        process.setProcessEnvironment(
            self._qt_core.QProcessEnvironment.systemEnvironment()
        )
        process.readyReadStandardOutput.connect(self.read_output)
        process.readyReadStandardError.connect(lambda: process.readAllStandardError())
        process.finished.connect(self.finished)
        process.errorOccurred.connect(self.process_error)
        process.start(
            sys.executable,
            [str(Path(__file__).resolve()), "--snapshot", "--repo", repo],
        )
        self.deadline.start(8000)

    def read_output(self):
        if self.process is None:
            return
        self.buffer.extend(bytes(self.process.readAllStandardOutput()))
        if len(self.buffer) > MAX_BYTES:
            self.failure = True
            self.process.kill()

    def process_error(self, error):
        if error == self._qt_core.QProcess.FailedToStart:
            self.finished(-1, self._qt_core.QProcess.CrashExit)

    def timeout(self):
        if self.process is not None:
            self.failure = True
            self.process.kill()

    def finished(self, code, _status):
        if self.process is None:
            return
        self.deadline.stop()
        self.read_output()
        try:
            if code or self.failure:
                raise ValueError("Snapshot failed")
            snapshot = json.loads(self.buffer)
            if snapshot.get("repo") != self.current_repo:
                raise ValueError("Wrong repository")
            self.snapshots[self.current_repo] = snapshot
        except (ValueError, TypeError):
            self.snapshots[self.current_repo] = {
                "repo": self.current_repo,
                "name": Path(self.current_repo).name,
                "station_active": False,
                "rows": [],
                "events": [],
                "observed_at": "unavailable",
                "errors": ["Read failed; no current activity verified"],
            }
        self.process.deleteLater()
        self.process = None
        self.next_repo()

    def render(self):
        snapshots = list(self.snapshots.values())
        self.summary.setToolTip(_activity_summary(snapshots))
        self.update_summary()
        text = _activity_details(snapshots)
        if self.details.toPlainText() != text:
            bar = self.details.verticalScrollBar()
            position = bar.value()
            self.details.setPlainText(text)
            bar.setValue(position)
        observations = {
            snap["repo"]: snap.get("working_objectives") for snap in snapshots
        }
        if self.visibility.observe(observations):
            self.show_activity()

    def update_summary(self):
        self.summary.setText(
            self.summary.fontMetrics().elidedText(
                self.summary.toolTip(),
                self._qt_core.Qt.ElideRight,
                self.summary.width(),
            )
        )

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if self.summary.toolTip():
            self._qt_core.QTimer.singleShot(0, self.update_summary)

    def show_activity(self):
        self.setWindowState(self.windowState() & ~self._qt_core.Qt.WindowMinimized)
        self.show()
        self.raise_()

    def closeEvent(self, event):
        self.closing = True
        self.pending = []
        self.timer.stop()
        self.deadline.stop()
        if self.process is not None:
            self.process.kill()
            self.process.waitForFinished(1000)
        if self.tray is not None:
            self.tray.hide()
        event.accept()
        self._qt_widgets.QApplication.quit()


def _show_requested(listener, window):
    try:
        connection, _ = listener.accept()
    except BlockingIOError:
        return
    with connection:
        connection.settimeout(0.1)
        try:
            if owned_peer(connection) and connection.recv(1) == b"S":
                window.show_activity()
                connection.sendall(b"1")
        except OSError:
            pass


def run_gui(repos, auto_show=False):
    from PyQt5 import QtCore, QtWidgets

    class Window(_ActivityWindow, QtWidgets.QWidget):
        pass

    app = QtWidgets.QApplication(sys.argv[:1])
    app.setQuitOnLastWindowClosed(False)
    slot = None
    listener = None
    if os.environ.get("DISPLAY"):
        try:
            slot = reserve_viewer_slot()
        except liaison.LiaisonError:
            print("LIAISON_VIEWER_LIMIT", flush=True)
            return 1
        if len(repos) == 1:
            listener = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
            listener.bind(viewer_address(repos[0]))
            listener.listen(2)
            listener.setblocking(False)
    window = Window(repos, auto_show, QtCore, QtWidgets)
    # Keep the Python wrapper alive throughout Qt's event loop.
    app.activity_window = window
    if listener is not None:
        notifier = QtCore.QSocketNotifier(
            listener.fileno(), QtCore.QSocketNotifier.Read
        )

        notifier.activated.connect(lambda: _show_requested(listener, window))
    try:
        print("LIAISON_VIEWER_READY", flush=True)
        return app.exec_()
    finally:
        if listener is not None:
            notifier.setEnabled(False)
            listener.close()
        if slot is not None:
            slot.close()


# Tactile obsidian & Winamp color palette (ANSI 256-color)
CYAN = "\033[38;5;51m"
GREEN = "\033[38;5;82m"
YELLOW = "\033[38;5;220m"
RED = "\033[38;5;196m"
GRAY = "\033[38;5;242m"
STEEL = "\033[38;5;110m"
BRIGHT_WHITE = "\033[38;5;255m"
RESET = "\033[0m"
BOLD = "\033[1m"
DIM = "\033[2m"


def _terminal_watch_frame(root, snapshot, interval, frame):
    rows = snapshot.get("rows", [])
    events = snapshot.get("events", [])
    errors = snapshot.get("errors", [])
    station_active = snapshot.get("station_active", False)
    active_rows = [
        row for row in rows if row["state"] in WORK_STATES | {"running", "dispatching"}
    ]
    approvals = sum(row.get("approval_available") is True for row in rows)
    reviews = sum(row.get("review_pending") is True for row in rows)
    current_worker = active_rows[0] if active_rows else (rows[0] if rows else {})
    station_status = (
        "Unverified"
        if snapshot.get("working_objectives") is None
        else "Active"
        if station_active
        else "Inactive"
    )

    state_str = (current_worker.get("state") or "IDLE").upper()
    state_color = {
        "WORKING": GREEN,
        "RUNNING": GREEN,
        "ARMED": YELLOW,
        "AWAITING-REVIEW": YELLOW,
        "FAILED": RED,
        "NEEDS-WORK": RED,
    }.get(state_str, STEEL)

    lines = [
        f"{STEEL}┌─[ {BOLD}{BRIGHT_WHITE}ANISGUARD // LIAISON ACTIVITY MONITOR {RESET}{STEEL}· {DIM}WINAMP-TACTILE v1.0{RESET}{STEEL} ]"
        + "─" * 15
        + "┐",
        f"│ {DIM}REPO:{RESET} {BRIGHT_WHITE}{root.name}{RESET} ({GRAY}{str(root)[:42]}{RESET})",
        f"│ {DIM}STATION:{RESET} {station_status}  {DIM}TASK:{RESET} {state_color}[{state_str}]{RESET}  {DIM}WORKING:{RESET} {len(active_rows)}  {DIM}APPROVALS:{RESET} {approvals}  {DIM}REVIEWS:{RESET} {reviews}",
        f"│ {DIM}LEAD:{RESET} {CYAN}{current_worker.get('lead') or '—'}{RESET}  {DIM}MODEL:{RESET} {BRIGHT_WHITE}{current_worker.get('model') or '—'}{RESET}  {DIM}TASK:{RESET} {YELLOW}{current_worker.get('task') or '—'}{RESET}",
        f"│ {DIM}OBJECTIVE:{RESET} {BRIGHT_WHITE}{current_worker.get('objective') or '—'}{RESET}",
        f"{STEEL}├─[ {BOLD}ACTIVE TASKS & WORKERS{RESET}{STEEL} ]" + "─" * 46 + "┤",
    ]

    if not rows:
        lines.append(
            f"│  {GRAY}No active liaison tasks or journal records observed.{RESET}"
        )
    else:
        for r in rows[:4]:
            r_st = r.get("state", "unknown")
            c = (
                GREEN
                if r_st in WORK_STATES
                else (YELLOW if "review" in r_st or r_st == "armed" else GRAY)
            )
            lines.append(
                f"│  {c}●{RESET} {BRIGHT_WHITE}{r.get('task') or 'T---':<8}{RESET} "
                f"[{c}{r_st:<15}{RESET}] "
                f"{r.get('provider', '—'):<10} "
                f"{DIM}{r.get('model', '—')[:16]:<16}{RESET}"
            )

    if snapshot.get("omitted"):
        lines.append(
            f"│  {GRAY}{snapshot['omitted']} more activity records omitted.{RESET}"
        )

    lines.append(
        f"{STEEL}├─[ {BOLD}RECENT EVENT STREAM{RESET}{STEEL} ]" + "─" * 49 + "┤"
    )
    if not events:
        lines.append(f"│  {GRAY}No recent event log entries.{RESET}")
    else:
        for ev in events[-4:]:
            lines.append(
                f"│  {GRAY}{ev.get('at', '')[-8:]}{RESET} "
                f"{CYAN}{ev.get('event', 'event'):<22}{RESET} "
                f"{DIM}{ev.get('objective', '')[:20]}{RESET}"
            )

    if errors:
        lines.append(f"{RED}├─[ ERRORS ]" + "─" * 58 + f"┤{RESET}")
        for err in errors[:2]:
            lines.append(f"│  {RED}! {err}{RESET}")

    lines.append(f"{STEEL}└" + "─" * 68 + f"┘{RESET}")
    lines.append(
        f"{DIM}Press Ctrl+C to exit monitor. Refreshing every {interval}s... [frame #{frame}]{RESET}"
    )

    return lines


def run_terminal_watch(repo_path, interval=2.0):
    """Run an interactive Winamp-style tactile terminal monitor for liaison activity."""
    import time

    root = Path(repo_path).resolve(strict=True)
    frame = 0

    try:
        while True:
            snapshot = collect_snapshot(str(root))
            lines = _terminal_watch_frame(root, snapshot, interval, frame)
            sys.stdout.write("\033[2J\033[H")
            sys.stdout.write("\n".join(lines) + "\n")
            sys.stdout.flush()
            time.sleep(interval)
            frame += 1
    except KeyboardInterrupt:
        sys.stdout.write(f"\n{STEEL}[LIAISON MONITOR CLOSED]{RESET}\n")
        sys.stdout.flush()
        return 0


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--repo", action="append", required=True, help="Explicit repository to observe"
    )
    parser.add_argument(
        "--auto-show",
        action="store_true",
        help="Show when observed station work starts",
    )
    parser.add_argument(
        "--snapshot", action="store_true", help="Print safe snapshot, no window"
    )
    parser.add_argument(
        "--watch",
        "--terminal",
        dest="watch",
        action="store_true",
        help="Run interactive Winamp-style terminal activity monitor",
    )
    parser.add_argument(
        "--interval",
        type=float,
        default=2.0,
        help="Refresh interval in seconds (default 2.0)",
    )
    args = parser.parse_args(argv)
    repos = list(dict.fromkeys(str(Path(p).resolve(strict=True)) for p in args.repo))
    if len(repos) > 4:
        parser.error("Choose at most four repositories")
    if args.snapshot:
        if len(repos) != 1:
            parser.error("Snapshot requires one repository")
        print(json.dumps(collect_snapshot(repos[0]), ensure_ascii=True))
        return 0
    if args.watch:
        if len(repos) != 1:
            parser.error("Watch requires one repository")
        return run_terminal_watch(repos[0], interval=args.interval)
    return run_gui(repos, args.auto_show)


if __name__ == "__main__":
    raise SystemExit(main())
