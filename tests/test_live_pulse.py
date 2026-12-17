"""Tests for AnisGuard Live Truth Pulse (live_pulse.py, CLI, and /api/live-pulse)."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from anisguard.core import live_pulse  # noqa: E402


def test_live_pulse_reports_working_on_canonical_workspace_shield() -> None:
    report = live_pulse.collect_live_pulse(ROOT)
    assert report["success"] is True
    assert report["gates"]["engine"]["protocol_responsive"] is True
    if (ROOT / ".agents" / "memory").is_dir():
        assert report["gates"]["engine"]["memory_state"] == "healthy"
    else:
        assert report["gates"]["engine"]["memory_state"] in (
            "healthy",
            "missing",
            "unknown",
        )
    if (ROOT / ".agents" / "shield_config.json").is_file():
        assert report["gates"]["workspace"]["shield_config_valid"] is True
    assert report["verdict"] in ("WORKING", "DEGRADED")


def test_live_pulse_detects_recent_hook_past_two_minute_window(tmp_path: Path) -> None:
    repo = tmp_path / "sample-repo"
    (repo / ".agents" / "memory").mkdir(parents=True)
    (repo / ".agents" / "working" / "ordinary-activity").mkdir(parents=True)
    (repo / ".agents" / "hooks.json").write_text("{}", encoding="utf-8")
    (repo / ".agents" / "shield_config.json").write_text(
        json.dumps({"continuity_packet_max_bytes": 12288}), encoding="utf-8"
    )
    for name in ("core_memory.md", "episodic_memory.md", "archival_memory.md"):
        (repo / ".agents" / "memory" / name).write_text(f"# {name}\n", encoding="utf-8")

    # Simulate a hook that fired 10 minutes ago (older than the old 120s cutoff!).
    ten_minutes_ago_ns = int((time.time() - 600) * 1e9)
    (
        repo
        / ".agents"
        / "working"
        / "ordinary-activity"
        / "ordinary-turn-antigravity-v1.json"
    ).write_text(
        json.dumps(
            {
                "generated_by": "anisguard-ordinary-turn-activity-v1",
                "repo_scope": str(repo),
                "client": "antigravity",
                "status": "context_ready",
                "started_ns": 1000,
                "observed_ns": 2000,
                "observed_wall_ns": ten_minutes_ago_ns,
                "context_bytes": 8400,
                "context_limit_bytes": 12288,
            }
        ),
        encoding="utf-8",
    )

    report = live_pulse.collect_live_pulse(repo, home_dir=tmp_path)
    assert report["gates"]["hook"]["status"] == "ok"
    assert report["gates"]["hook"]["latest"]["client"] == "antigravity"
    assert report["gates"]["hook"]["latest"]["age_human"] == "10m ago"
    assert report["gates"]["engine"]["protocol_responsive"] is True
    assert report["verdict"] == "WORKING"


def test_live_pulse_flags_recovery_path_drift_and_failed_hook(tmp_path: Path) -> None:
    repo = tmp_path / "drifted-repo"
    (repo / ".agents" / "working" / "ordinary-activity").mkdir(parents=True)
    (repo / ".agents" / "memory").mkdir(parents=True)
    (repo / ".agents" / "hooks.json").write_text(
        json.dumps(
            {
                "cmd": "/home/user/repo/.codex/recovery/old-run/scripts/ordinary_chat_context.py"
            }
        ),
        encoding="utf-8",
    )
    (
        repo
        / ".agents"
        / "working"
        / "ordinary-activity"
        / "ordinary-turn-codex-v1.json"
    ).write_text(
        json.dumps(
            {
                "client": "codex",
                "status": "context_unavailable",
                "observed_wall_ns": int((time.time() - 30) * 1e9),
            }
        ),
        encoding="utf-8",
    )

    report = live_pulse.collect_live_pulse(repo, home_dir=tmp_path)
    assert report["gates"]["clients"]["status"] == "degraded"
    assert "antigravity_hooks" in report["gates"]["clients"]["recovery_clients"]
    assert report["gates"]["hook"]["status"] == "error"
    assert report["verdict"] == "OFF_OR_BROKEN"
    assert report["next_fix"]


def test_live_pulse_detects_source_newer_than_binary(tmp_path: Path) -> None:
    repo = tmp_path / "stale-bin-repo"
    repo.mkdir()
    fake_bin = repo / "gem-core"
    fake_bin.write_bytes(b"fake")
    cpp = repo / "gem-core.cpp"
    cpp.write_text("// edited\n", encoding="utf-8")
    now = time.time()
    os.utime(fake_bin, (now - 120, now - 120))
    os.utime(cpp, (now, now))

    rt = live_pulse._inspect_runtime_integrity(repo, None, fake_bin)
    assert rt["status"] == "degraded"
    assert rt["source_newer_than_binary"] is True


def test_live_pulse_cli_json_mode() -> None:
    proc = subprocess.run(
        [
            sys.executable,
            str(ROOT / "scripts" / "live_pulse.py"),
            "--repo",
            str(ROOT),
            "--json",
        ],
        capture_output=True,
        text=True,
        timeout=15,
        check=False,
    )
    assert proc.returncode in (0, 2)
    parsed = json.loads(proc.stdout)
    assert parsed["success"] is True
    assert parsed["verdict"] in ("WORKING", "DEGRADED")


def test_live_pulse_flags_recovery_wrapper_even_with_canonical_runtime_flag(
    tmp_path: Path,
) -> None:
    repo = tmp_path / "wrapped-repo"
    (repo / ".codex").mkdir(parents=True)
    (repo / ".agents" / "memory").mkdir(parents=True)
    (repo / ".codex" / "config.toml").write_text(
        'args = ["/home/u/workspace-shield/.codex/recovery/old/wrapper.py", '
        '"--runtime", "/home/u/workspace-shield/runtime/releases/anisguard-v2.2.3-20261127"]\n',
        encoding="utf-8",
    )
    (repo / ".agents" / "mcp_config.json").write_text(
        json.dumps(
            {
                "mcpServers": {
                    "anisguard": {
                        "command": "/home/u/workspace-shield/runtime/releases/anisguard-v2.2.1-20261124/gem-core"
                    }
                }
            }
        ),
        encoding="utf-8",
    )
    clients = live_pulse._inspect_client_bindings(repo, tmp_path)
    assert clients["status"] == "degraded"
    assert "codex_config" in clients["recovery_clients"]
    assert any(
        c["client"] == "antigravity_local_mcp" and c["runtime_root"]
        for c in clients["clients"]
    )


def test_probe_native_engine_runs_connected_scope_read_only(
    tmp_path: Path, monkeypatch
) -> None:
    repo = tmp_path / "read-only-probe-repo"
    (repo / ".agents" / "memory").mkdir(parents=True)
    fake_bin = tmp_path / "gem-core"
    fake_bin.write_text("#!/bin/sh\n", encoding="utf-8")
    captured_env: dict[str, str] = {}

    class _FakeCompleted:
        returncode = 0
        stdout = (
            json.dumps(
                {
                    "jsonrpc": "2.0",
                    "id": 1,
                    "result": {"serverInfo": {"name": "gem-core", "version": "1.11.2"}},
                }
            )
            + "\n"
            + json.dumps(
                {
                    "jsonrpc": "2.0",
                    "id": 2,
                    "result": {
                        "content": [
                            {
                                "type": "text",
                                "text": json.dumps(
                                    {"state": "healthy", "recovery": "none"}
                                ),
                            }
                        ]
                    },
                }
            )
            + "\n"
        )
        stderr = ""

    def _fake_run(cmd, *, env, **kwargs):
        captured_env.update(env)
        return _FakeCompleted()

    monkeypatch.setattr(live_pulse.subprocess, "run", _fake_run)
    result = live_pulse._probe_native_engine(repo, fake_bin, "test")
    assert result["status"] == "ok"
    assert captured_env["ANISGUARD_HELA_MODE"] == "read_only"
    assert captured_env["ANISGUARD_CONNECTED_SCOPE_READ_ONLY"] == "1"


def test_probe_native_engine_fresh_clone_without_memory_reports_degraded_not_error(
    tmp_path: Path, monkeypatch
) -> None:
    repo = tmp_path / "fresh-clone-repo"
    repo.mkdir()
    fake_bin = tmp_path / "gem-core"
    fake_bin.write_text("#!/bin/sh\n", encoding="utf-8")

    class _FakeCompleted:
        returncode = 0
        stdout = (
            json.dumps(
                {
                    "jsonrpc": "2.0",
                    "id": 1,
                    "result": {"serverInfo": {"name": "gem-core", "version": "1.11.2"}},
                }
            )
            + "\n"
            + json.dumps(
                {
                    "jsonrpc": "2.0",
                    "id": 2,
                    "result": {
                        "content": [
                            {
                                "type": "text",
                                "text": json.dumps(
                                    {"state": "unknown", "recovery": "unknown"}
                                ),
                            }
                        ]
                    },
                }
            )
            + "\n"
        )
        stderr = ""

    monkeypatch.setattr(live_pulse.subprocess, "run", lambda *a, **k: _FakeCompleted())
    result = live_pulse._probe_native_engine(repo, fake_bin, "test")
    assert result["status"] == "degraded"
    assert "not initialized yet" in result["summary"]
    assert "Initialize Context" in (result["fix"] or "")
