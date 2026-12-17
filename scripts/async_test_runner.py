#!/usr/bin/env python3
"""Run one explicitly supplied test command and write bounded per-run evidence.

``run_tests_async`` remains as a compatibility name. It is synchronous and says
so in its result; this module does not claim to provide a persistent async job.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import signal
import stat
import subprocess
import sys
import tempfile
import threading
import time
import uuid
from pathlib import Path, PurePosixPath
from typing import Any

REPO_ROOT = Path(__file__).resolve().parent.parent
RECEIPT_DIR = REPO_ROOT / ".codex" / "recovery"
# Kept for callers that historically checked the latest-run pointer.
RECEIPT_FILE = RECEIPT_DIR / "async_test_latest.json"
RUNS_RELATIVE = Path(".codex/recovery/async_test_runs")
MAX_OUTPUT_BYTES = 256 * 1024
MAX_COMMAND_ARGUMENTS = 256
MAX_ARGUMENT_BYTES = 8192
MAX_CANDIDATE_BYTES = 16 * 1024 * 1024
RUNNER_RULE_VERSION = "bounded-owned-process-v1"
_SHA256_LENGTH = 64


def _canonical_json(value: Any) -> bytes:
    return json.dumps(
        value, ensure_ascii=False, sort_keys=True, separators=(",", ":")
    ).encode("utf-8")


def _manifest_sha256(manifest: dict[str, Any]) -> str:
    unsigned = {
        key: value for key, value in manifest.items() if key != "manifest_sha256"
    }
    return hashlib.sha256(_canonical_json(unsigned)).hexdigest()


def _safe_repo(repo_path: str | os.PathLike[str] | None) -> Path:
    selected = REPO_ROOT if repo_path is None else Path(repo_path)
    try:
        root = selected.resolve(strict=True)
    except OSError as exc:
        raise ValueError("Repository directory is unavailable") from exc
    if not root.is_dir() or str(selected) != str(root):
        raise ValueError("Use an exact canonical repository directory")
    return root


def _runs_directory(root: Path) -> Path:
    if os.name != "posix":
        raise OSError("Private test receipts require POSIX permissions")
    current = root
    for part in RUNS_RELATIVE.parts:
        current = current / part
        try:
            info = current.lstat()
        except FileNotFoundError:
            current.mkdir(mode=0o700)
            info = current.lstat()
        if not stat.S_ISDIR(info.st_mode) or stat.S_ISLNK(info.st_mode):
            raise OSError("Test receipt path contains a non-directory or symlink")
    info = current.stat()
    if info.st_uid != os.getuid() or info.st_mode & 0o077:
        raise OSError("Test receipt directory must be private to its owner")
    return current


def _atomic_bytes(path: Path, data: bytes) -> None:
    fd, temporary = tempfile.mkstemp(
        prefix=f".{path.name}.", suffix=".tmp", dir=path.parent
    )
    try:
        os.fchmod(fd, 0o600)
        with os.fdopen(fd, "wb") as stream:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
        directory_fd = os.open(path.parent, os.O_RDONLY | getattr(os, "O_DIRECTORY", 0))
        try:
            os.fsync(directory_fd)
        finally:
            os.close(directory_fd)
    finally:
        try:
            os.unlink(temporary)
        except FileNotFoundError:
            pass


def _validate_command(command: list[str]) -> list[str]:
    if (
        not isinstance(command, list)
        or not command
        or len(command) > MAX_COMMAND_ARGUMENTS
    ):
        raise ValueError("Provide a non-empty argv list within the argument limit")
    if any(not isinstance(arg, str) or "\0" in arg for arg in command):
        raise ValueError("Every argv element must be a NUL-free string")
    if sum(len(arg.encode("utf-8")) for arg in command) > MAX_ARGUMENT_BYTES:
        raise ValueError("Command argv exceeds the byte limit")
    return list(command)


def _safe_candidate_path(root: Path, relative: object) -> Path:
    if (
        not isinstance(relative, str)
        or not relative
        or "\\" in relative
        or "\0" in relative
    ):
        raise ValueError("Candidate path must be repository-relative")
    rel = PurePosixPath(relative)
    if rel.is_absolute() or any(part in {"", ".", ".."} for part in rel.parts):
        raise ValueError("Candidate path must be a normalized repository-relative path")
    path = root.joinpath(*rel.parts)
    parent = root
    for part in rel.parts[:-1]:
        parent = parent / part
        if parent.is_symlink() or not parent.is_dir():
            raise ValueError("Candidate path contains a symlink or non-directory")
    if path.is_symlink() or not path.is_file():
        raise ValueError("Candidate must be a regular file without a symlink path")
    return path


def _candidate_digest(root: Path, relative: str) -> str:
    """Hash one candidate through no-follow descriptors and a stable file name."""
    if (
        os.name != "posix"
        or not hasattr(os, "O_NOFOLLOW")
        or not hasattr(os, "O_DIRECTORY")
    ):
        raise OSError("no-follow candidate hashing is unavailable on this platform")
    rel = PurePosixPath(relative)
    directory_fd = os.open(root, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    file_fd = -1
    try:
        for part in rel.parts[:-1]:
            child_fd = os.open(
                part,
                os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW,
                dir_fd=directory_fd,
            )
            os.close(directory_fd)
            directory_fd = child_fd
        name = rel.parts[-1]
        file_fd = os.open(
            name,
            os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK,
            dir_fd=directory_fd,
        )
        before = os.fstat(file_fd)
        if not stat.S_ISREG(before.st_mode) or before.st_size > MAX_CANDIDATE_BYTES:
            raise ValueError("Candidate is not a bounded regular file")
        digest = hashlib.sha256()
        length = 0
        while True:
            chunk = os.read(file_fd, min(65536, MAX_CANDIDATE_BYTES + 1 - length))
            if not chunk:
                break
            digest.update(chunk)
            length += len(chunk)
            if length > MAX_CANDIDATE_BYTES:
                raise ValueError("Candidate exceeds the hash size limit")
        after = os.fstat(file_fd)
        named = os.stat(name, dir_fd=directory_fd, follow_symlinks=False)

        before_identity, after_identity, named_identity = (
            (
                item.st_dev,
                item.st_ino,
                item.st_size,
                item.st_mtime_ns,
                item.st_ctime_ns,
                item.st_mode,
                item.st_uid,
                item.st_gid,
                item.st_nlink,
            )
            for item in (before, after, named)
        )

        if (
            not (before_identity == after_identity == named_identity)
            or length != after.st_size
        ):
            raise ValueError("Candidate changed while hashing")
        return digest.hexdigest()
    finally:
        if file_fd >= 0:
            os.close(file_fd)
        os.close(directory_fd)


def _candidate_hashes(root: Path, manifest: Any) -> tuple[dict[str, str], str | None]:
    if manifest is None:
        return {}, None
    if (
        not isinstance(manifest, dict)
        or manifest.get("schema") != "circuit_candidate_manifest.v1"
        or manifest.get("repo_scope") != str(root)
        or manifest.get("manifest_sha256") != _manifest_sha256(manifest)
        or not isinstance(manifest.get("candidate_files"), list)
    ):
        raise ValueError("Candidate manifest identity or digest is invalid")
    expected = manifest_input_hashes(manifest)
    for relative, digest in expected.items():
        _safe_candidate_path(root, relative)
        if _candidate_digest(root, relative) != digest:
            return expected, "candidate_drift"
    return expected, None


def _manifest_input_digest(relative, digest):
    if (
        not isinstance(relative, str)
        or not isinstance(digest, str)
        or len(digest) != _SHA256_LENGTH
        or any(char not in "0123456789abcdef" for char in digest)
    ):
        raise ValueError("Candidate manifest hash or path is invalid")


def manifest_input_hashes(manifest: dict[str, Any]) -> dict[str, str]:
    """Return the exact candidate and test inputs checked at both run boundaries."""
    expected: dict[str, str] = {}
    for row in manifest["candidate_files"]:
        if not isinstance(row, dict):
            raise ValueError("Candidate manifest file record is invalid")
        relative, digest = row.get("path"), row.get("candidate_sha256")
        _manifest_input_digest(relative, digest)
        if relative in expected:
            raise ValueError("Candidate manifest path is duplicated")
        expected[relative] = digest
    tests = manifest.get("test_files", {})
    if not isinstance(tests, dict) or len(tests) > MAX_COMMAND_ARGUMENTS:
        raise ValueError("Candidate manifest test inputs are invalid")
    for relative, digest in tests.items():
        _manifest_input_digest(relative, digest)
        if expected.get(relative, digest) != digest:
            raise ValueError("Candidate and test input hashes disagree")
        expected[relative] = digest
    return expected


def _hash_after(root: Path, expected: dict[str, str]) -> tuple[dict[str, str], bool]:
    observed: dict[str, str] = {}
    try:
        for relative in sorted(expected):
            _safe_candidate_path(root, relative)
            observed[relative] = _candidate_digest(root, relative)
    except (OSError, ValueError):
        return observed, False
    return observed, observed == expected


def _owned_process_group_present(group_id: int) -> bool | None:
    """Report whether this session still has a live member of its original group."""
    proc_root = Path("/proc")
    if not proc_root.is_dir():
        return None
    try:
        for entry in proc_root.iterdir():
            if not entry.name.isdigit():
                continue
            try:
                raw = (entry / "stat").read_text(encoding="ascii")
            except (OSError, UnicodeError):
                continue
            closing = raw.rfind(")")
            if closing < 0:
                continue
            fields = raw[closing + 2 :].split()
            if (
                len(fields) > 3
                and fields[0] not in {"Z", "X"}
                and fields[2].isdigit()
                and fields[3].isdigit()
            ):
                if int(fields[2]) == group_id and int(fields[3]) == group_id:
                    return True
    except OSError:
        return None
    return False


def _supports_unreaped_group_cleanup() -> bool:
    return (
        os.name == "posix"
        and hasattr(os, "waitid")
        and hasattr(os, "WEXITED")
        and hasattr(os, "WNOHANG")
        and hasattr(os, "WNOWAIT")
        and Path("/proc").is_dir()
    )


def _observe_child_exit(proc: subprocess.Popen) -> tuple[bool, int | None]:
    """Observe status without releasing a POSIX leader's numeric process id."""
    if _supports_unreaped_group_cleanup():
        try:
            result = os.waitid(os.P_PID, proc.pid, os.WEXITED | os.WNOHANG | os.WNOWAIT)
        except (ChildProcessError, OSError):
            return False, None
        if result is None or result.si_pid == 0:
            return True, None
        if result.si_code == os.CLD_EXITED:
            return True, result.si_status
        return True, -result.si_status
    if os.name == "posix" and proc.returncode is None:
        # Without waitid(WNOWAIT), do not signal a process group by its numeric
        # id. Direct-child polling remains safe because no group signal follows.
        return True, proc.poll()
    return True, proc.poll()


def _wait_for_owned_group(proc, seconds):
    deadline = time.monotonic() + seconds
    while (
        _owned_process_group_present(proc.pid) is True and time.monotonic() < deadline
    ):
        time.sleep(0.02)
    return _owned_process_group_present(proc.pid)


def _terminate_owned_group(proc, grace_seconds):
    supported, _ = _observe_child_exit(proc)
    if not supported:
        return False
    try:
        # Keep the leader unreaped until all signals to its process group end.
        os.killpg(proc.pid, signal.SIGTERM)
    except ProcessLookupError:
        pass
    if _wait_for_owned_group(proc, grace_seconds) is True:
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
    group_stopped = _wait_for_owned_group(proc, 2) is False
    try:
        proc.wait(timeout=2)
    except subprocess.TimeoutExpired:
        return False
    return group_stopped


def _terminate_owned(
    proc: subprocess.Popen,
    *,
    grace_seconds: float = 0.4,
) -> bool:
    """Stop the child; signal its group only while its leader remains unreaped."""
    if _supports_unreaped_group_cleanup():
        return _terminate_owned_group(proc, grace_seconds)
    if proc.returncode is None:
        try:
            proc.terminate()
            proc.wait(timeout=grace_seconds)
        except subprocess.TimeoutExpired:
            proc.kill()
            try:
                proc.wait(timeout=2)
            except subprocess.TimeoutExpired:
                return False
        except ProcessLookupError:
            pass
    return proc.poll() is not None


def _write_receipt(
    directory: Path, run_id: str, receipt: dict[str, Any], output: bytes
) -> dict[str, Any]:
    output_path = directory / f"{run_id}.output"
    receipt_path = directory / f"{run_id}.json"
    _atomic_bytes(output_path, output)
    receipt["receipt_path"] = str(receipt_path)
    receipt["output_path"] = str(output_path)
    receipt["output_bytes"] = len(output)
    receipt["output_sha256"] = hashlib.sha256(output).hexdigest()
    receipt["output_excerpt"] = output[-1500:].decode("utf-8", errors="replace")
    unsigned = dict(receipt)
    receipt["receipt_sha256"] = hashlib.sha256(_canonical_json(unsigned)).hexdigest()
    _atomic_bytes(
        receipt_path,
        json.dumps(receipt, ensure_ascii=False, indent=2).encode("utf-8") + b"\n",
    )
    latest_path = directory.parent / "async_test_latest.json"
    latest = {
        "schema": "async_test_latest.v1",
        "run_id": run_id,
        "receipt_path": str(receipt_path),
        "receipt_sha256": receipt["receipt_sha256"],
    }
    _atomic_bytes(latest_path, json.dumps(latest, indent=2).encode("utf-8") + b"\n")
    return {**receipt, "receipt_path": str(receipt_path)}


def _validate_run_bounds(timeout, output_limit):
    if (
        not isinstance(timeout, (int, float))
        or isinstance(timeout, bool)
        or not math.isfinite(timeout)
        or timeout <= 0
        or timeout > 3600
        or not isinstance(output_limit, int)
        or isinstance(output_limit, bool)
        or output_limit < 0
        or output_limit > MAX_OUTPUT_BYTES
    ):
        raise ValueError("Timeout or output limit is outside the supported range")


def _prepare_run_candidate(root, manifest, argv):
    try:
        expected, drift = _candidate_hashes(root, manifest)
    except (TypeError, ValueError) as exc:
        return {}, "invalid_manifest", str(exc)
    if manifest is not None and manifest.get("tests_argv") != argv:
        return (
            {},
            "invalid_manifest",
            "actual argv differs from candidate manifest tests_argv",
        )
    return expected, "candidate_drift" if drift else "not_started", None


class _TestProcess:
    """Own the subprocess, capture pipe and cleanup state for one test run."""

    def __init__(self, run_id, output_limit):
        self.run_id = run_id
        self.output_limit = output_limit
        self.group_cleanup = _supports_unreaped_group_cleanup()
        self.capture = tempfile.TemporaryFile(mode="w+b")
        self.proc = None
        self.reader = None
        self.captured = 0
        self.output_seen = 0
        self.output_truncated = False
        self.output = b""
        self.errors = []
        self.status = "not_started"
        self.exit_code = None
        self.cleanup_complete = True
        self.orphaned_descendant = False
        self.orphaned_pipe = False

    @property
    def pid(self):
        return None if self.proc is None else self.proc.pid

    def _drain_output(self):
        assert self.proc is not None and self.proc.stdout is not None
        stream = self.proc.stdout
        try:
            while chunk := stream.read(65536):
                self.output_seen += len(chunk)
                kept = chunk[: self.output_limit - self.captured]
                if kept:
                    self.capture.write(kept)
                    self.captured += len(kept)
                if len(chunk) > len(kept):
                    self.output_truncated = True
        except OSError as exc:
            self.errors.append(f"{type(exc).__name__}: {exc}")
        finally:
            stream.close()

    def _stop_unobservable_child(self):
        self.status = "observation_unsupported"
        self.cleanup_complete = False
        if self.proc.returncode is None:
            try:
                self.proc.terminate()
                self.proc.wait(timeout=2)
            except (subprocess.TimeoutExpired, ProcessLookupError):
                try:
                    self.proc.kill()
                    self.proc.wait(timeout=2)
                except (subprocess.TimeoutExpired, ProcessLookupError):
                    pass
            self.exit_code = self.proc.returncode

    def _reap_exited_group(self):
        # The leader remains unreaped through the check for live descendants.
        group_state = _owned_process_group_present(self.proc.pid)
        if group_state is True:
            self.orphaned_descendant = True
            self.cleanup_complete = _terminate_owned(self.proc)
            self.exit_code = self.proc.returncode
        elif group_state is False:
            try:
                self.proc.wait(timeout=2)
            except subprocess.TimeoutExpired:
                self.cleanup_complete = False
        else:
            self.cleanup_complete = False

    def _wait(self, deadline, cancel_event):
        self.status = "completed"
        while True:
            supported, observed_exit = _observe_child_exit(self.proc)
            if not supported:
                self._stop_unobservable_child()
                return
            if observed_exit is not None:
                self.exit_code = observed_exit
                if self.group_cleanup:
                    self._reap_exited_group()
                return
            if cancel_event is not None and cancel_event.is_set():
                self.status = "cancelled"
                break
            if time.monotonic() >= deadline:
                self.status = "timed_out"
                break
            time.sleep(0.02)
        self.cleanup_complete = _terminate_owned(self.proc)
        self.exit_code = self.proc.returncode

    def _finish_capture(self):
        self.reader.join(timeout=2)
        self.orphaned_pipe = self.reader.is_alive()
        if self.orphaned_pipe:
            self.cleanup_complete = False
        if self.reader.is_alive() and not self.group_cleanup:
            self.cleanup_complete = (
                _terminate_owned(self.proc) and self.cleanup_complete
            )
            self.reader.join(timeout=2)
            if self.reader.is_alive():
                self.cleanup_complete = False
                self.errors.append("output reader did not reach EOF")
        elif not self.reader.is_alive():
            self.orphaned_pipe = False
        self.capture.flush()
        self.capture.seek(0)
        self.output = self.capture.read(self.output_limit)

    def execute(self, argv, root, deadline, cancel_event):
        try:
            self.proc = subprocess.Popen(
                argv,
                cwd=str(root),
                stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                shell=False,
                start_new_session=self.group_cleanup,
                close_fds=True,
            )
        except (OSError, ValueError) as exc:
            self.errors.append(f"{type(exc).__name__}: {exc}")
            return
        self.reader = threading.Thread(
            target=self._drain_output, name=f"test-output-{self.run_id}", daemon=True
        )
        self.reader.start()
        self._wait(deadline, cancel_event)
        self._finish_capture()

    def result_status(self, source_matches):
        if self.proc is None:
            return "spawn_error"
        if not source_matches:
            return "source_drift"
        if self.status in {"timed_out", "cancelled"}:
            return self.status
        if not self.cleanup_complete:
            return "cleanup_incomplete"
        if self.orphaned_pipe or self.orphaned_descendant:
            return "orphaned_descendant"
        if os.name == "posix" and not self.group_cleanup:
            return "cleanup_scope_unsupported"
        return "completed" if self.exit_code == 0 else "failed"

    def close_capture(self):
        if self.reader is None or not self.reader.is_alive():
            self.capture.close()


def run_tests_sync(
    command: list[str],
    timeout: float = 30,
    *,
    repo_path: str | os.PathLike[str] | None = None,
    candidate_manifest: dict[str, Any] | None = None,
    cancel_event: threading.Event | None = None,
    output_limit: int = MAX_OUTPUT_BYTES,
    _execution_mode: str = "blocking",
) -> dict[str, Any]:
    """Synchronously execute argv with bounded output and per-run receipt."""
    started = time.monotonic()
    run_id = uuid.uuid4().hex
    run = _TestProcess(run_id, output_limit)
    try:
        root = _safe_repo(repo_path)
        directory = _runs_directory(root)
        argv = _validate_command(command)
        _validate_run_bounds(timeout, output_limit)
        expected, candidate_status, candidate_error = _prepare_run_candidate(
            root, candidate_manifest, argv
        )
        manifest_digest = (
            candidate_manifest.get("manifest_sha256")
            if isinstance(candidate_manifest, dict)
            else None
        )
        if candidate_status != "not_started":
            receipt = {
                "schema": "async_test_run.v1",
                "run_id": run_id,
                "status": candidate_status,
                "passed": False,
                "process_status": "not_started",
                "exit_code": None,
                "process_pid": None,
                "duration_s": round(time.monotonic() - started, 3),
                "execution_mode": _execution_mode,
                "argv": command,
                "cwd": str(root),
                "candidate_manifest_sha256": manifest_digest,
                "candidate_binding": {
                    "status": "invalid" if candidate_error else "drifted_before_run",
                    "error": candidate_error,
                },
                "cleanup_complete": True,
                "rule_version": RUNNER_RULE_VERSION,
            }
            return _write_receipt(directory, run_id, receipt, run.output)

        run.execute(argv, root, started + float(timeout), cancel_event)
        binding_status = "unknown"
        observed, source_matches = {}, True
        if run.proc is None:
            expected = {}
        else:
            observed, source_matches = _hash_after(root, expected)
            if not source_matches:
                binding_status = "drifted_after_run"
            elif candidate_manifest is not None:
                binding_status = "matched"
        status = run.result_status(source_matches)
        receipt = {
            "schema": "async_test_run.v1",
            "run_id": run_id,
            "status": status,
            "passed": status == "completed"
            and run.exit_code == 0
            and run.cleanup_complete,
            "process_status": run.status,
            "exit_code": run.exit_code,
            "process_pid": run.pid,
            "duration_s": round(time.monotonic() - started, 3),
            "execution_mode": _execution_mode,
            "argv": argv,
            "cwd": str(root),
            "candidate_manifest_sha256": manifest_digest,
            "candidate_binding": {
                "status": binding_status,
                "expected": expected,
                "observed_after": observed,
            },
            "output_truncated": run.output_truncated or run.output_seen > output_limit,
            "output_bytes_seen": run.output_seen,
            "cleanup_complete": run.cleanup_complete,
            "cleanup_scope": "owned_process_group"
            if run.group_cleanup
            else "direct_child_only",
            "rule_version": RUNNER_RULE_VERSION,
            "errors": run.errors,
        }
        return _write_receipt(directory, run_id, receipt, run.output)
    except (OSError, ValueError) as exc:
        if run.proc is not None and run.proc.returncode is None:
            run.cleanup_complete = _terminate_owned(run.proc)
        return {
            "schema": "async_test_run.v1",
            "run_id": run_id,
            "status": "runner_error",
            "passed": False,
            "process_status": "cancelled" if run.proc is not None else "not_started",
            "exit_code": None if run.proc is None else run.proc.returncode,
            "process_pid": run.pid,
            "cwd": str(repo_path) if repo_path is not None else str(REPO_ROOT),
            "duration_s": round(time.monotonic() - started, 3),
            "execution_mode": _execution_mode,
            "cleanup_complete": run.cleanup_complete,
            "errors": [f"{type(exc).__name__}: {exc}"],
            "rule_version": RUNNER_RULE_VERSION,
        }
    finally:
        run.close_capture()


def run_tests_async(
    command: list[str],
    timeout: float = 30,
    *,
    repo_path: str | os.PathLike[str] | None = None,
    candidate_manifest: dict[str, Any] | None = None,
    cancel_event: threading.Event | None = None,
    output_limit: int = MAX_OUTPUT_BYTES,
) -> dict[str, Any]:
    """Blocking compatibility wrapper; no background job is started."""
    result = run_tests_sync(
        command,
        timeout,
        repo_path=repo_path,
        candidate_manifest=candidate_manifest,
        cancel_event=cancel_event,
        output_limit=output_limit,
        _execution_mode="blocking_compat",
    )
    return result


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Run one test command and save bounded per-run evidence"
    )
    parser.add_argument("--repo", default=str(REPO_ROOT))
    parser.add_argument("--timeout", type=float, default=30)
    parser.add_argument("cmd", nargs=argparse.REMAINDER)
    args = parser.parse_args(argv)
    command = args.cmd or [
        sys.executable,
        "-m",
        "pytest",
        "tests/test_spatial_fetch_eval.py",
        "-q",
    ]
    result = run_tests_async(command, args.timeout, repo_path=args.repo)
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0 if result.get("passed") is True else 1


if __name__ == "__main__":
    raise SystemExit(main())
