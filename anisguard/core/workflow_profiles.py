"""Resolve AnisGuard workflow preferences from the generated capability contract.

The numeric profiles live in ``workflow_contract.json``.  This module is the
small hand-written boundary that validates user preferences without copying the
profile table into the HTTP backend or frontend.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
from pathlib import Path
from typing import Any, Mapping

if __package__ in (None, ""):
    _repo_root = str(Path(__file__).resolve().parents[2])
    if _repo_root not in sys.path:
        sys.path.insert(0, _repo_root)


class WorkflowConfigError(ValueError):
    """Raised when a workflow preference does not satisfy the contract."""


def _contract_path(base_dir: str | None = None) -> str:
    from anisguard.paths import REPO_ROOT

    root = base_dir or str(REPO_ROOT)
    return os.path.join(root, "workflow_contract.json")


def load_workflow_contract(base_dir: str | None = None) -> dict[str, Any]:
    """Load and minimally validate the generated workflow contract."""
    path = _contract_path(base_dir)
    try:
        with open(path, "r", encoding="utf-8") as handle:
            contract = json.load(handle)
    except (OSError, json.JSONDecodeError) as exc:
        raise WorkflowConfigError(f"Workflow contract unavailable: {exc}") from exc

    if not isinstance(contract, dict):
        raise WorkflowConfigError("Workflow contract must contain a JSON object")
    depth = contract.get("depth")
    profiles = contract.get("profiles")
    controls = contract.get("controls")
    if not isinstance(depth, dict) or not isinstance(profiles, list) or not profiles:
        raise WorkflowConfigError("Workflow contract is missing depth or profiles")
    if not isinstance(controls, list):
        raise WorkflowConfigError("Workflow contract is missing controls")
    return contract


def profile_for_depth(contract: Mapping[str, Any], value: int) -> dict[str, Any]:
    """Return the single profile whose inclusive range contains ``value``."""
    for profile in contract.get("profiles", []):
        if not isinstance(profile, dict):
            continue
        try:
            if int(profile["range_min"]) <= value <= int(profile["range_max"]):
                return profile
        except (KeyError, TypeError, ValueError):
            continue
    raise WorkflowConfigError(f"No workflow profile covers depth {value}")


def _validate_depth(contract: Mapping[str, Any], value: Any) -> int:
    if isinstance(value, bool):
        raise WorkflowConfigError("Workflow depth must be an integer")
    if isinstance(value, int):
        depth = value
    elif isinstance(value, str) and re.fullmatch(r"[+-]?\d+", value.strip()):
        depth = int(value)
    else:
        raise WorkflowConfigError("Workflow depth must be an integer")
    bounds = contract["depth"]
    minimum = int(bounds.get("minimum", 0))
    maximum = int(bounds.get("maximum", 100))
    if not minimum <= depth <= maximum:
        raise WorkflowConfigError(
            f"Workflow depth must be between {minimum} and {maximum}"
        )
    return depth


def _validate_override(control: Mapping[str, Any], value: Any) -> Any:
    control_id = str(control.get("id", "workflow control"))
    control_type = control.get("type")
    if control.get("enforcement_status") not in (
        "contract_defined",
        "implemented",
        "available",
    ):
        raise WorkflowConfigError(f"{control_id} is not currently editable")

    if control_type == "integer":
        if isinstance(value, bool):
            raise WorkflowConfigError(f"{control_id} must be an integer")
        if isinstance(value, int):
            normalized = value
        elif isinstance(value, str) and re.fullmatch(r"[+-]?\d+", value.strip()):
            normalized = int(value)
        else:
            raise WorkflowConfigError(f"{control_id} must be an integer")
        minimum = int(control.get("minimum", normalized))
        maximum = int(control.get("maximum", normalized))
        if not minimum <= normalized <= maximum:
            raise WorkflowConfigError(
                f"{control_id} must be between {minimum} and {maximum}"
            )
        return normalized

    if control_type in ("enum", "select"):
        allowed = control.get("values", [])
        if value not in allowed:
            raise WorkflowConfigError(
                f"{control_id} must be one of: {', '.join(map(str, allowed))}"
            )
        return value

    raise WorkflowConfigError(f"{control_id} has an unsupported control type")


def normalize_workflow_preference(
    preference: Mapping[str, Any] | None,
    *,
    contract: Mapping[str, Any] | None = None,
    legacy_deep_reasoning: bool | None = None,
) -> dict[str, Any]:
    """Validate one stored/requested preference and derive effective settings.

    ``cb-reasoning`` remains a one-way migration input: legacy FAST maps to the
    Focused preset (30) and legacy DEEP maps to Exploratory (70).  It is never a
    second independent behavior switch.
    """
    resolved_contract = dict(contract or load_workflow_contract())
    raw = dict(preference or {})
    if "depth" in raw:
        raw_depth = raw["depth"]
    elif isinstance(legacy_deep_reasoning, bool):
        raw_depth = 70 if legacy_deep_reasoning else 30
    else:
        raw_depth = resolved_contract["depth"]["default_value"]
    depth = _validate_depth(resolved_contract, raw_depth)
    profile = profile_for_depth(resolved_contract, depth)

    raw_overrides = raw.get("overrides", {})
    if raw_overrides is None:
        raw_overrides = {}
    if not isinstance(raw_overrides, dict):
        raise WorkflowConfigError("Workflow overrides must be a JSON object")
    controls = {
        item.get("id"): item
        for item in resolved_contract.get("controls", [])
        if isinstance(item, dict) and isinstance(item.get("id"), str)
    }
    overrides: dict[str, Any] = {}
    for control_id, value in raw_overrides.items():
        control = controls.get(control_id)
        if control is None:
            raise WorkflowConfigError(f"Unknown workflow override: {control_id}")
        overrides[control_id] = _validate_override(control, value)

    settings = dict(profile.get("settings", {}))
    settings.update(overrides)
    return {
        "schema_version": int(resolved_contract.get("schema_version", 1)),
        "depth": depth,
        "profile": profile["id"],
        "profile_label": profile.get("label", profile["id"]),
        "overrides": overrides,
        "effective_settings": settings,
        "recommended_evidence_percent": profile.get("recommended_evidence_percent"),
    }


def saved_workflow_preference(
    config: Mapping[str, Any], contract: Mapping[str, Any] | None = None
) -> tuple[dict[str, Any], str]:
    """Resolve saved config and report whether it was explicit or migrated."""
    raw = config.get("workflow")
    if isinstance(raw, dict):
        return normalize_workflow_preference(raw, contract=contract), "saved"
    legacy = config.get("cb-reasoning")
    source = "migrated_legacy_cb_reasoning" if isinstance(legacy, bool) else "default"
    return (
        normalize_workflow_preference(
            None,
            contract=contract,
            legacy_deep_reasoning=legacy if isinstance(legacy, bool) else None,
        ),
        source,
    )


def storage_value(resolved: Mapping[str, Any]) -> dict[str, Any]:
    """Return only durable preference fields; effective values stay generated."""
    return {
        "schema_version": int(resolved["schema_version"]),
        "depth": int(resolved["depth"]),
        "profile": str(resolved["profile"]),
        "overrides": dict(resolved.get("overrides", {})),
    }


def _evidence_integer(value: Any, key: str, minimum: int, maximum: int) -> int:
    if isinstance(value, str) and re.fullmatch(r"[0-9]+", value):
        value = int(value)
    if type(value) is not int:
        raise WorkflowConfigError(f"{key} must be an integer")
    if not minimum <= value <= maximum:
        raise WorkflowConfigError(f"{key} must be between {minimum} and {maximum}")
    return value


def saved_evidence_preference(
    config: Mapping[str, Any], contract: Mapping[str, Any] | None = None
) -> dict[str, Any]:
    """Validate saved controls without persisting a per-query selection.

    Old preferences remain pinned. An absent continuity cap deliberately keeps
    the original evidence-band/sampler coupling; explicit caps are independent.
    """
    if not isinstance(config, Mapping):
        raise WorkflowConfigError("Config must be a JSON object")
    packet = (contract or load_workflow_contract())["evidence_packet"]
    policy = packet["selection"]
    mode = config.get("evidence-selection-mode", policy["default_mode"])
    if mode not in policy["modes"]:
        raise WorkflowConfigError("evidence-selection-mode must be auto or pinned")
    percent = _evidence_integer(
        config.get("slider-context", packet["default_percent"]),
        "slider-context",
        0,
        100,
    )
    profile = next(
        item
        for item in packet["profiles"]
        if item["range_min"] <= percent <= item["range_max"]
    )
    continuity = packet["continuity"]
    explicit = "continuity-packet-bytes" in config
    cap = (
        _evidence_integer(
            config["continuity-packet-bytes"],
            "continuity-packet-bytes",
            continuity["minimum_bytes"],
            continuity["maximum_bytes"],
        )
        if explicit
        else min(profile["max_bytes"], continuity["maximum_bytes"])
    )
    return {
        "schema_version": policy["schema_version"],
        "mode": mode,
        "mode_source": "explicit"
        if "evidence-selection-mode" in config
        else "legacy_pinned",
        "percent": percent,
        "profile": profile["id"],
        "max_bytes": profile["max_bytes"],
        "continuity_packet_max_bytes": cap,
        "continuity_explicit": explicit,
        "continuity_source": "explicit" if explicit else continuity["absent_behavior"],
    }


def applied_evidence_preference(
    config: Mapping[str, Any], contract: Mapping[str, Any] | None = None
) -> dict[str, Any]:
    """Resolve project fields through the same saved-preference contract."""
    for key in ("context_limit_percent", "continuity_packet_max_bytes"):
        if key in config and type(config[key]) is not int:
            raise WorkflowConfigError(f"{key} must be an integer")
    aliases = {
        "context_limit_percent": "slider-context",
        "evidence_selection_mode": "evidence-selection-mode",
        "continuity_packet_max_bytes": "continuity-packet-bytes",
    }
    return saved_evidence_preference(
        {
            target: config[source]
            for source, target in aliases.items()
            if source in config
        },
        contract,
    )


def evidence_storage_value(
    config: Mapping[str, Any], contract: Mapping[str, Any] | None = None
) -> dict[str, str]:
    """Normalize only present durable keys; defaults stay implicit."""
    resolved = saved_evidence_preference(config, contract)
    values = {}
    if "slider-context" in config:
        values["slider-context"] = str(resolved["percent"])
    if "evidence-selection-mode" in config:
        values["evidence-selection-mode"] = resolved["mode"]
    if resolved["continuity_explicit"]:
        values["continuity-packet-bytes"] = str(resolved["continuity_packet_max_bytes"])
    return values


def resolve_config(
    config: Mapping[str, Any], contract: Mapping[str, Any] | None = None
) -> tuple[dict[str, Any], str]:
    """Resolve a full AnisGuard config into effective workflow state and source."""
    if not isinstance(config, Mapping):
        raise WorkflowConfigError("Config must be a JSON object")
    resolved_contract = contract or load_workflow_contract()
    saved_evidence_preference(config, resolved_contract)
    return saved_workflow_preference(config, resolved_contract)


MANAGED_INSTRUCTIONS_BEGIN = "<!-- ANISGUARD:WORKFLOW:BEGIN -->"
MANAGED_INSTRUCTIONS_END = "<!-- ANISGUARD:WORKFLOW:END -->"


def managed_instruction_block(resolved: Mapping[str, Any]) -> str:
    """Render the generated profile as an honest, provider-neutral instruction block."""
    settings = resolved.get("effective_settings")
    if not isinstance(settings, Mapping):
        raise WorkflowConfigError("Resolved workflow must include effective_settings")
    required = (
        "query_branches",
        "gap_cycles",
        "hypothesis_frontier",
        "relationship_depth",
        "memory_tier_policy",
        "retrieval_mode",
        "hela_process_mode",
        "reflection_policy",
        "checkpoint_interval",
        "response_detail",
    )
    missing = [key for key in required if key not in settings]
    if missing:
        raise WorkflowConfigError(
            "Resolved workflow is missing settings: " + ", ".join(missing)
        )
    profile = resolved.get("profile_label", resolved.get("profile", "unknown"))
    depth = resolved.get("depth", "unknown")
    return (
        "\n".join(
            (
                MANAGED_INSTRUCTIONS_BEGIN,
                "## AnisGuard workflow preference",
                f"- Active profile: {profile} (depth {depth}/100).",
                (
                    "- Exploration targets: up to "
                    f"{settings['query_branches']} query branches, "
                    f"{settings['gap_cycles']} evidence-gap cycles, "
                    f"{settings['hypothesis_frontier']} competing hypotheses, and "
                    f"relationship depth {settings['relationship_depth']}."
                ),
                (
                    "- Retrieval preference: memory policy "
                    f"{settings['memory_tier_policy']}; mode "
                    f"{settings['retrieval_mode']}."
                ),
                (
                    "- HeLa process preference: "
                    f"{settings['hela_process_mode']}. This is a native process "
                    "boundary; changing it requires a fresh client process."
                ),
                (
                    "- Reflection preference: "
                    f"{settings['reflection_policy']}; response detail "
                    f"{settings['response_detail']}."
                ),
                (
                    "- Checkpoint interval: "
                    f"{settings['checkpoint_interval']} Antigravity PostInvocation "
                    "events before a progress checkpoint. This is not a tool-call "
                    "or model-call count, hard stop, or permission grant."
                ),
                (
                    "- Stop exploration early when the task is adequately resolved; "
                    "otherwise report unresolved gaps, contradictions, and the next "
                    "falsifying check."
                ),
                (
                    "- This preference never broadens filesystem, command, network, "
                    "mutation, recovery, or owner-approval boundaries. Read-only depth "
                    "and strict mutation approval coexist."
                ),
                (
                    "- Do not claim hidden chain-of-thought access. Provide useful "
                    "conclusions, evidence, alternatives, and concise rationale "
                    "instead."
                ),
                MANAGED_INSTRUCTIONS_END,
            )
        )
        + "\n"
    )


def repository_workflow_preference(
    repo_root: str,
    *,
    contract: Mapping[str, Any] | None = None,
) -> tuple[dict[str, Any], str]:
    """Resolve the workflow deployed into one repository.

    Runtime adapters use this exact repository-owned preference when choosing
    the native HeLa process boundary. Missing configuration uses the generated
    default; malformed or symlinked configuration fails closed for callers.
    """
    resolved_contract = dict(contract or load_workflow_contract())
    root = os.path.realpath(os.path.abspath(repo_root))
    config_path = os.path.join(root, ".agents", "shield_config.json")
    if os.path.islink(config_path) or os.path.islink(os.path.dirname(config_path)):
        raise WorkflowConfigError(
            "Repository shield config is a symlink and requires manual review"
        )
    try:
        with open(config_path, "r", encoding="utf-8") as handle:
            config = json.load(handle)
    except FileNotFoundError:
        return normalize_workflow_preference(
            None, contract=resolved_contract
        ), "generated_default"
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise WorkflowConfigError(f"Invalid repository shield config: {exc}") from exc
    if not isinstance(config, dict):
        raise WorkflowConfigError("Repository shield config must contain an object")

    stored = config.get("workflow")
    if isinstance(stored, Mapping):
        return normalize_workflow_preference(
            stored, contract=resolved_contract
        ), "repository_shield_config"

    depth: Any = config.get("workflow_depth", config.get("depth"))
    if depth is None and isinstance(config.get("workflow_profile"), str):
        matches = [
            profile
            for profile in resolved_contract["profiles"]
            if profile.get("id") == config["workflow_profile"]
        ]
        if not matches:
            raise WorkflowConfigError("workflow_profile has an unsupported value")
        depth = matches[0]["preset_value"]

    control_ids = {
        item["id"]
        for item in resolved_contract["controls"]
        if isinstance(item, dict) and isinstance(item.get("id"), str)
    }
    overrides = {key: config[key] for key in control_ids if key in config}
    if depth is None and not overrides:
        return normalize_workflow_preference(
            None, contract=resolved_contract
        ), "generated_default"
    preference = {
        "depth": (
            depth if depth is not None else resolved_contract["depth"]["default_value"]
        ),
        "overrides": overrides,
    }
    return normalize_workflow_preference(
        preference, contract=resolved_contract
    ), "repository_shield_config"


def repository_hela_process_mode(repo_root: str) -> str:
    """Return the validated native HeLa process mode for one repository."""
    resolved, _ = repository_workflow_preference(repo_root)
    mode = resolved["effective_settings"].get("hela_process_mode")
    if mode not in {"off", "read_only", "learn"}:
        raise WorkflowConfigError("Resolved HeLa process mode is outside the contract")
    return str(mode)


def _read_config_file(path: str) -> dict[str, Any]:
    try:
        with open(path, "r", encoding="utf-8") as handle:
            config = json.load(handle)
    except (OSError, json.JSONDecodeError) as exc:
        raise WorkflowConfigError(f"Unable to read config: {exc}") from exc
    if not isinstance(config, dict):
        raise WorkflowConfigError("Config must contain a JSON object")
    return config


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    subparsers = parser.add_subparsers(dest="command", required=True)
    for command in ("resolve", "resolve-evidence", "managed-instructions"):
        child = subparsers.add_parser(command)
        child.add_argument("--config", required=True)
    args = parser.parse_args(argv)
    try:
        config = _read_config_file(args.config)
        if args.command == "resolve-evidence":
            print(
                json.dumps(saved_evidence_preference(config), indent=2, sort_keys=True)
            )
            return 0
        resolved, source = resolve_config(config)
        if args.command == "resolve":
            document = dict(resolved)
            document["source"] = source
            print(json.dumps(document, indent=2, sort_keys=True))
        else:
            print(managed_instruction_block(resolved), end="")
        return 0
    except WorkflowConfigError as exc:
        print(f"workflow_profiles: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
