#!/usr/bin/env python3
"""AnisGuard Live Truth Pulse — real, end-to-end "is it actually working?" verifier.

Probes five independent live gates for an exact repository scope without faking
green status from static config files:
1. Engine: spawns the configured/local native gem-core binary in read_only mode and
   runs a real JSON-RPC initialize + get_memory_status handshake.
2. Hook: reads real last-fired hook telemetry from .agents/working/ordinary-activity/
   using wall-clock age (never hiding a hook that fired >2 minutes ago).
3. Runtime: verifies sealed CONTEXT_RUNTIME.json SHA-256 hashes, flags stale
   .codex/recovery/ paths, and detects when gem-core.cpp or src/core/* headers
   are newer than the binary.
4. Clients: inspects workspace and user-level client bindings (Antigravity, Codex,
   VS Code, ~/.gemini) to detect runtime drift across clients.
5. Workspace: checks .agents/shield_config.json validity, memory/HeLa health,
   and Git cleanliness.

Cross-platform (Linux and Windows) and strictly read-only.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from anisguard.paths import REPO_ROOT as APP_ROOT

HOOK_FRESH_SECONDS = 30 * 60  # <= 30 min: actively firing in current work
HOOK_RECENT_SECONDS = 24 * 60 * 60  # <= 24 h: fired recently
ENGINE_TIMEOUT_SECONDS = 8.0
_CPP_SOURCE_SUFFIXES = frozenset({".hpp", ".h", ".cpp"})


def _iso_utc(epoch_seconds: float | None = None) -> str:
    ts = time.time() if epoch_seconds is None else epoch_seconds
    return datetime.fromtimestamp(ts, tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _human_age(age_seconds: float | None) -> str:
    if age_seconds is None or age_seconds < 0:
        return "unknown"
    secs = int(age_seconds)
    if secs < 60:
        return f"{secs}s ago"
    mins = secs // 60
    if mins < 60:
        return f"{mins}m ago"
    hours = mins // 60
    if hours < 48:
        rem_mins = mins % 60
        return f"{hours}h {rem_mins}m ago" if rem_mins else f"{hours}h ago"
    days = hours // 24
    return f"{days}d ago"


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(65536), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _extract_runtime_paths(text: str) -> list[str]:
    """Extract AnisGuard runtime release or recovery directories mentioned in a config."""
    found: list[str] = []
    patterns = (
        re.compile(r'([A-Za-z]:\\[^"\'\s]+?runtime\\releases\\[^"\'\\\s]+)'),
        re.compile(r'(/[^"\'\s]+?/runtime/releases/[^"\'/\s]+)'),
        re.compile(r'(/[^"\'\s]+?/\.codex/recovery/[^"\'/\s]+(?:/[^"\'/\s]+)?)'),
    )
    for pat in patterns:
        for match in pat.findall(text):
            cleaned = match.rstrip("\\/,;)]}")
            if cleaned not in found:
                found.append(cleaned)
    return found


def _extract_scoped_gemini_text(raw: str, repo: Path) -> str:
    if not raw.strip().startswith("{"):
        return raw
    try:
        parsed = json.loads(raw)
        servers = parsed.get("mcpServers") or parsed.get("servers") or {}
        exact_chunks = [
            json.dumps(val)
            for val in servers.values()
            if isinstance(val, dict)
            and isinstance(val.get("env"), dict)
            and val["env"].get("ANISGUARD_REPO_ROOT") == str(repo)
        ]
        scoped_chunks = exact_chunks or [
            json.dumps(val)
            for val in servers.values()
            if str(repo) in json.dumps(val) or repo.name in json.dumps(val)
        ]
        return "\n".join(scoped_chunks)
    except (ValueError, TypeError):
        return raw


def _codex_block_matches_repo(block_text: str, repo: Path) -> bool:
    return (
        f'ANISGUARD_REPO_ROOT" = "{repo}"' in block_text
        or f'ANISGUARD_REPO_ROOT = "{repo}"' in block_text
        or f'cwd = "{repo}"' in block_text
    )


def _extract_scoped_codex_text(raw: str, repo: Path) -> str:
    scoped_blocks: list[str] = []
    current_block: list[str] = []
    in_mcp = False
    for line in raw.splitlines():
        stripped = line.strip()
        if stripped.startswith("["):
            if in_mcp and current_block:
                blk = "\n".join(current_block)
                if _codex_block_matches_repo(blk, repo):
                    scoped_blocks.append(blk)
            in_mcp = stripped.startswith("[mcp_servers.") and ".tools." not in stripped
            current_block = [line] if in_mcp else []
        elif in_mcp:
            current_block.append(line)
    if in_mcp and current_block:
        blk = "\n".join(current_block)
        if _codex_block_matches_repo(blk, repo):
            scoped_blocks.append(blk)
    return "\n".join(scoped_blocks)


def _relevant_client_config_text(name: str, cfg_path: Path, repo: Path) -> str:
    try:
        raw = cfg_path.read_text(encoding="utf-8", errors="ignore")
    except OSError:
        return ""
    if name == "gemini_global_mcp":
        return _extract_scoped_gemini_text(raw, repo)
    if name == "codex_global_config":
        return _extract_scoped_codex_text(raw, repo)
    return raw


def _summarize_client_binding_health(
    clients: list[dict[str, Any]],
    runtime_roots: list[str],
    recovery_clients: list[str],
) -> tuple[str, str, str | None, list[str]]:
    canonical_roots = [
        r for r in runtime_roots if ".codex/recovery/" not in r.replace("\\", "/")
    ]
    if recovery_clients:
        return (
            "degraded",
            f"Client binding(s) still point to .codex/recovery/: {', '.join(recovery_clients)}",
            "Re-sync client bindings to the canonical runtime/releases/ directory.",
            canonical_roots,
        )
    if len(set(runtime_roots)) > 1:
        return (
            "degraded",
            f"Clients point to {len(set(runtime_roots))} different runtime paths.",
            "Align all workspace clients onto one canonical runtime/releases/ path.",
            canonical_roots,
        )
    if canonical_roots:
        aligned = sum(1 for c in clients if c["runtime_root"])
        return (
            "ok",
            f"{aligned} client binding(s) aligned on {Path(canonical_roots[0]).name}.",
            None,
            canonical_roots,
        )
    present_count = sum(1 for c in clients if c["present"])
    status = "ok" if present_count > 0 else "degraded"
    summary = (
        f"{present_count} client config(s) present (local workspace binary mode)."
        if present_count
        else "No AI client bindings found for this repository yet."
    )
    fix = (
        None
        if present_count
        else "Run Setup / Connect Project from AnisGuard to bind your AI client."
    )
    return status, summary, fix, canonical_roots


CLAUDE_SETTINGS = ".claude/settings.local.json"


def _claude_connection(repo: Path, relative: str) -> tuple[bool, str]:
    """Return whether this Claude Code file connects AnisGuard, and any problem.

    Projects often have these files for other servers and settings.
    """
    from anisguard.platform import hook_harnesses

    path = repo / relative
    if not path.is_file():
        return False, ""
    try:
        config = json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError) as error:
        sys.stderr.write(f"[live_pulse] {relative} could not be read: {error}\n")
        return False, f"Claude Code's {relative} could not be read"
    config = config if isinstance(config, dict) else {}
    if relative == CLAUDE_SETTINGS:
        return hook_harnesses.has_managed_claude_hooks(config, repo), ""
    servers = config.get("mcpServers")
    entry = servers.get("anisguard-memory") if isinstance(servers, dict) else None
    return hook_harnesses.is_managed_claude_server(entry, repo), ""


def _inspect_client_bindings(repo: Path, home: Path) -> dict[str, Any]:
    candidates = [
        ("antigravity_hooks", repo / ".agents" / "hooks.json"),
        ("antigravity_local_mcp", repo / ".agents" / "mcp_config.json"),
        ("codex_hooks", repo / ".codex" / "hooks.json"),
        ("codex_config", repo / ".codex" / "config.toml"),
        ("codex_global_config", home / ".codex" / "config.toml"),
        ("vscode_mcp", repo / ".vscode" / "mcp.json"),
        ("claude_mcp", repo / ".mcp.json"),
        ("claude_hooks", repo / CLAUDE_SETTINGS),
        ("gemini_global_mcp", home / ".gemini" / "config" / "mcp_config.json"),
    ]
    clients: list[dict[str, Any]] = []
    runtime_roots: list[str] = []
    recovery_clients: list[str] = []

    for name, cfg_path in candidates:
        present = cfg_path.is_file()
        if name.startswith("claude_"):
            present, _ = _claude_connection(repo, cfg_path.relative_to(repo).as_posix())
        entry: dict[str, Any] = {
            "client": name,
            "path": str(cfg_path),
            "present": present,
            "runtime_root": None,
            "uses_recovery_path": False,
        }
        if present:
            roots = _extract_runtime_paths(
                _relevant_client_config_text(name, cfg_path, repo)
            )
            if roots:
                entry["runtime_root"] = roots[0]
                for root_path in roots:
                    if ".codex/recovery/" in root_path.replace("\\", "/"):
                        entry["uses_recovery_path"] = True
                        if name not in recovery_clients:
                            recovery_clients.append(name)
                    if root_path not in runtime_roots:
                        runtime_roots.append(root_path)
        clients.append(entry)

    status, summary, fix, canonical_roots = _summarize_client_binding_health(
        clients, runtime_roots, recovery_clients
    )
    return {
        "status": status,
        "summary": summary,
        "fix": fix,
        "aligned_runtime_root": canonical_roots[0]
        if canonical_roots
        else (runtime_roots[0] if runtime_roots else None),
        "distinct_runtimes": sorted(set(runtime_roots)),
        "recovery_clients": recovery_clients,
        "clients": clients,
    }


def _resolve_native_binary(
    repo: Path, runtime_root: str | None
) -> tuple[Path | None, str]:
    exe_names = (
        ("gem-core.exe", "gem-core")
        if os.name == "nt"
        else ("gem-core", "gem-core.exe")
    )
    search_order: list[tuple[Path, str]] = []
    if runtime_root:
        rt_dir = Path(runtime_root)
        for name in exe_names:
            search_order.append((rt_dir / name, "configured_sealed_runtime"))
    for name in exe_names:
        search_order.append((repo / name, "repo_root_binary"))
    if APP_ROOT != repo:
        for name in exe_names:
            search_order.append((APP_ROOT / name, "app_root_binary"))
    env_core = os.environ.get("ANISGUARD_EXPERIMENTAL_CORE", "").strip()
    if env_core:
        search_order.append((Path(env_core), "env_experimental_core"))
    for candidate, origin in search_order:
        if candidate.is_file():
            return candidate, origin
    return None, "missing"


def _newest_engine_source(repo: Path) -> tuple[str, float] | None:
    """Return (posix_rel_path, mtime) for the newest C++ engine source or header."""
    candidates: list[Path] = []
    main_cpp = repo / "gem-core.cpp"
    if main_cpp.is_file():
        candidates.append(main_cpp)
    src_core = repo / "src" / "core"
    if src_core.is_dir():
        for path in src_core.rglob("*"):
            if path.is_file() and path.suffix.lower() in _CPP_SOURCE_SUFFIXES:
                candidates.append(path)
    newest: tuple[str, float] | None = None
    for path in candidates:
        try:
            mtime = path.stat().st_mtime
        except OSError:
            continue
        rel = path.relative_to(repo).as_posix()
        if newest is None or mtime > newest[1]:
            newest = (rel, mtime)
    return newest


def _verify_runtime_manifest(
    rt_dir: Path,
) -> tuple[bool, bool, str | None, list[str]]:
    """Verify CONTEXT_RUNTIME.json SHA-256 hashes inside a sealed runtime dir."""
    manifest_path = rt_dir / "CONTEXT_RUNTIME.json"
    if not manifest_path.is_file():
        return False, False, None, []
    mismatched_files: list[str] = []
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        if not isinstance(manifest, dict):
            raise ValueError("CONTEXT_RUNTIME.json must be a JSON object")
        runtime_id = manifest.get("runtime_id")
        file_hashes = manifest.get("files") or manifest.get("file_hashes") or {}
        if not isinstance(file_hashes, dict) or not file_hashes:
            return True, False, runtime_id, mismatched_files
        for rel, meta in file_hashes.items():
            expected = meta.get("sha256") if isinstance(meta, dict) else meta
            if not isinstance(expected, str) or len(expected) != 64:
                continue
            target = rt_dir / rel
            if not target.is_file() or _sha256_file(target) != expected:
                mismatched_files.append(str(rel))
        return True, len(mismatched_files) == 0, runtime_id, mismatched_files
    except (OSError, ValueError, TypeError):
        return True, False, None, ["CONTEXT_RUNTIME.json (unreadable)"]


def _check_binary_staleness(
    repo: Path, binary_path: Path | None
) -> tuple[bool, str | None, str | None]:
    """Compare newest C++ source/header mtime against the native binary."""
    newest_source = _newest_engine_source(repo)
    if newest_source is None or binary_path is None:
        return False, None, None
    newest_rel, newest_mtime = newest_source
    try:
        if not binary_path.is_file():
            return False, None, None
        bin_mtime = binary_path.stat().st_mtime
    except OSError as exc:
        return False, None, f"Unable to stat {binary_path.name}: {exc}"
    if newest_mtime > bin_mtime + 2.0:
        reason = (
            f"{newest_rel} was edited more recently than {binary_path.name} "
            f"({int(newest_mtime - bin_mtime)}s newer)."
        )
        return True, reason, None
    return False, None, None


def _inspect_runtime_integrity(
    repo: Path, runtime_root: str | None, binary_path: Path | None
) -> dict[str, Any]:
    manifest_checked = False
    manifest_verified = False
    runtime_id = None
    mismatched_files: list[str] = []

    if runtime_root:
        manifest_checked, manifest_verified, runtime_id, mismatched_files = (
            _verify_runtime_manifest(Path(runtime_root))
        )

    # Stale-binary detection when inspecting the canonical AnisGuard source repo itself.
    source_newer_than_binary, stale_reason, bin_stat_error = _check_binary_staleness(
        repo, binary_path
    )

    uses_recovery = bool(
        runtime_root and ".codex/recovery/" in runtime_root.replace("\\", "/")
    )
    if uses_recovery:
        status = "degraded"
        summary = (
            f"Active runtime sits inside temporary .codex/recovery/: {runtime_root}"
        )
        fix = "Promote runtime into runtime/releases/<tag> and update client bindings."
    elif manifest_checked and not manifest_verified:
        status = "error"
        summary = f"Sealed runtime hash mismatch ({len(mismatched_files)} file(s)): {', '.join(mismatched_files[:3])}"
        fix = "Re-seal the runtime with scripts/prepare_context_runtime.py."
    elif bin_stat_error:
        status = "error"
        summary = bin_stat_error
        fix = "Verify permissions and path for the native gem-core binary."
    elif source_newer_than_binary:
        status = "degraded"
        summary = (
            stale_reason or "gem-core.cpp is newer than the active compiled binary."
        )
        fix = "Recompile gem-core and re-seal the canonical runtime release."
    elif manifest_verified:
        status = "ok"
        short_id = (runtime_id or "")[:12]
        summary = f"Sealed runtime verified (SHA-256 OK, id={short_id or 'ok'})."
        fix = None
    elif binary_path is not None:
        status = "ok"
        summary = f"Local native binary present ({binary_path.name}); standalone unsealed install."
        fix = None
    else:
        status = "error"
        summary = "No native gem-core binary found for this repository."
        fix = "Build gem-core (or copy AnisGuard-Release with gem-core.exe)."

    return {
        "status": status,
        "summary": summary,
        "fix": fix,
        "runtime_root": runtime_root,
        "runtime_id": runtime_id,
        "manifest_checked": manifest_checked,
        "manifest_hashes_verified": manifest_verified,
        "mismatched_files": mismatched_files,
        "uses_recovery_path": uses_recovery,
        "source_newer_than_binary": source_newer_than_binary,
        "stale_reason": stale_reason,
    }


def _build_native_probe_request(repo: Path) -> tuple[str, dict[str, str]]:
    requests = [
        {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "initialize",
            "params": {
                "protocolVersion": "2024-11-05",
                "capabilities": {},
                "clientInfo": {"name": "anisguard-live-pulse", "version": "1.0"},
            },
        },
        {
            "jsonrpc": "2.0",
            "id": 2,
            "method": "tools/call",
            "params": {
                "name": "get_memory_status",
                "arguments": {"repo_scope": str(repo)},
            },
        },
    ]
    payload = "\n".join(json.dumps(req) for req in requests) + "\n"
    env = dict(os.environ)
    env["ANISGUARD_REPO_ROOT"] = str(repo)
    env["ANISGUARD_HELA_MODE"] = "read_only"
    env["ANISGUARD_CONNECTED_SCOPE_READ_ONLY"] = "1"
    env["ANISGUARD_LIVE_PULSE_PROBE"] = "1"
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    if not env.get("ANISGUARD_GLOBAL_MEMORY_ROOT"):
        default_global = Path.home() / ".anisguard" / "memory" / "global"
        if default_global.is_dir():
            env["ANISGUARD_GLOBAL_MEMORY_ROOT"] = str(default_global.resolve())
    return payload, env


def _parse_probe_jsonrpc(stdout: str) -> dict[int, dict[str, Any]]:
    responses: dict[int, dict[str, Any]] = {}
    for line in stdout.splitlines():
        stripped = line.strip()
        if not stripped:
            continue
        try:
            obj = json.loads(stripped)
            if isinstance(obj, dict) and isinstance(obj.get("id"), int):
                responses[obj["id"]] = obj
        except ValueError:
            continue
    return responses


def _format_native_probe_verdict(
    repo: Path,
    binary_path: Path,
    binary_origin: str,
    elapsed_ms: float,
    init_resp: dict[str, Any],
    status_resp: dict[str, Any],
) -> dict[str, Any]:
    server_info = (init_resp.get("result") or {}).get("serverInfo") or {}
    raw_content = ((status_resp.get("result") or {}).get("content") or [{}])[0].get(
        "text", "{}"
    )
    try:
        mem = json.loads(raw_content) if isinstance(raw_content, str) else {}
    except ValueError:
        mem = {}

    mem_state = mem.get("state", "unknown")
    recovery = mem.get("recovery", "unknown")
    assoc = mem.get("association_memory") or {}
    consol = mem.get("hela_consolidation") or {}
    episodic = (mem.get("surfaces") or {}).get("episodic_memory") or {}
    active_ep = mem.get("active_episodes")
    archived_ep = mem.get("archived_episodes")
    if mem_state == "healthy" and recovery in ("none", None):
        status = "ok"
        summary = (
            f"Native MCP {server_info.get('version', '?')} live in {elapsed_ms:.0f} ms "
            f"(healthy, {active_ep} active / {archived_ep} archived episodes, "
            f"{assoc.get('nodes', 0)} HeLa nodes / {assoc.get('edges', 0)} edges)."
        )
        fix = None
    elif (
        not (repo / ".agents" / "memory").is_dir()
        and mem_state in ("unknown", "missing", "uninitialized", "disabled")
        and recovery in ("none", "unknown", None)
    ):
        status = "degraded"
        summary = (
            f"Native MCP {server_info.get('version', '?')} live in {elapsed_ms:.0f} ms; "
            "repository memory is not initialized yet."
        )
        fix = (
            "Open the AnisGuard Console and run Initialize Context or Deploy Shield "
            "to initialize .agents/memory/."
        )
    else:
        status = "error" if recovery not in ("none", None) else "degraded"
        summary = f"Engine answered in {elapsed_ms:.0f} ms, but memory state is '{mem_state}' (recovery={recovery})."
        fix = "Open Memory Health in the AnisGuard Console to review recovery or rotation."
    return {
        "status": status,
        "protocol_responsive": True,
        "binary_path": str(binary_path),
        "binary_origin": binary_origin,
        "native_version": server_info.get("version"),
        "elapsed_ms": elapsed_ms,
        "memory_state": mem_state,
        "recovery": recovery,
        "active_episodes": active_ep,
        "archived_episodes": archived_ep,
        "last_verified_checkpoint": episodic.get("last_verified_checkpoint"),
        "hela_nodes": assoc.get("nodes"),
        "hela_edges": assoc.get("edges"),
        "hela_retrievals": assoc.get("retrievals"),
        "hela_state": assoc.get("state"),
        "consolidation_pending_review": consol.get("pending_review", 0),
        "milestone_trigger": consol.get("milestone_trigger"),
        "genesis_present": (
            repo / ".agents" / "memory" / "project_genesis.md"
        ).is_file(),
        "summary": summary,
        "fix": fix,
    }


def _probe_native_engine(
    repo: Path, binary_path: Path | None, binary_origin: str
) -> dict[str, Any]:
    if binary_path is None or not binary_path.is_file():
        return {
            "status": "error",
            "protocol_responsive": False,
            "binary_path": None,
            "binary_origin": binary_origin,
            "elapsed_ms": None,
            "summary": "Native gem-core engine binary is missing.",
            "fix": "Compile gem-core or restore the release folder containing gem-core / gem-core.exe.",
        }
    payload, env = _build_native_probe_request(repo)
    started = time.monotonic()
    try:
        proc = subprocess.run(
            [str(binary_path), "mcp"],
            cwd=str(repo),
            env=env,
            input=payload,
            capture_output=True,
            text=True,
            timeout=ENGINE_TIMEOUT_SECONDS,
            check=False,
        )
    except subprocess.TimeoutExpired:
        return {
            "status": "error",
            "protocol_responsive": False,
            "binary_path": str(binary_path),
            "binary_origin": binary_origin,
            "elapsed_ms": round((time.monotonic() - started) * 1000, 1),
            "summary": f"gem-core timed out after {ENGINE_TIMEOUT_SECONDS:.0f}s.",
            "fix": "Check for a stuck process or corrupt index lock in .agents/working/.",
        }
    except OSError as exc:
        return {
            "status": "error",
            "protocol_responsive": False,
            "binary_path": str(binary_path),
            "binary_origin": binary_origin,
            "elapsed_ms": round((time.monotonic() - started) * 1000, 1),
            "summary": f"Failed to execute {binary_path.name}: {exc}",
            "fix": "Verify execute permissions and platform architecture for gem-core.",
        }

    elapsed_ms = round((time.monotonic() - started) * 1000, 1)
    responses = _parse_probe_jsonrpc(proc.stdout)
    init_resp = responses.get(1)
    status_resp = responses.get(2)
    if (
        not init_resp
        or "result" not in init_resp
        or not status_resp
        or "result" not in status_resp
    ):
        err_hint = (proc.stderr or "").strip().splitlines()[-1:] or [
            f"exit code {proc.returncode}"
        ]
        return {
            "status": "error",
            "protocol_responsive": False,
            "binary_path": str(binary_path),
            "binary_origin": binary_origin,
            "elapsed_ms": elapsed_ms,
            "summary": f"gem-core did not return valid MCP responses ({err_hint[0]}).",
            "fix": "Run python3 scripts/connect_anisguard.py to inspect the raw handshake error.",
        }
    return _format_native_probe_verdict(
        repo, binary_path, binary_origin, elapsed_ms, init_resp, status_resp
    )


def _hook_client_from_filename(filename: str) -> str:
    match = re.fullmatch(r"ordinary-turn-(.+)-v\d+\.json", filename)
    if match:
        return match.group(1)
    stem = Path(filename).stem
    return stem.removeprefix("ordinary-turn-") or filename


def _read_hook_activity_record(
    path: Path, now_ns: int
) -> tuple[dict[str, Any] | None, str | None]:
    """Read one hook activity file, returning (record, corrupt_filename)."""
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None, path.name
    if not isinstance(data, dict):
        return None, path.name
    wall_ns = data.get("observed_wall_ns")
    is_valid_wall = isinstance(wall_ns, (int, float)) and not isinstance(wall_ns, bool)
    age_s = max(0.0, (now_ns - wall_ns) / 1e9) if is_valid_wall else None
    observed_at = _iso_utc(wall_ns / 1e9) if is_valid_wall else None
    host = _hook_client_from_filename(path.name)
    raw_client = data.get("client")
    client = raw_client if isinstance(raw_client, str) and raw_client else host
    raw_status = data.get("status")
    record_status = (
        raw_status if isinstance(raw_status, str) and raw_status else "unknown"
    )
    return (
        {
            "client": client,
            "status": record_status,
            "observed_at": observed_at,
            "age_seconds": round(age_s, 1) if age_s is not None else None,
            "age_human": _human_age(age_s),
            "context_bytes": data.get("context_bytes"),
            "context_limit_bytes": data.get("context_limit_bytes"),
        },
        None,
    )


def _scan_hook_activity_dir(
    activity_dir: Path, now_ns: int
) -> tuple[list[dict[str, Any]], list[str]]:
    """Scan .agents/working/ordinary-activity/ for valid and corrupt records."""
    records: list[dict[str, Any]] = []
    corrupt_files: list[str] = []
    if activity_dir.is_dir():
        try:
            candidates = sorted(activity_dir.glob("ordinary-turn-*.json"))
        except OSError:
            return records, ["ordinary-activity (unreadable)"]
        for path in candidates:
            rec, corrupt_name = _read_hook_activity_record(path, now_ns)
            if rec is not None:
                records.append(rec)
            if corrupt_name is not None:
                corrupt_files.append(corrupt_name)
    elif activity_dir.exists() or activity_dir.is_symlink():
        corrupt_files.append("ordinary-activity (not a directory)")
    records.sort(
        key=lambda r: r["age_seconds"] if r["age_seconds"] is not None else 1e18
    )
    return records, corrupt_files


def _format_hook_ready_note(latest: dict[str, Any]) -> str:
    age = latest["age_seconds"]
    freshness = (
        "fresh"
        if age is not None and age <= HOOK_FRESH_SECONDS
        else ("recent" if age is not None and age <= HOOK_RECENT_SECONDS else "idle")
    )
    ctx_bytes = latest.get("context_bytes")
    ctx_limit = latest.get("context_limit_bytes")
    valid_bytes = (
        type(ctx_bytes) is int
        and ctx_bytes > 0
        and type(ctx_limit) is int
        and ctx_limit > 0
    )
    ctx_note = f" ({ctx_bytes:,} / {ctx_limit:,} B)" if valid_bytes else ""
    return (
        f"Last fired {latest['age_human']} via {latest['client']} -> "
        f"context_ready{ctx_note} [{freshness}]"
    )


def _read_hook_health_and_budget(
    repo: Path,
) -> tuple[dict[str, Any], int, dict[str, Any]]:
    hook_health: dict[str, Any] = {}
    hh_path = repo / ".agents" / "working" / "hook-health-v1.json"
    if hh_path.is_file() and not hh_path.is_symlink():
        try:
            parsed_hh = json.loads(hh_path.read_text(encoding="utf-8"))
            if isinstance(parsed_hh, dict):
                hook_health = parsed_hh
        except (OSError, json.JSONDecodeError) as exc:
            sys.stderr.write(f"[live_pulse] hook-health read failed: {exc}\n")
    schema_mismatch_count = int(hook_health.get("schema_mismatch_count") or 0)
    token_budget_info: dict[str, Any] = {}
    try:
        from anisguard.core import token_budget as _tb

        token_budget_info = _tb.summarize_token_budget(repo)
    except (ImportError, OSError, ValueError):
        # silent-fallback-allow: optional token_budget module on legacy repos
        token_budget_info = {}
    return hook_health, schema_mismatch_count, token_budget_info


def _inspect_hook_activity(repo: Path) -> dict[str, Any]:
    activity_dir = repo / ".agents" / "working" / "ordinary-activity"
    claude_hooks, claude_problem = _claude_connection(repo, CLAUDE_SETTINGS)
    hooks_configured = (
        (repo / ".agents" / "hooks.json").is_file()
        or (repo / ".codex" / "hooks.json").is_file()
        or claude_hooks
    )
    records, corrupt_files = _scan_hook_activity_dir(activity_dir, time.time_ns())
    latest = records[0] if records else None
    corrupt_note = (
        f"corrupt activity file(s): {', '.join(corrupt_files)}" if corrupt_files else ""
    )
    corrupt_fix = (
        "Remove or regenerate corrupt files in .agents/working/ordinary-activity/ "
        "and send an ordinary chat turn to refresh hook telemetry."
    )

    if latest is None and corrupt_files:
        status = "error"
        summary = f"Corrupt hook activity file(s) with no valid telemetry: {', '.join(corrupt_files)}."
        fix: str | None = corrupt_fix
    elif latest is None:
        status = "degraded" if hooks_configured else "ok"
        summary = (
            "Hooks are registered, but no live turn has been recorded yet."
            if hooks_configured
            else "No startup hooks configured for this repo (MCP-only mode)."
        )
        fix = (
            "Send one ordinary chat message in this repo to confirm the hook fires."
            if hooks_configured
            else None
        )
    elif latest["status"] != "context_ready":
        status = "error"
        summary = (
            f"Last {latest['client']} hook ({latest['age_human']}) failed with "
            f"status '{latest['status']}'"
            + (f"; {corrupt_note}." if corrupt_note else ".")
        )
        fix = (
            "Run scripts/ordinary_chat_context.py on a test event to inspect the error."
        )
        if corrupt_files:
            fix = f"{fix} Clean corrupt files in .agents/working/ordinary-activity/."
    else:
        base_summary = _format_hook_ready_note(latest)
        status = "degraded" if corrupt_files else "ok"
        summary = (
            f"{base_summary}, but {corrupt_note}."
            if corrupt_files
            else f"{base_summary}."
        )
        fix = corrupt_fix if corrupt_files else None

    if claude_problem:
        status = "degraded" if status == "ok" else status
        summary = f"{summary} {claude_problem}, so its hooks could not be checked."
        fix = fix or f"Correct {CLAUDE_SETTINGS}, then check again."

    hook_health, schema_mismatch_count, token_budget_info = (
        _read_hook_health_and_budget(repo)
    )
    if schema_mismatch_count > 0:
        status = "degraded" if status == "ok" else status
        summary = (
            f"{summary} [hook schema_mismatch_count={schema_mismatch_count}"
            f" last={hook_health.get('last_mismatch_tool', '')}]"
        )
        fix = (
            fix
            or "Inspect .agents/working/hook-health-v1.json and add the host tool's path key to scripts/hook_capture.py."
        )

    return {
        "status": status,
        "hooks_configured": hooks_configured,
        "latest": latest,
        "clients": records,
        "corrupt_files": corrupt_files,
        "schema_mismatch_count": schema_mismatch_count,
        "hook_health": hook_health,
        "token_budget": token_budget_info,
        "summary": summary,
        "fix": fix,
    }


def _resolve_effective_packet_cap(
    cfg: dict[str, Any],
) -> tuple[int | None, str | None]:
    """Compute canonical effective continuity packet cap via workflow_profiles."""
    if str(APP_ROOT) not in sys.path:
        sys.path.insert(0, str(APP_ROOT))
    from anisguard.core import workflow_profiles

    try:
        contract = workflow_profiles.load_workflow_contract(str(APP_ROOT))
    except workflow_profiles.WorkflowConfigError:
        raw_cap = cfg.get("continuity_packet_max_bytes")
        return (raw_cap if type(raw_cap) is int else None), None
    try:
        evidence = workflow_profiles.applied_evidence_preference(cfg, contract)
    except workflow_profiles.WorkflowConfigError as exc:
        return None, str(exc)
    return int(evidence["continuity_packet_max_bytes"]), None


def _inspect_shield_config(repo: Path) -> dict[str, Any]:
    """Inspect .agents/shield_config.json without crashing on non-dict JSON."""
    shield_cfg_path = repo / ".agents" / "shield_config.json"
    result: dict[str, Any] = {
        "present": shield_cfg_path.is_file(),
        "valid": False,
        "error": None,
        "continuity_packet_max_bytes": None,
        "context_limit_percent": None,
        "effective_packet_cap_bytes": None,
        "read_only_peer_repos": [],
    }
    if not shield_cfg_path.exists() and not shield_cfg_path.is_symlink():
        return result
    if not shield_cfg_path.is_file():
        result["error"] = "not a regular file"
        return result
    try:
        cfg = json.loads(shield_cfg_path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        result["error"] = str(exc)
        return result
    if not isinstance(cfg, dict):
        result["error"] = "expected a JSON object"
        return result
    peers = cfg.get("read_only_peer_repos")
    if isinstance(peers, list):
        result["read_only_peer_repos"] = [str(p) for p in peers]
    raw_cap = cfg.get("continuity_packet_max_bytes")
    raw_percent = cfg.get("context_limit_percent")
    result["continuity_packet_max_bytes"] = raw_cap if type(raw_cap) is int else None
    result["context_limit_percent"] = raw_percent if type(raw_percent) is int else None
    effective_cap, cap_error = _resolve_effective_packet_cap(cfg)
    result["effective_packet_cap_bytes"] = effective_cap
    if cap_error:
        result["error"] = cap_error
        return result
    result["valid"] = True
    return result


def _run_git_command(repo: Path, args: list[str]) -> tuple[str | None, str | None]:
    """Run one git command in repo, returning (stdout, error_message)."""
    try:
        proc = subprocess.run(
            ["git", *args],
            cwd=str(repo),
            capture_output=True,
            text=True,
            timeout=5,
            check=False,
        )
    except subprocess.TimeoutExpired:
        return None, f"git {' '.join(args)} timed out after 5s"
    except (OSError, subprocess.SubprocessError) as exc:
        return None, f"git {' '.join(args)} failed: {exc}"
    if proc.returncode != 0:
        detail = (proc.stderr or proc.stdout or "").strip() or f"exit {proc.returncode}"
        return None, f"git {' '.join(args)} exited {proc.returncode}: {detail}"
    return proc.stdout, None


def _inspect_git_hygiene(repo: Path) -> dict[str, Any]:
    """Distinguish a non-git folder from a broken .git repository."""
    git_marker = repo / ".git"
    result: dict[str, Any] = {
        "git_branch": None,
        "git_head": None,
        "git_dirty_count": None,
        "git_error": None,
    }
    if not git_marker.exists() and not git_marker.is_symlink():
        return result
    branch_out, err = _run_git_command(repo, ["rev-parse", "--abbrev-ref", "HEAD"])
    if err or branch_out is None:
        result["git_error"] = err or "git rev-parse HEAD failed"
        return result
    result["git_branch"] = branch_out.strip()
    head_out, err = _run_git_command(repo, ["rev-parse", "--short", "HEAD"])
    if err or head_out is None:
        result["git_error"] = err or "git rev-parse --short HEAD failed"
        return result
    result["git_head"] = head_out.strip()
    status_out, err = _run_git_command(repo, ["status", "--short"])
    if err or status_out is None:
        result["git_error"] = err or "git status --short failed"
        return result
    result["git_dirty_count"] = len(
        [line for line in status_out.splitlines() if line.strip()]
    )
    return result


def _format_packet_cap_note(cfg_info: dict[str, Any]) -> str:
    continuity_cap = cfg_info["continuity_packet_max_bytes"]
    effective_cap = cfg_info["effective_packet_cap_bytes"]
    percent = cfg_info["context_limit_percent"]
    if continuity_cap is not None:
        return f", packet cap {continuity_cap} B"
    if effective_cap is not None and percent is not None:
        return f", packet cap {effective_cap} B ({percent}% context limit)"
    if effective_cap is not None:
        return f", default packet cap {effective_cap} B"
    return ""


def _inspect_workspace_hygiene(repo: Path) -> dict[str, Any]:
    cfg_info = _inspect_shield_config(repo)
    git_info = _inspect_git_hygiene(repo)
    git_branch = git_info["git_branch"]
    git_head = git_info["git_head"]
    dirty_count = git_info["git_dirty_count"]
    git_error = git_info["git_error"]
    peer_repos = cfg_info["read_only_peer_repos"]
    peer_note = f", {len(peer_repos)} read-only peer(s)" if peer_repos else ""
    cap_note = _format_packet_cap_note(cfg_info)

    if git_branch:
        git_note = f"git {git_branch}@{git_head} ({dirty_count} uncommitted)"
    elif git_error:
        git_note = f"git error: {git_error}"
    else:
        git_note = "non-git folder"

    if cfg_info["error"]:
        status = "error"
        git_suffix = f"; git check also failed: {git_error}" if git_error else ""
        summary = (
            f".agents/shield_config.json is invalid: {cfg_info['error']}{git_suffix}."
        )
        fix: str | None = "Repair or restore .agents/shield_config.json from backup."
    elif not cfg_info["present"]:
        status = "degraded"
        if git_error:
            summary = f".agents/shield_config.json is missing and git check failed: {git_error}."
            fix = (
                "Create .agents/shield_config.json via Setup / Deploy Shield and "
                "verify git is working in this repository."
            )
        else:
            summary = f".agents/shield_config.json is missing ({git_note}{peer_note})."
            fix = "Run Setup / Deploy Shield (or save Live Settings) to create .agents/shield_config.json."
    elif git_error:
        status = "degraded"
        summary = (
            f"Config valid, but git check failed: {git_error}{cap_note}{peer_note}."
        )
        fix = "Verify git is installed and .git is intact (run git status in this repository)."
    else:
        status = "ok"
        summary = f"Config OK ({git_note}{cap_note}{peer_note})."
        fix = None

    return {
        "status": status,
        "shield_config_present": cfg_info["present"],
        "shield_config_valid": cfg_info["valid"],
        "config_error": cfg_info["error"],
        "continuity_packet_max_bytes": cfg_info["continuity_packet_max_bytes"],
        "context_limit_percent": cfg_info["context_limit_percent"],
        "effective_packet_cap_bytes": cfg_info["effective_packet_cap_bytes"],
        "read_only_peer_repos": peer_repos,
        "git_branch": git_branch,
        "git_head": git_head,
        "git_dirty_count": dirty_count,
        "git_error": git_error,
        "summary": summary,
        "fix": fix,
    }


def collect_live_pulse(
    repo_scope: str | Path | None = None, *, home_dir: Path | None = None
) -> dict[str, Any]:
    """Run all five live truth probes for one repository and return a single verdict."""
    target = Path(repo_scope) if repo_scope else APP_ROOT
    checked_at = _iso_utc()
    if not target.exists() or not target.is_dir():
        return {
            "success": False,
            "schema_version": 1,
            "checked_at": checked_at,
            "repo_scope": str(target),
            "verdict": "OFF_OR_BROKEN",
            "verdict_label": "OFF / BROKEN",
            "headline": f"Repository folder does not exist: {target}",
            "next_fix": "Select an existing project folder.",
            "gates": {},
        }

    repo = target.resolve()
    home = (home_dir or Path.home()).resolve()

    clients_gate = _inspect_client_bindings(repo, home)
    runtime_root = clients_gate.get("aligned_runtime_root")
    binary_path, binary_origin = _resolve_native_binary(repo, runtime_root)
    runtime_gate = _inspect_runtime_integrity(repo, runtime_root, binary_path)
    engine_gate = _probe_native_engine(repo, binary_path, binary_origin)
    hook_gate = _inspect_hook_activity(repo)
    workspace_gate = _inspect_workspace_hygiene(repo)

    gates = {
        "engine": engine_gate,
        "hook": hook_gate,
        "runtime": runtime_gate,
        "clients": clients_gate,
        "workspace": workspace_gate,
    }

    gate_statuses = [g["status"] for g in gates.values()]
    action_items = [
        {
            "gate": name,
            "status": gate["status"],
            "summary": gate["summary"],
            "fix": gate["fix"],
        }
        for name, gate in gates.items()
        if gate["status"] != "ok"
    ]

    if engine_gate["status"] == "error" or "error" in gate_statuses:
        verdict = "OFF_OR_BROKEN"
        verdict_label = "OFF / BROKEN"
        primary = next(
            (a for a in action_items if a["status"] == "error"), action_items[0]
        )
        headline = f"Action needed ({primary['gate']}): {primary['summary']}"
        next_fix = primary.get("fix")
    elif "degraded" in gate_statuses:
        verdict = "DEGRADED"
        verdict_label = "DEGRADED"
        primary = action_items[0]
        headline = f"Engine alive, but {len(action_items)} check(s) need attention: {primary['summary']}"
        next_fix = primary.get("fix")
    else:
        verdict = "WORKING"
        verdict_label = "WORKING"
        hook_bit = (
            f"hook fired {hook_gate['latest']['age_human']}"
            if hook_gate.get("latest")
            else "MCP ready"
        )
        headline = (
            f"Verified live: gem-core answered in {engine_gate['elapsed_ms']:.0f} ms, "
            f"{hook_bit}, {engine_gate.get('active_episodes', 0)} active episodes, "
            f"{engine_gate.get('hela_nodes', 0)} HeLa nodes."
        )
        next_fix = None

    return {
        "success": True,
        "schema_version": 1,
        "checked_at": checked_at,
        "repo_scope": str(repo),
        "verdict": verdict,
        "verdict_label": verdict_label,
        "headline": headline,
        "next_fix": next_fix,
        "action_items": action_items,
        "gates": gates,
    }


def _read_working_json_fast(path: Path) -> dict[str, Any]:
    if not path.is_file() or path.is_symlink():
        return {}
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
        return raw if isinstance(raw, dict) else {}
    except (OSError, json.JSONDecodeError):
        # silent-fallback-allow: statusline reads optional local working telemetry files
        return {}


def _format_compact_tokens(tokens: int) -> str:
    if tokens >= 1_000_000:
        val = tokens / 1_000_000.0
        return f"{val:.0f}M" if abs(val - round(val)) < 0.05 else f"{val:.1f}M"
    if tokens >= 1_000:
        return f"{round(tokens / 1_000.0):.0f}k"
    return str(max(0, tokens))


_STATUSLINE_STALE_SECONDS = 7 * 24 * 3600
_STATUSLINE_MAX_CHARS = 96


def _is_statusline_disabled(repo: Path) -> bool:
    if os.environ.get("ANISGUARD_DISABLED", "").strip().lower() in {
        "1",
        "true",
        "yes",
        "on",
    }:
        return True
    cfg = _read_working_json_fast(repo / ".agents" / "shield_config.json")
    return cfg.get("enabled") is False


def _latest_telemetry_age_seconds(
    *timestamps: Any, now_ts: float | None = None
) -> float | None:
    newest: float | None = None
    for raw in timestamps:
        if not isinstance(raw, str) or not raw.strip():
            continue
        try:
            dt = datetime.fromisoformat(raw.strip().replace("Z", "+00:00"))
            ts = dt.timestamp()
        except ValueError:
            continue
        if newest is None or ts > newest:
            newest = ts
    if newest is None:
        return None
    ref = time.time() if now_ts is None else now_ts
    return max(0.0, ref - newest)


def _classify_statusline_health(
    repo: Path,
    tb: dict[str, Any],
    hh: dict[str, Any],
    route: dict[str, Any],
    epoch_data: dict[str, Any],
) -> tuple[str, str]:
    if _is_statusline_disabled(repo):
        return "OFF", "disabled"
    if not (repo / ".agents").is_dir():
        return "UNKNOWN", "uninitialized_repo"
    mismatches = int(hh.get("schema_mismatch_count") or 0)
    total_events = int(hh.get("total_events") or 0)
    zone = str(tb.get("zone") or "healthy")
    degraded = route.get("degraded_signals")
    has_degraded = isinstance(degraded, list) and len(degraded) > 0
    if mismatches > 0 or zone in {"soft_flush", "auto_compact_ready"} or has_degraded:
        return "WARN", "budget_or_hook_warning"
    has_any_signal = (
        bool(tb.get("active"))
        or total_events > 0
        or bool(route)
        or int(epoch_data.get("epoch") or 0) > 0
    )
    if not has_any_signal:
        return "UNKNOWN", "no_telemetry_yet"
    age_s = _latest_telemetry_age_seconds(
        hh.get("last_event_at") or hh.get("updated_at"),
        tb.get("updated_at"),
        route.get("timestamp") or route.get("updated_at"),
        epoch_data.get("updated_at"),
    )
    if age_s is not None and age_s > _STATUSLINE_STALE_SECONDS:
        return "STALE", "telemetry_older_than_7d"
    return "OK", "healthy"


def collect_statusline(repo_root: str | Path) -> dict[str, Any]:
    """Zero-network, zero-subprocess local telemetry snapshot (<5 ms) for statuslines."""
    repo = Path(repo_root).resolve()
    working = repo / ".agents" / "working"

    from anisguard.core import token_budget as _tb

    tb = _tb.summarize_token_budget(repo)
    epoch_data = _tb.read_cache_epoch(repo)
    hh = _read_working_json_fast(working / "hook-health-v1.json")
    route = _read_working_json_fast(working / "last-turn-route-v1.json")
    seq = _read_working_json_fast(working / "sequential-workflow-v1.json")
    elastic = _read_working_json_fast(working / "elastic-budget-state-v1.json")

    mismatches = int(hh.get("schema_mismatch_count") or 0)
    total_events = int(hh.get("total_events") or 0)
    trials = int(seq.get("shadow_trials") or 0)
    hits = int(seq.get("shadow_hits") or seq.get("shadow_top3_hits") or 0)
    seq_pct = round((hits / trials) * 100.0, 1) if trials > 0 else None
    cg = route.get("cognitive_gear")
    gear_name = (
        str(cg.get("gear") or cg.get("name") or "")
        if isinstance(cg, dict)
        else str(route.get("gear") or "")
    ) or "idle"
    zone = str(tb.get("zone") or "healthy")
    health_tag, health_reason = _classify_statusline_health(
        repo, tb, hh, route, epoch_data
    )
    return {
        "schema_version": 2,
        "repo_scope": str(repo),
        "health": health_tag,
        "health_reason": health_reason,
        "used_tokens": int(tb.get("used_tokens") or 0),
        "window_tokens": int(tb.get("window_tokens") or 128_000),
        "percent": float(tb.get("percent") or 0.0),
        "zone": zone,
        "gear": gear_name[:24],
        "hook_events": total_events,
        "hook_mismatches": mismatches,
        "cache_epoch": int(epoch_data.get("epoch") or 0),
        "seq_hit_percent": seq_pct,
        "elastic_regime": str(elastic.get("last_regime") or "")[:24],
    }


def format_statusline(info: dict[str, Any]) -> str:
    """Format a compact strictly <=96-char single-line AnisGuard status string."""
    used = _format_compact_tokens(int(info.get("used_tokens") or 0))
    win = _format_compact_tokens(int(info.get("window_tokens") or 128_000))
    pct = round(float(info.get("percent") or 0.0))
    health = str(info.get("health") or "UNKNOWN").replace("\n", " ").strip()[:10]
    gear = str(info.get("gear") or "idle").replace("\n", " ").strip()[:16]
    parts = [
        f"AG [{health}] {pct}% ({used}/{win})",
        f"gear:{gear}",
        f"hooks:{int(info.get('hook_events') or 0)}({int(info.get('hook_mismatches') or 0)}err)",
        f"e{int(info.get('cache_epoch') or 0)}",
    ]
    optional: list[str] = []
    if info.get("seq_hit_percent") is not None:
        optional.append(f"seq:{round(float(info['seq_hit_percent']))}%")
    if info.get("elastic_regime"):
        regime = str(info["elastic_regime"]).replace("\n", " ").strip()[:18]
        optional.append(f"bud:{regime}")
    for opt in optional:
        candidate = " | ".join([*parts, opt])
        if len(candidate) <= _STATUSLINE_MAX_CHARS:
            parts.append(opt)
    line = " | ".join(parts).replace("\n", " ")
    if len(line) > _STATUSLINE_MAX_CHARS:
        line = line[: _STATUSLINE_MAX_CHARS - 3].rstrip() + "..."
    return line


def explain_last_turn(repo_root: str | Path) -> dict[str, Any]:
    """Read-only per-turn explanation combining route, LOD snapshot, elastic budget, and status."""
    repo = Path(repo_root).resolve()
    working = repo / ".agents" / "working"
    route = _read_working_json_fast(working / "last-turn-route-v1.json")
    elastic = _read_working_json_fast(working / "elastic-budget-state-v1.json")
    lod_state = _read_working_json_fast(
        working / "ordinary-activity" / "ordinary-lod-state-v1.json"
    )
    latest_lod_session = ""
    latest_lod: dict[str, Any] = {}
    if isinstance(lod_state, dict) and lod_state:
        latest_lod_session = str(list(lod_state.keys())[-1])
        val = lod_state.get(latest_lod_session)
        if isinstance(val, dict):
            latest_lod = {
                "cache_epoch": val.get("cache_epoch", 0),
                "delivered_bytes": val.get("delivered_bytes", 0),
                "budget_bytes": val.get("budget_bytes", 0),
                "lod_clamped": bool(val.get("lod_clamped", False)),
                "delivered_files": sorted(
                    (val.get("delivered_file_hashes") or {}).keys()
                )[:12],
            }
    status = collect_statusline(repo)
    return {
        "schema_version": 1,
        "repo_scope": str(repo),
        "statusline": format_statusline(status),
        "health": status["health"],
        "health_reason": status["health_reason"],
        "route": {
            "gear": status["gear"],
            "degraded_signals": route.get("degraded_signals") or [],
            "updated_at": str(route.get("timestamp") or route.get("updated_at") or ""),
        },
        "elastic": {
            "mode": str(elastic.get("last_mode") or ""),
            "regime": str(elastic.get("last_regime") or ""),
        },
        "latest_lod_session": latest_lod_session,
        "latest_lod": latest_lod,
    }
