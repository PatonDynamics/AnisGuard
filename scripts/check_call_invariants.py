#!/usr/bin/env python3
"""Inspect bounded, hash-verified static caller and import impact."""

from __future__ import annotations

import ast
import builtins
import hashlib
import inspect
import json
import os
import sqlite3
import symtable
import sys
import time
from contextlib import closing
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parent.parent
if __package__ in (None, ""):
    sys.path.insert(0, str(REPO_ROOT))

from anisguard.core.repository_library import (  # noqa: E402
    LibraryError,
    _connect_readonly,
    _library_directory,
    _materialized_graph_id,
    _open_database_fd,
    _safe_read,
    _stat_key,
    _validate_database,
)

CALL_RULE_VERSION = "candidate-python-call-route-invariants-v2"
_PYTHON_GLOBALS = frozenset(vars(builtins)) | {
    "__annotations__",
    "__builtins__",
    "__cached__",
    "__file__",
    "__loader__",
    "__name__",
    "__package__",
    "__path__",
    "__spec__",
}


def _bindings(table):
    return {
        symbol.get_name()
        for symbol in table.get_symbols()
        if symbol.is_local() or symbol.is_imported() or symbol.is_namespace()
    }


def _unbound_references(table, globals_):
    unresolved = set()
    tables = [table]
    while tables:
        scope = tables.pop()
        tables.extend(scope.get_children())
        unresolved.update(
            symbol.get_name()
            for symbol in scope.get_symbols()
            if symbol.is_referenced()
            and symbol.is_global()
            and symbol.get_name() not in globals_
        )
    return unresolved


def _signature(args):
    def parameter(name, kind, default=inspect.Parameter.empty):
        return inspect.Parameter(name.arg, kind, default=default)

    positional = [*args.posonlyargs, *args.args]
    required = len(positional) - len(args.defaults)
    parameters = [
        parameter(
            name,
            inspect.Parameter.POSITIONAL_ONLY
            if index < len(args.posonlyargs)
            else inspect.Parameter.POSITIONAL_OR_KEYWORD,
            inspect.Parameter.empty if index < required else None,
        )
        for index, name in enumerate(positional)
    ]
    if args.vararg:
        parameters.append(parameter(args.vararg, inspect.Parameter.VAR_POSITIONAL))
    parameters.extend(
        parameter(
            name,
            inspect.Parameter.KEYWORD_ONLY,
            inspect.Parameter.empty if default is None else None,
        )
        for name, default in zip(args.kwonlyargs, args.kw_defaults)
    )
    if args.kwarg:
        parameters.append(parameter(args.kwarg, inspect.Parameter.VAR_KEYWORD))
    return inspect.Signature(parameters)


def _python_model(content: bytes, path: str):
    tree = ast.parse(content, filename=path)
    table = symtable.symtable(content, path, "exec")
    nodes = list(ast.walk(tree))
    assigned = {
        node.id
        for node in nodes
        if isinstance(node, ast.Name) and isinstance(node.ctx, (ast.Store, ast.Del))
    } | {node.arg for node in nodes if isinstance(node, ast.arg)}
    assigned.update(
        node.asname or node.name.split(".")[0]
        for node in nodes
        if isinstance(node, ast.alias)
    )
    definitions = {}
    for node in nodes:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            definitions[node.name] = definitions.get(node.name, 0) + 1
    functions = {
        node.name: _signature(node.args)
        for node in tree.body
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
        and not node.decorator_list
        and node.name not in assigned
        and definitions[node.name] == 1
    }
    uncertain = any(
        isinstance(node, ast.alias)
        and node.name == "*"
        or isinstance(node, ast.Call)
        and isinstance(node.func, ast.Name)
        and node.func.id in {"eval", "exec", "globals", "locals", "__import__"}
        for node in nodes
    )
    return tree, nodes, table, functions, uncertain


def _literal_call_violations(nodes, functions):
    problems = []
    for node in nodes:
        if not isinstance(node, ast.Call) or not isinstance(node.func, ast.Name):
            continue
        name = node.func.id
        if name not in functions or any(
            isinstance(arg, ast.Starred) for arg in node.args
        ):
            continue
        if any(arg.arg is None for arg in node.keywords):
            continue
        try:
            functions[name].bind(
                *[None for _ in node.args], **{arg.arg: None for arg in node.keywords}
            )
        except TypeError:
            problems.append(f"line {node.lineno}: arguments do not match {name}()")
    return problems


def _candidate_import_violations(tree, models):
    problems = []
    for node in tree.body:
        if not isinstance(node, ast.ImportFrom) or node.level or not node.module:
            continue
        target = models.get(node.module)
        if target is None:
            continue
        _, _, table, _, uncertain = target
        bindings = _bindings(table)
        if uncertain or "__getattr__" in bindings:
            continue
        for name in node.names:
            if name.name != "*" and name.name not in bindings:
                problems.append(
                    f"line {node.lineno}: {node.module} does not define {name.name}"
                )
    return problems


def _prepare_candidate(row, detail):
    path, before, after = row["path"], row["before_bytes"], row["candidate_bytes"]
    issues, gaps = detail["violations"], detail["limitations"]
    before_digest = (
        hashlib.sha256(before).hexdigest() if isinstance(before, bytes) else None
    )
    if (
        before_digest != row["before_sha256"]
        or hashlib.sha256(after).hexdigest() != row["candidate_sha256"]
    ):
        issues.append("candidate or preimage hash differs")
    elif row["before_state"] not in {"present", "absent"}:
        gaps.append("candidate preimage is unavailable")
    elif Path(path).suffix.lower() not in {".py", ".pyw"}:
        gaps.append("no call-binding model for this source language")
    else:
        try:
            return _python_model(after, path)
        except SyntaxError:
            issues.append("Python candidate cannot be parsed into a call-binding model")
        except RecursionError:
            gaps.append("candidate exceeds the Python analysis depth")
    return None


def _check_route_invariants(content, path, issues, gaps):
    from io import BytesIO
    from tokenize import detect_encoding

    from anisguard.core.managed_change_validation import _load_candidate_guard

    text = content.decode(detect_encoding(BytesIO(content).readline)[0])
    routes = _load_candidate_guard("shield_route_auth.py").summarize_route_sources(
        {path: text}
    )
    if routes["finding_count"]:
        issues.append("recognized backend route or listener invariant failed")
    elif routes["status"] != "pass":
        gaps.append("backend route inventory or loopback binding is unverified")


def _check_public_interface(before, path, functions, gaps):
    if before:
        try:
            previous = _python_model(before, path)
        except (SyntaxError, RecursionError):
            gaps.append("preimage call interfaces could not be parsed")
        else:
            if any(
                functions.get(name) != signature
                for name, signature in previous[3].items()
                if not name.startswith("_")
            ):
                gaps.append(
                    "public call interface changed; external callers need review"
                )


def _check_candidate_model(row, detail, model, models):
    tree, nodes, table, functions, uncertain = model
    issues, gaps = detail["violations"], detail["limitations"]
    if uncertain:
        gaps.append("dynamic Python bindings cannot be checked statically")
    else:
        for name in sorted(
            _unbound_references(table, _bindings(table) | _PYTHON_GLOBALS)
        ):
            issues.append(f"unbound global reference: {name}")
    issues.extend(_literal_call_violations(nodes, functions))
    issues.extend(_candidate_import_violations(tree, models))
    if row["path"] == "server.py":
        _check_route_invariants(row["candidate_bytes"], row["path"], issues, gaps)
    _check_public_interface(row["before_bytes"], row["path"], functions, gaps)


def check_candidate_invariants(files: list[dict[str, Any]]) -> dict[str, Any]:
    """Check named Python bindings, direct call signatures and recognized routes.

    Candidate files are never imported. The catalogue remains available through
    check_file_invariants for separately qualified caller-impact diagnostics.
    """
    rows, models, prepared = [], {}, []
    for row in files:
        identity = {
            key: row[key]
            for key in ("path", "before_state", "before_sha256", "candidate_sha256")
        }
        detail = {**identity, "violations": [], "limitations": []}
        rows.append(detail)
        model = _prepare_candidate(row, detail)
        if model is not None:
            module = ".".join(Path(row["path"]).with_suffix("").parts)
            if not module.endswith(".__init__"):
                models[module] = model
            prepared.append((row, detail, model))
    for row, detail, model in prepared:
        _check_candidate_model(row, detail, model, models)
    for row in rows:
        row["status"] = (
            "fail" if row["violations"] else "unknown" if row["limitations"] else "pass"
        )
        row["violations"] = row["violations"][:16]
    statuses = {row["status"] for row in rows}
    status = (
        "fail" if "fail" in statuses else "pass" if statuses == {"pass"} else "unknown"
    )
    return {"rule_version": CALL_RULE_VERSION, "status": status, "files": rows}


def _catalogue_rows(root: Path, names: tuple[str, str]) -> list:
    with _library_directory(root) as directory:
        fd = _open_database_fd(directory)
        try:
            with closing(_connect_readonly(fd)) as conn:
                _validate_database(conn, root, check_integrity=False)
                graph_id = _materialized_graph_id(conn)
                graph = conn.execute(
                    "SELECT 1 FROM graph_snapshots WHERE graph_id=? "
                    "AND state='current' AND freshness='current'",
                    (graph_id,),
                ).fetchone()
                if graph is None:
                    raise ValueError("no current source graph snapshot")
                return conn.execute(
                    """
                    SELECT source_path,target_path,source_sha256,target_sha256,kind
                    FROM relations WHERE rowid IN (
                        SELECT rowid FROM relations WHERE graph_id=? AND source_path IN (?,?)
                        UNION
                        SELECT rowid FROM relations WHERE graph_id=? AND target_path IN (?,?)
                    )
                    ORDER BY source_path,target_path,kind LIMIT 129
                    """,
                    (graph_id, *names, graph_id, *names),
                ).fetchall()
        finally:
            os.close(fd)


def _relation_impact(rows, names, target_hash, current_endpoint_hash):
    incoming: list[tuple[str, str]] = []
    outgoing: list[tuple[str, str]] = []
    stale_or_missing = 0
    truncated_rows = max(0, len(rows) - 128)
    rows = rows[:128]
    for source, target_path, source_hash, target_hash_row, kind in rows:
        if target_path in names and target_hash_row == target_hash:
            related_hash = current_endpoint_hash(source)
            if related_hash and related_hash == source_hash:
                incoming.append((source, kind))
            else:
                stale_or_missing += 1
        elif source in names and source_hash == target_hash:
            related_hash = current_endpoint_hash(target_path)
            if related_hash and related_hash == target_hash_row:
                outgoing.append((target_path, kind))
            else:
                stale_or_missing += 1
        else:
            stale_or_missing += 1

    return _impact_report(incoming, outgoing, stale_or_missing, truncated_rows)


def _impact_report(incoming, outgoing, stale_or_missing, truncated_rows):
    callers = [r[0] for r in incoming if r[1] == "calls"]
    importers = [r[0] for r in incoming if r[1] == "imports"]
    callees = [r[0] for r in outgoing if r[1] == "calls"]
    imports = [r[0] for r in outgoing if r[1] == "imports"]

    return {
        "impact_summary": {
            "total_callers": len(callers),
            "total_importers": len(importers),
            "total_callees": len(callees),
            "total_imports": len(imports),
        },
        "downstream_callers": sorted(set(callers))[:32],
        "downstream_importers": sorted(set(importers))[:32],
        "verified_relation_count": len(incoming) + len(outgoing),
        "omitted_stale_or_missing_relation_count": stale_or_missing,
        "relation_scan_truncated": truncated_rows > 0,
        "omitted_caller_count": max(0, len(set(callers)) - 32),
        "omitted_importer_count": max(0, len(set(importers)) - 32),
        "limitations": [
            "hash-bound source relations describe potential impact; they do not prove a contract or its safety"
        ],
    }


def _endpoint_hash_reader(root: Path):
    hashes: dict[str, str | None] = {}

    def endpoint_hash(path: str) -> str | None:
        # Recheck each endpoint on the next inspection. The same source often
        # appears across many rows within one catalogue result.
        if path not in hashes:
            try:
                content, identity = _safe_read(root, path)
                if identity != _stat_key((root / path).lstat()):
                    raise ValueError("source changed its named path during inspection")
                hashes[path] = hashlib.sha256(content).hexdigest()
            except (OSError, LibraryError, ValueError, NotImplementedError):
                hashes[path] = None
        return hashes[path]

    return endpoint_hash


def check_file_invariants(
    target_file: str, *, repo_scope: str | Path = REPO_ROOT
) -> dict[str, Any]:
    t0 = time.perf_counter()
    root = Path(repo_scope)
    endpoint_hash = _endpoint_hash_reader(root)

    def relative_path(value: str) -> str:
        path = Path(value)
        return (
            path.relative_to(root).as_posix() if path.is_absolute() else path.as_posix()
        )

    def unavailable(reason: str, target: str) -> dict[str, Any]:
        return {
            "valid": None,
            "status": "unknown",
            "latency_ms": round((time.perf_counter() - t0) * 1000.0, 3),
            "target": target,
            "limitations": [reason],
            "callers": [],
            "importers": [],
        }

    try:
        if (
            not root.is_absolute()
            or not root.is_dir()
            or root.resolve(strict=True) != root
        ):
            raise ValueError("scope must be an existing canonical directory")
        target_rel = relative_path(target_file)
        target_hash = endpoint_hash(target_rel)
        if target_hash is None:
            raise ValueError("target is unsafe, missing or outside its byte bound")
    except (OSError, ValueError):
        return unavailable("target scope or bytes unavailable", target_file)

    names = (str(root / target_rel), target_rel)
    try:
        rows = _catalogue_rows(root, names)
    except FileNotFoundError:
        return unavailable(
            "repository.sqlite3 not present; no call-graph evidence available",
            target_rel,
        )
    except (OSError, LibraryError, sqlite3.Error, ValueError, NotImplementedError):
        return unavailable("current repository graph catalogue unavailable", target_rel)

    def current_endpoint_hash(value: str) -> str | None:
        try:
            return endpoint_hash(relative_path(value))
        except (TypeError, ValueError):
            return None

    impact = _relation_impact(rows, names, target_hash, current_endpoint_hash)
    return {
        "valid": None,
        "status": "unknown",
        "latency_ms": round((time.perf_counter() - t0) * 1000.0, 3),
        "target": target_rel,
        **impact,
    }


def main():
    if len(sys.argv) < 2:
        print("Usage: python3 check_call_invariants.py <file_path>")
        sys.exit(1)

    target = sys.argv[1]
    result = check_file_invariants(target)
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
