#!/usr/bin/env python3
"""Check literal Python binds and recognizable PowerShell HTTP listener calls."""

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
_BROAD_HOSTS = {"", "0.0.0.0", "::", "+", "*"}
_PYTHON_HTTP_SERVERS = {"HTTPServer", "ThreadingHTTPServer", "TCPServer"}
_PS_NON_CODE = re.compile(
    r"""@["']\r?\n.*?^["']@[^\r\n]*|<\#.*?\#>|\#[^\r\n]*|"(?:`.|[^"`])*"|'(?:''|[^'])*' """,
    re.MULTILINE | re.DOTALL | re.VERBOSE,
)
_PS_HTTP_LISTENER = re.compile(
    r"\$(\w+)\s*=\s*(?:\[(?:System\.Net\.)?HttpListener\]::new\s*\(\s*\)|"
    r"New-Object\s+(?:System\.Net\.)?HttpListener\b)",
    re.I,
)
_PS_LISTENER_METHOD = re.compile(r"\$(\w+)\s*\.\s*(Start|Stop|Close)\s*\(\s*\)", re.I)
_PS_PREFIX_ADD = re.compile(r"\$(\w+)\s*\.\s*Prefixes\s*\.\s*Add\s*\(", re.I)
_PS_BROAD_PREFIX = re.compile(r"""\s*["']https?://(?:\+|0\.0\.0\.0|\*|\[::\]):""", re.I)
_PS_RETRY = re.compile(
    r"\bfor\s*\(\s*\$(\w+)\s*=\s*(\d{1,3})\s*;\s*\$\1\s+-le\s+(\d{1,3})\s*;"
    r"\s*\$\1\+\+\s*\)\s*\{",
    re.I,
)
_PS_TRY = re.compile(r"\btry\s*\{", re.I)
_PS_CATCH = re.compile(r"\s*catch\s*\{", re.I)
_PS_RETRY_DELAY = re.compile(
    r"\[(?:System\.)?Threading\.Thread\]::Sleep\s*\(\s*[1-9]\d{0,4}\s*\)"
    r"|\bStart-Sleep\s+-(?:Milliseconds|Seconds)\s+[1-9]\d{0,4}\b",
    re.I,
)


def _call_name(node: ast.AST) -> str:
    if isinstance(node, ast.Attribute):
        return node.attr
    if isinstance(node, ast.Name):
        return node.id
    return ""


def _python_bindings(tree: ast.Module) -> list[dict]:
    constructors = _PYTHON_HTTP_SERVERS | {
        node.name
        for node in tree.body
        if isinstance(node, ast.ClassDef)
        and any(_call_name(base) in _PYTHON_HTTP_SERVERS for base in node.bases)
    }
    violations = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call) or not node.args:
            continue
        name = _call_name(node.func)
        if name not in constructors and not (
            isinstance(node.func, ast.Attribute) and name == "bind"
        ):
            continue
        address = node.args[0]
        if not isinstance(address, ast.Tuple) or not address.elts:
            continue
        host = address.elts[0]
        if (
            isinstance(host, ast.Constant)
            and isinstance(host.value, str)
            and host.value in _BROAD_HOSTS
        ):
            violations.append(
                {
                    "id": "py_broad_interface_bind",
                    "name": "Socket bound to all interfaces",
                    "severity": "critical",
                    "line": node.lineno,
                    "description": "A literal wildcard bind exposes the service beyond loopback.",
                    "recommendation": "Bind explicitly to a loopback address.",
                }
            )
    return violations


def _audit_result(filename, started, violations, limitations) -> dict[str, Any]:
    return {
        "valid": None,
        "status": "unknown",
        "filename": filename,
        "violations": violations,
        "total_violations": len(violations),
        "critical_violations": sum(row["severity"] == "critical" for row in violations),
        "latency_ms": round((time.perf_counter() - started) * 1000.0, 3),
        "limitations": limitations,
    }


def audit_python_sockets(
    code_str: str, filename: str = "<py_socket>"
) -> dict[str, Any]:
    started = time.perf_counter()
    try:
        tree = ast.parse(code_str, filename=filename)
    except SyntaxError as exc:
        return {
            **_audit_result(
                filename,
                started,
                [],
                ["unparseable candidate is not treated as protected"],
            ),
            "errors": [
                f"Python parse failed at {exc.lineno}:{exc.offset}; socket coverage is incomplete"
            ],
        }
    return _audit_result(
        filename,
        started,
        _python_bindings(tree),
        [
            "Literal binding checks do not establish every socket lifecycle or runtime interface."
        ],
    )


def powershell_code_view(source: str) -> str:
    """Blank trivia without moving the executable text or its line locators."""
    return _PS_NON_CODE.sub(lambda match: re.sub(r"[^\r\n]", " ", match[0]), source)


def _ps_braces(code: str) -> dict[int, int]:
    stack, pairs = [], {}
    for match in re.finditer(r"[{}]", code):
        if match[0] == "{":
            stack.append(match.start())
        elif stack:
            pairs[stack.pop()] = match.start()
    return pairs


def _http_listener_names(code: str) -> set[str]:
    return {match[1].lower() for match in _PS_HTTP_LISTENER.finditer(code)}


def _http_listener_calls(code: str, names: set[str]) -> list[re.Match]:
    return [
        call for call in _PS_LISTENER_METHOD.finditer(code) if call[1].lower() in names
    ]


def _bounded_retry_blocks(code: str) -> list[tuple[int, int]]:
    braces = _ps_braces(code)
    tries = []
    for loop in _PS_RETRY.finditer(code):
        loop_end = braces.get(loop.end() - 1)
        if loop_end is None or not 0 < int(loop[3]) - int(loop[2]) < 10:
            continue
        for guarded in _PS_TRY.finditer(code, loop.end(), loop_end):
            close = braces.get(guarded.end() - 1)
            if close is None:
                continue
            catch = _PS_CATCH.match(code, close + 1, loop_end)
            catch_end = braces.get(catch.end() - 1) if catch else None
            if (
                catch_end is not None
                and catch_end < loop_end
                and _PS_RETRY_DELAY.search(code, catch.end(), catch_end)
            ):
                tries.append((guarded.end(), close))
    return tries


def unguarded_listener_starts(code: str) -> list[re.Match]:
    """Check Start() against bounded retry blocks in a masked code view."""
    names = _http_listener_names(code)
    if not names:
        return []
    retries = _bounded_retry_blocks(code)
    return [
        call
        for call in _http_listener_calls(code, names)
        if call[2].lower() == "start"
        and not any(begin <= call.start() < end for begin, end in retries)
    ]


def _powershell_listener_findings(
    source: str, code: str, names: set[str]
) -> list[dict]:
    uses = {}
    closed = set()
    for call in _http_listener_calls(code, names):
        receiver, method = call[1].lower(), call[2].lower()
        if method == "close":
            closed.add(receiver)
        else:
            uses.setdefault(receiver, call.start())
    return [
        {
            "id": "ps_httplistener_stop",
            "name": "HttpListener lifecycle lacks Close",
            "severity": "high",
            "line": source.count("\n", 0, offset) + 1,
            "description": "No Close() call on the declared HTTP listener was found.",
        }
        for receiver, offset in uses.items()
        if receiver not in closed
    ]


def audit_powershell_sockets(
    code_str: str, filename: str = "<ps_socket>"
) -> dict[str, Any]:
    started = time.perf_counter()
    code = powershell_code_view(code_str)
    names = _http_listener_names(code)
    violations = _powershell_listener_findings(code_str, code, names)
    for prefix in _PS_PREFIX_ADD.finditer(code):
        if prefix[1].lower() in names and _PS_BROAD_PREFIX.match(
            code_str, prefix.end()
        ):
            violations.append(
                {
                    "id": "ps_broad_listening_binding",
                    "name": "Broad Interface Listening",
                    "severity": "critical",
                    "line": code_str.count("\n", 0, prefix.start()) + 1,
                    "description": "The declared HTTP listener uses a literal wildcard prefix.",
                }
            )
    return _audit_result(
        filename,
        started,
        violations,
        [
            "PowerShell text scan only checks directly declared listeners and does not prove cleanup on every path."
        ],
    )


def audit_socket_lifecycle(*, repo_scope: Path | str = REPO_ROOT) -> dict[str, Any]:
    started = time.perf_counter()
    root = Path(repo_scope)
    results = {}
    for language, filename, scan in (
        ("python", "server.py", audit_python_sockets),
        ("powershell", "server.ps1", audit_powershell_sockets),
    ):
        source = root / filename
        if source.exists():
            result = scan(source.read_text(encoding="utf-8"), str(source))
        else:
            result = _audit_result(str(source), started, [], [f"{filename} is missing"])
        results[f"{language}_audit"] = result
    violations = [item for scan in results.values() for item in scan["violations"]]
    report = _audit_result(
        str(root),
        started,
        violations,
        [
            "This source inventory covers recognizable listener syntax and does not prove runtime lifecycle behavior."
        ],
    )
    return {**report, **results}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--file", help="File to inspect")
    args = parser.parse_args()
    if args.file:
        path = Path(args.file)
        source = path.read_text(encoding="utf-8")
        scan = (
            audit_python_sockets
            if path.suffix.lower() == ".py"
            else audit_powershell_sockets
        )
        result = scan(source, str(path))
    else:
        result = audit_socket_lifecycle()
    print(json.dumps(result, indent=2))
    return 0 if result.get("valid", False) else 1


if __name__ == "__main__":
    sys.exit(main())
