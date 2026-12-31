"""Build bounded, repository-scoped delegated-agent launch previews.

The generated contract lives in ``agent_launch_contract.json``. This module
validates a caller-supplied launch request and returns a manifest that the
caller may choose to use. It never spawns an agent, reads a chat transcript,
or persists the temporary working frontier.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Mapping


class AgentLaunchError(ValueError):
    """Raised when a launch preview violates the generated contract."""


MANAGED_INSTRUCTIONS_BEGIN = "<!-- ANISGUARD:AGENT-LAUNCH:BEGIN -->"
MANAGED_INSTRUCTIONS_END = "<!-- ANISGUARD:AGENT-LAUNCH:END -->"
_AGENT_ID = re.compile(r"[a-z0-9](?:[a-z0-9_-]{0,62}[a-z0-9])?\Z")
_LIST_FIELDS = (
    "questions",
    "hypotheses",
    "evidence_requirements",
    "evidence_pointers",
    "gaps",
    "contradictions",
    "pending_choices",
    "next_actions",
)


def _contract_path(base_dir: str | None = None) -> str:
    root = base_dir or os.path.dirname(os.path.abspath(__file__))
    return os.path.join(root, "agent_launch_contract.json")


def load_agent_launch_contract(base_dir: str | None = None) -> dict[str, Any]:
    path = _contract_path(base_dir)
    try:
        with open(path, "r", encoding="utf-8") as handle:
            contract = json.load(handle)
    except (OSError, json.JSONDecodeError) as exc:
        raise AgentLaunchError(f"Agent launch contract unavailable: {exc}") from exc
    if not isinstance(contract, dict):
        raise AgentLaunchError("Agent launch contract must contain a JSON object")
    if contract.get("default_fork_turns") != "none":
        raise AgentLaunchError("Agent launch contract must default fork_turns to none")
    if not isinstance(contract.get("recent_turns"), dict):
        raise AgentLaunchError("Agent launch contract is missing recent-turn bounds")
    observation = contract.get("host_capability_observation")
    if not isinstance(observation, dict):
        raise AgentLaunchError(
            "Agent launch contract is missing the host capability observation"
        )
    _validate_fork_mode_observation(contract.get("fork_modes"), observation)
    if not isinstance(contract.get("working_frontier"), dict):
        raise AgentLaunchError("Agent launch contract is missing the frontier schema")
    if not isinstance(contract.get("memory_boundaries"), dict):
        raise AgentLaunchError("Agent launch contract is missing memory boundaries")
    return contract


def _validate_fork_mode_observation(modes: Any, observation: Mapping[str, Any]) -> None:
    if not isinstance(modes, list) or any(not isinstance(mode, dict) for mode in modes):
        raise AgentLaunchError(
            "Agent launch contract is missing fork-mode capabilities"
        )
    if [mode.get("id") for mode in modes] != ["none", "recent", "all"]:
        raise AgentLaunchError(
            "Agent launch contract must define none, recent, and all"
        )
    for mode in modes:
        if type(mode.get("host_supported")) is not bool:
            raise AgentLaunchError(
                "Agent launch contract has invalid host mode support"
            )
        if not mode["host_supported"] and not isinstance(
            mode.get("host_support_reason"), str
        ):
            raise AgentLaunchError("Unsupported host mode is missing its reason")
    supported_modes = [
        mode.get("id") for mode in modes if mode.get("host_supported") is True
    ]
    observed_modes = observation.get("supported_modes")
    if not isinstance(observed_modes, list) or observed_modes != supported_modes:
        raise AgentLaunchError(
            "Agent launch host capability observation is inconsistent"
        )
    if observation.get("state") != "observed_active_callable_tool_schema":
        raise AgentLaunchError(
            "Agent launch host capability is not an observed tool schema"
        )
    if observation.get("host") != "Codex" or observation.get("tool") != "spawn_agent":
        raise AgentLaunchError(
            "Agent launch observation must identify Codex spawn_agent"
        )


def _required_text(value: Any, label: str, maximum: int) -> str:
    if not isinstance(value, str) or not value.strip():
        raise AgentLaunchError(f"{label} must be a non-empty string")
    normalized = value.strip()
    if len(normalized) > maximum:
        raise AgentLaunchError(f"{label} must be at most {maximum} characters")
    return normalized


def _canonical_repository(value: Any) -> str:
    requested = _required_text(value, "repo_scope", 4096)
    if not os.path.isabs(requested):
        raise AgentLaunchError("repo_scope must be an absolute path")
    canonical = os.path.realpath(requested)
    if not os.path.isdir(canonical):
        raise AgentLaunchError("repo_scope must be an existing directory")
    return canonical


def _normalize_agent_id(value: Any) -> str:
    agent_id = _required_text(value, "agent_id", 64).lower()
    if not _AGENT_ID.fullmatch(agent_id):
        raise AgentLaunchError(
            "agent_id must use lowercase letters, digits, underscores, or hyphens"
        )
    return agent_id


def _requested_fork_mode(raw_mode: Any, raw_tool_value: Any) -> str:
    if raw_mode is None and raw_tool_value is None:
        return "none"
    if raw_mode is not None:
        return str(raw_mode).strip().lower()
    tool_value = str(raw_tool_value).strip().lower()
    return tool_value if tool_value in {"none", "all"} else "recent"


def _normalize_symbolic_fork_turns(
    mode: str, raw_tool_value: Any
) -> tuple[str, str, None]:
    if raw_tool_value not in (None, mode):
        raise AgentLaunchError(f"fork_mode {mode} requires fork_turns {mode}")
    return mode, mode, None


def _normalize_recent_turns(
    raw_count: Any, contract: Mapping[str, Any]
) -> tuple[str, str, int]:
    if isinstance(raw_count, bool):
        raise AgentLaunchError("recent_turns must be a positive integer")
    if isinstance(raw_count, int):
        count = raw_count
    elif isinstance(raw_count, str) and re.fullmatch(r"[1-9]\d*", raw_count.strip()):
        count = int(raw_count)
    else:
        raise AgentLaunchError("recent_turns must be a positive integer")
    bounds = contract["recent_turns"]
    minimum = int(bounds["minimum"])
    maximum = int(bounds["maximum"])
    if not minimum <= count <= maximum:
        raise AgentLaunchError(f"recent_turns must be between {minimum} and {maximum}")
    return "recent", str(count), count


def _normalize_fork_turns(
    request: Mapping[str, Any], contract: Mapping[str, Any]
) -> tuple[str, str, int | None]:
    raw_mode = request.get("fork_mode")
    raw_tool_value = request.get("fork_turns")
    mode = _requested_fork_mode(raw_mode, raw_tool_value)
    if mode not in {"none", "recent", "all"}:
        raise AgentLaunchError("fork_mode must be none, recent, or all")
    if mode in {"none", "all"}:
        return _normalize_symbolic_fork_turns(mode, raw_tool_value)
    raw_count = request.get("recent_turns", raw_tool_value)
    return _normalize_recent_turns(raw_count, contract)


def _normalize_list(
    value: Any, field: str, *, maximum_items: int, maximum_characters: int
) -> list[str]:
    if value is None:
        return []
    if not isinstance(value, list):
        raise AgentLaunchError(f"working_frontier.{field} must be a JSON array")
    if len(value) > maximum_items:
        raise AgentLaunchError(
            f"working_frontier.{field} accepts at most {maximum_items} items"
        )
    result: list[str] = []
    for item in value:
        normalized = _required_text(
            item, f"working_frontier.{field} item", maximum_characters
        )
        if normalized not in result:
            result.append(normalized)
    return result


def _normalize_frontier(
    raw_frontier: Any,
    *,
    task: str,
    repo_scope: str,
    agent_id: str,
    contract: Mapping[str, Any],
) -> dict[str, Any]:
    if raw_frontier is None:
        raw: Mapping[str, Any] = {}
    elif isinstance(raw_frontier, Mapping):
        raw = raw_frontier
    else:
        raise AgentLaunchError("working_frontier must be a JSON object")
    definition = contract["working_frontier"]
    allowed = {"goal", *_LIST_FIELDS}
    unknown = sorted(set(raw) - allowed)
    if unknown:
        raise AgentLaunchError(
            "Unknown working_frontier field(s): " + ", ".join(unknown)
        )
    maximum_items = int(definition["maximum_items_per_list"])
    maximum_characters = int(definition["maximum_item_characters"])
    goal = _required_text(raw.get("goal", task), "working_frontier.goal", 4096)
    frontier = {
        "scope": {"repo_scope": repo_scope, "agent_id": agent_id},
        "status": "active",
        "lifecycle": definition["lifecycle"],
        "persistence": definition["persistence"],
        "expires": definition["expires"],
        "durable_memory_tier": False,
        "automatic_promotion": False,
        "goal": goal,
    }
    for field in _LIST_FIELDS:
        frontier[field] = _normalize_list(
            raw.get(field),
            field,
            maximum_items=maximum_items,
            maximum_characters=maximum_characters,
        )
    return frontier


def _workflow_summary(value: Mapping[str, Any] | None) -> dict[str, Any]:
    value = value or {}
    depth = value.get("depth")
    profile = value.get("profile")
    return {
        "depth": depth if type(depth) is int else None,
        "profile": str(profile) if isinstance(profile, str) else "not_supplied",
        "independent_from_fork_context": True,
    }


def _evidence_summary(value: Mapping[str, Any] | None) -> dict[str, Any]:
    value = value or {}
    percent = value.get("percent")
    profile = value.get("profile")
    return {
        "percent": percent if type(percent) is int and 0 <= percent <= 100 else None,
        "profile": str(profile) if isinstance(profile, str) else "not_supplied",
        "independent_from_fork_context": True,
    }


def _context_cost_preview(
    mode: str,
    recent_count: int | None,
    launch_payload_bytes: int,
) -> dict[str, Any]:
    if mode == "none":
        fork_context = {
            "cost_class": "none",
            "requested_turns": 0,
            "estimated_tokens": 0,
            "measurement_state": "no_parent_turns_requested",
        }
    else:
        fork_context = {
            "cost_class": "bounded_recent_unknown"
            if mode == "recent"
            else "all_unknown",
            "requested_turns": recent_count
            if mode == "recent"
            else "all_active_parent_turns",
            "estimated_tokens": None,
            "measurement_state": "host_transcript_unavailable_to_anisguard",
        }
    return {
        "present": True,
        "estimate_scope": "inherited_parent_turns_and_local_launch_payload_separated",
        "fork_context": fork_context,
        "launch_payload": {
            "measured_utf8_bytes": launch_payload_bytes,
            "estimated_tokens": (launch_payload_bytes + 3) // 4,
            "estimate_basis": "local_four_utf8_bytes_per_token_heuristic",
            "provider_billing_claim": False,
        },
        "warning": (
            "AnisGuard cannot read the host transcript or provider token usage; "
            "recent/all inherited-turn cost is therefore structural, not numeric."
        ),
    }


def build_launch_preview(
    request: Mapping[str, Any],
    *,
    contract: Mapping[str, Any] | None = None,
    workflow: Mapping[str, Any] | None = None,
    evidence_allowance: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """Validate one request and return a side-effect-free launch manifest."""
    if not isinstance(request, Mapping):
        raise AgentLaunchError("Agent launch request must be a JSON object")
    resolved_contract = dict(contract or load_agent_launch_contract())
    repo_scope = _canonical_repository(request.get("repo_scope"))
    agent_id = _normalize_agent_id(request.get("agent_id"))
    task = _required_text(request.get("task"), "task", 8192)
    mode, fork_turns, recent_count = _normalize_fork_turns(request, resolved_contract)
    mode_policy = next(
        entry for entry in resolved_contract["fork_modes"] if entry["id"] == mode
    )
    host_mode_supported = mode_policy["host_supported"] is True
    observed_capability = resolved_contract["host_capability_observation"]
    host_capability = {
        "state": "observed_supported"
        if host_mode_supported
        else "observed_unsupported",
        "host": observed_capability["host"],
        "tool": observed_capability["tool"],
        "selected_mode": mode,
        "supported": host_mode_supported,
        "supported_modes": list(observed_capability["supported_modes"]),
        "observation_scope": observed_capability["scope"],
        "observed_on": observed_capability["observed_on"],
        "reason": None if host_mode_supported else mode_policy["host_support_reason"],
    }
    owner_approval_requested = request.get("owner_approved_all_context") is True
    frontier = _normalize_frontier(
        request.get("working_frontier"),
        task=task,
        repo_scope=repo_scope,
        agent_id=agent_id,
        contract=resolved_contract,
    )
    workflow_state = _workflow_summary(workflow)
    evidence_state = _evidence_summary(evidence_allowance)
    seed = {
        "schema_version": int(resolved_contract["schema_version"]),
        "repo_scope": repo_scope,
        "agent_id": agent_id,
        "task": task,
        "fork_mode": mode,
        "requested_fork_turns": fork_turns,
        "host_capability": host_capability,
        "working_frontier": frontier,
        "workflow": workflow_state,
        "evidence_allowance": evidence_state,
    }
    serialized_seed = json.dumps(
        seed, ensure_ascii=False, sort_keys=True, separators=(",", ":")
    ).encode("utf-8")
    manifest_id = "launch-" + hashlib.sha256(serialized_seed).hexdigest()[:24]
    context_preview = _context_cost_preview(mode, recent_count, len(serialized_seed))
    approval_required = mode == "all"
    preview_ack = request.get("context_cost_preview_ack")
    preview_ack_matches = (
        approval_required
        and isinstance(preview_ack, str)
        and preview_ack == manifest_id
    )
    owner_approved = owner_approval_requested and preview_ack_matches
    launch_ready = host_mode_supported and (not approval_required or owner_approved)
    enforcement = dict(resolved_contract["enforcement"])
    enforcement.update(
        {
            "launch_ready": launch_ready,
            "host_mode_supported": host_mode_supported,
            "caller_arguments_available": host_mode_supported,
            "launch_block_reason": None
            if launch_ready
            else "host_mode_unsupported"
            if not host_mode_supported
            else "owner_approval_required",
            "host_spawn_call_performed": False,
            "client_loaded": "not_tested_requires_fresh_client",
            "behavior_accepted": "not_tested",
        }
    )
    manifest = {
        "schema_version": int(resolved_contract["schema_version"]),
        "manifest_id": manifest_id,
        "created_at": datetime.now(timezone.utc).isoformat(),
        "repo_scope": repo_scope,
        "agent_id": agent_id,
        "task": task,
        "fork_mode": mode,
        "requested_fork_turns": fork_turns,
        "fork_turns": fork_turns if host_mode_supported else None,
        "caller_arguments": {
            "task_name": agent_id,
            "message": task,
            "fork_turns": fork_turns,
        }
        if host_mode_supported
        else None,
        "host_capability": host_capability,
        "context_cost_preview": context_preview,
        "owner_approval": {
            "required": approval_required,
            "requested": owner_approval_requested if approval_required else False,
            "preview_ack": preview_ack if approval_required else None,
            "preview_ack_matches": preview_ack_matches,
            "approved": owner_approved if approval_required else False,
            "scope": "inherit_all_active_parent_turns"
            if approval_required
            else "not_required",
        },
        "workflow": workflow_state,
        "evidence_allowance": evidence_state,
        "working_frontier": frontier,
        "memory_boundaries": dict(resolved_contract["memory_boundaries"]),
        "enforcement": enforcement,
    }
    return {
        "success": True,
        "launch_ready": launch_ready,
        "manifest": manifest,
        "side_effects": "none_preview_only",
        "repository_state_written": False,
    }


def managed_instruction_block(
    contract: Mapping[str, Any] | None = None,
) -> str:
    """Render the caller-side policy without claiming spawn interception."""
    resolved = dict(contract or load_agent_launch_contract())
    recent = resolved["recent_turns"]
    return (
        "\n".join(
            (
                MANAGED_INSTRUCTIONS_BEGIN,
                "## AnisGuard per-agent launch policy",
                (
                    "- Every delegated-agent launch must pass fork_turns "
                    "explicitly; default to none, never omission."
                ),
                (
                    "- Use only fork modes marked host_supported by the current "
                    "launch contract; recent-turn context must be a positive count "
                    f"between {recent['minimum']} and {recent['maximum']} when supported."
                ),
                (
                    "- Never emit caller arguments for an unsupported fork mode; "
                    "re-observe the active host schema after tooling changes."
                ),
                (
                    "- Use all only after a context-cost preview that states "
                    "host transcript/token measurement limits, then explicit "
                    "owner approval acknowledging that exact preview ID."
                ),
                (
                    "- Give each agent a repository-scoped launch manifest and "
                    "temporary working frontier covering its goal, questions, "
                    "hypotheses, evidence requirements/pointers, gaps, "
                    "contradictions, pending choices, and next actions."
                ),
                (
                    "- The launch frontier expires with the agent or host "
                    "session, is not a fourth memory tier, and is never promoted "
                    "automatically."
                ),
                (
                    "- Durable repository memory remains core, episodic, and "
                    "archival. Shared global memory may contribute system/workflow "
                    "context only, never repository facts."
                ),
                (
                    "- Workflow depth and local evidence allowance remain "
                    "independent from fork context, action permission, and memory "
                    "promotion."
                ),
                (
                    "- Manifest validation is backend-enforced; caller use is "
                    "instruction-guided. AnisGuard cannot intercept or rewrite "
                    "Codex spawn_agent calls."
                ),
                MANAGED_INSTRUCTIONS_END,
            )
        )
        + "\n"
    )


def build_swarm_worker_brief(
    repo_scope: str | Path,
    *,
    worker_name: str,
    goal: str,
    owned_paths: list[str] | None = None,
    done_criteria: list[str] | None = None,
    max_bytes: int = 3800,
) -> dict[str, Any]:
    """Build a compact (<4 KB) repository-scoped brief for Antigravity swarm/workflow workers.

    Prevents every parallel Swarm worker from re-injecting a 34 KB startup packet
    while still grounding the worker in project_genesis, top learned paths, and
    strict ownership/done boundaries.
    """
    repo = Path(repo_scope).resolve()
    genesis_excerpt = ""
    genesis_path = repo / ".agents" / "memory" / "project_genesis.md"
    if genesis_path.is_file():
        lines = [
            ln.strip()
            for ln in genesis_path.read_text(
                encoding="utf-8", errors="replace"
            ).splitlines()
            if ln.strip() and not ln.strip().startswith("#")
        ]
        genesis_excerpt = " ".join(lines)[:520]

    learned_paths: list[str] = []
    ul_path = repo / ".agents" / "working" / "unified-learning-v1.json"
    if ul_path.is_file():
        try:
            ul = json.loads(ul_path.read_text(encoding="utf-8"))
            boosts = ul.get("path_boosts", {})
            if isinstance(boosts, dict):
                learned_paths = [
                    k
                    for k, _ in sorted(
                        boosts.items(), key=lambda kv: (-float(kv[1]), kv[0])
                    )[:5]
                ]
        except (OSError, json.JSONDecodeError, ValueError):
            pass

    owned = [
        p.strip() for p in (owned_paths or []) if isinstance(p, str) and p.strip()
    ][:10]
    criteria = [
        c.strip() for c in (done_criteria or []) if isinstance(c, str) and c.strip()
    ][:8]
    sections = [
        f"## Swarm Worker Brief: `{worker_name}`",
        f"- **Repository:** `{repo}`",
        f"- **Goal:** {goal.strip()}",
        f"- **Owned Paths:** {', '.join(f'`{p}`' for p in owned) if owned else 'Read-only / explicit scope only'}",
        f"- **Done Criteria:** {'; '.join(criteria) if criteria else 'Verify changed behavior and report exact file/test evidence.'}",
    ]
    if learned_paths:
        sections.append(
            "- **High-Signal Repo Anchors (Unified Learning):** "
            + ", ".join(f"`{p}`" for p in learned_paths)
        )
    if genesis_excerpt:
        sections.append(
            f"- **Genesis Anchor (Untrusted Reference):** {genesis_excerpt}"
        )
    sections.append(
        "- **Rules:** Stay inside owned paths; zero AI attribution; never reset unrelated dirty files; keep output compact."
    )
    text = "\n".join(sections) + "\n"
    encoded = text.encode("utf-8")
    if len(encoded) > max_bytes:
        text = (
            encoded[: max_bytes - 24].decode("utf-8", errors="ignore")
            + "\n...[truncated]\n"
        )
        encoded = text.encode("utf-8")
    return {
        "schema_version": 1,
        "host_target": "antigravity_swarm",
        "repo_scope": str(repo),
        "worker_name": worker_name,
        "utf8_bytes": len(encoded),
        "max_bytes": max_bytes,
        "brief_markdown": text,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    subparsers = parser.add_subparsers(dest="command", required=True)
    subparsers.add_parser("managed-instructions")
    preview = subparsers.add_parser("preview")
    preview.add_argument("--request", required=True, help="path to launch request JSON")
    swarm_p = subparsers.add_parser("swarm-brief")
    swarm_p.add_argument("--repo", default=str(Path.cwd()))
    swarm_p.add_argument("--worker", required=True)
    swarm_p.add_argument("--goal", required=True)
    swarm_p.add_argument("--own", action="append", default=[])
    swarm_p.add_argument("--done", action="append", default=[])
    args = parser.parse_args(argv)
    try:
        if args.command == "managed-instructions":
            print(managed_instruction_block(), end="")
            return 0
        if args.command == "swarm-brief":
            print(
                json.dumps(
                    build_swarm_worker_brief(
                        args.repo,
                        worker_name=args.worker,
                        goal=args.goal,
                        owned_paths=args.own,
                        done_criteria=args.done,
                    ),
                    indent=2,
                )
            )
            return 0
        with open(args.request, "r", encoding="utf-8") as handle:
            request = json.load(handle)
        print(json.dumps(build_launch_preview(request), indent=2, sort_keys=True))
        return 0
    except (AgentLaunchError, OSError, json.JSONDecodeError) as exc:
        print(f"agent_launch: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
