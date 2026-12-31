"""Pure, hash-bound checks for proposed repository file bytes.

This module deliberately reports unknown when a property cannot be established
from supplied bytes and context. The optional PowerShell parser reads candidate
text without executing it. Tests and proposal application are separate.
"""

from __future__ import annotations

import ast
import hashlib
import importlib.machinery
import importlib.util
import io
import json
import os
import re
import stat
import tokenize
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath
from typing import Any

from scripts.preflight_syntax_check import check_powershell_syntax

RULE_VERSION = "managed-change-validation/1"
_SHA256 = re.compile(r"^[0-9a-f]{64}$")
_STATUSES = {"pass", "fail", "unknown", "not_applicable", "disabled"}
_GUARD_CACHE: dict[str, Any] = {}


class _ReadOnlyGuardLoader(importlib.machinery.SourceFileLoader):
    def set_data(self, path, data, **kwargs):
        """Loading a guard does not create or refresh a bytecode file."""


def _check(name: str, status: str, evidence: str, **details: Any) -> dict[str, Any]:
    if status not in _STATUSES:
        raise ValueError(f"invalid check status: {status}")
    limitations = details.pop(
        "limitations", ["static coverage is incomplete"] if status == "unknown" else []
    )
    limitations = [str(item)[:80] for item in limitations[:2]]
    evidence = str(evidence)[:120]
    return {
        "id": name,
        "status": status,
        "evidence": evidence,
        "limitations": limitations,
        **details,
    }


def _digest(payload: dict[str, Any]) -> str:
    canonical = json.dumps(
        payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _load_candidate_guard(filename: str) -> Any:
    if filename not in _GUARD_CACHE:
        from anisguard.paths import REPO_ROOT

        path = REPO_ROOT / "scripts" / filename
        name = f"_managed_change_guard_{path.stem}"
        loader = _ReadOnlyGuardLoader(name, str(path))
        spec = importlib.util.spec_from_file_location(name, path, loader=loader)
        if spec is None or spec.loader is None:
            raise ImportError(f"candidate guard unavailable: {filename}")
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        _GUARD_CACHE[filename] = module
    return _GUARD_CACHE[filename]


def _repo_root(repo_scope: str) -> Path:
    root = Path(repo_scope)
    if not root.is_absolute() or not root.is_dir():
        raise ValueError("repo_scope must be an existing absolute directory")
    return root.resolve(strict=True)


def _diagnostic_name(value: Any) -> str:
    return str(value).encode("utf-8", errors="backslashreplace").decode("utf-8")[:512]


def _safe_relative_path(root: Path, value: Any) -> tuple[str, Path]:
    if not isinstance(value, str) or not value or len(value) > 512 or "\\" in value:
        raise ValueError(
            "path must be a non-empty normalized repository-relative POSIX path"
        )
    try:
        value.encode("utf-8", errors="strict")
    except UnicodeEncodeError as exc:
        raise ValueError("path must be valid UTF-8") from exc
    rel = PurePosixPath(value)
    if (
        rel.is_absolute()
        or any(part in ("", ".", "..") for part in rel.parts)
        or rel.as_posix() != value
    ):
        raise ValueError(
            "path must not be absolute, traverse parents, or be non-normalized"
        )
    target = root.joinpath(*rel.parts)
    current = root
    for part in rel.parts:
        current = current / part
        try:
            mode = current.lstat().st_mode
        except FileNotFoundError:
            continue
        if stat.S_ISLNK(mode):
            raise ValueError("symlink paths are not accepted")
        if current != target and not stat.S_ISDIR(mode):
            raise ValueError("parent path component is not a directory")
    if target.exists() and not stat.S_ISREG(target.lstat().st_mode):
        raise ValueError("target must be a regular file")
    if target.exists() and target.resolve(strict=True).parent != target.parent.resolve(
        strict=True
    ):
        raise ValueError("target resolution escapes repository path")
    return value, target


def _bytes_field(record: dict[str, Any], key: str) -> bytes:
    value = record.get(key)
    if not isinstance(value, bytes):
        raise ValueError(f"{key} must be bytes")
    return value


def _python_syntax(content: bytes) -> dict[str, Any]:
    try:
        encoding, _ = tokenize.detect_encoding(io.BytesIO(content).readline)
        text = content.decode(encoding)
    except (SyntaxError, UnicodeDecodeError, LookupError) as exc:
        return {
            "status": "fail",
            "evidence": f"candidate source encoding is invalid: {type(exc).__name__}",
        }
    try:
        ast.parse(text)
        compile(text, "<candidate>", "exec")
    except SyntaxError as exc:
        return {
            "status": "fail",
            "evidence": f"Python syntax error at {exc.lineno}:{exc.offset}: {exc.msg}",
        }
    except RecursionError:
        return {
            "status": "unknown",
            "evidence": "Python parser exceeded its recursion limit",
        }
    return {"status": "pass", "evidence": "Python parse+compile pass"}


def _candidate_checks(
    path: str, content: bytes, context: dict[str, Any], repo_root: Path
) -> list[dict[str, Any]]:
    suffix = PurePosixPath(path).suffix.lower()
    if suffix in {".py", ".pyw"}:
        return _python_candidate_checks(path, content, context, repo_root)
    if suffix in {".ps1", ".psm1", ".psd1"}:
        return _powershell_candidate_checks(path, content)
    if suffix == ".sql":
        return _sql_candidate_checks(path, content, repo_root)
    if suffix in {".js", ".mjs", ".cjs", ".ts", ".tsx", ".jsx"}:
        checks = []
        checks.append(
            _check(
                "syntax.javascript",
                "unknown",
                "parser not run",
                limitations=["external parser result required"],
            )
        )
        checks.append(
            _check(
                "dependencies.javascript",
                "unknown",
                "dependency resolution unsupported",
                limitations=["manifest and installation unverified"],
            )
        )
        return checks
    return [
        _check(
            "analysis.coverage",
            "unknown",
            "no candidate-specific static rule is defined for this file type",
        )
    ]


def _python_candidate_checks(path, content, context, repo_root) -> list[dict[str, Any]]:
    checks = []
    syntax = _python_syntax(content)
    checks.append(_check("syntax.python", syntax["status"], syntax["evidence"]))
    if syntax["status"] != "pass":
        return checks
    text = content.decode(tokenize.detect_encoding(io.BytesIO(content).readline)[0])
    dep = _load_candidate_guard("shield_dependency_guard.py").check_code_dependencies(
        text,
        path,
        repo_scope=repo_root,
        candidate_local_modules=context.get("python_local_modules", ()),
    )
    shell = _load_candidate_guard("shield_shell_injection.py").audit_python_code(
        text, path
    )
    negative = _load_candidate_guard(
        "shield_negative_invariants.py"
    ).check_negative_invariants(text, path, repo_scope=repo_root)
    genesis = negative.get("genesis_reference", {})
    rules = {
        "dependencies.python": dep.get("status", "unknown"),
        "shell.python": shell.get("status", "unknown"),
        "invariants.negative": negative.get("status", "unknown"),
    }
    counts = {
        "unverified_imports": len(dep.get("unverified_imports", [])),
        "shell_findings": shell.get("total_violations", 0),
        "invariant_cues": negative.get("total_violations", 0),
    }
    finding_ids = sorted(
        {str(item.get("id", "")) for item in shell.get("violations", [])}
        | {str(item.get("invariant_id", "")) for item in negative.get("violations", [])}
    )[:8]
    if "socket" in text.lower() or PurePosixPath(path).name in {
        "server.py",
        "mcp_server.py",
    }:
        socket = _load_candidate_guard("shield_socket_guard.py").audit_python_sockets(
            text, path
        )
        rules["socket.python"] = socket.get("status", "unknown")
        counts["socket_findings"] = socket.get("total_violations", 0)
        finding_ids.extend(
            str(item.get("id", "")) for item in socket.get("violations", [])
        )
    if PurePosixPath(path).name == "server.py":
        routes = _load_candidate_guard(
            "shield_route_auth.py"
        ).audit_python_server_routes(text)
        rules["route.python"] = "unknown"
        counts["routes"] = len(routes)
    examples = [
        {
            "rule": item.get("id"),
            "line": item.get("line"),
            "severity": item.get("severity"),
        }
        for item in shell.get("violations", [])[:6]
    ]
    examples.extend(
        {"rule": item.get("invariant_id"), "severity": item.get("severity")}
        for item in negative.get("violations", [])[: max(0, 8 - len(examples))]
    )
    omitted = max(
        0, counts["shell_findings"] + counts["invariant_cues"] - len(examples)
    )
    checks.append(
        _check(
            "static.python",
            "unknown",
            "bounded guard summary",
            limitations=[
                "static findings need review",
                "dependency declarations are not safety proof",
            ],
            rules=rules,
            counts=counts,
            finding_ids=sorted(set(finding_ids))[:8],
            finding_examples=examples,
            omitted_finding_count=omitted,
            genesis_reference={
                "status": genesis.get("status", "unknown"),
                "sha256": genesis.get("sha256"),
            },
        )
    )
    return checks


def _powershell_candidate_checks(path, content) -> list[dict[str, Any]]:
    checks = []
    try:
        text = content.decode("utf-8")
    except UnicodeDecodeError:
        checks.append(
            _check(
                "syntax.powershell",
                "fail",
                "candidate PowerShell bytes are not UTF-8",
            )
        )
        return checks
    syntax = check_powershell_syntax(text, path)
    checks.append(
        _check(
            "syntax.powershell",
            syntax["status"],
            "PowerShell AST parser checked the candidate bytes.",
            limitations=syntax.get("errors") or syntax.get("limitations", []),
        )
    )
    shell = _load_candidate_guard("shield_shell_injection.py").audit_powershell_code(
        text, path
    )
    rules = {"shell.powershell": shell.get("status", "unknown")}
    counts = {"shell_findings": shell.get("total_violations", 0)}
    finding_ids = [str(item.get("id", "")) for item in shell.get("violations", [])]
    if (
        "listener" in text.lower()
        or "socket" in text.lower()
        or "http://" in text.lower()
    ):
        socket = _load_candidate_guard(
            "shield_socket_guard.py"
        ).audit_powershell_sockets(text, path)
        rules["socket.powershell"] = socket.get("status", "unknown")
        counts["socket_findings"] = socket.get("total_violations", 0)
        finding_ids.extend(
            str(item.get("id", "")) for item in socket.get("violations", [])
        )
    if PurePosixPath(path).name == "server.ps1":
        routes = _load_candidate_guard(
            "shield_route_auth.py"
        ).audit_powershell_server_routes(text)
        rules["route.powershell"] = "unknown"
        counts["routes"] = len(routes)
    checks.append(
        _check(
            "static.powershell",
            "unknown",
            "bounded guard summary",
            limitations=["shell and listener analysis is incomplete"],
            rules=rules,
            counts=counts,
            finding_ids=sorted(set(finding_ids))[:8],
        )
    )
    return checks


def _sql_candidate_checks(path, content, repo_root) -> list[dict[str, Any]]:
    checks = []
    try:
        text = content.decode("utf-8")
    except UnicodeDecodeError:
        checks.append(_check("migration.sql", "fail", "SQL candidate is not UTF-8"))
    else:
        result = _load_candidate_guard("shield_migration_guard.py").audit_sql_text(
            text, source_label=path, repo_scope=repo_root
        )
        checks.append(
            _check(
                "migration.sql",
                result.get("status", "unknown"),
                "SQL text scan",
                limitations=["SQL semantics/receipt authority unverified"],
                violation_count=result.get("total_violations", 0),
                preimage_verified=result.get("preimage_verified", False),
            )
        )
    return checks


def _read_repo_bytes(
    repo_scope: str | Path, relative_path: str, maximum_bytes: int = 65536
) -> bytes:
    """Read an exact repository descendant through no-follow directory descriptors."""
    root = Path(repo_scope)
    if not root.is_absolute() or root.resolve(strict=True) != root:
        raise ValueError("repository root must be canonical and absolute")
    if type(maximum_bytes) is not int or not 0 < maximum_bytes <= 8 * 1024 * 1024:
        raise ValueError("invalid repository read bound")
    relative, _ = _safe_relative_path(root, relative_path)
    parts = PurePosixPath(relative).parts
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)
    directory = os.open(root, flags | getattr(os, "O_DIRECTORY", 0))
    descriptor = None
    try:
        root_identity = os.fstat(directory)
        for part in parts[:-1]:
            next_directory = os.open(
                part, flags | getattr(os, "O_DIRECTORY", 0), dir_fd=directory
            )
            os.close(directory)
            directory = next_directory
        descriptor = os.open(parts[-1], flags, dir_fd=directory)
        before = os.fstat(descriptor)
        if (
            not stat.S_ISREG(before.st_mode)
            or before.st_nlink != 1
            or before.st_size > maximum_bytes
        ):
            raise ValueError(
                "repository context must be a bounded singly linked regular file"
            )
        with os.fdopen(descriptor, "rb", closefd=False) as stream:
            content = stream.read(maximum_bytes + 1)
        after = os.fstat(descriptor)
        current = os.stat(parts[-1], dir_fd=directory, follow_symlinks=False)

        def identity(info):
            return (
                info.st_dev,
                info.st_ino,
                info.st_size,
                info.st_mtime_ns,
                info.st_ctime_ns,
            )

        if (
            len(content) > maximum_bytes
            or identity(before) != identity(after)
            or identity(after) != identity(current)
        ):
            raise ValueError("repository context changed while reading")
        live_root = root.stat(follow_symlinks=False)
        if (root_identity.st_dev, root_identity.st_ino) != (
            live_root.st_dev,
            live_root.st_ino,
        ):
            raise ValueError("repository root changed while reading")
        _, named_path = _safe_relative_path(root, relative)
        if identity(after) != identity(named_path.stat(follow_symlinks=False)):
            raise ValueError("repository named path changed while reading")
        return content
    finally:
        if descriptor is not None:
            os.close(descriptor)
        os.close(directory)


def _read_current_bounded(root: Path, target: Path, limit: int = 65536) -> bytes:
    return _read_repo_bytes(root, target.relative_to(root).as_posix(), limit)


_PYTHON_BACKENDS = ("server.py", "mcp_server.py")
_HTTP_BACKENDS = ("server.py", "server.ps1")
_BACKENDS = (*_PYTHON_BACKENDS, "server.ps1")
_MIGRATION_SOURCES = (
    "anisguard/core/repository_library.py",
    "repository_library.py",
    "migration.sql",
)
_SHIELD_SOURCES = (*_BACKENDS, *_MIGRATION_SOURCES)
_CORE_SOURCE_SUFFIXES = {
    ".py",
    ".pyw",
    ".ps1",
    ".psm1",
    ".psd1",
    ".c",
    ".cc",
    ".cpp",
    ".h",
    ".hpp",
    ".rs",
    ".go",
    ".js",
    ".jsx",
    ".mjs",
    ".cjs",
    ".ts",
    ".tsx",
    ".sh",
    ".sql",
    ".java",
    ".cs",
    ".rb",
    ".php",
    ".swift",
    ".kt",
    ".css",
    ".html",
    ".vue",
    ".svelte",
    ".md",
    ".json",
    ".toml",
    ".yaml",
    ".yml",
}
_CORE_SOURCE_FILE_LIMIT = 16
_CORE_SOURCE_BYTE_LIMIT = 256 * 1024
_DISCOVERY_EXCLUDED_DIRS = frozenset(
    {
        "__pycache__",
        "node_modules",
        "venv",
        "env",
        "build",
        "dist",
        "target",
        "vendor",
        "tests",
        "test",
        "site-packages",
        "runtime",
    }
)
_GENERIC_PYTHON_LIMIT = 12
_GENERIC_POWERSHELL_LIMIT = 6
_GENERIC_SQL_LIMIT = 6
_GENERIC_SCAN_DIR_LIMIT = 250
_PYTHON_ENTRY_NAMES = frozenset(
    {
        "server.py",
        "app.py",
        "main.py",
        "api.py",
        "wsgi.py",
        "asgi.py",
        "cli.py",
        "manage.py",
        "run.py",
    }
)
_HTTP_ROUTE_MARKERS = (
    "HTTPServer",
    "ThreadingHTTPServer",
    "BaseHTTPRequestHandler",
    "HttpListener",
    "do_POST",
    "/api/",
)
_SCAN_ERRORS = (
    AttributeError,
    ImportError,
    OSError,
    ValueError,
    SyntaxError,
    LookupError,
    NotImplementedError,
    RecursionError,
)


def _read_shield_sources(
    root: Path,
    paths: tuple[str, ...] = _SHIELD_SOURCES,
    *,
    byte_limit: int = 1024 * 1024,
) -> tuple[dict[str, str], dict[str, str], set[str]]:
    sources = {}
    hashes = {}
    unavailable = set()
    for path in paths:
        try:
            content = _read_repo_bytes(root, path, maximum_bytes=byte_limit)
            if PurePosixPath(path).suffix.lower() in {".py", ".pyw"}:
                encoding, _ = tokenize.detect_encoding(io.BytesIO(content).readline)
            else:
                encoding = "utf-8-sig"
            sources[path] = content.decode(encoding)
            hashes[path] = hashlib.sha256(content).hexdigest()
        except FileNotFoundError:
            continue
        except _SCAN_ERRORS:
            unavailable.add(path)
    return sources, hashes, unavailable


def _shield_row(
    shield_id: str,
    label: str,
    scanned_paths: list[str],
    finding_count: int,
    summary: str,
    *,
    unavailable: bool = False,
    inspected_receipt: bool = False,
) -> dict[str, Any]:
    if finding_count:
        status = "findings"
    elif unavailable or not (scanned_paths or inspected_receipt):
        status = "unavailable"
    else:
        status = "pass"
    if not (scanned_paths or inspected_receipt):
        summary = "No matching source could be scanned in this project."
    return {
        "id": shield_id,
        "label": label,
        "status": status,
        "summary": summary,
        "scanned_paths": scanned_paths,
        "finding_count": finding_count,
    }


def _language_shield(
    root: Path,
    sources: dict[str, str],
    unavailable_paths: set[str],
    shield_id: str,
    label: str,
    scanner: str,
    methods: dict[str, str],
    summary: str,
    *,
    scoped: bool = False,
    findings_key: str = "violations",
    reviewed_constraints: list[dict] | None = None,
) -> dict[str, Any]:
    scanned = []
    findings = 0
    incomplete = bool(unavailable_paths.intersection(methods))
    options = {"repo_scope": root} if scoped else {}
    if reviewed_constraints is not None:
        options["reviewed"] = reviewed_constraints
    for path, method in methods.items():
        if path not in sources:
            continue
        try:
            guard = _load_candidate_guard(scanner)
            result = getattr(guard, method)(sources[path], path, **options)
            findings += len(result[findings_key])
        except _SCAN_ERRORS:
            incomplete = True
            continue
        scanned.append(path)
        incomplete |= bool(result.get("error") or result.get("errors"))
        if shield_id == "dependency":
            incomplete |= result.get("status") != "pass"
    return _shield_row(
        shield_id, label, scanned, findings, summary, unavailable=incomplete
    )


def _rank_discovered_path(rel_path: str) -> tuple[int, int, str]:
    parsed = PurePosixPath(rel_path)
    entry_rank = 0 if parsed.name.lower() in _PYTHON_ENTRY_NAMES else 1
    return (len(parsed.parts), entry_rank, rel_path)


def _collect_dir_sources(
    root: Path,
    dirpath: str,
    filenames: list[str],
    buckets: dict[str, list[str]],
) -> None:
    rel_dir = Path(dirpath).relative_to(root)
    for name in sorted(filenames):
        if name.startswith("."):
            continue
        bucket = buckets.get(Path(name).suffix.lower())
        if bucket is None:
            continue
        try:
            st = (Path(dirpath) / name).stat(follow_symlinks=False)
        except OSError:
            continue
        if not stat.S_ISREG(st.st_mode) or st.st_size > _CORE_SOURCE_BYTE_LIMIT:
            continue
        rel = name if rel_dir == Path(".") else (rel_dir / name).as_posix()
        bucket.append(rel)


def _discover_bounded_sources(
    root: Path,
    *,
    want_python: bool,
    want_powershell: bool,
    want_sql: bool,
) -> tuple[tuple[str, ...], tuple[str, ...], tuple[str, ...]]:
    buckets: dict[str, list[str]] = {}
    if want_python:
        buckets[".py"] = []
    if want_powershell:
        buckets[".ps1"] = []
    if want_sql:
        buckets[".sql"] = []
    if not buckets:
        return (), (), ()
    dirs_visited = 0
    for dirpath, dirnames, filenames in os.walk(root, topdown=True, followlinks=False):
        dirs_visited += 1
        if dirs_visited > _GENERIC_SCAN_DIR_LIMIT:
            break
        dirnames[:] = sorted(
            name
            for name in dirnames
            if not name.startswith(".")
            and name.lower() not in _DISCOVERY_EXCLUDED_DIRS
            and not (Path(dirpath) / name).is_symlink()
        )
        _collect_dir_sources(root, dirpath, filenames, buckets)
    py_found = sorted(buckets.get(".py", ()), key=_rank_discovered_path)
    ps_found = sorted(buckets.get(".ps1", ()), key=_rank_discovered_path)
    sql_found = sorted(buckets.get(".sql", ()), key=_rank_discovered_path)
    return (
        tuple(py_found[:_GENERIC_PYTHON_LIMIT]),
        tuple(ps_found[:_GENERIC_POWERSHELL_LIMIT]),
        tuple(sql_found[:_GENERIC_SQL_LIMIT]),
    )


def _looks_like_http_backend(text: str) -> bool:
    return any(marker in text for marker in _HTTP_ROUTE_MARKERS)


def _resolve_shield_targets(
    root: Path,
    sources: dict[str, str],
    hashes: dict[str, str],
    unavailable_paths: set[str],
) -> tuple[tuple[str, ...], tuple[str, ...], tuple[str, ...], tuple[str, ...]]:
    has_py = any(p in sources or p in unavailable_paths for p in _PYTHON_BACKENDS)
    has_ps = "server.ps1" in sources or "server.ps1" in unavailable_paths
    has_http = any(p in sources or p in unavailable_paths for p in _HTTP_BACKENDS)
    has_sql = any(p in sources or p in unavailable_paths for p in _MIGRATION_SOURCES)
    disc_py, disc_ps, disc_sql = _discover_bounded_sources(
        root,
        want_python=not has_py,
        want_powershell=not has_ps,
        want_sql=not has_sql,
    )
    extra_paths = tuple(
        path
        for path in (*disc_py, *disc_ps, *disc_sql)
        if path not in sources and path not in unavailable_paths
    )
    if extra_paths:
        extra_sources, extra_hashes, extra_unavailable = _read_shield_sources(
            root, extra_paths, byte_limit=_CORE_SOURCE_BYTE_LIMIT
        )
        sources.update(extra_sources)
        hashes.update(extra_hashes)
        unavailable_paths.update(extra_unavailable)
    py_targets = _PYTHON_BACKENDS if has_py else disc_py
    ps_targets = ("server.ps1",) if has_ps else disc_ps
    if has_http:
        http_targets = _HTTP_BACKENDS
    else:
        http_targets = tuple(
            path
            for path in (*py_targets, *ps_targets)
            if path in sources and _looks_like_http_backend(sources[path])
        )
    migration_targets = _MIGRATION_SOURCES if has_sql else disc_sql
    return py_targets, ps_targets, http_targets, migration_targets


def _route_shield(
    sources: dict[str, str],
    unavailable_paths: set[str],
    http_backends: tuple[str, ...] = _HTTP_BACKENDS,
) -> dict[str, Any]:
    scanned = [path for path in http_backends if path in sources]
    if not scanned:
        return _shield_row("route_auth", "API Route & Auth Guard", [], 0, "")
    result = _load_candidate_guard("shield_route_auth.py").summarize_route_sources(
        {path: sources[path] for path in scanned}
    )
    routes = result["total_python_routes"] + result["total_powershell_routes"]
    summary = f"Checked {routes} route references for literal loopback binding and recognized mutation token guards."
    if result["localhost_isolation_enforced"] is False:
        summary += " A listener specifies a non-loopback address."
    if result["unprotected_mutating_routes"]:
        summary += f" {len(result['unprotected_mutating_routes'])} route checks lacked a verified mutation guard."
    if result["classification_mismatches"]:
        summary += f" {len(result['classification_mismatches'])} PowerShell route checks use broader case matching than the mutator classifier."
    incomplete = (
        not result["route_inventory_complete"]
        or result["localhost_isolation_enforced"] is None
        or bool(unavailable_paths.intersection(http_backends))
    )
    if incomplete:
        summary += " Some source patterns could not be verified."
    return _shield_row(
        "route_auth",
        "API Route & Auth Guard",
        scanned,
        result["finding_count"],
        summary,
        unavailable=incomplete,
    )


def _supported_core_source(path: str) -> bool:
    parsed = PurePosixPath(path)
    return parsed.suffix.lower() in _CORE_SOURCE_SUFFIXES and not any(
        part.startswith(".") for part in parsed.parts
    )


def _reviewed_source_rules(root: Path, existing: dict[str, str]):
    guard = _load_candidate_guard("shield_negative_invariants.py")
    reviewed, core_evidence_complete = guard.reviewed_core_constraints(root)
    required_paths = {
        path
        for row in reviewed
        if not row["conditions"] and row.get("source_check")
        for path in row["source_check"]["paths"]
    }
    candidates = tuple(
        path
        for path in sorted(required_paths - existing.keys())
        if path not in _SHIELD_SOURCES and _supported_core_source(path)
    )[:_CORE_SOURCE_FILE_LIMIT]
    sources, hashes, unavailable = _read_shield_sources(
        root, candidates, byte_limit=_CORE_SOURCE_BYTE_LIMIT
    )
    return (
        reviewed,
        required_paths,
        sources,
        hashes,
        unavailable,
        core_evidence_complete,
    )


def _negative_shield(
    root: Path,
    sources: dict[str, str],
    unavailable_paths: set[str],
    reviewed: list[dict],
    required_paths: set[str],
    core_evidence_complete: bool,
    backend_targets: tuple[str, ...] = _BACKENDS,
) -> dict[str, Any]:
    executable = sum(
        not row["conditions"]
        and bool(row.get("source_check"))
        and any(path in sources for path in row["source_check"]["paths"])
        for row in reviewed
    )
    missing_paths = required_paths - sources.keys()
    summary = (
        f"Checked built-in regression patterns and {executable} approved Core Memory source rules. "
        f"Found {len(reviewed)} active approved Core Memory records. Matches need review."
    )
    if missing_paths:
        summary += f" {len(missing_paths)} approved source paths could not be scanned."
    if not core_evidence_complete:
        summary += " Some Core Memory approval evidence was unavailable or changed."
    row = _language_shield(
        root,
        sources,
        unavailable_paths | missing_paths,
        "negative_invariants",
        "Past-Fix Regression Guard",
        "shield_negative_invariants.py",
        dict.fromkeys(
            (*backend_targets, *sorted(required_paths)), "check_negative_invariants"
        ),
        summary,
        scoped=True,
        reviewed_constraints=reviewed,
    )
    if missing_paths and not row["scanned_paths"]:
        row["summary"] = (
            f"{len(missing_paths)} approved Core Memory source paths could not be scanned."
        )
    if not core_evidence_complete:
        if row["status"] == "pass":
            row["status"] = "unavailable"
        if not row["scanned_paths"]:
            row["summary"] += (
                " Some Core Memory approval evidence was unavailable or changed."
            )
    return row


def _library_schema_sql(text: str) -> list[str]:
    """Select embedded literal statements from the library schema initializer."""
    functions = (
        node
        for node in ast.parse(text).body
        if isinstance(node, ast.FunctionDef) and node.name == "_create_schema"
    )
    return [
        node.args[0].value
        for function in functions
        for node in ast.walk(function)
        if isinstance(node, ast.Call)
        and isinstance(node.func, ast.Attribute)
        and node.func.attr in {"execute", "executescript"}
        and node.args
        and isinstance(node.args[0], ast.Constant)
        and isinstance(node.args[0].value, str)
    ]


def _file_recovery_state(root: Path) -> tuple[dict[str, Any], str, int, bool, bool]:
    from anisguard.core.backup_manager import BackupManager

    try:
        preview = BackupManager(initialize=False).preview_undo(repo_scope=root)
    except _SCAN_ERRORS:
        preview = {"state": "receipt_read_failed"}
    state = preview["state"]
    if state == "baseline_verified":
        historical = preview["historical_receipt"]
        return (
            preview,
            " Verified the saved current baseline and preimage for the exact tracked target."
            f" Historical receipt {historical['receipt_id']} is recorded as {historical['state']}.",
            0,
            True,
            False,
        )
    if state == "ready":
        return (
            preview,
            " Verified the latest eligible file-recovery receipt and its required hashes.",
            0,
            True,
            False,
        )
    if state == "no_reversible_receipt":
        return (
            preview,
            " No eligible file-recovery receipt was available for this project.",
            0,
            False,
            False,
        )
    if state == "receipt_read_failed":
        return (
            preview,
            " File-recovery receipt inspection was unavailable.",
            0,
            True,
            True,
        )
    return (
        preview,
        " The latest eligible file-recovery receipt has incomplete or changed evidence.",
        1,
        True,
        False,
    )


def _migration_shield(
    root: Path,
    sources: dict[str, str],
    unavailable_paths: set[str],
    migration_sources: tuple[str, ...] = _MIGRATION_SOURCES,
) -> dict[str, Any]:
    scanned = []
    findings = 0
    incomplete = bool(unavailable_paths.intersection(migration_sources))
    for path in migration_sources:
        if path not in sources:
            continue
        try:
            guard = _load_candidate_guard("shield_migration_guard.py")
            text = sources[path]
            statements = _library_schema_sql(text) if path.endswith(".py") else [text]
            if not statements:
                incomplete = True
                continue
            findings += sum(
                result["total_violations"]
                for result in (
                    guard.audit_sql_text(text, source_label=path, repo_scope=root)
                    for text in statements
                )
            )
        except _SCAN_ERRORS:
            incomplete = True
            continue
        scanned.append(path)
    preview, receipt_summary, receipt_findings, inspected, receipt_unavailable = (
        _file_recovery_state(root)
    )
    row = _shield_row(
        "migration",
        "Database & File Rollback Guard",
        scanned,
        findings + receipt_findings,
        (
            "Checked selected SQL for destructive statements."
            if scanned
            else "No selected SQL was verified."
        )
        + receipt_summary,
        unavailable=incomplete or receipt_unavailable,
        inspected_receipt=inspected,
    )
    row["live_undo_state"] = preview["state"]
    row["file_recovery"] = {
        key: preview[key]
        for key in ("baseline", "historical_receipt", "receipt_history")
        if key in preview
    }
    return row


def collect_shield_report(repo_scope: str | Path) -> dict[str, Any]:
    """Run static safeguards on canonical or bounded discovered repo sources without execution."""
    root = _repo_root(str(repo_scope))
    if str(root) != str(repo_scope):
        raise ValueError("Shield checks require the exact canonical project")
    sources, hashes, unavailable_paths = _read_shield_sources(root)
    py_targets, ps_targets, http_targets, migration_targets = _resolve_shield_targets(
        root, sources, hashes, unavailable_paths
    )
    (
        reviewed,
        required_paths,
        core_sources,
        core_hashes,
        unavailable_core,
        core_evidence_complete,
    ) = _reviewed_source_rules(root, sources)
    sources.update(core_sources)
    hashes.update(core_hashes)
    unavailable_paths |= unavailable_core
    migration = _migration_shield(root, sources, unavailable_paths, migration_targets)
    return {
        "schema_version": 1,
        "repo_scope": str(root),
        "checked_at": datetime.now(timezone.utc).isoformat(),
        "read_only": True,
        "source_sha256": hashes,
        "unavailable_source_paths": sorted(unavailable_paths),
        "live_undo_state": migration["live_undo_state"],
        "shields": [
            _language_shield(
                root,
                sources,
                unavailable_paths,
                "dependency",
                "Package & Dependency Guard",
                "shield_dependency_guard.py",
                dict.fromkeys(py_targets, "check_code_dependencies"),
                "Checked Python imports against the standard library, local modules and dependency declarations. Installation and package safety were outside this scan.",
                scoped=True,
                findings_key="unverified_imports",
            ),
            _route_shield(sources, unavailable_paths, http_targets),
            migration,
            _language_shield(
                root,
                sources,
                unavailable_paths,
                "shell",
                "Shell Command Boundary Guard",
                "shield_shell_injection.py",
                {
                    **dict.fromkeys(py_targets, "audit_python_code"),
                    **dict.fromkeys(ps_targets, "audit_powershell_code"),
                },
                "Checked selected source for command-building patterns that need review.",
            ),
            _negative_shield(
                root,
                sources,
                unavailable_paths,
                reviewed,
                required_paths,
                core_evidence_complete,
                (*py_targets, *ps_targets),
            ),
            _language_shield(
                root,
                sources,
                unavailable_paths,
                "socket",
                "Socket & Process Leak Guard",
                "shield_socket_guard.py",
                {
                    **dict.fromkeys(py_targets, "audit_python_sockets"),
                    **dict.fromkeys(ps_targets, "audit_powershell_sockets"),
                },
                "Checked selected source for listener binding and cleanup patterns. Live socket and process behavior was outside this scan.",
            ),
        ],
    }


def _fit_report(payload: dict[str, Any]) -> dict[str, Any]:
    """Prefer 12 KiB; preserve all identities within the managed 16 KiB envelope."""

    def size():
        return (
            len(
                json.dumps(
                    payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False
                ).encode("utf-8")
            )
            + 84
        )

    if size() <= 12288:
        return payload
    omitted_examples = 0
    omitted_ids = 0
    for check in payload["checks"]:
        omitted_examples += len(check.pop("finding_examples", []))
        omitted_ids += len(check.pop("finding_ids", []))
        check["evidence"] = check.get("evidence", "")[:60]
        check["limitations"] = check.get("limitations", [])[:1]
    payload["report_omissions"] = {
        "finding_examples": omitted_examples,
        "finding_ids": omitted_ids,
    }
    if size() <= 12288:
        return payload
    _compact_report_checks(payload)
    if size() <= 16384:
        return payload
    _omit_report_details(payload)
    # For a pathological scope/path envelope the consumer can refuse admission;
    # the report still returns every identity and an explicit size qualification.
    if size() > 16384:
        payload["report_omissions"]["envelope_exceeded"] = True
    return payload


def _compact_report_checks(payload: dict[str, Any]) -> None:
    identities = payload["candidate_files"]
    for check in payload["checks"]:
        identifier = check["id"]
        for index, row in enumerate(identities):
            if identifier.partition(":")[2] == row["path"]:
                check["id"] = identifier[: -(len(row["path"]) + 1)]
                check["candidate_index"] = index
                break
        check.pop("evidence", None)
        check.pop("limitations", None)


def _omit_report_details(payload: dict[str, Any]) -> None:
    omitted_rules = 0
    dropped_counts: dict[str, int] = {}
    dropped_omitted_findings = 0
    dropped_references = 0
    for check in payload["checks"]:
        omitted_rules += len(check.pop("rules", {}))
        for name, count in check.pop("counts", {}).items():
            if type(count) is int:
                dropped_counts[name] = dropped_counts.get(name, 0) + count
        dropped_omitted_findings += check.pop("omitted_finding_count", 0)
        dropped_references += bool(check.pop("genesis_reference", None))
        if check["status"] == "pass":
            check["status"] = "unknown"
    payload["report_omissions"]["rule_details"] = omitted_rules
    payload["report_omissions"]["finding_totals"] = dropped_counts
    payload["report_omissions"]["previously_omitted_findings"] = (
        dropped_omitted_findings
    )
    payload["report_omissions"]["reference_details"] = dropped_references
    payload["overall_status"] = (
        "fail" if any(c["status"] == "fail" for c in payload["checks"]) else "unknown"
    )


def _verify_candidate_hash(content: bytes, digest: str, label: str) -> None:
    if (
        not isinstance(digest, str)
        or not _SHA256.fullmatch(digest)
        or hashlib.sha256(content).hexdigest() != digest
    ):
        raise ValueError(f"{label} hash mismatch")


def _candidate_identity(root, record, seen):
    rel, target = _safe_relative_path(root, record.get("path"))
    if rel in seen:
        raise ValueError("duplicate candidate path")
    seen.add(rel)
    before = _bytes_field(record, "before_bytes")
    candidate = _bytes_field(record, "candidate_bytes")
    before_hash = record.get("before_sha256")
    candidate_hash = record.get("candidate_sha256")
    _verify_candidate_hash(before, before_hash, "before_bytes")
    _verify_candidate_hash(candidate, candidate_hash, "candidate_bytes")
    if not target.exists() or not target.is_file():
        raise ValueError("current target is missing or not a regular file")
    current_bytes = _read_current_bounded(root, target)
    if hashlib.sha256(current_bytes).hexdigest() != before_hash:
        raise ValueError("current disk bytes drifted from before_sha256")
    return rel, before, candidate, before_hash, candidate_hash


def _analyze_candidate(root, record, context, seen, identities, all_checks) -> None:
    rel, before, candidate, before_hash, candidate_hash = _candidate_identity(
        root, record, seen
    )
    identities.append(
        {
            "path": rel,
            "before_sha256": before_hash,
            "candidate_sha256": candidate_hash,
        }
    )
    if max(len(before), len(candidate)) > 65536:
        all_checks.append(
            _check(
                f"candidate.validation:{rel}",
                "unknown",
                "content omitted at size bound",
                limitations=["content omitted"],
                rules={"integrity": "pass", "content": "unknown"},
                candidate_bytes=len(candidate),
            )
        )
        return
    try:
        content_checks = _candidate_checks(rel, candidate, context, root)
    except RecursionError:
        content_checks = [
            _check(
                "analysis.depth",
                "unknown",
                "valid source exceeded a static analyzer recursion limit",
                limitations=["analysis incomplete; proposed bytes remain hash-bound"],
            )
        ]
    all_checks.append(_summarize_candidate(rel, content_checks))


def _summarize_candidate(rel: str, content_checks: list[dict]) -> dict:
    syntax_checks = [
        item for item in content_checks if item["id"].startswith("syntax.")
    ]
    other_checks = [item for item in content_checks if item not in syntax_checks]
    rules: dict[str, str] = {"integrity": "pass"}
    detail: dict[str, Any] = {}
    evidence = "candidate validation"
    primary_id = "candidate.validation"
    all_statuses: list[str] = []
    for item in syntax_checks:
        rules[item["id"]] = item["status"]
        all_statuses.append(item["status"])
        primary_id = item["id"]
        evidence = item["evidence"]
    for item in other_checks:
        if isinstance(item.get("rules"), dict):
            rules.update(item["rules"])
            all_statuses.extend(item["rules"].values())
            detail.update(
                {
                    key: value
                    for key, value in item.items()
                    if key
                    in {
                        "counts",
                        "finding_ids",
                        "finding_examples",
                        "omitted_finding_count",
                        "genesis_reference",
                        "route_count",
                        "violation_count",
                        "preimage_verified",
                    }
                }
            )
            if item.get("finding_ids"):
                evidence = "candidate syntax and bounded guard findings"
        else:
            rules[item["id"]] = item["status"]
            all_statuses.append(item["status"])
            detail.update(
                {
                    key: value
                    for key, value in item.items()
                    if key in {"violation_count", "preimage_verified"}
                }
            )
    combined_status = (
        "fail"
        if "fail" in all_statuses
        else "unknown"
        if "unknown" in all_statuses
        else "pass"
    )
    return _check(
        f"{primary_id}:{rel}",
        combined_status,
        "guard summary" if other_checks else evidence,
        limitations=["static review required"],
        rules=rules,
        **detail,
    )


def _validate_candidate_records(root, files, context, identities, all_checks) -> None:
    files = sorted(
        files,
        key=lambda item: str(item.get("path", "")) if isinstance(item, dict) else "",
    )[:16]
    seen: set[str] = set()
    for record in files:
        if not isinstance(record, dict):
            all_checks.append(
                _check(
                    "input.record",
                    "fail",
                    "each candidate record must be an object",
                )
            )
            continue
        try:
            _analyze_candidate(root, record, context, seen, identities, all_checks)
        except (TypeError, ValueError, OSError) as exc:
            all_checks.append(
                _check(
                    f"candidate.integrity:{_diagnostic_name(record.get('path', '<unknown>'))}",
                    "fail",
                    str(exc),
                )
            )


def validate_candidates(
    repo_scope: str, files: list[dict[str, Any]], context: dict[str, Any] | None = None
) -> dict[str, Any]:
    """Validate a bounded set of exact proposed bytes without executing them."""
    if context is None:
        context = {}
    root_error = None
    try:
        root = _repo_root(repo_scope)
    except (TypeError, ValueError, OSError) as exc:
        root = None
        root_error = str(exc)

    all_checks: list[dict[str, Any]] = []
    identities: list[dict[str, str]] = []
    if root is None:
        all_checks.append(
            _check("scope.repo", "fail", root_error or "invalid repository scope")
        )
    elif not isinstance(context, dict):
        all_checks.append(
            _check("input.context", "fail", "context must be an object when supplied")
        )
    elif not isinstance(files, list) or not files:
        all_checks.append(
            _check("input.files", "fail", "files must be a non-empty list")
        )
    else:
        all_checks.append(
            _check(
                "scope.repo",
                "pass",
                "repo_scope resolves to the requested existing repository directory",
            )
        )
        if len(files) > 16:
            all_checks.append(
                _check(
                    "input.bound",
                    "unknown",
                    "candidate count exceeds the 16-file analysis bound",
                    omitted_candidate_count=len(files) - 16,
                )
            )
        _validate_candidate_records(root, files, context, identities, all_checks)

    identities.sort(key=lambda item: item["path"])
    statuses = {item["status"] for item in all_checks}
    overall = (
        "fail" if "fail" in statuses else "unknown" if "unknown" in statuses else "pass"
    )
    payload: dict[str, Any] = {
        "schema": "managed_change_validation.v1",
        "rule_version": RULE_VERSION,
        "repo_scope": str(root) if root else _diagnostic_name(repo_scope),
        "candidate_files": identities,
        "checks": all_checks,
        "overall_status": overall,
    }
    payload = _fit_report(payload)
    return {**payload, "report_sha256": _digest(payload)}


CIRCUIT_SHIELD_RULE_VERSION = "managed-candidate-shield-delta/1"
_CIRCUIT_PYTHON_SHIELDS = {
    "dependency": ("shield_dependency_guard.py", "check_code_dependencies"),
    "shell": ("shield_shell_injection.py", "audit_python_code"),
    "socket": ("shield_socket_guard.py", "audit_python_sockets"),
    "negative_invariants": (
        "shield_negative_invariants.py",
        "check_negative_invariants",
    ),
}


def _circuit_finding_key(row, lines):
    rule = row.get("id", row.get("invariant_id", row.get("package", row.get("name"))))
    if not isinstance(rule, str):
        raise ValueError("guard finding has no rule or package identity")
    locations = row.get("matched_patterns", [row.get("line")])
    for location in locations:
        if isinstance(location, str) and re.fullmatch(r"line [0-9]+", location):
            location = int(location[5:])
        if isinstance(location, int) and 1 <= location <= len(lines):
            location = lines[location - 1].strip()
        yield (rule, str(location))


def _circuit_guard_result(name, path, text, root, reviewed):
    filename, scanner = _CIRCUIT_PYTHON_SHIELDS[name]
    options = {}
    if name in {"dependency", "negative_invariants"}:
        options["repo_scope"] = root
    if name == "negative_invariants":
        options["reviewed"] = reviewed
    result = getattr(_load_candidate_guard(filename), scanner)(text, path, **options)
    if name == "dependency":
        # Unknown imports and declaration errors cannot prove zero regressions.
        return Counter(), result["status"] == "pass"
    rows = result["violations"]
    if not isinstance(rows, list):
        raise ValueError("guard findings are malformed")
    lines = text.splitlines()
    counts = Counter(key for row in rows for key in _circuit_finding_key(row, lines))
    complete = not (result.get("errors") or result.get("error"))
    if name == "negative_invariants":
        # The public guard caps each built-in rule's returned witnesses at three.
        complete &= not any(len(row["matched_patterns"]) >= 3 for row in rows)
    return counts, complete


def _circuit_python_text(content, path):
    encoding, _ = tokenize.detect_encoding(io.BytesIO(content).readline)
    text = content.decode(encoding)
    compile(text, path, "exec")
    return text


def _circuit_migration_shield(path, before, after, root):
    guard = _load_candidate_guard("shield_migration_guard.py")

    def scan(text):
        statements = _library_schema_sql(text) if path.endswith(".py") else [text]
        return Counter(
            (row["rule_id"], row["matched_text"])
            for statement in statements
            for row in guard.audit_sql_text(
                statement, source_label=path, repo_scope=root
            )["violations"]
        ), bool(statements)

    old, _ = scan(before)
    new, covered = scan(after)
    introduced = new - old
    status = "fail" if introduced else "pass" if covered else "unknown"
    return status, [
        {"shield": "migration", "rule": rule, "introduced_count": count}
        for (rule, _), count in sorted(introduced.items())
    ]


def _circuit_source_shields(path, before, after, root, reviewed, policy_complete):
    try:
        new_text = _circuit_python_text(after, path)
    except (SyntaxError, UnicodeError):
        return {"syntax": "fail"}, []
    try:
        old_text = _circuit_python_text(before, path)
    except (SyntaxError, UnicodeError):
        return {"preimage_analysis": "unknown"}, []
    statuses, findings = {}, []
    for shield in _CIRCUIT_PYTHON_SHIELDS:
        old, old_complete = _circuit_guard_result(
            shield, path, old_text, root, reviewed
        )
        new, new_complete = _circuit_guard_result(
            shield, path, new_text, root, reviewed
        )
        introduced = new - old
        complete = new_complete and (old_complete or shield == "dependency")
        if shield == "negative_invariants":
            complete &= policy_complete
        statuses[shield] = "fail" if introduced else "pass" if complete else "unknown"
        findings.extend(
            {"shield": shield, "rule": rule, "introduced_count": count}
            for (rule, _), count in sorted(introduced.items())
        )
    if path == "server.py":
        routes = _load_candidate_guard("shield_route_auth.py")
        current = routes.summarize_route_sources({path: new_text})
        previous = routes.summarize_route_sources({path: old_text}) if old_text else {}

        def route_findings(result):
            return (
                set(result.get("unprotected_mutating_routes") or ())
                | set(result.get("classification_mismatches", ()))
                | (
                    {"non_loopback_listener"}
                    if result.get("localhost_isolation_enforced") is False
                    else set()
                )
            )

        new_routes = route_findings(current) - route_findings(previous)
        statuses["route_auth"] = (
            "fail"
            if new_routes
            else "pass"
            if current["status"] == "pass"
            else "unknown"
        )
        findings.extend(
            {"shield": "route_auth", "rule": route, "introduced_count": 1}
            for route in sorted(new_routes)
        )
    if path in {"anisguard/core/repository_library.py", "repository_library.py"}:
        statuses["migration"], introduced = _circuit_migration_shield(
            path, old_text, new_text, root
        )
        findings.extend(introduced)
    return statuses, findings


def _circuit_shield_candidate(root, row, seen, reviewed, policy_complete):
    path, target = _safe_relative_path(root, row["path"])
    if path in seen:
        raise ValueError("duplicate circuit candidate path")
    seen.add(path)
    before = _bytes_field(row, "before_bytes")
    after = _bytes_field(row, "candidate_bytes")
    _verify_candidate_hash(before, row["before_sha256"], "before_bytes")
    _verify_candidate_hash(after, row["candidate_sha256"], "candidate_bytes")
    if row["before_state"] not in {"present", "absent"} or (
        row["before_state"] == "absent" and before
    ):
        raise ValueError("circuit preimage state is invalid")
    current = _read_current_bounded(root, target, limit=max(1, len(after)))
    _verify_candidate_hash(current, row["candidate_sha256"], "current disk bytes")
    suffix = PurePosixPath(path).suffix.lower()
    if suffix in {".py", ".pyw"}:
        rules, findings = _circuit_source_shields(
            path, before, after, root, reviewed, policy_complete
        )
    elif suffix == ".sql":
        status, findings = _circuit_migration_shield(
            path, before.decode("utf-8"), after.decode("utf-8"), root
        )
        rules = {"migration": status}
    else:
        rules, findings = {"source_coverage": "unknown"}, []
    return {
        **{
            key: row[key]
            for key in ("path", "before_state", "before_sha256", "candidate_sha256")
        },
        "rules": rules,
        "finding_count": sum(row["introduced_count"] for row in findings),
        "findings": findings[:16],
    }


def validate_circuit_candidates(
    repo_scope: str, files: list[dict[str, Any]]
) -> dict[str, Any]:
    """Read-only shield deltas for in-place candidate bytes and Git preimages."""
    root = _repo_root(repo_scope)
    if str(root) != repo_scope:
        raise ValueError("Circuit validation requires the exact canonical project")
    if not files or len(files) > 64:
        raise ValueError("Circuit candidate count must be between 1 and 64")
    reviewed, policy_complete = _load_candidate_guard(
        "shield_negative_invariants.py"
    ).reviewed_core_constraints(root)
    rows, seen = [], set()
    for row in sorted(files, key=lambda item: item["path"]):
        try:
            current = _circuit_shield_candidate(
                root, row, seen, reviewed, policy_complete
            )
        except (KeyError, OSError, ValueError, RecursionError) as exc:
            current = {
                **{
                    key: row.get(key)
                    for key in (
                        "path",
                        "before_state",
                        "before_sha256",
                        "candidate_sha256",
                    )
                },
                "rules": {"candidate_analysis": "unknown"},
                "finding_count": 0,
                "findings": [],
                "reason": f"candidate shield evidence unavailable: {type(exc).__name__}",
            }
        rows.append(current)
    rules = {status for row in rows for status in row["rules"].values()}
    payload = {
        "schema": "managed_circuit_candidate_validation.v1",
        "rule_version": CIRCUIT_SHIELD_RULE_VERSION,
        "repo_scope": str(root),
        "candidate_files": rows,
        "overall_status": "fail"
        if "fail" in rules
        else "pass"
        if rules == {"pass"}
        else "unknown",
    }
    return {**payload, "report_sha256": _digest(payload)}
