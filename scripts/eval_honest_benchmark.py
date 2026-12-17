#!/usr/bin/env python3
"""Independent BenchmarkQED-style assertion-based multi-repo retrieval benchmark.

Evaluates final delivered host packets (never hidden internal candidates) across
real repositories under strict read-only Observer mode (`ANISGUARD_OBSERVER_MODE=1`,
`ANISGUARD_CONNECTED_SCOPE_READ_ONLY=1`, `ANISGUARD_HELA_MODE=off`) with zero
circular graph-derived targets.

Head-to-head systems on identical tasks and byte caps:
  1. baseline_bm25              - Pure lexical BM25 (no V3 ranker/PPR/FlyHash/bundle)
  2. baseline_repo_map          - Independent Aider-style Repo-Map (lexical + graph centrality)
  3. baseline_bm25_direct_1hop  - Pure BM25 + top-weighted direct 1-hop graph neighbor
  4. incumbent_v3               - Current AnisGuard V3 + bundle_optimizer + 1-hop structural
  5. candidate_rep_select       - Incumbent + GraphRAG Zero Representative Evidence Selection
  6. candidate_proto_a          - Incumbent + Prototype A Laplacian heat-diffusion tail
  7. candidate_rep_plus_proto_a - Representative Evidence Selection + Prototype A
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import time
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from anisguard.core import (  # noqa: E402
    adaptive_lod,
    elastic_budget,
    exploratory_diffusion,
)
from scripts.eval_retrieval_scoreboard import (  # noqa: E402
    DEFAULT_INDEXES,
    DEFAULT_REPOS,
    WarmGemCoreMCP,
    extract_ranked_files,
)

DEFAULT_SUITE = ROOT / "evaluation" / "honest_assertion_benchmark_v1.json"
DEFAULT_PACKET_BUDGET = 12288
_TOKEN_RE = re.compile(r"[a-z0-9_]{3,}")
_FILE_REF_RE = re.compile(r"`([A-Za-z0-9_./-]+\.[A-Za-z0-9_]+)`")


def _percentile(values: list[float], pct: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    idx = min(len(ordered) - 1, max(0, int(round((pct / 100.0) * (len(ordered) - 1)))))
    return round(ordered[idx], 2)


def _strip_benchmark_self_evidence(cleaned: str) -> str:
    """Drop any evidence block referencing the benchmark JSON itself to prevent leakage."""
    if "honest_assertion_benchmark" not in cleaned:
        return cleaned
    blocks = re.split(r"(?m)(?=^###\s+Evidence:)", cleaned)
    kept = [b for b in blocks if "honest_assertion_benchmark" not in b]
    return "".join(kept).strip()


def _unwrap_and_pack_native(
    raw_mcp_text: str,
    extra_sections: list[str],
    max_bytes: int,
) -> tuple[str, str]:
    """Unwrap gem-core MCP JSON envelope and pack exactly like ordinary_chat_context.py."""
    cleaned, unwrapped = adaptive_lod._unwrap_gem_core_packet(raw_mcp_text or "")
    cleaned = _strip_benchmark_self_evidence(cleaned)
    unwrapped = _strip_benchmark_self_evidence(unwrapped)
    extras = [s for s in extra_sections if s]
    extras_bytes = sum(len((s + "\n\n").encode("utf-8")) for s in extras)
    native_cap = max(1024, max_bytes - min(extras_bytes, max_bytes // 3))
    packed_native = (
        adaptive_lod._pack_evidence_blocks_lossless(cleaned, native_cap)
        if cleaned
        else ""
    )
    sections = [s for s in [packed_native, *extras] if s]
    final_pkt = (
        adaptive_lod._pack_tiered_sections(sections, max_bytes) if sections else ""
    )
    return final_pkt, unwrapped


def _normalize_delivered_files(packet: str, repo: Path) -> list[str]:
    ranked = extract_ranked_files(packet, repo)
    seen = set(ranked)
    out = [p for p in ranked if "honest_assertion_benchmark" not in p]
    root_prefix = repo.resolve().as_posix().rstrip("/") + "/"
    for match in _FILE_REF_RE.findall(packet or ""):
        clean = match.strip().replace("\\", "/")
        if clean.startswith(root_prefix):
            clean = clean[len(root_prefix) :]
        if (
            clean
            and "honest_assertion_benchmark" not in clean
            and clean not in seen
            and (repo / clean).is_file()
        ):
            seen.add(clean)
            out.append(clean)
    return out


def _score_delivered_packet(
    task: dict[str, Any],
    packet: str,
    repo: Path,
    *,
    tail_paths: list[str] | None = None,
) -> dict[str, Any]:
    # Grade assertion coverage strictly on files whose actual evidence blocks were
    # delivered (not bare backticked 1-hop filenames lacking code contents).
    substantive = _extract_primary_evidence_paths(packet, repo)
    delivered = _normalize_delivered_files(packet, repo)
    substantive_set = set(substantive)
    assertions = task.get("required_assertions") or []
    sat = 0
    for assertion in assertions:
        wanted = set(assertion.get("any_of_files") or [])
        if wanted & substantive_set:
            sat += 1
    assertion_cov = sat / len(assertions) if assertions else 1.0

    groups = task.get("relevant_groups") or []
    hit_groups = 0
    for grp in groups:
        if set(grp.get("files") or []) & substantive_set:
            hit_groups += 1
    group_recall = hit_groups / len(groups) if groups else 1.0

    relevant_set = set(task.get("relevant_files") or [])
    fidelity = (
        sum(1 for f in substantive if f in relevant_set) / len(substantive)
        if substantive
        else 0.0
    )

    negated = [str(n).lower() for n in (task.get("negated_targets") or []) if n]
    tail_list = tail_paths or []
    # Check negation across BOTH primary delivered evidence and exploratory tail paths
    # (never trivially True when tail_paths is empty).
    neg_checked_paths = list(substantive) + list(tail_list)
    neg_ok = True
    if negated:
        neg_ok = not any(
            any(neg in p.lower() for neg in negated) for p in neg_checked_paths
        )

    strict_ok: bool | None = None
    if task.get("expect_strict_compiler"):
        primary_wanted = (
            set((assertions[0].get("any_of_files") or [])) if assertions else set()
        )
        strict_ok = (len(tail_list) == 0) and bool(
            substantive and substantive[0] in primary_wanted
        )

    return {
        "assertion_coverage": assertion_cov,
        "relevant_group_recall": group_recall,
        "topical_fidelity": fidelity,
        "delivered_count": len(substantive),
        "all_mentioned_count": len(delivered),
        "packet_bytes": len(packet.encode("utf-8")),
        "negation_ok": neg_ok,
        "strict_ok": strict_ok,
    }


def _extract_primary_evidence_paths(packet: str, repo: Path) -> list[str]:
    return [
        p
        for p in extract_ranked_files(packet, repo)
        if "honest_assertion_benchmark" not in p
    ]


def _eval_repo_map_baseline(
    repo: Path,
    prompt: str,
    adj: dict[str, list[tuple[str, float]]],
    max_bytes: int,
) -> tuple[str, float]:
    """Independent Aider-style Repo-Map baseline: lexical path/symbol match + graph centrality."""
    t0 = time.perf_counter()
    q_tokens = set(_TOKEN_RE.findall((prompt or "").lower()))
    scored: list[tuple[float, str]] = []
    for path, edges in adj.items():
        p_tokens = set(_TOKEN_RE.findall(path.lower()))
        overlap = len(q_tokens & p_tokens)
        centrality = min(1.0, len(edges) / 25.0)
        score = overlap * 2.0 + centrality * 0.35
        if overlap > 0 or centrality >= 0.4:
            scored.append((score, path))
    scored.sort(key=lambda item: (-item[0], item[1]))
    lines = ["## Repo-Map Structural Context"]
    used = len((lines[0] + "\n").encode("utf-8"))
    for _, rel in scored[:12]:
        full = repo / rel
        if not full.is_file() or full.is_symlink():
            continue
        try:
            with full.open("rb") as fh:
                head = fh.read(900).decode("utf-8", errors="replace")
        except OSError:
            continue
        blk = f"### Evidence: `{rel}` (lines 1-20)\n{head[:600]}"
        need = len((blk + "\n\n").encode("utf-8"))
        if used + need > max_bytes:
            break
        lines.append(blk)
        used += need
    elapsed = (time.perf_counter() - t0) * 1000.0
    return "\n\n".join(lines), elapsed


def _append_direct_1hop_neighbor(
    repo: Path,
    seeds: list[str],
    adj: dict[str, list[tuple[str, float]]],
) -> str:
    seen = set(seeds)
    picks: list[str] = []
    for seed in seeds[:3]:
        neighbors = sorted(adj.get(seed, ()), key=lambda kv: (-kv[1], kv[0]))
        for dst, _ in neighbors:
            if dst not in seen and (repo / dst).is_file():
                seen.add(dst)
                picks.append(dst)
                break
        if len(picks) >= 2:
            break
    if not picks:
        return ""
    lines = ["### Direct 1-Hop Graph Neighbors"] + [f"- `{p}`" for p in picks]
    return "\n".join(lines)


def _append_proto_a_tail(
    repo: Path,
    prompt: str,
    seeds: list[str],
    delivered_all: list[str],
    negated: list[str],
    adj_cache: tuple[dict[str, list[tuple[str, float]]], dict[str, float]],
) -> tuple[str, list[str]]:
    if not seeds:
        return "", []
    # Rank-ordered normalized proxy scores matching top-candidate decay
    scores = [round(max(0.15, 1.0 - 0.18 * i), 3) for i in range(len(seeds))]
    dec = exploratory_diffusion.select_exploratory_tail(
        repo,
        prompt=prompt,
        core_paths=seeds[:4],
        core_scores=scores,
        negated_targets=negated,
        exclude_paths=delivered_all,
        cache_epoch=0,
        adj_cache=adj_cache,
    )
    tail_paths = [item["path"] for item in (dec.get("tail") or [])]
    block = exploratory_diffusion.format_exploratory_tail_section(dec, max_bytes=320)
    return block, tail_paths


def _aggregate_metrics(
    rows: list[dict[str, Any]], latencies: list[float]
) -> dict[str, Any]:
    n = max(1, len(rows))
    strict_rows = [r for r in rows if r["strict_ok"] is not None]
    neg_rows = [r for r in rows if r["negation_ok"] is not None]
    return {
        "tasks": len(rows),
        "assertion_coverage": round(sum(r["assertion_coverage"] for r in rows) / n, 4),
        "relevant_group_recall": round(
            sum(r["relevant_group_recall"] for r in rows) / n, 4
        ),
        "topical_fidelity": round(sum(r["topical_fidelity"] for r in rows) / n, 4),
        "avg_packet_bytes": round(sum(r["packet_bytes"] for r in rows) / n, 1),
        "strict_zero_noise_rate": round(
            sum(1 for r in strict_rows if r["strict_ok"]) / max(1, len(strict_rows)), 4
        )
        if strict_rows
        else None,
        "negation_respect_rate": round(
            sum(1 for r in neg_rows if r["negation_ok"]) / max(1, len(neg_rows)), 4
        ),
        "latency_p50_ms": _percentile(latencies, 50.0),
        "latency_p95_ms": _percentile(latencies, 95.0),
    }


def _run_repo_benchmark(
    repo_name: str,
    repo: Path,
    index_path: Path,
    binary: Path,
    tasks: list[dict[str, Any]],
    max_packet_bytes: int,
) -> dict[str, Any]:
    adj_cache = exploratory_diffusion.load_ast_graph_adjacency(repo)
    adj = adj_cache[0]
    systems = (
        "baseline_bm25",
        "baseline_repo_map",
        "baseline_bm25_direct_1hop",
        "incumbent_v3",
        "candidate_rep_select",
        "candidate_proto_a",
        "candidate_rep_plus_proto_a",
    )
    rows: dict[str, list[dict[str, Any]]] = {s: [] for s in systems}
    lats: dict[str, list[float]] = {s: [] for s in systems}

    ro_env = {
        "ANISGUARD_OBSERVER_MODE": "1",
        "ANISGUARD_CONNECTED_SCOPE_READ_ONLY": "1",
    }

    with (
        WarmGemCoreMCP(
            binary,
            repo,
            index_path,
            hela_mode="off",
            extra_env={
                **ro_env,
                "ANISGUARD_V3_SOFT_RANK": "0",
                "ANISGUARD_V3_BUNDLE": "0",
                "ANISGUARD_V3_PPR": "0",
                "ANISGUARD_V3_FLYHASH": "0",
                "ANISGUARD_V3_REP_SELECT": "0",
            },
        ) as bm25_client,
        WarmGemCoreMCP(
            binary,
            repo,
            index_path,
            hela_mode="off",
            extra_env={**ro_env, "ANISGUARD_V3_REP_SELECT": "0"},
        ) as v3_client,
        WarmGemCoreMCP(
            binary,
            repo,
            index_path,
            hela_mode="off",
            extra_env={**ro_env, "ANISGUARD_V3_REP_SELECT": "1"},
        ) as rep_client,
    ):
        for task in tasks:
            prompt = str(task["prompt"])
            negated = list(task.get("negated_targets") or [])

            # 1. Pure BM25 & 3. BM25 + direct 1-hop neighbor
            bm25_raw, bm25_ms = bm25_client.query_memory(
                prompt, tier="all", retrieval_mode="lexical"
            )
            bm25_pkt, _ = _unwrap_and_pack_native(bm25_raw, [], max_packet_bytes)
            rows["baseline_bm25"].append(_score_delivered_packet(task, bm25_pkt, repo))
            lats["baseline_bm25"].append(bm25_ms)

            bm25_seeds = _extract_primary_evidence_paths(bm25_pkt, repo)
            t_d = time.perf_counter()
            d1_blk = _append_direct_1hop_neighbor(repo, bm25_seeds, adj)
            d1_ms = bm25_ms + (time.perf_counter() - t_d) * 1000.0
            d1_pkt, _ = _unwrap_and_pack_native(bm25_raw, [d1_blk], max_packet_bytes)
            rows["baseline_bm25_direct_1hop"].append(
                _score_delivered_packet(task, d1_pkt, repo)
            )
            lats["baseline_bm25_direct_1hop"].append(d1_ms)

            # 2. Independent Repo-Map baseline
            rm_pkt, rm_ms = _eval_repo_map_baseline(repo, prompt, adj, max_packet_bytes)
            rows["baseline_repo_map"].append(
                _score_delivered_packet(task, rm_pkt, repo)
            )
            lats["baseline_repo_map"].append(rm_ms)

            # 4. Incumbent V3 + 1-hop structural neighbors
            v3_raw, v3_ms = v3_client.query_memory(
                prompt, tier="all", retrieval_mode="adaptive"
            )
            _, v3_unwrapped = adaptive_lod._unwrap_gem_core_packet(v3_raw)
            v3_unwrapped = _strip_benchmark_self_evidence(v3_unwrapped)
            t_s = time.perf_counter()
            struct_v3 = adaptive_lod.query_structural_neighbors_for_evidence(
                repo, v3_unwrapped, max_bytes=1200
            )
            struct_v3_ms = (time.perf_counter() - t_s) * 1000.0
            v3_pkt, _ = _unwrap_and_pack_native(v3_raw, [struct_v3], max_packet_bytes)
            rows["incumbent_v3"].append(_score_delivered_packet(task, v3_pkt, repo))
            lats["incumbent_v3"].append(v3_ms + struct_v3_ms)

            # 6. Incumbent V3 + Prototype A
            v3_primary = _extract_primary_evidence_paths(v3_pkt, repo)
            v3_all = _normalize_delivered_files(v3_pkt, repo)
            t_pa = time.perf_counter()
            pa_blk, pa_tail = _append_proto_a_tail(
                repo, prompt, v3_primary[:4], v3_all, negated, adj_cache
            )
            pa_ms = v3_ms + struct_v3_ms + (time.perf_counter() - t_pa) * 1000.0
            pa_pkt, _ = _unwrap_and_pack_native(
                v3_raw, [struct_v3, pa_blk], max_packet_bytes
            )
            rows["candidate_proto_a"].append(
                _score_delivered_packet(task, pa_pkt, repo, tail_paths=pa_tail)
            )
            lats["candidate_proto_a"].append(pa_ms)

            # 5. Representative Evidence Selection (GraphRAG Zero)
            rep_raw, rep_ms = rep_client.query_memory(
                prompt, tier="all", retrieval_mode="adaptive"
            )
            _, rep_unwrapped = adaptive_lod._unwrap_gem_core_packet(rep_raw)
            rep_unwrapped = _strip_benchmark_self_evidence(rep_unwrapped)
            t_rs = time.perf_counter()
            struct_rep = adaptive_lod.query_structural_neighbors_for_evidence(
                repo, rep_unwrapped, max_bytes=1200
            )
            struct_rep_ms = (time.perf_counter() - t_rs) * 1000.0
            rep_pkt, _ = _unwrap_and_pack_native(
                rep_raw, [struct_rep], max_packet_bytes
            )
            rows["candidate_rep_select"].append(
                _score_delivered_packet(task, rep_pkt, repo)
            )
            lats["candidate_rep_select"].append(rep_ms + struct_rep_ms)

            # 7. Representative Evidence Selection + Prototype A
            rep_primary = _extract_primary_evidence_paths(rep_pkt, repo)
            rep_all = _normalize_delivered_files(rep_pkt, repo)
            t_rpa = time.perf_counter()
            rpa_blk, rpa_tail = _append_proto_a_tail(
                repo, prompt, rep_primary[:4], rep_all, negated, adj_cache
            )
            rpa_ms = rep_ms + struct_rep_ms + (time.perf_counter() - t_rpa) * 1000.0
            rpa_pkt, _ = _unwrap_and_pack_native(
                rep_raw, [struct_rep, rpa_blk], max_packet_bytes
            )
            rows["candidate_rep_plus_proto_a"].append(
                _score_delivered_packet(task, rpa_pkt, repo, tail_paths=rpa_tail)
            )
            lats["candidate_rep_plus_proto_a"].append(rpa_ms)

    return {
        "repo": repo_name,
        "graph_nodes": len(adj),
        "systems": {s: _aggregate_metrics(rows[s], lats[s]) for s in systems},
        "raw_rows": rows,
        "raw_lats": lats,
    }


def _evaluate_graduation_gates(
    pooled: dict[str, dict[str, Any]],
    per_repo: dict[str, dict[str, Any]],
) -> dict[str, Any]:
    inc = pooled["incumbent_v3"]
    verdicts: dict[str, Any] = {}
    for cand_key in (
        "candidate_rep_select",
        "candidate_proto_a",
        "candidate_rep_plus_proto_a",
    ):
        cand = pooled[cand_key]
        d_cov = round(cand["assertion_coverage"] - inc["assertion_coverage"], 4)
        d_grp = round(cand["relevant_group_recall"] - inc["relevant_group_recall"], 4)
        d_fid = round(cand["topical_fidelity"] - inc["topical_fidelity"], 4)
        d_p95 = round(cand["latency_p95_ms"] - inc["latency_p95_ms"], 2)
        strict_ok = (cand.get("strict_zero_noise_rate") or 0.0) >= 0.90
        both_repos_non_regressing = all(
            (
                r["systems"][cand_key]["assertion_coverage"]
                >= r["systems"]["incumbent_v3"]["assertion_coverage"] - 0.01
            )
            for r in per_repo.values()
        )
        passes_gain = (d_cov >= 0.02) or (d_grp >= 0.03)
        passes_fidelity = d_fid >= -0.02
        passes_latency = d_p95 <= 25.0
        graduated = (
            passes_gain
            and passes_fidelity
            and passes_latency
            and strict_ok
            and both_repos_non_regressing
        )
        verdicts[cand_key] = {
            "verdict": "GRADUATE" if graduated else "KEEP_IN_SHADOW",
            "delta_assertion_coverage": d_cov,
            "delta_relevant_group_recall": d_grp,
            "delta_topical_fidelity": d_fid,
            "delta_latency_p95_ms": d_p95,
            "strict_zero_noise_rate": cand.get("strict_zero_noise_rate"),
            "both_repos_non_regressing": both_repos_non_regressing,
            "gates": {
                "gain_threshold": passes_gain,
                "fidelity_guard": passes_fidelity,
                "latency_guard": passes_latency,
                "strict_guard": strict_ok,
            },
        }
    return verdicts


def run_honest_benchmark(
    *,
    suite_path: Path = DEFAULT_SUITE,
    binary: Path | None = None,
    max_packet_bytes: int = DEFAULT_PACKET_BUDGET,
) -> dict[str, Any]:
    os.environ["ANISGUARD_OBSERVER_MODE"] = "1"
    os.environ["ANISGUARD_CONNECTED_SCOPE_READ_ONLY"] = "1"
    gem_bin = binary or (ROOT / "gem-core")
    suite = json.loads(suite_path.read_text(encoding="utf-8"))
    all_tasks = suite.get("tasks") or []

    by_repo_tasks: dict[str, list[dict[str, Any]]] = {}
    for t in all_tasks:
        by_repo_tasks.setdefault(str(t["repo"]), []).append(t)

    per_repo_results: dict[str, Any] = {}
    pooled_rows: dict[str, list[dict[str, Any]]] = {}
    pooled_lats: dict[str, list[float]] = {}

    for repo_name, repo_tasks in by_repo_tasks.items():
        repo_path = DEFAULT_REPOS.get(repo_name)
        idx_path = DEFAULT_INDEXES.get(repo_name)
        if (
            not repo_path
            or not repo_path.is_dir()
            or not idx_path
            or not idx_path.is_file()
        ):
            continue
        res = _run_repo_benchmark(
            repo_name, repo_path, idx_path, gem_bin, repo_tasks, max_packet_bytes
        )
        per_repo_results[repo_name] = {
            "repo": repo_name,
            "graph_nodes": res["graph_nodes"],
            "systems": res["systems"],
        }
        for sys_name, sys_rows in res["raw_rows"].items():
            pooled_rows.setdefault(sys_name, []).extend(sys_rows)
            pooled_lats.setdefault(sys_name, []).extend(res["raw_lats"][sys_name])

    pooled = {
        sys_name: _aggregate_metrics(sys_rows, pooled_lats[sys_name])
        for sys_name, sys_rows in pooled_rows.items()
    }
    verdicts = (
        _evaluate_graduation_gates(pooled, per_repo_results)
        if "incumbent_v3" in pooled
        else {}
    )
    proto_b_check = elastic_budget.evaluate_elastic_turn_budget(
        ROOT,
        session_id="honest-eval-proto-b",
        is_turn1=True,
        cache_epoch=0,
        prompt="Run a full multi-module architecture audit across adaptive_lod.py, turn_router.py, and hook_capture.py",
        gear="architecture_design",
        base_turn1_budget_bytes=10240,
        base_delta_budget_bytes=6144,
        window_tokens_override=1_000_000,
        utilization_ratio_override=0.02,
    )
    return {
        "schema_version": 1,
        "suite": suite.get("name"),
        "max_packet_bytes": max_packet_bytes,
        "read_only_observer": True,
        "per_repo": per_repo_results,
        "pooled": pooled,
        "graduation_verdicts": verdicts,
        "prototype_b_shadow_check": {
            "default_mode": proto_b_check.get("mode"),
            "regime": proto_b_check.get("regime"),
            "recommended_budget_bytes": proto_b_check.get("recommended_budget_bytes"),
            "applied_budget_bytes": proto_b_check.get("applied_budget_bytes"),
            "verdict": "KEEP_IN_SHADOW",
            "reason": "Requires live provider prompt-cache telemetry across real 20-turn sessions before promoting above shadow.",
        },
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--suite", type=Path, default=DEFAULT_SUITE)
    parser.add_argument("--binary", type=Path, default=ROOT / "gem-core")
    parser.add_argument("--max-packet-bytes", type=int, default=DEFAULT_PACKET_BUDGET)
    args = parser.parse_args(argv)
    report = run_honest_benchmark(
        suite_path=args.suite,
        binary=args.binary,
        max_packet_bytes=args.max_packet_bytes,
    )
    print(json.dumps(report, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
