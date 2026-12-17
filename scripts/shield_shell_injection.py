#!/usr/bin/env python3
"""
AnisGuard Shield 4: Shell Injection & Untrusted Boundary Linter
Statically inspects Python and PowerShell code using Python AST analysis and regex parsers.
Detects:
 - subprocess calls with shell=True and string interpolation
 - os.system / os.popen with dynamic string arguments
 - dangerous eval / exec patterns
 - PowerShell Invoke-Expression (iex) and unquoted string execution
Enforces array-based arguments (shell=False) and parameterized execution boundaries.
Executes in <10ms per file.
"""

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

# PowerShell dangerous patterns
POWERSHELL_DANGEROUS_PATTERNS = [
    {
        "id": "ps_invoke_expression",
        "name": "Invoke-Expression (iex) Usage",
        "pattern": re.compile(
            r"\b(?:Invoke-Expression|iex)\b\s+([^\r\n;]+)", re.IGNORECASE
        ),
        "severity": "critical",
        "recommendation": "Avoid Invoke-Expression. Use direct cmdlet invocation or & with script blocks.",
    },
    {
        "id": "ps_unquoted_start_process",
        "name": "Unquoted Start-Process String Concatenation",
        "pattern": re.compile(
            r"Start-Process\s+.*-ArgumentList\s+([\"'][^\"']*\$[^\"']*[\"'])",
            re.IGNORECASE,
        ),
        "severity": "high",
        "recommendation": "Use array-based ArgumentList: @('arg1', $var) rather than string interpolation.",
    },
]


class PythonShellVisitor(ast.NodeVisitor):
    def __init__(self, filename: str = "<unknown>"):
        self.filename = filename
        self.violations: list[dict[str, Any]] = []
        self.tainted_names: set[str] = set()

    def visit_Assign(self, node: ast.Assign) -> None:
        value_tainted = (
            self._is_interpolated_string(node.value)
            or (
                isinstance(node.value, ast.Name) and node.value.id in self.tainted_names
            )
            or (
                isinstance(node.value, ast.BinOp)
                and any(
                    isinstance(part, ast.Name) and part.id in self.tainted_names
                    for part in ast.walk(node.value)
                )
            )
        )
        for target in node.targets:
            if isinstance(target, ast.Name):
                if value_tainted:
                    self.tainted_names.add(target.id)
                else:
                    self.tainted_names.discard(target.id)
        self.generic_visit(node)

    def visit_Call(self, node: ast.Call) -> None:
        func_name = self._get_func_name(node.func)

        # 1. Check subprocess.run / Popen / call / check_output / check_call
        if func_name in (
            "subprocess.run",
            "subprocess.Popen",
            "subprocess.call",
            "subprocess.check_output",
            "subprocess.check_call",
        ):
            self._audit_subprocess_call(node, func_name)

        # 2. Check os.system / os.popen
        elif func_name in ("os.system", "os.popen"):
            is_interpolated = bool(node.args) and self._argument_interpolates(
                node.args[0]
            )
            self.violations.append(
                {
                    "id": "py_os_system_usage",
                    "name": f"Usage of {func_name}",
                    "severity": "high" if is_interpolated else "medium",
                    "line": getattr(node, "lineno", 1),
                    "func": func_name,
                    "description": f"{func_name} executes commands through the shell directly.",
                    "recommendation": "Replace with subprocess.run(['cmd', 'arg'], check=True, shell=False).",
                }
            )

        # 3. Check eval / exec
        elif func_name in ("eval", "exec"):
            self.violations.append(
                {
                    "id": "py_dynamic_execution",
                    "name": f"Dynamic execution with {func_name}",
                    "severity": "high",
                    "line": getattr(node, "lineno", 1),
                    "func": func_name,
                    "description": f"Dynamic execution using {func_name} bypasses static guarantees.",
                    "recommendation": "Refactor to use structured data parsing (e.g. ast.literal_eval or json.loads).",
                }
            )

        self.generic_visit(node)

    def _argument_interpolates(self, argument: ast.AST) -> bool:
        return self._is_interpolated_string(argument) or (
            isinstance(argument, ast.Name) and argument.id in self.tainted_names
        )

    def _audit_subprocess_call(self, node: ast.Call, name: str) -> None:
        shell_true = any(
            kw.arg == "shell"
            and isinstance(kw.value, ast.Constant)
            and kw.value.value is True
            for kw in node.keywords
        )
        # Check if first argument is a formatted string or string concatenation
        if node.args:
            first_arg = node.args[0]
            is_interpolated = self._argument_interpolates(first_arg)
            if shell_true and is_interpolated:
                self.violations.append(
                    {
                        "id": "py_shell_true_interpolated",
                        "name": "subprocess with shell=True and Interpolated String",
                        "severity": "critical",
                        "line": getattr(node, "lineno", 1),
                        "func": name,
                        "description": "Calling subprocess with shell=True and string interpolation creates shell injection vulnerabilities.",
                        "recommendation": "Pass a list of string arguments and set shell=False.",
                    }
                )
            elif shell_true:
                self.violations.append(
                    {
                        "id": "py_shell_true_usage",
                        "name": "subprocess with shell=True",
                        "severity": "medium",
                        "line": getattr(node, "lineno", 1),
                        "func": name,
                        "description": "shell=True invokes system shell; consider using list of args with shell=False.",
                        "recommendation": "Use shell=False with argument vector.",
                    }
                )

    def _get_func_name(self, node: ast.AST) -> str:
        if isinstance(node, ast.Name):
            return node.id
        elif isinstance(node, ast.Attribute):
            val = self._get_func_name(node.value)
            return f"{val}.{node.attr}" if val else node.attr
        return ""

    def _is_interpolated_string(self, node: ast.AST) -> bool:
        if isinstance(node, ast.JoinedStr):  # f"..."
            return True
        if isinstance(node, ast.BinOp) and isinstance(
            node.op, (ast.Mod, ast.Add)
        ):  # "..." % var or "..." + var
            return True
        if isinstance(node, ast.Call):
            func_name = self._get_func_name(node.func)
            if func_name.endswith(".format"):  # "...".format(...)
                return True
        return False


def audit_python_code(code_str: str, filename: str = "<inline>") -> dict[str, Any]:
    t0 = time.perf_counter()
    try:
        tree = ast.parse(code_str, filename=filename)
        visitor = PythonShellVisitor(filename)
        visitor.visit(tree)
        violations = visitor.violations
    except SyntaxError as e:
        elapsed_ms = (time.perf_counter() - t0) * 1000.0
        return {
            "valid": None,
            "status": "unknown",
            "filename": filename,
            "error": f"SyntaxError: {e}",
            "violations": [],
            "latency_ms": round(elapsed_ms, 3),
            "limitations": ["syntax failure prevented shell analysis"],
        }

    critical_violations = [v for v in violations if v["severity"] == "critical"]
    elapsed_ms = (time.perf_counter() - t0) * 1000.0
    return {
        "valid": None,
        "status": "unknown",
        "filename": filename,
        "violations": violations,
        "total_violations": len(violations),
        "critical_violations": len(critical_violations),
        "latency_ms": round(elapsed_ms, 3),
        "limitations": [
            "bounded syntax-tree scan detects direct calls and simple assignments; alias, interprocedural, and taint guarantees are incomplete"
        ],
    }


def audit_powershell_code(
    code_str: str, filename: str = "<inline_ps1>"
) -> dict[str, Any]:
    t0 = time.perf_counter()
    violations: list[dict[str, Any]] = []

    # Strip comments
    lines = code_str.splitlines()
    for idx, line in enumerate(lines, start=1):
        clean_line = re.sub(r"#.*$", "", line).strip()
        if not clean_line:
            continue

        for rule in POWERSHELL_DANGEROUS_PATTERNS:
            match = rule["pattern"].search(clean_line)
            if match:
                violations.append(
                    {
                        "id": rule["id"],
                        "name": rule["name"],
                        "severity": rule["severity"],
                        "line": idx,
                        "matched_text": match.group(0),
                        "description": rule["recommendation"],
                    }
                )

    critical_violations = [v for v in violations if v["severity"] == "critical"]
    elapsed_ms = (time.perf_counter() - t0) * 1000.0
    return {
        "valid": None,
        "status": "unknown",
        "filename": filename,
        "violations": violations,
        "total_violations": len(violations),
        "critical_violations": len(critical_violations),
        "latency_ms": round(elapsed_ms, 3),
        "limitations": [
            "PowerShell regex inventory is not complete dataflow or taint analysis"
        ],
    }


def audit_file(file_path: Path | str) -> dict[str, Any]:
    path = Path(file_path)
    if not path.is_absolute():
        path = REPO_ROOT / path
    if not path.exists():
        return {"valid": False, "error": f"File not found: {path}", "latency_ms": 0.0}

    content = path.read_text(encoding="utf-8", errors="replace")
    if path.suffix.lower() == ".py":
        return audit_python_code(content, str(path))
    elif path.suffix.lower() in (".ps1", ".psm1"):
        return audit_powershell_code(content, str(path))
    else:
        return {
            "valid": None,
            "status": "unknown",
            "skipped": True,
            "reason": "Unsupported file extension",
            "limitations": ["unsupported language"],
        }


def main() -> int:
    parser = argparse.ArgumentParser(
        description="AnisGuard Shield 4: Shell Injection & Untrusted Boundary Linter"
    )
    parser.add_argument("--file", help="File to inspect (.py or .ps1)")
    parser.add_argument("--code", help="Inline Python code snippet to inspect")
    args = parser.parse_args()

    if args.file:
        res = audit_file(args.file)
    elif args.code:
        res = audit_python_code(args.code)
    else:
        # Default self audit on key scripts
        res = audit_file("server.py")

    print(json.dumps(res, indent=2))
    return 0 if res.get("valid", False) else 1


if __name__ == "__main__":
    sys.exit(main())
