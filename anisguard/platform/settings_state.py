"""Read-only, exact-project settings reconciliation; never starts an MCP worker."""

from __future__ import annotations

import datetime
import os
from pathlib import Path

import tomllib

from anisguard.core import global_context, workflow_profiles
from anisguard.core.storage_layout import StorageLayoutError, state_path
from anisguard.platform import deployment_transaction as files
from anisguard.platform import preference_transaction

SAVED_BOOLEAN_KEYS = (
    "cb-aiexclude",
    "cb-copilotignore",
    "cb-claudemd",
    "cb-autosweep",
    "cb-rotate",
    "cb-repomemory",
    "cb-globalmemory",
    "cb-metadev",
    "cb-wsindex",
    "cb-localindex",
    "cb-watchers",
    "cb-liveenforce",
    "cb-symlinks",
    "cb-telemetry",
    "cb-manualcompletions",
    "cb-aicredits",
    "cb-jsscraper",
    "cb-globalprompt",
    "cb-reasoning",
    "cb-globalhook",
    "cb-migrate",
)
REPOSITORY_LIBRARY_MODES = ("off", "manual", "auto")


def validate_saved_options(config):
    """Refuse ambiguous saved controls without discarding unfamiliar settings.

    Consumers use booleans to decide whether to deploy or schedule features.
    In particular, the nonempty string "false" must never enable a feature.
    """
    if not isinstance(config, dict):
        raise preference_transaction.PreferenceError("Saved settings must be an object")
    for key in SAVED_BOOLEAN_KEYS:
        if key in config and type(config[key]) is not bool:
            raise preference_transaction.PreferenceError(f"{key} must be true or false")
    if (
        "repository-library-mode" in config
        and config["repository-library-mode"] not in REPOSITORY_LIBRARY_MODES
    ):
        raise preference_transaction.PreferenceError(
            "repository-library-mode must be off, manual, or auto"
        )
    if "workflow" in config and not isinstance(config["workflow"], dict):
        raise preference_transaction.PreferenceError("Saved workflow must be an object")
    if "slider-episodes" in config:
        value = config["slider-episodes"]
        if type(value) is not int and not (
            isinstance(value, str) and value.isascii() and value.isdecimal()
        ):
            raise preference_transaction.PreferenceError(
                "Episode retention must be an integer from 1 to 100"
            )
        if not 1 <= int(value) <= 100:
            raise preference_transaction.PreferenceError(
                "Episode retention must be an integer from 1 to 100"
            )
    return config


def read_json(path):
    try:
        state, content = files.snapshot(path)
        if content is None:
            return {"state": "missing", "path": str(path), "values": {}, "sha256": None}
        data = preference_transaction.parse(content)
        return {
            "state": "read",
            "path": str(path),
            "values": data,
            "sha256": state["sha256"],
        }
    except (ValueError, OSError) as exc:
        return {
            "state": "unreadable",
            "path": str(path),
            "values": {},
            "error": str(exc)[:300],
        }


def saved_values(saved, base, contract):
    validate_saved_options(saved)
    resolved, _ = workflow_profiles.saved_workflow_preference(saved, contract)
    global_mode, _ = global_context.saved_preference(
        saved, global_context.load_global_context_contract(base)
    )
    evidence = workflow_profiles.saved_evidence_preference(saved, contract)
    values = {
        "workflow_depth": resolved["depth"],
        "workflow_profile": resolved["profile"],
        **resolved["effective_settings"],
        "context_limit_percent": evidence["percent"],
        "evidence_selection_mode": evidence["mode"],
        "global_context_mode": global_mode["mode"],
    }
    if evidence["continuity_explicit"]:
        values["continuity_packet_max_bytes"] = evidence["continuity_packet_max_bytes"]
    return values


def normalize_connected_scopes(raw):
    if raw is None:
        return []
    if not isinstance(raw, list) or len(raw) > 8:
        raise ValueError("connected_scopes must be a list of up to 8 directory paths")
    normalized = []
    seen = set()
    for item in raw:
        if not isinstance(item, str) or not item.strip():
            raise ValueError(
                "Each connected_scopes entry must be a non-empty directory path"
            )
        path = files.safe(item)
        if not path.is_dir():
            raise ValueError(f"Connected scope is not an existing directory: {item}")
        key = str(path)
        if key in seen:
            raise ValueError(f"Duplicate connected scope: {key}")
        seen.add(key)
        normalized.append(key)
    return normalized


def applied_values(config, base, contract):
    """Resolve the same declared project values for consumers and status checks.

    Status keeps declared workflow rows after validation. Effective evidence
    limits retain their separate provenance, including legacy derived budgets.
    """
    revision = config.get("live_settings_revision", 0)
    if type(revision) is not int or not 0 <= revision < 2**31:
        raise ValueError("Invalid live settings revision")
    controls = {item["id"] for item in contract["controls"]}
    raw = {"overrides": {key: config[key] for key in controls if key in config}}
    if "workflow_depth" in config:
        raw["depth"] = config["workflow_depth"]
    elif "workflow_profile" in config:
        profiles = [
            item
            for item in contract["profiles"]
            if item["id"] == config["workflow_profile"]
        ]
        if not profiles:
            raise ValueError("Unknown applied workflow profile")
        raw["depth"] = profiles[0]["preset_value"]
    workflow = workflow_profiles.normalize_workflow_preference(raw, contract=contract)
    evidence = workflow_profiles.applied_evidence_preference(config, contract)
    global_mode = global_context.normalize_preference(
        {"mode": config["global_context_mode"]}
        if "global_context_mode" in config
        else None,
        contract=global_context.load_global_context_contract(str(base)),
    )
    result = {
        "workflow_depth": workflow["depth"],
        "workflow_profile": workflow["profile"],
        **workflow["effective_settings"],
        "context_limit_percent": evidence["percent"],
        "evidence_selection_mode": evidence["mode"],
        "continuity_packet_max_bytes": evidence["continuity_packet_max_bytes"],
        "global_context_mode": global_mode["mode"],
    }
    if "connected_scopes" in config:
        result["connected_scopes"] = normalize_connected_scopes(
            config["connected_scopes"]
        )
    if "read_only_peer_repos" in config:
        result["read_only_peer_repos"] = normalize_connected_scopes(
            config["read_only_peer_repos"]
        )
    return result


def _rows(saved, applied, contract):
    labels = {
        "workflow_depth": "Exploration depth",
        "workflow_profile": "Workflow profile",
        **{c["id"]: c["label"] for c in contract["controls"]},
        "context_limit_percent": "Local evidence allowance (%)",
        "evidence_selection_mode": "Evidence selection mode",
        "continuity_packet_max_bytes": "Conversation continuity cap (bytes)",
        "continuity_budget_source": "Conversation budget basis",
        "global_context_mode": "Workstation context mode",
    }
    result = []
    for key, label in labels.items():
        wanted, actual = saved["values"].get(key), applied["values"].get(key)
        comparison = "unknown"
        if saved["state"] != "unreadable" and applied["state"] != "unreadable":
            comparison = "not_written" if actual is None else "differs"
            if wanted is not None and type(actual) is type(wanted) and actual == wanted:
                comparison = "matches"
        result.append(
            {
                "key": key,
                "label": label,
                "saved": wanted,
                "applied": actual if isinstance(actual, (str, int, bool)) else None,
                "comparison": comparison,
            }
        )
    return result


def binding(repo, client, command, applied_mode):
    path = repo / (
        ".agents/mcp_config.json" if client == "antigravity" else ".codex/config.toml"
    )
    result = {
        "client": client,
        "path": str(path),
        "state": "missing",
        "hela_mode": None,
    }
    try:
        _, content = files.snapshot(path)
        if content is None:
            return result
        text = content.decode("utf-8-sig")
        data = (
            preference_transaction.parse(content)
            if client == "antigravity"
            else tomllib.loads(text)
        )
        entries = data.get(
            "mcpServers" if client == "antigravity" else "mcp_servers", {}
        )
        entry = entries.get(
            "anisguard-memory" if client == "antigravity" else "anisguard", {}
        )
        if not isinstance(entry, dict) or not isinstance(entry.get("env", {}), dict):
            raise ValueError("Client entry and environment must be objects")
        if not entry:
            return result
        env = entry.get("env", {})
        mode = env.get("ANISGUARD_HELA_MODE")
        result["hela_mode"] = mode if mode in ("off", "read_only", "learn") else None
        checks = {
            "scope_matches": env.get("ANISGUARD_REPO_ROOT") == str(repo),
            "command_matches": entry.get("command") == str(command),
            "cwd_matches": entry.get("cwd") == str(repo),
            "args_matches": entry.get("args") == ["mcp"],
            "enabled_matches": entry.get("enabled", True) is True
            and entry.get("disabled", False) is False,
            "mode_matches": applied_mode is not None
            and result["hela_mode"] == applied_mode,
        }
        result.update(checks)
        result["state"] = (
            "scope_path_mode_match" if all(checks.values()) else "differs_or_incomplete"
        )
    except (ValueError, OSError, AttributeError) as exc:
        result.update(state="unreadable", error=str(exc)[:300])
    return result


def _bounded(path, limit=1048576):
    with path.open("rb") as stream:
        data = stream.read(limit + 1)
    if len(data) > limit:
        raise ValueError("Process metadata exceeds inspection bound")
    return data


def _worker_env(child):
    # Only these values leave the process reader. No environment dump,
    # credentials, query text, or foreign repository details are returned.
    allowed = {
        b"ANISGUARD_REPO_ROOT",
        b"ANISGUARD_HELA_MODE",
        b"ANISGUARD_LIVE_PULSE_PROBE",
    }
    env = {}
    for pair in _bounded(child / "environ").split(b"\0"):
        key, sep, value = pair.partition(b"=")
        if sep and key in allowed:
            env[key] = value.decode("utf-8", errors="strict")
    return env


def _worker(child, repo, executable):
    if child.stat().st_uid != os.getuid():
        return None
    before = _bounded(child / "stat", 8192)
    target = os.readlink(child / "exe")
    if Path(target.removesuffix(" (deleted)")).name not in ("gem-core", "gem-core.exe"):
        return None
    args = _bounded(child / "cmdline").split(b"\0")
    if len(args) < 2 or args[1] != b"mcp":
        return None
    env = _worker_env(child)
    if env.get(b"ANISGUARD_LIVE_PULSE_PROBE") == "1":
        return None
    scope = env.get(b"ANISGUARD_REPO_ROOT")
    if not scope or not Path(scope).is_absolute() or Path(scope).resolve() != repo:
        return None

    # Ignore a PID that was reused while its metadata was being inspected.
    def start(raw):
        return raw.rsplit(b")", 1)[1].split()[19]

    if start(before) != start(_bounded(child / "stat", 8192)):
        raise ValueError("Process changed during inspection")
    loaded = (child / "exe").stat()
    current = executable.stat() if executable.exists() else None
    mode = env.get(b"ANISGUARD_HELA_MODE")
    return {
        "pid": int(child.name),
        "executable": target,
        "runtime_matches": current is not None
        and (loaded.st_dev, loaded.st_ino) == (current.st_dev, current.st_ino),
        "hela_mode": mode if mode in ("off", "read_only", "learn") else None,
    }


def observe_workers(repo, executable, proc_root=Path("/proc")):
    result = {
        "state": "unavailable",
        "workers": [],
        "complete_scan": False,
        "evidence": "existing_process_startup_environment_only",
    }
    if os.name != "posix" or not proc_root.is_dir():
        return result
    count, unreadable = 0, 0
    for child in proc_root.iterdir():
        if not child.name.isdigit():
            continue
        count += 1
        if count > 4096 or len(result["workers"]) >= 32:
            break
        try:
            worker = _worker(child, repo, executable)
            if worker:
                result["workers"].append(worker)
        except (OSError, ValueError, IndexError):
            unreadable += 1
    result.update(
        state="observed" if result["workers"] else "not_observed",
        complete_scan=count <= 4096 and len(result["workers"]) < 32 and unreadable == 0,
    )
    return result


def _guidance(rows, bindings, running, applied_mode):
    actions = []
    if any(row["comparison"] in ("differs", "not_written") for row in rows):
        actions.append(
            "Saved choices differ from project files. Review DEPLOY SHIELD "
            "before applying them."
        )
    if any(row["comparison"] == "unknown" for row in rows):
        actions.append(
            "Some settings could not be read. Resolve that before applying changes."
        )
    if any(b["state"] != "scope_path_mode_match" for b in bindings):
        actions.append(
            "Review client connections for missing or differing scope, runtime "
            "path or HeLa mode."
        )
    workers = running["workers"]
    known = applied_mode in ("off", "read_only", "learn")
    mismatch = any(
        not w["runtime_matches"]
        or (known and w["hela_mode"] is not None and w["hela_mode"] != applied_mode)
        for w in workers
    )
    if mismatch:
        actions.append(
            "An observed worker differs from the project mode or current "
            "executable. After reviewing client files, restart the owning AI "
            "client and check again."
        )
    elif not workers:
        actions.append(
            "No exact-project worker was verified here. Open the selected AI "
            "client and run the connection check; absence from this scan is "
            "not proof it is stopped."
        )
    actions.append(
        "Project-local client files are shown here; a user-host binding may also "
        "provide the connection. Check intended scope before adding entries."
    )
    actions.append(
        "In a fresh AI session, call begin_session and get_memory_status "
        "for this exact folder. File and process checks do not prove "
        "client-loaded settings or useful behavior."
    )
    return actions, True if mismatch else None


def build_report(repo, base, config_path, proc_root=Path("/proc")):
    repo, base = files.safe(repo), Path(base).resolve()
    if not repo.is_dir():
        raise ValueError("Choose an existing project folder")
    contract = workflow_profiles.load_workflow_contract(str(base))
    saved = read_json(config_path)
    if saved["state"] != "unreadable":
        try:
            evidence = workflow_profiles.saved_evidence_preference(
                saved["values"], contract
            )
            saved["values"] = saved_values(saved["values"], str(base), contract)
            saved["values"]["continuity_packet_max_bytes"] = evidence[
                "continuity_packet_max_bytes"
            ]
            saved["values"]["continuity_budget_source"] = evidence["continuity_source"]
            saved["evidence_policy"] = {
                "mode_source": evidence["mode_source"],
                "continuity_source": evidence["continuity_source"],
                "query_selection_observed": False,
            }
        except ValueError as exc:
            saved.update(state="unreadable", values={}, error=str(exc)[:300])
    try:
        applied = read_json(state_path(repo, ".agents/shield_config.json"))
    except StorageLayoutError as exc:
        applied = {
            "state": "unreadable",
            "path": None,
            "values": {},
            "error": str(exc)[:300],
        }
    if applied["state"] == "read":
        try:
            applied_values(applied["values"], base, contract)
            evidence = workflow_profiles.applied_evidence_preference(
                applied["values"], contract
            )
            applied["values"].update(
                {
                    "evidence_selection_mode": evidence["mode"],
                    "continuity_packet_max_bytes": evidence[
                        "continuity_packet_max_bytes"
                    ],
                    "continuity_budget_source": evidence["continuity_source"],
                }
            )
            applied["evidence_policy"] = {
                "mode_source": evidence["mode_source"],
                "continuity_source": evidence["continuity_source"],
                "query_selection_observed": False,
            }
        except ValueError as exc:
            applied.update(state="unreadable", values={}, error=str(exc)[:300])
    rows = _rows(saved, applied, contract)
    command = base / ("gem-core.exe" if os.name == "nt" else "gem-core")
    mode = applied["values"].get("hela_process_mode")
    bindings = [binding(repo, c, command, mode) for c in ("antigravity", "codex")]
    running = observe_workers(repo, command, proc_root)
    guidance, mismatch = _guidance(rows, bindings, running, mode)
    # Never expose arbitrary saved/project keys; only declared product fields.
    saved["values"] = {row["key"]: row["saved"] for row in rows}
    applied["values"] = {row["key"]: row["applied"] for row in rows}
    return {
        "success": True,
        "repo_scope": str(repo),
        "read_only": True,
        "checked_at": datetime.datetime.now(datetime.timezone.utc).isoformat(),
        "scope": "Local retrieval preferences and native startup settings",
        "saved": saved,
        "applied": applied,
        "rows": rows,
        "bindings": bindings,
        "running": running,
        "restart_required": mismatch,
        "guidance": guidance,
        "protocol_verified": False,
        "client_loaded": False,
        "behavior_accepted": False,
    }
