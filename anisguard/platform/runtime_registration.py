"""Hash-bound preview and recovery for reviewed context runtime routes.

The transaction is atomic per file, not across files. A durable journal is
written before the first target mutation so an interrupted operation can be
inspected and safely resumed or reversed.
"""

from __future__ import annotations

import base64
import copy
import hashlib
import json
import os
import re
import shlex
import uuid
from contextlib import contextmanager
from pathlib import Path

import tomllib

from anisguard.core import workflow_profiles
from anisguard.platform import deployment_transaction as tx
from anisguard.platform import hook_harnesses, runtime_resolver
from anisguard.platform.preference_transaction import _locked
from scripts.prepare_context_runtime import hook_argv
from scripts.prepare_context_runtime import verify as verify_runtime
from scripts.qualify_context_runtime import REQUIRED_CHECKS

RECOVERY = Path(".codex/recovery/context-registration-v1")
MAX_CONFIG_BYTES = 2 * 1024 * 1024
MAX_PREVIEW_BYTES = 16 * 1024 * 1024
MAX_RECEIPT_BYTES = 2 * 1024 * 1024
MAX_EVIDENCE_FILES = 256
TARGET_IDS = ("workspace_codex_config", "global_codex_config", "vscode_mcp_config")
ANTIGRAVITY_GLOBAL_ID = "antigravity_global_mcp"
WORKSPACE_ANTIGRAVITY_ID = "workspace_antigravity_mcp"
WORKSPACE_PLUGIN_MANIFEST_ID = "antigravity_workspace_plugin_manifest"
WORKSPACE_PLUGIN_MCP_ID = "antigravity_workspace_plugin_mcp"
WORKSPACE_ANTIGRAVITY_HOOKS_ID = "workspace_antigravity_hooks"
WORKSPACE_CODEX_HOOKS_ID = "workspace_codex_hooks"
WORKSPACE_CLAUDE_MCP_ID = "workspace_claude_mcp"
WORKSPACE_CLAUDE_HOOKS_ID = "workspace_claude_hooks"
UNIFIED_OPTIONAL_IDS = (
    ANTIGRAVITY_GLOBAL_ID,
    WORKSPACE_ANTIGRAVITY_ID,
    WORKSPACE_PLUGIN_MANIFEST_ID,
    WORKSPACE_PLUGIN_MCP_ID,
    WORKSPACE_ANTIGRAVITY_HOOKS_ID,
    WORKSPACE_CODEX_HOOKS_ID,
    WORKSPACE_CLAUDE_MCP_ID,
    WORKSPACE_CLAUDE_HOOKS_ID,
)


def sha(data: bytes | None) -> str | None:
    return hashlib.sha256(data).hexdigest() if data is not None else None


def _json(data: bytes):
    return json.loads(data.decode("utf-8-sig"), object_pairs_hook=tx.unique_object)


def _durable_atomic(path: Path, content: bytes, mode: int = 0o600, *, pre_replace=None):
    """Atomic replacement plus directory-entry durability where supported."""
    tx.atomic(path, content, mode, pre_replace=pre_replace)
    directory = tx.safe(path).parent
    flags = os.O_RDONLY | getattr(os, "O_DIRECTORY", 0)
    fd = os.open(directory, flags)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def _fsync_directory(path: Path) -> None:
    fd = os.open(tx.safe(path), os.O_RDONLY | getattr(os, "O_DIRECTORY", 0))
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def _bounded_read(
    path: Path, limit: int, *, private: bool = False
) -> tuple[dict, bytes]:
    state, data = tx.snapshot(path)
    if data is None or len(data) > limit:
        raise ValueError(f"Bounded file missing or too large: {path}")
    if private and state["mode"] & 0o077:
        raise ValueError(f"Private recovery file permissions are too broad: {path}")
    return state, data


@contextmanager
def _transaction_lock(home: Path):
    """Serialize the complete registration lifecycle across threads/processes."""
    # All modes share the stable lock. The global config itself is checked
    # when it is a selected target, including before every apply or reverse.
    with _locked(home / ".codex/config.toml", validate_target=False):
        yield


def _trusted_home(home: Path | None) -> Path:
    actual = tx.safe(home or Path.home()).resolve(strict=True)
    return actual


def _safe_config(path: Path) -> tuple[dict, bytes, int]:
    path = tx.safe(path)
    state, data = tx.snapshot(path)
    if data is None or len(data) > MAX_CONFIG_BYTES:
        raise ValueError(
            f"Registration config must be an existing file under 2 MiB: {path}"
        )
    if state["mode"] is None or not state["mode"] & 0o222:
        raise ValueError(
            f"Read-only registration target requires manual review: {path}"
        )
    return state, data, state["mode"]


def _manifest(runtime: Path) -> tuple[dict, str, str]:
    runtime = tx.safe(runtime).resolve(strict=True)
    verified = verify_runtime(runtime)
    manifest_path = tx.safe(runtime / "CONTEXT_RUNTIME.json")
    manifest_bytes = manifest_path.read_bytes()
    manifest = _json(manifest_bytes)
    if not isinstance(manifest, dict) or verified.get("runtime_id") != manifest.get(
        "runtime_id"
    ):
        raise ValueError("Canonical runtime verification disagrees with manifest")
    native = tx.safe(runtime / "gem-core")
    if not native.is_file() or not os.access(native, os.X_OK):
        raise ValueError("Candidate native engine is missing or not executable")
    return manifest, sha(manifest_bytes), sha(native.read_bytes())


def _qualification(
    receipt_path: Path,
    *,
    runtime: Path,
    manifest_sha: str,
    runtime_id: str,
    native_sha: str,
    repo_scope: Path,
    caller_repo_scope: str,
    fixture_scope: str | None = None,
) -> dict:
    receipt_path = tx.safe(receipt_path)
    _, data = _bounded_read(receipt_path, MAX_RECEIPT_BYTES)
    receipt = _json(data)
    if not isinstance(receipt, dict):
        raise ValueError("Malformed qualification receipt")
    required = {
        "schema_version": 1,
        "kind": "context_runtime_qualification",
        "success": True,
        "runtime_root": str(runtime.resolve(strict=True)),
        "runtime_id": runtime_id,
        "manifest_sha256": manifest_sha,
        "native_sha256": native_sha,
        "caller_repo_scope": caller_repo_scope,
    }
    for key, value in required.items():
        if receipt.get(key) != value:
            raise ValueError(f"Qualification receipt {key} mismatch")
    fixture = receipt.get("repo_scope")
    expected_fixture = tx.safe(receipt_path.parent / "fixture/repo").resolve(
        strict=True
    )
    if fixture != str(expected_fixture) or fixture == caller_repo_scope:
        raise ValueError(
            "Qualification receipt is not bound to its private fixture repository"
        )
    if fixture_scope is not None and fixture != fixture_scope:
        raise ValueError("Qualification fixture repository scope changed")
    checks = receipt.get("checks")
    if (
        not isinstance(checks, dict)
        or set(checks) != set(REQUIRED_CHECKS)
        or any(
            type(checks.get(key)) is not bool or checks[key] is not True
            for key in REQUIRED_CHECKS
        )
    ):
        raise ValueError(
            "Qualification receipt does not contain the exact passing check set"
        )
    command = receipt.get("command")
    expected_tail = [
        str(runtime.resolve() / "context_controller_host.py"),
        "--repo",
        fixture,
        "--native",
        str(runtime.resolve() / "gem-core"),
    ]
    if (
        not isinstance(command, list)
        or len(command) != 6
        or command[1:] != expected_tail
        or not isinstance(command[0], str)
        or not Path(command[0]).is_absolute()
        or not Path(command[0]).is_file()
        or not os.access(command[0], os.X_OK)
    ):
        raise ValueError("Qualification command does not name this candidate runtime")
    _validate_qualification_evidence(receipt_path, receipt.get("evidence"))
    result = dict(receipt)
    result["receipt_sha256"] = sha(data)
    result["receipt_path"] = str(receipt_path)
    return result


def _validate_qualification_evidence(receipt_path, evidence):
    if (
        not isinstance(evidence, list)
        or not evidence
        or len(evidence) > MAX_EVIDENCE_FILES
    ):
        raise ValueError("Qualification evidence list is missing")
    seen = set()
    for entry in evidence:
        if (
            not isinstance(entry, dict)
            or set(entry) != {"path", "sha256"}
            or not isinstance(entry.get("path"), str)
        ):
            raise ValueError("Malformed qualification evidence entry")
        rel = Path(entry["path"])
        if (
            rel.is_absolute()
            or ".." in rel.parts
            or rel.as_posix() in seen
            or not re.fullmatch(r"[a-f0-9]{64}", entry.get("sha256", ""))
        ):
            raise ValueError(
                "Qualification evidence path escapes its receipt directory"
            )
        seen.add(rel.as_posix())
        evidence_path = tx.safe(receipt_path.parent / rel)
        _, evidence_bytes = tx.snapshot(evidence_path)
        if (
            evidence_bytes is None
            or len(evidence_bytes) > MAX_CONFIG_BYTES
            or sha(evidence_bytes) != entry["sha256"]
        ):
            raise ValueError(f"Qualification evidence hash mismatch: {entry['path']}")


def _extended_route_candidates(root: Path, home: Path, runtime: Path) -> list[dict]:
    return [
        {
            "id": ANTIGRAVITY_GLOBAL_ID,
            "path": home / ".gemini/config/mcp_config.json",
            "format": "antigravity_global",
            "new_root": str(runtime),
            "optional_existing": True,
        },
        {
            "id": WORKSPACE_ANTIGRAVITY_ID,
            "path": root / ".agents/mcp_config.json",
            "format": "antigravity_workspace",
            "new_root": str(runtime),
            "optional_existing": True,
        },
        {
            "id": WORKSPACE_PLUGIN_MANIFEST_ID,
            "path": root / runtime_resolver.ANTIGRAVITY_PLUGIN_MANIFEST,
            "format": "antigravity_plugin_manifest",
            "new_root": str(runtime),
            "allow_missing": True,
        },
        {
            "id": WORKSPACE_PLUGIN_MCP_ID,
            "path": root / runtime_resolver.ANTIGRAVITY_PLUGIN_MCP,
            "format": "antigravity_plugin_mcp",
            "new_root": str(runtime),
            "allow_missing": True,
        },
        {
            "id": WORKSPACE_ANTIGRAVITY_HOOKS_ID,
            "path": root / ".agents/hooks.json",
            "format": "antigravity_hooks",
            "new_root": str(runtime),
            "optional_existing": True,
        },
        {
            "id": WORKSPACE_CODEX_HOOKS_ID,
            "path": root / ".codex/hooks.json",
            "format": "codex_hooks",
            "new_root": str(runtime),
            "optional_existing": True,
        },
        {
            "id": WORKSPACE_CLAUDE_MCP_ID,
            "path": root / runtime_resolver.TARGETS["claude"],
            "format": "claude_mcp",
            "new_root": str(runtime),
            "optional_existing": True,
        },
        {
            "id": WORKSPACE_CLAUDE_HOOKS_ID,
            "path": root / runtime_resolver.CLAUDE_SETTINGS,
            "format": "claude_hooks",
            "new_root": str(runtime),
            "optional_existing": True,
        },
    ]


def _route_paths(
    root: Path,
    home: Path,
    runtime: Path,
    *,
    workspace_controller_only: bool = False,
    unified: bool = False,
    selected_ids: tuple[str, ...] | None = None,
) -> list[dict]:
    root = root.resolve(strict=True)
    home = home.resolve(strict=True)
    # Recovery needs only the stored candidate path, even if that runtime is gone.
    # Preview and apply verify its files separately before using the candidate.
    runtime = runtime.absolute()
    routes = [
        {
            "id": TARGET_IDS[0],
            "path": root / ".codex/config.toml",
            "format": "toml",
            "table": ("mcp_servers", "anisguard-experimental-controller-host"),
            "old_tokens": ("context_controller_host.py", "gem-core"),
            "new_root": str(runtime),
        },
        {
            "id": TARGET_IDS[1],
            "path": home / ".codex/config.toml",
            "format": "toml",
            "table": ("mcp_servers", "anisguard"),
            "old_tokens": ("command", "ANISGUARD_RUNTIME_ROOT"),
            "new_root": str(runtime),
        },
        {
            "id": TARGET_IDS[2],
            "path": root / ".vscode/mcp.json",
            "format": "json",
            "table": ("servers", "anisguard-memory"),
            "old_tokens": ("command", "ANISGUARD_RUNTIME_ROOT"),
            "new_root": str(runtime),
        },
    ]
    if workspace_controller_only:
        return routes[:1]
    extended = _extended_route_candidates(root, home, runtime)
    if selected_ids is not None:
        by_id = {item["id"]: item for item in (*routes, *extended)}
        return [by_id[target_id] for target_id in selected_ids]
    if unified:
        for item in extended:
            if item.get("allow_missing") or (
                item["path"].is_file() and _has_managed_claude_route(item, root)
            ):
                routes.append(item)
    return routes


def _validate_preview_targets(plan: dict, root: Path, home: Path) -> None:
    target_ids = tuple(entry.get("target_id") for entry in plan["targets"])
    allowed_extended = set(UNIFIED_OPTIONAL_IDS)
    valid_extended = (
        len(target_ids) >= len(TARGET_IDS)
        and target_ids[: len(TARGET_IDS)] == TARGET_IDS
        and len(set(target_ids)) == len(target_ids)
        and set(target_ids[len(TARGET_IDS) :]).issubset(allowed_extended)
    )
    if target_ids not in (TARGET_IDS, TARGET_IDS[:1]) and not valid_extended:
        raise ValueError("Preview does not contain an approved runtime target set")
    routes = _route_paths(
        root,
        home,
        Path(plan["runtime_root"]),
        workspace_controller_only=target_ids == TARGET_IDS[:1],
        selected_ids=(
            target_ids if valid_extended and target_ids != TARGET_IDS else None
        ),
    )
    if [entry.get("path") for entry in plan["targets"]] != [
        str(item["path"]) for item in routes
    ]:
        raise ValueError("Preview target allowlist mismatch")


def _toml_code_and_comment(line: str) -> tuple[str, str]:
    quote = None
    escaped = False
    for index, char in enumerate(line):
        if escaped:
            escaped = False
            continue
        if char == "\\" and quote == '"':
            escaped = True
        elif quote is not None and char == quote:
            quote = None
        elif quote is None and char in ('"', "'"):
            quote = char
        elif quote is None and char == "#":
            return line[:index], line[index:]
    return line, ""


def _native_binding_roots(
    route: dict, *, repo_root: Path | None = None
) -> tuple[str, str]:
    """Return validated (command_dir, env_root) allowing split recovery repair."""
    command, env, args = route.get("command"), route.get("env"), route.get("args")
    if (
        not isinstance(command, str)
        or not isinstance(env, dict)
        or not isinstance(args, list)
        or args[:1] != ["mcp"]
    ):
        raise ValueError("Invalid native MCP command, arguments or environment")
    binary = Path(command)
    env_rt = env.get("ANISGUARD_RUNTIME_ROOT")
    same_root = env_rt == str(binary.parent)
    split_recovery = (
        repo_root is not None
        and env.get("ANISGUARD_REPO_ROOT") == str(repo_root)
        and env_rt == str(repo_root)
        and binary.parent.is_relative_to(repo_root / ".codex/recovery")
    )
    if (
        not binary.is_absolute()
        or binary.name != "gem-core"
        or ".." in binary.parts
        or command != str(binary)
        or not (same_root or split_recovery)
    ):
        raise ValueError("Native MCP command and runtime root do not agree")
    return str(binary.parent), str(env_rt)


def _native_binding_root(route: dict) -> str:
    return _native_binding_roots(route)[0]


def _json_encode(doc: dict) -> bytes:
    after = (json.dumps(doc, indent=2, ensure_ascii=False) + "\n").encode("utf-8")
    _json(after)
    return after


def _uses_managed_runtime(
    route: dict,
    root: Path,
    *,
    global_config: bool = False,
) -> bool:
    """Return True when route runs AnisGuard's repo-scoped MCP binary from root."""
    env = route.get("env")
    if not isinstance(env, dict):
        return False
    command = str(route.get("command", "")).strip()
    if not command or Path(command).name != "gem-core":
        return False
    if route.get("args", [])[:1] != ["mcp"]:
        return False
    if env.get("ANISGUARD_REPO_ROOT") == str(root):
        return True
    if not global_config:
        return False
    runtime_root = str(env.get("ANISGUARD_RUNTIME_ROOT", "")).strip()
    if not runtime_root:
        return False
    cmd_in_root = root in Path(command).parents
    rt_path = Path(runtime_root)
    rt_in_root = rt_path == root or root in rt_path.parents
    return cmd_in_root and rt_in_root


def _transform_antigravity_servers(
    before: bytes,
    new_root: str,
    root: Path,
    *,
    global_config: bool = False,
    include_siblings: bool = True,
) -> bytes:
    doc = _json(before)
    servers = doc.get("mcpServers")
    if not isinstance(servers, dict):
        raise ValueError("Antigravity mcpServers object is missing")
    newdoc = copy.deepcopy(doc)
    for route in newdoc["mcpServers"].values():
        if not isinstance(route, dict):
            continue
        if _uses_managed_runtime(
            route, root, global_config=global_config and include_siblings
        ):
            route["command"] = str(Path(new_root) / "gem-core")
            env = route["env"]
            env["ANISGUARD_RUNTIME_ROOT"] = new_root
            if global_config and "cwd" not in route:
                repo_root = str(env.get("ANISGUARD_REPO_ROOT", "")).strip()
                if repo_root:
                    route["cwd"] = repo_root
            continue
        args = route.get("args")
        if (
            isinstance(args, list)
            and "--repo" in args
            and args.index("--repo") + 1 < len(args)
            and args[args.index("--repo") + 1] == str(root)
            and any(
                isinstance(a, str) and a.endswith("/context_controller_host.py")
                for a in args
            )
        ):
            route["args"] = [
                str(Path(new_root) / Path(tok).name)
                if isinstance(tok, str)
                and (
                    tok.endswith("/context_controller_host.py")
                    or tok.endswith("/gem-core")
                )
                else tok
                for tok in args
            ]
            if isinstance(env, dict) and "ANISGUARD_RUNTIME_ROOT" in env:
                env["ANISGUARD_RUNTIME_ROOT"] = new_root
    return _json_encode(newdoc)


def _extract_antigravity_roots(
    command: str, home: Path
) -> tuple[Path | None, Path | None]:
    try:
        tokens = shlex.split(command)
    except ValueError:
        tokens = []
    cli = desktop = None
    for flag, attr in (
        ("--antigravity-cli-data-root", "cli"),
        ("--antigravity-desktop-data-root", "desktop"),
    ):
        if flag in tokens and tokens.index(flag) + 1 < len(tokens):
            val = Path(tokens[tokens.index(flag) + 1])
            if attr == "cli":
                cli = val
            else:
                desktop = val
    if cli is None and desktop is None:
        cli = home / ".gemini/antigravity-cli"
        desktop = home / ".gemini/antigravity"
    return cli, desktop


def _has_managed_claude_route(item: dict, root: Path) -> bool:
    """Leave Claude Code files alone unless AnisGuard already has an entry there."""
    if item["format"] not in ("claude_mcp", "claude_hooks"):
        return True
    try:
        doc = _json(_bounded_read(item["path"], MAX_CONFIG_BYTES)[1])
    except (ValueError, OSError):
        # silent-fallback-allow: a broken, linked or oversized file shows no
        # AnisGuard entry, so it must not stop the other clients' promotion.
        return False
    if not isinstance(doc, dict):
        return False
    if item["format"] == "claude_mcp":
        servers = doc.get("mcpServers")
        return isinstance(servers, dict) and hook_harnesses.is_managed_claude_server(
            servers.get("anisguard-memory"), root
        )
    return hook_harnesses.has_managed_claude_hooks(doc, root)


def _transform_claude(item: dict, before: bytes, root: Path, home: Path) -> bytes:
    """Point one repository's Claude Code server or hooks at the new runtime."""
    doc = _json(before)
    if item["format"] == "claude_mcp":
        route = doc.get("mcpServers", {}).get("anisguard-memory")
        if not hook_harnesses.is_managed_claude_server(route, root):
            raise ValueError("Claude Code route is bound to a different repository")
        _native_binding_roots(route, repo_root=root)
        newdoc = copy.deepcopy(doc)
        newroute = newdoc["mcpServers"]["anisguard-memory"]
        newroute["command"] = str(Path(item["new_root"]) / "gem-core")
        newroute["env"]["ANISGUARD_RUNTIME_ROOT"] = item["new_root"]
        return _json_encode(newdoc)
    # Only the runtime changes: a custom memory folder stays as it was.
    env = hook_harnesses.claude_hook_environment(
        doc, root
    ) or runtime_resolver.claude_environment(
        root,
        _claude_global_memory(root, home),
        workflow_profiles.repository_hela_process_mode(str(root)),
    )
    runtime = runtime_resolver.resolve_runtime(item["new_root"])
    if runtime_resolver.claude_hook_support(runtime) == "memory_server_only":
        raise ValueError("The new runtime has no Claude Code hooks to register")
    return _json_encode(
        runtime_resolver.render_claude_settings(root, runtime, env, doc)
    )


def _claude_global_memory(root: Path, home: Path) -> str | None:
    """Give a first startup hook the same global memory as the server beside it."""
    item = {"format": "claude_mcp", "path": root / ".mcp.json"}
    if item["path"].is_file() and _has_managed_claude_route(item, root):
        servers = _json(_bounded_read(item["path"], MAX_CONFIG_BYTES)[1])["mcpServers"]
        return servers["anisguard-memory"]["env"].get("ANISGUARD_GLOBAL_MEMORY_ROOT")
    return str(home / ".anisguard/memory/global")


def _transform_hooks_json(item: dict, before: bytes, root: Path, home: Path) -> bytes:
    doc = _json(before)
    newdoc = copy.deepcopy(doc)
    runtime = Path(item["new_root"])
    if item["format"] == "codex_hooks":
        cmd = shlex.join(hook_argv(runtime, root, "codex"))
        entries = newdoc.get("hooks", {}).get("UserPromptSubmit", [])
        if (
            not entries
            or not isinstance(entries[0], dict)
            or not entries[0].get("hooks")
        ):
            raise ValueError("Codex UserPromptSubmit hook entry missing")
        entries[0]["hooks"][0]["command"] = cmd
        newdoc, _ = hook_harnesses.update_capture_runtime_paths(newdoc, runtime)
        return _json_encode(newdoc)
    group = newdoc.setdefault("anisguard-ordinary-chat-context-v1", {})
    if not isinstance(group, dict):
        raise ValueError("Invalid Antigravity context hook group")
    prior_cmd = ""
    session_list = group.get("SessionStart")
    if (
        isinstance(session_list, list)
        and session_list
        and isinstance(session_list[0], dict)
    ):
        prior_cmd = str(session_list[0].get("command", ""))
    cli_root, desktop_root = _extract_antigravity_roots(prior_cmd, home)
    start_cmd = shlex.join(
        hook_argv(
            runtime,
            root,
            "antigravity",
            antigravity_cli_data_root=cli_root,
            antigravity_desktop_data_root=desktop_root,
        )
    )
    pre_cmd = shlex.join(
        hook_argv(
            runtime,
            root,
            "antigravity",
            antigravity_cli_data_root=cli_root,
            antigravity_desktop_data_root=desktop_root,
            allow_pre_invocation=True,
        )
    )
    group["SessionStart"] = [{"type": "command", "command": start_cmd, "timeout": 20}]
    group["PreInvocation"] = [{"type": "command", "command": pre_cmd, "timeout": 20}]
    newdoc, _ = hook_harnesses.update_capture_runtime_paths(newdoc, runtime)
    return _json_encode(newdoc)


def _vscode_workspace_native_allowed(cmd: str, env_rt: object, root: Path) -> bool:
    if not isinstance(cmd, str) or not cmd.startswith("${workspaceFolder}/"):
        return False
    rel = Path(cmd.removeprefix("${workspaceFolder}/"))
    if rel.is_absolute() or ".." in rel.parts or rel.name != "gem-core":
        return False
    rel_parent = rel.parent.as_posix()
    allowed_roots = {None, "${workspaceFolder}", str(root), str(root / rel.parent)}
    if rel_parent != ".":
        allowed_roots.add(f"${{workspaceFolder}}/{rel_parent}")
    return env_rt in allowed_roots


def _codex_managed_tables(
    doc: dict, table: dict, root: Path, *, include_siblings: bool
) -> dict[str, tuple[str, str]]:
    old_cmd_root, old_env_root = _native_binding_roots(table, repo_root=root)
    env = table["env"]
    if table.get("cwd") != str(root) or env.get("ANISGUARD_REPO_ROOT") != str(root):
        raise ValueError("Global MCP route is bound to a different repository")
    managed: dict[str, tuple[str, str]] = {"anisguard": (old_cmd_root, old_env_root)}
    if not include_siblings:
        return managed
    for name, srv in doc.get("mcp_servers", {}).items():
        if (
            name != "anisguard"
            and isinstance(srv, dict)
            and _uses_managed_runtime(srv, root, global_config=True)
        ):
            srv_cmd_root = str(Path(str(srv["command"])).parent)
            srv_env_root = str(srv["env"]["ANISGUARD_RUNTIME_ROOT"])
            managed[name] = (srv_cmd_root, srv_env_root)
    return managed


def _rewrite_codex_env_kv(
    code: str,
    e_root: str,
    new_root: str,
    name: str,
    env_counts: dict[str, int],
) -> str:
    for quote in ('"', ""):
        old = f'{quote}ANISGUARD_RUNTIME_ROOT{quote} = "{e_root}"'
        if old in code:
            env_counts[name] += code.count(old)
            return code.replace(
                old, f'{quote}ANISGUARD_RUNTIME_ROOT{quote} = "{new_root}"'
            )
    return code


def _rewrite_codex_line(
    code: str,
    key: str | None,
    section: str,
    managed: dict[str, tuple[str, str]],
    new_root: str,
    cmd_counts: dict[str, int],
    env_counts: dict[str, int],
) -> str:
    for name, (c_root, e_root) in managed.items():
        if section == f"mcp_servers.{name}":
            if key == "command":
                old_cmd = str(Path(c_root) / "gem-core")
                if old_cmd in code:
                    cmd_counts[name] += code.count(old_cmd)
                    return code.replace(old_cmd, str(Path(new_root) / "gem-core"))
            elif key == "env":
                return _rewrite_codex_env_kv(code, e_root, new_root, name, env_counts)
        elif section == f"mcp_servers.{name}.env" and key == "ANISGUARD_RUNTIME_ROOT":
            return _rewrite_codex_env_kv(code, e_root, new_root, name, env_counts)
    return code


def _transform_codex_global_toml(
    text: str,
    doc: dict,
    table: dict,
    new_root: str,
    root: Path,
    *,
    include_siblings: bool,
) -> bytes:
    """Update the primary and any explicitly included sibling bindings."""
    managed = _codex_managed_tables(doc, table, root, include_siblings=include_siblings)
    expected_doc = copy.deepcopy(doc)
    for name in managed:
        expected_doc["mcp_servers"][name]["command"] = str(Path(new_root) / "gem-core")
        expected_doc["mcp_servers"][name]["env"]["ANISGUARD_RUNTIME_ROOT"] = new_root
    header = re.compile(r"^\s*\[([^]]+)\]\s*(?:#.*)?$")
    section = ""
    changed = []
    cmd_counts = {name: 0 for name in managed}
    env_counts = {name: 0 for name in managed}
    active_sections = {
        s for n in managed for s in (f"mcp_servers.{n}", f"mcp_servers.{n}.env")
    }
    for line in text.splitlines(keepends=True):
        match = header.match(line.rstrip("\r\n"))
        if match:
            section = match.group(1)
        if section in active_sections:
            code, comment = _toml_code_and_comment(line)
            key_match = re.match(r"^\s*([A-Za-z0-9_-]+)\s*=", code)
            key = key_match.group(1) if key_match else None
            code = _rewrite_codex_line(
                code, key, section, managed, new_root, cmd_counts, env_counts
            )
            line = code + comment
        changed.append(line)
    if any(cmd_counts[n] == 0 or env_counts[n] == 0 for n in managed):
        raise ValueError(f"Expected route values not found exactly in {TARGET_IDS[1]}")
    after = "".join(changed).encode("utf-8")
    if tomllib.loads(after.decode("utf-8")) != expected_doc:
        raise ValueError(
            "TOML change altered content outside the intended route fields"
        )
    return after


def _transform(
    item: dict,
    before: bytes,
    controller_root: str,
    root: Path,
    *,
    home: Path | None = None,
    include_siblings: bool = True,
) -> bytes:
    fmt = item["format"]
    if fmt in ("antigravity_global", "antigravity_workspace"):
        return _transform_antigravity_servers(
            before,
            item["new_root"],
            root,
            global_config=(fmt == "antigravity_global"),
            include_siblings=include_siblings,
        )
    if fmt in ("claude_mcp", "claude_hooks"):
        assert home is not None
        return _transform_claude(item, before, root, home)
    if fmt in ("antigravity_hooks", "codex_hooks"):
        assert home is not None
        return _transform_hooks_json(item, before, root, home)
    if fmt in ("antigravity_plugin_manifest", "antigravity_plugin_mcp"):
        resolved = runtime_resolver.resolve_runtime(item["new_root"])
        payload = runtime_resolver.antigravity_workspace_plugin_payload(
            root,
            resolved,
            str((home or Path.home()) / ".anisguard/memory/global"),
        )
        key = (
            runtime_resolver.ANTIGRAVITY_PLUGIN_MANIFEST
            if fmt == "antigravity_plugin_manifest"
            else runtime_resolver.ANTIGRAVITY_PLUGIN_MCP
        )
        return _json_encode(payload[key])
    text = before.decode("utf-8")
    if fmt == "json":
        return _transform_vscode_registration(before, item, root)

    doc = tomllib.loads(text)
    table = doc
    for key in item["table"]:
        table = table.get(key, {}) if isinstance(table, dict) else {}
    if not isinstance(table, dict):
        raise ValueError(f"TOML route table missing: {item['id']}")
    if item["id"] == TARGET_IDS[1]:
        return _transform_codex_global_toml(
            text, doc, table, item["new_root"], root, include_siblings=include_siblings
        )
    if item["id"] != TARGET_IDS[0]:
        raise ValueError(f"Unsupported TOML registration target: {item['id']}")
    return _transform_workspace_controller(
        text, doc, table, item, controller_root, root
    )


def _transform_vscode_registration(before, item, root):
    doc = _json(before)
    route = doc.get("servers", {}).get("anisguard-memory")
    if not isinstance(route, dict):
        raise ValueError("VS Code anisguard-memory route is missing")
    env = route.get("env")
    if (
        not isinstance(env, dict)
        or env.get("ANISGUARD_REPO_ROOT")
        not in (
            str(root),
            "${workspaceFolder}",
        )
        or route.get("cwd") not in (str(root), "${workspaceFolder}")
    ):
        raise ValueError("VS Code route is bound to a different repository")
    if str(route.get("command", "")).startswith("${workspaceFolder}/"):
        if route.get("args") != ["mcp"] or not _vscode_workspace_native_allowed(
            route.get("command"), env.get("ANISGUARD_RUNTIME_ROOT"), root
        ):
            raise ValueError("VS Code repository-native binding has unexpected values")
    else:
        _native_binding_roots(route, repo_root=root)
    newdoc = copy.deepcopy(doc)
    newroute = newdoc["servers"]["anisguard-memory"]
    newroute["command"] = str(Path(item["new_root"]) / "gem-core")
    newroute["env"]["ANISGUARD_RUNTIME_ROOT"] = item["new_root"]
    if newdoc != {
        **doc,
        "servers": {**doc["servers"], "anisguard-memory": newroute},
    }:
        raise ValueError("VS Code transformation changed an unrelated field")
    after = (json.dumps(newdoc, indent=2, ensure_ascii=False) + "\n").encode()
    _json(after)
    return after


def _transform_workspace_controller(text, doc, table, item, controller_root, root):
    args = table.get("args")
    expected = [
        str(Path(controller_root) / "context_controller_host.py"),
        str(Path(controller_root) / "gem-core"),
    ]
    if (
        not isinstance(args, list)
        or not all(token in args for token in expected)
        or "--repo" not in args
        or args[args.index("--repo") + 1] != str(root)
    ):
        raise ValueError(
            "Workspace controller route does not match the reviewed active runtime"
        )
    expected_doc = copy.deepcopy(doc)
    expected_table = expected_doc["mcp_servers"][
        "anisguard-experimental-controller-host"
    ]
    expected_table["args"] = [
        str(Path(item["new_root"]) / Path(token).name) if token in expected else token
        for token in args
    ]
    after = _rewrite_workspace_controller_args(text, item, expected)
    if tomllib.loads(after.decode("utf-8")) != expected_doc:
        raise ValueError(
            "TOML change altered content outside the intended route fields"
        )
    return after


def _rewrite_workspace_controller_args(text, item, expected):
    # Restrict textual substitutions to the selected table. TOML parsing above
    # rejects duplicate keys and establishes that the intended route is unique.
    lines = text.splitlines(keepends=True)
    table_name = ".".join(item["table"])
    header = re.compile(r"^\s*\[([^]]+)\]\s*(?:#.*)?$")
    active = False
    changed = []
    args_count = 0
    for line in lines:
        match = header.match(line.rstrip("\r\n"))
        if match:
            active = match.group(1) == table_name
        if active:
            code, comment = _toml_code_and_comment(line)
            key_match = re.match(r"^\s*([A-Za-z0-9_-]+)\s*=", code)
            if key_match and key_match.group(1) == "args":
                for old in expected:
                    if old in code:
                        args_count += code.count(old)
                        code = code.replace(
                            old, str(Path(item["new_root"]) / Path(old).name)
                        )
            line = code + comment
        changed.append(line)
    if args_count == 0:
        raise ValueError(f"Expected route values not found exactly in {item['id']}")
    after = "".join(changed).encode("utf-8")
    return after


def _target_state(path: Path, *, allow_missing: bool = False):
    state, data = tx.snapshot(path)
    if data is None:
        if allow_missing:
            return {"sha256": None, "mode": None}, b""
        raise ValueError(f"Registration target is missing: {path}")
    return state, data


def _preview(
    root: Path,
    candidate_runtime: Path,
    qualification_receipt: Path,
    *,
    home: Path,
    caller_repo_scope: str | None = None,
    workspace_controller_only: bool = False,
    unified: bool = False,
    include_siblings: bool = True,
) -> dict:
    """Build a private-byte, hash-bound preview. ``home`` is test-only injection."""
    root = tx.safe(root).resolve(strict=True)
    home = tx.safe(home).resolve(strict=True)
    caller_repo_scope = caller_repo_scope or str(root)
    runtime = tx.safe(candidate_runtime).resolve(strict=True)
    manifest, manifest_sha, native_sha = _manifest(runtime)
    qualification = _qualification(
        qualification_receipt,
        runtime=runtime,
        manifest_sha=manifest_sha,
        runtime_id=manifest["runtime_id"],
        native_sha=native_sha,
        repo_scope=root,
        caller_repo_scope=caller_repo_scope,
    )

    specs = _route_paths(
        root,
        home,
        runtime,
        workspace_controller_only=workspace_controller_only,
        unified=unified,
    )
    target_data = {}
    target_states = {}
    for spec in specs:
        if spec.get("allow_missing"):
            state, data = _target_state(spec["path"], allow_missing=True)
            if state["mode"] is not None and not state["mode"] & 0o222:
                raise ValueError(
                    "Read-only registration target requires manual review: "
                    f"{spec['path']}"
                )
            target_states[spec["id"]], target_data[spec["id"]] = state, data
        else:
            target_states[spec["id"]], target_data[spec["id"]], _ = _safe_config(
                spec["path"]
            )
    # Derive the active runtime root from the exact parsed route fields.
    toml_route = tomllib.loads(target_data[TARGET_IDS[0]].decode("utf-8"))[
        "mcp_servers"
    ]["anisguard-experimental-controller-host"]
    args = toml_route.get("args", [])
    if (
        not isinstance(args, list)
        or "--repo" not in args
        or args.index("--repo") + 1 >= len(args)
        or args[args.index("--repo") + 1] != str(root)
    ):
        raise ValueError(
            "Workspace controller route is bound to a different repository"
        )
    if "--native" not in args or args.index("--native") + 1 >= len(args):
        raise ValueError("Workspace controller route has no native engine argument")
    host_arg = next(
        (
            v
            for v in args
            if isinstance(v, str) and v.endswith("/context_controller_host.py")
        ),
        None,
    )
    native_arg = args[args.index("--native") + 1]
    if not host_arg or Path(host_arg).parent != Path(native_arg).parent:
        raise ValueError("Workspace route has no controller host argument")
    controller_root = str(Path(host_arg).parent)
    entries = []
    for spec in specs:
        state, before = target_states[spec["id"]], target_data[spec["id"]]
        mode = state["mode"] if state["mode"] is not None else 0o644
        after = _transform(
            spec,
            before,
            controller_root,
            root,
            home=home,
            include_siblings=include_siblings,
        )
        post = {"sha256": sha(after), "mode": mode}
        entries.append(
            {
                "target_id": spec["id"],
                "path": str(spec["path"]),
                "before": state,
                "after": post,
                "before_b64": base64.b64encode(before).decode("ascii"),
                "after_b64": base64.b64encode(after).decode("ascii"),
            }
        )
    caller_repo_scope = caller_repo_scope or str(root)
    identity = {
        "schema_version": 1,
        "repo_scope": str(root),
        "caller_repo_scope": caller_repo_scope,
        "home": str(home),
        "runtime_root": str(runtime),
        "runtime_id": manifest["runtime_id"],
        "manifest_sha256": manifest_sha,
        "native_sha256": native_sha,
        "qualification_receipt": str(Path(qualification_receipt).resolve(strict=True)),
        "qualification_sha256": qualification["receipt_sha256"],
        "qualification_fixture_scope": qualification["repo_scope"],
        "operation_nonce": uuid.uuid4().hex,
        "targets": [
            {k: e[k] for k in ("target_id", "path", "before", "after")} for e in entries
        ],
    }
    preview_id = sha(tx.encoded(identity))
    plan = {
        **identity,
        "preview_id": preview_id,
        "targets": entries,
    }
    recovery_root = tx.safe(root / RECOVERY)
    recovery_root.mkdir(mode=0o700, parents=True, exist_ok=True)
    _fsync_directory(recovery_root.parent)
    _fsync_directory(recovery_root)
    directory = tx.safe(recovery_root / preview_id)
    directory.mkdir(mode=0o700, exist_ok=False)
    _fsync_directory(recovery_root)
    _durable_atomic(directory / "preview.json", tx.encoded(plan))
    _fsync_directory(directory)
    return {
        "success": True,
        "preview_id": preview_id,
        "repo_scope": str(root),
        "candidate_runtime": str(runtime),
        "runtime_id": manifest["runtime_id"],
        "manifest_sha256": manifest_sha,
        "native_sha256": native_sha,
        "qualification_sha256": qualification["receipt_sha256"],
        "targets": [
            {
                "target_id": e["target_id"],
                "path": e["path"],
                "before": e["before"],
                "after": e["after"],
            }
            for e in entries
        ],
        "preview_file": str(directory / "preview.json"),
        "status": "preview_only",
    }


def preview(
    root: Path,
    candidate_runtime: Path,
    qualification_receipt: Path,
    *,
    home: Path | None = None,
    caller_repo_scope: str | None = None,
    workspace_controller_only: bool = False,
    unified: bool = False,
    include_siblings: bool = True,
) -> dict:
    trusted_home = _trusted_home(home)
    with _transaction_lock(trusted_home):
        return _preview(
            root,
            candidate_runtime,
            qualification_receipt,
            home=trusted_home,
            caller_repo_scope=caller_repo_scope,
            workspace_controller_only=workspace_controller_only,
            unified=unified,
            include_siblings=include_siblings,
        )


def _load_preview(root: Path, preview_id: str, trusted_home: Path) -> tuple[Path, dict]:
    if not re.fullmatch(r"[a-f0-9]{64}", preview_id or ""):
        raise ValueError("Invalid preview ID")
    directory = tx.safe(root / RECOVERY / preview_id)
    preview_path = tx.safe(directory / "preview.json")
    preview_state, preview_bytes = _bounded_read(
        preview_path, MAX_PREVIEW_BYTES, private=True
    )
    if preview_state["mode"] != 0o600:
        raise ValueError("Registration preview permissions changed")
    plan = _json(preview_bytes)
    if plan.get("preview_id") != preview_id or plan.get("repo_scope") != str(root):
        raise ValueError("Preview identity or repository scope mismatch")
    if plan.get("home") != str(trusted_home):
        raise ValueError("Preview belongs to a different trusted home directory")
    identity = {
        "schema_version": plan["schema_version"],
        "repo_scope": plan["repo_scope"],
        "caller_repo_scope": plan["caller_repo_scope"],
        "home": plan["home"],
        "runtime_root": plan["runtime_root"],
        "runtime_id": plan["runtime_id"],
        "manifest_sha256": plan["manifest_sha256"],
        "native_sha256": plan["native_sha256"],
        "qualification_sha256": plan["qualification_sha256"],
        "qualification_receipt": plan["qualification_receipt"],
        "qualification_fixture_scope": plan["qualification_fixture_scope"],
        "operation_nonce": plan["operation_nonce"],
        "targets": [
            {k: e[k] for k in ("target_id", "path", "before", "after")}
            for e in plan["targets"]
        ],
    }
    if sha(tx.encoded(identity)) != preview_id:
        raise ValueError("Preview identity payload was altered")
    _validate_preview_targets(plan, root, trusted_home)
    for entry in plan.get("targets", []):
        if not isinstance(entry.get("before"), dict) or not isinstance(
            entry.get("after"), dict
        ):
            raise ValueError("Malformed preview target state")
        before = base64.b64decode(entry["before_b64"], validate=True)
        after = base64.b64decode(entry["after_b64"], validate=True)
        before_missing = entry["before"].get("sha256") is None
        valid_modes = (
            entry["before"].get("mode") is None and before == b""
            if before_missing
            else type(entry["before"].get("mode")) is int
            and entry["before"].get("mode") == entry["after"].get("mode")
        )
        if (
            (not before_missing and sha(before) != entry["before"].get("sha256"))
            or sha(after) != entry["after"].get("sha256")
            or type(entry["after"].get("mode")) is not int
            or not valid_modes
        ):
            raise ValueError("Preview private payload hash mismatch")
    return directory, plan


def _revalidate(plan: dict, root: Path, home: Path) -> None:
    runtime = Path(plan["runtime_root"])
    manifest, manifest_sha, native_sha = _manifest(runtime)
    if (manifest["runtime_id"], manifest_sha, native_sha) != (
        plan["runtime_id"],
        plan["manifest_sha256"],
        plan["native_sha256"],
    ):
        raise ValueError("Candidate runtime changed since preview")
    qualification = _qualification(
        Path(plan["qualification_receipt"]),
        runtime=runtime,
        manifest_sha=manifest_sha,
        runtime_id=manifest["runtime_id"],
        native_sha=native_sha,
        repo_scope=root,
        caller_repo_scope=plan["caller_repo_scope"],
        fixture_scope=plan["qualification_fixture_scope"],
    )
    if qualification["receipt_sha256"] != plan["qualification_sha256"]:
        raise ValueError("Qualification receipt changed since preview")
    if qualification["receipt_path"] != plan["qualification_receipt"]:
        raise ValueError("Qualification receipt path changed since preview")
    _validate_preview_targets(plan, root, home)


def _receipt_targets(plan: dict, state: str = "pending") -> list[dict]:
    return [
        {
            "target_id": e["target_id"],
            "path": e["path"],
            "before": e["before"],
            "after": e["after"],
            "state": state,
        }
        for e in plan["targets"]
    ]


def _load_receipt(directory: Path, plan: dict, preview_hash: str) -> dict | None:
    path = tx.safe(directory / "receipt.json")
    if not path.exists():
        return None
    _, raw = _bounded_read(path, MAX_RECEIPT_BYTES, private=True)
    receipt = _json(raw)
    expected_fields = {
        "schema_version",
        "operation",
        "preview_id",
        "preview_sha256",
        "state",
        "targets",
    }
    if not isinstance(receipt, dict) or not expected_fields.issubset(receipt):
        raise ValueError("Malformed registration transaction receipt")
    if (
        type(receipt["schema_version"]) is not int
        or receipt["schema_version"] != 1
        or receipt["operation"] != "context_runtime_registration"
        or receipt["preview_id"] != plan["preview_id"]
        or receipt["preview_sha256"] != preview_hash
    ):
        raise ValueError("Registration transaction receipt identity mismatch")
    allowed_states = {
        "pending",
        "applying",
        "partial",
        "applied",
        "reversing",
        "reverse_partial",
        "reversed",
    }
    if receipt["state"] not in allowed_states or not isinstance(
        receipt["targets"], list
    ):
        raise ValueError("Malformed registration transaction state or targets")
    if len(receipt["targets"]) != len(plan["targets"]):
        raise ValueError("Registration receipt does not bind all expected targets")
    for expected, actual in zip(plan["targets"], receipt["targets"], strict=True):
        if (
            not isinstance(actual, dict)
            or actual.get("target_id") != expected["target_id"]
            or actual.get("path") != expected["path"]
            or actual.get("before") != expected["before"]
            or actual.get("after") != expected["after"]
            or actual.get("state") not in {"pending", "applied", "restored"}
        ):
            raise ValueError("Registration receipt target binding mismatch")
    _verify_reverse_history(directory, plan, receipt.get("reverse_attempts", []))
    return receipt


def _verify_reverse_history(directory, plan, attempts):
    if not isinstance(attempts, list) or len(attempts) > 1024:
        raise ValueError("Malformed reverse attempt history")
    for attempt in attempts:
        if (
            not isinstance(attempt, dict)
            or not isinstance(attempt.get("directory"), str)
            or not isinstance(attempt.get("attempt_id"), str)
            or attempt.get("state")
            not in {"pending", "reversing", "reverse_partial", "reversed"}
            or not isinstance(attempt.get("targets"), list)
            or len(attempt["targets"]) > len(plan["targets"])
        ):
            raise ValueError("Malformed reverse attempt entry")
        attempt_dir = tx.safe(Path(attempt["directory"]))
        if (
            attempt_dir.parent != directory
            or attempt_dir.name != attempt["attempt_id"]
            or not attempt_dir.name.startswith("reverse-")
        ):
            raise ValueError("Reverse attempt escaped its transaction directory")
        _verify_reverse_history_payloads(attempt_dir, plan, attempt["targets"])


def _verify_reverse_history_payloads(attempt_dir, plan, targets):
    seen_targets = set()
    expected_paths = {entry["path"]: entry for entry in plan["targets"]}
    for saved in targets:
        if not isinstance(saved, dict) or saved.get("path") not in expected_paths:
            raise ValueError("Reverse attempt target escaped its transaction")
        if saved["path"] in seen_targets:
            raise ValueError("Duplicate reverse attempt target")
        seen_targets.add(saved["path"])
        name = saved.get("saved")
        if not isinstance(name, str) or not re.fullmatch(r"[0-9]+\.current", name):
            raise ValueError("Invalid reverse attempt payload name")
        expected_hash = expected_paths[saved["path"]]["after"]["sha256"]
        if saved.get("sha256") != expected_hash:
            raise ValueError("Reverse attempt payload hash binding mismatch")
        payload = tx.safe(attempt_dir / name)
        payload_state, _ = _bounded_read(payload, MAX_CONFIG_BYTES, private=True)
        if payload_state["sha256"] != expected_hash:
            raise ValueError("Saved displaced bytes changed")


def _save_receipt(path: Path, receipt: dict) -> None:
    _durable_atomic(path, tx.encoded(receipt))
    _fsync_directory(path.parent)


def _preflight(plan: dict, allowed_states: set[str]) -> dict[str, tuple[dict, bytes]]:
    live = {}
    for entry in plan["targets"]:
        allow_missing = entry["before"].get("sha256") is None
        state, data = _target_state(Path(entry["path"]), allow_missing=allow_missing)
        labels = {"before": entry["before"], "after": entry["after"]}
        if not any(state == labels[label] for label in allowed_states):
            raise ValueError(f"Target drift; no files changed: {entry['path']}")
        live[entry["target_id"]] = (state, data)
    return live


def _apply_locked(
    root: Path, preview_id: str, expected_preview_hash: str, trusted_home: Path
) -> dict:
    directory, plan = _load_preview(root, preview_id, trusted_home)
    preview_state, _ = _bounded_read(
        directory / "preview.json", MAX_PREVIEW_BYTES, private=True
    )
    if preview_state["sha256"] != expected_preview_hash:
        raise ValueError("Preview file hash does not match caller expectation")
    _revalidate(plan, root, trusted_home)
    receipt_path = tx.safe(directory / "receipt.json")
    receipt = _load_receipt(directory, plan, expected_preview_hash)
    if receipt and receipt["state"] == "applied":
        _preflight(plan, {"after"})
        return {
            "success": True,
            "state": "already_applied",
            "receipt": str(receipt_path),
        }
    if receipt and receipt["state"] in {"reversing", "reverse_partial", "reversed"}:
        raise ValueError("Registration is reversing or reversed; apply refused")
    allowed_states = {"before"} if receipt is None else {"before", "after"}
    _preflight(plan, allowed_states)
    if receipt is None:
        receipt = {
            "schema_version": 1,
            "operation": "context_runtime_registration",
            "preview_id": preview_id,
            "preview_sha256": expected_preview_hash,
            "state": "pending",
            "targets": _receipt_targets(plan),
        }
        _save_receipt(receipt_path, receipt)
        _fsync_directory(directory)
    receipt["state"] = "applying"
    _save_receipt(receipt_path, receipt)
    try:
        for entry, journal in zip(plan["targets"], receipt["targets"], strict=True):
            path = Path(entry["path"])
            allow_missing = entry["before"].get("sha256") is None
            state, _ = _target_state(path, allow_missing=allow_missing)
            if state == entry["after"]:
                journal["state"] = "applied"
                _save_receipt(receipt_path, receipt)
                continue
            if state != entry["before"]:
                raise ValueError(f"Target drift during apply: {path}")
            after = base64.b64decode(entry["after_b64"], validate=True)
            _durable_atomic(
                path,
                after,
                entry["after"]["mode"],
                pre_replace=lambda p=path, b=entry["before"]: _assert_state(p, b),
            )
            if _target_state(path, allow_missing=allow_missing)[0] != entry["after"]:
                raise ValueError(f"Post-write verification failed: {path}")
            journal["state"] = "applied"
            _save_receipt(receipt_path, receipt)
        _preflight(plan, {"after"})
        receipt["state"] = "applied"
        _save_receipt(receipt_path, receipt)
    except Exception as exc:
        receipt["state"] = "partial"
        receipt["reason"] = str(exc)
        _save_receipt(receipt_path, receipt)
        raise ValueError(
            "Registration partially applied; inspect or resume receipt "
            f"{receipt_path}: {exc}"
        ) from exc
    return {"success": True, "state": "applied", "receipt": str(receipt_path)}


def apply(
    root: Path, preview_id: str, expected_preview_hash: str, *, home: Path | None = None
) -> dict:
    root = tx.safe(root).resolve(strict=True)
    trusted_home = _trusted_home(home)
    _load_preview(root, preview_id, trusted_home)
    with _transaction_lock(trusted_home):
        return _apply_locked(root, preview_id, expected_preview_hash, trusted_home)


def _assert_state(path: Path, expected: dict) -> None:
    allow_missing = expected.get("sha256") is None
    if _target_state(path, allow_missing=allow_missing)[0] != expected:
        raise ValueError(f"Target changed immediately before replacement: {path}")


def _reverse_locked(root: Path, preview_id: str, trusted_home: Path) -> dict:
    directory, plan = _load_preview(root, preview_id, trusted_home)
    preview_state, _ = _bounded_read(
        directory / "preview.json", MAX_PREVIEW_BYTES, private=True
    )
    receipt_path = tx.safe(directory / "receipt.json")
    receipt = _load_receipt(directory, plan, preview_state["sha256"])
    if receipt is None:
        raise ValueError(
            "No transaction receipt exists; registration write is not eligible "
            "for reversal"
        )
    if receipt["state"] == "reversed":
        _preflight(plan, {"before"})
        return {
            "success": True,
            "state": "already_reversed",
            "receipt": str(receipt_path),
        }
    if receipt["state"] not in {
        "pending",
        "applying",
        "partial",
        "applied",
        "reversing",
        "reverse_partial",
    }:
        raise ValueError("Transaction is not eligible for guarded reversal")
    _preflight(plan, {"before", "after"})
    attempt_id = "reverse-" + uuid.uuid4().hex
    displaced = tx.safe(directory / attempt_id)
    displaced.mkdir(mode=0o700, exist_ok=False)
    _fsync_directory(directory)
    attempt = {
        "attempt_id": attempt_id,
        "directory": str(displaced),
        "state": "pending",
        "targets": [],
    }
    receipt.setdefault("reverse_attempts", []).append(attempt)
    receipt["state"] = "reversing"
    _save_receipt(receipt_path, receipt)
    _durable_atomic(
        displaced / "receipt.json",
        tx.encoded(
            {
                "preview_id": preview_id,
                "attempt_id": attempt_id,
                "state": "pending",
                "targets": [],
            }
        ),
    )
    _fsync_directory(displaced)
    try:
        for ordinal, (entry, journal) in enumerate(
            zip(plan["targets"], receipt["targets"], strict=True)
        ):
            _reverse_registration_target(
                entry,
                journal,
                ordinal,
                displaced,
                attempt,
                preview_id,
                attempt_id,
                receipt_path,
                receipt,
            )
        _preflight(plan, {"before"})
        attempt["state"] = "reversed"
        receipt["state"] = "reversed"
        _save_receipt(receipt_path, receipt)
        _durable_atomic(
            displaced / "receipt.json",
            tx.encoded(
                {
                    "preview_id": preview_id,
                    "attempt_id": attempt_id,
                    "state": "reversed",
                    "targets": attempt["targets"],
                }
            ),
        )
    except Exception as exc:
        attempt["state"] = "reverse_partial"
        receipt["state"] = "reverse_partial"
        receipt["reason"] = str(exc)
        _save_receipt(receipt_path, receipt)
        _durable_atomic(
            displaced / "receipt.json",
            tx.encoded(
                {
                    "preview_id": preview_id,
                    "attempt_id": attempt_id,
                    "state": "reverse_partial",
                    "targets": attempt["targets"],
                }
            ),
        )
        raise ValueError(
            f"Reverse incomplete; recovery preserved at {directory}: {exc}"
        ) from exc
    return {
        "success": True,
        "state": "reversed",
        "receipt": str(receipt_path),
        "displaced": str(displaced),
    }


def _reverse_registration_target(
    entry,
    journal,
    ordinal,
    displaced,
    attempt,
    preview_id,
    attempt_id,
    receipt_path,
    receipt,
):
    path = Path(entry["path"])
    allow_missing = entry["before"].get("sha256") is None
    state, data = _target_state(path, allow_missing=allow_missing)
    if state == entry["before"]:
        journal["state"] = "restored"
        return
    if state != entry["after"]:
        raise ValueError(f"Target drift during reverse: {path}")
    saved = displaced / f"{ordinal}.current"
    _durable_atomic(saved, data)
    _fsync_directory(displaced)
    if (
        tx.snapshot(saved)[0]["sha256"] != state["sha256"]
        or tx.snapshot(path)[0] != entry["after"]
    ):
        raise ValueError(f"Displaced or live bytes changed during reverse: {path}")
    attempt["targets"].append(
        {"path": str(path), "saved": saved.name, "sha256": state["sha256"]}
    )
    _durable_atomic(
        displaced / "receipt.json",
        tx.encoded(
            {
                "preview_id": preview_id,
                "attempt_id": attempt_id,
                "state": "reversing",
                "targets": attempt["targets"],
            }
        ),
    )
    _save_receipt(receipt_path, receipt)
    _restore_registration_preimage(entry, path)
    journal["state"] = "restored"
    _save_receipt(receipt_path, receipt)


def _restore_registration_preimage(entry, path):
    if entry["before"].get("sha256") is None:
        _assert_state(path, entry["after"])
        path.unlink()
        parent = path.parent
        if parent.name == "anisguard-workspace":
            try:
                parent.rmdir()
            except OSError:
                pass
        state_after = _target_state(path, allow_missing=True)[0]
        if state_after != entry["before"]:
            raise ValueError(f"Reverse verification failed: {path}")
    else:
        before = base64.b64decode(entry["before_b64"], validate=True)
        _durable_atomic(
            path,
            before,
            entry["before"]["mode"],
            pre_replace=lambda p=path, a=entry["after"]: _assert_state(p, a),
        )
        if tx.snapshot(path)[0] != entry["before"]:
            raise ValueError(f"Reverse verification failed: {path}")


def reverse(root: Path, preview_id: str, *, home: Path | None = None) -> dict:
    root = tx.safe(root).resolve(strict=True)
    trusted_home = _trusted_home(home)
    _load_preview(root, preview_id, trusted_home)
    with _transaction_lock(trusted_home):
        return _reverse_locked(root, preview_id, trusted_home)


def _inspect_locked(root: Path, preview_id: str, trusted_home: Path) -> dict:
    directory, plan = _load_preview(root, preview_id, trusted_home)
    preview_state, _ = _bounded_read(
        directory / "preview.json", MAX_PREVIEW_BYTES, private=True
    )
    receipt = _load_receipt(directory, plan, preview_state["sha256"])
    labels = []
    for item in plan["targets"]:
        allow_missing = item["before"].get("sha256") is None
        state, _ = _target_state(Path(item["path"]), allow_missing=allow_missing)
        labels.append(
            "before"
            if state == item["before"]
            else "after"
            if state == item["after"]
            else "drifted"
        )
    return {
        "preview_id": preview_id,
        "status": "preview_only" if receipt is None else receipt["state"],
        "targets": [
            {"path": item["path"], "state": label}
            for item, label in zip(plan["targets"], labels, strict=True)
        ],
        "receipt": str(directory / "receipt.json") if receipt else None,
    }


def inspect(root: Path, preview_id: str, *, home: Path | None = None) -> dict:
    root = tx.safe(root).resolve(strict=True)
    trusted_home = _trusted_home(home)
    _load_preview(root, preview_id, trusted_home)
    with _transaction_lock(trusted_home):
        return _inspect_locked(root, preview_id, trusted_home)
