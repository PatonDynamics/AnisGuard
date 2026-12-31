#!/usr/bin/env python3
"""Automated MCP JSON Schema ReDoS-safety gate for AnisGuard.

Validates every exported MCP tool inputSchema from native gem-core (and
optionally mcp_server.py) to ensure all regex `pattern` fields are:
  - strictly anchored (^...$)
  - linear-time safe (no nested quantifiers, no backreferences, no lookarounds)
  - valid regular expressions
Matching Peer Workstation's ReDoS-safe tool-validation.ts contract before release.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parent.parent

_BACKREFERENCE_RE = re.compile(r"(?<!\\)\\[1-9]")
_LOOKAROUND_RE = re.compile(r"\(\?(?:=|!|<=|<!)")
_QUANTIFIER_CHARS = {"*", "+", "?"}


def _close_group(pattern: str, index: int, stack: list[bool]) -> bool:
    inner_has_quant = stack.pop() if stack else False
    nxt = pattern[index + 1] if index + 1 < len(pattern) else ""
    group_quantified = nxt in _QUANTIFIER_CHARS or nxt == "{"
    if inner_has_quant and group_quantified:
        return True
    if stack and (inner_has_quant or group_quantified):
        stack[-1] = True
    return False


def _has_nested_quantifier(pattern: str) -> bool:
    """Detect groups containing a quantifier that are themselves quantified."""
    in_char_class = False
    escaped = False
    stack: list[bool] = []  # whether current group contains any quantifier
    for i, ch in enumerate(pattern):
        if escaped:
            escaped = False
        elif ch == "\\":
            escaped = True
        elif in_char_class:
            in_char_class = ch != "]"
        elif ch == "[":
            in_char_class = True
        elif ch == "(":
            stack.append(False)
        elif ch == ")" and _close_group(pattern, i, stack):
            return True
        elif ch in _QUANTIFIER_CHARS or ch == "{":
            if stack:
                stack[-1] = True
    return False


def validate_pattern(pattern: str) -> list[str]:
    issues: list[str] = []
    if not isinstance(pattern, str) or not pattern:
        return ["pattern must be a non-empty string"]
    if not (pattern.startswith("^") and pattern.endswith("$")):
        issues.append("pattern must be strictly anchored (^...$)")
    if _BACKREFERENCE_RE.search(pattern):
        issues.append("pattern contains a backreference")
    if _LOOKAROUND_RE.search(pattern):
        issues.append("pattern contains a lookaround assertion")
    if _has_nested_quantifier(pattern):
        issues.append("pattern contains a nested quantifier (ReDoS risk)")
    try:
        re.compile(pattern)
    except re.error as exc:
        issues.append(f"invalid regex syntax: {exc}")
    return issues


def walk_schema_patterns(
    node: Any, path: str, findings: list[dict[str, Any]], checked: list[str]
) -> None:
    if isinstance(node, dict):
        if "pattern" in node:
            pat = node["pattern"]
            checked.append(f"{path}.pattern")
            issues = validate_pattern(pat)
            if issues:
                findings.append(
                    {"path": f"{path}.pattern", "pattern": pat, "issues": issues}
                )
        for key, value in node.items():
            walk_schema_patterns(value, f"{path}.{key}", findings, checked)
    elif isinstance(node, list):
        for idx, item in enumerate(node):
            walk_schema_patterns(item, f"{path}[{idx}]", findings, checked)


def fetch_native_tools(
    binary: Path, repo: Path, profile: str = "full"
) -> list[dict[str, Any]]:
    env = {
        "HOME": str(Path.home()),
        "PATH": os.environ.get("PATH", os.defpath),
        "ANISGUARD_REPO_ROOT": str(repo),
        "ANISGUARD_HELA_MODE": "read_only",
    }
    if profile and profile != "full":
        env["ANISGUARD_MCP_PROFILE"] = profile
    requests = (
        json.dumps(
            {
                "jsonrpc": "2.0",
                "id": 1,
                "method": "initialize",
                "params": {
                    "protocolVersion": "2024-11-05",
                    "capabilities": {},
                    "clientInfo": {"name": "schema-gate", "version": "1"},
                },
            }
        )
        + "\n"
        + json.dumps(
            {"jsonrpc": "2.0", "method": "notifications/initialized", "params": {}}
        )
        + "\n"
        + json.dumps({"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}})
        + "\n"
    )
    proc = subprocess.run(
        [str(binary), "mcp"],
        input=requests,
        text=True,
        capture_output=True,
        cwd=repo,
        env=env,
        timeout=15,
        check=False,
    )
    if proc.returncode != 0:
        raise RuntimeError(
            f"gem-core mcp exited with {proc.returncode}: {proc.stderr.strip()}"
        )
    init_ok = False
    tools_result: list[dict[str, Any]] | None = None
    for line in proc.stdout.splitlines():
        try:
            msg = json.loads(line)
        except json.JSONDecodeError:
            continue
        if msg.get("id") == 1 and isinstance(msg.get("result"), dict):
            init_ok = True
        if msg.get("id") == 2 and isinstance(msg.get("result"), dict):
            tools = msg["result"].get("tools")
            if isinstance(tools, list):
                tools_result = tools
    if not init_ok:
        raise RuntimeError(
            f"gem-core initialize response was missing or malformed: {proc.stdout.strip()}"
        )
    if tools_result is not None:
        return tools_result
    raise RuntimeError("gem-core tools/list response was missing or malformed")


def _validate_tool_list(
    tools: list[dict[str, Any]],
    prefix: str,
    findings: list[dict[str, Any]],
    checked: list[str],
) -> None:
    for tool in tools:
        name = tool.get("name", "<unnamed>")
        label = f"{prefix}{name}" if prefix else name
        schema = tool.get("inputSchema")
        if not isinstance(schema, dict) or schema.get("type") != "object":
            findings.append(
                {
                    "path": f"{label}.inputSchema",
                    "pattern": None,
                    "issues": ["inputSchema must be a JSON Schema object"],
                }
            )
            continue
        walk_schema_patterns(schema, label, findings, checked)


def verify_native_mcp_schemas(binary: Path, repo: Path) -> dict[str, Any]:
    full_tools = fetch_native_tools(binary, repo, profile="full")
    discover_tools = fetch_native_tools(binary, repo, profile="discover")
    findings: list[dict[str, Any]] = []
    checked: list[str] = []
    discover_checked: list[str] = []
    _validate_tool_list(full_tools, "", findings, checked)
    _validate_tool_list(discover_tools, "discover:", findings, discover_checked)
    return {
        "schema_version": 2,
        "binary": str(binary),
        "tools_checked": len(full_tools),
        "patterns_checked": len(checked),
        "discover_tools_checked": len(discover_tools),
        "discover_patterns_checked": len(discover_checked),
        "passed": len(findings) == 0,
        "findings": findings,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--binary", type=Path, default=REPO_ROOT / "gem-core")
    parser.add_argument("--repo", type=Path, default=REPO_ROOT)
    args = parser.parse_args(argv)
    report = verify_native_mcp_schemas(args.binary.resolve(), args.repo.resolve())
    print(json.dumps(report, indent=2))
    return 0 if report["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
