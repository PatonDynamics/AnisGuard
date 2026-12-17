#!/usr/bin/env python3
"""AnisGuard Doctor, Full-Transparency Telemetry Collector & Redacted Support Bundle CLI.

Single source of truth shared by both the CLI (`anisguard_doctor.py`) and
`server.py` (`/api/transparency`, `/api/doctor`, `/api/doctor/repair`, `/api/support-bundle`).
Reads live on-disk repository state only (zero mocked values).
"""

from __future__ import annotations

import argparse
import io
import json
import os
import platform
import re
import sqlite3
import subprocess
import sys
import zipfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

RUNTIME_ROOT = Path(__file__).resolve().parent.parent
if str(RUNTIME_ROOT) not in sys.path:
    sys.path.insert(0, str(RUNTIME_ROOT))

import unified_learning  # noqa: E402
from anisguard.controller import context_controller_circuit  # noqa: E402
from anisguard.core import secret_guard, token_budget  # noqa: E402

_PLAYBOOK_HEADING_RE = re.compile(r"^###\s+(.+?)\s*$", re.MULTILINE)


def _utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def redact_text(text: str) -> str:
    """Redact credentials and local user home paths before exporting support data."""
    out = text
    home = str(Path.home())
    if home and len(home) > 3:
        out = out.replace(home, "~")
        out = out.replace(home.replace("\\", "/"), "~")
    out = re.sub(
        r"(/path/to/your/home/path/to/your/home/path/to/your/home/\\\s\"']+",
        r"\1<user>",
        out,
    )
    return secret_guard.redact_text(out, include_pii=True)


def _redact_obj(obj: Any) -> Any:
    if isinstance(obj, str):
        return redact_text(obj)
    if isinstance(obj, list):
        return [_redact_obj(x) for x in obj]
    if isinstance(obj, dict):
        return {str(k): _redact_obj(v) for k, v in obj.items()}
    return obj


def _read_json_safe(path: Path) -> tuple[dict[str, Any] | None, str | None]:
    if not path.is_file() or path.is_symlink():
        return None, "missing_or_symlink"
    try:
        data = json.loads(path.read_text(encoding="utf-8", errors="replace"))
    except (OSError, json.JSONDecodeError) as exc:
        return None, str(exc)
    return (data if isinstance(data, dict) else None), (
        None if isinstance(data, dict) else "not_json_object"
    )


def _resolve_active_gem_core(repo: Path) -> Path | None:
    mcp_cfg, _ = _read_json_safe(repo / ".agents" / "mcp_config.json")
    if isinstance(mcp_cfg, dict):
        servers = mcp_cfg.get("mcpServers") or mcp_cfg.get("servers") or {}
        if isinstance(servers, dict):
            for entry in servers.values():
                if isinstance(entry, dict):
                    cmd = entry.get("command")
                    if isinstance(cmd, str) and "gem-core" in Path(cmd).name.lower():
                        p = Path(cmd)
                        if p.is_file():
                            return p
    for candidate in (
        RUNTIME_ROOT / ("gem-core.exe" if os.name == "nt" else "gem-core"),
        repo / ("gem-core.exe" if os.name == "nt" else "gem-core"),
    ):
        if candidate.is_file():
            return candidate
    return None


def _count_hela_nodes_edges(hela_path: Path) -> tuple[int, int]:
    active_nodes = 0
    active_edges = 0
    if not hela_path.is_file() or hela_path.is_symlink():
        return active_nodes, active_edges
    try:
        lines = hela_path.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return active_nodes, active_edges
    for line in lines:
        if line.startswith("node "):
            parts = line.split(" ")
            if len(parts) >= 9 and parts[8] == "1":
                active_nodes += 1
        elif line.startswith("edge "):
            active_edges += 1
    return active_nodes, active_edges


def _parse_consolidation_block(blk: str) -> dict[str, Any] | None:
    lines = blk.splitlines()
    cid = lines[0].strip()[:48] if lines else ""
    summary = ""
    status_val = "pending"
    target = ""
    for ln in lines[1:]:
        if ln.startswith("- Summary:"):
            summary = ln.split(":", 1)[1].strip()[:140]
        elif ln.startswith("- Status:"):
            status_val = ln.split(":", 1)[1].strip().lower()
        elif ln.startswith("- Target:"):
            target = ln.split(":", 1)[1].strip()[:32]
    if status_val in ("pending", "proposed", "open", ""):
        return {
            "id": cid,
            "target": target,
            "summary": summary,
            "status": status_val or "pending",
        }
    return None


def _read_hela_summary(repo: Path) -> dict[str, Any]:
    hela_path = repo / ".agents" / "anisguard-hela-state-v2.txt"
    active_nodes, active_edges = _count_hela_nodes_edges(hela_path)
    pending_items: list[dict[str, Any]] = []
    cand_md = repo / ".agents" / "memory" / "hela_consolidation_candidates.md"
    if cand_md.is_file() and not cand_md.is_symlink():
        try:
            text = cand_md.read_text(encoding="utf-8", errors="replace")[: 256 * 1024]
            for blk in re.split(r"(?m)^###\s+HeLa consolidation\s+", text)[1:]:
                parsed = _parse_consolidation_block(blk)
                if parsed is not None:
                    pending_items.append(parsed)
        except OSError:
            pass
    return {
        "present": hela_path.is_file(),
        "active_nodes": active_nodes,
        "active_edges": active_edges,
        "pending_consolidations": len(pending_items),
        "pending_items": pending_items[:12],
    }


def _read_playbooks_summary(repo: Path) -> dict[str, Any]:
    p = repo / ".agents" / "memory" / "project_patterns.md"
    if not p.is_file() or p.is_symlink():
        return {"present": False, "count": 0, "titles": []}
    try:
        text = p.read_text(encoding="utf-8", errors="replace")[: 128 * 1024]
    except OSError:
        return {"present": False, "count": 0, "titles": []}
    titles = [m.group(1).strip() for m in _PLAYBOOK_HEADING_RE.finditer(text)]
    return {"present": True, "count": len(titles), "titles": titles[:20]}


def _resolve_active_index_path(repo: Path) -> Path:
    """Resolve the active gem-core index path honoring env overrides and canonical names."""
    explicit = os.environ.get("GEM_CORE_INDEX_PATH", "").strip()
    if explicit:
        p = Path(explicit).expanduser()
        return p if p.is_absolute() else (repo / p)
    state_root = os.environ.get("ANISGUARD_STATE_ROOT", "").strip()
    candidates: list[Path] = []
    if state_root:
        sr = Path(state_root).expanduser()
        candidates.extend(
            [
                sr / "anisguard-antigravity-index.bin",
                sr / "anisguard-index.bin",
                sr / "gem_index.bin",
            ]
        )
    agents = repo / ".agents"
    candidates.extend(
        [
            agents / "anisguard-antigravity-index.bin",
            agents / "anisguard-index.bin",
            agents / "anisguard-vscode-index.bin",
            agents / "gem_index.bin",
        ]
    )
    for cand in candidates:
        if cand.is_file() and not cand.is_symlink():
            return cand
    return candidates[0]


def _read_mmap_summary(repo: Path) -> dict[str, Any]:
    idx = _resolve_active_index_path(repo)
    sidecar = Path(str(idx) + ".agbin")
    idx_present = idx.is_file() and not idx.is_symlink()
    sc_present = sidecar.is_file() and not sidecar.is_symlink()
    idx_bytes = idx.stat().st_size if idx_present else 0
    sc_bytes = sidecar.stat().st_size if sc_present else 0
    sc_fresh = bool(
        idx_present
        and sc_present
        and sidecar.stat().st_mtime >= idx.stat().st_mtime - 1.0
    )
    return {
        "index_path": str(idx),
        "index_present": idx_present,
        "index_bytes": idx_bytes,
        "sidecar_present": sc_present,
        "sidecar_bytes": sc_bytes,
        "sidecar_fresh": sc_fresh,
    }


def _read_conversation_insights_summary(repo: Path) -> dict[str, Any]:
    working = repo / ".agents" / "working"
    if not working.is_dir():
        return {"cache_present": False, "cache_files": 0, "cache_bytes": 0}
    files = [
        p
        for p in working.glob("conversation-*-v1.*")
        if p.is_file() and not p.is_symlink()
    ]
    total_bytes = sum(p.stat().st_size for p in files)
    return {
        "cache_present": bool(files),
        "cache_files": len(files),
        "cache_bytes": total_bytes,
    }


def _read_global_tier_utility_summary() -> dict[str, Any]:
    try:
        from anisguard.core import global_context as _gc

        state = _gc.load_global_tier_utility()
    except (ImportError, OSError, ValueError):
        # silent-fallback-allow: optional global_context utility file may not exist yet
        return {
            "present": False,
            "tracked_entries": 0,
            "total_exposures": 0,
            "total_useful_hits": 0,
            "peer_peek_exposures": 0,
            "peer_peek_useful_hits": 0,
        }
    entries = state.get("entries") if isinstance(state.get("entries"), dict) else {}
    pp = state.get("peer_peek") if isinstance(state.get("peer_peek"), dict) else {}
    exposures = sum(
        int((v or {}).get("exposures") or 0)
        for v in entries.values()
        if isinstance(v, dict)
    )
    useful = sum(
        int((v or {}).get("useful_hits") or 0)
        for v in entries.values()
        if isinstance(v, dict)
    )
    return {
        "present": bool(state.get("updated_at")),
        "tracked_entries": len(entries),
        "total_exposures": exposures,
        "total_useful_hits": useful,
        "peer_peek_exposures": int(pp.get("exposures") or 0),
        "peer_peek_useful_hits": int(pp.get("useful_hits") or 0),
    }


def _read_verified_playbooks_summary(repo: Path) -> dict[str, Any]:
    try:
        from anisguard.core import repository_library as _rl

        return _rl.summarize_verified_playbooks(str(repo))
    except (ImportError, OSError, ValueError):
        # silent-fallback-allow: optional repository_library module in minimal fixtures
        return {"present": False, "total": 0, "active": 0, "stale": 0}


def _read_nuance_harvest_summary(repo: Path) -> dict[str, Any]:
    try:
        from anisguard.core import nuance_harvest as _nh

        return _nh.summarize_nuance_harvest(repo)
    except (ImportError, OSError, ValueError) as exc:
        sys.stderr.write(f"[anisguard_doctor] nuance_harvest summary skipped: {exc}\n")
        return {"available": False}


def _read_hook_harnesses_summary(repo: Path) -> dict[str, Any]:
    try:
        from anisguard.platform import hook_harnesses as _hh
    except ImportError:
        # silent-fallback-allow: optional harness registry in minimal runtime fixtures
        return {"registered": 0, "detected": []}
    return {
        "registered": len(_hh.HOOK_HARNESSES),
        "detected": _hh.detect_installed_harnesses(repo),
    }


def _read_static_embeddings_summary(repo: Path) -> dict[str, Any]:
    try:
        from anisguard.core import static_embeddings_py

        return static_embeddings_py.inspect_static_embedding_status(repo)
    except ImportError:
        # silent-fallback-allow: optional static embedding diagnostics helper
        return {"enabled": False, "available": False, "mode": "flyhash_fallback"}


def collect_transparency_snapshot(repo_root: str | Path) -> dict[str, Any]:
    """Assemble live on-disk Full-Transparency telemetry for UI and CLI."""
    repo = Path(repo_root).resolve()
    ul_status = unified_learning.status(repo)
    ul_state = unified_learning.load_state(repo)
    raw_events = (
        ul_state.get("events") if isinstance(ul_state.get("events"), list) else []
    )
    recent_events = [
        {
            "event_id": str(ev.get("event_id") or ""),
            "timestamp_utc": str(ev.get("timestamp_utc") or ""),
            "source": str(ev.get("source") or ""),
            "outcome": str(ev.get("outcome") or ""),
            "reason": str(ev.get("reason") or "")[:140],
        }
        for ev in raw_events[-8:][::-1]
        if isinstance(ev, dict)
    ]

    circuit_data = context_controller_circuit.load_tier_circuit(repo)
    circuit_summary: dict[str, Any] = {
        "present": circuit_data is not None,
        "version": str((circuit_data or {}).get("version") or "uncompiled"),
        "observed_rows": int((circuit_data or {}).get("observed_rows") or 0),
        "compiled_at": str((circuit_data or {}).get("compiled_at") or ""),
        "sample_code_edit": context_controller_circuit.infer_tier_allocation(
            repo, "fix bug in parser and run tests", gear="code_edit"
        ).get("probabilities", {}),
    }

    hook_health, _ = _read_json_safe(
        repo / ".agents" / "working" / "hook-health-v1.json"
    )
    hook_summary = {
        "present": hook_health is not None,
        "schema_mismatch_count": int(
            (hook_health or {}).get("schema_mismatch_count") or 0
        ),
        "last_event": str((hook_health or {}).get("last_event") or "none"),
        "last_captured_at": str(
            (hook_health or {}).get("last_captured_at")
            or (hook_health or {}).get("updated_at")
            or ""
        ),
        "events_recorded": int(
            (hook_health or {}).get("events_recorded")
            or (hook_health or {}).get("total_events")
            or 0
        ),
        "last_status": str((hook_health or {}).get("last_status") or "unknown"),
    }

    return {
        "schema_version": 1,
        "generated_at": _utc_now(),
        "repo_scope": str(repo),
        "pdgd": {
            "pdgd_updates": ul_status.get("pdgd_updates", 0),
            "pdgd_weights": ul_status.get("pdgd_weights", {}),
            "effective_pdgd_weights": ul_status.get("effective_pdgd_weights", {}),
            "global_pdgd_prior": ul_status.get("global_pdgd_prior", {}),
            "memory_factors": ul_status.get(
                "memory_factors", dict(unified_learning.DEFAULT_MEMORY_FACTORS)
            ),
            "memory_factor_bounds": {
                k: [lo, hi]
                for k, (lo, hi) in unified_learning.MEMORY_FACTOR_BOUNDS.items()
            },
            "active_path_boosts": ul_status.get("active_path_boosts", 0),
            "top_paths": ul_status.get("top_paths", []),
            "event_count": ul_status.get("event_count", 0),
            "recent_events": recent_events,
        },
        "compiled_tier_circuit": circuit_summary,
        "token_budget": token_budget.summarize_token_budget(repo),
        "hook_health": hook_summary,
        "playbooks": _read_playbooks_summary(repo),
        "verified_playbooks": _read_verified_playbooks_summary(repo),
        "hela": _read_hela_summary(repo),
        "mmap_index": _read_mmap_summary(repo),
        "conversation_insights": _read_conversation_insights_summary(repo),
        "global_tier_utility": _read_global_tier_utility_summary(),
        "nuance_harvest": _read_nuance_harvest_summary(repo),
        "hook_harnesses": _read_hook_harnesses_summary(repo),
        "static_embeddings": _read_static_embeddings_summary(repo),
    }


def run_doctor(repo_root: str | Path, *, repair: bool = False) -> dict[str, Any]:
    """Run deterministic health diagnostics (and optional safe self-repair) on a repo."""
    repo = Path(repo_root).resolve()
    checks: list[dict[str, Any]] = []
    repairs: list[str] = []

    def add_check(name: str, ok: bool, severity: str, detail: str) -> None:
        checks.append({"name": name, "ok": ok, "severity": severity, "detail": detail})

    # 1. Native gem-core binary
    gem_bin = _resolve_active_gem_core(repo)
    add_check(
        "gem_core_binary",
        gem_bin is not None,
        "error" if gem_bin is None else "ok",
        f"Active binary: {gem_bin}"
        if gem_bin
        else "No gem-core binary found in mcp_config.json or runtime root.",
    )

    # 2 & 3. Index + mmap sidecar
    mmap_info = _read_mmap_summary(repo)
    add_check(
        "index_present",
        mmap_info["index_present"] and mmap_info["index_bytes"] > 64,
        "error" if not mmap_info["index_present"] else "ok",
        f"Index bytes: {mmap_info['index_bytes']} ({Path(mmap_info['index_path']).name})"
        if mmap_info["index_present"]
        else f"Missing index at {mmap_info['index_path']}",
    )
    if (
        repair
        and gem_bin
        and mmap_info["index_present"]
        and not mmap_info["sidecar_fresh"]
    ):
        idx_path = Path(mmap_info["index_path"])
        proc = subprocess.run(
            [str(gem_bin), "materialize-mmap", str(idx_path)],
            capture_output=True,
            text=True,
            timeout=60,
        )
        if proc.returncode == 0:
            repairs.append(
                "Rebuilt stale/missing .agbin mmap sidecar via gem-core materialize-mmap."
            )
            mmap_info = _read_mmap_summary(repo)
    add_check(
        "mmap_sidecar",
        mmap_info["sidecar_present"] and mmap_info["sidecar_fresh"],
        "warn"
        if not (mmap_info["sidecar_present"] and mmap_info["sidecar_fresh"])
        else "ok",
        f"Sidecar bytes: {mmap_info['sidecar_bytes']}, fresh={mmap_info['sidecar_fresh']}",
    )

    # 4. Compiled Tier Circuit
    circ = context_controller_circuit.load_tier_circuit(repo)
    if repair and circ is None:
        compiled = context_controller_circuit.compile_tier_routing_circuit(
            str(repo), []
        )
        context_controller_circuit.save_tier_circuit(repo, compiled)
        repairs.append("Compiled baseline compiled-tier-circuit-v1.json.")
        circ = context_controller_circuit.load_tier_circuit(repo)
    add_check(
        "compiled_tier_circuit",
        circ is not None,
        "warn" if circ is None else "ok",
        f"version={(circ or {}).get('version', 'missing')}, rows={(circ or {}).get('observed_rows', 0)}",
    )

    # 5. Unified learning & memory factors
    ul = unified_learning.status(repo)
    ul_corrupt = bool(ul.get("corrupt_recovered") or ul.get("load_error"))
    add_check(
        "unified_learning",
        not ul_corrupt,
        "warn" if ul_corrupt else "ok",
        f"pdgd_updates={ul.get('pdgd_updates', 0)}, boosts={ul.get('active_path_boosts', 0)}, factors={len(ul.get('memory_factors', {}))}",
    )

    # 6. Token budget state
    tb = token_budget.summarize_token_budget(repo)
    add_check(
        "token_budget",
        True,
        "ok",
        f"present={tb.get('present', False)}, model={tb.get('model', 'unknown')}, zone={tb.get('zone', 'healthy')}, pct={tb.get('percent', 0.0)}%",
    )

    # 7. Hook capture health & schema mismatches
    hh, hh_err = _read_json_safe(repo / ".agents" / "working" / "hook-health-v1.json")
    mismatch = int((hh or {}).get("schema_mismatch_count") or 0)
    add_check(
        "hook_health",
        hh is not None and mismatch == 0,
        "warn" if (hh is None or mismatch > 0) else "ok",
        f"present={hh is not None}, schema_mismatch_count={mismatch}"
        + (f" ({hh_err})" if hh_err and hh is None else ""),
    )

    # 8. Repository library SQLite integrity
    db_path = repo / ".agents" / "library" / "repository.sqlite3"
    db_ok = False
    db_detail = "Missing .agents/library/repository.sqlite3"
    if db_path.is_file() and not db_path.is_symlink():
        try:
            conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True, timeout=5.0)
            qchk = conn.execute("PRAGMA quick_check;").fetchone()[0]
            try:
                fcount = conn.execute("SELECT COUNT(*) FROM current_files;").fetchone()[
                    0
                ]
            except sqlite3.OperationalError:
                fcount = -1
            conn.close()
            db_ok = qchk == "ok"
            db_detail = f"quick_check={qchk}, current_files={fcount}"
        except sqlite3.Error as exc:
            db_detail = f"sqlite error: {exc}"
    add_check("repository_library", db_ok, "warn" if not db_ok else "ok", db_detail)

    # 9. HeLa graph state
    hela_info = _read_hela_summary(repo)
    add_check(
        "hela_state",
        hela_info["present"],
        "warn" if not hela_info["present"] else "ok",
        f"active_nodes={hela_info['active_nodes']}, active_edges={hela_info['active_edges']}, pending_consolidations={hela_info['pending_consolidations']}",
    )

    # 10. Core curated memory files
    mem_dir = repo / ".agents" / "memory"
    missing_mem = [
        f
        for f in (
            "project_genesis.md",
            "core_memory.md",
            "episodic_memory.md",
            "project_patterns.md",
        )
        if not (mem_dir / f).is_file()
    ]
    add_check(
        "memory_tiers",
        len(missing_mem) == 0,
        "warn" if missing_mem else "ok",
        "All 4 curated memory tiers present."
        if not missing_mem
        else f"Missing: {', '.join(missing_mem)}",
    )

    error_count = sum(1 for c in checks if not c["ok"] and c["severity"] == "error")
    warn_count = sum(1 for c in checks if not c["ok"] and c["severity"] == "warn")
    overall = (
        "healthy"
        if (error_count == 0 and warn_count == 0)
        else ("degraded" if error_count == 0 else "unhealthy")
    )
    return {
        "schema_version": 1,
        "checked_at": _utc_now(),
        "repo_scope": str(repo),
        "ok": error_count == 0,
        "status": overall,
        "summary": {
            "total": len(checks),
            "passed": sum(1 for c in checks if c["ok"]),
            "warnings": warn_count,
            "errors": error_count,
        },
        "checks": checks,
        "repairs": repairs,
    }


def build_redacted_support_bundle(
    repo_root: str | Path,
    *,
    out_path: str | Path | None = None,
) -> dict[str, Any]:
    """Build a strictly redacted diagnostic support bundle (JSON dict + optional .zip/.json)."""
    repo = Path(repo_root).resolve()
    configs: dict[str, Any] = {}
    for rel in (
        ".agents/mcp_config.json",
        ".agents/hooks.json",
        ".agents/shield_config.json",
        ".agents/working/hook-health-v1.json",
    ):
        data, err = _read_json_safe(repo / rel)
        configs[rel] = data if data is not None else {"status": err}

    raw_bundle = {
        "schema_version": 1,
        "bundle_type": "anisguard-support-bundle-v1",
        "generated_at": _utc_now(),
        "redacted": True,
        "environment": {
            "os": platform.system(),
            "release": platform.release(),
            "machine": platform.machine(),
            "python": platform.python_version(),
        },
        "doctor": run_doctor(repo, repair=False),
        "transparency": collect_transparency_snapshot(repo),
        "configs": configs,
    }
    redacted = _redact_obj(raw_bundle)

    if out_path is not None:
        dest = Path(out_path).resolve()
        if dest.is_symlink():
            raise OSError(f"Refusing to write support bundle through symlink: {dest}")
        dest.parent.mkdir(parents=True, exist_ok=True)
        payload_bytes = (json.dumps(redacted, indent=2, sort_keys=True) + "\n").encode(
            "utf-8"
        )
        if dest.suffix.lower() == ".zip":
            buf = io.BytesIO()
            with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
                zf.writestr("support_bundle.json", payload_bytes)
            dest.write_bytes(buf.getvalue())
        else:
            dest.write_bytes(payload_bytes)
    return redacted


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="AnisGuard Doctor, Transparency & Support Bundle CLI"
    )
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_doc = sub.add_parser("doctor", help="Run health diagnostics on a repository")
    p_doc.add_argument("--repo", default=str(Path.cwd()))
    p_doc.add_argument(
        "--repair",
        action="store_true",
        help="Attempt safe local repairs (mmap sidecar, baseline circuit)",
    )

    p_tr = sub.add_parser(
        "transparency", help="Print live Full-Transparency JSON snapshot"
    )
    p_tr.add_argument("--repo", default=str(Path.cwd()))

    p_sb = sub.add_parser(
        "support-bundle", help="Generate a strictly redacted support bundle"
    )
    p_sb.add_argument("--repo", default=str(Path.cwd()))
    p_sb.add_argument(
        "--out",
        default=None,
        help="Output .json or .zip path (prints JSON to stdout if omitted)",
    )

    args = parser.parse_args(argv)
    if args.cmd == "doctor":
        report = run_doctor(args.repo, repair=args.repair)
        print(json.dumps(report, indent=2))
        return 0 if report["ok"] else 1
    if args.cmd == "transparency":
        print(json.dumps(collect_transparency_snapshot(args.repo), indent=2))
        return 0
    bundle = build_redacted_support_bundle(args.repo, out_path=args.out)
    if args.out:
        print(
            json.dumps(
                {
                    "status": "written",
                    "out": str(Path(args.out).resolve()),
                    "redacted": True,
                },
                indent=2,
            )
        )
    else:
        print(json.dumps(bundle, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
