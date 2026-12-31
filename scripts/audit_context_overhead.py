#!/usr/bin/env python3
"""Audit per-turn suitcase token overhead across rules, skills, MCP servers, and disk caches."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

BYTES_PER_TOKEN_EST = 4.0
RULE_TRUNCATION_WARN_BYTES = 12_000
SKILL_FRONTMATTER_EST_BYTES = 220
# Measured live from `./gem-core mcp` tools/list compact JSON:
#   full profile:     38 tools = 25,246 B (~664 B/tool, ~6,311 tokens/turn)
#   discover profile:  7 tools =  8,929 B (~1,275 B/tool, ~2,232 tokens/turn)
MCP_TOOL_DECL_EST_BYTES = 664
AVG_TOOLS_PER_ANISGUARD_SERVER = 38
DISCOVER_MCP_BYTES = 8_929


def _safe_stat_bytes(path: Path) -> int:
    try:
        return path.stat().st_size if path.is_file() else 0
    except OSError:
        return 0


def _dir_stats(path: Path) -> dict[str, Any]:
    if not path.exists():
        return {"exists": False, "files": 0, "bytes": 0}
    files = 0
    total = 0
    try:
        for item in path.rglob("*"):
            if item.is_file():
                files += 1
                total += _safe_stat_bytes(item)
    except OSError:
        pass
    return {"exists": True, "files": files, "bytes": total}


def _scan_skills_root(root: Path, *, group_by_plugin: bool = False) -> dict[str, Any]:
    if not root.exists():
        return {
            "root": str(root),
            "count": 0,
            "full_bytes": 0,
            "est_turn_bytes": 0,
            "by_plugin": {},
        }
    skills = list(root.rglob("SKILL.md"))
    full_bytes = sum(_safe_stat_bytes(p) for p in skills)
    by_plugin: dict[str, int] = {}
    if group_by_plugin:
        for p in skills:
            try:
                rel = p.relative_to(root)
                plugin = rel.parts[0] if rel.parts else "unknown"
            except ValueError:
                plugin = "unknown"
            by_plugin[plugin] = by_plugin.get(plugin, 0) + 1
        by_plugin = dict(sorted(by_plugin.items(), key=lambda kv: (-kv[1], kv[0])))
    return {
        "root": str(root),
        "count": len(skills),
        "full_bytes": full_bytes,
        "est_turn_bytes": len(skills) * SKILL_FRONTMATTER_EST_BYTES,
        "by_plugin": by_plugin,
    }


def _estimate_mcp_overhead(mcp_cfg_path: Path) -> tuple[list[str], list[str], int]:
    mcp_servers: list[str] = []
    anisguard_servers: list[str] = []
    if mcp_cfg_path.is_file():
        try:
            data = json.loads(mcp_cfg_path.read_text(encoding="utf-8"))
            srvs = data.get("mcpServers", {})
            if isinstance(srvs, dict):
                mcp_servers = sorted(srvs.keys())
                anisguard_servers = [s for s in mcp_servers if "anisguard" in s.lower()]
        except (OSError, json.JSONDecodeError):
            pass
    est_mcp_turn_bytes = (
        len(anisguard_servers)
        * AVG_TOOLS_PER_ANISGUARD_SERVER
        * MCP_TOOL_DECL_EST_BYTES
        + (len(mcp_servers) - len(anisguard_servers)) * 12 * MCP_TOOL_DECL_EST_BYTES
    )
    return mcp_servers, anisguard_servers, est_mcp_turn_bytes


def audit_context_overhead(
    repo_root: str | Path,
    *,
    home_dir: str | Path | None = None,
) -> dict[str, Any]:
    repo = Path(repo_root).resolve()
    home = Path(home_dir).resolve() if home_dir is not None else Path.home().resolve()

    rule_candidates = [
        ("repo_root_agents", repo / "AGENTS.md"),
        ("repo_legacy_agents", repo / ".agents" / "AGENTS.md"),
        ("repo_genesis", repo / ".agents" / "memory" / "project_genesis.md"),
        ("global_codex_agents", home / ".codex" / "AGENTS.md"),
        ("global_gemini_rules", home / ".gemini" / "GEMINI.md"),
    ]
    rules: list[dict[str, Any]] = []
    rule_total_bytes = 0
    for name, path in rule_candidates:
        size = _safe_stat_bytes(path)
        if size > 0:
            rule_total_bytes += size
            rules.append(
                {
                    "name": name,
                    "path": str(path),
                    "bytes": size,
                    "est_tokens": int(round(size / BYTES_PER_TOKEN_EST)),
                    "truncation_risk": size > RULE_TRUNCATION_WARN_BYTES,
                }
            )

    skill_scopes = {
        "repo_skills": _scan_skills_root(repo / ".agents" / "skills"),
        "user_skills": _scan_skills_root(home / ".gemini" / "config" / "skills"),
        "plugin_skills": _scan_skills_root(
            home / ".gemini" / "config" / "plugins", group_by_plugin=True
        ),
        "builtin_skills": _scan_skills_root(
            home / ".gemini" / "antigravity" / "builtin" / "skills"
        ),
    }
    total_skills = sum(s["count"] for s in skill_scopes.values())
    total_skill_turn_bytes = sum(s["est_turn_bytes"] for s in skill_scopes.values())

    mcp_cfg_path = home / ".gemini" / "config" / "mcp_config.json"
    mcp_servers, anisguard_servers, est_mcp_turn_bytes = _estimate_mcp_overhead(
        mcp_cfg_path
    )

    disk_iceberg = {
        "library": _dir_stats(repo / ".agents" / "library"),
        "experimental_controller": _dir_stats(
            repo / ".agents" / "experimental-controller"
        ),
        "working": _dir_stats(repo / ".agents" / "working"),
        "memory": _dir_stats(repo / ".agents" / "memory"),
    }
    lib_dir = repo / ".agents" / "library"
    preimages = sorted(lib_dir.glob("build-*.preimage.*")) if lib_dir.exists() else []
    disk_iceberg["library_preimage_count"] = len(preimages)
    disk_iceberg["library_preimage_bytes"] = sum(_safe_stat_bytes(p) for p in preimages)

    total_est_turn_bytes = (
        rule_total_bytes + total_skill_turn_bytes + est_mcp_turn_bytes
    )
    total_est_turn_tokens = int(round(total_est_turn_bytes / BYTES_PER_TOKEN_EST))

    recommendations: list[str] = []
    for r in rules:
        if r["truncation_risk"]:
            recommendations.append(
                f"Trim {r['name']} ({r['bytes']:,} B) below {RULE_TRUNCATION_WARN_BYTES:,} B by moving runbooks into on-demand skills."
            )
    if skill_scopes["plugin_skills"]["count"] > 25:
        top = ", ".join(
            f"{k}({v})"
            for k, v in list(skill_scopes["plugin_skills"]["by_plugin"].items())[:5]
        )
        recommendations.append(
            f"Disable unused Antigravity plugins in Plugins Manager: {skill_scopes['plugin_skills']['count']} plugin skills (~{skill_scopes['plugin_skills']['est_turn_bytes'] // 4:,} tokens/turn; largest: {top})."
        )
    if len(anisguard_servers) > 2:
        recommendations.append(
            f"Consolidate {len(anisguard_servers)} separate global anisguard-* MCP servers into the single workspace-aware Antigravity Plugin (~{(len(anisguard_servers) - 1) * AVG_TOOLS_PER_ANISGUARD_SERVER * MCP_TOOL_DECL_EST_BYTES // 4:,} tokens/turn saved)."
        )
    if disk_iceberg["library_preimage_count"] > 2:
        mb = disk_iceberg["library_preimage_bytes"] / (1024 * 1024)
        recommendations.append(
            f"Prune {disk_iceberg['library_preimage_count'] - 2} old .agents/library preimage snapshots ({mb:.1f} MB total)."
        )

    return {
        "schema_version": 1,
        "repo_scope": str(repo),
        "summary": {
            "rule_bytes": rule_total_bytes,
            "skill_count": total_skills,
            "est_skill_turn_bytes": total_skill_turn_bytes,
            "global_mcp_server_count": len(mcp_servers),
            "anisguard_mcp_server_count": len(anisguard_servers),
            "est_mcp_turn_bytes": est_mcp_turn_bytes,
            "est_total_fixed_turn_bytes": total_est_turn_bytes,
            "est_total_fixed_turn_tokens": total_est_turn_tokens,
        },
        "rules": rules,
        "skills": skill_scopes,
        "mcp_servers": {
            "config_path": str(mcp_cfg_path),
            "all": mcp_servers,
            "anisguard": anisguard_servers,
        },
        "disk_iceberg": disk_iceberg,
        "recommendations": recommendations,
    }


def render_report(report: dict[str, Any]) -> str:
    s = report["summary"]
    lines = [
        "========================================================================",
        "ANISGUARD CONTEXT & SKILL SUITCASE BUDGET AUDIT",
        f"Repository: {report['repo_scope']}",
        f"Estimated Fixed Overhead Per Turn: ~{s['est_total_fixed_turn_tokens']:,} tokens ({s['est_total_fixed_turn_bytes']:,} B)",
        "------------------------------------------------------------------------",
        f"  Rules:        {s['rule_bytes']:>9,d} B  (~{s['rule_bytes'] // 4:,} tokens)",
        f"  Skills ({s['skill_count']:>3d}): {s['est_skill_turn_bytes']:>9,d} B  (~{s['est_skill_turn_bytes'] // 4:,} tokens)",
        f"  MCP ({s['global_mcp_server_count']:>2d} srv): {s['est_mcp_turn_bytes']:>9,d} B  (~{s['est_mcp_turn_bytes'] // 4:,} tokens; {s['anisguard_mcp_server_count']} anisguard-*)",
    ]
    lib = report["disk_iceberg"]["library"]
    ec = report["disk_iceberg"]["experimental_controller"]
    lines.append(
        f"  Disk Iceberg: .agents/library={lib['bytes'] / 1024 / 1024:.1f} MB ({report['disk_iceberg']['library_preimage_count']} preimages), "
        f"controller={ec['bytes'] / 1024 / 1024:.1f} MB"
    )
    if report["recommendations"]:
        lines.append(
            "------------------------------------------------------------------------"
        )
        lines.append("Top Actionable Savings:")
        for idx, rec in enumerate(report["recommendations"], 1):
            lines.append(f"  {idx}. {rec}")
    lines.append(
        "========================================================================"
    )
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--repo", default=str(Path.cwd()), help="Target repository path"
    )
    parser.add_argument("--json", action="store_true", help="Emit JSON output")
    args = parser.parse_args(argv)
    report = audit_context_overhead(args.repo)
    if args.json:
        print(json.dumps(report, indent=2))
    else:
        print(render_report(report))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
