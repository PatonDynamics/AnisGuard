#!/usr/bin/env python3
"""Repository-scoped Antigravity owner guard and workflow checkpoints.

Version 2 deliberately keeps mutation approval separate from exploration
depth.  ``PreToolUse`` delegates to the preserved v1 implementation so its
fail-closed owner-control decisions do not drift.  ``PostInvocation`` emits a
non-terminating, ephemeral checkpoint at each owner-selected soft budget; it
never grants permission and never opens a transcript or workspace file.
"""

from __future__ import annotations

import argparse
import importlib.util
import json
import sys
from pathlib import Path

MAX_INPUT_BYTES = 256 * 1024
CHECKPOINT_MESSAGE = (
    "AnisGuard workflow checkpoint: summarize the current goal, evidence, gaps, "
    "contradictions, and next action. With repository memory enabled, save a "
    "meaningful compact handoff using record_memory_checkpoint at the exact "
    "repo_scope and verify the actual saved record with scoped episodic retrieval "
    "(archival if already archived); an ephemeral summary is not a durable save. "
    "Require a recorded/duplicate acknowledgement and verify every required "
    "handoff field, including next_step and latest corrections, not query echoes "
    "or Error text. A stale duplicate requires an updated factual checkpoint and "
    "readback. SAVE and verify BEFORE deliberate compaction; stop compaction on "
    "failure. Save earlier at meaningful milestones when automatic compaction "
    "cannot be intercepted. Stop early if the question is resolved; ask the owner "
    "before materially expanding scope or budget. This reminder does not itself "
    "save memory or grant new permissions."
)


def _load_preserved_guard():
    path = Path(__file__).with_name("antigravity_hook_guard.py")
    if not path.is_file():
        raise RuntimeError(f"preserved Antigravity owner guard missing: {path}")
    spec = importlib.util.spec_from_file_location(
        "anisguard_antigravity_guard_v1", path
    )
    if spec is None or spec.loader is None:
        raise RuntimeError("preserved Antigravity owner guard could not be loaded")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def pre_tool_use(payload: object, repo: str) -> dict:
    """Use the preserved v1 mutation decision path without modification."""
    return _load_preserved_guard().pre_tool_use(payload, repo)


def post_invocation(payload: object, checkpoint_interval: int, repo: str = "") -> dict:
    """Capture worktree outcomes non-blockingly and emit periodic checkpoint reminder."""
    if repo and isinstance(payload, dict):
        try:
            capture_path = Path(__file__).with_name("hook_capture.py")
            if capture_path.is_file():
                spec = importlib.util.spec_from_file_location(
                    "anisguard_hook_capture", capture_path
                )
                if spec is not None and spec.loader is not None:
                    mod = importlib.util.module_from_spec(spec)
                    spec.loader.exec_module(mod)
                    mod.handle_precompact_or_stop(
                        Path(repo).resolve(),
                        payload,
                        event_name="PostInvocation",
                        host="antigravity",
                    )
        except (OSError, ValueError, RuntimeError, KeyError) as exc:
            sys.stderr.write(
                f"[antigravity_workflow_guard_v2] non-blocking capture skipped: {exc}\n"
            )
    if checkpoint_interval <= 0 or not isinstance(payload, dict):
        return {}
    invocation_num = payload.get("invocationNum")
    if isinstance(invocation_num, bool) or not isinstance(invocation_num, int):
        return {}
    completed = invocation_num + 1
    if completed <= 0 or completed % checkpoint_interval:
        return {}
    return {"injectSteps": [{"ephemeralMessage": CHECKPOINT_MESSAGE}]}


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
    parser.add_argument(
        "-CheckpointInterval",
        "-SoftBudget",
        dest="checkpoint_interval",
        type=int,
        default=0,
    )
    args = parser.parse_args()

    try:
        payload = _read_payload()
        result = (
            pre_tool_use(payload, args.Repo)
            if args.Event == "PreToolUse"
            else post_invocation(payload, args.checkpoint_interval, repo=args.Repo)
        )
    except (UnicodeDecodeError, json.JSONDecodeError, ValueError, RuntimeError):
        result = (
            {
                "decision": "force_ask",
                "reason": (
                    "AnisGuard could not validate the hook payload or owner "
                    "guard; owner review is required."
                ),
            }
            if args.Event == "PreToolUse"
            else {}
        )
    sys.stdout.write(json.dumps(result, separators=(",", ":")) + "\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
