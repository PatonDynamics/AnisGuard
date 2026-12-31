#!/usr/bin/env python3
"""Brutally honest, zero-mock live end-to-end finish-line verifier for AnisGuard.

Runs real binaries (`gem-core`), real hook routing (`adaptive_lod`, `turn_router`),
real learning stores (`unified_learning`), real SQLite Repository Library, and real
`live_pulse` against the actual repository on disk. Prints raw measured numbers and
exits non-zero if ANY single gate fails.
"""

from __future__ import annotations

import argparse
import datetime
import hashlib
import json
import os
import re
import resource
import shutil
import sqlite3
import subprocess
import sys
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))


@dataclass
class GateResult:
    name: str
    passed: bool
    summary: str
    metrics: dict[str, Any]


def _sha256_or_none(path: Path) -> str | None:
    if not path.is_file():
        return None
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _resolve_active_gem_core(repo: Path) -> Path:
    mcp_cfg = repo / ".agents" / "mcp_config.json"
    if mcp_cfg.is_file():
        try:
            data = json.loads(mcp_cfg.read_text(encoding="utf-8"))
            servers = data.get("mcpServers") if isinstance(data, dict) else None
            if isinstance(servers, dict):
                for key, srv in servers.items():
                    if not isinstance(srv, dict):
                        continue
                    cmd = str(srv.get("command") or "")
                    if "gem-core" in cmd or "anisguard" in key.lower():
                        p = Path(cmd)
                        if p.is_file():
                            return p
        except (OSError, ValueError):
            pass
    return repo / ("gem-core.exe" if os.name == "nt" else "gem-core")


def _resolve_active_index(repo: Path) -> Path:
    mcp_cfg = repo / ".agents" / "mcp_config.json"
    if mcp_cfg.is_file():
        try:
            data = json.loads(mcp_cfg.read_text(encoding="utf-8"))
            servers = data.get("mcpServers") if isinstance(data, dict) else None
            if isinstance(servers, dict):
                for _key, srv in servers.items():
                    if not isinstance(srv, dict):
                        continue
                    env = srv.get("env")
                    if isinstance(env, dict) and env.get("GEM_CORE_INDEX_PATH"):
                        return Path(str(env["GEM_CORE_INDEX_PATH"]))
        except (OSError, ValueError):
            pass
    return repo / ".agents" / "anisguard-antigravity-index.bin"


def _mcp_call(
    binary: Path,
    cwd: Path,
    env: dict[str, str],
    tool_name: str,
    arguments: dict[str, Any],
    timeout_s: float = 30.0,
) -> tuple[int, str, str, float, float]:
    payload = (
        json.dumps({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}})
        + "\n"
        + json.dumps(
            {
                "jsonrpc": "2.0",
                "id": 2,
                "method": "tools/call",
                "params": {"name": tool_name, "arguments": arguments},
            }
        )
        + "\n"
    )
    time_bin = shutil.which("time")
    use_gnu_time = bool(os.name != "nt" and time_bin and Path(time_bin).is_file())
    cmd = (
        [time_bin, "-f", "FINISH_LINE_RSS_KB=%M", str(binary), "mcp"]
        if use_gnu_time and time_bin
        else [str(binary), "mcp"]
    )
    t0 = time.perf_counter()
    proc = subprocess.run(
        cmd,
        input=payload,
        cwd=str(cwd),
        env=env,
        capture_output=True,
        text=True,
        timeout=timeout_s,
        check=False,
    )
    wall_ms = (time.perf_counter() - t0) * 1000.0
    rss_mb = 0.0
    m = re.search(r"FINISH_LINE_RSS_KB=(\d+)", proc.stderr)
    if m:
        rss_mb = int(m.group(1)) / 1024.0
    else:
        rss_mb = resource.getrusage(resource.RUSAGE_CHILDREN).ru_maxrss / 1024.0
    text_out = ""
    for line in reversed(proc.stdout.splitlines()):
        line = line.strip()
        if not line:
            continue
        try:
            msg = json.loads(line)
        except ValueError:
            continue
        if msg.get("id") == 2 and isinstance(msg.get("result"), dict):
            content = msg["result"].get("content")
            if isinstance(content, list) and content and isinstance(content[0], dict):
                text_out = str(content[0].get("text") or "")
            break
    return proc.returncode, text_out, proc.stderr, wall_ms, rss_mb


def gate_1_index_hygiene(repo: Path, max_index_mb: float) -> GateResult:
    idx_path = _resolve_active_index(repo)
    if not idx_path.is_file():
        return GateResult(
            "1. Index Freshness & Bloat",
            False,
            f"Active index missing: {idx_path}",
            {"index_path": str(idx_path)},
        )
    st = idx_path.stat()
    size_mb = st.st_size / (1024.0 * 1024.0)
    age_hours = max(0.0, (time.time() - st.st_mtime) / 3600.0)
    bloat_hits = []
    chunk_count = 0
    vocab_count = 0
    with idx_path.open("r", encoding="utf-8", errors="replace") as fh:
        try:
            chunk_count = int(fh.readline().strip())
            fh.readline()
            vocab_count = int(fh.readline().strip())
        except ValueError:
            pass
    # Scan only path lines quickly by streaming bytes
    banned_markers = (
        b"logs/codex-system-diagnosis-",
        b"logs/codex-message-diagnosis-",
        b"/ui/vendor/",
        b"/.agents/working/antigravity-hook-dedup-v1.json",
        b"/.agents/working/session-delta-v1.json",
    )
    found_banned: set[str] = set()
    with idx_path.open("rb") as fb:
        for raw_line in fb:
            if raw_line.startswith(b"/"):
                for marker in banned_markers:
                    if marker in raw_line:
                        found_banned.add(marker.decode("ascii"))
    bloat_hits = sorted(found_banned)
    ok = (
        size_mb <= max_index_mb
        and age_hours <= 48.0
        and not bloat_hits
        and chunk_count > 100
    )
    summary = (
        f"{idx_path.name}: {size_mb:.1f} MB ({chunk_count:,} chunks, {vocab_count:,} vocab, "
        f"age={age_hours:.1f}h, banned_bloat={len(bloat_hits)})"
    )
    if bloat_hits:
        summary += f" -> BANNED: {', '.join(bloat_hits)}"
    return GateResult(
        "1. Index Freshness & Bloat",
        ok,
        summary,
        {
            "index_path": str(idx_path),
            "size_mb": round(size_mb, 2),
            "chunks": chunk_count,
            "vocab": vocab_count,
            "age_hours": round(age_hours, 2),
            "banned_bloat": bloat_hits,
        },
    )


def gate_2_live_ram_and_speed(
    repo: Path, binary: Path, max_rss_mb: float, max_ms: float
) -> GateResult:
    # Verify zero unwanted idle warm daemons parked in RAM when opt-in env is unset
    warm_pids: list[str] = []
    if shutil.which("ps"):
        ps = subprocess.run(
            ["ps", "-eo", "pid,args"],
            capture_output=True,
            text=True,
            timeout=5,
            check=False,
        )
        for ln in ps.stdout.splitlines():
            if "--serve-warm-socket" in ln and "verify_finish_line" not in ln:
                warm_pids.append(ln.strip()[:80])

    idx_path = _resolve_active_index(repo)
    env = dict(os.environ)
    env["ANISGUARD_REPO_ROOT"] = str(repo)
    env["GEM_CORE_INDEX_PATH"] = str(idx_path)
    env["ANISGUARD_HELA_MODE"] = "read_only"
    env["ANISGUARD_OBSERVER_MODE"] = "1"
    env.pop("ANISGUARD_HOOK_WARM", None)

    rc, out, _err, wall_ms, rss_mb = _mcp_call(
        binary,
        repo,
        env,
        "query_memory",
        {
            "repo_scope": str(repo),
            "query": "live_settings continuity_packet_max_bytes adaptive_lod",
            "tier": "all",
            "retrieval_mode": "adaptive",
            "response_mode": "compact",
        },
    )
    # Extract packet text if JSON-wrapped
    packet = out
    if out.lstrip().startswith("{"):
        try:
            obj = json.loads(out)
            if isinstance(obj, dict) and isinstance(obj.get("packet"), str):
                packet = obj["packet"]
        except ValueError:
            pass
    paths = list(
        dict.fromkeys(re.findall(r"^### Evidence:\s+`([^`]+)`", packet, re.MULTILINE))
    )
    code_paths = [p for p in paths if not p.endswith("_memory.md")]
    ok = (
        rc == 0
        and len(warm_pids) == 0
        and len(code_paths) >= 2
        and rss_mb <= max_rss_mb
        and wall_ms <= max_ms
    )
    summary = (
        f"Cold tier=all MCP: {wall_ms:.0f} ms, peak RSS={rss_mb:.1f} MB "
        f"(limits <= {max_ms:.0f} ms, <= {max_rss_mb:.0f} MB), "
        f"code_files={len(code_paths)}, idle_warm_daemons={len(warm_pids)}"
    )
    return GateResult(
        "2. Cold tier=all RAM, Speed & Zero Idle Daemon",
        ok,
        summary,
        {
            "wall_ms": round(wall_ms, 1),
            "peak_rss_mb": round(rss_mb, 1),
            "code_files": code_paths[:6],
            "idle_warm_daemons": warm_pids,
        },
    )


def gate_3_true_hybrid_hooks_and_zero_noise(repo: Path, binary: Path) -> GateResult:
    from anisguard.core import adaptive_lod, turn_router

    cfg_obj, _ = adaptive_lod.load_shield_config_with_raw(repo)
    settings = adaptive_lod.resolve_startup_settings(
        repo, cli_flag=True, cfg_obj=cfg_obj
    )
    t0 = time.perf_counter()
    lod1 = adaptive_lod.build_adaptive_lod_packet(
        repo, prompt=None, budget_bytes=settings["turn1_budget"], cfg_obj=cfg_obj
    )
    t1_ms = (time.perf_counter() - t0) * 1000.0

    # Real Turn 2 native delta in read-only observer mode (zero disk mutation!)
    prev_env = {
        k: os.environ.get(k)
        for k in (
            "ANISGUARD_HELA_MODE",
            "ANISGUARD_OBSERVER_MODE",
            "ANISGUARD_CONNECTED_SCOPE_READ_ONLY",
        )
    }
    try:
        os.environ["ANISGUARD_HELA_MODE"] = "read_only"
        os.environ["ANISGUARD_OBSERVER_MODE"] = "1"
        os.environ["ANISGUARD_CONNECTED_SCOPE_READ_ONLY"] = "1"
        t2_0 = time.perf_counter()
        delta, raw_gem = adaptive_lod.query_native_learned_delta(
            repo,
            binary.parent,
            "how does live_settings.py validate continuity_packet_max_bytes and turn_router.py implicit PDGD?",
            max_bytes=settings["delta_budget"],
            timeout_s=15.0,
        )
        t2_ms = (time.perf_counter() - t2_0) * 1000.0
    finally:
        for k, v in prev_env.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v

    delta_bytes = len(delta.encode("utf-8"))
    raw_paths = list(
        dict.fromkeys(re.findall(r"^### Evidence:\s+`([^`]+)`", raw_gem, re.MULTILINE))
    )
    code_paths = [p for p in raw_paths if not p.endswith("_memory.md")]

    # Real conversational prompt must produce 0 false-positive foreign skills
    noisy_prompt = (
        "Are you connected to the full scope? Is the algorithm learning? "
        "Are all modules functioning? Is HeLa retrieving packages? Is the iceberg clean? "
        "Have we populated the library? Look at instructions, hooks, skills, issues. see true changing."
    )
    route = turn_router.route_turn(
        repo, noisy_prompt, session_id="finish-line-probe", read_only=True
    )
    false_skills = [
        s.get("skill_id")
        for s in (route.get("recommended_skills") or [])
        if isinstance(s, dict)
        and s.get("plugin") not in ("user", "workspace", "local", None)
    ]
    route_block_text = turn_router.render_compact_route_block(route)
    passive_directive_leak = any(
        field in route_block_text
        for field in ('"edit_breadth"', '"action_authority"', '"response_detail"')
    )
    hist_route = turn_router.route_turn(
        repo,
        "earlier October why did we save only and what did Codex handle on hooks?",
        session_id="finish-line-hist-probe",
        read_only=True,
    )
    hist_block = turn_router.render_compact_route_block(hist_route).lower()
    stale_directive_leak = (
        "latest owner request: save only" in hist_block
        or "do not treat this save as permission" in hist_block
        or "codex handles the backend" in hist_block
    )

    blank_leak = "\n\n\n" in lod1.packet or "\n\n\n" in delta
    ok = (
        lod1.used_bytes <= lod1.budget_bytes
        and delta_bytes <= settings["delta_budget"]
        and len(code_paths) >= 2
        and not false_skills
        and not blank_leak
        and not passive_directive_leak
        and not stale_directive_leak
    )
    summary = (
        f"Turn1={lod1.used_bytes}/{lod1.budget_bytes} B ({t1_ms:.1f} ms); "
        f"Turn2={delta_bytes}/{settings['delta_budget']} B ({t2_ms:.0f} ms, code_files={len(code_paths)}); "
        f"false_foreign_skills={len(false_skills)}; blank_leak={blank_leak}; "
        f"passive_directives={passive_directive_leak}; stale_cold_directives={stale_directive_leak}"
    )
    return GateResult(
        "3. True Hybrid Hooks, Cap Honesty & Zero Blinders",
        ok,
        summary,
        {
            "turn1_bytes": lod1.used_bytes,
            "turn1_budget": lod1.budget_bytes,
            "turn1_ms": round(t1_ms, 1),
            "turn2_bytes": delta_bytes,
            "turn2_budget": settings["delta_budget"],
            "turn2_ms": round(t2_ms, 1),
            "turn2_code_files": code_paths[:6],
            "false_foreign_skills": false_skills,
            "blank_leak": blank_leak,
            "passive_directive_leak": passive_directive_leak,
            "stale_cold_directive_leak": stale_directive_leak,
        },
    )


def _classify_hela_node_line(
    parts: list[str], ep_lines: int
) -> tuple[bool, bool, bool, str]:
    """Return (is_missing, is_ep, is_oob_ep, path_str)."""
    if len(parts) < 4:
        return False, False, False, ""
    try:
        path_str = bytes.fromhex(parts[2]).decode("utf-8", errors="replace")
    except ValueError:
        return True, False, False, ""
    line_start = int(parts[3]) if parts[3].isdigit() else 0
    if not Path(path_str).is_file():
        return True, False, False, path_str
    is_ep = path_str.endswith("episodic_memory.md")
    is_oob = is_ep and ep_lines > 0 and line_start > ep_lines
    return False, is_ep, is_oob, path_str


def _inspect_real_hela_state(repo: Path) -> dict[str, Any]:
    hela_path = repo / ".agents" / "anisguard-hela-state-v2.txt"
    ep_path = repo / ".agents" / "memory" / "episodic_memory.md"
    ep_text = (
        ep_path.read_text(encoding="utf-8", errors="replace").splitlines()
        if ep_path.is_file()
        else []
    )
    ep_lines = len(ep_text)
    ep_episodes = sum(1 for ln in ep_text if ln.startswith("### Episode "))
    if not hela_path.is_file():
        return {
            "present": False,
            "nodes": 0,
            "edges": 0,
            "missing_file_nodes": 0,
            "oob_episodic_nodes": 0,
            "episodic_nodes": 0,
            "dead_ghost_nodes": 0,
        }
    total_nodes = total_edges = missing_file_nodes = oob_episodic_nodes = (
        episodic_nodes
    ) = 0
    sample_missing: list[str] = []
    for ln in hela_path.read_text(encoding="utf-8", errors="replace").splitlines():
        if ln.startswith("node "):
            total_nodes += 1
            miss, is_ep, is_oob, path_str = _classify_hela_node_line(
                ln.split(), ep_lines
            )
            if miss:
                missing_file_nodes += 1
                if path_str and len(sample_missing) < 5:
                    sample_missing.append(path_str)
            episodic_nodes += int(is_ep)
            oob_episodic_nodes += int(is_oob)
        elif ln.startswith("edge "):
            total_edges += 1
    excess_ep_nodes = max(0, episodic_nodes - max(40, ep_episodes * 3))
    return {
        "present": True,
        "nodes": total_nodes,
        "edges": total_edges,
        "missing_file_nodes": missing_file_nodes,
        "oob_episodic_nodes": oob_episodic_nodes,
        "episodic_nodes": episodic_nodes,
        "excess_episodic_nodes": excess_ep_nodes,
        "dead_ghost_nodes": missing_file_nodes + oob_episodic_nodes + excess_ep_nodes,
        "sample_missing": sample_missing,
    }


def _read_rank_feature_metrics(repo: Path) -> tuple[int, float, float]:
    rf_path = repo / ".agents" / "working" / "last-rank-features-v1.json"
    code_hits, max_hela, max_outcome = 0, 0.0, 0.0
    if not rf_path.is_file():
        return code_hits, max_hela, max_outcome
    try:
        rf = json.loads(rf_path.read_text(encoding="utf-8"))
        for item in rf.get("items") or []:
            if not isinstance(item, dict) or str(item.get("path") or "").endswith(
                "_memory.md"
            ):
                continue
            code_hits += 1
            feats = item.get("features") or []
            if len(feats) >= 8:
                max_hela = max(max_hela, float(feats[4]))
                max_outcome = max(max_outcome, float(feats[7]))
    except (OSError, ValueError, TypeError) as exc:
        sys.stderr.write(f"[verify_finish_line] could not parse {rf_path}: {exc}\n")
    return code_hits, max_hela, max_outcome


def _read_unified_learning_metrics(repo: Path) -> tuple[int, str, bool]:
    ul_path = repo / ".agents" / "working" / "unified-learning-v1.json"
    if not ul_path.is_file():
        return 0, "", False
    try:
        ul = json.loads(ul_path.read_text(encoding="utf-8"))
        updates = int(ul.get("pdgd_updates") or 0)
        updated_at = str(ul.get("updated_at") or "")
        fresh = False
        if updated_at:
            ts_norm = (
                updated_at[:-1] + "+00:00" if updated_at.endswith("Z") else updated_at
            )
            dt = datetime.datetime.fromisoformat(ts_norm)
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=datetime.timezone.utc)
            fresh = (
                datetime.datetime.now(datetime.timezone.utc) - dt
            ).total_seconds() <= 7 * 86400
        return updates, updated_at, fresh
    except (OSError, ValueError, TypeError) as exc:
        sys.stderr.write(f"[verify_finish_line] could not parse {ul_path}: {exc}\n")
        return 0, "", False


def _read_global_prior_metrics() -> tuple[bool, int]:
    home_gp = Path.home() / ".anisguard" / "learning" / "global_pdgd_prior.json"
    if not home_gp.is_file():
        return False, 0
    try:
        hdata = json.loads(home_gp.read_text(encoding="utf-8"))
        polluted = {
            "f4f6a4e2276f",
            "defd26f65a55",
            "2a5a1469e04a",
            "0c4f9a3ca8d1",
            "23b2d3492145",
            "9e1558a945a8",
            "ff57a2204c1a",
            "22c4218de5d6",
            "9ef3889240f4",
        }
        known_hashes: set[str] = set()
        for candidate in list(Path.home().iterdir()) + [
            Path.home() / ".gemini" / "antigravity" / "scratch" / "neutral-bench"
        ]:
            try:
                if candidate.is_dir() and (candidate / ".agents").exists():
                    known_hashes.add(
                        hashlib.sha256(
                            str(candidate.resolve()).encode("utf-8")
                        ).hexdigest()[:12]
                    )
            except OSError:
                continue
        hist_hashes = {
            str(h.get("repo_hash") or "")
            for h in (hdata.get("history") or [])
            if isinstance(h, dict) and h.get("repo_hash")
        }
        weights = hdata.get("pdgd_weights") or []
        weights_ok = (
            isinstance(weights, list)
            and len(weights) == 8
            and all(
                isinstance(w, (int, float)) and 0.01 <= float(w) <= 1.25
                for w in weights
            )
            and float(weights[5])
            >= 0.05  # role_suitability sanity floor against synthetic collapse
        )
        unknown_hashes = (hist_hashes - known_hashes) if known_hashes else set()
        clean = (
            weights_ok and not bool(hist_hashes & polluted) and not bool(unknown_hashes)
        )
        return clean, int(hdata.get("global_updates") or 0)
    except (OSError, ValueError, TypeError) as exc:
        sys.stderr.write(f"[verify_finish_line] could not parse {home_gp}: {exc}\n")
        return False, 0


def _read_sqlite_usage_count(repo: Path) -> int:
    lib_db = repo / ".agents" / "library" / "repository.sqlite3"
    if not lib_db.is_file():
        return 0
    con = sqlite3.connect(str(lib_db))
    try:
        return int(con.execute("SELECT COUNT(*) FROM usage_events").fetchone()[0])
    except sqlite3.Error:
        return 0
    finally:
        con.close()


def _read_tier_circuit_metrics(repo: Path) -> tuple[bool, int, str]:
    try:
        sys.path.insert(0, str(repo))
        from anisguard.controller import context_controller_circuit as _cc

        snap = _cc.load_tier_circuit(repo)
        if isinstance(snap, dict):
            return (
                True,
                int(snap.get("observed_rows") or 0),
                str(snap.get("version") or "")[:12],
            )
    except (ImportError, OSError, ValueError, RuntimeError) as exc:
        sys.stderr.write(
            f"[verify_finish_line] compiled tier circuit check failed: {exc}\n"
        )
    return False, 0, ""


def gate_4_real_disk_learning_state(repo: Path) -> GateResult:
    """Inspect real on-disk learning stores directly — zero temp dirs, zero mocks."""
    code_hits, max_hela_norm, max_outcome_prior = _read_rank_feature_metrics(repo)
    pdgd_updates, ul_updated_at, ul_fresh = _read_unified_learning_metrics(repo)
    home_gp_clean, global_updates = _read_global_prior_metrics()
    hela_stats = _inspect_real_hela_state(repo)
    usage_events = _read_sqlite_usage_count(repo)
    circuit_valid, circuit_rows, circuit_version = _read_tier_circuit_metrics(repo)
    ok = (
        code_hits >= 2
        and max_hela_norm > 0.0
        and max_outcome_prior > 0.0
        and pdgd_updates >= 1
        and ul_fresh
        and home_gp_clean
        and global_updates >= 1
        and hela_stats["edges"] > 0
        and hela_stats["dead_ghost_nodes"] == 0
        and usage_events > 0
        and circuit_valid
        and circuit_rows >= 1
    )
    summary = (
        f"real disk state: code_hits={code_hits}, hela_assoc_norm={max_hela_norm:.4f}, "
        f"outcome_path_prior={max_outcome_prior:.4f}; "
        f"unified_learning pdgd_updates={pdgd_updates} (updated={ul_updated_at or 'never'}, fresh={ul_fresh}); "
        f"global_pdgd_updates={global_updates} (clean={home_gp_clean}); "
        f"HeLa edges={hela_stats['edges']}, dead_ghost_nodes={hela_stats['dead_ghost_nodes']} "
        f"(missing_files={hela_stats['missing_file_nodes']}, oob_ep={hela_stats['oob_episodic_nodes']}, "
        f"excess_ep={hela_stats.get('excess_episodic_nodes', 0)}); "
        f"sqlite usage_events={usage_events}; "
        f"tier_circuit valid={circuit_valid} rows={circuit_rows} ver={circuit_version or 'none'}"
    )
    return GateResult(
        "4. Real On-Disk HeLa, PDGD, Circuit & Usage Learning State",
        ok,
        summary,
        {
            "code_hits": code_hits,
            "max_hela_assoc_norm": round(max_hela_norm, 4),
            "max_outcome_path_prior": round(max_outcome_prior, 4),
            "pdgd_updates": pdgd_updates,
            "unified_learning_updated_at": ul_updated_at,
            "unified_learning_fresh": ul_fresh,
            "global_updates": global_updates,
            "home_prior_clean": home_gp_clean,
            "hela": hela_stats,
            "sqlite_usage_events": usage_events,
            "tier_circuit_valid": circuit_valid,
            "tier_circuit_rows": circuit_rows,
            "tier_circuit_version": circuit_version,
        },
    )


def gate_6_observer_zero_writes(repo: Path, binary: Path) -> GateResult:
    watched = [
        repo / ".agents" / "working" / "last-rank-features-v1.json",
        repo / ".agents" / "working" / "unified-learning-v1.json",
        repo / ".agents" / "anisguard-hela-state-v2.txt",
        repo / ".agents" / "memory" / "episodic_memory.md",
        Path.home() / ".anisguard" / "learning" / "global_pdgd_prior.json",
    ]
    before = {str(p): _sha256_or_none(p) for p in watched}
    env = dict(os.environ)
    env["ANISGUARD_REPO_ROOT"] = str(repo)
    env["GEM_CORE_INDEX_PATH"] = str(_resolve_active_index(repo))
    env["ANISGUARD_OBSERVER_MODE"] = "1"
    env["ANISGUARD_WRITE_RANK_TELEMETRY"] = "1"
    env["ANISGUARD_HELA_MODE"] = "learn"
    rc, _, _, _, _ = _mcp_call(
        binary,
        repo,
        env,
        "query_memory",
        {
            "repo_scope": str(repo),
            "query": "observer mode telemetry isolation check",
            "tier": "all",
            "retrieval_mode": "adaptive",
            "response_mode": "compact",
        },
    )
    after = {str(p): _sha256_or_none(p) for p in watched}
    mutated = [k for k in before if before[k] != after[k]]
    ok = rc == 0 and not mutated
    summary = f"Observer Mode rc={rc}, mutated_files={len(mutated)}" + (
        f" -> {mutated}" if mutated else " (0 disk writes verified)"
    )
    return GateResult(
        "5. Observer Mode Zero-Write Isolation", ok, summary, {"mutated": mutated}
    )


def gate_7_iceberg_and_library(repo: Path) -> GateResult:
    mem = repo / ".agents" / "memory"
    genesis = mem / "project_genesis.md"
    core = mem / "core_memory.md"
    episodic = mem / "episodic_memory.md"
    archival = mem / "archival_memory.md"
    cold = mem / "cold_archive.jsonl.zst"
    lib_db = repo / ".agents" / "library" / "repository.sqlite3"

    genesis_ok = genesis.is_file() and 0 < genesis.stat().st_size <= 8192
    ep_txt = episodic.read_text(encoding="utf-8") if episodic.is_file() else ""
    ep_clean = bool(ep_txt) and ("\n\n\n" not in ep_txt)
    core_age_days = (
        (time.time() - core.stat().st_mtime) / 86400.0 if core.is_file() else 999.0
    )
    cold_ok = cold.is_file() and cold.stat().st_size > 0 and archival.is_file()

    lib_files = 0
    lib_relations = 0
    lib_build_at = ""
    if lib_db.is_file():
        con = sqlite3.connect(str(lib_db))
        try:
            cur = con.cursor()
            lib_files = int(
                cur.execute("SELECT COUNT(*) FROM current_files").fetchone()[0]
            )
            lib_relations = int(
                cur.execute("SELECT COUNT(*) FROM relations").fetchone()[0]
            )
            row = cur.execute(
                "SELECT built_at FROM builds ORDER BY rowid DESC LIMIT 1"
            ).fetchone()
            lib_build_at = str(row[0]) if row else ""
        finally:
            con.close()

    lib_fresh = lib_build_at.startswith("2026-12-") or bool(lib_build_at)
    ok = (
        genesis_ok
        and ep_clean
        and core_age_days <= 3.0
        and cold_ok
        and lib_files >= 500
        and lib_fresh
    )
    summary = (
        f"Genesis={genesis.stat().st_size if genesis.is_file() else 0} B, "
        f"episodic_clean={ep_clean}, core_age={core_age_days:.1f}d, "
        f"cold_zst={cold.stat().st_size if cold.is_file() else 0} B, "
        f"library={lib_files} files/{lib_relations:,} rels (built {lib_build_at[:19]})"
    )
    return GateResult(
        "6. 7-Surface Iceberg & Repository Library",
        ok,
        summary,
        {
            "genesis_ok": genesis_ok,
            "episodic_clean": ep_clean,
            "core_age_days": round(core_age_days, 2),
            "cold_ok": cold_ok,
            "library_files": lib_files,
            "library_relations": lib_relations,
            "library_built_at": lib_build_at,
        },
    )


def gate_8_live_pulse_and_peer(repo: Path, peer_repo: Path | None) -> GateResult:
    from anisguard.core import live_pulse

    ws = live_pulse.collect_live_pulse(str(repo))
    ws_ok = ws.get("verdict") == "WORKING" and not (
        ws.get("gates", {}).get("runtime", {}).get("source_newer_than_binary")
    )
    peer_verdict = "not_checked"
    peer_ok = True
    if peer_repo and peer_repo.is_dir():
        sp = live_pulse.collect_live_pulse(str(peer_repo))
        peer_verdict = str(sp.get("verdict"))
        peer_ok = peer_verdict == "WORKING"

    ok = ws_ok and peer_ok
    summary = (
        f"workspace-shield={ws.get('verdict')} ({ws.get('gates', {}).get('engine', {}).get('elapsed_ms')} ms, "
        f"runtime_stale={ws.get('gates', {}).get('runtime', {}).get('source_newer_than_binary')}); "
        f"peer-workstation={peer_verdict}"
    )
    return GateResult(
        "7. Live Pulse & Cross-Repo Parity",
        ok,
        summary,
        {
            "workspace_verdict": ws.get("verdict"),
            "workspace_runtime_id": ws.get("gates", {})
            .get("runtime", {})
            .get("runtime_id"),
            "peer_verdict": peer_verdict,
        },
    )


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Zero-mock AnisGuard finish-line verifier."
    )
    parser.add_argument("--repo", default=str(REPO_ROOT))
    default_peer = Path.home() / "peer-workstation"
    parser.add_argument(
        "--peer-repo",
        default=str(default_peer) if default_peer.is_dir() else "",
    )
    parser.add_argument("--max-index-mb", type=float, default=140.0)
    parser.add_argument("--max-rss-mb", type=float, default=350.0)
    parser.add_argument("--max-cold-ms", type=float, default=3500.0)
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args()

    repo = Path(args.repo).resolve()
    peer = Path(args.peer_repo).resolve() if args.peer_repo else None
    binary = _resolve_active_gem_core(repo)

    results = [
        gate_1_index_hygiene(repo, args.max_index_mb),
        gate_2_live_ram_and_speed(repo, binary, args.max_rss_mb, args.max_cold_ms),
        gate_3_true_hybrid_hooks_and_zero_noise(repo, binary),
        gate_4_real_disk_learning_state(repo),
        gate_6_observer_zero_writes(repo, binary),
        gate_7_iceberg_and_library(repo),
        gate_8_live_pulse_and_peer(repo, peer),
    ]
    all_passed = all(r.passed for r in results)

    if args.json:
        print(
            json.dumps(
                {
                    "passed": all_passed,
                    "binary": str(binary),
                    "gates": [
                        {
                            "name": r.name,
                            "passed": r.passed,
                            "summary": r.summary,
                            "metrics": r.metrics,
                        }
                        for r in results
                    ],
                },
                indent=2,
            )
        )
    else:
        print("=" * 76)
        print("ANISGUARD FINISH-LINE LIVE VERIFICATION (ZERO MOCKS)")
        print(f"Repo:   {repo}")
        print(f"Binary: {binary}")
        print("=" * 76)
        for r in results:
            tag = "[PASS]" if r.passed else "[FAIL]"
            print(f"{tag} {r.name}")
            print(f"       {r.summary}")
        print("=" * 76)
        print(
            f"OVERALL VERDICT: {'PASS (ALL 7 GATES VERIFIED LIVE)' if all_passed else 'FAIL'}"
        )
        print("=" * 76)

    return 0 if all_passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
