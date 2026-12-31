"""Focused H2 tests for live_pulse.py false-green health checks and stale-binary gate."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from anisguard.core import live_pulse  # noqa: E402


def _make_minimal_repo(
    tmp_path: Path,
    name: str = "repo",
    *,
    config: Any = ...,
) -> Path:
    repo = tmp_path / name
    (repo / ".agents" / "memory").mkdir(parents=True)
    if config is not ...:
        payload = config if isinstance(config, str) else json.dumps(config)
        (repo / ".agents" / "shield_config.json").write_text(payload, encoding="utf-8")
    return repo


# --- Fix 1 & Fix 2: Missing / non-dict / effective-cap shield_config.json ---


def test_workspace_missing_shield_config_reports_degraded(tmp_path: Path) -> None:
    repo = _make_minimal_repo(tmp_path, "missing-cfg")

    ws = live_pulse._inspect_workspace_hygiene(repo)

    assert ws["status"] == "degraded"
    assert ws["shield_config_present"] is False
    assert ws["shield_config_valid"] is False
    assert "missing" in ws["summary"].lower()
    assert "Config OK" not in ws["summary"]
    assert ws["fix"]


def test_collect_live_pulse_missing_shield_config_is_not_working(
    tmp_path: Path,
) -> None:
    repo = _make_minimal_repo(tmp_path, "missing-cfg-e2e")
    (repo / ".agents" / "hooks.json").write_text("{}", encoding="utf-8")
    act_dir = repo / ".agents" / "working" / "ordinary-activity"
    act_dir.mkdir(parents=True)
    (act_dir / "ordinary-turn-antigravity-v1.json").write_text(
        json.dumps(
            {
                "client": "antigravity",
                "status": "context_ready",
                "observed_wall_ns": int((time.time() - 30) * 1e9),
            }
        ),
        encoding="utf-8",
    )

    report = live_pulse.collect_live_pulse(repo, home_dir=tmp_path)

    assert report["gates"]["workspace"]["status"] == "degraded"
    assert report["verdict"] == "DEGRADED"
    assert report["next_fix"]


@pytest.mark.parametrize(
    "raw_json",
    ["[]", '"hello"', "42", "true", "null"],
)
def test_workspace_non_dict_shield_config_reports_error_without_crash(
    tmp_path: Path, raw_json: str
) -> None:
    repo = _make_minimal_repo(tmp_path, "nondict-cfg", config=raw_json)

    ws = live_pulse._inspect_workspace_hygiene(repo)

    assert ws["status"] == "error"
    assert ws["shield_config_present"] is True
    assert ws["shield_config_valid"] is False
    assert ws["config_error"] == "expected a JSON object"
    assert "expected a JSON object" in ws["summary"]
    assert ws["fix"]


def test_workspace_invalid_json_and_invalid_cap_report_error(tmp_path: Path) -> None:
    bad_syntax_repo = _make_minimal_repo(tmp_path, "bad-json", config="{not-json")
    ws_syntax = live_pulse._inspect_workspace_hygiene(bad_syntax_repo)
    assert ws_syntax["status"] == "error"
    assert ws_syntax["shield_config_valid"] is False
    assert ws_syntax["config_error"]
    assert ws_syntax["fix"]

    bad_cap_repo = _make_minimal_repo(
        tmp_path, "bad-cap", config={"context_limit_percent": "fifty"}
    )
    ws_cap = live_pulse._inspect_workspace_hygiene(bad_cap_repo)
    assert ws_cap["status"] == "error"
    assert ws_cap["shield_config_valid"] is False
    assert "context_limit_percent" in (ws_cap["config_error"] or "")


def test_workspace_surfaces_effective_cap_from_context_limit_percent(
    tmp_path: Path,
) -> None:
    repo = _make_minimal_repo(
        tmp_path,
        "percent-cap",
        config={
            "context_limit_percent": 50,
            "custom_unknown_owner_field": {"preserve": True},
        },
    )

    ws = live_pulse._inspect_workspace_hygiene(repo)

    assert ws["status"] == "ok"
    assert ws["shield_config_valid"] is True
    assert ws["continuity_packet_max_bytes"] is None
    assert ws["context_limit_percent"] == 50
    assert ws["effective_packet_cap_bytes"] == 49152
    assert "49152 B" in ws["summary"]
    assert "50%" in ws["summary"]


def test_workspace_prefers_explicit_continuity_packet_max_bytes(
    tmp_path: Path,
) -> None:
    repo = _make_minimal_repo(
        tmp_path,
        "explicit-cap",
        config={"context_limit_percent": 50, "continuity_packet_max_bytes": 12288},
    )

    ws = live_pulse._inspect_workspace_hygiene(repo)

    assert ws["status"] == "ok"
    assert ws["continuity_packet_max_bytes"] == 12288
    assert ws["context_limit_percent"] == 50
    assert ws["effective_packet_cap_bytes"] == 12288
    assert "packet cap 12288 B" in ws["summary"]


# --- Fix 3: Distinguish non-git folder from broken .git ---


def test_workspace_non_git_folder_remains_ok_with_valid_config(tmp_path: Path) -> None:
    repo = _make_minimal_repo(
        tmp_path, "plain-folder", config={"continuity_packet_max_bytes": 12288}
    )

    ws = live_pulse._inspect_workspace_hygiene(repo)

    assert ws["status"] == "ok"
    assert ws["git_error"] is None
    assert "non-git folder" in ws["summary"]


def test_workspace_broken_git_dir_binary_missing_reports_degraded(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo = _make_minimal_repo(
        tmp_path, "git-missing-bin", config={"context_limit_percent": 50}
    )
    (repo / ".git").mkdir()

    def _missing_git(*args: Any, **kwargs: Any) -> Any:
        raise FileNotFoundError("git binary not found")

    monkeypatch.setattr(live_pulse.subprocess, "run", _missing_git)

    ws = live_pulse._inspect_workspace_hygiene(repo)

    assert ws["status"] == "degraded"
    assert ws["git_error"]
    assert "non-git folder" not in ws["summary"]
    assert "git" in ws["summary"].lower()
    assert ws["fix"]


def test_workspace_broken_git_timeout_and_nonzero_status_report_degraded(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo = _make_minimal_repo(
        tmp_path, "git-timeout", config={"context_limit_percent": 20}
    )
    (repo / ".git").mkdir()

    def _timeout_git(*args: Any, **kwargs: Any) -> Any:
        raise subprocess.TimeoutExpired(cmd=["git"], timeout=5)

    monkeypatch.setattr(live_pulse.subprocess, "run", _timeout_git)
    ws_timeout = live_pulse._inspect_workspace_hygiene(repo)
    assert ws_timeout["status"] == "degraded"
    assert "timed out" in (ws_timeout["git_error"] or "")
    assert "non-git folder" not in ws_timeout["summary"]

    calls = {"n": 0}

    class _Completed:
        def __init__(self, returncode: int, stdout: str = "", stderr: str = "") -> None:
            self.returncode = returncode
            self.stdout = stdout
            self.stderr = stderr

    def _status_fails(cmd: list[str], **kwargs: Any) -> _Completed:
        calls["n"] += 1
        if cmd[:2] == ["git", "status"]:
            return _Completed(128, "", "fatal: index file corrupt")
        if "--short" in cmd:
            return _Completed(0, "abc1234\n", "")
        return _Completed(0, "main\n", "")

    monkeypatch.setattr(live_pulse.subprocess, "run", _status_fails)
    ws_status = live_pulse._inspect_workspace_hygiene(repo)
    assert ws_status["status"] == "degraded"
    assert "index file corrupt" in (ws_status["git_error"] or "")
    assert "None uncommitted" not in ws_status["summary"]


def test_workspace_corrupt_git_file_uses_real_git_and_reports_degraded(
    tmp_path: Path,
) -> None:
    repo = _make_minimal_repo(
        tmp_path, "corrupt-gitfile", config={"context_limit_percent": 50}
    )
    (repo / ".git").write_text("gitdir: /nonexistent/worktree\n", encoding="utf-8")

    ws = live_pulse._inspect_workspace_hygiene(repo)

    assert ws["status"] == "degraded"
    assert ws["git_error"]
    assert "non-git folder" not in ws["summary"]
    assert ws["fix"]


def test_workspace_missing_config_and_broken_git_reports_both(tmp_path: Path) -> None:
    repo = _make_minimal_repo(tmp_path, "missing-and-broken-git")
    (repo / ".git").write_text("gitdir: /nonexistent/worktree\n", encoding="utf-8")

    ws = live_pulse._inspect_workspace_hygiene(repo)

    assert ws["status"] == "degraded"
    assert ws["git_error"]
    assert "missing" in ws["summary"].lower()
    assert "git" in ws["summary"].lower()


# --- Fix 4: Surface corrupt hook activity JSON files ---


def test_hook_activity_corrupt_only_reports_error_and_names_file(
    tmp_path: Path,
) -> None:
    repo = _make_minimal_repo(tmp_path, "corrupt-hook-only")
    act_dir = repo / ".agents" / "working" / "ordinary-activity"
    act_dir.mkdir(parents=True)
    (act_dir / "ordinary-turn-antigravity-v1.json").write_text(
        "{broken json", encoding="utf-8"
    )

    hook = live_pulse._inspect_hook_activity(repo)

    assert hook["status"] == "error"
    assert hook["corrupt_files"] == ["ordinary-turn-antigravity-v1.json"]
    assert "ordinary-turn-antigravity-v1.json" in hook["summary"]
    assert hook["fix"]


@pytest.mark.parametrize("payload", [b"[]", b'"str"', b"42", b"\xff\xfe"])
def test_hook_activity_non_dict_or_bad_utf8_surfaces_corrupt_file(
    tmp_path: Path, payload: bytes
) -> None:
    repo = _make_minimal_repo(tmp_path, "corrupt-hook-nondict")
    act_dir = repo / ".agents" / "working" / "ordinary-activity"
    act_dir.mkdir(parents=True)
    (act_dir / "ordinary-turn-codex-v1.json").write_bytes(payload)

    hook = live_pulse._inspect_hook_activity(repo)

    assert hook["status"] == "error"
    assert hook["corrupt_files"] == ["ordinary-turn-codex-v1.json"]
    assert "ordinary-turn-codex-v1.json" in hook["summary"]


def test_hook_activity_corrupt_plus_valid_ready_reports_degraded(
    tmp_path: Path,
) -> None:
    repo = _make_minimal_repo(tmp_path, "mixed-hooks")
    act_dir = repo / ".agents" / "working" / "ordinary-activity"
    act_dir.mkdir(parents=True)
    (act_dir / "ordinary-turn-antigravity-v1.json").write_text(
        json.dumps(
            {
                "client": "antigravity",
                "status": "context_ready",
                "observed_wall_ns": int((time.time() - 20) * 1e9),
                "context_bytes": 5000,
                "context_limit_bytes": 10240,
            }
        ),
        encoding="utf-8",
    )
    (act_dir / "ordinary-turn-codex-v1.json").write_text("[]", encoding="utf-8")

    hook = live_pulse._inspect_hook_activity(repo)

    assert hook["status"] == "degraded"
    assert hook["latest"] is not None
    assert hook["latest"]["client"] == "antigravity"
    assert hook["corrupt_files"] == ["ordinary-turn-codex-v1.json"]
    assert "ordinary-turn-codex-v1.json" in hook["summary"]
    assert hook["fix"]


def test_hook_activity_corrupt_plus_failed_hook_stays_error(tmp_path: Path) -> None:
    repo = _make_minimal_repo(tmp_path, "corrupt-and-failed")
    act_dir = repo / ".agents" / "working" / "ordinary-activity"
    act_dir.mkdir(parents=True)
    (act_dir / "ordinary-turn-antigravity-v1.json").write_text(
        json.dumps(
            {
                "client": "antigravity",
                "status": "context_unavailable",
                "observed_wall_ns": int((time.time() - 10) * 1e9),
            }
        ),
        encoding="utf-8",
    )
    (act_dir / "ordinary-turn-codex-v1.json").write_text("{corrupt", encoding="utf-8")

    hook = live_pulse._inspect_hook_activity(repo)

    assert hook["status"] == "error"
    assert hook["corrupt_files"] == ["ordinary-turn-codex-v1.json"]
    assert "ordinary-turn-codex-v1.json" in hook["summary"]


# --- Fix 5: Stat all C++ engine sources and headers under src/core/ ---


def test_runtime_detects_stale_header_when_gem_core_cpp_is_older(
    tmp_path: Path,
) -> None:
    repo = tmp_path / "stale-header-repo"
    (repo / "src" / "core").mkdir(parents=True)
    fake_bin = repo / "gem-core"
    fake_bin.write_bytes(b"fake-bin")
    cpp = repo / "gem-core.cpp"
    cpp.write_text("// old cpp\n", encoding="utf-8")
    header = repo / "src" / "core" / "continuous_ranker.hpp"
    header.write_text("// edited header\n", encoding="utf-8")

    now = time.time()
    os.utime(cpp, (now - 300, now - 300))
    os.utime(fake_bin, (now - 100, now - 100))
    os.utime(header, (now, now))

    rt = live_pulse._inspect_runtime_integrity(repo, None, fake_bin)

    assert rt["status"] == "degraded"
    assert rt["source_newer_than_binary"] is True
    assert "src/core/continuous_ranker.hpp" in (rt["stale_reason"] or "")
    assert "src/core/continuous_ranker.hpp" in rt["summary"]
    assert rt["fix"]


def test_runtime_picks_newest_source_across_cpp_headers_and_nested_files(
    tmp_path: Path,
) -> None:
    repo = tmp_path / "newest-source-repo"
    (repo / "src" / "core" / "detail").mkdir(parents=True)
    fake_bin = repo / "gem-core"
    fake_bin.write_bytes(b"fake-bin")
    cpp = repo / "gem-core.cpp"
    cpp.write_text("// cpp\n", encoding="utf-8")
    hdr_h = repo / "src" / "core" / "legacy.h"
    hdr_h.write_text("// header\n", encoding="utf-8")
    sub_cpp = repo / "src" / "core" / "detail" / "helper.cpp"
    sub_cpp.write_text("// helper\n", encoding="utf-8")

    now = time.time()
    os.utime(fake_bin, (now - 200, now - 200))
    os.utime(cpp, (now - 100, now - 100))
    os.utime(hdr_h, (now - 50, now - 50))
    os.utime(sub_cpp, (now, now))

    rt = live_pulse._inspect_runtime_integrity(repo, None, fake_bin)

    assert rt["status"] == "degraded"
    assert rt["source_newer_than_binary"] is True
    assert "src/core/detail/helper.cpp" in (rt["stale_reason"] or "")


def test_runtime_ignores_non_cpp_files_and_passes_when_binary_is_newest(
    tmp_path: Path,
) -> None:
    repo = tmp_path / "fresh-bin-repo"
    (repo / "src" / "core").mkdir(parents=True)
    fake_bin = repo / "gem-core"
    fake_bin.write_bytes(b"fake-bin")
    cpp = repo / "gem-core.cpp"
    cpp.write_text("// cpp\n", encoding="utf-8")
    header = repo / "src" / "core" / "continuous_ranker.hpp"
    header.write_text("// hpp\n", encoding="utf-8")
    notes = repo / "src" / "core" / "README.md"
    notes.write_text("# docs\n", encoding="utf-8")

    now = time.time()
    os.utime(cpp, (now - 200, now - 200))
    os.utime(header, (now - 100, now - 100))
    os.utime(fake_bin, (now - 20, now - 20))
    os.utime(notes, (now, now))

    rt = live_pulse._inspect_runtime_integrity(repo, None, fake_bin)

    assert rt["status"] == "ok"
    assert rt["source_newer_than_binary"] is False
    assert rt["stale_reason"] is None


def test_runtime_binary_stat_error_reports_error(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo = tmp_path / "stat-err-repo"
    (repo / "src" / "core").mkdir(parents=True)
    fake_bin = repo / "gem-core"
    fake_bin.write_bytes(b"fake-bin")
    (repo / "src" / "core" / "continuous_ranker.hpp").write_text(
        "// hpp\n", encoding="utf-8"
    )
    orig_stat = Path.stat

    def _stat_raises_for_bin(self: Path, *args: Any, **kwargs: Any) -> Any:
        if self == fake_bin:
            raise PermissionError("stat denied")
        return orig_stat(self, *args, **kwargs)

    monkeypatch.setattr(Path, "stat", _stat_raises_for_bin)
    rt = live_pulse._inspect_runtime_integrity(repo, None, fake_bin)
    assert rt["status"] == "error"
    assert "Unable to stat" in rt["summary"]


def test_workspace_real_git_repo_clean_and_dirty_counts(tmp_path: Path) -> None:
    repo = _make_minimal_repo(
        tmp_path, "real-git", config={"context_limit_percent": 50}
    )
    subprocess.run(["git", "init"], cwd=repo, check=True, capture_output=True)
    subprocess.run(
        ["git", "config", "user.email", "test@example.com"],
        cwd=repo,
        check=True,
        capture_output=True,
    )
    subprocess.run(
        ["git", "config", "user.name", "Test User"],
        cwd=repo,
        check=True,
        capture_output=True,
    )
    (repo / "tracked.txt").write_text("hello\n", encoding="utf-8")
    subprocess.run(["git", "add", "."], cwd=repo, check=True, capture_output=True)
    subprocess.run(
        ["git", "commit", "-m", "init"],
        cwd=repo,
        check=True,
        capture_output=True,
    )

    ws_clean = live_pulse._inspect_workspace_hygiene(repo)
    assert ws_clean["status"] == "ok"
    assert ws_clean["git_error"] is None
    assert ws_clean["git_dirty_count"] == 0
    assert ws_clean["git_branch"]
    assert ws_clean["git_head"]

    (repo / "tracked.txt").write_text("modified\n", encoding="utf-8")
    ws_dirty = live_pulse._inspect_workspace_hygiene(repo)
    assert ws_dirty["status"] == "ok"
    assert ws_dirty["git_dirty_count"] == 1


def test_collect_live_pulse_end_to_end_corrupt_hook_and_stale_header(
    tmp_path: Path,
) -> None:
    repo = _make_minimal_repo(tmp_path, "e2e-h2", config={"context_limit_percent": 50})
    (repo / ".agents" / "hooks.json").write_text("{}", encoding="utf-8")
    (repo / "src" / "core").mkdir(parents=True)
    header = repo / "src" / "core" / "continuous_ranker.hpp"
    header.write_text("// edited\n", encoding="utf-8")
    future = time.time() + 120
    os.utime(header, (future, future))

    act_dir = repo / ".agents" / "working" / "ordinary-activity"
    act_dir.mkdir(parents=True)
    (act_dir / "ordinary-turn-antigravity-v1.json").write_text(
        "{corrupt", encoding="utf-8"
    )

    report = live_pulse.collect_live_pulse(repo, home_dir=tmp_path)

    assert report["verdict"] == "OFF_OR_BROKEN"
    assert report["gates"]["hook"]["status"] == "error"
    assert report["gates"]["hook"]["corrupt_files"] == [
        "ordinary-turn-antigravity-v1.json"
    ]
    assert report["gates"]["runtime"]["status"] == "degraded"
    assert report["gates"]["runtime"]["source_newer_than_binary"] is True
    assert "src/core/continuous_ranker.hpp" in (
        report["gates"]["runtime"]["stale_reason"] or ""
    )
    assert report["gates"]["workspace"]["status"] == "ok"
    assert report["gates"]["workspace"]["effective_packet_cap_bytes"] == 49152
