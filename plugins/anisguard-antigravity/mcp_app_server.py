#!/usr/bin/env python3
"""AnisGuard Native Antigravity 2.0 MCP App Server (SEP-1865 ui:// resource).

Renders Live Truth Pulse, Unified Learning & Cold Archive health, Suitcase Skill/MCP
Token Budget, Linked Workspaces, and Swarm Worker Briefs natively inside Antigravity's
side pane (aux_pane) and left sidebar (global) using zero-token app-only tools.
"""

from __future__ import annotations

import argparse
import json
import os
import signal
import sys
from pathlib import Path
from typing import Any

PLUGIN_ROOT = Path(__file__).resolve().parent
_ENV_REPO = os.environ.get("ANISGUARD_REPO_ROOT")


def _detect_repo_candidate() -> Path:
    candidates = []
    if _ENV_REPO:
        candidates.append(Path(_ENV_REPO).expanduser().resolve())
    candidates.append(PLUGIN_ROOT.parent.parent)
    candidates.append(Path.cwd().resolve())
    for cand in candidates:
        if (cand / "anisguard" / "core" / "live_pulse.py").is_file() or (
            cand / "live_pulse.py"
        ).is_file():
            return cand
    return PLUGIN_ROOT.parent.parent


REPO_CANDIDATE = _detect_repo_candidate()
if (
    (REPO_CANDIDATE / "anisguard" / "core" / "live_pulse.py").is_file()
    or (REPO_CANDIDATE / "live_pulse.py").is_file()
) and str(REPO_CANDIDATE) not in sys.path:
    sys.path.insert(0, str(REPO_CANDIDATE))

APP_URI = "ui://anisguard/dashboard.html"
PROTOCOL_VERSION = "2024-11-05"
SUPPORTED_PROTOCOL_VERSIONS = (
    "2024-11-05",
    "2025-03-26",
    "2025-06-18",
    "2025-11-25",
)
try:
    from anisguard_contract import PRODUCT_VERSION as _MCP_APP_VERSION
except ImportError:
    # silent-fallback-allow: standalone plugin execution without root contract module
    _MCP_APP_VERSION = "3.5.0"

SERVER_INFO = {"name": "anisguard-mcp-app", "version": _MCP_APP_VERSION}
_TRUTHY_ENV = frozenset({"1", "true", "yes", "on"})
_MAX_WIRE_LINE_BYTES = 4 * 1024 * 1024


def _is_observer_or_read_only() -> bool:
    return any(
        os.environ.get(key, "").strip().lower() in _TRUTHY_ENV
        for key in ("ANISGUARD_OBSERVER_MODE", "ANISGUARD_CONNECTED_SCOPE_READ_ONLY")
    )


def _sanitize_utf8_json(text: str) -> str:
    """Replace lone UTF-16 surrogates so JSON-RPC stdout is always valid RFC-3629 UTF-8."""
    return text.encode("utf-8", errors="replace").decode("utf-8")


def _negotiate_protocol_version(params: dict[str, Any]) -> str:
    requested = params.get("protocolVersion")
    if isinstance(requested, str) and requested in SUPPORTED_PROTOCOL_VERSIONS:
        return requested
    return PROTOCOL_VERSION


def _is_valid_repo_dir(path: Path) -> bool:
    if path.is_symlink() or not path.is_dir():
        return False
    return (
        (path / ".agents").is_dir()
        or (path / ".git").exists()
        or (path / "anisguard" / "core" / "live_pulse.py").is_file()
    )


def _resolve_repo(raw: str | None) -> Path:
    if raw and isinstance(raw, str) and raw.strip() and "\x00" not in raw:
        candidate = Path(raw.strip()).expanduser()
        if not candidate.is_symlink():
            resolved = candidate.resolve()
            if _is_valid_repo_dir(resolved):
                return resolved
    env_repo = os.environ.get("ANISGUARD_REPO_ROOT")
    if env_repo and "\x00" not in env_repo:
        candidate = Path(env_repo).expanduser()
        if not candidate.is_symlink():
            resolved = candidate.resolve()
            if resolved.is_dir():
                return resolved
    if (REPO_CANDIDATE / "anisguard" / "core" / "live_pulse.py").is_file() or (
        REPO_CANDIDATE / "live_pulse.py"
    ).is_file():
        return REPO_CANDIDATE
    return Path.cwd().resolve()


def _load_app_html() -> str:
    override = os.environ.get("ANISGUARD_MCP_APP_HTML")
    html_path = Path(override) if override else (PLUGIN_ROOT / "ui_app.html")
    return html_path.read_text(encoding="utf-8")


def _tool_definitions() -> list[dict[str, Any]]:
    pane_meta = {
        "ui": {"resourceUri": APP_URI},
        "com.google.antigravity/ui": {
            "entrypoints": [
                {"type": "aux_pane", "title": "AnisGuard"},
                {"type": "global", "title": "AnisGuard"},
            ]
        },
    }
    app_only = {"ui": {"visibility": ["app"]}}
    return [
        {
            "name": "open_anisguard_console",
            "title": "AnisGuard Console",
            "description": "Open the interactive AnisGuard Live Truth Pulse, Unified Learning, Token Budget, Cold Archive, and Skill Vault dashboard in the Antigravity side pane.",
            "inputSchema": {
                "type": "object",
                "properties": {
                    "repo_scope": {
                        "type": "string",
                        "description": "Optional repository path",
                    }
                },
            },
            "_meta": pane_meta,
        },
        {
            "name": "search_skill_vault",
            "title": "Search On-Demand Skill Vault",
            "description": "Search all 150+ installed, disabled, and vaulted Antigravity skills (chemistry, genomics, flutter, firebase, data-agent-kit, etc.) via BM25 without loading skill bodies into every turn.",
            "inputSchema": {
                "type": "object",
                "properties": {
                    "query": {
                        "type": "string",
                        "description": "Capability or domain keywords to search",
                    },
                    "plugin": {
                        "type": "string",
                        "description": "Optional plugin filter",
                    },
                    "limit": {
                        "type": "integer",
                        "description": "Max matches (default 8)",
                    },
                },
                "required": ["query"],
            },
        },
        {
            "name": "load_vault_skill",
            "title": "Load Vault Skill Transiently",
            "description": "Transiently load ONE matching SKILL.md from the Skill Vault (even from disabled plugins) for the current turn only, with zero permanent prompt bloat.",
            "inputSchema": {
                "type": "object",
                "properties": {
                    "skill_id": {
                        "type": "string",
                        "description": "Exact skill_id or skill name from search_skill_vault",
                    },
                    "include_references": {
                        "type": "boolean",
                        "description": "Include up to 12 KB of sibling references",
                    },
                },
                "required": ["skill_id"],
            },
        },
        {
            "name": "console_admin_router",
            "title": "AnisGuard Console Admin Router",
            "description": "Domain-collapsed console/admin inspection door (doctor, hela, settings, liaison, library, nuance). Call domain='help' to load available verbs on demand with zero Turn-1 bloat.",
            "inputSchema": {
                "type": "object",
                "properties": {
                    "domain": {
                        "type": "string",
                        "enum": [
                            "help",
                            "doctor",
                            "hela",
                            "settings",
                            "liaison",
                            "library",
                            "nuance",
                        ],
                    },
                    "operation": {
                        "type": "string",
                        "maxLength": 48,
                        "description": "Domain verb (omit or pass 'help' to list verbs).",
                    },
                    "repo_scope": {"type": "string", "maxLength": 260},
                    "payload": {"type": "object"},
                },
                "required": ["domain"],
            },
        },
        {
            "name": "app_skill_vault",
            "description": "App-only zero-token Skill Vault plugin token-savings overview and live search.",
            "inputSchema": {
                "type": "object",
                "properties": {
                    "action": {
                        "type": "string",
                        "enum": ["plugins", "search", "load", "reindex"],
                    },
                    "query": {"type": "string"},
                    "skill_id": {"type": "string"},
                    "repo_scope": {"type": "string"},
                },
            },
            "_meta": app_only,
        },
        {
            "name": "app_live_dashboard",
            "description": "App-only zero-token refresh of Live Truth Pulse, Unified Learning, Cold Archive, and Linked Workspaces.",
            "inputSchema": {
                "type": "object",
                "properties": {"repo_scope": {"type": "string"}},
            },
            "_meta": app_only,
        },
        {
            "name": "app_context_overhead",
            "description": "App-only zero-token Suitcase & Skill Token Budget audit.",
            "inputSchema": {
                "type": "object",
                "properties": {"repo_scope": {"type": "string"}},
            },
            "_meta": app_only,
        },
        {
            "name": "app_search_cold_archive",
            "description": "App-only zero-token search of the Zstd-compressed Bi-Temporal cold archive.",
            "inputSchema": {
                "type": "object",
                "properties": {
                    "repo_scope": {"type": "string"},
                    "query": {"type": "string"},
                    "limit": {"type": "integer"},
                },
            },
            "_meta": app_only,
        },
        {
            "name": "app_learning_feedback",
            "description": "App-only zero-token reversible feedback update or undo for Unified Learning (paths and skills/tools).",
            "inputSchema": {
                "type": "object",
                "properties": {
                    "repo_scope": {"type": "string"},
                    "action": {"type": "string", "enum": ["record", "reverse"]},
                    "path": {"type": "string"},
                    "tool": {"type": "string"},
                    "outcome": {"type": "string", "enum": ["helpful", "noise"]},
                    "reason": {"type": "string"},
                },
            },
            "_meta": app_only,
        },
        {
            "name": "app_build_swarm_brief",
            "description": "App-only zero-token compact (<4 KB) Swarm worker brief generator.",
            "inputSchema": {
                "type": "object",
                "properties": {
                    "repo_scope": {"type": "string"},
                    "worker_name": {"type": "string"},
                    "goal": {"type": "string"},
                },
            },
            "_meta": app_only,
        },
    ]


def _collect_dashboard(repo: Path) -> dict[str, Any]:
    import cold_archive
    import unified_learning
    from anisguard.core import live_pulse, storage_layout, turn_router

    pulse = live_pulse.collect_live_pulse(repo)
    return {
        "repo_scope": str(repo),
        "live_pulse": pulse,
        "last_turn_route": turn_router.read_last_turn_route(repo),
        "unified_learning": unified_learning.status(repo),
        "cold_archive": cold_archive.cold_archive_status(repo),
        "linked_workspaces": storage_layout.read_linked_workspaces(repo),
    }


def _handle_dashboard_tool(repo: Path, _args: dict[str, Any]) -> dict[str, Any]:
    data = _collect_dashboard(repo)
    lp = data["live_pulse"]
    summary = (
        f"AnisGuard [{lp.get('verdict_label', lp.get('verdict', 'READY'))}] on {repo.name}: "
        f"{lp.get('headline', '')} | "
        f"Unified Learning: {data['unified_learning']['active_path_boosts']} path boosts, "
        f"{data['unified_learning']['active_tool_priors']} tool priors | "
        f"Cold Archive: {data['cold_archive'].get('record_count', 0)} records "
        f"({data['cold_archive'].get('compression_ratio', 1.0)}x {data['cold_archive'].get('codec', 'none')})."
    )
    return {"content": [{"type": "text", "text": summary}], "structuredContent": data}


def _handle_context_overhead_tool(repo: Path, _args: dict[str, Any]) -> dict[str, Any]:
    scripts_dir = str(REPO_CANDIDATE / "scripts")
    if scripts_dir not in sys.path:
        sys.path.append(scripts_dir)
    import audit_context_overhead as aco

    report = aco.audit_context_overhead(repo)
    return {
        "content": [{"type": "text", "text": aco.render_report(report)}],
        "structuredContent": report,
    }


def _handle_cold_archive_tool(repo: Path, args: dict[str, Any]) -> dict[str, Any]:
    import cold_archive

    res = cold_archive.search_cold_archive(
        repo, str(args.get("query", "")), limit=int(args.get("limit", 5))
    )
    return {
        "content": [
            {
                "type": "text",
                "text": f"Cold archive returned {len(res.get('matches', []))} match(es).",
            }
        ],
        "structuredContent": res,
    }


def _handle_learning_feedback_tool(repo: Path, args: dict[str, Any]) -> dict[str, Any]:
    if _is_observer_or_read_only():
        res = {
            "status": "blocked_observer_mode",
            "error": "Learning feedback mutations are disabled in observer/read-only mode.",
        }
        return {
            "content": [{"type": "text", "text": json.dumps(res)}],
            "structuredContent": res,
            "isError": True,
        }
    import unified_learning

    if args.get("action") == "reverse":
        res = unified_learning.reverse_feedback(repo)
    else:
        p = str(args.get("path", "")).strip()
        t = str(args.get("tool", "")).strip()
        res = unified_learning.record_feedback(
            repo,
            paths=[p] if p else [],
            tools=[t] if t else [],
            outcome=str(args.get("outcome", "helpful")),
            reason=str(args.get("reason", "Side-pane owner feedback")),
            source="antigravity_mcp_app",
        )
    return {
        "content": [{"type": "text", "text": json.dumps(res)}],
        "structuredContent": res,
    }


def _handle_search_skill_vault_tool(repo: Path, args: dict[str, Any]) -> dict[str, Any]:
    from anisguard.core import skill_vault

    res = skill_vault.search_skill_vault(
        str(args.get("query", "")),
        plugin=args.get("plugin"),
        limit=int(args.get("limit", 8)),
        repo_scope=repo,
    )
    lines = [
        f"Skill Vault ({res.get('total_indexed_skills', 0)} indexed) — {res.get('match_count', 0)} match(es) for '{args.get('query', '')}':"
    ]
    for m in res.get("matches", []):
        mcp_tag = (
            f" [MCP:{m['requires_mcp_plugin']}]"
            if m.get("requires_mcp_plugin")
            else " [pure-skill]"
        )
        lines.append(f"- `{m['skill_id']}`{mcp_tag}: {m['description'][:140]}")
    return {
        "content": [{"type": "text", "text": "\n".join(lines)}],
        "structuredContent": res,
    }


def _handle_load_vault_skill_tool(repo: Path, args: dict[str, Any]) -> dict[str, Any]:
    from anisguard.core import skill_vault

    res = skill_vault.load_vault_skill(
        str(args.get("skill_id", "")),
        include_references=bool(args.get("include_references", False)),
        repo_scope=repo,
    )
    if res.get("status") != "loaded_transient":
        return {
            "content": [{"type": "text", "text": json.dumps(res)}],
            "structuredContent": res,
        }
    header = (
        f"[TRANSIENT SKILL LOADED FOR THIS TURN ONLY: {res['skill_id']} | "
        f"plugin={res['plugin']} | dir={res['skill_dir']}]\n"
    )
    if res.get("mcp_note"):
        header += f"NOTE: {res['mcp_note']}\n"
    if res.get("scripts"):
        header += "SCRIPTS: " + ", ".join(res["scripts"][:8]) + "\n"
    return {
        "content": [{"type": "text", "text": header + "\n" + res["instructions"]}],
        "structuredContent": res,
    }


def _handle_app_skill_vault_tool(repo: Path, args: dict[str, Any]) -> dict[str, Any]:
    from anisguard.core import skill_vault

    action = str(args.get("action") or "plugins")
    if action == "reindex":
        if _is_observer_or_read_only():
            res = {
                "status": "blocked_observer_mode",
                "error": "Skill vault reindex writes are disabled in observer/read-only mode.",
            }
            return {
                "content": [{"type": "text", "text": json.dumps(res)}],
                "structuredContent": res,
                "isError": True,
            }
        res = skill_vault.rebuild_vault_index(repo_scope=repo)
    elif action == "search":
        res = skill_vault.search_skill_vault(
            str(args.get("query", "")), limit=12, repo_scope=repo
        )
    elif action == "load":
        res = skill_vault.load_vault_skill(
            str(args.get("skill_id", "")), repo_scope=repo
        )
    else:
        res = skill_vault.list_vault_plugins(repo_scope=repo)
    return {
        "content": [
            {"type": "text", "text": json.dumps({"action": action, "status": "ok"})}
        ],
        "structuredContent": res,
    }


def _handle_swarm_brief_tool(repo: Path, args: dict[str, Any]) -> dict[str, Any]:
    import agent_launch

    res = agent_launch.build_swarm_worker_brief(
        repo,
        worker_name=str(args.get("worker_name") or "worker-1"),
        goal=str(args.get("goal") or "Inspect assigned module and verify tests."),
    )
    return {
        "content": [{"type": "text", "text": res["brief_markdown"]}],
        "structuredContent": res,
    }


_ADMIN_HELP = {
    "door": "anisguard_console (human UI, stacked skills & read-only admin inspection)",
    "domains": {
        "doctor": ["status", "transparency"],
        "hela": ["inspect_lifecycle", "inspect_consolidations"],
        "settings": ["inspect"],
        "liaison": ["inspect"],
        "library": ["inspect", "dossier"],
        "nuance": ["summary", "predict"],
    },
    "skills_note": (
        "Use search_skill_vault + load_vault_skill on this server for stacked SKILL.md "
        "playbooks; use anisguard-memory for core RAG search & checkpoints."
    ),
}


def _admin_doctor(repo: Path, op: str, _payload: dict[str, Any]) -> dict[str, Any]:
    from scripts import anisguard_doctor

    if op == "transparency":
        return anisguard_doctor.collect_transparency_snapshot(repo)
    return anisguard_doctor.run_doctor(repo, repair=False)


def _admin_hela(repo: Path, op: str, _payload: dict[str, Any]) -> dict[str, Any]:
    from anisguard.core import hela_graph

    if op == "inspect_consolidations":
        return hela_graph.parse_hela_state(repo)
    import memory_lifecycle

    try:
        return memory_lifecycle.inspect_lifecycle(str(repo))
    except ValueError as exc:
        # Fresh repositories may not yet have archival_memory.md initialized.
        return {
            "status": "not_initialized",
            "reason": str(exc),
            "hela_graph": hela_graph.parse_hela_state(repo),
        }


def _admin_settings(repo: Path, _op: str, _payload: dict[str, Any]) -> dict[str, Any]:
    from anisguard.core import adaptive_lod, nuance_harvest

    return {
        "shield_config": adaptive_lod.load_shield_config(repo),
        "nuance_toggles": nuance_harvest.get_nuance_toggle_states(repo),
    }


def _admin_liaison(repo: Path, _op: str, _payload: dict[str, Any]) -> dict[str, Any]:
    import liaison

    return liaison.inspect_liaison(str(repo))


def _admin_library(repo: Path, op: str, _payload: dict[str, Any]) -> dict[str, Any]:
    import repository_library_mcp
    from anisguard.core import repository_library, source_graph

    tool = "get_repository_dossier" if op == "dossier" else "repository_library_inspect"
    try:
        return repository_library_mcp.dispatch(
            str(repo), tool, {"repo_scope": str(repo)}
        )
    except (
        ValueError,
        source_graph.SourceGraphError,
        repository_library.LibraryError,
    ) as exc:
        return {"status": "not_initialized", "reason": str(exc)}


def _admin_nuance(repo: Path, op: str, payload: dict[str, Any]) -> dict[str, Any]:
    from anisguard.core import nuance_harvest

    if op == "predict":
        seeds = payload.get("seeds") if isinstance(payload.get("seeds"), list) else []
        return nuance_harvest.predict_next_workflow_files(
            repo, [str(s) for s in seeds if str(s)]
        )
    return nuance_harvest.summarize_nuance_harvest(repo)


_ADMIN_DOMAIN_HANDLERS = {
    "doctor": _admin_doctor,
    "hela": _admin_hela,
    "settings": _admin_settings,
    "liaison": _admin_liaison,
    "library": _admin_library,
    "nuance": _admin_nuance,
}


def _handle_console_admin_router(repo: Path, args: dict[str, Any]) -> dict[str, Any]:
    domain = str(args.get("domain") or "help").strip().lower()
    operation = str(args.get("operation") or "").strip().lower()
    payload = args.get("payload") if isinstance(args.get("payload"), dict) else {}
    if domain == "help" or operation == "help":
        data: dict[str, Any] = {"status": "ok", "help": _ADMIN_HELP}
    else:
        fn = _ADMIN_DOMAIN_HANDLERS.get(domain)
        if fn is None:
            raise ValueError(f"Unsupported console admin domain: {domain}")
        data = {
            "status": "ok",
            "domain": domain,
            "operation": operation or "default",
            "repo_scope": str(repo),
            "result": fn(repo, operation, payload),
        }
    return {
        "content": [
            {"type": "text", "text": json.dumps(data, ensure_ascii=False)[:12000]}
        ],
        "structuredContent": data,
    }


_TOOL_DISPATCH = {
    "open_anisguard_console": _handle_dashboard_tool,
    "app_live_dashboard": _handle_dashboard_tool,
    "app_context_overhead": _handle_context_overhead_tool,
    "app_search_cold_archive": _handle_cold_archive_tool,
    "app_learning_feedback": _handle_learning_feedback_tool,
    "search_skill_vault": _handle_search_skill_vault_tool,
    "load_vault_skill": _handle_load_vault_skill_tool,
    "console_admin_router": _handle_console_admin_router,
    "app_skill_vault": _handle_app_skill_vault_tool,
    "app_build_swarm_brief": _handle_swarm_brief_tool,
}


def _call_tool(name: str, args: dict[str, Any]) -> dict[str, Any]:
    handler = _TOOL_DISPATCH.get(name)
    if handler is None:
        raise ValueError(f"Unknown tool: {name}")
    return handler(_resolve_repo(args.get("repo_scope")), args)


def _jsonrpc_error(msg_id: Any, code: int, message: str) -> dict[str, Any]:
    return {"jsonrpc": "2.0", "id": msg_id, "error": {"code": code, "message": message}}


def _dispatch_jsonrpc_method(
    method: str, params: dict[str, Any]
) -> dict[str, Any] | None:
    if method == "initialize":
        return {
            "protocolVersion": _negotiate_protocol_version(params),
            "capabilities": {"tools": {}, "resources": {}},
            "serverInfo": SERVER_INFO,
        }
    if method == "ping":
        return {}
    if method == "tools/list":
        return {"tools": _tool_definitions()}
    if method == "tools/call":
        raw_args = params.get("arguments")
        if raw_args is not None and not isinstance(raw_args, dict):
            raise ValueError("Invalid params: arguments must be an object")
        return _call_tool(str(params.get("name", "")), raw_args or {})
    if method == "resources/list":
        return {
            "resources": [
                {
                    "uri": APP_URI,
                    "name": "AnisGuard Native Console",
                    "description": "Live Truth Pulse, Unified Learning, Token Budget, and Cold Archive UI",
                    "mimeType": "text/html;profile=mcp-app",
                    "_meta": {"ui": {"prefersBorder": False}},
                }
            ]
        }
    if method == "resources/read":
        uri = params.get("uri")
        if uri != APP_URI:
            raise ValueError(f"Unknown resource URI: {uri}")
        return {
            "contents": [
                {
                    "uri": APP_URI,
                    "mimeType": "text/html;profile=mcp-app",
                    "text": _load_app_html(),
                    "_meta": {"ui": {"prefersBorder": False}},
                }
            ]
        }
    return None


def handle_message(msg: dict[str, Any]) -> dict[str, Any] | None:
    if not isinstance(msg, dict):
        return _jsonrpc_error(None, -32600, "Invalid Request: expected JSON object")
    is_notification = "id" not in msg
    method = msg.get("method")
    msg_id = msg.get("id")
    if not isinstance(method, str) or not method:
        return (
            None
            if is_notification
            else _jsonrpc_error(msg_id, -32600, "Invalid Request: missing method")
        )
    if is_notification or method.startswith("notifications/"):
        return None
    params = msg.get("params") if isinstance(msg.get("params"), dict) else {}
    try:
        result = _dispatch_jsonrpc_method(method, params)
        if result is None:
            return _jsonrpc_error(msg_id, -32601, f"Method not found: {method}")
        return {"jsonrpc": "2.0", "id": msg_id, "result": result}
    except ValueError as exc:
        return _jsonrpc_error(msg_id, -32602, str(exc))
    except Exception as exc:
        return _jsonrpc_error(msg_id, -32000, str(exc))


def _write_jsonrpc_line(reply: dict[str, Any]) -> bool:
    try:
        serialized = _sanitize_utf8_json(
            json.dumps(reply, ensure_ascii=False, allow_nan=False)
        )
        sys.stdout.write(serialized + "\n")
        sys.stdout.flush()
        return True
    except BrokenPipeError:
        try:
            devnull = os.open(os.devnull, os.O_WRONLY)
            try:
                os.dup2(devnull, sys.stdout.fileno())
            finally:
                os.close(devnull)
        except OSError:
            # silent-fallback-allow: stdout may already be detached during shutdown
            pass
        return False


def _process_wire_line(line: str) -> bool:
    if not line:
        return True
    try:
        msg = json.loads(line)
    except (json.JSONDecodeError, RecursionError):
        return _write_jsonrpc_line(_jsonrpc_error(None, -32700, "Parse error"))
    reply = handle_message(msg)
    return True if reply is None else _write_jsonrpc_line(reply)


def _serve_buffered_stdin(stdin_buf: Any) -> int:
    while True:
        raw_bytes = stdin_buf.readline(_MAX_WIRE_LINE_BYTES + 1)
        if not raw_bytes:
            return 0
        if len(raw_bytes) > _MAX_WIRE_LINE_BYTES:
            while raw_bytes and not raw_bytes.endswith(b"\n"):
                raw_bytes = stdin_buf.readline(_MAX_WIRE_LINE_BYTES)
            if not _write_jsonrpc_line(
                _jsonrpc_error(None, -32600, "Request line exceeds 4 MiB wire limit")
            ):
                return 0
            continue
        if not _process_wire_line(raw_bytes.decode("utf-8", errors="replace").strip()):
            return 0


def main(argv: list[str] | None = None) -> int:
    if hasattr(signal, "SIGPIPE"):
        signal.signal(signal.SIGPIPE, signal.SIG_IGN)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data-dir", default="")
    parser.parse_args(argv)
    stdin_buf = getattr(sys.stdin, "buffer", None)
    if stdin_buf is not None:
        return _serve_buffered_stdin(stdin_buf)
    for raw in sys.stdin:
        if not _process_wire_line(raw.strip()):
            return 0
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
