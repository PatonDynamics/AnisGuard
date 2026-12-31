#!/usr/bin/env python3
"""Official ICLR 2025 LongMemEval_S Benchmark Runner (Zero-Mock Live gem-core + Cold Iceberg).

Evaluates real compiled C++17 `gem-core` and real `cold_archive.py` Zstd iceberg
compaction against the official `xiaowu0162/longmemeval-cleaned` (`longmemeval_s_cleaned.json`)
500-question dataset across all 6 official memory categories + abstention:
  - single-session-user
  - single-session-assistant
  - single-session-preference
  - multi-session
  - temporal-reasoning
  - knowledge-update
  - plus `_abs` abstention items

Maps each question's multi-session chat history into isolated `.agents/memory/`:
  - Recent sessions -> `episodic_memory.md` (with `Observed-at` timestamps)
  - Older sessions -> `archival_memory.md` compacted into real Zstd `cold_archive.jsonl.zst`
  - Evaluates BOTH native `gem-core` episodic+archival retrieval AND selective
    Zstd iceberg decompression (`cold_archive.search_cold_archive`)
  - Grades strictly against official `answer_session_ids` ground truth.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import tempfile
import time
from collections import defaultdict
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import cold_archive  # noqa: E402
from scripts._bench_common import (  # noqa: E402
    DEFAULT_GEM_CORE,
    PersistentGemCoreMCP,
    aggregate_metrics,
    build_isolated_index,
    compute_ir_metrics,
    download_file_cached,
    get_bench_cache_dir,
    paired_bootstrap_ci,
    percentile,
    wilcoxon_signed_rank_p,
)

LONGMEMEVAL_S_URL = (
    "https://huggingface.co/datasets/xiaowu0162/longmemeval-cleaned/"
    "resolve/main/longmemeval_s_cleaned.json"
)
_SESS_ID_RE = re.compile(r"\[SESS:([A-Za-z0-9_.-]+)\]")
_DATE_RE = re.compile(r"(\d{4})/(\d{2})/(\d{2})")


def load_longmemeval_s(cache_dir: Path) -> list[dict[str, Any]]:
    dest = cache_dir / "longmemeval" / "longmemeval_s_cleaned.json"
    download_file_cached(LONGMEMEVAL_S_URL, dest, timeout=300)
    data = json.loads(dest.read_text(encoding="utf-8"))
    if not isinstance(data, list):
        raise RuntimeError("Unexpected LongMemEval_S JSON payload")
    return data


def _normalize_iso_date(raw_date: str) -> str:
    m = _DATE_RE.search(raw_date or "")
    if m:
        return f"{m.group(1)}-{m.group(2)}-{m.group(3)}T00:00:00Z"
    return "2026-01-01T00:00:00Z"


def _format_session_record(
    sess_id: str,
    sess_date: str,
    turns: list[dict[str, Any]],
) -> str:
    iso = _normalize_iso_date(sess_date)
    lines = [
        f"### Session [SESS:{sess_id}] ({sess_date})",
        f"- Observed-at: {iso}",
    ]
    for turn in turns:
        role = str(turn.get("role", "user")).strip().upper()
        content = " ".join(str(turn.get("content", "")).split())[:900]
        if content:
            lines.append(f"- {role}: {content}")
    return "\n".join(lines) + "\n"


def _materialize_longmem_workspace(
    workspace: Path,
    item: dict[str, Any],
    *,
    iceberg_ratio: float = 0.5,
) -> tuple[int, int]:
    """Write session history across active episodic memory + real Zstd cold iceberg."""
    mem_dir = workspace / ".agents" / "memory"
    mem_dir.mkdir(parents=True, exist_ok=True)
    sessions = item.get("haystack_sessions", [])
    sess_ids = item.get("haystack_session_ids", [])
    sess_dates = item.get("haystack_dates", [])

    records: list[str] = []
    for idx, turns in enumerate(sessions):
        sid = str(sess_ids[idx]) if idx < len(sess_ids) else f"sess_{idx}"
        sdate = str(sess_dates[idx]) if idx < len(sess_dates) else ""
        records.append(_format_session_record(sid, sdate, turns))

    split_at = int(len(records) * iceberg_ratio)
    cold_recs = records[:split_at]
    hot_recs = records[split_at:]

    (mem_dir / "episodic_memory.md").write_text(
        "# Episodic Memory\n\n" + "\n".join(hot_recs),
        encoding="utf-8",
    )
    archival_path = mem_dir / "archival_memory.md"
    archival_path.write_text(
        "# Archival Memory\n\n" + "\n".join(cold_recs),
        encoding="utf-8",
    )
    if cold_recs:
        cold_archive.pack_archival_to_cold_store(
            workspace,
            keep_recent_hot=0,
        )
    return len(hot_recs), len(cold_recs)


def _extract_ranked_sessions(
    native_packet: str,
    cold_hits: list[dict[str, Any]],
    *,
    rrf_k: int = 30,
    native_weight: float = 1.0,
    cold_weight: float = 1.0,
) -> list[str]:
    """Fuse native episodic hits and Zstd iceberg hits in confidence-weighted RRF space."""
    native_ids: list[str] = []
    seen_nat: set[str] = set()
    for match in _SESS_ID_RE.finditer(native_packet or ""):
        sid = match.group(1)
        if sid not in seen_nat:
            seen_nat.add(sid)
            native_ids.append(sid)

    cold_ids: list[str] = []
    seen_cold: set[str] = set()
    for hit in cold_hits:
        text = (
            str(hit.get("heading", ""))
            + " "
            + str(hit.get("body", hit.get("text", "")))
        )
        m = _SESS_ID_RE.search(text)
        if m and m.group(1) not in seen_cold:
            seen_cold.add(m.group(1))
            cold_ids.append(m.group(1))

    scores: dict[str, float] = {}
    for rank, sid in enumerate(native_ids, start=1):
        scores[sid] = scores.get(sid, 0.0) + native_weight / (rrf_k + rank)
    for rank, sid in enumerate(cold_ids, start=1):
        scores[sid] = scores.get(sid, 0.0) + cold_weight / (rrf_k + rank)
    return [sid for sid, _ in sorted(scores.items(), key=lambda kv: (-kv[1], kv[0]))]


def _select_stratified_items(
    items: list[dict[str, Any]],
    limit: int | None,
) -> list[dict[str, Any]]:
    if limit is None or limit >= len(items):
        return items
    by_type: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for it in items:
        by_type[str(it.get("question_type", "unknown"))].append(it)
    selected: list[dict[str, Any]] = []
    types = sorted(by_type.keys())
    idx = 0
    while len(selected) < limit:
        added = False
        for t in types:
            bucket = by_type[t]
            if idx < len(bucket) and len(selected) < limit:
                selected.append(bucket[idx])
                added = True
        if not added:
            break
        idx += 1
    return selected


def _run_cold_iceberg_search(
    ws: Path, qtext: str, env: dict[str, str]
) -> tuple[list[dict[str, Any]], float, bool, float]:
    prev_sem = os.environ.get("ANISGUARD_SEMANTIC_EMBED")
    os.environ["ANISGUARD_SEMANTIC_EMBED"] = env.get("ANISGUARD_SEMANTIC_EMBED", "off")
    try:
        t_cold = time.perf_counter()
        cold_res = cold_archive.search_cold_archive(ws, qtext, limit=8)
        cold_ms = (time.perf_counter() - t_cold) * 1000.0
    finally:
        if prev_sem is None:
            os.environ.pop("ANISGUARD_SEMANTIC_EMBED", None)
        else:
            os.environ["ANISGUARD_SEMANTIC_EMBED"] = prev_sem
    if not isinstance(cold_res, dict):
        return [], cold_ms, True, 0.0
    hits = list(cold_res.get("matches", []))
    low_conf = bool(cold_res.get("low_confidence", not hits))
    max_cov = float(cold_res.get("max_idf_qcov", 0.0) or 0.0)
    return hits, cold_ms, low_conf, max_cov


def _eval_one_question(
    item: dict[str, Any],
    *,
    binary: Path,
    systems: list[tuple[str, str, dict[str, str]]],
) -> dict[str, dict[str, Any]]:
    qtext = str(item.get("question", "")).strip()
    gold = {str(s) for s in item.get("answer_session_ids", []) if str(s)}
    is_abstention = str(item.get("question_id", "")).endswith("_abs") or not gold
    qtype = str(item.get("question_type", "unknown"))

    out: dict[str, dict[str, Any]] = {}
    with tempfile.TemporaryDirectory(prefix="ag-lme-") as tmp:
        ws_full = Path(tmp) / "repo_full"
        ws_full.mkdir(parents=True)
        _materialize_longmem_workspace(ws_full, item, iceberg_ratio=0.0)
        index_full = Path(tmp) / "index_full.bin"
        build_isolated_index(ws_full, index_full, binary=binary)

        ws_ice = Path(tmp) / "repo_ice"
        ws_ice.mkdir(parents=True)
        _materialize_longmem_workspace(ws_ice, item, iceberg_ratio=0.5)
        index_ice = Path(tmp) / "index_ice.bin"
        build_isolated_index(ws_ice, index_ice, binary=binary)

        for sys_name, mode, env in systems:
            use_iceberg = sys_name != "baseline_bm25"
            ws = ws_ice if use_iceberg else ws_full
            idx_path = index_ice if use_iceberg else index_full
            cold_hits, cold_ms, cold_low_conf, cold_cov = (
                _run_cold_iceberg_search(ws, qtext, env)
                if use_iceberg
                else ([], 0.0, True, 0.0)
            )
            with PersistentGemCoreMCP(
                ws,
                binary=binary,
                index_path=idx_path,
                extra_env=env,
                read_only=True,
            ) as cli:
                pkt, native_ms = cli.query_memory(
                    qtext,
                    tier="episodic",
                    retrieval_mode=mode,
                    max_bytes=16384,
                )
            native_low = ("LOW_CONFIDENCE" in pkt) or (
                not _SESS_ID_RE.search(pkt or "")
            )
            native_w = 0.35 if native_low else 1.0
            cold_w = (
                (0.35 if cold_low_conf else max(0.55, min(1.0, 0.45 + 0.55 * cold_cov)))
                if use_iceberg
                else 0.0
            )
            ranked = _extract_ranked_sessions(
                pkt, cold_hits, native_weight=native_w, cold_weight=cold_w
            )
            abstained = (
                (native_low and cold_low_conf)
                if use_iceberg
                else (native_low or not ranked)
            )
            out[sys_name] = {
                "question_type": qtype,
                "is_abstention": is_abstention,
                "abstained": abstained,
                "abstained_correctly": 1.0 if (is_abstention and abstained) else 0.0,
                "false_abstention": 1.0 if ((not is_abstention) and abstained) else 0.0,
                "metrics": compute_ir_metrics(ranked, gold),
                "total_ms": round(native_ms + cold_ms, 2),
                "cold_ms": round(cold_ms, 2),
            }
    return out


def run_longmemeval_benchmark(
    *,
    binary: Path = DEFAULT_GEM_CORE,
    limit: int | None = 60,
    compare_semantic: bool = False,
    output_path: Path | None = None,
) -> dict[str, Any]:
    cache_dir = get_bench_cache_dir()
    all_items = load_longmemeval_s(cache_dir)
    selected = _select_stratified_items(all_items, limit)

    systems: list[tuple[str, str, dict[str, str]]] = [
        (
            "baseline_bm25",
            "lexical",
            {
                "ANISGUARD_V3_SOFT_RANK": "0",
                "ANISGUARD_HELA_MODE": "off",
                "ANISGUARD_SEMANTIC_EMBED": "off",
            },
        ),
        (
            "anisguard_v3_iceberg",
            "adaptive",
            {
                "ANISGUARD_V3_SOFT_RANK": "1",
                "ANISGUARD_HELA_MODE": "off",
                "ANISGUARD_SEMANTIC_EMBED": "off",
            },
        ),
    ]
    if compare_semantic:
        systems.append(
            (
                "anisguard_v3_iceberg_pillar1",
                "adaptive",
                {
                    "ANISGUARD_V3_SOFT_RANK": "1",
                    "ANISGUARD_HELA_MODE": "off",
                    "ANISGUARD_SEMANTIC_EMBED": "on",
                },
            )
        )

    per_sys: dict[str, list[dict[str, Any]]] = {name: [] for name, _, _ in systems}
    for item in selected:
        res = _eval_one_question(item, binary=binary, systems=systems)
        for name, row in res.items():
            per_sys[name].append(row)

    summary_sys: dict[str, Any] = {}
    for name, rows in per_sys.items():
        summary_sys[name] = _summarize_system_rows(rows)

    comparisons: dict[str, Any] = {}
    if "anisguard_v3_iceberg" in per_sys and "baseline_bm25" in per_sys:
        comparisons["v3_vs_bm25_recall5"] = _paired_metric(
            per_sys["baseline_bm25"], per_sys["anisguard_v3_iceberg"], "recall5"
        )
        comparisons["v3_vs_bm25_mrr"] = _paired_metric(
            per_sys["baseline_bm25"], per_sys["anisguard_v3_iceberg"], "mrr"
        )
    if compare_semantic and "anisguard_v3_iceberg_pillar1" in per_sys:
        comparisons["pillar1_vs_v3_recall5"] = _paired_metric(
            per_sys["anisguard_v3_iceberg"],
            per_sys["anisguard_v3_iceberg_pillar1"],
            "recall5",
        )
        comparisons["pillar1_vs_v3_mrr"] = _paired_metric(
            per_sys["anisguard_v3_iceberg"],
            per_sys["anisguard_v3_iceberg_pillar1"],
            "mrr",
        )

    report = {
        "schema_version": 1,
        "benchmark": "LongMemEval_S (xiaowu0162/longmemeval-cleaned)",
        "timestamp_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "dataset_total_questions": len(all_items),
        "questions_evaluated": len(selected),
        "iceberg_split_ratio": 0.5,
        "systems": summary_sys,
        "comparisons": comparisons,
    }
    if output_path is not None:
        output_path.parent.mkdir(parents=True, exist_ok=True)
        output_path.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    return report


def _summarize_system_rows(rows: list[dict[str, Any]]) -> dict[str, Any]:
    answerable = [r for r in rows if not r["is_abstention"]]
    abstentions = [r for r in rows if r["is_abstention"]]
    by_cat: dict[str, list[dict[str, float]]] = defaultdict(list)
    for r in answerable:
        by_cat[r["question_type"]].append(r["metrics"])
    abs_tpr = (
        sum(r["abstained_correctly"] for r in abstentions) / len(abstentions)
        if abstentions
        else 1.0
    )
    false_abs_rate = (
        sum(r.get("false_abstention", 0.0) for r in answerable) / len(answerable)
        if answerable
        else 0.0
    )
    return {
        "answerable_count": len(answerable),
        "abstention_count": len(abstentions),
        "abstention_accuracy": round(abs_tpr, 4),
        "false_abstention_rate": round(false_abs_rate, 4),
        "abstention_balanced_accuracy": round(
            0.5 * (abs_tpr + (1.0 - false_abs_rate)), 4
        ),
        "overall": aggregate_metrics([r["metrics"] for r in answerable]),
        "by_category": {
            cat: aggregate_metrics(ms) for cat, ms in sorted(by_cat.items())
        },
        "latency_p50_ms": percentile([r["total_ms"] for r in rows], 50),
        "latency_p95_ms": percentile([r["total_ms"] for r in rows], 95),
        "cold_iceberg_p50_ms": percentile([r["cold_ms"] for r in rows], 50),
    }


def _paired_metric(
    base_rows: list[dict[str, Any]],
    cand_rows: list[dict[str, Any]],
    key: str,
) -> dict[str, float]:
    b = [r["metrics"][key] for r in base_rows if not r["is_abstention"]]
    c = [r["metrics"][key] for r in cand_rows if not r["is_abstention"]]
    ci = paired_bootstrap_ci(b, c)
    ci["p_wilcoxon"] = wilcoxon_signed_rank_p(b, c)
    return ci


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Official LongMemEval_S benchmark.")
    parser.add_argument("--binary", type=Path, default=DEFAULT_GEM_CORE)
    parser.add_argument(
        "--limit",
        type=int,
        default=60,
        help="Number of stratified questions (0 = full 500).",
    )
    parser.add_argument("--compare-semantic", action="store_true")
    parser.add_argument("--output", type=Path, default=None)
    args = parser.parse_args(argv)
    lim = None if args.limit <= 0 else args.limit
    report = run_longmemeval_benchmark(
        binary=args.binary,
        limit=lim,
        compare_semantic=args.compare_semantic,
        output_path=args.output,
    )
    print(json.dumps(report, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
