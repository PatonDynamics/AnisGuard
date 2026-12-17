"""Scoped live preferences, using existing validators and recovery transactions.

Project configuration is the interchange boundary: consumers capture its bytes
once per operation. Saving a workstation template and applying a project choice
remain separate actions. No host settings or memory lifecycle changes occur here.
"""

from __future__ import annotations

import hashlib
import os
import re
from dataclasses import dataclass
from itertools import islice
from pathlib import Path
from types import MappingProxyType
from typing import Any, Mapping, cast

from anisguard.core import workflow_profiles
from anisguard.core.storage_layout import state_path, storage_layout
from anisguard.paths import REPO_ROOT as ROOT
from anisguard.platform import deployment_transaction as files
from anisguard.platform import preference_transaction, settings_state

RECOVERY = ".anisguard-live-settings-recovery"
MAX_ACKS = 32
MAX_ACK_BYTES = 16 * 1024
MAX_RECEIPTS = 32
REVISION = "live_settings_revision"


def _recovery(root: Path) -> Path:
    layout = storage_layout(root)
    return (
        layout.path(".agents/working/live-settings-recovery")
        if layout.explicit
        else root / RECOVERY
    )


def repository(repo: str | Path) -> Path:
    path = cast(Path, files.safe(repo))
    if not path.is_dir():
        raise ValueError("Choose one existing project folder")
    return path


def contract() -> dict[str, Any]:
    return cast(dict[str, Any], workflow_profiles.load_workflow_contract(str(ROOT)))


def control_keys() -> set[str]:
    return {item["id"] for item in contract()["controls"]}


def eligible_keys() -> set[str]:
    return control_keys() | {
        "workflow_depth",
        "context_limit_percent",
        "evidence_selection_mode",
        "continuity_packet_max_bytes",
        "global_context_mode",
        "connected_scopes",
        "read_only_peer_repos",
    }


def effective_values(config: Mapping[str, Any]) -> dict[str, Any]:
    return settings_state.applied_values(config, ROOT, contract())


@dataclass(frozen=True)
class ConfigurationSnapshot:
    """One immutable scalar configuration with exact source identity."""

    repo_scope: str
    source_hash: str | None
    revision: int
    values: Mapping[str, Any]

    def public(self) -> dict[str, Any]:
        return {
            "repo_scope": self.repo_scope,
            "source_hash": self.source_hash,
            REVISION: self.revision,
            "values": dict(self.values),
        }


def capture(repo: str | Path) -> ConfigurationSnapshot:
    root = repository(repo)
    _before, raw = preference_transaction._snapshot(
        state_path(root, ".agents/shield_config.json")
    )
    config = {} if raw is None else preference_transaction.parse(raw)
    revision = config.get(REVISION, 0)
    if type(revision) is not int or not 0 <= revision < 2**31:
        raise ValueError("Invalid live settings revision")
    values = effective_values(config)
    for scope_key in ("connected_scopes", "read_only_peer_repos"):
        if str(root) in values.get(scope_key, ()):
            raise ValueError(f"{scope_key} cannot include the bound repository itself")
    return ConfigurationSnapshot(
        str(root),
        files.digest(raw),
        revision,
        MappingProxyType(values),
    )


def normalize_patch(current: Mapping[str, Any], patch: Any) -> dict[str, Any]:
    if not isinstance(patch, dict) or not patch:
        raise ValueError("Supply a nonempty eligible-settings patch")
    unknown = set(patch) - eligible_keys()
    if unknown:
        raise ValueError("Not a live workspace setting: " + ", ".join(sorted(unknown)))
    result = dict(current)
    if "workflow_depth" in patch:
        # A depth selection chooses its preset. Explicit controls in this same
        # patch then override it; later per-call arguments are consumer-owned.
        preset = workflow_profiles.normalize_workflow_preference(
            {"depth": patch["workflow_depth"]}, contract=contract()
        )
        result.update(preset["effective_settings"])
        result["workflow_profile"] = preset["profile"]
    for key, value in patch.items():
        if key == "continuity_packet_max_bytes" and value is None:
            result.pop(key, None)
        elif key in ("connected_scopes", "read_only_peer_repos"):
            if value is None:
                result.pop(key, None)
            else:
                result[key] = settings_state.normalize_connected_scopes(value)
        else:
            result[key] = value
    effective_values(result)
    return result


def _sources(_runtime: Path) -> dict[str, str]:
    names = (
        "anisguard/core/live_settings.py",
        "anisguard/platform/settings_state.py",
        "anisguard/core/workflow_profiles.py",
        "workflow_contract.json",
        "anisguard/core/global_context.py",
        "global_context_contract.json",
        "anisguard/platform/preference_transaction.py",
        "anisguard/platform/deployment_transaction.py",
        "scripts/live_settings.py",
    )
    return {
        name: hashlib.sha256((ROOT / name).read_bytes()).hexdigest() for name in names
    }


def _plan(root: Path, patch: Any) -> dict[str, Any]:
    target = state_path(root, ".agents/shield_config.json")
    before, raw = preference_transaction._snapshot(target)
    current = {} if raw is None else preference_transaction.parse(raw)
    validation_current = current
    for scope_key in ("connected_scopes", "read_only_peer_repos"):
        removing_links = isinstance(patch, dict) and patch.get(scope_key, object()) in (
            None,
            [],
        )
        if removing_links:
            validation_current = {
                key: value
                for key, value in validation_current.items()
                if key != scope_key
            }
    current_effective = effective_values(validation_current)
    for scope_key in ("connected_scopes", "read_only_peer_repos"):
        if str(root) in current_effective.get(scope_key, ()):
            raise ValueError(f"{scope_key} cannot include the bound repository itself")
    candidate = normalize_patch(current, patch)
    for scope_key in ("connected_scopes", "read_only_peer_repos"):
        if str(root) in candidate.get(scope_key, ()):
            raise ValueError(f"{scope_key} cannot include the bound repository itself")
    old_revision = current.get(REVISION, 0)
    if type(old_revision) is not int or not 0 <= old_revision < 2**31 - 1:
        raise ValueError("Invalid or exhausted live settings revision")
    if candidate != current:
        candidate[REVISION] = old_revision + 1
    after_raw = files.encoded(candidate) if candidate != current or raw is None else raw
    after = {"sha256": files.digest(after_raw), "mode": before["mode"] or 0o600}
    sources = _sources(ROOT)
    public = {
        "schema_version": 1,
        "repo_scope": str(root),
        "target": str(target),
        "patch": patch,
        "before": before,
        "after": after,
        "sources": sources,
        "requested": patch,
        "saved_before": {k: current[k] for k in eligible_keys() if k in current},
        "effective_after": effective_values(candidate),
        REVISION: candidate.get(REVISION, 0),
        "timing": timing(),
        "memory_changes": "none",
        "provider_reasoning_control": "unsupported",
    }
    preview_id = hashlib.sha256(files.encoded(public)).hexdigest()
    public["preview_id"] = preview_id
    public["success"] = True
    entry = {
        "path": str(target),
        "scope": "project",
        "before": before,
        "after": after,
        "before_bytes": raw,
        "after_bytes": after_raw,
    }
    return {
        "root": str(root),
        "repos": [str(root)],
        "runtime": str(ROOT),
        "sources": sources,
        "preview_id": preview_id,
        "files": [entry],
        "public": public,
    }


def preview(repo: str | Path, patch: Any) -> dict[str, Any]:
    return cast(dict[str, Any], _plan(repository(repo), patch)["public"])


def apply(repo: str | Path, proposed: Any, preview_id: Any) -> dict[str, Any]:
    root = repository(repo)
    if not isinstance(proposed, dict) or proposed.get("repo_scope") != str(root):
        raise ValueError("Preview must belong to this exact project")
    target = state_path(root, ".agents/shield_config.json")
    # Share the same stable byte lock as other cooperating preference writers.
    # Exact preview hashes also refuse unrelated deployment/external drift.
    with preference_transaction._locked(target):
        plan = _plan(root, proposed.get("patch"))
        if plan["public"] != proposed or preview_id != plan["preview_id"]:
            raise ValueError("Live settings changed since preview; review again")
        directory = files.apply(
            plan,
            preview_id,
            operation="live_workspace_settings",
            recovery=_recovery(root),
            source_reader=_sources,
        )
        snapshot = capture(root)
        if snapshot.source_hash != plan["public"]["after"]["sha256"]:
            raise ValueError("Live settings readback failed; retain recovery receipt")
    return {
        "success": True,
        "repo_scope": str(root),
        "requested": proposed["patch"],
        "saved": snapshot.public(),
        "effective": {
            "state": "disk_applied_waiting_for_operation_ack",
            **snapshot.public(),
        },
        "receipt_dir": directory,
        "receipt_id": Path(directory).name,
        "timing": timing(),
        "memory_changes": "none",
        "client_accepted": False,
    }


def _reverse_receipt(root: Path, receipt_id: Any) -> tuple[Path, dict[str, Any]]:
    if not isinstance(receipt_id, str) or not re.fullmatch(r"[a-f0-9]{32}", receipt_id):
        raise ValueError("Choose one exact live-settings receipt ID")
    directory = files.safe(_recovery(root) / receipt_id)
    if directory.parent != _recovery(root):
        raise ValueError("Receipt must belong to this exact project")
    receipt = files._load_receipt(root, directory, "live_workspace_settings")
    target = state_path(root, ".agents/shield_config.json")
    if (
        set(receipt)
        != {
            "schema_version",
            "operation",
            "state",
            "root",
            "repos",
            "preview_id",
            "files",
        }
        or receipt.get("schema_version") != 1
        or receipt.get("state") != "applied"
        or not isinstance(receipt.get("preview_id"), str)
        or not re.fullmatch(r"[a-f0-9]{64}", receipt["preview_id"])
        or receipt.get("repos") != [str(root)]
        or len(receipt["files"]) != 1
        or not isinstance(receipt["files"][0], dict)
        or set(receipt["files"][0]) != {"path", "scope", "before", "after", "payload"}
        or receipt["files"][0].get("path") != str(target)
        or receipt["files"][0].get("scope") != "project"
        or receipt["files"][0].get("payload") != "0"
    ):
        raise ValueError(
            "Receipt is not an applied single-project live-settings change"
        )
    return directory, receipt


def preview_reverse(repo: str | Path, receipt_id: Any) -> dict[str, Any]:
    root = repository(repo)
    directory, _receipt = _reverse_receipt(root, receipt_id)
    preview = files.reverse(
        root,
        directory,
        operation="live_workspace_settings",
        recovery=_recovery(root),
        project_files=(str(state_path(root, ".agents/shield_config.json")),),
        global_files=(),
    )
    target = state_path(root, ".agents/shield_config.json")
    if preview["paths"] != [str(target)]:
        raise ValueError("Receipt does not contain exactly one live settings file")
    return {
        "success": True,
        "repo_scope": str(root),
        "receipt_id": receipt_id,
        "preview_id": preview["preview_id"],
        "paths": preview["paths"],
        "scope": "Restore this receipt's prior project settings if the file still matches its applied hash.",
    }


def reverse(repo: str | Path, proposed: Any, preview_id: Any) -> dict[str, Any]:
    root = repository(repo)
    if not isinstance(proposed, dict) or proposed.get("repo_scope") != str(root):
        raise ValueError("Reverse preview must belong to this exact project")
    receipt_id = proposed.get("receipt_id")
    target = state_path(root, ".agents/shield_config.json")
    with preference_transaction._locked(target):
        fresh = preview_reverse(root, receipt_id)
        if fresh != proposed or preview_id != fresh["preview_id"]:
            raise ValueError(
                "Live settings receipt changed since reverse preview; review again"
            )
        directory, _receipt = _reverse_receipt(root, receipt_id)
        result = files.reverse(
            root,
            directory,
            fresh["preview_id"],
            operation="live_workspace_settings",
            recovery=_recovery(root),
            project_files=(str(state_path(root, ".agents/shield_config.json")),),
            global_files=(),
        )
    snapshot = capture(root)
    if result.get("reversed") is not True:
        raise ValueError("Live settings reversal was not verified")
    return {
        "success": True,
        "repo_scope": str(root),
        "receipt_id": receipt_id,
        "reversed": True,
        "saved": snapshot.public(),
        "recovery_dir": str(directory),
        "client_accepted": False,
    }


def _reversible_receipts(root: Path) -> dict[str, Any]:
    result = {
        "receipt_ids": [],
        "omitted": False,
        "available": True,
        "failures": [],
    }
    try:
        recovery = files.safe(_recovery(root))
    except (ValueError, OSError) as exc:
        result["available"] = False
        result["failures"].append({"path": RECOVERY, "error": str(exc)[:160]})
        return result
    if not recovery.exists():
        return result
    if not recovery.is_dir():
        result["available"] = False
        result["failures"].append(
            {"path": RECOVERY, "error": "Recovery path is not a directory"}
        )
        return result
    try:
        with os.scandir(recovery) as entries:
            names = [entry.name for entry in islice(entries, MAX_RECEIPTS + 1)]
    except OSError as exc:
        result["available"] = False
        result["failures"].append({"path": RECOVERY, "error": str(exc)[:160]})
        return result
    names.sort()
    result["omitted"] = len(names) > MAX_RECEIPTS
    for name in names[:MAX_RECEIPTS]:
        if not re.fullmatch(r"[a-f0-9]{32}", name):
            result["failures"].append(
                {
                    "path": f"{RECOVERY}/{name[:96]}",
                    "error": "Unrecognised receipt name",
                }
            )
            continue
        try:
            _directory, _receipt = _reverse_receipt(root, name)
        except (ValueError, OSError, TypeError, KeyError):
            result["failures"].append(
                {"receipt_id": name, "error": "Receipt is not safely reversible"}
            )
            continue
        result["receipt_ids"].append(name)
    return result


def saved_patch(config_path: str | Path) -> dict[str, Any]:
    stored = preference_transaction.read(config_path)
    values = settings_state.saved_values(stored, str(ROOT), contract())
    patch = {k: v for k, v in values.items() if k in eligible_keys()}
    if "continuity-packet-bytes" not in stored:
        patch["continuity_packet_max_bytes"] = None
    return patch


def timing() -> dict[str, Any]:
    guidance = {
        "hypothesis_frontier",
        "relationship_depth",
        "reflection_policy",
        "response_detail",
        "checkpoint_interval",
        "memory_tier_policy",
    }
    return {
        "next_request": sorted(eligible_keys() - guidance - {"hela_process_mode"}),
        "next_turn_guidance": sorted(guidance),
        "reconnect_required": ["hela_process_mode"],
        "fixed_protected": [
            "native_memory_retention_capacity",
            "worker_permissions",
            "process_hela_off_ceiling",
        ],
        "unsupported": [
            "provider_reasoning_effort",
            "automatic_host_instruction_reload",
        ],
        "precedence": [
            "defaults",
            "applied_workspace",
            "session_overrides",
            "explicit_call_arguments",
            "protected_process_restrictions",
        ],
        "in_flight": (
            "The operation retains its captured source hash and values; "
            "later requests capture newer bytes."
        ),
    }


def _validate_ack(root: Path, value: dict[str, Any]) -> None:
    if value.get("repo_scope") != str(root):
        raise ValueError("Foreign client acknowledgement")
    if "schema_version" in value and (
        type(value["schema_version"]) is not int or value["schema_version"] != 1
    ):
        raise ValueError("Unsupported client acknowledgement schema")
    if "pid" in value and (type(value["pid"]) is not int or value["pid"] < 1):
        raise ValueError("Invalid client acknowledgement process ID")
    if REVISION in value and (
        type(value[REVISION]) is not int or not 0 <= value[REVISION] < 2**31
    ):
        raise ValueError("Invalid client acknowledgement revision")
    for field in ("config_valid", "operation_success", "reconnect_required"):
        if field in value and type(value[field]) is not bool:
            raise ValueError(f"Invalid client acknowledgement field: {field}")
    for field in ("effective", "overrides"):
        if field in value and not isinstance(value[field], dict):
            raise ValueError(f"Invalid client acknowledgement field: {field}")


def _ack(root: Path, path: Path, snapshot: ConfigurationSnapshot) -> dict[str, Any]:
    checked = files.safe(path)
    if checked.stat().st_size > MAX_ACK_BYTES:
        raise ValueError("Invalid client acknowledgement size")
    _before, raw = preference_transaction._snapshot(path)
    if raw is None or len(raw) > MAX_ACK_BYTES:
        raise ValueError("Invalid client acknowledgement size")
    value = preference_transaction.parse(raw)
    _validate_ack(root, value)
    allowed = {
        "schema_version",
        "consumer",
        "pid",
        "session_id",
        "client_name",
        "repo_scope",
        "operation",
        "source_hash",
        REVISION,
        "config_valid",
        "effective",
        "overrides",
        "process_hela_mode",
        "reconnect_required",
        "observed_at",
        "operation_success",
        "executable_sha256",
        "client_name_source",
        "engine_binary_sha256",
        "fingerprint_source",
        "config_present",
        "configured_hela_mode",
        "config_error",
        "requested_tier",
        "effective_tier",
        "tier_source",
        "memory_tier_policy_enforcement",
    }
    value = {k: v for k, v in value.items() if k in allowed}
    source_hash = value.get("source_hash")
    valid_source_hash = isinstance(source_hash, str) and re.fullmatch(
        r"[a-f0-9]{64}", source_hash
    )
    value["source_state"] = (
        "unknown"
        if not valid_source_hash or snapshot.source_hash is None
        else "current"
        if source_hash == snapshot.source_hash
        else "superseded"
    )
    # Preserve the field older clients display, while refusing to equate two
    # missing hashes with evidence that a consumer used the current file.
    value["configuration_state"] = value["source_state"]
    config_valid = value.get("config_valid")
    operation_success = value.get("operation_success")
    value["operation_state"] = (
        "failed"
        if config_valid is False or operation_success is False
        else "succeeded"
        if config_valid is True and operation_success is True
        else "unknown"
    )
    value["client_acceptance"] = (
        "untrusted_local_operation_ack; owner usefulness not inferred"
    )
    value["process_alive"] = "not_verified"
    value["process_observation"] = "unavailable"
    if os.name == "posix" and type(value.get("pid")) is int:
        proc = Path("/proc") / str(value["pid"])
        exists = proc.exists()
        value["process_alive"] = exists
        value["process_observation"] = (
            "pid_exists_unverified" if exists else "pid_not_observed"
        )
    return value


def inspect(repo: str | Path, config_path: str | Path | None = None) -> dict[str, Any]:
    root = repository(repo)
    snapshot = capture(root)
    directory = files.safe(state_path(root, ".agents/working/live-settings-consumers"))
    clients, failures = [], []
    omitted = False
    if directory.exists():
        if not directory.is_dir():
            raise ValueError("Client acknowledgement path is not a directory")
        with os.scandir(directory) as entries:
            names = [entry.name for entry in islice(entries, MAX_ACKS + 1)]
        paths = [directory / name for name in sorted(names)]
        omitted = len(paths) > MAX_ACKS
        for path in paths[:MAX_ACKS]:
            if not re.fullmatch(r"native-\d+-[A-Za-z0-9_-]{1,96}\.json", path.name):
                failures.append({"state": "unrecognised_ack_path"})
                continue
            try:
                clients.append(_ack(root, path, snapshot))
            except (ValueError, OSError) as exc:
                failures.append({"path": path.name, "error": str(exc)[:160]})
    template = None if config_path is None else saved_patch(config_path)
    return {
        "success": True,
        "repo_scope": str(root),
        "requested": None,
        "saved": {"project": snapshot.public(), "template": template},
        "effective": {
            "state": "disk_applied; consult operation acknowledgements",
            **snapshot.public(),
        },
        "clients": clients,
        "recovery_receipts": _reversible_receipts(root),
        "acknowledgement_coverage": {
            "maximum_clients": MAX_ACKS,
            "maximum_bytes_per_client": MAX_ACK_BYTES,
            "omitted": omitted,
            "failures": failures,
        },
        "timing": timing(),
        "host_interfaces": (
            "Native MCP clients share this exact project's configuration; "
            "tools/list refresh is host-owned, no provider/UI automation."
        ),
        "memory_changes": "none",
        "client_accepted": False,
    }


def dispatch(
    bound_repo: str | Path, request: Any, config_path: str | Path | None = None
) -> dict[str, Any]:
    root = repository(bound_repo)
    if not isinstance(request, dict) or request.get("repo_scope") != str(root):
        raise ValueError("Request must name the exact bound project")
    operation = request.get("operation")
    if operation == "inspect":
        return inspect(root, config_path)
    if operation == "preview":
        patch = request.get("patch")
        if request.get("use_saved") is True:
            if config_path is None or patch is not None:
                raise ValueError(
                    "Saved template requires the backend-owned path "
                    "and no competing patch"
                )
            patch = saved_patch(config_path)
        return preview(root, patch)
    if operation == "apply":
        return apply(root, request.get("preview"), request.get("preview_id"))
    if operation == "reverse_preview":
        return preview_reverse(root, request.get("receipt_id"))
    if operation == "reverse":
        return reverse(root, request.get("preview"), request.get("preview_id"))
    raise ValueError(
        "Supported settings operations: inspect, preview, apply, reverse_preview, reverse"
    )
