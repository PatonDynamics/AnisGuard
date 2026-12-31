#!/usr/bin/env python3
"""Codex-specific context-compaction preference validation and reporting."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any, Mapping

if __package__ in (None, ""):
    import sys as _sys
    from pathlib import Path as _Path

    _sys.path.insert(0, str(_Path(__file__).resolve().parents[2]))

from anisguard.paths import REPO_ROOT as ROOT

CONTRACT_PATH = ROOT / "workflow_contract.json"


class ClientContextError(ValueError):
    """Raised when a client-context preference violates the generated contract."""


def load_contract(path: Path | None = None) -> dict[str, Any]:
    target = path or CONTRACT_PATH
    try:
        payload = json.loads(target.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ClientContextError(
            f"generated workflow contract unavailable: {exc}"
        ) from exc
    contract = payload.get("codex_auto_compaction")
    if not isinstance(contract, dict) or contract.get("supported_client") != "codex":
        raise ClientContextError("Codex auto-compaction contract is unavailable")
    return contract


def normalize_preference(
    value: Any, contract: Mapping[str, Any] | None = None
) -> dict[str, Any]:
    active = dict(contract or load_contract())
    if value is None:
        value = {}
    if not isinstance(value, Mapping):
        raise ClientContextError("codex_context must be an object")
    unexpected = set(value) - {"schema_version", "mode", "token_limit", "scope"}
    if unexpected:
        raise ClientContextError(
            "unsupported codex_context field(s): " + ", ".join(sorted(unexpected))
        )
    mode = value.get("mode", active["default_mode"])
    if mode not in active["modes"]:
        raise ClientContextError("Codex compaction mode is unsupported")
    scope = value.get("scope", "total")
    if scope not in active["scopes"]:
        raise ClientContextError("Codex compaction scope is unsupported")
    if mode == "host_default":
        if value.get("token_limit") not in (None, ""):
            raise ClientContextError("host_default must not provide token_limit")
        token_limit = None
    else:
        token_limit = value.get("token_limit")
        if isinstance(token_limit, bool) or not isinstance(token_limit, int):
            raise ClientContextError("custom_threshold token_limit must be an integer")
        minimum = int(active["minimum_input_validation_tokens"])
        maximum = int(active["maximum_input_validation_tokens"])
        if not minimum <= token_limit <= maximum:
            raise ClientContextError(
                f"token_limit must be between {minimum} and {maximum}"
            )
    return {
        "schema_version": int(active["schema_version"]),
        "mode": mode,
        "token_limit": token_limit,
        "scope": scope,
    }


def storage_value(preference: Mapping[str, Any]) -> dict[str, Any]:
    return normalize_preference(preference)


def build_report(
    value: Any = None, contract: Mapping[str, Any] | None = None
) -> dict[str, Any]:
    active = dict(contract or load_contract())
    preference = normalize_preference(value, active)
    configured = preference["mode"] == "custom_threshold"
    snippet = ""
    if configured:
        snippet = (
            f"model_auto_compact_token_limit = {preference['token_limit']}\n"
            f'model_auto_compact_token_limit_scope = "{preference["scope"]}"\n'
        )
    return {
        "schema_version": int(active["schema_version"]),
        "status": active["status"],
        "supported_client": "codex",
        "unsupported_clients": active["unsupported_clients"],
        "preference": preference,
        "config_snippet": snippet,
        "preference_saved": False,
        "repository_applied": False,
        "process_observed": "not_tested",
        "client_loaded": "not_tested",
        "behavior_accepted": "not_tested",
        "restart_required_after_application": True,
        "preset_thresholds": [],
        "claim_boundary": active["claim_boundary"],
        "official_setting_names": active["settings"],
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path)
    args = parser.parse_args()
    value = None
    if args.config:
        payload = json.loads(args.config.read_text(encoding="utf-8"))
        value = payload.get("codex_context") if isinstance(payload, dict) else None
    print(json.dumps(build_report(value), indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
