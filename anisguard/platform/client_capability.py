"""Read-only client capability and version observations.

The generated contract describes where each supported client can be inspected.
This module never starts a chat, edits configuration, or upgrades a client. It
keeps configuration, process, protocol, loaded-client, and accepted-behavior
evidence separate so a path or version string cannot become a false acceptance
claim.
"""

from __future__ import annotations

import hashlib
import json
import os
import platform
import re
import shutil
import subprocess
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import tomllib

from anisguard.paths import REPO_ROOT as ROOT

CONTRACT_PATH = ROOT / "client_capability_contract.json"
SERVER_NAMES = {"anisguard", "anisguard-memory"}


def load_contract(path: str | Path = CONTRACT_PATH) -> dict[str, Any]:
    """Load the generated matrix contract without accepting arbitrary shapes."""
    document = json.loads(Path(path).read_text(encoding="utf-8"))
    if not isinstance(document, dict) or document.get("schema_version") != 1:
        raise ValueError("client capability contract schema is unsupported")
    clients = document.get("clients")
    if not isinstance(clients, list) or not clients:
        raise ValueError("client capability contract has no clients")
    return document


def _sha256(content: bytes) -> str:
    return hashlib.sha256(content).hexdigest()


def _platform_id() -> str:
    value = platform.system().lower()
    if value == "windows":
        return "windows"
    if value == "darwin":
        return "darwin"
    return "linux"


def _expand_path(template: str, repo: Path, home: Path) -> Path:
    substitutions = {
        "{repo}": str(repo),
        "{home}": str(home),
        "{appdata}": os.environ.get("APPDATA", str(home / "AppData" / "Roaming")),
    }
    expanded = template
    for marker, value in substitutions.items():
        expanded = expanded.replace(marker, value)
    return Path(expanded).expanduser()


def _scalar_strings(value: Any) -> list[str]:
    if isinstance(value, str):
        return [value]
    if isinstance(value, dict):
        result: list[str] = []
        for nested in value.values():
            result.extend(_scalar_strings(nested))
        return result
    if isinstance(value, list):
        result = []
        for nested in value:
            result.extend(_scalar_strings(nested))
        return result
    return []


def _server_entries(value: Any) -> list[tuple[str, dict[str, Any]]]:
    entries: list[tuple[str, dict[str, Any]]] = []
    if isinstance(value, dict):
        for key, nested in value.items():
            if key in {"mcpServers", "mcp_servers", "servers"} and isinstance(
                nested, dict
            ):
                for name, entry in nested.items():
                    if name in SERVER_NAMES and isinstance(entry, dict):
                        entries.append((name, entry))
            entries.extend(_server_entries(nested))
    elif isinstance(value, list):
        for nested in value:
            entries.extend(_server_entries(nested))
    return entries


def _entry_evidence(
    entries: list[tuple[str, dict[str, Any]]],
    *,
    repo: Path,
    path_scope: str,
) -> dict[str, Any]:
    if not entries:
        return {"state": "absent"}
    expected_binaries = {str(repo / "gem-core"), str(repo / "gem-core.exe")}
    scope_exact = False
    runtime_matches = False
    names: set[str] = set()
    for name, entry in entries:
        names.add(name)
        strings = _scalar_strings(entry)
        scope_exact = scope_exact or str(repo) in strings
        command = entry.get("command")
        if isinstance(command, str):
            runtime_matches = runtime_matches or command in expected_binaries
            if path_scope in {"project", "portable_project"}:
                runtime_matches = runtime_matches or command in {
                    "${workspaceFolder}/gem-core",
                    "${workspaceFolder}/gem-core.exe",
                }
        if path_scope in {"project", "portable_project"}:
            project_scope_markers = {".", "${workspaceFolder}"}
            scope_exact = scope_exact or bool(project_scope_markers & set(strings))
    return {
        "state": "present",
        "server_names": sorted(names),
        "repository_scope": "exact" if scope_exact else "not_observed",
        "runtime": "matches_repository" if runtime_matches else "not_observed",
    }


def _probe_config_path(
    specification: dict[str, Any], repo: Path, home: Path
) -> dict[str, Any]:
    path = _expand_path(specification["path"], repo, home)
    result: dict[str, Any] = {
        "scope": specification["scope"],
        "path": str(path),
        "format": specification["format"],
        "state": "not_found",
        "anisguard_entry": {"state": "absent"},
    }
    if path.is_symlink():
        return {**result, "state": "symlink_refused"}
    try:
        content = path.read_bytes()
    except FileNotFoundError:
        return result
    except OSError:
        return {**result, "state": "unreadable"}
    try:
        if specification["format"] == "toml":
            document = tomllib.loads(content.decode("utf-8"))
        else:
            document = json.loads(content.decode("utf-8-sig"))
    except (UnicodeDecodeError, json.JSONDecodeError, tomllib.TOMLDecodeError):
        return {
            **result,
            "state": "invalid",
            "size": len(content),
            "sha256": _sha256(content),
        }
    entry = _entry_evidence(
        _server_entries(document), repo=repo, path_scope=specification["scope"]
    )
    return {
        **result,
        "state": "readable",
        "size": len(content),
        "sha256": _sha256(content),
        "anisguard_entry": entry,
    }


def _configuration_state(paths: list[dict[str, Any]]) -> str:
    entries = [item["anisguard_entry"] for item in paths]
    if any(
        entry.get("state") == "present"
        and entry.get("repository_scope") == "exact"
        and entry.get("runtime") == "matches_repository"
        for entry in entries
    ):
        return "verified_exact_scope"
    if any(entry.get("state") == "present" for entry in entries):
        return "configured_scope_unverified"
    failed_states = {"invalid", "unreadable", "symlink_refused"}
    if any(item["state"] in failed_states for item in paths):
        return "inspection_failed"
    return "not_configured"


def _command_version(specification: dict[str, Any], repo: Path) -> dict[str, Any]:
    argv = specification["argv"]
    executable = shutil.which(argv[0])
    if executable is None:
        return {
            "kind": "command",
            "authority": specification["authority"],
            "state": "not_found",
            "command": argv[0],
        }
    try:
        completed = subprocess.run(
            [executable, *argv[1:]],
            cwd=repo,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            timeout=specification.get("timeout_seconds", 5),
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return {
            "kind": "command",
            "authority": specification["authority"],
            "state": "probe_failed",
            "executable": executable,
        }
    match = re.search(specification["version_regex"], completed.stdout)
    return {
        "kind": "command",
        "authority": specification["authority"],
        "state": "observed" if completed.returncode == 0 and match else "probe_failed",
        "executable": str(Path(executable).resolve()),
        "version": match.group("version") if match else None,
        "exit_code": completed.returncode,
        "primary": specification.get("primary", False),
        "component": specification.get("component", "client"),
    }


def _launcher_parent_version(specification: dict[str, Any]) -> dict[str, Any]:
    executable = shutil.which(specification["executable"])
    if executable is None:
        return {
            "kind": "launcher_target_parent",
            "authority": specification["authority"],
            "state": "not_found",
        }
    target = Path(executable).resolve()
    match = re.search(specification["version_regex"], str(target))
    return {
        "kind": "launcher_target_parent",
        "authority": specification["authority"],
        "state": "observed" if match else "probe_failed",
        "executable": str(target),
        "version": match.group("version") if match else None,
        "primary": specification.get("primary", False),
        "component": specification.get("component", "client"),
    }


def _debian_package_version(
    specification: dict[str, Any], repo: Path
) -> dict[str, Any]:
    if shutil.which("dpkg-query") is None:
        return {
            "kind": "debian_package",
            "authority": specification["authority"],
            "state": "not_available",
        }
    completed = subprocess.run(
        ["dpkg-query", "-W", "-f=${Version}", specification["package"]],
        cwd=repo,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        text=True,
        timeout=5,
        check=False,
    )
    match = re.search(specification["version_regex"], completed.stdout)
    return {
        "kind": "debian_package",
        "authority": specification["authority"],
        "state": "observed" if completed.returncode == 0 and match else "not_found",
        "version": match.group("version") if match else None,
        "primary": specification.get("primary", False),
        "component": specification.get("component", "package"),
    }


def _extension_versions(
    specification: dict[str, Any], repo: Path, home: Path
) -> list[dict[str, Any]]:
    root = _expand_path(specification["root"], repo, home)
    observations: list[dict[str, Any]] = []
    for extension in specification["extensions"]:
        matches = sorted(root.glob(f"{extension}-*")) if root.is_dir() else []
        versions = [
            path.name.removeprefix(f"{extension}-") for path in matches if path.is_dir()
        ]
        observations.append(
            {
                "kind": "extension_directory",
                "authority": specification["authority"],
                "state": "observed" if versions else "not_found",
                "component": extension,
                "versions": versions,
                "primary": False,
            }
        )
    return observations


def _probe_versions(
    client: dict[str, Any], repo: Path, home: Path, system: str
) -> dict[str, Any]:
    observations: list[dict[str, Any]] = []
    for specification in client["version_probes"]:
        platforms = specification.get("platforms", ["all"])
        if "all" not in platforms and system not in platforms:
            continue
        kind = specification["kind"]
        if kind == "command":
            observations.append(_command_version(specification, repo))
        elif kind == "launcher_target_parent":
            observations.append(_launcher_parent_version(specification))
        elif kind == "debian_package":
            observations.append(_debian_package_version(specification, repo))
        elif kind == "extension_directory":
            observations.extend(_extension_versions(specification, repo, home))
    primary = next(
        (
            observation
            for observation in observations
            if observation.get("state") == "observed"
            and observation.get("primary")
            and observation.get("version")
        ),
        None,
    )
    return {
        "state": "observed" if primary else "not_found",
        "current_version": primary.get("version") if primary else None,
        "authority": primary.get("authority") if primary else None,
        "observations": observations,
    }


def _probe_processes(client: dict[str, Any], proc_root: Path) -> dict[str, Any]:
    if not proc_root.is_dir():
        return {"state": "unavailable_on_platform", "processes": []}
    expected = {name.casefold() for name in client["process_names"]}
    processes: list[dict[str, Any]] = []
    for child in proc_root.iterdir():
        if not child.name.isdigit():
            continue
        try:
            name = (child / "comm").read_text(encoding="utf-8").strip()
        except OSError:
            continue
        if name.casefold() not in expected:
            continue
        try:
            executable = str((child / "exe").resolve(strict=True))
        except OSError:
            executable = None
        processes.append(
            {"pid": int(child.name), "name": name, "executable": executable}
        )
        if len(processes) >= 16:
            break
    return {
        "state": "observed" if processes else "not_observed",
        "processes": sorted(processes, key=lambda item: item["pid"]),
    }


def _probe_anisguard_build(contract: dict[str, Any], repo: Path) -> dict[str, Any]:
    expected = contract["anisguard_build"]
    provenance = expected["build_provenance"].encode("utf-8")
    binaries: list[dict[str, Any]] = []
    for name in ("gem-core", "gem-core.exe"):
        path = repo / name
        if not path.is_file():
            binaries.append({"path": str(path), "state": "not_found"})
            continue
        try:
            content = path.read_bytes()
        except OSError:
            binaries.append({"path": str(path), "state": "unreadable"})
            continue
        binaries.append(
            {
                "path": str(path),
                "state": "observed",
                "sha256": _sha256(content),
                "expected_provenance_embedded": provenance in content,
            }
        )
    return {
        "expected": expected,
        "repository_binaries": binaries,
        "package_verified": False,
        "package_state": "not_tested_no_package_built_by_read_only_probe",
    }


def probe_client(
    client: dict[str, Any],
    repo: Path,
    home: Path,
    *,
    system: str,
    proc_root: Path,
) -> dict[str, Any]:
    """Return current read-only evidence for one client."""
    configuration_paths = [
        _probe_config_path(specification, repo, home)
        for specification in client["configuration_paths"]
        if "all" in specification.get("platforms", ["all"])
        or system in specification.get("platforms", [])
    ]
    return {
        "id": client["id"],
        "label": client["label"],
        "advertised": client["advertised"],
        "adapter_state": client["adapter_state"],
        "version": _probe_versions(client, repo, home, system),
        "configured": {
            "state": _configuration_state(configuration_paths),
            "paths": configuration_paths,
        },
        "discovery": {
            "state": "documented_not_executed",
            "surfaces": client["discovery_surfaces"],
        },
        "process_observed": _probe_processes(client, proc_root),
        "protocol_responsive": {
            "state": "not_tested",
            "required_probe": client["protocol_probe"],
        },
        "client_loaded": {
            "state": "not_tested",
            "required_probe": client["client_loaded_probe"],
        },
        "behavior_accepted": {
            "state": "not_tested",
            "required_probe": client["behavior_acceptance_probe"],
        },
        "official_sources": client["official_sources"],
    }


def build_report(
    repo: str | Path,
    *,
    home: str | Path | None = None,
    contract_path: str | Path = CONTRACT_PATH,
    proc_root: str | Path = "/proc",
) -> dict[str, Any]:
    """Build the complete five-client report without changing external state."""
    repo_path = Path(repo).expanduser().resolve()
    if not repo_path.is_dir():
        raise ValueError("repository must be an existing directory")
    home_path = Path(home).expanduser().resolve() if home else Path.home().resolve()
    contract = load_contract(contract_path)
    system = _platform_id()
    clients = [
        probe_client(
            client,
            repo_path,
            home_path,
            system=system,
            proc_root=Path(proc_root),
        )
        for client in contract["clients"]
    ]
    return {
        "schema_version": contract["schema_version"],
        "ledger_revision": contract["ledger_revision"],
        "generated_from": contract["generated_from"],
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "repo_scope": str(repo_path),
        "platform": system,
        "read_only": True,
        "evidence_ladder": contract["evidence_ladder"],
        "build_package_provenance": _probe_anisguard_build(contract, repo_path),
        "fresh_client_acceptance_task": contract["fresh_client_acceptance_task"],
        "clients": clients,
    }
