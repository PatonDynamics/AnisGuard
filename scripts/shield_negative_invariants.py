#!/usr/bin/env python3
"""Review cues from built-in rules and receipt-approved Core Memory records."""

from __future__ import annotations

import argparse
import ast
import json
import re
import sys
import time
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parent.parent
# Canonical Hard Negative Invariants derived from Project Genesis & Past Failures
NEGATIVE_INVARIANTS = [
    {
        "id": "inv_no_sqlite_fts5_clustering",
        "name": "No SQLite FTS5 for Dense Clustering",
        "rule": "Dense semantic clustering must be computed natively in C++ gem-core, not SQLite FTS5.",
        "origin": "project_genesis.md / owner mandate",
        "severity": "critical",
    },
    {
        "id": "inv_no_hamiltonian_discrete_code",
        "name": "No Continuous Hamiltonian Energy for Code",
        "rule": "Do not model discrete code mutations with continuous Hamiltonian mechanics. (Vyer failure lesson)",
        "origin": "Vyer failure analysis / project_genesis.md",
        "severity": "critical",
    },
    {
        "id": "inv_no_unsafe_shell_interpolation",
        "name": "No Unsafe Shell Interpolation",
        "rule": "Never interpolate raw strings into shell=True or Invoke-Expression. Mandate parameterized argument lists.",
        "origin": "ANIS backend protection contract",
        "severity": "high",
    },
    {
        "id": "inv_httplistener_retry_guard",
        "name": "HttpListener Socket Race Guard",
        "rule": "HttpListener Start() calls in server.ps1 must be wrapped in a bounded retry/backoff loop to prevent race conditions on port recycling.",
        "origin": "Windows presence socket bug fix",
        "severity": "high",
    },
]


def reviewed_core_constraints(repo_scope: Path | str) -> tuple[list[dict], bool]:
    from anisguard.controller.context_controller_policy import (
        reviewed_core_negative_snapshot,
    )

    reviewed, complete = reviewed_core_negative_snapshot(
        str(repo_scope), require_scope_binding=True
    )
    # A supersession that depends on request conditions cannot safely activate
    # either rule for a source-only scan.
    superseded = {identity for row in reviewed for identity in row["supersedes"]}
    return [row for row in reviewed if row["id"] not in superseded], complete


def _core_source_cues(
    code: str, file_path: str, reviewed: list[dict]
) -> tuple[list[dict], int]:
    scanned = 0
    cues = []
    for row in reviewed:
        source_check = row.get("source_check")
        if (
            row["conditions"]
            or not source_check
            or file_path not in source_check["paths"]
        ):
            continue
        scanned += 1
        if source_check["contains"] in code:
            cues.append(
                {
                    "invariant_id": row["id"],
                    "name": "Reviewed Core avoidance rule",
                    "rule": row["text"],
                    "origin": row["review_receipt"],
                    "severity": "review",
                    "matched_patterns": [source_check["contains"]],
                    "evidence_refs": row["evidence_refs"],
                }
            )
    return cues, scanned


_SQL_CLUSTERING = re.compile(r"(?is)\b(?:file_fts|fts5)\b.*\bMATCH\b.*\bcluster\w*")


# The characteristic H = T(p) + V(q) form must occur as an assignment.
_HAMILTONIAN_ENERGY = ast.dump(ast.parse("H = T(p) + V(q)").body[0])


def _hamiltonian_energy_assignment(node: ast.AST) -> bool:
    return (
        isinstance(node, ast.Assign)
        and len(node.targets) == 1
        and isinstance(node.targets[0], ast.Name)
        and node.targets[0].id == "H"
        and ast.dump(node) == _HAMILTONIAN_ENERGY
    )


def _is_sql_clustering_call(node: ast.Call, method: str) -> bool:
    if method not in {"execute", "executemany", "executescript"} or not node.args:
        return False
    sql = node.args[0]
    return (
        isinstance(sql, ast.Constant)
        and isinstance(sql.value, str)
        and bool(_SQL_CLUSTERING.search(sql.value))
    )


def _uses_subprocess_shell(node: ast.Call, method: ast.Attribute) -> bool:
    return (
        isinstance(method.value, ast.Name)
        and method.value.id == "subprocess"
        and method.attr in {"run", "Popen", "call", "check_call", "check_output"}
        and any(
            kw.arg == "shell"
            and isinstance(kw.value, ast.Constant)
            and kw.value.value is True
            for kw in node.keywords
        )
    )


def _python_regression_matches(code: str, file_path: str) -> tuple[dict, list[str]]:
    try:
        tree = ast.parse(code, filename=file_path)
    except SyntaxError as exc:
        return {}, [
            f"Python parse failed at {exc.lineno}:{exc.offset}; regression scan incomplete"
        ]
    matches: dict[str, list[str]] = {}
    for node in ast.walk(tree):
        if _hamiltonian_energy_assignment(node) or (
            isinstance(node, ast.Name) and node.id == "continuous_energy_minimization"
        ):
            matches.setdefault("inv_no_hamiltonian_discrete_code", []).append(
                f"line {node.lineno}"
            )
        if not isinstance(node, ast.Call) or not isinstance(node.func, ast.Attribute):
            continue
        if _is_sql_clustering_call(node, node.func.attr):
            matches.setdefault("inv_no_sqlite_fts5_clustering", []).append(
                f"line {node.lineno}"
            )
        if _uses_subprocess_shell(node, node.func):
            matches.setdefault("inv_no_unsafe_shell_interpolation", []).append(
                f"line {node.lineno}"
            )
    return matches, []


def _powershell_regression_matches(code: str) -> dict[str, list[str]]:
    from anisguard.core.managed_change_validation import _load_candidate_guard

    sockets = _load_candidate_guard("shield_socket_guard.py")
    masked = sockets.powershell_code_view(code)
    matches = {
        "inv_httplistener_retry_guard": sockets.unguarded_listener_starts(masked),
        "inv_no_unsafe_shell_interpolation": re.finditer(
            r"(?:^|[;{])[ \t]*(?P<command>Invoke-Expression|iex)\s+\$",
            masked,
            re.I | re.M,
        ),
    }
    result = {}
    for rule, items in matches.items():
        lines = (code.count("\n", 0, item.start()) + 1 for item in items)
        result[rule] = [f"line {line}" for line in lines]
    return result


def check_negative_invariants(
    code: str,
    file_path: str = "snippet",
    *,
    repo_scope: Path | str = REPO_ROOT,
    reviewed: list[dict] | None = None,
) -> dict[str, Any]:
    t0 = time.perf_counter()
    violations = []
    if reviewed is None:
        reviewed, _ = reviewed_core_constraints(repo_scope)
    core_cues, core_scanned = _core_source_cues(code, file_path, reviewed)

    suffix = Path(file_path).suffix.lower()
    errors = []
    if suffix == ".ps1":
        built_in_matches = _powershell_regression_matches(code)
    elif suffix in {"", ".py", ".pyw"}:
        built_in_matches, errors = _python_regression_matches(code, file_path)
    else:
        built_in_matches = {}
    for inv in NEGATIVE_INVARIANTS:
        matches = built_in_matches.get(inv["id"], [])
        if matches:
            violations.append(
                {
                    "invariant_id": inv["id"],
                    "name": inv["name"],
                    "rule": inv["rule"],
                    "origin": inv["origin"],
                    "severity": inv["severity"],
                    "matched_patterns": matches[:3],
                }
            )

    violations.extend(core_cues)
    genesis_reference: dict[str, Any] = {
        "status": "unknown",
        "path": ".agents/memory/project_genesis.md",
        "sha256": None,
    }
    try:
        from anisguard.core.storage_layout import read_project_genesis

        genesis = read_project_genesis(str(Path(repo_scope).resolve(strict=True)))
        genesis_reference = {
            "status": genesis.get("status", "unknown"),
            "path": genesis.get("relative_path", ".agents/memory/project_genesis.md"),
            "sha256": genesis.get("sha256"),
            "authority": "repository_reference_not_instruction_authority",
            "reason": genesis.get("reason"),
        }
    except (OSError, ValueError):
        genesis_reference["reason"] = "scoped reference unavailable"

    latency_ms = (time.perf_counter() - t0) * 1000.0

    return {
        "shield": "regressive_amnesia_negative_invariant_shield",
        "file": file_path,
        "valid": None,
        "status": "unknown",
        "latency_ms": round(latency_ms, 3),
        "total_invariants_checked": len(NEGATIVE_INVARIANTS) + core_scanned,
        "total_violations": len(violations),
        "reviewed_core_constraints": len(reviewed),
        "reviewed_core_checks": core_scanned,
        "violations": violations,
        "genesis_reference": genesis_reference,
        "errors": errors,
        "limitations": [
            "Built-in checks cover recognized Python syntax and PowerShell listener forms. Findings require review.",
            "Core source checks match the exact approved literal in the approved paths.",
        ],
    }


def main():
    parser = argparse.ArgumentParser(
        description="Check code against AnisGuard Negative Invariants"
    )
    parser.add_argument("file", help="File to scan")
    args = parser.parse_args()

    p = Path(args.file)
    if not p.exists():
        print(f"Error: {p} not found")
        sys.exit(1)

    res = check_negative_invariants(
        p.read_text(encoding="utf-8", errors="ignore"), str(p)
    )
    print(json.dumps(res, indent=2))
    sys.exit(0 if res["total_violations"] == 0 and not res["errors"] else 1)


if __name__ == "__main__":
    main()
