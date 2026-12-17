"""Receipted user-level MCP bindings for desktop clients.

Project-local adapters remain useful for project-aware CLI and IDE surfaces.
Desktop hosts may start before a repository is selected, so their user-level
configuration is a separate, explicit binding. This module manages only the
single AnisGuard entry and preserves every unrelated setting.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import tempfile
from datetime import datetime, timezone
from pathlib import Path

import tomllib

from anisguard.core import workflow_profiles

MANAGED_BEGIN = "# BEGIN ANISGUARD MANAGED USER MCP"
MANAGED_END = "# END ANISGUARD MANAGED USER MCP"
SUPPORTED_CLIENTS = ("antigravity", "codex")
AUTOMATIC_READ_TOOLS = (
    "begin_session",
    "get_memory_status",
    "query_memory",
    "query_global_memory",
    "inspect_hela_lifecycle",
    "inspect_hela_consolidations",
    "read_file_chunk",
    "get_file_skeleton",
    "query_relationships",
)


def _timestamp() -> str:
    return datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")


def _sha256_bytes(content: bytes) -> str:
    return hashlib.sha256(content).hexdigest()


def _atomic_write(path: Path, content: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    descriptor, temporary = tempfile.mkstemp(
        prefix=".anisguard-client-binding-", suffix=".tmp", dir=path.parent
    )
    try:
        with os.fdopen(descriptor, "wb") as handle:
            handle.write(content)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, path)
    except Exception:
        try:
            os.unlink(temporary)
        except OSError:
            pass
        raise


def _canonical_directory(value: str | Path, label: str) -> Path:
    path = Path(value).expanduser().resolve()
    if not path.is_dir():
        raise ValueError(f"{label} must be an existing directory")
    return path


def _runtime_binary(runtime_root: Path) -> Path:
    binary = runtime_root / ("gem-core.exe" if os.name == "nt" else "gem-core")
    if not binary.is_file():
        raise ValueError(f"native runtime missing: {binary}")
    if os.name != "nt" and not os.access(binary, os.X_OK):
        raise ValueError(f"native runtime is not executable: {binary}")
    return binary.resolve()


def _target(client: str, home: Path) -> Path:
    if client == "antigravity":
        return home / ".gemini" / "config" / "mcp_config.json"
    if client == "codex":
        return home / ".codex" / "config.toml"
    raise ValueError("unsupported client")


def _environment(
    repo: Path,
    client: str,
    global_memory_root: Path,
    hela_process_mode: str,
) -> dict[str, str]:
    return {
        "ANISGUARD_REPO_ROOT": str(repo),
        "GEM_CORE_INDEX_PATH": str(repo / ".agents" / f"anisguard-{client}-index.bin"),
        "ANISGUARD_HELA_STATE_PATH": str(
            repo / ".agents" / "anisguard-hela-state-v2.txt"
        ),
        "ANISGUARD_HELA_MODE": hela_process_mode,
        "ANISGUARD_HELA_RETENTION_PROFILE": "long_rotation",
        "ANISGUARD_GLOBAL_MEMORY_ROOT": str(global_memory_root),
    }


def _antigravity_entry(
    repo: Path,
    binary: Path,
    global_memory_root: Path,
    hela_process_mode: str,
) -> dict[str, object]:
    return {
        "command": str(binary),
        "args": ["mcp"],
        "cwd": str(repo),
        "env": _environment(repo, "antigravity", global_memory_root, hela_process_mode),
        "timeoutSeconds": 30,
    }


def _owned_antigravity_entry(entry: object, binary: Path) -> bool:
    if not isinstance(entry, dict):
        return False
    command = entry.get("command")
    if not isinstance(command, str):
        return False
    try:
        resolved = Path(command).expanduser().resolve()
    except (OSError, RuntimeError, ValueError):
        return False
    return resolved == binary and entry.get("args") == ["mcp"]


def _toml_string(value: str) -> str:
    return value.replace("\\", "\\\\").replace('"', '\\"')


def _codex_block(
    repo: Path,
    binary: Path,
    global_memory_root: Path,
    hela_process_mode: str,
) -> str:
    environment = _environment(repo, "codex", global_memory_root, hela_process_mode)
    encoded_environment = ", ".join(
        f'{key} = "{_toml_string(value)}"' for key, value in environment.items()
    )
    server = (
        f"{MANAGED_BEGIN}\n"
        "[mcp_servers.anisguard]\n"
        f'command = "{_toml_string(str(binary))}"\n'
        'args = ["mcp"]\n'
        f'cwd = "{_toml_string(str(repo))}"\n'
        f"env = {{ {encoded_environment} }}\n"
        "startup_timeout_sec = 20\n"
        "tool_timeout_sec = 30\n"
        'default_tools_approval_mode = "prompt"\n'
        # AnisGuard should be available to every new session, but a transient
        # local runtime/path failure must never make the user's Codex thread
        # impossible to start or resume.
        "required = false\n"
    )
    tools = "".join(
        f'\n[mcp_servers.anisguard.tools.{tool}]\napproval_mode = "approve"\n'
        for tool in AUTOMATIC_READ_TOOLS
    )
    return server + tools + f"{MANAGED_END}\n"


def _merge_antigravity_binding(
    before: bytes,
    repo: Path,
    binary: Path,
    global_memory_root: Path,
    hela_process_mode: str,
) -> tuple[bytes, str]:
    """Validate JSON ownership and merge only the named native server."""
    try:
        document = json.loads(before.decode("utf-8-sig")) if before else {}
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ValueError(
            "existing Antigravity MCP configuration is invalid JSON"
        ) from exc
    if not isinstance(document, dict):
        raise ValueError("Antigravity MCP configuration must contain an object")
    servers = document.setdefault("mcpServers", {})
    if not isinstance(servers, dict):
        raise ValueError("Antigravity mcpServers must contain an object")
    existing = servers.get("anisguard-memory")
    if existing is not None and not _owned_antigravity_entry(existing, binary):
        raise ValueError("unmanaged anisguard-memory entry requires manual review")
    additional_owned = [
        name
        for name, entry in servers.items()
        if name != "anisguard-memory" and _owned_antigravity_entry(entry, binary)
    ]
    existing_env = existing.get("env") if isinstance(existing, dict) else None
    existing_repo = (
        existing_env.get("ANISGUARD_REPO_ROOT")
        if isinstance(existing_env, dict)
        else None
    )
    if additional_owned and existing is not None and existing_repo != str(repo):
        raise ValueError(
            "multiple named AnisGuard entries are configured; the "
            "single-entry switch would displace anisguard-memory. "
            "Use the repository's named server or an explicit "
            "receipt-bound multi-binding migration"
        )
    action = "replace_owned_entry" if existing is not None else "add_managed_entry"
    servers["anisguard-memory"] = _antigravity_entry(
        repo, binary, global_memory_root, hela_process_mode
    )
    return (json.dumps(document, indent=2) + "\n").encode("utf-8"), action


def _merge_codex_binding(
    before: bytes,
    repo: Path,
    binary: Path,
    global_memory_root: Path,
    hela_process_mode: str,
) -> tuple[bytes, str]:
    """Validate TOML and preserve content outside the managed MCP block."""
    try:
        text = before.decode("utf-8") if before else ""
        tomllib.loads(text) if text.strip() else {}
    except (UnicodeDecodeError, tomllib.TOMLDecodeError) as exc:
        raise ValueError("existing Codex configuration is invalid TOML") from exc
    has_begin = MANAGED_BEGIN in text
    has_end = MANAGED_END in text
    if has_begin != has_end:
        raise ValueError("Codex managed user MCP markers are incomplete")
    if "[mcp_servers.anisguard]" in text and not has_begin:
        raise ValueError("unmanaged Codex anisguard entry requires manual review")
    block = _codex_block(repo, binary, global_memory_root, hela_process_mode)
    if has_begin:
        action = "replace_managed_block"
        pattern = re.escape(MANAGED_BEGIN) + r".*?" + re.escape(MANAGED_END) + r"\n?"
        updated = re.sub(pattern, block, text, flags=re.DOTALL)
    else:
        action = "add_managed_entry"
        updated = text.rstrip() + ("\n\n" if text.strip() else "") + block
    try:
        tomllib.loads(updated)
    except tomllib.TOMLDecodeError as exc:
        raise ValueError(
            f"proposed Codex configuration is invalid TOML: {exc}"
        ) from exc
    return updated.encode("utf-8"), action


def preview(
    repo: str | Path,
    client: str,
    runtime_root: str | Path,
    global_memory_root: str | Path,
    *,
    home: str | Path | None = None,
) -> dict:
    """Return an exact user-config merge plan without writing anything."""
    if client not in SUPPORTED_CLIENTS:
        return {"available": False, "client": client, "reason": "unsupported client"}
    try:
        repo_path = _canonical_directory(repo, "repository")
        runtime_path = _canonical_directory(runtime_root, "runtime root")
        global_path = _canonical_directory(global_memory_root, "global memory root")
        home_path = Path(home).expanduser().resolve() if home else Path.home().resolve()
        binary = _runtime_binary(runtime_path)
        hela_process_mode = workflow_profiles.repository_hela_process_mode(
            str(repo_path)
        )
    except ValueError as exc:
        return {"available": False, "client": client, "reason": str(exc)}

    target = _target(client, home_path)
    if target.is_symlink():
        return {
            "available": False,
            "client": client,
            "target": str(target),
            "reason": (
                "client configuration target is a symlink and requires manual review"
            ),
        }
    before = target.read_bytes() if target.exists() else b""
    try:
        if client == "antigravity":
            after, action = _merge_antigravity_binding(
                before, repo_path, binary, global_path, hela_process_mode
            )
        else:
            after, action = _merge_codex_binding(
                before, repo_path, binary, global_path, hela_process_mode
            )
    except ValueError as exc:
        return {
            "available": False,
            "client": client,
            "target": str(target),
            "reason": str(exc),
        }

    return {
        "available": True,
        "client": client,
        "scope": "user_host",
        "hela_process_mode": hela_process_mode,
        "repo": str(repo_path),
        "target": str(target),
        "runtime": str(binary),
        "action": action,
        "pre_exists": target.exists(),
        "pre_size": len(before),
        "post_size": len(after),
        "pre_hash": _sha256_bytes(before),
        "post_hash": _sha256_bytes(after),
        "post_content": after.decode("utf-8"),
        "restart_required": True,
        "reversible": True,
    }


def apply(
    repo: str | Path,
    client: str,
    runtime_root: str | Path,
    global_memory_root: str | Path,
    *,
    expected_pre_hash: str,
    expected_post_hash: str,
    receipt_dir: str | Path,
    home: str | Path | None = None,
) -> dict:
    """Apply one preview-bound user config merge and finalize its receipt."""
    plan = preview(repo, client, runtime_root, global_memory_root, home=home)
    if not plan.get("available"):
        return plan
    if plan["pre_hash"] != expected_pre_hash or plan["post_hash"] != expected_post_hash:
        return {
            **{key: value for key, value in plan.items() if key != "post_content"},
            "available": False,
            "reason": "live client configuration drifted after preview",
        }

    receipt_root = Path(receipt_dir).resolve()
    if receipt_root.exists() and any(receipt_root.iterdir()):
        return {
            **{key: value for key, value in plan.items() if key != "post_content"},
            "available": False,
            "reason": "receipt directory already contains data",
        }
    receipt_root.mkdir(parents=True, exist_ok=True)
    target = Path(plan["target"])
    before = target.read_bytes() if target.exists() else b""
    after = plan["post_content"].encode("utf-8")
    receipt = {
        "schema": 1,
        "operation": "merge_user_host_mcp_binding",
        "state": "pending",
        "created_at": datetime.now(timezone.utc).isoformat(),
        "client": client,
        "repo": plan["repo"],
        "target": plan["target"],
        "runtime": plan["runtime"],
        "action": plan["action"],
        "pre_exists": plan["pre_exists"],
        "pre_hash": plan["pre_hash"],
        "post_hash": plan["post_hash"],
        "before_payload": "target.before",
        "after_payload": "target.after",
    }
    _atomic_write(receipt_root / "target.before", before)
    _atomic_write(receipt_root / "target.after", after)
    _atomic_write(
        receipt_root / "receipt.json",
        (json.dumps(receipt, indent=2, sort_keys=True) + "\n").encode("utf-8"),
    )
    try:
        _atomic_write(target, after)
        observed_hash = _sha256_bytes(target.read_bytes())
        if observed_hash != plan["post_hash"]:
            raise RuntimeError("post-write hash did not match preview")
    except Exception as exc:
        receipt["state"] = "cancelled"
        receipt["cancelled_at"] = datetime.now(timezone.utc).isoformat()
        receipt["reason"] = str(exc)
        _atomic_write(
            receipt_root / "receipt.json",
            (json.dumps(receipt, indent=2, sort_keys=True) + "\n").encode("utf-8"),
        )
        raise
    receipt["state"] = "applied"
    receipt["applied_at"] = datetime.now(timezone.utc).isoformat()
    receipt["observed_post_hash"] = observed_hash
    _atomic_write(
        receipt_root / "receipt.json",
        (json.dumps(receipt, indent=2, sort_keys=True) + "\n").encode("utf-8"),
    )
    return {
        **{key: value for key, value in plan.items() if key != "post_content"},
        "applied": True,
        "receipt_dir": str(receipt_root),
        "observed_post_hash": observed_hash,
    }


def reverse(receipt_dir: str | Path) -> dict:
    """Reverse one applied binding only when the target still matches its receipt."""
    receipt_root = Path(receipt_dir).resolve()
    try:
        receipt = json.loads(
            (receipt_root / "receipt.json").read_text(encoding="utf-8")
        )
    except (OSError, json.JSONDecodeError):
        return {"available": False, "reason": "receipt is missing or invalid"}
    if receipt.get("state") != "applied":
        return {"available": False, "reason": "receipt is not in applied state"}
    target = Path(receipt.get("target", ""))
    if not target.is_file() or _sha256_bytes(target.read_bytes()) != receipt.get(
        "post_hash"
    ):
        return {"available": False, "reason": "live target drifted after apply"}
    before = (receipt_root / "target.before").read_bytes()
    if _sha256_bytes(before) != receipt.get("pre_hash"):
        return {"available": False, "reason": "recovery payload hash mismatch"}

    reverse_root = receipt_root / f"reverse-{_timestamp()}"
    reverse_root.mkdir(parents=True, exist_ok=False)
    current = target.read_bytes()
    _atomic_write(reverse_root / "displaced-current", current)
    if receipt.get("pre_exists"):
        _atomic_write(target, before)
    else:
        target.unlink()
    reverse_receipt = {
        "schema": 1,
        "operation": "reverse_user_host_mcp_binding",
        "state": "reversed",
        "reversed_at": datetime.now(timezone.utc).isoformat(),
        "source_receipt": str(receipt_root),
        "target": str(target),
        "restored_hash": _sha256_bytes(before),
        "displaced_hash": _sha256_bytes(current),
    }
    _atomic_write(
        reverse_root / "receipt.json",
        (json.dumps(reverse_receipt, indent=2, sort_keys=True) + "\n").encode("utf-8"),
    )
    return {
        "available": True,
        "reversed": True,
        "target": str(target),
        "reverse_receipt_dir": str(reverse_root),
    }
