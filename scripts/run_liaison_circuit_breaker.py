#!/usr/bin/env python3
"""Task-bound, evidence-reporting circuit for explicit Liaison work.

Evaluation reports evidence. An explicit one-shot approval or saved-receipt
review may accept one exact pending station result after all four gates pass.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import stat
import subprocess
import sys
import tempfile
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath
from typing import Any

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from anisguard.core.managed_change_validation import (  # noqa: E402
    CIRCUIT_SHIELD_RULE_VERSION,
    validate_circuit_candidates,
)
from anisguard.liaison import (  # noqa: E402 - exact repository root precedes local imports
    liaison_station,
)
from scripts.async_test_runner import (  # noqa: E402
    RUNNER_RULE_VERSION,
    manifest_input_hashes,
    run_tests_sync,
)
from scripts.check_call_invariants import (  # noqa: E402
    CALL_RULE_VERSION,
    check_candidate_invariants,
)
from scripts.preflight_syntax_check import check_powershell_syntax  # noqa: E402

CIRCUIT_RULE_VERSION = "task-bound-circuit-v4"
GATE_RULE_VERSIONS = {
    "syntax": "python-powershell-ast-candidate-bytes-v2",
    "call_invariants": CALL_RULE_VERSION,
    "protection": CIRCUIT_SHIELD_RULE_VERSION,
    "tests": "isolated-circuit-pytest-v1",
}
DEFAULT_TEST_ARGV = [
    sys.executable,
    "-m",
    "pytest",
    "tests/test_source_lens_reuse.py",
    "tests/test_liaison_activity_viewer.py",
    "-q",
]
_PYTEST_BOOTSTRAP = """\
import os
import sys
import tempfile
from pathlib import Path

repo = Path(sys.argv[1])
if repo != repo.resolve(strict=True) or Path.cwd() != repo:
    raise SystemExit("Circuit test repository differs from the verified root")
for name in tuple(os.environ):
    if name.startswith("PYTEST_"):
        del os.environ[name]
os.environ["PYTEST_DISABLE_PLUGIN_AUTOLOAD"] = "1"
sys.path[:] = [entry for entry in sys.path if entry != str(repo)]
import pytest
sys.path.insert(0, str(repo))

class RunReceipt:
    passed = 0

    def pytest_runtest_logreport(self, report):
        if report.when == "call" and report.passed and not hasattr(report, "wasxfail"):
            self.passed += 1

receipt = RunReceipt()
with tempfile.TemporaryDirectory(prefix="anisguard-circuit-pycache-") as cache:
    # Read current product sources even if their normal bytecode cache is stale.
    sys.pycache_prefix = cache
    sys.dont_write_bytecode = True
    result = pytest.main([
        "-q", "-c", os.devnull, "--rootdir", str(repo), "--noconftest",
        "--import-mode=importlib", "-p", "no:cacheprovider", "--", *sys.argv[2:],
    ], plugins=[receipt])
print(f"anisguard-pytest: passed={receipt.passed} exit={int(result)}", flush=True)
raise SystemExit(result)
"""
MAX_CANDIDATES = 64
MAX_CANDIDATE_BYTES = 16 * 1024 * 1024
RECEIPT_DIR = REPO_ROOT / ".codex" / "recovery"
CIRCUIT_RECEIPT = RECEIPT_DIR / "circuit_breaker_latest.json"
RUN_RECEIPT_RELATIVE = Path(".codex/recovery/circuit_breaker_runs")
_SHA = set("0123456789abcdef")


def _valid_hash(value: Any) -> bool:
    return isinstance(value, str) and len(value) == 64 and set(value) <= _SHA


def _canonical(value: Any) -> bytes:
    return json.dumps(
        value, sort_keys=True, separators=(",", ":"), ensure_ascii=False
    ).encode("utf-8")


def _digest(value: Any) -> str:
    return hashlib.sha256(_canonical(value)).hexdigest()


def _safe_root(repo_path: str | os.PathLike[str]) -> Path:
    original = Path(repo_path)
    root = original.resolve(strict=True)
    if (
        not root.is_dir()
        or (original.is_absolute() and str(original) != str(root))
        or (not original.is_absolute() and ".." in original.parts)
    ):
        raise ValueError("Use an exact canonical repository directory")
    return root


def _normalized_relative(root: Path, path: Path) -> str:
    try:
        relative = path.relative_to(root).as_posix()
    except ValueError as exc:
        raise ValueError("Candidate path is outside the repository") from exc
    rel = PurePosixPath(relative)
    if (
        not rel.parts
        or "\\" in relative
        or rel.is_absolute()
        or rel.as_posix() != relative
        or any(part in {"", ".", ".."} for part in rel.parts)
    ):
        raise ValueError("Candidate path is not normalized")
    return relative


def _read_candidate(root: Path, relative: str) -> bytes:
    if (
        os.name != "posix"
        or not hasattr(os, "O_NOFOLLOW")
        or not hasattr(os, "O_DIRECTORY")
    ):
        raise OSError("no-follow candidate reads are unavailable on this platform")
    if (
        not isinstance(relative, str)
        or _normalized_relative(root, root / relative) != relative
    ):
        raise ValueError("candidate path is not normalized")
    parts = PurePosixPath(relative).parts
    directory_fd = os.open(root, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    file_fd = -1
    try:
        for part in parts[:-1]:
            child = os.open(
                part, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=directory_fd
            )
            os.close(directory_fd)
            directory_fd = child
        file_fd = os.open(
            parts[-1], os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=directory_fd
        )
        before = os.fstat(file_fd)
        if not stat.S_ISREG(before.st_mode) or before.st_size > MAX_CANDIDATE_BYTES:
            raise OSError("candidate is not a bounded regular file")
        chunks: list[bytes] = []
        size = 0
        while True:
            block = os.read(file_fd, min(65536, MAX_CANDIDATE_BYTES + 1 - size))
            if not block:
                break
            chunks.append(block)
            size += len(block)
            if size > MAX_CANDIDATE_BYTES:
                raise OSError("candidate exceeds the read limit")
        after = os.fstat(file_fd)
        named = os.stat(parts[-1], dir_fd=directory_fd, follow_symlinks=False)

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

        data = b"".join(chunks)
        if (
            not (before_identity == after_identity == named_identity)
            or len(data) != after.st_size
        ):
            raise OSError("candidate changed during read")
        return data
    finally:
        if file_fd >= 0:
            os.close(file_fd)
        os.close(directory_fd)


def _git_preimage(root: Path, relative: str) -> tuple[bytes | None, str]:
    """Return HEAD bytes or an explicit absent/unknown preimage state."""
    head = subprocess.run(
        ["git", "rev-parse", "--show-toplevel", "--verify", "HEAD"],
        cwd=root,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        timeout=5,
        check=False,
    )
    lines = head.stdout.splitlines()
    if head.returncode != 0 or len(lines) != 2 or os.fsencode(root) != lines[0]:
        return None, "unknown"
    revision = lines[1].decode("ascii")
    entry = subprocess.run(
        ["git", "--literal-pathspecs", "ls-tree", "-z", revision, "--", relative],
        cwd=root,
        capture_output=True,
        timeout=5,
        check=False,
    )
    if entry.returncode != 0:
        return None, "unknown"
    if not entry.stdout:
        return b"", "absent"
    header, _, name = entry.stdout.rstrip(b"\0").partition(b"\t")
    fields = header.split()
    if (
        len(fields) != 3
        or fields[0] not in {b"100644", b"100755"}
        or os.fsencode(relative) != name
    ):
        return None, "unknown"
    blob = fields[2].decode("ascii")
    size = subprocess.run(
        ["git", "cat-file", "-s", blob],
        cwd=root,
        capture_output=True,
        timeout=5,
        check=False,
    )
    if (
        size.returncode != 0
        or not size.stdout.strip().isdigit()
        or int(size.stdout) > MAX_CANDIDATE_BYTES
    ):
        return None, "unknown"
    result = subprocess.run(
        ["git", "cat-file", "blob", blob],
        cwd=root,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        timeout=5,
        check=False,
    )
    if result.returncode == 0:
        return result.stdout, "present"
    return None, "unknown"


def _git_candidate_paths(root: Path) -> tuple[list[str], list[str]]:
    errors: list[str] = []
    changed: set[str] = set()
    commands = (
        ["git", "diff", "--name-only", "-z", "--no-renames", "HEAD"],
        ["git", "ls-files", "-z", "--others", "--exclude-standard"],
    )
    for command in commands:
        try:
            result = subprocess.run(
                command,
                cwd=root,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                timeout=5,
                check=False,
            )
        except (OSError, subprocess.TimeoutExpired) as exc:
            errors.append(f"{command[1]}: {type(exc).__name__}")
            continue
        if result.returncode != 0:
            errors.append(f"{command[1]}: exit {result.returncode}")
            continue
        try:
            lines = [
                item.decode("utf-8", errors="strict")
                for item in result.stdout.split(b"\0")
                if item
            ]
        except UnicodeDecodeError:
            errors.append(f"{command[1]}: non-UTF-8 path output")
            continue
        changed.update(line for line in lines if line)
    return sorted(changed), errors


def _discover_candidate_paths(root: Path) -> tuple[list[Path], list[str]]:
    core_names = [
        "server.py",
        "anisguard/liaison/liaison_station.py",
        "anisguard/liaison/liaison_activity_viewer.py",
        "anisguard/sourcelens/source_lens_reuse.py",
        "scripts/run_liaison_circuit_breaker.py",
        "scripts/preflight_syntax_check.py",
        "scripts/check_call_invariants.py",
        "scripts/connect_anisguard.py",
        "scripts/async_test_runner.py",
        "anisguard/core/managed_change_validation.py",
    ]
    paths = {root / name for name in core_names if (root / name).is_file()}
    changed, errors = _git_candidate_paths(root)
    for relative in changed:
        try:
            path = root / relative
            if path.suffix.lower() in {
                ".py",
                ".js",
                ".mjs",
                ".ts",
                ".ps1",
                ".psm1",
                ".sql",
            }:
                if path.exists() and path.is_file():
                    paths.add(path)
        except OSError:
            continue
    ordered = sorted(paths, key=lambda item: item.relative_to(root).as_posix())
    if len(ordered) > MAX_CANDIDATES:
        errors.append(f"candidate set exceeds {MAX_CANDIDATES} file bound")
    return ordered[:MAX_CANDIDATES], errors


def get_changed_or_core_files(repo_path: Path) -> list[Path]:
    """Return core files plus tracked and untracked candidates beneath repo_path."""
    root = _safe_root(repo_path)
    return _discover_candidate_paths(root)[0]


def _candidate_records(
    root: Path,
    files: list[Path],
    preimages: dict[str, bytes] | None = None,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[str]]:
    validation_files: list[dict[str, Any]] = []
    manifest_files: list[dict[str, Any]] = []
    errors: list[str] = []
    seen: set[str] = set()
    if len(files) > MAX_CANDIDATES:
        errors.append(f"candidate set exceeds {MAX_CANDIDATES} file bound")
    for path in sorted(files, key=lambda item: str(item))[:MAX_CANDIDATES]:
        try:
            relative = _normalized_relative(root, path)
            if relative in seen:
                raise ValueError("duplicate candidate path")
            seen.add(relative)
            candidate_bytes = _read_candidate(root, relative)
            if preimages is None:
                before_bytes, before_state = _git_preimage(root, relative)
            else:
                before_bytes, before_state = preimages[relative], "present"
            candidate_sha = hashlib.sha256(candidate_bytes).hexdigest()
            before_sha = (
                hashlib.sha256(before_bytes).hexdigest()
                if before_bytes is not None
                else None
            )
        except (OSError, KeyError, ValueError, subprocess.TimeoutExpired) as exc:
            errors.append(f"{path}: {type(exc).__name__}: {exc}")
            continue
        validation_files.append(
            {
                "path": relative,
                "before_bytes": before_bytes,
                "candidate_bytes": candidate_bytes,
                "before_sha256": before_sha,
                "before_state": before_state,
                "candidate_sha256": candidate_sha,
            }
        )
        manifest_files.append(
            {
                "path": relative,
                "before_sha256": before_sha,
                "before_state": before_state,
                "candidate_sha256": candidate_sha,
            }
        )
    return validation_files, manifest_files, errors


def _station_binding(
    repo: Path, objective_id: str
) -> tuple[dict[str, Any], dict[str, bytes]]:
    view = liaison_station.inspect(repo, objective_id)
    if view.get("repo_scope") != str(repo) or len(view.get("objectives", [])) != 1:
        raise ValueError("station objective scope is unavailable")
    row = view["objectives"][0]
    if row.get("objective_id") != objective_id or row.get("state") != "awaiting-review":
        raise ValueError("station objective is not awaiting this exact review")
    workers = row.get("workers")
    if not isinstance(workers, list) or not workers:
        raise ValueError("station objective has no completed worker task")
    pending = [worker for worker in workers if worker.get("review_pending") is True]
    if len(pending) != 1:
        raise ValueError("station objective has no unique pending worker step")
    worker = pending[0]
    request_id = worker.get("request_id")
    expected_result = worker.get("result_sha256")
    if (
        worker.get("state") != "completed"
        or not isinstance(request_id, str)
        or not expected_result
    ):
        raise ValueError("station worker result is not complete and reviewable")
    live = liaison_station.result_for_review(repo, objective_id, request_id)
    if (
        live.get("repo_scope") != str(repo)
        or live.get("objective_id") != objective_id
        or live.get("request_id") != request_id
        or not isinstance(live.get("task_id"), str)
        or not isinstance(live.get("envelope_hash"), str)
    ):
        raise ValueError("live station request identity differs")
    result = live.get("result")
    result_sha = result.get("answer_sha256") if isinstance(result, dict) else None
    if not isinstance(result_sha, str) or result_sha != expected_result:
        raise ValueError("live station result hash differs from pending review")
    objective_sha = row.get("plan_sha256")
    allowed_paths = live.get("allowed_paths")
    if (
        not _valid_hash(objective_sha)
        or not isinstance(allowed_paths, list)
        or not allowed_paths
    ):
        raise ValueError("station plan hash or candidate scope is unavailable")
    identity = {
        "repo_scope": str(repo),
        "objective_id": objective_id,
        "objective_sha256": objective_sha,
        "task_id": live["task_id"],
        "request_id": request_id,
        "request_sha256": live["envelope_hash"],
        "result_sha256": result_sha,
        "execution_provider": live.get("execution_provider"),
        "allowed_paths": sorted(allowed_paths),
    }
    try:
        proof, preimages = liaison_station.circuit_inputs_for_review(
            repo, objective_id, request_id
        )
    except (liaison_station.liaison.LiaisonError, OSError, ValueError) as exc:
        return {**identity, "managed_inputs_error": str(exc)}, {}
    return {**identity, "managed_inputs": proof}, preimages


def _circuit_syntax_check(path, content):
    suffix = PurePosixPath(path).suffix.lower()
    try:
        if suffix in {".py", ".pyw"}:
            compile(content, path, "exec")
            return "pass", None
        if suffix in {".ps1", ".psm1", ".psd1"}:
            result = check_powershell_syntax(content.decode("utf-8"), path)
            details = result.get("errors") or result.get("limitations") or []
            return result["status"], "; ".join(details)
    except SyntaxError as error:
        return (
            "fail",
            f"Python syntax error at {error.lineno}:{error.offset}: {error.msg}",
        )
    except UnicodeDecodeError:
        return "fail", "PowerShell candidate bytes are not UTF-8"
    except RecursionError:
        return "unknown", "parser depth exceeded"
    return "unknown", "parser unavailable for this source language"


def run_gate1_syntax(repo_path: Path, files: list[dict[str, Any]]) -> dict[str, Any]:
    checked, errors, unavailable = [], [], []
    for record in files:
        path = record["path"]
        outcome, reason = _circuit_syntax_check(path, record["candidate_bytes"])
        if outcome == "pass":
            checked.append(path)
        elif outcome == "fail":
            errors.append(f"{path}: {reason}")
        else:
            unavailable.append(f"{path}: {reason}")
    status = "fail" if errors else "unknown" if unavailable or not checked else "pass"
    return {
        "gate": 1,
        "name": "Candidate-byte syntax",
        "status": status,
        "passed": status == "pass",
        "files_checked": checked,
        "errors": errors + unavailable,
        "rule_version": GATE_RULE_VERSIONS["syntax"],
    }


def run_gate2_call_invariants(
    repo_path: Path,
    files: list[dict[str, Any]],
) -> dict[str, Any]:
    proof = check_candidate_invariants(files)
    return {
        "gate": 2,
        "name": "Candidate call and route invariants",
        "status": proof["status"],
        "passed": proof["status"] == "pass",
        "files": proof["files"],
        "rule_version": proof["rule_version"],
        "repo_scope": str(repo_path),
    }


def run_gate3_backend_shields(
    repo_path: Path,
    validation: dict[str, Any] | None,
    outer_candidates: list[dict[str, Any]],
) -> dict[str, Any]:
    status, reason = "unknown", "candidate shield evidence is missing or differs"
    if isinstance(validation, dict) and (
        validation.get("schema") == "managed_circuit_candidate_validation.v1"
        and validation.get("rule_version") == GATE_RULE_VERSIONS["protection"]
        and validation.get("repo_scope") == str(repo_path)
        and validation.get("report_sha256")
        == _digest(
            {key: value for key, value in validation.items() if key != "report_sha256"}
        )
    ):
        rows = validation.get("candidate_files", [])
        identities = [
            {key: row.get(key) for key in item}
            for row, item in zip(rows, outer_candidates)
        ]
        if len(rows) == len(outer_candidates) and identities == outer_candidates:
            states = {state for row in rows for state in row["rules"].values()}
            if "fail" in states and validation.get("overall_status") == "fail":
                status, reason = (
                    "fail",
                    "candidate introduced a recognized shield violation",
                )
            elif states == {"pass"} and validation.get("overall_status") == "pass":
                status, reason = (
                    "pass",
                    "applicable candidate shield rules found zero introduced violations",
                )
    return {
        "gate": 3,
        "name": "Candidate protection checks",
        "status": status,
        "passed": status == "pass",
        "reason": reason,
        "validator_report_sha256": validation.get("report_sha256")
        if isinstance(validation, dict)
        else None,
        "rule_version": GATE_RULE_VERSIONS["protection"],
    }


def _selected_test_paths(argv: list[str]) -> list[str]:
    """Treat existing pytest argv as file selectors for the fixed circuit runner."""
    index = 2 if argv[1:2] == ["-I"] else 1
    if (
        len(argv) < index + 3
        or argv[index : index + 2] != ["-m", "pytest"]
        or Path(argv[0]).resolve() != Path(sys.executable).resolve()
    ):
        raise ValueError(
            "a test command must identify this Python's pytest module and exact test files"
        )
    paths = []
    index += 2
    while index < len(argv):
        arg = argv[index]
        index += 1
        if arg in {"-q", "-v", "--disable-warnings"}:
            continue
        if arg == "-p" and argv[index : index + 1] == ["no:cacheprovider"]:
            index += 1
            continue
        paths.append(arg)
    return paths


def _test_inputs(root: Path, paths) -> dict[str, str]:
    if not paths:
        raise ValueError("test command does not select any explicit test source files")
    inputs = {}
    for target in paths:
        path = PurePosixPath(target)
        if (
            target.startswith("-")
            or "::" in target
            or not path.name.startswith("test_")
            or path.suffix != ".py"
            or target in inputs
        ):
            raise ValueError("test targets must be distinct repository test files")
        inputs[target] = hashlib.sha256(_read_candidate(root, target)).hexdigest()
    return inputs


def _circuit_test_argv(root: Path, inputs: dict[str, str]) -> list[str]:
    return [sys.executable, "-I", "-c", _PYTEST_BOOTSTRAP, str(root), *sorted(inputs)]


def run_gate4_integration_tests(
    repo_path: Path,
    test_cmd: list[str],
    candidate_manifest: dict[str, Any],
) -> dict[str, Any]:
    gate = {
        "gate": 4,
        "name": "Candidate-bound integration tests",
        "status": "unknown",
        "passed": False,
        "argv": test_cmd,
        "rule_version": GATE_RULE_VERSIONS["tests"],
    }
    inputs = candidate_manifest.get("test_files")
    if not inputs or test_cmd != _circuit_test_argv(repo_path, inputs):
        return {**gate, "reason": candidate_manifest.get("test_binding_error")}
    result = run_tests_sync(
        test_cmd,
        timeout=30,
        repo_path=repo_path,
        candidate_manifest=candidate_manifest,
    )
    gate["runner"] = result
    if result.get("status") == "completed" and result.get("passed") is True:
        passed, reason = _verify_test_receipt(
            repo_path, {"gates": [gate]}, candidate_manifest
        )
        return {
            **gate,
            "status": "pass" if passed else "unknown",
            "passed": passed,
            "reason": reason,
        }
    if result.get("status") in {
        "failed",
        "timed_out",
        "cancelled",
        "source_drift",
        "candidate_drift",
        "invalid_manifest",
        "spawn_error",
        "cleanup_incomplete",
        "orphaned_descendant",
    }:
        gate["status"] = "fail"
    return gate


def _per_run_directory(root: Path) -> Path:
    if os.name != "posix":
        raise OSError("Private circuit receipts require POSIX permissions")
    current = root
    for part in RUN_RECEIPT_RELATIVE.parts:
        current = current / part
        if not current.exists():
            current.mkdir(mode=0o700)
        if current.is_symlink() or not current.is_dir():
            raise OSError("Circuit receipt path is unsafe")
    if current.stat().st_uid != os.getuid() or current.stat().st_mode & 0o077:
        raise OSError("Circuit run directory must be private to its owner")
    return current


def _atomic_json(path: Path, value: dict[str, Any]) -> None:
    fd, tmp = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=path.parent)
    try:
        os.fchmod(fd, 0o600)
        with os.fdopen(fd, "wb") as stream:
            stream.write(
                json.dumps(value, ensure_ascii=False, indent=2).encode("utf-8") + b"\n"
            )
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(tmp, path)
        dfd = os.open(path.parent, os.O_RDONLY | getattr(os, "O_DIRECTORY", 0))
        try:
            os.fsync(dfd)
        finally:
            os.close(dfd)
    finally:
        try:
            os.unlink(tmp)
        except FileNotFoundError:
            pass


def _candidate_validation_report(
    root: Path,
    files: list[dict[str, Any]],
) -> tuple[dict[str, Any] | None, str | None]:
    try:
        return validate_circuit_candidates(str(root), files), None
    except (ImportError, OSError, ValueError, RecursionError) as exc:
        return None, f"{type(exc).__name__}: {exc}"


def _proof_covers_candidates(proof, identities):
    if not isinstance(proof, dict) or not identities:
        return False
    files = proof.get("candidate_files", [])
    return len(files) == len(identities) and all(
        {key: row.get(key) for key in identity} == identity
        for row, identity in zip(files, identities)
    )


def _bound_candidates(root, objective_id, files, expected_binding=None):
    task_binding, task_error, preimages = None, None, None
    if objective_id is not None:
        try:
            task_binding, preimages = _station_binding(root, objective_id)
        except (liaison_station.liaison.LiaisonError, OSError, ValueError) as exc:
            task_error = f"{type(exc).__name__}: {exc}"
    if expected_binding is not None and (
        task_binding != expected_binding or not task_binding.get("managed_inputs")
    ):
        raise ValueError("Station objective, request, or managed audit binding changed")
    if task_binding and "managed_inputs" in task_binding:
        proof = task_binding["managed_inputs"]
        authorized = [root / row["path"] for row in proof["candidate_files"]]
        validation, identities, errors = _candidate_records(root, authorized, preimages)
        if files is not None and sorted(files) != authorized:
            errors.append("supplied candidates differ from the exact managed edits")
        if not _proof_covers_candidates(proof, identities):
            errors.append("managed candidate or preimage bytes drifted")
    else:
        paths, errors = (
            _discover_candidate_paths(root) if files is None else (files, [])
        )
        validation, identities, read_errors = _candidate_records(root, paths)
        errors.extend(read_errors)
    return task_binding, task_error, validation, identities, errors


def _bound_test_selection(root, objective_id, task_binding, test_cmd):
    proof = (task_binding or {}).get("managed_inputs")
    if objective_id is not None and proof is None:
        return [], {}, "no owner-selected tests are bound to a managed station edit"
    try:
        paths = (
            list(proof["test_files"])
            if proof and test_cmd is None
            else _selected_test_paths(
                DEFAULT_TEST_ARGV if test_cmd is None else test_cmd
            )
        )
        tests = _test_inputs(root, paths)
    except (OSError, ValueError) as exc:
        return [], {}, str(exc)
    if proof is not None and tests != proof["test_files"]:
        return (
            [],
            {},
            "selected files or hashes differ from the owner-approved station tests",
        )
    return _circuit_test_argv(root, tests), tests, None


def evaluate_circuit(
    repo_path: Path,
    test_cmd: list[str] | None = None,
    objective_id: str | None = None,
    files: list[Path] | None = None,
    *,
    expected_binding: dict[str, Any] | None = None,
) -> dict[str, Any]:
    root = _safe_root(repo_path)
    task_binding, task_error, validation_files, manifest_files, candidate_errors = (
        _bound_candidates(root, objective_id, files, expected_binding)
    )
    if expected_binding is not None and candidate_errors:
        raise ValueError("Station candidate bytes changed before audit")
    validation_report, validation_error = _candidate_validation_report(
        root, validation_files
    )
    argv, test_files, test_error = _bound_test_selection(
        root, objective_id, task_binding, test_cmd
    )

    g1 = run_gate1_syntax(root, validation_files)
    g2 = run_gate2_call_invariants(root, validation_files)
    g3 = run_gate3_backend_shields(root, validation_report, manifest_files)
    if validation_error:
        g3.update(status="unknown", passed=False, reason=validation_error)
    if candidate_errors:
        for gate in (g1, g2, g3):
            if gate["status"] == "pass":
                gate.update(status="unknown", passed=False)
        g1["errors"].extend(candidate_errors)

    manifest = {
        "schema": "circuit_candidate_manifest.v1",
        "repo_scope": str(root),
        "task_binding": task_binding,
        "candidate_files": manifest_files,
        "candidate_set_complete": not candidate_errors,
        "candidate_set_errors": candidate_errors,
        "validator_report_sha256": validation_report.get("report_sha256")
        if validation_report
        else None,
        "tests_argv": argv,
        "test_files": test_files,
        "test_binding_error": test_error,
        "call_invariant_sha256": _digest(g2),
        "rule_versions": {"circuit": CIRCUIT_RULE_VERSION, **GATE_RULE_VERSIONS},
    }
    manifest["manifest_sha256"] = _digest(manifest)

    g4 = run_gate4_integration_tests(root, argv, manifest)
    statuses = [gate["status"] for gate in (g1, g2, g3, g4)]
    healthy = all(value == "pass" for value in statuses)
    status = "PASS" if healthy else "TRIPPED" if "fail" in statuses else "UNKNOWN"
    run_id = uuid.uuid4().hex
    report: dict[str, Any] = {
        "schema": "liaison_circuit_report.v1",
        "rule_version": CIRCUIT_RULE_VERSION,
        "run_id": run_id,
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "repo_scope": str(root),
        "status": status,
        "circuit_healthy": healthy,
        "station_decision_applied": False,
        "reviewable": bool(
            task_binding
            and "managed_inputs" in task_binding
            and validation_report
            and manifest_files
            and all(
                row["before_state"] in {"present", "absent"} for row in manifest_files
            )
            and not candidate_errors
            and g4["status"] == "pass"
        ),
        "task_binding": task_binding,
        "task_binding_error": task_error,
        "candidate_manifest": manifest,
        "candidate_validation": validation_report,
        "candidate_validation_error": validation_error,
        "gates": [g1, g2, g3, g4],
        "summary": {
            "gate1_syntax": g1["status"].upper(),
            "gate2_invariants": g2["status"].upper(),
            "gate3_shields": g3["status"].upper(),
            "gate4_tests": g4["status"].upper(),
        },
    }
    try:
        directory = _per_run_directory(root)
        receipt_path = directory / f"{run_id}.json"
        report["receipt_path"] = str(receipt_path)
        report["report_sha256"] = _digest(report)
        _atomic_json(receipt_path, report)
        latest = {
            "schema": "liaison_circuit_latest.v1",
            "run_id": run_id,
            "receipt_path": str(receipt_path),
            "report_sha256": report["report_sha256"],
        }
        _atomic_json(root / ".codex/recovery/circuit_breaker_latest.json", latest)
    except OSError as exc:
        report["receipt_error"] = f"{type(exc).__name__}: {exc}"
        report["status"] = "UNKNOWN"
        report["circuit_healthy"] = False
        report["reviewable"] = False
    return report


def _verify_report(report: Any, root: Path) -> tuple[bool, str]:
    if (
        not isinstance(report, dict)
        or report.get("schema") != "liaison_circuit_report.v1"
        or report.get("rule_version") != CIRCUIT_RULE_VERSION
    ):
        return False, "circuit report schema is unsupported"
    if report.get("repo_scope") != str(root):
        return False, "circuit report repository differs"
    report_hash = report.get("report_sha256")
    payload = {key: value for key, value in report.items() if key != "report_sha256"}
    if not isinstance(report_hash, str) or report_hash != _digest(payload):
        return False, "circuit report hash differs"
    manifest = report.get("candidate_manifest")
    if (
        not isinstance(manifest, dict)
        or manifest.get("repo_scope") != str(root)
        or manifest.get("rule_versions")
        != {"circuit": CIRCUIT_RULE_VERSION, **GATE_RULE_VERSIONS}
    ):
        return False, "candidate manifest scope is unavailable"
    manifest_hash = manifest.get("manifest_sha256")
    if not isinstance(manifest_hash, str) or manifest_hash != _digest(
        {key: value for key, value in manifest.items() if key != "manifest_sha256"}
    ):
        return False, "candidate manifest hash differs"
    validation = report.get("candidate_validation")
    if isinstance(validation, dict):
        validation_hash = validation.get("report_sha256")
        if (
            manifest.get("validator_report_sha256") != validation_hash
            or not isinstance(validation_hash, str)
            or validation_hash
            != _digest(
                {
                    key: value
                    for key, value in validation.items()
                    if key != "report_sha256"
                }
            )
        ):
            return False, "candidate validator report hash differs"
    return True, "verified"


def _verified_test_artifact(root, relative, limit):
    if os.name != "posix":
        raise ValueError("Private test artifacts require POSIX ownership checks")
    candidate = root / relative
    info = candidate.lstat()
    if (
        not stat.S_ISREG(info.st_mode)
        or info.st_uid != os.getuid()
        or info.st_mode & 0o077
        or info.st_size > limit
    ):
        raise ValueError("test artifact is not an owned private regular file")
    data = _read_candidate(root, relative)
    if len(data) > limit:
        raise ValueError("test artifact exceeded its size limit")
    return data


def _verify_test_receipt(
    root: Path, report: dict[str, Any], manifest: dict[str, Any]
) -> tuple[bool, str]:
    try:
        gate4 = next(gate for gate in report.get("gates", []) if gate.get("gate") == 4)
        result = gate4["runner"]
        receipt_path = Path(result["receipt_path"])
        output_path = Path(result["output_path"])
        run_id = result["run_id"]
        if not isinstance(run_id, str) or len(run_id) != 32 or set(run_id) - _SHA:
            return False, "test run identity is malformed"
        run_relative = Path(".codex/recovery/async_test_runs")
        receipt_relative = run_relative / f"{run_id}.json"
        output_relative = run_relative / f"{run_id}.output"
        if (
            receipt_path != root / receipt_relative
            or output_path != root / output_relative
        ):
            return False, "test artifacts do not match the exact run ID"
        saved = json.loads(
            _verified_test_artifact(root, receipt_relative.as_posix(), 1024 * 1024)
        )
        saved_hash = saved.get("receipt_sha256")
        if not isinstance(saved_hash, str) or saved_hash != _digest(
            {key: value for key, value in saved.items() if key != "receipt_sha256"}
        ):
            return False, "test receipt hash differs"
        output = _verified_test_artifact(root, output_relative.as_posix(), 256 * 1024)
        if len(output) != saved.get("output_bytes") or hashlib.sha256(
            output
        ).hexdigest() != saved.get("output_sha256"):
            return False, "test output artifact hash differs"
        lines = output.rstrip().splitlines()
        if not lines or not re.fullmatch(
            rb"anisguard-pytest: passed=[1-9][0-9]* exit=0", lines[-1]
        ):
            return False, "isolated pytest runner reported no passing test case"
        expected = manifest_input_hashes(manifest)
        inputs = manifest["test_files"]
        if (
            saved.get("schema") != "async_test_run.v1"
            or saved.get("rule_version") != RUNNER_RULE_VERSION
            or saved.get("receipt_path") != str(receipt_path)
            or saved.get("output_path") != str(output_path)
            or saved.get("status") != "completed"
            or saved.get("passed") is not True
            or saved.get("cleanup_complete") is not True
            or saved.get("exit_code") != 0
            or saved.get("cwd") != str(root)
            or saved.get("argv") != manifest.get("tests_argv")
            or saved.get("argv") != _circuit_test_argv(root, inputs)
            or saved.get("candidate_manifest_sha256") != manifest.get("manifest_sha256")
            or saved.get("candidate_binding")
            != {
                "status": "matched",
                "expected": expected,
                "observed_after": expected,
            }
            or saved.get("run_id") != run_id
        ):
            return False, "test receipt does not prove a successful exact-manifest run"
        if gate4.get("runner", {}).get("receipt_sha256") != saved_hash:
            return False, "embedded test receipt hash differs"
        if _test_inputs(root, list(inputs)) != inputs:
            return False, "exact test input files drifted or were not bound"
        return True, "verified"
    except (
        OSError,
        ValueError,
        KeyError,
        TypeError,
        StopIteration,
        AttributeError,
        json.JSONDecodeError,
    ) as exc:
        return False, f"test receipt is unavailable: {type(exc).__name__}"


_REVIEW_FIELDS = frozenset(
    {
        "decision",
        "objective_id",
        "objective_sha256",
        "task_id",
        "request_id",
        "request_sha256",
        "result_sha256",
        "candidate_manifest_sha256",
        "report_sha256",
    }
)


def _current_review_candidates(root: Path, manifest: dict[str, Any]) -> str | None:
    if manifest.get("candidate_files") != sorted(
        manifest.get("candidate_files", []), key=lambda item: item.get("path", "")
    ):
        return "candidate manifest ordering is invalid"
    for row in manifest.get("candidate_files", []):
        if not isinstance(row, dict) or not isinstance(
            row.get("candidate_sha256"), str
        ):
            return "candidate manifest file identity is invalid"
        try:
            data = _read_candidate(root, row["path"])
        except (OSError, ValueError, subprocess.TimeoutExpired):
            return f"candidate source is unavailable: {row.get('path')}"
        if hashlib.sha256(data).hexdigest() != row["candidate_sha256"]:
            return f"candidate source drifted: {row['path']}"
    return None


def _four_pass_gates(root, report, manifest):
    gates = report.get("gates", [])
    validation = report.get("candidate_validation")
    return (
        report.get("status") == "PASS"
        and [gate.get("gate") for gate in gates] == [1, 2, 3, 4]
        and all(
            gate.get("status") == "pass" and gate.get("passed") is True
            for gate in gates
        )
        and _digest(gates[1]) == manifest.get("call_invariant_sha256")
        and run_gate3_backend_shields(root, validation, manifest["candidate_files"])[
            "status"
        ]
        == "pass"
    )


def _review_report_binding(
    root: Path,
    report: dict[str, Any],
    review_action: dict[str, Any],
    objective_filter: str | None,
) -> tuple[dict[str, Any], dict[str, Any]] | str:
    valid, reason = _verify_report(report, root)
    if not valid:
        return reason
    task = report.get("task_binding")
    manifest = report.get("candidate_manifest")
    if not isinstance(task, dict):
        return "report is not bound to an exact station result"
    expected = {
        "objective_id": task.get("objective_id"),
        "objective_sha256": task.get("objective_sha256"),
        "task_id": task.get("task_id"),
        "request_id": task.get("request_id"),
        "request_sha256": task.get("request_sha256"),
        "result_sha256": task.get("result_sha256"),
        "candidate_manifest_sha256": manifest.get("manifest_sha256"),
        "report_sha256": report.get("report_sha256"),
    }
    if any(review_action.get(key) != value for key, value in expected.items()):
        return "review action does not match the exact task and candidate evidence"
    if review_action.get("decision") not in {"accept", "needs_work"}:
        return "unsupported review decision"
    proof = task.get("managed_inputs", {})
    if (
        task != manifest.get("task_binding")
        or task.get("execution_provider") != "codex"
        or not manifest.get("candidate_set_complete")
        or not _proof_covers_candidates(proof, manifest.get("candidate_files", []))
        or proof.get("test_files") != manifest.get("test_files")
        or proof.get("request_sha256") != task.get("request_sha256")
        or not _valid_hash(proof.get("managed_inputs_sha256"))
    ):
        return "report does not cover the exact managed edits and owner-selected tests"
    if objective_filter is not None and objective_filter != task.get("objective_id"):
        return "objective filter differs from report binding"
    if not report.get("reviewable"):
        return "report lacks a completed candidate-bound test and station binding"
    if review_action["decision"] == "accept" and not _four_pass_gates(
        root, report, manifest
    ):
        return "accept requires four verified PASS gates"
    test_ok, test_reason = _verify_test_receipt(root, report, manifest)
    if not test_ok:
        return test_reason
    return task, manifest


def apply_station_reviews(
    repo_path: Path,
    report: dict[str, Any],
    objective_filter: str | None = None,
    *,
    review_action: dict[str, Any] | None = None,
) -> list[dict[str, Any]]:
    """Apply one explicit review only after current station and candidate readback."""
    if review_action is None:
        return [
            {
                "status": "not_applied",
                "reason": "explicit exact-task review action required",
            }
        ]
    root = _safe_root(repo_path)
    if not isinstance(review_action, dict) or set(review_action) != _REVIEW_FIELDS:
        return [
            {
                "status": "refused",
                "reason": "review action fields are incomplete or unsupported",
            }
        ]
    try:
        saved_report = _load_review_receipt(root, report["receipt_path"])
        if saved_report != report:
            raise ValueError("supplied report differs from the saved circuit receipt")
        binding = _review_report_binding(root, report, review_action, objective_filter)
    except (KeyError, TypeError, ValueError, OSError) as exc:
        return [{"status": "refused", "reason": str(exc)}]
    if isinstance(binding, str):
        return [{"status": "refused", "reason": binding}]
    task, manifest = binding
    candidate_error = _current_review_candidates(root, manifest)
    if candidate_error is not None:
        return [{"status": "refused", "reason": candidate_error}]
    try:
        current_task, _ = _station_binding(root, task["objective_id"])
    except Exception as exc:
        return [
            {
                "status": "refused",
                "reason": f"current station result unavailable: {type(exc).__name__}: {exc}",
            }
        ]
    if current_task != task:
        return [
            {
                "status": "refused",
                "reason": "station objective, request, or result changed",
            }
        ]
    evidence = (
        {
            "managed_inputs_sha256": task["managed_inputs"]["managed_inputs_sha256"],
            **{
                key: review_action[key]
                for key in (
                    "objective_sha256",
                    "request_sha256",
                    "candidate_manifest_sha256",
                    "report_sha256",
                )
            },
        }
        if review_action["decision"] == "accept"
        else None
    )
    try:
        result = liaison_station.review(
            root,
            task["objective_id"],
            task["request_id"],
            task["result_sha256"],
            review_action["decision"],
            **({"circuit_evidence": evidence} if evidence is not None else {}),
        )
    except Exception as exc:
        return [
            {
                "status": "refused",
                "reason": f"station review failed: {type(exc).__name__}: {exc}",
            }
        ]
    return _station_review_readback(result, task, review_action["decision"], evidence)


def _station_review_readback(result, task, decision, evidence):
    objective = next(
        (
            row
            for row in result.get("objectives", [])
            if row.get("objective_id") == task["objective_id"]
        ),
        {},
    )
    saved_review = next(
        (
            row.get("review")
            for row in objective.get("workers", [])
            if row.get("request_id") == task["request_id"]
        ),
        None,
    )
    if (
        not isinstance(saved_review, dict)
        or saved_review.get("decision") != decision
        or saved_review.get("result_sha256") != task["result_sha256"]
        or (evidence is not None and saved_review.get("circuit") != evidence)
    ):
        return [
            {
                "status": "unverified",
                "reason": "station returned no matching review readback",
            }
        ]
    return [
        {
            "status": "applied",
            "objective_id": task["objective_id"],
            "request_id": task["request_id"],
            "decision": decision,
            "new_state": objective.get("state"),
        }
    ]


def _load_review_receipt(root: Path, receipt_path: str) -> dict[str, Any]:
    path = Path(receipt_path)
    if path.parent != root / RUN_RECEIPT_RELATIVE or not re.fullmatch(
        r"[0-9a-f]{32}\.json", path.name
    ):
        raise ValueError("Review receipt must be an exact per-run circuit receipt")
    data = _verified_test_artifact(
        root, path.relative_to(root).as_posix(), 4 * 1024 * 1024
    )
    report = json.loads(data)
    valid, reason = _verify_report(report, root)
    if not valid:
        raise ValueError(reason)
    if report.get("run_id") != path.stem or report.get("receipt_path") != str(path):
        raise ValueError("saved circuit receipt path or run ID differs")
    return report


def _review_action_from_args(args: argparse.Namespace) -> dict[str, Any]:
    return {
        "decision": args.review_decision,
        "objective_id": args.review_objective,
        "objective_sha256": args.review_objective_sha256,
        "task_id": args.review_task_id,
        "request_id": args.review_request_id,
        "request_sha256": args.review_request_sha256,
        "result_sha256": args.review_result_sha256,
        "candidate_manifest_sha256": args.review_manifest_sha256,
        "report_sha256": args.review_report_sha256,
    }


def _apply_saved_review(
    repo_path: Path, args: argparse.Namespace, review_action: dict[str, Any]
) -> int:
    if any(value is None for value in review_action.values()):
        print(
            json.dumps(
                {
                    "status": "refused",
                    "reason": "all exact review identity and hash arguments are required",
                }
            )
        )
        return 2
    try:
        report = _load_review_receipt(repo_path, args.review_from)
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        print(json.dumps({"status": "refused", "reason": str(exc)}))
        return 2
    actions = apply_station_reviews(
        repo_path,
        report,
        args.review_objective,
        review_action=review_action,
    )
    applied = bool(actions and actions[0].get("status") == "applied")
    print(
        json.dumps(
            {
                "status": "APPROVED"
                if applied and review_action["decision"] == "accept"
                else actions[0]["status"],
                "station_decision_applied": applied,
                "actions": actions,
            },
            ensure_ascii=False,
            indent=2,
        )
    )
    return 0 if actions and actions[0].get("status") == "applied" else 1


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Run task-bound Liaison circuit evidence"
    )
    parser.add_argument("--repo", default=".")
    parser.add_argument("--once", action="store_true", help="Evaluate once and exit")
    parser.add_argument(
        "--daemon",
        action="store_true",
        help="Continuously evaluate; never reviews objectives",
    )
    parser.add_argument("--interval", type=float, default=5.0)
    parser.add_argument(
        "--objective",
        help="Bind evaluation to one exact awaiting-review station objective",
    )
    parser.add_argument("--quiet", action="store_true")
    parser.add_argument(
        "--approve-on-pass",
        action="store_true",
        help="With --once and --objective, accept the exact station result after all gates pass",
    )
    parser.add_argument(
        "--test-file",
        action="append",
        default=[],
        help="Select an exact repository test_*.py file for the pytest run; repeat as needed",
    )
    parser.add_argument(
        "--review-from",
        help="Review one saved per-run receipt; requires every exact hash field below",
    )
    parser.add_argument("--review-decision", choices=("accept", "needs_work"))
    parser.add_argument("--review-objective")
    parser.add_argument("--review-objective-sha256")
    parser.add_argument("--review-task-id")
    parser.add_argument("--review-request-id")
    parser.add_argument("--review-request-sha256")
    parser.add_argument("--review-result-sha256")
    parser.add_argument("--review-manifest-sha256")
    parser.add_argument("--review-report-sha256")
    args = parser.parse_args(argv)
    try:
        repo_path = _safe_root(args.repo)
    except (OSError, ValueError) as exc:
        print(json.dumps({"status": "UNKNOWN", "error": str(exc)}))
        return 2

    review_action = _review_action_from_args(args)
    _validate_invocation(parser, args)
    if args.review_from:
        return _apply_saved_review(repo_path, args, review_action)
    if any(value is not None for value in review_action.values()):
        print(
            json.dumps(
                {
                    "status": "refused",
                    "reason": "review identity fields require --review-from",
                }
            )
        )
        return 2

    if args.daemon:
        if args.interval <= 0:
            print(
                json.dumps({"status": "UNKNOWN", "error": "interval must be positive"})
            )
            return 2
        try:
            while True:
                report = evaluate_circuit(repo_path, objective_id=args.objective)
                if not args.quiet:
                    print(
                        json.dumps(
                            {
                                "status": report["status"],
                                "run_id": report["run_id"],
                                "receipt_path": report.get("receipt_path"),
                                "summary": report["summary"],
                            },
                            ensure_ascii=False,
                        )
                    )
                time.sleep(args.interval)
        except KeyboardInterrupt:
            return 0

    return _one_shot(repo_path, args)


def _validate_invocation(parser, args):
    if args.approve_on_pass and (
        not args.once or not args.objective or args.daemon or args.review_from
    ):
        parser.error("--approve-on-pass requires one --once --objective evaluation")
    if args.test_file and (args.daemon or args.review_from or args.objective):
        parser.error(
            "--test-file is for unbound evidence; station tests come from the approved objective"
        )


def _one_shot(repo_path, args):
    test_cmd = (
        [sys.executable, "-m", "pytest", "-q", *args.test_file]
        if args.test_file
        else None
    )
    report = evaluate_circuit(repo_path, test_cmd, objective_id=args.objective)
    if args.approve_on_pass:
        if report["circuit_healthy"] and report["reviewable"]:
            binding = report["task_binding"]
            action = {
                **{key: binding[key] for key in _REVIEW_FIELDS if key in binding},
                "decision": "accept",
                "candidate_manifest_sha256": report["candidate_manifest"][
                    "manifest_sha256"
                ],
                "report_sha256": report["report_sha256"],
            }
            actions = apply_station_reviews(
                repo_path,
                report,
                args.objective,
                review_action=action,
            )
        else:
            actions = [
                {
                    "status": "not_applied",
                    "reason": "four PASS gates and an exact pending station binding are required",
                }
            ]
        applied = actions[0].get("status") == "applied"
        print(
            json.dumps(
                {
                    "status": "APPROVED" if applied else report["status"],
                    "station_decision_applied": applied,
                    "receipt_path": report.get("receipt_path"),
                    "report_sha256": report.get("report_sha256"),
                    "summary": report["summary"],
                    "actions": actions,
                },
                ensure_ascii=False,
                indent=2,
            )
        )
        return 0 if applied else 1
    print(
        json.dumps(report, ensure_ascii=False, indent=2)
        if args.quiet
        else json.dumps(
            {
                "status": report["status"],
                "run_id": report["run_id"],
                "receipt_path": report.get("receipt_path"),
                "summary": report["summary"],
                "reviewable": report["reviewable"],
            },
            ensure_ascii=False,
            indent=2,
        )
    )
    return 0 if report["circuit_healthy"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
