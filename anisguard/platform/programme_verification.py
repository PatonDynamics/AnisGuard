"""Finite, observed engineering checks for the live programme projection.

This auxiliary cache never changes the ledger, historical work log, owner
acceptance, repository memory, or publication authority. Fixed checks are rerun
only when their source, configuration, verifier, or tool identity changes.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import signal
import stat
import subprocess
import sys
import tempfile
import time
import uuid
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterator

_VERIFIER_PATH = Path(__file__)
_TOOL_TIMEOUT_SECONDS = 8.0
_MAX_TOOL_OUTPUT = 65536
_MAX_INPUT_BYTES = 2 * 1024 * 1024
_CACHE_NAME = "programme-verification-v1.json"
_LOCK_NAME = ".programme-verification-v1.lock"
_CACHE_PATH = ".agents/working/" + _CACHE_NAME
_FORMAT_PATHS = (
    "anisguard/controller/context_controller_intent.py",
    "scripts/export_public_source.py",
    "scripts/generate_capability_docs.py",
    "tests/programme_fixture.py",
    "tests/test_native_runtime_boundaries.py",
    "tests/test_source_export.py",
)
_GATES = (
    {
        "id": "step3_format",
        "title": "Step 3 Python formatting",
        "paths": list(_FORMAT_PATHS),
    },
    {
        "id": "step3_exporter_complexity",
        "title": "Step 3 exporter complexity at most 10",
        "paths": ["scripts/export_public_source.py"],
    },
)


class _Unavailable(ValueError):
    """A current observation cannot safely be established."""


def current_verification_gates() -> list[dict]:
    """Return portable check definitions without consulting local tool state."""
    return [{**gate, "paths": list(gate["paths"])} for gate in _GATES]


def _sha256(content: bytes) -> str:
    return hashlib.sha256(content).hexdigest()


def _now() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def _unavailable(gate: dict, reason: str) -> dict:
    return {
        **gate,
        "status": "unavailable",
        "measured_at": _now(),
        "fingerprint": None,
        "summary": reason[:240],
        "cached": False,
    }


def _response(gates: list[dict], cache_status: str) -> dict:
    return {
        "schema_version": 1,
        "scope": "engineering_checks_only",
        "gates": gates,
        "cache": {"status": cache_status, "path": _CACHE_PATH},
        "boundaries": {
            "task_acceptance_mutated": False,
            "ledger_mutated": False,
            "memory_mutated": False,
        },
    }


@contextmanager
def _directory(repo: Path, parts: tuple[str, ...], *, create=False) -> Iterator[int]:
    if os.name != "posix" or not hasattr(os, "O_NOFOLLOW"):
        raise _Unavailable("Safe no-follow programme verification is unavailable")
    flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
    descriptor = os.open(repo, flags)
    try:
        for part in parts:
            if part in {"", ".", ".."}:
                raise _Unavailable("Unsafe programme verification path")
            if create:
                try:
                    os.mkdir(part, mode=0o700, dir_fd=descriptor)
                except FileExistsError:
                    pass
            child = os.open(part, flags, dir_fd=descriptor)
            os.close(descriptor)
            descriptor = child
        yield descriptor
    finally:
        os.close(descriptor)


def _read_descriptor(descriptor: int, maximum: int) -> bytes:
    before = os.fstat(descriptor)
    if not stat.S_ISREG(before.st_mode) or before.st_size > maximum:
        raise _Unavailable("Verification input is not a bounded regular file")
    with os.fdopen(os.dup(descriptor), "rb") as handle:
        content = handle.read(maximum + 1)
    after = os.fstat(descriptor)
    before_identity = (before.st_ino, before.st_size, before.st_mtime_ns)
    after_identity = (after.st_ino, after.st_size, after.st_mtime_ns)
    if len(content) > maximum or before_identity != after_identity:
        raise _Unavailable("Verification input changed while being read")
    return content


def _source_bytes(repo: Path, relative: str) -> bytes:
    path = Path(relative)
    with _directory(repo, path.parent.parts) as directory:
        descriptor = os.open(
            path.name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=directory
        )
        try:
            return _read_descriptor(descriptor, _MAX_INPUT_BYTES)
        finally:
            os.close(descriptor)


def _source_hash(repo: Path, relative: str) -> str:
    return _sha256(_source_bytes(repo, relative))


def _configuration_hash(repo: Path) -> str:
    content = _source_bytes(repo, "pyproject.toml")
    try:
        import tomllib
    except ImportError:
        # Older supported Python versions lack a TOML parser. Conservatively
        # refuse an inherited setting rather than missing a hidden dependency.
        inherited = re.search(rb"(?<![\w-])(?:extend|[\"']extend[\"'])\s*=", content)
    else:
        configuration = tomllib.loads(content.decode("utf-8"))
        tool = configuration.get("tool", {})
        if not isinstance(tool, dict):
            raise _Unavailable("Ruff configuration tool table is invalid")
        ruff = tool.get("ruff", {})
        if not isinstance(ruff, dict):
            raise _Unavailable("Ruff configuration ruff table is invalid")
        inherited = "extend" in ruff
    if inherited:
        raise _Unavailable(
            "Inherited Ruff configuration is untracked; verification unavailable"
        )
    return _sha256(content)


def _external_hash(path: Path) -> dict:
    resolved = path.resolve(strict=True)
    descriptor = os.open(resolved, os.O_RDONLY | os.O_NOFOLLOW)
    try:
        content = _read_descriptor(descriptor, 64 * 1024 * 1024)
        return {"path": str(resolved), "sha256": _sha256(content)}
    finally:
        os.close(descriptor)


def _select_python(repo: Path) -> Path:
    try:
        _source_hash(repo, ".venv/pyvenv.cfg")
        with _directory(repo, (".venv", "bin")):
            candidate = repo / ".venv/bin/python"
            if candidate.is_file() and os.access(candidate, os.X_OK):
                return candidate
    except (OSError, _Unavailable):
        pass
    return Path(sys.executable)


def _stop_process(process: subprocess.Popen) -> None:
    if process.poll() is None:
        if os.name == "posix":
            os.killpg(process.pid, signal.SIGKILL)
        else:
            process.kill()
    process.wait(timeout=1)


def _run_tool(argv: list[str], cwd: Path) -> dict[str, Any]:
    result = {"returncode": None, "stdout": "", "stderr": "", "error": None}
    try:
        with tempfile.TemporaryFile() as stdout, tempfile.TemporaryFile() as stderr:
            process = subprocess.Popen(
                argv,
                cwd=cwd,
                stdin=subprocess.DEVNULL,
                stdout=stdout,
                stderr=stderr,
                start_new_session=os.name == "posix",
            )
            deadline = time.monotonic() + _TOOL_TIMEOUT_SECONDS
            while process.poll() is None:
                total = (
                    os.fstat(stdout.fileno()).st_size
                    + os.fstat(stderr.fileno()).st_size
                )
                if total > _MAX_TOOL_OUTPUT or time.monotonic() >= deadline:
                    result["error"] = (
                        "output_limit" if total > _MAX_TOOL_OUTPUT else "timeout"
                    )
                    _stop_process(process)
                    return result
                time.sleep(0.01)
            if (
                os.fstat(stdout.fileno()).st_size + os.fstat(stderr.fileno()).st_size
                > _MAX_TOOL_OUTPUT
            ):
                result["error"] = "output_limit"
                return result
            stdout.seek(0)
            stderr.seek(0)
            result.update(
                returncode=process.returncode,
                stdout=stdout.read(_MAX_TOOL_OUTPUT).decode("utf-8", errors="replace"),
                stderr=stderr.read(_MAX_TOOL_OUTPUT).decode("utf-8", errors="replace"),
            )
    except (OSError, subprocess.SubprocessError):
        result["error"] = "executable unavailable"
    return result


def _tool_identity(repo: Path) -> tuple[Path, dict]:
    python = _select_python(repo)
    identity = _external_hash(python)
    result = _run_tool([str(python), "-I", "-m", "ruff", "--version"], repo)
    version = result["stdout"].strip()
    if result["error"] or result["returncode"] != 0 or result["stderr"]:
        raise _Unavailable("Ruff is unavailable; no current pass can be established")
    if not re.fullmatch(r"ruff \d+(?:\.\d+)+(?:[a-zA-Z0-9.+-]*)", version):
        raise _Unavailable("Ruff returned an unrecognized version")
    artifacts = _ruff_artifact_hashes(python, repo)
    return python, {
        "interpreter": identity,
        "ruff_version": version,
        "ruff_artifacts": artifacts,
    }


_RUFF_ARTIFACT_PROBE = (
    "import json,pathlib,ruff; "
    "package=pathlib.Path(ruff.__file__).resolve(); "
    "print(json.dumps({'package':str(package),"
    "'entry':str(package.with_name('__main__.py')),"
    "'native':str(pathlib.Path(ruff.find_ruff_bin()).resolve())}))"
)


def _ruff_artifact_hashes(python: Path, repo: Path) -> dict:
    result = _run_tool([str(python), "-I", "-c", _RUFF_ARTIFACT_PROBE], repo)
    if result["error"] or result["returncode"] != 0 or result["stderr"]:
        raise _Unavailable("Ruff executable identity is unavailable")
    try:
        artifacts = json.loads(result["stdout"])
        if set(artifacts) != {"package", "entry", "native"}:
            raise ValueError("Unexpected artifact identity")
        identities = {}
        for name, value in artifacts.items():
            if not isinstance(value, str) or not Path(value).is_absolute():
                raise ValueError("Artifact identity must be absolute")
            identities[name] = _external_hash(Path(value))
        return identities
    except (ValueError, TypeError, AttributeError) as exc:
        raise _Unavailable("Ruff executable identity is malformed") from exc


def _fingerprints(repo: Path, tool: dict) -> dict:
    common = {
        "config": _configuration_hash(repo),
        "verifier": _external_hash(_VERIFIER_PATH),
        "tool": tool,
    }
    result = {}
    for gate in _GATES:
        try:
            sources = {path: _source_hash(repo, path) for path in gate["paths"]}
            raw = json.dumps(
                {"gate": gate, "sources": sources, **common}, sort_keys=True
            )
            result[gate["id"]] = (_sha256(raw.encode()), None)
        except (OSError, _Unavailable):
            result[gate["id"]] = (None, "A required source file is missing or unsafe")
    return result


def _validate_gate(gate: Any, definition: dict) -> None:
    if not isinstance(gate, dict) or any(
        gate.get(key) != value for key, value in definition.items()
    ):
        raise _Unavailable("Programme verification cache gate identity is invalid")
    if gate.get("status") not in {"passed", "failed", "unavailable"}:
        raise _Unavailable("Programme verification cache status is invalid")
    fingerprint = gate.get("fingerprint")
    if fingerprint is not None and not re.fullmatch(r"[0-9a-f]{64}", str(fingerprint)):
        raise _Unavailable("Programme verification cache fingerprint is invalid")
    if not isinstance(gate.get("summary"), str) or len(gate["summary"]) > 240:
        raise _Unavailable("Programme verification cache summary is invalid")
    measured = gate.get("measured_at")
    if not isinstance(measured, str) or not measured.endswith("Z"):
        raise _Unavailable("Programme verification cache timestamp is invalid")
    datetime.fromisoformat(measured.replace("Z", "+00:00"))


def _read_cache(directory: int) -> tuple[bytes | None, dict]:
    try:
        descriptor = os.open(
            _CACHE_NAME, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=directory
        )
    except FileNotFoundError:
        return None, {}
    try:
        raw = _read_descriptor(descriptor, 65536)
    finally:
        os.close(descriptor)
    try:
        payload = json.loads(raw)
        if (
            payload.get("schema_version") != 1
            or payload.get("scope") != "engineering_checks_only"
        ):
            raise _Unavailable("Programme verification cache schema is invalid")
        gates = payload["gates"]
        if not isinstance(gates, list) or len(gates) != len(_GATES):
            raise _Unavailable("Programme verification cache gate list is invalid")
        for gate, definition in zip(gates, _GATES):
            _validate_gate(gate, definition)
    except (ValueError, TypeError, KeyError, AttributeError) as exc:
        raise _Unavailable(
            "Programme verification cache is malformed; preserved"
        ) from exc
    return raw, {gate["id"]: gate for gate in gates}


@contextmanager
def _cache_lock(directory: int) -> Iterator[None]:
    import fcntl

    descriptor = os.open(
        _LOCK_NAME,
        os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW | os.O_NONBLOCK,
        0o600,
        dir_fd=directory,
    )
    try:
        # The persistent empty file is an advisory-lock anchor, not a PID claim.
        # Kernel ownership is released even if the checker process is killed.
        _read_descriptor(descriptor, 0)
        try:
            fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as exc:
            raise _Unavailable("Programme verification is already running") from exc
        try:
            yield
        finally:
            fcntl.flock(descriptor, fcntl.LOCK_UN)
    finally:
        os.close(descriptor)


def _checker_argv(gate: dict, python: Path, repo: Path) -> list[str]:
    prefix = [str(python), "-I", "-m", "ruff"]
    if gate["id"] == "step3_format":
        return prefix + [
            "format",
            "--no-cache",
            "--check",
            "--config",
            str(repo / "pyproject.toml"),
            *[str(repo / path) for path in gate["paths"]],
        ]
    return prefix + [
        "check",
        "--no-cache",
        "--isolated",
        "--ignore-noqa",
        "--select",
        "C901",
        "--output-format",
        "json",
        str(repo / "scripts/export_public_source.py"),
    ]


def _format_result(result: dict) -> tuple[str, str]:
    if result["returncode"] == 0 and re.fullmatch(
        r"6 files already formatted\s*", result["stdout"]
    ):
        return "passed", "All six Step 3 Python files match the formatter"
    if result["returncode"] == 1 and "Would reformat:" in result["stdout"]:
        return "failed", "Ruff reports formatting changes required in the Step 3 files"
    return "unavailable", "Ruff returned an unrecognized formatting result"


def _complexity_result(result: dict, repo: Path) -> tuple[str, str]:
    try:
        findings = json.loads(result["stdout"])
        if not isinstance(findings, list):
            raise ValueError("Expected findings list")
        for finding in findings:
            if (
                finding.get("code") != "C901"
                or finding.get("filename")
                != str(repo / "scripts/export_public_source.py")
                or not re.search(
                    r"is too complex \((\d+) > 10\)", finding.get("message", "")
                )
            ):
                raise ValueError("Unexpected complexity finding")
        expected = 1 if findings else 0
        if result["returncode"] != expected:
            raise ValueError("Contradictory complexity result")
    except (ValueError, TypeError, AttributeError):
        return "unavailable", "Ruff returned an unrecognized complexity result"
    if findings:
        return (
            "failed",
            f"Exporter has {len(findings)} functions exceeding complexity 10",
        )
    return "passed", "Exporter has no functions exceeding complexity 10"


def _measure(gate: dict, python: Path, repo: Path, fingerprint: str) -> dict:
    result = _run_tool(_checker_argv(gate, python, repo), repo)
    if result["error"] or result["stderr"]:
        return _unavailable(gate, "Ruff could not complete a bounded current check")
    status, summary = (
        _format_result(result)
        if gate["id"] == "step3_format"
        else _complexity_result(result, repo)
    )
    return {
        **gate,
        "status": status,
        "summary": summary,
        "measured_at": _now(),
        "fingerprint": fingerprint,
        "cached": False,
    }


def _observations(
    repo: Path, python: Path, fingerprints: dict, previous: dict
) -> list[dict]:
    result = []
    for gate in _GATES:
        fingerprint, error = fingerprints[gate["id"]]
        cached = previous.get(gate["id"], {})
        if error:
            result.append(_unavailable(gate, error))
        elif cached.get("fingerprint") == fingerprint and cached.get("status") in {
            "passed",
            "failed",
        }:
            result.append({**cached, "cached": True})
        else:
            result.append(_measure(gate, python, repo, fingerprint))
    return result


def _publish(directory: int, before: bytes | None, gates: list[dict]) -> None:
    current, _ = _read_cache(directory)
    if current != before:
        raise _Unavailable("Programme verification cache changed during verification")
    payload = {"schema_version": 1, "scope": "engineering_checks_only", "gates": gates}
    content = (json.dumps(payload, sort_keys=True, indent=2) + "\n").encode()
    temporary = ".programme-verification-" + uuid.uuid4().hex + ".tmp"
    descriptor = os.open(
        temporary,
        os.O_CREAT | os.O_EXCL | os.O_WRONLY | os.O_NOFOLLOW,
        0o600,
        dir_fd=directory,
    )
    try:
        with os.fdopen(descriptor, "wb") as handle:
            handle.write(content)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, _CACHE_NAME, src_dir_fd=directory, dst_dir_fd=directory)
        os.fsync(directory)
    finally:
        try:
            os.unlink(temporary, dir_fd=directory)
        except FileNotFoundError:
            pass


def _collect(repo: Path, directory: int) -> dict:
    with _cache_lock(directory):
        raw, previous = _read_cache(directory)
        python, tool = _tool_identity(repo)
        fingerprints = _fingerprints(repo, tool)
        gates = _observations(repo, python, fingerprints, previous)
        _, after_tool = _tool_identity(repo)
        if _fingerprints(repo, after_tool) != fingerprints:
            raise _Unavailable(
                "Verification inputs changed during the checks; refresh required"
            )
        current, _ = _read_cache(directory)
        if current != raw:
            raise _Unavailable("Programme verification cache changed during the checks")
        if all(gate["cached"] for gate in gates):
            return _response(gates, "hit")
        _publish(directory, raw, gates)
        return _response(gates, "updated")


def collect_current_verification(repo_root: str | Path) -> dict:
    """Observe two fixed current engineering gates without changing programme truth."""
    try:
        repo = Path(repo_root).resolve(strict=True)
        with _directory(repo, (".agents", "working"), create=True) as directory:
            return _collect(repo, directory)
    except (OSError, ValueError, TypeError) as exc:
        reason = (
            str(exc)
            if isinstance(exc, _Unavailable)
            else "Required verification inputs are missing or unsafe"
        )
        return _response([_unavailable(gate, reason) for gate in _GATES], "unavailable")
