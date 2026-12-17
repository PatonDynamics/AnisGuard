#!/usr/bin/env python3
"""Repository-scoped Antigravity hook decisions.

The handler reads only the JSON payload supplied on stdin. It never opens the
transcript path, logs prompt content, calls a network service, or mutates the
workspace. PreToolUse is a policy decision; PostInvocation can enforce an
explicit owner-selected loop cap.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

MAX_INPUT_BYTES = 256 * 1024
FILE_MUTATION_TOOLS = {
    "write_to_file": ("TargetFile",),
    "replace_file_content": ("TargetFile",),
    "multi_replace_file_content": ("TargetFile",),
}
OWNER_REVIEW_TOOLS = {
    *FILE_MUTATION_TOOLS,
    "run_command",
    "manage_task",
    "schedule",
    "invoke_subagent",
    "define_subagent",
    "send_message",
}

# Only unambiguous, workstation-scale destructive forms are denied outright.
# Everything else in OWNER_REVIEW_TOOLS is handed to the owner with force_ask.
BROAD_DESTRUCTIVE_PATTERNS = (
    re.compile(
        r"(^|[;&|]\s*)rm\s+(?:-[A-Za-z]*r[A-Za-z]*f|-[A-Za-z]*f[A-Za-z]*r)\s+(?:--\s+)?(?:/|~|\$HOME)(?:\s|$)"
    ),
    re.compile(
        r"\bRemove-Item\b[^\r\n]*(?:-Recurse\b[^\r\n]*-Force|-Force\b[^\r\n]*-Recurse)[^\r\n]*(?:[A-Za-z]:\\|\$HOME\b|~(?:\s|$))",
        re.IGNORECASE,
    ),
)


def _canonical(path: str, base: Path | None = None) -> Path:
    candidate = Path(path).expanduser()
    if not candidate.is_absolute() and base is not None:
        candidate = base / candidate
    return candidate.resolve(strict=False)


def _within(path: Path, root: Path) -> bool:
    try:
        path.relative_to(root)
        return True
    except ValueError:
        return False


def _arg(args: object, name: str) -> object | None:
    return args.get(name) if isinstance(args, dict) else None


def pre_tool_use(payload: object, repo: str) -> dict:
    """Return one documented PreToolUse decision without performing the tool."""
    if not isinstance(payload, dict):
        return {
            "decision": "force_ask",
            "reason": (
                "AnisGuard could not validate the hook payload; "
                "owner review is required."
            ),
        }
    tool_call = payload.get("toolCall")
    if not isinstance(tool_call, dict):
        return {
            "decision": "force_ask",
            "reason": (
                "AnisGuard could not validate the proposed tool call; "
                "owner review is required."
            ),
        }
    name = tool_call.get("name")
    args = tool_call.get("args")
    if not isinstance(name, str) or name not in OWNER_REVIEW_TOOLS:
        return {"decision": "allow"}

    root = _canonical(repo)
    if name in FILE_MUTATION_TOOLS:
        return _review_file_mutation(name, args, root)

    if name == "run_command":
        return _review_command(args, root)

    return {
        "decision": "force_ask",
        "reason": (
            "Persistent or delegated agent actions require explicit owner review."
        ),
    }


def _review_file_mutation(name, args, root):
    for field in FILE_MUTATION_TOOLS[name]:
        target = _arg(args, field)
        if isinstance(target, str) and target.strip():
            try:
                if not _within(_canonical(target, root), root):
                    return {
                        "decision": "deny",
                        "reason": (
                            "AnisGuard blocked a write outside this "
                            "repository boundary."
                        ),
                    }
            except (OSError, RuntimeError, ValueError):
                return {
                    "decision": "force_ask",
                    "reason": (
                        "AnisGuard could not resolve the write target; "
                        "owner review is required."
                    ),
                }
    return {
        "decision": "force_ask",
        "reason": (
            "Repository writes require explicit owner review, even when "
            "a permission was cached."
        ),
    }


def _review_command(args, root):
    cwd = _arg(args, "Cwd")
    if isinstance(cwd, str) and cwd.strip():
        try:
            if not _within(_canonical(cwd, root), root):
                return {
                    "decision": "deny",
                    "reason": (
                        "AnisGuard blocked a command whose working "
                        "directory is outside this repository."
                    ),
                }
        except (OSError, RuntimeError, ValueError):
            return {
                "decision": "force_ask",
                "reason": (
                    "AnisGuard could not resolve the command directory; "
                    "owner review is required."
                ),
            }
    command_line = _arg(args, "CommandLine")
    if isinstance(command_line, str) and any(
        pattern.search(command_line) for pattern in BROAD_DESTRUCTIVE_PATTERNS
    ):
        return {
            "decision": "deny",
            "reason": ("AnisGuard blocked an unambiguously broad destructive command."),
        }
    return {
        "decision": "force_ask",
        "reason": (
            "Commands require explicit owner review, even when a permission was cached."
        ),
    }


def post_invocation(payload: object, max_invocations: int) -> dict:
    """Terminate only when the explicit positive invocation cap is reached."""
    if max_invocations <= 0 or not isinstance(payload, dict):
        return {}
    invocation_num = payload.get("invocationNum")
    if isinstance(invocation_num, bool) or not isinstance(invocation_num, int):
        return {}
    if invocation_num + 1 >= max_invocations:
        return {"injectSteps": [], "terminationBehavior": "terminate"}
    return {}


def _read_payload() -> object:
    raw = sys.stdin.buffer.read(MAX_INPUT_BYTES + 1)
    if len(raw) > MAX_INPUT_BYTES:
        raise ValueError("hook payload exceeds the bounded input limit")
    return json.loads(raw.decode("utf-8"))


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "-Event", choices=("PreToolUse", "PostInvocation"), required=True
    )
    parser.add_argument("-Repo", required=True)
    parser.add_argument("-MaxInvocations", type=int, default=0)
    args = parser.parse_args()

    try:
        payload = _read_payload()
    except (UnicodeDecodeError, json.JSONDecodeError, ValueError):
        result = (
            {
                "decision": "force_ask",
                "reason": (
                    "AnisGuard could not validate the hook payload; "
                    "owner review is required."
                ),
            }
            if args.Event == "PreToolUse"
            else {}
        )
    else:
        result = (
            pre_tool_use(payload, args.Repo)
            if args.Event == "PreToolUse"
            else post_invocation(payload, args.MaxInvocations)
        )
    sys.stdout.write(json.dumps(result, separators=(",", ":")) + "\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
