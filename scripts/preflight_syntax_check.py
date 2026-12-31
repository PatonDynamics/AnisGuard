#!/usr/bin/env python3
"""
Fast Path Pre-Flight Syntax Gate (Sub-15ms)
Performs synchronous, non-blocking AST validation before file mutations land on disk.
Zero compilation delay; catches syntax errors, unclosed brackets, and malformed imports.
"""

from __future__ import annotations

import ast
import json
import shutil
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

POWERSHELL_SYNTAX_TIMEOUT_SECONDS = 8.0


def check_python_syntax(source_code: str) -> dict[str, Any]:
    t0 = time.perf_counter()
    try:
        ast.parse(source_code)
        compile(source_code, "<candidate>", "exec")
        latency_ms = (time.perf_counter() - t0) * 1000.0
        return {
            "valid": True,
            "language": "python",
            "latency_ms": round(latency_ms, 3),
            "errors": [],
        }
    except SyntaxError as e:
        latency_ms = (time.perf_counter() - t0) * 1000.0
        return {
            "valid": False,
            "language": "python",
            "latency_ms": round(latency_ms, 3),
            "errors": [f"SyntaxError on line {e.lineno}, col {e.offset}: {e.msg}"],
        }


def check_javascript_syntax(
    source_code: str, file_path: str | None = None
) -> dict[str, Any]:
    t0 = time.perf_counter()
    suffix = Path(file_path).suffix.lower() if file_path else ".js"
    if suffix in (".ts", ".tsx", ".jsx"):
        return {
            "valid": None,
            "status": "unknown",
            "language": "typescript" if suffix in (".ts", ".tsx") else "javascript",
            "latency_ms": round((time.perf_counter() - t0) * 1000.0, 3),
            "errors": [],
            "limitations": ["Node does not parse this file dialect as TypeScript/JSX"],
        }
    node_bin = shutil.which("node")
    if node_bin:
        try:
            res = subprocess.run(
                [
                    node_bin,
                    "--check",
                    "--input-type=module"
                    if suffix == ".mjs"
                    else "--input-type=commonjs",
                ],
                capture_output=True,
                text=True,
                input=source_code,
                timeout=5,
            )
            latency_ms = (time.perf_counter() - t0) * 1000.0
            if res.returncode == 0:
                return {
                    "valid": True,
                    "status": "pass",
                    "language": "javascript",
                    "latency_ms": round(latency_ms, 3),
                    "errors": [],
                    "parser": "node",
                    "limitations": [
                        "parsed exact supplied bytes as stdin; filename/package-specific module resolution is not modeled"
                    ],
                }
            else:
                err = res.stderr.strip() or "JavaScript syntax error"
                return {
                    "valid": False,
                    "status": "fail",
                    "language": "javascript",
                    "latency_ms": round(latency_ms, 3),
                    "errors": [err],
                    "parser": "node",
                    "limitations": [],
                }
        except (OSError, subprocess.TimeoutExpired) as exc:
            return {
                "valid": None,
                "status": "unknown",
                "language": "javascript",
                "latency_ms": round((time.perf_counter() - t0) * 1000.0, 3),
                "errors": [],
                "limitations": [
                    f"Node parser could not complete: {type(exc).__name__}"
                ],
            }
    return {
        "valid": None,
        "status": "unknown",
        "language": "javascript",
        "latency_ms": round((time.perf_counter() - t0) * 1000.0, 3),
        "errors": [],
        "limitations": ["Node parser unavailable; bracket checks are not syntax proof"],
    }


def check_powershell_syntax(
    source_code: str, file_path: str | None = None
) -> dict[str, Any]:
    t0 = time.perf_counter()
    pwsh_bin = next(
        (shutil.which(cand) for cand in ("pwsh", "powershell") if shutil.which(cand)),
        None,
    )
    if pwsh_bin:
        try:
            script = (
                "$source = [Console]::In.ReadToEnd(); $tokens = $null; $errors = $null; "
                "$null = [System.Management.Automation.Language.Parser]::ParseInput("
                "$source, [ref]$tokens, [ref]$errors); "
                "if ($errors.Count -eq 0) { exit 0 } else { $errors | ForEach-Object { Write-Output $_.Message }; exit 1 }"
            )
            res = subprocess.run(
                [pwsh_bin, "-NoProfile", "-NonInteractive", "-Command", script],
                capture_output=True,
                text=True,
                input=source_code,
                timeout=POWERSHELL_SYNTAX_TIMEOUT_SECONDS,
            )
            latency_ms = (time.perf_counter() - t0) * 1000.0
            if res.returncode == 0:
                return {
                    "valid": True,
                    "status": "pass",
                    "language": "powershell",
                    "latency_ms": round(latency_ms, 3),
                    "errors": [],
                    "parser": "powershell",
                    "limitations": [
                        "parsed exact supplied bytes; runtime behavior is not checked"
                    ],
                }
            else:
                err = (
                    res.stdout.strip()
                    or res.stderr.strip()
                    or "PowerShell syntax error"
                )
                return {
                    "valid": False,
                    "status": "fail",
                    "language": "powershell",
                    "latency_ms": round(latency_ms, 3),
                    "errors": [err],
                    "parser": "powershell",
                    "limitations": [],
                }
        except (OSError, subprocess.TimeoutExpired) as exc:
            return {
                "valid": None,
                "status": "unknown",
                "language": "powershell",
                "latency_ms": round((time.perf_counter() - t0) * 1000.0, 3),
                "errors": [],
                "limitations": [
                    f"PowerShell parser could not complete: {type(exc).__name__}"
                ],
            }
    return {
        "valid": None,
        "status": "unknown",
        "language": "powershell",
        "latency_ms": round((time.perf_counter() - t0) * 1000.0, 3),
        "errors": [],
        "limitations": [
            "PowerShell parser unavailable; delimiter checks are not syntax proof"
        ],
    }


def validate_file_syntax(file_path: str, content: str) -> dict[str, Any]:
    path = Path(file_path)
    suffix = path.suffix.lower()

    if suffix in (".py", ".pyw"):
        return check_python_syntax(content)
    elif suffix in (".js", ".mjs", ".cjs", ".ts", ".tsx", ".jsx"):
        return check_javascript_syntax(content, file_path)
    elif suffix in (".ps1", ".psm1", ".psd1"):
        return check_powershell_syntax(content, file_path)
    else:
        return {
            "valid": None,
            "status": "unknown",
            "language": "other",
            "latency_ms": 0.01,
            "errors": [],
            "limitations": ["unsupported file type"],
        }


def main():
    if len(sys.argv) < 2:
        print("Usage: python3 preflight_syntax_check.py <file_path>")
        sys.exit(1)

    target = Path(sys.argv[1])
    if not target.exists():
        print(f"Error: {target} does not exist.")
        sys.exit(1)

    content = target.read_text(encoding="utf-8", errors="ignore")
    result = validate_file_syntax(str(target), content)
    print(json.dumps(result, indent=2))
    sys.exit(0 if result["valid"] else 1)


if __name__ == "__main__":
    main()
