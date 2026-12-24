"""Inert subprocess and receipt-boundary tests for the test runner."""

from __future__ import annotations

import hashlib
import json
import os
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest

from scripts import async_test_runner as runner


def _manifest(
    root: Path, argv: list[str] | None = None, relative: str = "candidate.py"
) -> dict:
    source = root / relative
    source.write_text("candidate = True\n", encoding="utf-8")
    row = {
        "path": relative,
        "before_sha256": None,
        "candidate_sha256": hashlib.sha256(source.read_bytes()).hexdigest(),
    }
    value = {
        "schema": "circuit_candidate_manifest.v1",
        "repo_scope": str(root.resolve()),
        "task_binding": None,
        "candidate_files": [row],
        "tests_argv": argv or [sys.executable, "-c", "pass"],
        "rule_versions": {"runner": runner.RUNNER_RULE_VERSION},
    }
    value["manifest_sha256"] = runner._manifest_sha256(value)
    return value


@pytest.fixture
def repo(tmp_path):
    root = tmp_path / "repo"
    root.mkdir()
    (root / ".git").mkdir()
    return root


def test_sync_compatibility_receipt_is_per_run_and_truthfully_labeled(repo):
    command = [sys.executable, "-c", "print('ok')"]
    manifest = _manifest(repo, command)
    result = runner.run_tests_async(
        command,
        timeout=3,
        repo_path=repo,
        candidate_manifest=manifest,
    )

    assert result["status"] == "completed"
    assert result["passed"] is True
    assert result["execution_mode"] == "blocking_compat"
    assert result["argv"] == [sys.executable, "-c", "print('ok')"]
    assert result["candidate_binding"]["status"] == "matched"
    assert Path(result["receipt_path"]).is_file()
    assert Path(result["output_path"]).is_file()
    assert Path(result["output_path"]).read_bytes() == b"ok\n"

    second_command = [sys.executable, "-c", "pass"]
    second_manifest = _manifest(repo, second_command)
    second = runner.run_tests_async(
        second_command, repo_path=repo, candidate_manifest=second_manifest
    )
    assert second["run_id"] != result["run_id"]
    assert Path(second["receipt_path"]).is_file()
    latest = json.loads((repo / ".codex/recovery/async_test_latest.json").read_text())
    assert latest["run_id"] == second["run_id"]
    assert not (repo / ".codex/recovery/async_test_runs" / "latest.json").exists()


def test_nonzero_exit_is_failure_and_receipt_is_json_serializable(repo):
    result = runner.run_tests_sync(
        [sys.executable, "-c", "import sys; sys.exit(7)"], repo_path=repo
    )
    assert result["status"] == "failed"
    assert result["passed"] is False
    assert result["exit_code"] == 7
    json.loads(Path(result["receipt_path"]).read_text(encoding="utf-8"))


def test_candidate_drift_before_launch_refuses_child_execution(repo):
    sentinel = repo / "should-not-exist"
    command = [sys.executable, "-c", f"open({str(sentinel)!r}, 'w').write('ran')"]
    manifest = _manifest(repo, command)
    (repo / "candidate.py").write_text("candidate = False\n", encoding="utf-8")
    result = runner.run_tests_sync(
        command,
        repo_path=repo,
        candidate_manifest=manifest,
    )
    assert result["status"] == "candidate_drift"
    assert result["passed"] is False
    assert sentinel.exists() is False


def test_drift_during_run_invalidates_green_process_exit(repo):
    command = [
        sys.executable,
        "-c",
        "from pathlib import Path; import time; time.sleep(.1); Path('candidate.py').write_text('candidate = False\\n')",
    ]
    manifest = _manifest(repo, command)
    result = runner.run_tests_sync(
        command,
        repo_path=repo,
        candidate_manifest=manifest,
        timeout=3,
    )
    assert result["status"] == "source_drift"
    assert result["process_status"] == "completed"
    assert result["passed"] is False
    assert result["candidate_binding"]["status"] == "drifted_after_run"


@pytest.mark.parametrize("stop_kind", ["timeout", "cancel"])
def test_stop_cleans_only_owned_process_and_caps_non_ascii_output(
    repo, tmp_path, stop_kind
):
    printed = tmp_path / "printed"
    command = [
        sys.executable,
        "-c",
        "import os,sys,time; os.write(1, b'\\xff' + b'x'*200000); "
        "open(sys.argv[1], 'w').close(); time.sleep(60)",
        str(printed),
    ]
    cancel = threading.Event()
    unrelated = subprocess.Popen(
        [sys.executable, "-c", "import time; time.sleep(120)"],
        start_new_session=True,
    )

    def cancel_after_output():
        # The program can start slowly, and must print before it is stopped.
        deadline = time.monotonic() + 30
        while not printed.exists() and time.monotonic() < deadline:
            time.sleep(0.01)
        cancel.set()

    watcher = threading.Thread(target=cancel_after_output, daemon=True)
    try:
        if stop_kind == "cancel":
            watcher.start()
        result = runner.run_tests_sync(
            command,
            timeout=5 if stop_kind == "timeout" else 60,
            repo_path=repo,
            cancel_event=cancel if stop_kind == "cancel" else None,
            output_limit=1024,
        )
        assert result["status"] == (
            "timed_out" if stop_kind == "timeout" else "cancelled"
        )
        assert result["passed"] is False
        assert result["output_bytes"] <= 1024
        assert result["output_truncated"] is True
        assert "�" in result["output_excerpt"]
        assert result["cleanup_complete"] is True
        with pytest.raises(ProcessLookupError):
            os.kill(result["process_pid"], 0)
        assert unrelated.poll() is None
    finally:
        unrelated.terminate()
        unrelated.wait(timeout=2)


def test_leader_exit_keeps_pid_reserved_until_group_cleanup_then_reaps(
    repo, monkeypatch
):
    if not hasattr(os, "fork") or not runner._supports_unreaped_group_cleanup():
        pytest.skip("requires POSIX fork and waitid(WNOWAIT)")
    real_popen = subprocess.Popen
    launched = []
    signal_observations = []

    def tracking_popen(*args, **kwargs):
        proc = real_popen(*args, **kwargs)
        launched.append(proc)
        return proc

    original_killpg = os.killpg

    def checking_killpg(pgid, sig):
        info = os.waitid(os.P_PID, pgid, os.WEXITED | os.WNOHANG | os.WNOWAIT)
        assert info is not None and info.si_pid == pgid
        signal_observations.append((pgid, sig))
        return original_killpg(pgid, sig)

    monkeypatch.setattr(runner.subprocess, "Popen", tracking_popen)
    monkeypatch.setattr(os, "killpg", checking_killpg)
    result = runner.run_tests_sync(
        [
            sys.executable,
            "-c",
            "import os,time; child=os.fork(); time.sleep(.05) if child else time.sleep(20); os._exit(0)",
        ],
        timeout=3,
        repo_path=repo,
    )
    assert result["process_status"] == "completed"
    assert result["exit_code"] == 0
    assert result["status"] == "orphaned_descendant"
    assert result["passed"] is False
    assert result["cleanup_complete"] is True
    assert signal_observations
    assert launched and launched[0].returncode is not None
    with pytest.raises(ChildProcessError):
        os.waitid(os.P_PID, result["process_pid"], os.WEXITED | os.WNOHANG | os.WNOWAIT)
    assert runner._owned_process_group_present(result["process_pid"]) is False


def test_invalid_manifest_never_runs_child(repo):
    command = [
        sys.executable,
        "-c",
        "open('forged-manifest-child-ran', 'w').write('ran')",
    ]
    manifest = _manifest(repo, command)
    manifest["manifest_sha256"] = "0" * 64
    sentinel = repo / "forged-manifest-child-ran"
    result = runner.run_tests_sync(
        command,
        repo_path=repo,
        candidate_manifest=manifest,
    )
    assert result["status"] == "invalid_manifest"
    assert result["passed"] is False
    assert not sentinel.exists()


@pytest.mark.parametrize("manifest", [[], "not-a-manifest"])
def test_non_mapping_manifest_returns_invalid_receipt_without_spawn(repo, manifest):
    sentinel = repo / "malformed-manifest-child-ran"
    command = [sys.executable, "-c", f"open({str(sentinel)!r}, 'w').write('ran')"]
    result = runner.run_tests_sync(command, repo_path=repo, candidate_manifest=manifest)

    assert result["status"] == "invalid_manifest"
    assert result["passed"] is False
    assert result["candidate_binding"]["status"] == "invalid"
    assert Path(result["receipt_path"]).is_file()
    assert not sentinel.exists()


def test_argv_mismatch_never_runs_candidate_manifest_command(repo):
    manifest = _manifest(repo, [sys.executable, "-c", "pass"])
    sentinel = repo / "argv-mismatch-ran"
    result = runner.run_tests_sync(
        [sys.executable, "-c", f"open({str(sentinel)!r}, 'w').write('ran')"],
        repo_path=repo,
        candidate_manifest=manifest,
    )
    assert result["status"] == "invalid_manifest"
    assert result["candidate_binding"]["status"] == "invalid"
    assert not sentinel.exists()
