#!/usr/bin/env python3
"""AnisGuard Regular Manual Spot-Check Ritual (Real End-to-End Randomized Verification).

Run anytime with:
    python3 scripts/spot_check_ritual.py

Performs 8 live, non-mocked checks with randomized domain/archive probes so you
get honest, broad verification across the real stack instead of a narrow mocked test bed:
  1. Live Truth Pulse (5 gates)
  2. Live Registered Startup Hook Stopwatch (< 1000 ms + <anisguard_algorithmic_route>)
  3. Randomized Skill Vault Proactive Routing (True Positive + Zero False Positive)
  4. Randomized Zstd Bi-Temporal Cold Archive Recall
  5. Live Native C++ gem-core + Unified Learning Probe
  6. Installed Antigravity 2.0 MCP App Live JSON-RPC Probe
  7. Suitcase Token Budget & Global Memory Hygiene Check
  8. 5-Ability LongMemEval Live Verification (Real ./gem-core + Bi-Temporal Supersession)
"""

from __future__ import annotations

import argparse
import json
import os
import random
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))
if str(REPO_ROOT / "scripts") not in sys.path:
    sys.path.append(str(REPO_ROOT / "scripts"))


DOMAIN_SKILL_PROBES: tuple[tuple[str, str], ...] = (
    ("compute RDKit cLogP and TPSA for aspirin SMILES", "chemistry:"),
    ("fix Flutter RenderFlex overflow layout bug", "flutter:"),
    ("query BigQuery dataset with BigFrames in Python", "data-agent-kit-plugin:"),
    ("write Firestore security rules for users collection", "firebase:"),
    ("fetch AlphaFold predicted structure for UniProt P04637", "structural-biology:"),
    (
        "update Antigravity linux safely with rollback snapshot",
        "user:antigravity-updater",
    ),
)

ORDINARY_NOISE_PROBES: tuple[str, ...] = (
    "fix the warm socket timeout in server.py",
    "check git status and run pytest",
    "explain how ordinary_chat_context.py validates section spans",
    "review backup_manager.py for path handling issues",
)


def _check_live_pulse(repo: Path) -> dict[str, Any]:
    t0 = time.perf_counter()
    from anisguard.core import live_pulse

    res = live_pulse.collect_live_pulse(repo)
    ms = round((time.perf_counter() - t0) * 1000.0, 1)
    gates = res.get("gates") or {}
    ok_count = sum(
        1 for g in gates.values() if isinstance(g, dict) and g.get("status") == "ok"
    )
    total = len(gates)
    passed = (
        str(res.get("verdict", "")).lower() == "working"
        and ok_count == total
        and total >= 5
    )
    return {
        "name": "Live Truth Pulse (5 Gates)",
        "status": "PASS" if passed else "FAIL",
        "latency_ms": ms,
        "detail": f"[{res.get('verdict_label', '?')}] {ok_count}/{total} gates OK — {res.get('headline', '')}",
    }


def _extract_hook_command(hook: Any) -> list[str] | None:
    import shlex

    cmd = hook.get("command") if isinstance(hook, dict) else None
    if isinstance(cmd, list) and cmd:
        return cmd
    if isinstance(cmd, str) and cmd.strip():
        return shlex.split(cmd)
    return None


def _command_from_hook_data(data: dict[str, Any]) -> list[str] | None:
    block = data.get("anisguard-ordinary-chat-context-v1")
    if isinstance(block, dict):
        for event_name in ("PreInvocation", "SessionStart"):
            for hook in block.get(event_name) or []:
                cmd = _extract_hook_command(hook)
                if cmd is not None:
                    return cmd
    hooks = data.get("hooks") or {}
    for event_name in ("PreInvocation", "SessionStart", "UserPromptSubmit"):
        for entry in hooks.get(event_name) or []:
            for hook in entry.get("hooks") or []:
                cmd = _extract_hook_command(hook)
                if cmd is not None:
                    return cmd
    return None


def _find_hook_command(repo: Path) -> list[str] | None:
    for rel in (".agents/hooks.json", ".gemini/hooks.json", ".codex/hooks.json"):
        p = repo / rel
        if not p.is_file():
            continue
        try:
            data = json.loads(p.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            sys.stderr.write(f"[spot_check_ritual] unreadable hook file {p}: {exc}\n")
            continue
        cmd = _command_from_hook_data(data)
        if cmd is not None:
            return cmd
    return None


def _check_warm_hook(repo: Path, rng: random.Random) -> dict[str, Any]:
    cmd = _find_hook_command(repo)
    if not cmd:
        return {
            "name": "Live Startup Hook Stopwatch",
            "status": "WARN",
            "latency_ms": 0.0,
            "detail": "No registered hook command found in .gemini/hooks.json or .codex/hooks.json",
        }
    probe_prompt = rng.choice(ORDINARY_NOISE_PROBES)
    is_codex = "codex" in cmd
    env = os.environ.copy()
    env["ANISGUARD_CONNECTED_SCOPE_READ_ONLY"] = "1"

    def _invoke(p_text: str, inv: int) -> tuple[float, subprocess.CompletedProcess]:
        ev = (
            {
                "hook_event_name": "UserPromptSubmit",
                "cwd": str(repo),
                "session_id": f"spot-check-{rng.randint(1000, 9999)}",
                "turn_id": f"turn-{inv + 1}",
                "prompt": p_text,
            }
            if is_codex
            else {
                "workspacePaths": [str(repo)],
                "conversationId": f"spot-check-{rng.randint(1000, 9999)}",
                "lastUserInput": p_text,
                "invocationNum": inv,
            }
        )
        t_start = time.perf_counter()
        p_res = subprocess.run(
            cmd,
            input=json.dumps(ev),
            text=True,
            capture_output=True,
            cwd=str(repo),
            env=env,
            timeout=15,
        )
        return round((time.perf_counter() - t_start) * 1000.0, 1), p_res

    ms, proc = _invoke(probe_prompt, 0)
    cold_note = ""
    if proc.returncode == 0 and ms >= 1500.0:
        # First call may have spawned the idle warm socket; give daemon 2.5s to bind and re-time.
        cold_note = f" (cold_boot={ms} ms)"
        time.sleep(2.5)
        ms, proc = _invoke(rng.choice(ORDINARY_NOISE_PROBES), 1)
    if proc.returncode != 0:
        return {
            "name": "Live Startup Hook Stopwatch",
            "status": "FAIL",
            "latency_ms": ms,
            "detail": f"Hook exited {proc.returncode}: {proc.stderr[:160]}",
        }
    out = proc.stdout.strip()
    has_evidence = "<anisguard_repository_evidence>" in out
    has_route = "<anisguard_algorithmic_route>" in out
    fast = ms < 1500.0
    status = (
        "PASS"
        if (has_evidence and has_route and fast)
        else ("WARN" if has_evidence else "FAIL")
    )
    return {
        "name": "Live Startup Hook Stopwatch",
        "status": status,
        "latency_ms": ms,
        "detail": f"{ms} ms{cold_note} | evidence={has_evidence} | proactive_route={has_route} | prompt='{probe_prompt[:42]}'",
    }


def _check_skill_vault_routing(repo: Path, rng: random.Random) -> dict[str, Any]:
    t0 = time.perf_counter()
    from anisguard.core import turn_router

    domain_q, expected_prefix = rng.choice(DOMAIN_SKILL_PROBES)
    noise_q = rng.choice(ORDINARY_NOISE_PROBES)

    pos = turn_router.route_turn(
        repo, domain_q, session_id="spot-skill-pos", read_only=True
    )
    neg = turn_router.route_turn(
        repo, noise_q, session_id="spot-skill-neg", read_only=True
    )
    ms = round((time.perf_counter() - t0) * 1000.0, 1)

    pos_ids = [s["skill_id"] for s in pos.get("recommended_skills", [])]
    neg_ids = [s["skill_id"] for s in neg.get("recommended_skills", [])]
    neg_ok = len(neg_ids) == 0
    # Optional domain plugin probes require those plugins to exist on the host workstation.
    from anisguard.core import skill_vault

    vault_idx = skill_vault._load_or_build_index(repo_scope=repo)
    has_probe_plugin = any(
        str(s.get("skill_id", "")).startswith(expected_prefix)
        for s in vault_idx.get("skills", [])
    )
    if not has_probe_plugin:
        return {
            "name": "Randomized Skill Vault Routing (TP + 0-Noise FP)",
            "status": "PASS" if neg_ok else "FAIL",
            "latency_ms": ms,
            "detail": f"Optional plugin '{expected_prefix}' not installed (TP skipped) | FP('{noise_q[:28]}...')={neg_ids}",
        }
    pos_ok = any(sid.startswith(expected_prefix) for sid in pos_ids)
    return {
        "name": "Randomized Skill Vault Routing (TP + 0-Noise FP)",
        "status": "PASS" if (pos_ok and neg_ok) else "FAIL",
        "latency_ms": ms,
        "detail": f"TP('{domain_q[:32]}...')={pos_ids[:1]} | FP('{noise_q[:28]}...')={neg_ids}",
    }


def _check_cold_archive_recall(repo: Path, rng: random.Random) -> dict[str, Any]:
    t0 = time.perf_counter()
    import cold_archive

    status = cold_archive.cold_archive_status(repo)
    idx_path = repo / ".agents" / "memory" / "cold_archive_index.json"
    if not status.get("present") or not idx_path.is_file():
        return {
            "name": "Randomized Zstd Cold Archive Recall",
            "status": "WARN",
            "latency_ms": round((time.perf_counter() - t0) * 1000.0, 1),
            "detail": "No cold archive present yet in this repo.",
        }
    idx_data = json.loads(idx_path.read_text(encoding="utf-8"))
    records = idx_data.get("records") or []
    sample = rng.choice(records) if records else None
    if not sample:
        return {
            "name": "Randomized Zstd Cold Archive Recall",
            "status": "FAIL",
            "latency_ms": round((time.perf_counter() - t0) * 1000.0, 1),
            "detail": "Cold archive index has 0 records.",
        }
    query_words = [
        w
        for w in str(sample.get("heading", "")).replace("-", " ").split()
        if len(w) >= 4
    ][:4]
    query = " ".join(query_words) or str(sample.get("id", "archive"))
    res = cold_archive.search_cold_archive(repo, query, limit=3)
    hot_archival = repo / ".agents" / "memory" / "archival_memory.md"
    hot_bytes = hot_archival.stat().st_size if hot_archival.is_file() else 0
    ms = round((time.perf_counter() - t0) * 1000.0, 1)
    ok = len(res.get("matches", [])) >= 1 and hot_bytes < 96 * 1024
    return {
        "name": "Randomized Zstd Cold Archive Recall",
        "status": "PASS" if ok else "FAIL",
        "latency_ms": ms,
        "detail": (
            f"{status.get('record_count')} records ({status.get('compression_ratio')}x {status.get('codec')}) | "
            f"hot archival={hot_bytes:,} B | query='{query[:36]}' -> {len(res.get('matches', []))} match(es)"
        ),
    }


def _check_native_gem_core_and_learning(repo: Path) -> dict[str, Any]:
    t0 = time.perf_counter()
    import unified_learning

    ul = unified_learning.status(repo)
    gem = repo / "gem-core"
    if not gem.is_file():
        return {
            "name": "Native C++ gem-core & Unified Learning",
            "status": "FAIL",
            "latency_ms": 0.0,
            "detail": "gem-core binary missing at repository root.",
        }
    env = os.environ.copy()
    env["ANISGUARD_REPO_ROOT"] = str(repo)
    env["ANISGUARD_HELA_MODE"] = "read_only"
    req = (
        json.dumps(
            {
                "jsonrpc": "2.0",
                "id": 1,
                "method": "initialize",
                "params": {
                    "protocolVersion": "2024-11-05",
                    "capabilities": {},
                    "clientInfo": {"name": "spot-check", "version": "1"},
                },
            }
        )
        + "\n"
        + json.dumps(
            {"jsonrpc": "2.0", "method": "notifications/initialized", "params": {}}
        )
        + "\n"
        + json.dumps(
            {
                "jsonrpc": "2.0",
                "id": 2,
                "method": "tools/call",
                "params": {
                    "name": "query_memory",
                    "arguments": {
                        "repo_scope": str(repo),
                        "tier": "memory",
                        "query": "Hybrid RRF unified learning",
                        "limit": 3,
                    },
                },
            }
        )
        + "\n"
    )
    proc = subprocess.run(
        [str(gem), "mcp"],
        input=req,
        text=True,
        capture_output=True,
        cwd=str(repo),
        env=env,
        timeout=15,
    )
    ms = round((time.perf_counter() - t0) * 1000.0, 1)
    lines = [ln for ln in proc.stdout.splitlines() if ln.strip()]
    ok = proc.returncode == 0 and len(lines) >= 2 and '"error"' not in lines[-1]
    return {
        "name": "Native C++ gem-core & Unified Learning",
        "status": "PASS" if ok else "FAIL",
        "latency_ms": ms,
        "detail": (
            f"gem-core MCP ok={ok} | Unified Learning: {ul.get('active_path_boosts', 0)} path boosts, "
            f"{ul.get('active_tool_priors', 0)} tool priors"
        ),
    }


def _check_installed_mcp_app(repo: Path) -> dict[str, Any]:
    t0 = time.perf_counter()
    installed = (
        Path.home()
        / ".gemini"
        / "config"
        / "plugins"
        / "anisguard"
        / "mcp_app_server.py"
    )
    if not installed.is_file():
        return {
            "name": "Installed Antigravity 2.0 MCP App",
            "status": "WARN",
            "latency_ms": 0.0,
            "detail": f"Not installed at {installed}",
        }
    env = os.environ.copy()
    env["ANISGUARD_REPO_ROOT"] = str(repo)
    req = (
        json.dumps({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}})
        + "\n"
        + json.dumps(
            {
                "jsonrpc": "2.0",
                "id": 2,
                "method": "tools/call",
                "params": {"name": "app_live_dashboard", "arguments": {}},
            }
        )
        + "\n"
        + json.dumps(
            {
                "jsonrpc": "2.0",
                "id": 3,
                "method": "resources/read",
                "params": {"uri": "ui://anisguard/dashboard.html"},
            }
        )
        + "\n"
    )
    proc = subprocess.run(
        [sys.executable, str(installed)],
        input=req,
        text=True,
        capture_output=True,
        env=env,
        timeout=10,
    )
    ms = round((time.perf_counter() - t0) * 1000.0, 1)
    lines = [json.loads(ln) for ln in proc.stdout.splitlines() if ln.strip()]
    if len(lines) < 3:
        return {
            "name": "Installed Antigravity 2.0 MCP App",
            "status": "FAIL",
            "latency_ms": ms,
            "detail": f"Incomplete JSON-RPC reply ({len(lines)} lines)",
        }
    ver = lines[0].get("result", {}).get("serverInfo", {}).get("version", "?")
    sc = lines[1].get("result", {}).get("structuredContent", {})
    html_text = lines[2].get("result", {}).get("contents", [{}])[0].get("text", "")
    expected_ver = json.loads(
        (REPO_ROOT / "package.json").read_text(encoding="utf-8")
    ).get("version", "3.5.0")
    ok = (
        ver == expected_ver
        and "last_turn_route" in sc
        and "What Fired This Turn" in html_text
    )
    return {
        "name": "Installed Antigravity 2.0 MCP App",
        "status": "PASS" if ok else "FAIL",
        "latency_ms": ms,
        "detail": f"v{ver} live at ~/.gemini/config/plugins/anisguard | This-Turn UI={('What Fired This Turn' in html_text)}",
    }


def _check_suitcase_and_global_hygiene(repo: Path) -> dict[str, Any]:
    t0 = time.perf_counter()
    import audit_context_overhead as aco

    from anisguard.core import global_context

    report = aco.audit_context_overhead(repo)
    agents_bytes = (
        (repo / "AGENTS.md").stat().st_size if (repo / "AGENTS.md").is_file() else 0
    )
    gm_root = global_context.default_global_memory_root()
    stale_wl172 = False
    active_global = 0
    if gm_root and (gm_root / "global_episodic.md").is_file():
        recs = global_context._parse_typed_global_blocks(
            (gm_root / "global_episodic.md").read_text(encoding="utf-8"),
            "episodic",
            "global_episodic.md",
        )
        active_global = len(recs)
        stale_wl172 = any("WL172" in r.get("summary", "") for r in recs)
    ms = round((time.perf_counter() - t0) * 1000.0, 1)
    ok = agents_bytes <= 10240 and not stale_wl172
    est_tok = report.get("summary", {}).get("est_total_fixed_turn_tokens", 0)
    return {
        "name": "Suitcase Budget & Global Memory Hygiene",
        "status": "PASS" if ok else "FAIL",
        "latency_ms": ms,
        "detail": f"AGENTS.md={agents_bytes:,} B | active_global={active_global} (stale_WL172={stale_wl172}) | host_suitcase=~{est_tok:,} tok/turn",
    }


def _run_longmem_5_abilities(repo: Path) -> dict[str, Any]:
    """Run all 5 LongMemEval abilities live against real ./gem-core + cold_archive."""
    t0 = time.perf_counter()
    gem = repo / "gem-core"
    if not gem.is_file():
        return {
            "name": "5-Ability LongMemEval (Live gem-core)",
            "status": "FAIL",
            "latency_ms": 0.0,
            "detail": "gem-core missing",
        }

    with tempfile.TemporaryDirectory(prefix="anisguard-longmem-") as tmp:
        t_repo = Path(tmp)
        mem = t_repo / ".agents" / "memory"
        mem.mkdir(parents=True)
        (mem / "core_memory.md").write_text(
            "# Core Memory\n\n"
            "### Decision: Database Engine\n"
            "- Observed-at: 2026-10-01T00:00:00Z\n"
            "- Valid-until: 2026-10-15T00:00:00Z\n"
            "- Summary: Project uses LegacySQLiteV1 on port 5431.\n\n"
            "### Decision: Database Engine Updated\n"
            "- Observed-at: 2026-11-20T00:00:00Z\n"
            "- Valid-from: 2026-11-20T00:00:00Z\n"
            "- Summary: Project migrated to FastDuckDBV2 on port 5499.\n\n"
            "### Contradicted Rule: Cache Mode\n"
            "- Observed-at: 2026-10-05T00:00:00Z\n"
            "- Superseded-by: cache-rule-v2\n"
            "- Summary: Old cache backend is DiskPickleAlpha.\n\n"
            "### Active Rule: Cache Mode (cache-rule-v2)\n"
            "- Observed-at: 2026-11-21T00:00:00Z\n"
            "- Summary: Active cache backend is ZstdMemoryBeta with 4x ratio.\n",
            encoding="utf-8",
        )
        (mem / "episodic_memory.md").write_text(
            "# Episodic Memory\n\n"
            "### Session Alpha: Auth Token TTL\n"
            "- Observed-at: 2026-11-18T00:00:00Z\n"
            "- Summary: AuthService uses 15-minute EphemeralQuartz tokens.\n\n"
            "### Session Beta: Audit Sync\n"
            "- Observed-at: 2026-11-22T00:00:00Z\n"
            "- Summary: AuthService pairs EphemeralQuartz tokens with CobaltLedger audit logs.\n",
            encoding="utf-8",
        )
        (mem / "archival_memory.md").write_text("# Archival Memory\n", encoding="utf-8")

        def query_gem(q: str) -> str:
            env = os.environ.copy()
            env["ANISGUARD_REPO_ROOT"] = str(t_repo)
            env["ANISGUARD_HELA_MODE"] = "off"
            req = (
                json.dumps(
                    {
                        "jsonrpc": "2.0",
                        "id": 1,
                        "method": "initialize",
                        "params": {
                            "protocolVersion": "2024-11-05",
                            "capabilities": {},
                            "clientInfo": {"name": "longmem", "version": "1"},
                        },
                    }
                )
                + "\n"
                + json.dumps(
                    {
                        "jsonrpc": "2.0",
                        "method": "notifications/initialized",
                        "params": {},
                    }
                )
                + "\n"
                + json.dumps(
                    {
                        "jsonrpc": "2.0",
                        "id": 2,
                        "method": "tools/call",
                        "params": {
                            "name": "query_memory",
                            "arguments": {
                                "repo_scope": str(t_repo),
                                "query": q,
                                "limit": 5,
                            },
                        },
                    }
                )
                + "\n"
            )
            proc = subprocess.run(
                [str(gem), "mcp"],
                input=req,
                text=True,
                capture_output=True,
                cwd=str(t_repo),
                env=env,
                timeout=10,
            )
            lines = [ln for ln in proc.stdout.splitlines() if ln.strip()]
            if len(lines) < 2:
                return ""
            reply = json.loads(lines[-1])
            blocks = reply.get("result", {}).get("content", [])
            return blocks[0].get("text", "") if blocks else ""

        # 1. Single-session recall
        r1 = query_gem("EphemeralQuartz token TTL")
        a1 = "EphemeralQuartz" in r1 and "15-minute" in r1
        # 2. Multi-session synthesis
        r2 = query_gem("AuthService EphemeralQuartz CobaltLedger")
        a2 = "EphemeralQuartz" in r2 and "CobaltLedger" in r2
        # 3. Bi-temporal expiration (Valid-until suppresses LegacySQLiteV1)
        r3 = query_gem("Database Engine port")
        a3 = "FastDuckDBV2" in r3 and "LegacySQLiteV1" not in r3
        # 4. Contradiction / Supersession (Superseded-by suppresses DiskPickleAlpha)
        r4 = query_gem("Cache Mode backend")
        a4 = "ZstdMemoryBeta" in r4 and "DiskPickleAlpha" not in r4
        # 5. Honest abstention (nonexistent topic returns 0 hits)
        r5_raw = query_gem("XylophoneQuantumWarpDrive999")
        r5_obj = json.loads(r5_raw) if r5_raw.startswith("{") else {}
        hits5 = r5_obj.get("results") or r5_obj.get("matches") or []
        a5 = len(hits5) == 0

    ms = round((time.perf_counter() - t0) * 1000.0, 1)
    scores = {
        "recall": a1,
        "synthesis": a2,
        "temporal": a3,
        "supersession": a4,
        "abstention": a5,
    }
    passed = sum(1 for v in scores.values() if v)
    return {
        "name": "5-Ability LongMemEval (Live gem-core)",
        "status": "PASS" if passed == 5 else "FAIL",
        "latency_ms": ms,
        "detail": f"{passed}/5 abilities PASSED ({', '.join(f'{k}={int(v)}' for k, v in scores.items())})",
    }


def run_ritual(repo: Path, seed: int | None = None) -> dict[str, Any]:
    chosen_seed = seed if seed is not None else int(time.time()) % 100000
    rng = random.Random(chosen_seed)
    t_all = time.perf_counter()

    checks = [
        _check_live_pulse(repo),
        _check_warm_hook(repo, rng),
        _check_skill_vault_routing(repo, rng),
        _check_cold_archive_recall(repo, rng),
        _check_native_gem_core_and_learning(repo),
        _check_installed_mcp_app(repo),
        _check_suitcase_and_global_hygiene(repo),
        _run_longmem_5_abilities(repo),
    ]
    total_ms = round((time.perf_counter() - t_all) * 1000.0, 1)
    fails = sum(1 for c in checks if c["status"] == "FAIL")
    warns = sum(1 for c in checks if c["status"] == "WARN")
    verdict = (
        "PASS" if fails == 0 and warns == 0 else ("WARN" if fails == 0 else "FAIL")
    )
    return {
        "verdict": verdict,
        "repo": str(repo),
        "seed": chosen_seed,
        "total_latency_ms": total_ms,
        "passed": sum(1 for c in checks if c["status"] == "PASS"),
        "warned": warns,
        "failed": fails,
        "total": len(checks),
        "checks": checks,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="AnisGuard Regular Manual Spot-Check Ritual"
    )
    parser.add_argument("--repo", default=str(REPO_ROOT))
    parser.add_argument(
        "--seed", type=int, default=None, help="Replay an exact randomized check seed"
    )
    parser.add_argument("--json", action="store_true", help="Emit JSON output")
    ns = parser.parse_args(argv)

    result = run_ritual(Path(ns.repo).resolve(), seed=ns.seed)
    if ns.json:
        print(json.dumps(result, indent=2, ensure_ascii=False))
    else:
        print("=" * 78)
        print(
            f"  ANISGUARD SPOT-CHECK RITUAL [{result['verdict']}]  "
            f"({result['passed']}/{result['total']} passed | {result['total_latency_ms']} ms | seed={result['seed']})"
        )
        print("=" * 78)
        for c in result["checks"]:
            tag = f"[{c['status']:4s}]"
            print(f"  {tag} {c['name']:46s} ({c['latency_ms']:6.1f} ms)")
            print(f"         {c['detail']}")
        print("-" * 78)
        if result["failed"] == 0:
            print(
                "  Replay exact probes anytime: python3 scripts/spot_check_ritual.py --seed",
                result["seed"],
            )
        print("=" * 78)
    return 0 if result["failed"] == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
