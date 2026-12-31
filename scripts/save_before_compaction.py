#!/usr/bin/env python3
"""Run the save-first coordinator over the calling host's normal MCP connection.

This JSON-lines bridge starts no model or native MCP process. The host supplies
one transient owner event and curated draft, handles approved tool requests, and
optionally handles an explicit compaction RPC. Acknowledgement is not completion.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from anisguard.core import compaction_pipeline  # noqa: E402

MAX_INPUT = 64 * 1024
TOOLS = {"get_memory_status", "record_memory_checkpoint", "read_file_chunk"}


def receive() -> dict[str, Any]:
    raw = sys.stdin.buffer.readline(MAX_INPUT + 1)
    if not raw.endswith(b"\n") or len(raw) > MAX_INPUT:
        raise ValueError("Missing or oversized host response")
    value = json.loads(raw)
    if not isinstance(value, dict):
        raise ValueError("Host response must be an object")
    return value


def emit(value: dict[str, Any]) -> None:
    print(json.dumps(value, separators=(",", ":")), flush=True)


class HostBridge:
    def __init__(self, repo: str):
        self.repo = repo
        self.sequence = 0

    def exchange(self, operation: str, **payload: Any) -> dict[str, Any]:
        self.sequence += 1
        emit({"operation": operation, "id": self.sequence, **payload})
        reply = receive()
        if reply.get("id") != self.sequence or reply.get("error"):
            raise ValueError("Host operation failed or response identity differs")
        result = reply.get("result")
        if not isinstance(result, dict):
            raise ValueError("Host operation did not return an object")
        return result

    def tool(self, name: str, arguments: dict[str, Any]) -> dict[str, Any]:
        if name not in TOOLS or arguments.get("repo_scope") != self.repo:
            raise ValueError("Unsupported or foreign memory operation")
        return self.exchange("mcp_tool", name=name, arguments=arguments)

    def compact(self, binding: dict[str, Any]) -> dict[str, Any]:
        # The parent must use its existing connection to the bound session,
        # acknowledge only an accepted RPC, and observe completion separately.
        return self.exchange("compact", method="thread/compact/start", binding=binding)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", required=True)
    parser.add_argument("--codex-config")
    parser.add_argument("--checkpoint-only", action="store_true")
    args = parser.parse_args()
    repo = str(Path(args.repo).resolve(strict=True))
    try:
        request = receive()
        if set(request) != {"owner_event", "draft"}:
            raise ValueError("A transient owner event and factual draft are required")
        bridge = HostBridge(repo)
        result = compaction_pipeline.run_save_first(
            Path(repo),
            request["owner_event"],
            request["draft"],
            bridge.tool,
            None if args.checkpoint_only else bridge.compact,
            policy_path=Path(args.codex_config) if args.codex_config else None,
        )
        emit({"operation": "result", "result": result})
        return (
            0
            if result.get("status") in {"checkpoint_verified", "compaction_requested"}
            else 1
        )
    except Exception as exc:
        # No source, owner prompt, raw host output or credentials in errors.
        emit({"operation": "error", "error_type": type(exc).__name__})
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
