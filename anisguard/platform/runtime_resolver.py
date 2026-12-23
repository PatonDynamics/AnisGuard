"""Previewable, reversible repository-local MCP client adapters.

This module never searches for repositories and never writes home configuration.
Callers must supply each repository explicitly after showing it in the UI.
"""

from __future__ import annotations

import json
import os
import re
import shlex
import sys
from pathlib import Path

import tomllib

from anisguard.core import workflow_profiles
from anisguard.core.storage_layout import state_path, storage_layout
from anisguard.platform import deployment_transaction as transaction
from anisguard.platform import hook_harnesses
from anisguard_contract import PRODUCT_VERSION

MANAGED_BEGIN = "# BEGIN ANISGUARD MANAGED MCP"
MANAGED_END = "# END ANISGUARD MANAGED MCP"
SUPPORTED_CLIENTS = ("antigravity", "codex", "claude")


def resolve_runtime(runtime_root: str | Path) -> dict:
    """Resolve a packaged native runtime without accepting arbitrary commands."""
    root = Path(runtime_root).resolve()
    executable = root / ("gem-core.exe" if os.name == "nt" else "gem-core")
    if not executable.is_file():
        return {"available": False, "reason": f"native runtime missing: {executable}"}
    if os.name != "nt" and not os.access(executable, os.X_OK):
        return {
            "available": False,
            "reason": f"native runtime is not executable: {executable}",
        }
    return {"available": True, "command": str(executable), "runtime_root": str(root)}


def _index_path(repo: Path, client: str) -> str:
    names = {
        "antigravity": "anisguard-antigravity-index.bin",
        "codex": "anisguard-codex-index.bin",
        "claude": hook_harnesses.CLAUDE_INDEX,
    }
    return str(state_path(repo, Path(".agents") / names[client]))


def _hela_state_path(repo: Path) -> str:
    return str(state_path(repo, ".agents/anisguard-hela-state-v2.txt"))


def _antigravity_payload(
    repo: Path,
    command: str,
    global_memory_root: str | None,
    hela_process_mode: str,
) -> dict:
    env = {
        "ANISGUARD_REPO_ROOT": str(repo),
        "GEM_CORE_INDEX_PATH": _index_path(repo, "antigravity"),
        "ANISGUARD_HELA_STATE_PATH": _hela_state_path(repo),
        "ANISGUARD_HELA_MODE": hela_process_mode,
        "ANISGUARD_HELA_RETENTION_PROFILE": "long_rotation",
    }
    if storage_layout(repo).explicit:
        env["ANISGUARD_STATE_ROOT"] = str(storage_layout(repo).state_root)
    if global_memory_root:
        env["ANISGUARD_GLOBAL_MEMORY_ROOT"] = global_memory_root
    return {
        "command": command,
        "args": ["mcp"],
        "cwd": str(repo),
        "env": env,
        "timeoutSeconds": 30,
    }


def _codex_block(
    repo: Path,
    command: str,
    global_memory_root: str | None,
    hela_process_mode: str,
) -> str:
    env = {
        "ANISGUARD_REPO_ROOT": str(repo),
        "GEM_CORE_INDEX_PATH": _index_path(repo, "codex"),
        "ANISGUARD_HELA_STATE_PATH": _hela_state_path(repo),
        "ANISGUARD_HELA_MODE": hela_process_mode,
        "ANISGUARD_HELA_RETENTION_PROFILE": "long_rotation",
    }
    if storage_layout(repo).explicit:
        env["ANISGUARD_STATE_ROOT"] = str(storage_layout(repo).state_root)
    if global_memory_root:
        env["ANISGUARD_GLOBAL_MEMORY_ROOT"] = global_memory_root

    def escaped(value: str) -> str:
        return value.replace("\\", "\\\\").replace('"', '\\"')

    env_toml = ", ".join(f'{key} = "{escaped(value)}"' for key, value in env.items())
    return (
        f"{MANAGED_BEGIN}\n[mcp_servers.anisguard]\n"
        f'command = "{escaped(command)}"\nargs = ["mcp"]\n'
        f'cwd = "{escaped(str(repo))}"\nenv = {{ {env_toml} }}\n'
        "tool_timeout_sec = 30\n"
        f"{MANAGED_END}\n"
    )


def claude_environment(
    repo: Path, global_memory_root: str | None, hela_process_mode: str
) -> dict[str, str]:
    """Return the memory settings shared by Claude Code's server and startup hook."""
    env = {
        "GEM_CORE_INDEX_PATH": _index_path(repo, "claude"),
        "ANISGUARD_HELA_STATE_PATH": _hela_state_path(repo),
        "ANISGUARD_HELA_MODE": hela_process_mode,
        "ANISGUARD_HELA_RETENTION_PROFILE": "long_rotation",
    }
    if storage_layout(repo).explicit:
        env["ANISGUARD_STATE_ROOT"] = str(storage_layout(repo).state_root)
    if global_memory_root:
        env["ANISGUARD_GLOBAL_MEMORY_ROOT"] = global_memory_root
    return env


def _claude_payload(repo: Path, runtime: dict, env: dict[str, str]) -> dict:
    return {
        "type": "stdio",
        "command": runtime["command"],
        "args": ["mcp"],
        "env": {
            "ANISGUARD_REPO_ROOT": str(repo),
            "ANISGUARD_RUNTIME_ROOT": runtime["runtime_root"],
            **env,
        },
    }


CLAUDE_ENVIRONMENT = (
    "ANISGUARD_REPO_ROOT",
    "ANISGUARD_RUNTIME_ROOT",
    "GEM_CORE_INDEX_PATH",
    "ANISGUARD_HELA_STATE_PATH",
    "ANISGUARD_HELA_MODE",
    "ANISGUARD_HELA_RETENTION_PROFILE",
    "ANISGUARD_STATE_ROOT",
    "ANISGUARD_GLOBAL_MEMORY_ROOT",
)


def _keep_owner_additions(existing: dict, payload: dict) -> dict:
    """Update the values AnisGuard writes and keep any the owner added."""
    added = {
        name: value
        for name, value in existing.get("env", {}).items()
        if name not in CLAUDE_ENVIRONMENT
    }
    return {**existing, **payload, "env": {**added, **payload["env"]}}


def _claude_startup_command(
    repo: Path, runtime_root: Path, env: dict[str, str]
) -> str | None:
    """Return the sealed startup command, or None when this runtime has none."""
    from scripts.prepare_context_runtime import hook_argv

    try:
        argv = hook_argv(runtime_root, repo, "claude_code")
    except (ValueError, OSError, KeyError):
        # silent-fallback-allow: portable, older and non-Linux runtimes have no
        # sealed Claude hook; claude_hook_support reports that in the preview.
        return None
    return shlex.join(["env", *(f"{k}={v}" for k, v in env.items()), *argv])


def claude_hook_support(runtime: dict) -> str:
    """Name the Claude Code hooks this runtime can install."""
    root = Path(runtime["runtime_root"])
    capture = root / "scripts/hook_capture.py"
    if (
        not sys.platform.startswith("linux")
        or not capture.is_file()
        or hook_harnesses.CLAUDE_CAPTURE.encode() not in capture.read_bytes()
    ):
        return "memory_server_only"
    if _claude_startup_command(root, root, {}) is None:
        return "capture_and_compaction"
    return "startup_context_capture_and_compaction"


def render_claude_settings(
    repo: Path, runtime: dict, env: dict[str, str], settings: dict
) -> dict | None:
    """Merge the hooks this runtime supports, or return None for no change."""
    if claude_hook_support(runtime) == "memory_server_only":
        # Hooks left by a fuller runtime would keep running that runtime.
        remaining = hook_harnesses.merge_claude_hooks(settings, {}, repo)
        return None if remaining == settings else remaining
    root = Path(runtime["runtime_root"])
    startup = _claude_startup_command(repo, root, env)
    rendered = hook_harnesses.render_harness_hooks(
        "claude_code", repo, root, startup_command=startup or ""
    )
    if startup is None:
        for event in hook_harnesses.HOOK_HARNESSES["claude_code"].startup_events:
            rendered["hooks"].pop(event)
    return hook_harnesses.merge_claude_hooks(settings, rendered, repo)


RECOVERY = ".anisguard-runtime-recovery"
OPERATION = "runtime_client_files"
CLAUDE_SETTINGS = ".claude/settings.local.json"
TARGETS = {
    "antigravity": ".agents/mcp_config.json",
    "codex": ".codex/config.toml",
    "claude": ".mcp.json",
}
CLIENT_FILES = {
    client: (target, CLAUDE_SETTINGS) if client == "claude" else (target,)
    for client, target in TARGETS.items()
}


def source_identity(runtime):
    names = [
        "anisguard/platform/runtime_resolver.py",
        "anisguard/platform/deployment_transaction.py",
        "anisguard/platform/hook_harnesses.py",
        "anisguard/core/workflow_profiles.py",
        "server.py",
        "workflow_contract.json",
        "gem-core",
        "gem-core.exe",
    ]
    return {name: transaction.snapshot(Path(runtime) / name)[0] for name in names}


def _render_codex(text, block):
    # A marker in a multiline TOML string is data, not ownership evidence.
    if any(marker in text for marker in (MANAGED_BEGIN, MANAGED_END)):
        if chr(34) * 3 in text or chr(39) * 3 in text:
            raise ValueError("Multiline TOML and managed markers require manual review")
        begin, end = text.find(MANAGED_BEGIN), text.find(MANAGED_END)
        if (
            text.count(MANAGED_BEGIN) != 1
            or text.count(MANAGED_END) != 1
            or begin > end
        ):
            raise ValueError("Ambiguous managed MCP markers; manual review required")
        pattern = (
            r"(?m)^"
            + re.escape(MANAGED_BEGIN)
            + r"\r?$[\s\S]*?^"
            + re.escape(MANAGED_END)
            + r"\r?$(?:\n)?"
        )
        outside, count = re.subn(pattern, "", text)
        if count != 1:
            raise ValueError("Managed markers must occupy complete lines")
        if "anisguard" in outside.lower():
            raise ValueError("Unmanaged Codex anisguard entry requires manual review")
        updated = re.sub(pattern, lambda _: block, text)
    else:
        if "anisguard" in text.lower():
            raise ValueError("Unmanaged Codex anisguard entry requires manual review")
        updated = text + ("\n" if text and not text.endswith("\n") else "") + block
    tomllib.loads(updated)
    return updated


def _json_object(text, before):
    data = (
        json.loads(text, object_pairs_hook=transaction.unique_object)
        if before is not None
        else {}
    )
    if not isinstance(data, dict):
        raise ValueError("Client configuration must contain an object")
    return data


def _render_claude(repo, runtime, env, before, name):
    data = _json_object((before or b"").decode("utf-8-sig"), before)
    if name == CLAUDE_SETTINGS:
        data = render_claude_settings(repo, runtime, env, data)
        if data is None:
            return None
    else:
        servers = data.setdefault("mcpServers", {})
        if not isinstance(servers, dict):
            raise ValueError("MCP configuration and mcpServers must contain objects")
        existing = servers.get("anisguard-memory")
        if existing is not None and not hook_harnesses.is_managed_claude_server(
            existing, repo
        ):
            raise ValueError("Unmanaged anisguard-memory entry requires manual review")
        servers["anisguard-memory"] = _keep_owner_additions(
            existing or {}, _claude_payload(repo, runtime, env)
        )
    # Claude Code users edit these files, so their key order is kept.
    return (json.dumps(data, indent=2, ensure_ascii=False) + "\n").encode()


def _render_client(repo, client, runtime, global_root, before, name):
    mode = workflow_profiles.repository_hela_process_mode(str(repo))
    if client == "claude":
        env = claude_environment(repo, global_root, mode)
        return _render_claude(repo, runtime, env, before, name)
    text = (before or b"").decode("utf-8-sig")
    if client == "codex":
        tomllib.loads(text)
        return _render_codex(
            text, _codex_block(repo, runtime["command"], global_root, mode)
        ).encode()
    data = (
        json.loads(text, object_pairs_hook=transaction.unique_object)
        if before is not None
        else {}
    )
    if not isinstance(data, dict) or not isinstance(data.get("mcpServers", {}), dict):
        raise ValueError("MCP configuration and mcpServers must contain objects")
    data.setdefault("mcpServers", {})["anisguard-memory"] = _antigravity_payload(
        repo, runtime["command"], global_root, mode
    )
    return (json.dumps(data, indent=2, sort_keys=True) + "\n").encode()


def _client_files(clients):
    return [(c, name) for c in sorted(set(clients)) for name in CLIENT_FILES[c]]


def prepare(root, repos, clients, runtime, global_memory_root=None):
    root = transaction.safe(root)
    repos = sorted({transaction.safe(repo) for repo in repos})
    if not repos or any(
        not p.is_dir() or (p != root and root not in p.parents) for p in repos
    ):
        raise ValueError("Select existing projects inside the reviewed target")
    if not clients or any(c not in SUPPORTED_CLIENTS for c in clients):
        raise ValueError("Select at least one supported client")
    if not runtime.get("available"):
        raise ValueError(runtime.get("reason", "Native runtime unavailable"))
    if global_memory_root is not None and not Path(global_memory_root).is_absolute():
        raise ValueError("Global memory root must be an absolute path")
    sources = source_identity(runtime["runtime_root"])
    entries = []
    for repo in repos:
        shield = state_path(repo, ".agents/shield_config.json")
        state, content = transaction.snapshot(shield)
        transaction.validate_merge(shield, content)
        entries.append(
            dict(
                path=str(shield),
                scope="dependency",
                before=state,
                after=state,
                before_bytes=content,
                after_bytes=content,
            )
        )
        for client, name in _client_files(clients):
            target = repo / name
            state, before = transaction.snapshot(target)
            after = _render_client(
                repo, client, runtime, global_memory_root, before, name
            )
            if after is None:
                continue
            if len(after) > transaction.MAX_FILE_BYTES:
                raise ValueError("Proposed client file exceeds the 8 MiB limit")
            entries.append(
                dict(
                    path=str(target),
                    scope=client,
                    before=state,
                    after={
                        "sha256": transaction.digest(after),
                        "mode": state["mode"] if state["mode"] is not None else 0o600,
                    },
                    before_bytes=before,
                    after_bytes=after,
                )
            )
    if source_identity(runtime["runtime_root"]) != sources:
        raise ValueError("Runtime source changed during preview")
    plan = dict(
        schema_version=1,
        operation=OPERATION,
        root=str(root),
        repos=[str(p) for p in repos],
        clients=sorted(set(clients)),
        runtime=runtime["runtime_root"],
        sources=sources,
        global_memory_root=global_memory_root,
        config={},
        files=entries,
    )
    identity = {
        **plan,
        "files": [
            {k: v for k, v in e.items() if not k.endswith("_bytes")} for e in entries
        ],
    }
    plan["preview_id"] = transaction.digest(transaction.encoded(identity))
    return plan


def public_preview(plan):
    result = transaction.public_preview(plan)
    result.update(
        kind="runtime",
        receipt_root=str(Path(plan["root"]) / RECOVERY),
        recovery_scope=(
            "Selected client configuration files only. "
            "No global client settings or running processes are changed."
        ),
        followups={"running_client_verified": False},
        clients=plan["clients"],
    )
    if "claude" in plan["clients"]:
        result["followups"]["claude_code_hooks"] = claude_hook_support(
            {"runtime_root": plan["runtime"]}
        )
    return result


def apply_plan(plan, expected_id):
    directory = transaction.apply(
        plan,
        expected_id,
        operation=OPERATION,
        recovery=RECOVERY,
        source_reader=source_identity,
    )
    return {
        "success": True,
        "receipt_dir": directory,
        "files_applied": True,
        "running_client_verified": False,
        "restart_required": True,
    }


def reverse_plan(root, directory, expected_id=None):
    result = transaction.reverse(
        root,
        directory,
        expected_id,
        operation=OPERATION,
        recovery=RECOVERY,
        project_files=tuple(name for names in CLIENT_FILES.values() for name in names),
        global_files=(),
    )
    result.update(
        kind="runtime",
        scope=(
            "Restore receipt-bound client files. "
            "Running clients require a fresh connection check."
        ),
        running_client_verified=False,
        restart_required=True,
    )
    return result


def preview(repo, client, runtime, global_memory_root=None):
    try:
        plan = prepare(repo, [repo], [client], runtime, global_memory_root)
        return {**public_preview(plan), "available": True}
    except (ValueError, OSError) as exc:
        return {"available": False, "reason": str(exc)}


def apply(repo, client, runtime, global_memory_root=None, *, preview_id=None):
    return apply_plan(
        prepare(repo, [repo], [client], runtime, global_memory_root), preview_id
    )


ANTIGRAVITY_PLUGIN_MANIFEST = ".agents/plugins/anisguard-workspace/plugin.json"
ANTIGRAVITY_PLUGIN_MCP = ".agents/plugins/anisguard-workspace/mcp_config.json"


def _repo_slug(repo: Path) -> str:
    slug = re.sub(r"[^a-z0-9._-]+", "-", repo.name.lower()).strip("-")
    return (slug or "repo")[:64]


def antigravity_workspace_plugin_payload(
    repo: str | Path,
    runtime: dict,
    global_memory_root: str | None = None,
    *,
    hela_process_mode: str | None = None,
    client_id: str | None = None,
    python_executable: str | None = None,
) -> dict[str, dict]:
    """Build deterministic Antigravity workspace-plugin files for one repo."""
    root = Path(repo).resolve()
    mode = hela_process_mode or workflow_profiles.repository_hela_process_mode(
        str(root)
    )
    memory_entry = _antigravity_payload(
        root, runtime["command"], global_memory_root, mode
    )
    servers: dict[str, dict] = {"memory": memory_entry}
    runtime_dir = Path(runtime["runtime_root"]).resolve()
    controller_script = runtime_dir / "context_controller_host.py"
    if controller_script.is_file():
        py_exec = str(Path(python_executable or sys.executable).resolve())
        resolved_client_id = client_id or f"antigravity:{_repo_slug(root)}"
        servers["controller"] = {
            "command": py_exec,
            "args": [
                str(controller_script),
                "--repo",
                str(root),
                "--native",
                runtime["command"],
                "--client-id",
                resolved_client_id,
            ],
            "cwd": str(root),
            "env": {
                "ANISGUARD_REPO_ROOT": str(root),
                "ANISGUARD_RUNTIME_ROOT": str(runtime_dir),
                "PYTHONDONTWRITEBYTECODE": "1",
            },
            "timeoutSeconds": 30,
        }
    manifest = {
        "name": "anisguard",
        "displayName": "AnisGuard Workspace",
        "version": PRODUCT_VERSION,
        "description": (
            "Repository-scoped AnisGuard memory and context controller MCP routes "
            "for this exact workspace."
        ),
        "author": {"name": "AnisGuard"},
        "license": "MIT",
    }
    return {
        ANTIGRAVITY_PLUGIN_MANIFEST: manifest,
        ANTIGRAVITY_PLUGIN_MCP: {"mcpServers": servers},
    }


def reverse(repo, client, *, receipt_dir=None, preview_id=None):
    if client not in SUPPORTED_CLIENTS or not receipt_dir:
        raise ValueError(
            "A verified runtime receipt is required; "
            "legacy entry removal is not restoration"
        )
    return reverse_plan(repo, receipt_dir, preview_id)
