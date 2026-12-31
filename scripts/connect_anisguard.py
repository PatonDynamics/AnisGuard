#!/usr/bin/env python3
"""Check a fresh native MCP connection and its configured ordinary-work routes.

This starts and closes one owned read-only stdio process. Disk configuration,
protocol response, current-client loading and feature acceptance remain separate.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shlex
import shutil
import sys
import time
from pathlib import Path
from typing import Any

import tomllib

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from anisguard.core.storage_layout import storage_layout  # noqa: E402
from anisguard.platform import deployment_transaction as transaction  # noqa: E402
from anisguard.platform.runtime_registration import _native_binding_roots  # noqa: E402
from anisguard.platform.runtime_resolver import resolve_runtime  # noqa: E402
from anisguard_contract import MCP_PROTOCOL  # noqa: E402
from scripts.ordinary_chat_context import (  # noqa: E402
    NATIVE_ENVIRONMENT_KEYS,
    _StdioMCP,
)
from scripts.prepare_context_runtime import (  # noqa: E402
    _read_runtime_file,
    hook_argv,
    verify,
)

MAX_CONFIG_BYTES = 2 * 1024 * 1024
MAX_LEDGER_BYTES = 8 * 1024 * 1024


def _read(path: Path, maximum: int) -> bytes:
    return _read_runtime_file(transaction.safe(path), maximum)


def _config(path: Path) -> dict:
    if not path.exists():
        return {}
    value = tomllib.loads(_read(path, MAX_CONFIG_BYTES).decode("utf-8-sig"))
    servers = value.get("mcp_servers", {})
    if not isinstance(servers, dict):
        raise ValueError("Invalid MCP server table")
    return servers


def _runtime(root: Path, cache: dict) -> dict:
    root = transaction.safe(root)
    if not root.is_absolute() or root.resolve(strict=True) != root:
        raise ValueError("Runtime is not a canonical absolute directory")
    key = str(root)
    if key not in cache:
        available = resolve_runtime(root)
        if not available["available"]:
            raise ValueError("Native executable is unavailable")
        # A source checkout is identified honestly; only a sealed closure earns
        # a verified runtime identity. Never infer a version from a directory name.
        if (root / "CONTEXT_RUNTIME.json").exists():
            cache[key] = {"status": "sealed_verified", **verify(root)}
        else:
            cache[key] = {
                "status": "source_checkout_unsealed",
                "root": key,
                "runtime_id": None,
                "verified": False,
            }
    return cache[key]


def _native_binding(route: dict, repo: Path, cache: dict) -> dict:
    if not isinstance(route, dict) or route.get("enabled") is False:
        raise ValueError("Native registration is absent or disabled")
    env = route.get("env")
    if (
        not isinstance(env, dict)
        or env.get("ANISGUARD_REPO_ROOT") != str(repo)
        or route.get("cwd", str(repo)) != str(repo)
        or route.get("args") != ["mcp"]
    ):
        raise ValueError("Native registration does not bind this exact repository")
    binary = Path(route.get("command", ""))
    if not binary.is_absolute() or binary.name != "gem-core":
        raise ValueError("Native registration is not an absolute gem-core command")
    transaction.safe(binary)
    if env.get("ANISGUARD_RUNTIME_ROOT") is not None:
        command_root, env_root = _native_binding_roots(route, repo_root=repo)
        if command_root != env_root:
            raise ValueError("Native command and runtime environment bindings differ")
    if any(
        not isinstance(key, str)
        or re.fullmatch(r"[A-Z][A-Z0-9_]{0,63}", key) is None
        or not isinstance(value, str)
        or not value
        or "\x00" in value
        or len(value) > 8192
        for key, value in env.items()
    ):
        raise ValueError("Invalid registered native environment")
    if env.get("ANISGUARD_HELA_MODE", "read_only") not in {"off", "read_only", "learn"}:
        raise ValueError("Invalid registered native learning mode")
    runtime = _runtime(binary.parent, cache)
    return {
        **runtime,
        "command": str(binary),
        "repo_scope": str(repo),
        "probe_environment": {
            key: value for key, value in env.items() if key in NATIVE_ENVIRONMENT_KEYS
        },
        "unreproduced_environment_keys": sorted(set(env) - NATIVE_ENVIRONMENT_KEYS),
    }


def _controller_binding(route: dict, repo: Path, cache: dict) -> dict:
    if not isinstance(route, dict) or route.get("enabled") is False:
        raise ValueError("Controller registration is absent or disabled")
    args = route.get("args")
    if (
        not isinstance(args, list)
        or len(args) != 5
        or not all(isinstance(a, str) for a in args)
    ):
        raise ValueError("Controller arguments do not match the scoped route")
    script = Path(args[0])
    if (
        not script.is_absolute()
        or script.name != "context_controller_host.py"
        or args[1:]
        != ["--repo", str(repo), "--native", str(script.parent / "gem-core")]
        or route.get("cwd", str(repo)) != str(repo)
    ):
        raise ValueError("Controller registration does not bind this exact repository")
    if not isinstance(route.get("command"), str) or not route["command"]:
        raise ValueError("Controller interpreter is missing")
    env = route.get("env", {})
    if not isinstance(env, dict) or env.get("ANISGUARD_REPO_ROOT", str(repo)) != str(
        repo
    ):
        raise ValueError("Controller environment has a foreign repository binding")
    interpreter = shutil.which(
        route["command"], path=env.get("PATH", os.environ.get("PATH", os.defpath))
    )
    if (
        interpreter is None
        or not Path(interpreter).is_file()
        or not os.access(interpreter, os.X_OK)
    ):
        raise ValueError("Controller interpreter is unavailable or not executable")
    runtime = _runtime(script.parent, cache)
    transaction.safe(script)
    if not script.is_file():
        raise ValueError("Controller source is missing")
    return {
        **runtime,
        "script": str(script),
        "interpreter": str(Path(interpreter).resolve()),
        "native": str(script.parent / "gem-core"),
        "protocol": "not_probed",
        "repo_scope": str(repo),
    }


def _startup_hook_candidates(hooks: list) -> list[list[str]]:
    candidates = []
    for group in hooks:
        if not isinstance(group, dict) or not isinstance(group.get("hooks"), list):
            raise ValueError("Invalid startup hook group")
        for entry in group["hooks"]:
            if not isinstance(entry, dict) or entry.get("type") != "command":
                continue
            command = entry.get("command")
            if not isinstance(command, str):
                continue
            argv = shlex.split(command)
            # Parse only the known launcher shape. Never execute a config shell.
            if len(argv) >= 14 and Path(argv[6]).name == "ordinary_chat_context.py":
                candidates.append(argv)
    return candidates


def _startup_hook(repo: Path, cache: dict) -> dict:
    data = json.loads(
        _read(repo / ".codex/hooks.json", MAX_CONFIG_BYTES),
        object_pairs_hook=transaction.unique_object,
    )
    if not isinstance(data, dict) or not isinstance(data.get("hooks"), dict):
        raise ValueError("Invalid startup hook object")
    hooks = data["hooks"].get("UserPromptSubmit", [])
    if not isinstance(hooks, list):
        raise ValueError("Invalid UserPromptSubmit hooks")
    candidates = _startup_hook_candidates(hooks)
    if len(candidates) != 1:
        raise ValueError("One hash-bound ordinary-work startup hook is required")
    argv = candidates[0]
    runtime = _runtime(Path(argv[12]), cache)
    if argv != hook_argv(Path(runtime["root"]), repo, "codex"):
        raise ValueError("Startup hook command or frozen hashes do not match")
    return {
        **runtime,
        "status": "configured_verified",
        "protocol": "not_probed",
        "repo_scope": str(repo),
    }


def _probe_native(
    binary: str,
    repo: Path,
    timeout: float,
    current_request: str,
    *,
    environment: dict | None = None,
) -> dict:
    arguments = {
        "repo_scope": str(repo),
        "current_request": current_request,
        "response_mode": "compact",
    }
    conversation = os.environ.get("CODEX_THREAD_ID")
    if conversation:
        arguments["current_conversation_id"] = conversation
    probe_environment = dict(environment or {})
    registered_mode = probe_environment.get("ANISGUARD_HELA_MODE", "unspecified")
    probe_mode = "off" if registered_mode == "off" else "read_only"
    probe_environment["ANISGUARD_HELA_MODE"] = probe_mode
    with _StdioMCP(
        [binary, "mcp"], repo, time.monotonic() + timeout, environment=probe_environment
    ) as connection:
        initialized = connection._request(
            "initialize",
            {
                "protocolVersion": MCP_PROTOCOL,
                "capabilities": {},
                "clientInfo": {"name": "anisguard-connection-check", "version": "1"},
            },
        )
        info = initialized.get("serverInfo")
        capabilities = initialized.get("capabilities")
        if (
            initialized.get("protocolVersion") != MCP_PROTOCOL
            or not isinstance(info, dict)
            or info.get("name") != "anisguard-memory"
            or not isinstance(info.get("version"), str)
            or not info["version"]
            or not isinstance(capabilities, dict)
            or not isinstance(capabilities.get("tools"), dict)
        ):
            raise ValueError("Native MCP initialize contract was not acknowledged")
        experimental = capabilities.get("experimental")
        identity = (
            experimental.get("anisguard") if isinstance(experimental, dict) else None
        )
        if not isinstance(identity, dict) or identity.get("bound_repository") != str(
            repo
        ):
            raise ValueError(
                "Native initialization did not acknowledge the exact repository"
            )
        connection._request("notifications/initialized")
        session = connection.call("begin_session", arguments)
    server = session.get("server")
    if (
        not isinstance(server, dict)
        or server.get("name") != "anisguard-memory"
        or server.get("bound_repository") != str(repo)
    ):
        raise ValueError("Native session did not acknowledge the exact repository")
    # Do not print retrieved conversations, raw source, or private memory here.
    memory = session.get("memory", {})
    history = session.get("conversation_context", {})
    foundation = session.get("project_genesis")
    try:
        if (
            not isinstance(foundation, dict)
            or foundation.get("repo_scope") != str(repo)
            or foundation.get("relative_path") != ".agents/memory/project_genesis.md"
            or foundation.get("status") not in {"available", "missing", "unavailable"}
        ):
            raise ValueError("Invalid native foundation scope or status")
        if foundation["status"] == "available":
            text = foundation.get("text")
            raw = text.encode("utf-8") if isinstance(text, str) else None
            if (
                raw is None
                or not raw.strip()
                or len(raw) > 2500
                or type(foundation.get("utf8_bytes")) is not int
                or foundation["utf8_bytes"] != len(raw)
                or foundation.get("sha256") != hashlib.sha256(raw).hexdigest()
                or foundation.get("automatic_rotation") is not False
            ):
                raise ValueError("Invalid native foundation bytes")
        elif "text" in foundation or "sha256" in foundation:
            raise ValueError("Unavailable native foundation included content")
        foundation = {
            key: value
            for key, value in foundation.items()
            if key
            in {
                "status",
                "repo_scope",
                "relative_path",
                "sha256",
                "utf8_bytes",
                "automatic_rotation",
            }
        }
    except (ValueError, UnicodeError):
        foundation = {
            "status": "unavailable",
            "reason": "native_foundation_invalid_or_not_provided",
        }
    return {
        "status": "protocol_responsive",
        "project_genesis": foundation,
        "server": {
            key: server.get(key)
            for key in ("name", "version", "implementation", "bound_repository")
        },
        "memory_state": memory.get("state") if isinstance(memory, dict) else None,
        "conversation_context_status": history.get("status")
        if isinstance(history, dict)
        else None,
        "process": "fresh_owned_process_closed",
        "probe_hela_mode": probe_mode,
        "registered_hela_mode": registered_mode,
        "registered_process_settings": "namespace_reproduced_with_read_only_mode_qualification",
        "reproduced_environment_keys": sorted(probe_environment),
        "current_client_loaded": None,
    }


def _record_connection_failure(
    checks: dict, failures: list[str], key: str, label: str, error: Exception
) -> None:
    # Parser and subprocess exceptions can contain configuration text. Report
    # the failed phase and error type, never arbitrary config or tool content.
    message = f"{label} ({type(error).__name__})"
    failures.append(message)
    checks[key] = {"status": "error", "error": message}


def _check_registrations(
    repo: Path, home: Path, checks: dict, failures: list[str]
) -> dict | None:
    cache: dict = {}
    native = None
    try:
        workspace = _config(repo / ".codex/config.toml")
        global_config = _config(home / ".codex/config.toml")
        native_route = workspace.get("anisguard", global_config.get("anisguard"))
        native = _native_binding(native_route, repo, cache)
        checks["runtime_registration"] = {
            **{
                key: value
                for key, value in native.items()
                if key != "probe_environment"
            },
            "status": "configured_verified",
            "config_scope": "workspace" if "anisguard" in workspace else "global",
        }
        if native["unreproduced_environment_keys"]:
            failures.append(
                "Unsupported native environment keys: "
                + ", ".join(native["unreproduced_environment_keys"])
            )
    except (OSError, ValueError, TypeError, KeyError) as error:
        workspace = {}
        _record_connection_failure(
            checks,
            failures,
            "runtime_registration",
            "Native registration validation failed",
            error,
        )

    try:
        controller = _controller_binding(
            workspace.get("anisguard-experimental-controller-host"), repo, cache
        )
        checks["controller_registration"] = controller
        if native and controller["native"] != native["command"]:
            failures.append(
                "Controller binding differs from the configured native executable"
            )
    except (OSError, ValueError, TypeError, KeyError) as error:
        _record_connection_failure(
            checks,
            failures,
            "controller_registration",
            "Controller binding validation failed",
            error,
        )

    try:
        hook = _startup_hook(repo, cache)
        checks["startup_hook"] = hook
        if native and hook["root"] != native["root"]:
            failures.append(
                "Startup-hook binding differs from the configured native runtime"
            )
    except (OSError, ValueError, TypeError, KeyError, AttributeError) as error:
        _record_connection_failure(
            checks,
            failures,
            "startup_hook",
            "Startup-hook binding validation failed",
            error,
        )
    return native


def _check_native_engine(
    native: dict | None,
    repo: Path,
    timeout: float,
    current_request: str,
    checks: dict,
    failures: list[str],
) -> bool:
    protocol_connected = False
    if native:
        try:
            checks["gem_core_engine"] = _probe_native(
                native["command"],
                repo,
                timeout,
                current_request,
                environment=native["probe_environment"],
            )
            protocol_connected = True
            if checks["gem_core_engine"]["memory_state"] != "healthy":
                failures.append("Native repository memory is not healthy")
        except (
            OSError,
            ValueError,
            TypeError,
            KeyError,
            RuntimeError,
            TimeoutError,
        ) as error:
            _record_connection_failure(
                checks,
                failures,
                "gem_core_engine",
                "Fresh native MCP initialize/begin_session failed",
                error,
            )
    else:
        checks["gem_core_engine"] = {
            "status": "not_probed",
            "reason": "No valid exact-repository native registration",
        }
    return protocol_connected


def _ledger_status(repo: Path) -> dict:
    ledger_path = repo / "capability_ledger.json"
    if not ledger_path.exists() and not ledger_path.is_symlink():
        return {"status": "not_present_optional"}
    ledger = json.loads(
        _read(ledger_path, MAX_LEDGER_BYTES),
        object_pairs_hook=transaction.unique_object,
    )
    if not isinstance(ledger, dict):
        raise ValueError("Invalid canonical ledger object")
    tasks = ledger["tasks"]
    if not isinstance(tasks, list) or not all(isinstance(task, dict) for task in tasks):
        raise ValueError("Invalid ledger task list")
    programme = ledger.get("completion_programme")
    if programme is None:
        return {
            "status": "readable_public_profile",
            "total_tasks": len(tasks),
        }
    if not isinstance(programme, dict):
        raise ValueError("Canonical completion programme is invalid")
    active = programme.get("current_task")
    matching = [task for task in tasks if task.get("id") == active]
    if len(matching) != 1:
        raise ValueError("Canonical current task is missing or ambiguous")
    return {
        "status": "readable",
        "total_tasks": len(tasks),
        "active_task": f"{active} ({matching[0].get('state', 'unknown')})",
    }


def check_anisguard_connection(
    repo_path: Path,
    *,
    home: Path | None = None,
    timeout: float = 12.0,
    current_request: str = "Verify the AnisGuard connection for this repository.",
) -> dict[str, Any]:
    started = time.perf_counter()
    checks: dict[str, Any] = {}
    failures: list[str] = []
    warnings: list[str] = []

    try:
        repo = transaction.safe(repo_path)
        if (
            not repo.is_absolute()
            or repo.resolve(strict=True) != repo
            or not repo.is_dir()
        ):
            raise ValueError("Use the canonical existing repository directory")
        if (
            not 0 < timeout <= 30
            or not isinstance(current_request, str)
            or not 0 < len(current_request) <= 12000
        ):
            raise ValueError("Invalid handshake timeout or request")
        home = transaction.safe(home or Path.home())
    except (OSError, ValueError, TypeError) as error:
        _record_connection_failure(
            checks, failures, "scope", "Repository scope validation failed", error
        )
        return {
            "connected": False,
            "protocol_connected": False,
            "repo_scope": str(repo_path),
            "latency_ms": round((time.perf_counter() - started) * 1000, 2),
            "checks": checks,
            "failures": failures,
            "warnings": warnings,
        }

    native = _check_registrations(repo, home, checks, failures)
    protocol_connected = _check_native_engine(
        native, repo, timeout, current_request, checks, failures
    )

    foundation = checks.get("gem_core_engine", {}).get(
        "project_genesis", {"status": "not_probed"}
    )
    checks["genesis_tier"] = {
        **foundation,
        "native_delivery": "fresh_native_response"
        if "project_genesis" in checks.get("gem_core_engine", {})
        else "not_probed",
    }
    if foundation.get("status") != "available":
        failures.append("Native repository Genesis foundation is unavailable")

    # The Library is optional. Presence is metadata, not graph health or native
    # retrieval proof; do not open SQLite in a way that creates a missing DB.
    try:
        library = storage_layout(repo).path(".agents/library/repository.sqlite3")
        checks["repository_library"] = {
            "status": "present_optional_unprobed"
            if library.is_file()
            else "not_built_optional",
            "required_for_native_connection": False,
            "native_source_fallback": "not_probed",
        }
    except (OSError, ValueError) as error:
        checks["repository_library"] = {
            "status": "unavailable_optional",
            "error_type": type(error).__name__,
        }
        warnings.append("Optional Repository Library metadata could not be inspected")

    try:
        checks["ledger"] = _ledger_status(repo)
    except (OSError, ValueError, TypeError, KeyError) as error:
        _record_connection_failure(
            checks, failures, "ledger", "Canonical task ledger validation failed", error
        )

    checks["current_client"] = {
        "status": "unverified",
        "reason": "A fresh command-owned process does not prove this chat loaded its configured runtime",
    }
    checks["protection_shields"] = {
        "status": "not_probed",
        "reason": "This handshake does not establish protection-shield enforcement or offline portability",
    }
    if native and not native["verified"]:
        warnings.append(
            "Native runtime is an unsealed source checkout; closure integrity is unverified"
        )
    return {
        "connected": protocol_connected and not failures,
        "protocol_connected": protocol_connected,
        "repo_scope": str(repo),
        "latency_ms": round((time.perf_counter() - started) * 1000, 2),
        "checks": checks,
        "failures": failures,
        "warnings": warnings,
    }


def print_connection_banner(result: dict[str, Any]) -> None:
    print("\n" + "=" * 70)
    if result["connected"]:
        print("ANISGUARD: FRESH NATIVE MCP CONNECTION VERIFIED")
    elif result["protocol_connected"]:
        print("ANISGUARD: NATIVE RESPONDED; CONNECTION CHECK FAILED")
    else:
        print("ANISGUARD CONNECTION FAILED: NATIVE MCP NOT VERIFIED")
    print(f"Repository: {result['repo_scope']}")
    print(f"Handshake elapsed: {result['latency_ms']} ms")
    for name, check in result["checks"].items():
        print(f"  {name.replace('_', ' ')}: {check['status']}")
        if check.get("root"):
            print(f"    configured runtime: {check['root']}")
        if check.get("memory_state"):
            print(f"    native memory state: {check['memory_state']}")
        if check.get("probe_hela_mode"):
            print(
                f"    probe mode: {check['probe_hela_mode']} (registered mode: {check['registered_hela_mode']}); namespace settings reproduced"
            )
        if name == "ledger" and check.get("active_task"):
            print(f"    current task: {check['active_task']}")
    for failure in result["failures"]:
        print(f"  FAILED: {failure}")
    for warning in result["warnings"]:
        print(f"  NOTE: {warning}")
    print("Current client loading, protection enforcement and portability: unverified.")
    print("=" * 70 + "\n")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--json", action="store_true", help="Output a bounded status receipt"
    )
    parser.add_argument(
        "--repo",
        type=Path,
        default=Path.cwd(),
        help="Exact active repository (default: current directory)",
    )
    parser.add_argument(
        "--current-request",
        default="Verify the AnisGuard connection for this repository.",
    )
    args = parser.parse_args()
    result = check_anisguard_connection(args.repo, current_request=args.current_request)
    print(json.dumps(result, indent=2)) if args.json else print_connection_banner(
        result
    )
    raise SystemExit(0 if result["connected"] else 1)


if __name__ == "__main__":
    main()
