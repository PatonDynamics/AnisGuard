#!/usr/bin/env python3
"""Official CoIR-Retrieval/CoSQA Semantic Code Search Benchmark (Zero-Mock Live gem-core).

Evaluates real compiled C++17 `gem-core` against the official MTEB/CoIR CoSQA split
(developer natural-language web queries paired with Python functions):
  - Fetches & caches CoIR-Retrieval/cosqa (test qrels, test queries, corpus) outside git
  - Materializes the Python corpus into an isolated temp workspace under ~/.cache/
  - Runs persistent warm read-only `gem-core` MCP in 2+ modes (BM25 baseline vs AnisGuard V3)
  - Reports MRR@10, Recall@1/@5/@10, nDCG@5/@10, zero-lexical-overlap slice, latency p50/p95,
    plus paired bootstrap 95% CIs and Wilcoxon signed-rank p-values.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import time
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts._bench_common import (  # noqa: E402
    DEFAULT_GEM_CORE,
    PersistentGemCoreMCP,
    aggregate_metrics,
    build_isolated_index,
    compute_ir_metrics,
    download_file_cached,
    extract_ranked_rel_paths,
    get_bench_cache_dir,
    paired_bootstrap_ci,
    percentile,
    wilcoxon_signed_rank_p,
)

COSQA_TEST_URL = (
    "https://raw.githubusercontent.com/Jun-jie-Huang/CoCLR/"
    "main/data/search/cosqa-retrieval-test-500.json"
)
COSQA_CORPUS_URL = (
    "https://raw.githubusercontent.com/Jun-jie-Huang/CoCLR/"
    "main/data/search/code_idx_map.txt"
)
_WORD_RE = re.compile(r"[a-zA-Z0-9]{3,}")


def _load_cosqa_split(
    cache_dir: Path,
    *,
    corpus_limit: int | None = None,
) -> tuple[list[dict[str, Any]], dict[str, str], dict[str, set[str]]]:
    """Load official ACL 2021 CoSQA 500-query test set & 6,267-function corpus."""
    cosqa_dir = cache_dir / "cosqa"
    q_path = download_file_cached(
        COSQA_TEST_URL, cosqa_dir / "cosqa-retrieval-test-500.json", timeout=60
    )
    c_path = download_file_cached(
        COSQA_CORPUS_URL, cosqa_dir / "code_idx_map.txt", timeout=60
    )
    raw_queries = json.loads(q_path.read_text(encoding="utf-8"))
    raw_corpus_map = json.loads(c_path.read_text(encoding="utf-8"))

    full_corpus: dict[str, str] = {
        f"c{int(idx):05d}": str(code) for code, idx in raw_corpus_map.items()
    }
    queries: list[dict[str, Any]] = []
    qrels: dict[str, set[str]] = {}
    for i, row in enumerate(raw_queries):
        qid = str(row.get("idx") or f"q{i}")
        qtext = str(row.get("doc", "")).strip()
        ridx = row.get("retrieval_idx")
        if ridx is None and row.get("code") in raw_corpus_map:
            ridx = raw_corpus_map[row["code"]]
        if not qtext or ridx is None:
            continue
        cid = f"c{int(ridx):05d}"
        if cid in full_corpus:
            queries.append({"qid": qid, "text": qtext})
            qrels.setdefault(qid, set()).add(cid)

    if corpus_limit is None or corpus_limit >= len(full_corpus):
        return queries, full_corpus, qrels

    gold_cids = {cid for cids in qrels.values() for cid in cids}
    corpus = {cid: full_corpus[cid] for cid in sorted(gold_cids)}
    for cid in sorted(full_corpus.keys()):
        if len(corpus) >= corpus_limit:
            break
        corpus.setdefault(cid, full_corpus[cid])
    return queries, corpus, qrels


def _materialize_cosqa_workspace(
    workspace: Path,
    corpus: dict[str, str],
) -> Path:
    """Write CoSQA corpus snippets into deterministic sharded .py files."""
    manifest = workspace / ".cosqa_manifest.json"
    want = {"count": len(corpus), "first": sorted(corpus.keys())[:5]}
    if manifest.is_file():
        try:
            if json.loads(manifest.read_text(encoding="utf-8")) == want:
                return workspace
        except ValueError:
            pass

    src_root = workspace / "corpus"
    src_root.mkdir(parents=True, exist_ok=True)
    for cid, code in corpus.items():
        bucket = cid[-2:] if len(cid) >= 2 else "00"
        target = src_root / bucket / f"{cid}.py"
        target.parent.mkdir(parents=True, exist_ok=True)
        if not target.is_file():
            target.write_text(code + "\n", encoding="utf-8")
    manifest.write_text(json.dumps(want), encoding="utf-8")
    return workspace


def _extract_doc_id(rel_path: str) -> str:
    return Path(rel_path).stem


def _is_low_lexical_overlap(query: str, code: str) -> bool:
    q_toks = {t.lower() for t in _WORD_RE.findall(query)}
    c_toks = {t.lower() for t in _WORD_RE.findall(code)}
    if not q_toks:
        return False
    return len(q_toks & c_toks) <= 1


def _evaluate_system(
    workspace: Path,
    index_path: Path,
    binary: Path,
    queries: list[dict[str, Any]],
    corpus: dict[str, str],
    qrels: dict[str, set[str]],
    *,
    extra_env: dict[str, str],
    retrieval_mode: str = "adaptive",
) -> dict[str, Any]:
    per_query: list[dict[str, float]] = []
    low_overlap: list[dict[str, float]] = []
    latencies: list[float] = []

    with PersistentGemCoreMCP(
        workspace,
        binary=binary,
        index_path=index_path,
        extra_env=extra_env,
        read_only=True,
    ) as client:
        for item in queries:
            qid = item["qid"]
            qtext = item["text"]
            gold_cids = qrels[qid]
            packet, elapsed = client.query_memory(
                qtext,
                tier="source",
                retrieval_mode=retrieval_mode,
                max_bytes=16384,
            )
            ranked = [
                _extract_doc_id(p) for p in extract_ranked_rel_paths(packet, workspace)
            ]
            metrics = compute_ir_metrics(ranked, gold_cids)
            per_query.append(metrics)
            latencies.append(elapsed)
            gold_code = "\n".join(corpus.get(cid, "") for cid in gold_cids)
            if _is_low_lexical_overlap(qtext, gold_code):
                low_overlap.append(metrics)

    return {
        "queries": len(per_query),
        "overall": aggregate_metrics(per_query),
        "low_lexical_overlap_count": len(low_overlap),
        "low_lexical_overlap": aggregate_metrics(low_overlap),
        "latency_p50_ms": percentile(latencies, 50),
        "latency_p95_ms": percentile(latencies, 95),
        "per_query_mrr10": [r["mrr10"] for r in per_query],
        "per_query_ndcg10": [r["ndcg10"] for r in per_query],
        "per_query_recall5": [r["recall5"] for r in per_query],
    }


def _strip_raw_series(system_res: dict[str, Any]) -> dict[str, Any]:
    return {k: v for k, v in system_res.items() if not k.startswith("per_query_")}


def _build_cosqa_systems(
    *, compare_semantic: bool, ablate_flyhash: bool
) -> list[tuple[str, str, dict[str, str]]]:
    systems_cfg: list[tuple[str, str, dict[str, str]]] = [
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
            "anisguard_v3_no_semantic",
            "adaptive",
            {
                "ANISGUARD_V3_SOFT_RANK": "1",
                "ANISGUARD_HELA_MODE": "off",
                "ANISGUARD_SEMANTIC_EMBED": "off",
            },
        ),
    ]
    if ablate_flyhash:
        systems_cfg.extend(
            [
                (
                    "anisguard_v3_flyhash_scan",
                    "adaptive",
                    {
                        "ANISGUARD_V3_SOFT_RANK": "1",
                        "ANISGUARD_V3_FLYHASH": "1",
                        "ANISGUARD_V3_FLYHASH_SCAN": "1",
                        "ANISGUARD_HELA_MODE": "off",
                        "ANISGUARD_SEMANTIC_EMBED": "off",
                    },
                ),
                (
                    "anisguard_v3_no_flyhash",
                    "adaptive",
                    {
                        "ANISGUARD_V3_SOFT_RANK": "1",
                        "ANISGUARD_V3_FLYHASH": "0",
                        "ANISGUARD_V3_FLYHASH_SCAN": "0",
                        "ANISGUARD_HELA_MODE": "off",
                        "ANISGUARD_SEMANTIC_EMBED": "off",
                    },
                ),
            ]
        )
    if compare_semantic:
        systems_cfg.append(
            (
                "anisguard_v3_pillar1_semantic",
                "adaptive",
                {
                    "ANISGUARD_V3_SOFT_RANK": "1",
                    "ANISGUARD_HELA_MODE": "off",
                    "ANISGUARD_SEMANTIC_EMBED": "on",
                },
            )
        )
        if ablate_flyhash:
            systems_cfg.extend(
                [
                    (
                        "anisguard_v3_pillar1_flyhash_scan",
                        "adaptive",
                        {
                            "ANISGUARD_V3_SOFT_RANK": "1",
                            "ANISGUARD_V3_FLYHASH": "1",
                            "ANISGUARD_V3_FLYHASH_SCAN": "1",
                            "ANISGUARD_HELA_MODE": "off",
                            "ANISGUARD_SEMANTIC_EMBED": "on",
                        },
                    ),
                    (
                        "anisguard_v3_pillar1_no_flyhash",
                        "adaptive",
                        {
                            "ANISGUARD_V3_SOFT_RANK": "1",
                            "ANISGUARD_V3_FLYHASH": "0",
                            "ANISGUARD_V3_FLYHASH_SCAN": "0",
                            "ANISGUARD_HELA_MODE": "off",
                            "ANISGUARD_SEMANTIC_EMBED": "on",
                        },
                    ),
                ]
            )
    return systems_cfg


def run_cosqa_benchmark(
    *,
    binary: Path = DEFAULT_GEM_CORE,
    query_limit: int | None = None,
    corpus_limit: int | None = None,
    compare_semantic: bool = False,
    ablate_flyhash: bool = False,
    output_path: Path | None = None,
) -> dict[str, Any]:
    cache_dir = get_bench_cache_dir()
    queries, corpus, qrels = _load_cosqa_split(cache_dir, corpus_limit=corpus_limit)
    if query_limit is not None:
        queries = queries[:query_limit]

    ws_name = f"workspace_{len(corpus)}"
    workspace = _materialize_cosqa_workspace(cache_dir / "cosqa" / ws_name, corpus)
    index_path = cache_dir / "cosqa" / f"index_{len(corpus)}.bin"
    agbin_path = Path(str(index_path) + ".agbin")
    agsem_path = Path(str(index_path) + ".agsem")
    index_sec = 0.0
    need_rebuild = not index_path.is_file() or not agbin_path.is_file()
    if compare_semantic and not agsem_path.is_file():
        need_rebuild = True
    if need_rebuild:
        index_sec = build_isolated_index(workspace, index_path, binary=binary)

    systems_cfg = _build_cosqa_systems(
        compare_semantic=compare_semantic, ablate_flyhash=ablate_flyhash
    )

    raw_results: dict[str, dict[str, Any]] = {}
    for name, mode, env in systems_cfg:
        raw_results[name] = _evaluate_system(
            workspace,
            index_path,
            binary,
            queries,
            corpus,
            qrels,
            extra_env=env,
            retrieval_mode=mode,
        )

    comparisons: dict[str, Any] = {}
    if "anisguard_v3_no_semantic" in raw_results and "baseline_bm25" in raw_results:
        comparisons["v3_vs_bm25_mrr10"] = _paired_summary(
            raw_results["baseline_bm25"]["per_query_mrr10"],
            raw_results["anisguard_v3_no_semantic"]["per_query_mrr10"],
        )
    if compare_semantic and "anisguard_v3_pillar1_semantic" in raw_results:
        comparisons["pillar1_vs_v3_mrr10"] = _paired_summary(
            raw_results["anisguard_v3_no_semantic"]["per_query_mrr10"],
            raw_results["anisguard_v3_pillar1_semantic"]["per_query_mrr10"],
        )
        comparisons["pillar1_vs_v3_ndcg10"] = _paired_summary(
            raw_results["anisguard_v3_no_semantic"]["per_query_ndcg10"],
            raw_results["anisguard_v3_pillar1_semantic"]["per_query_ndcg10"],
        )
        comparisons["pillar1_vs_v3_recall5"] = _paired_summary(
            raw_results["anisguard_v3_no_semantic"]["per_query_recall5"],
            raw_results["anisguard_v3_pillar1_semantic"]["per_query_recall5"],
        )

    report = {
        "schema_version": 1,
        "benchmark": "CoIR-Retrieval/cosqa",
        "timestamp_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "corpus_size": len(corpus),
        "query_count": len(queries),
        "index_build_sec": index_sec,
        "systems": {k: _strip_raw_series(v) for k, v in raw_results.items()},
        "comparisons": comparisons,
    }
    if output_path is not None:
        output_path.parent.mkdir(parents=True, exist_ok=True)
        output_path.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    return report


def _paired_summary(base: list[float], cand: list[float]) -> dict[str, float]:
    res = paired_bootstrap_ci(base, cand)
    res["p_wilcoxon"] = wilcoxon_signed_rank_p(base, cand)
    return res


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Official CoSQA semantic code search.")
    parser.add_argument("--binary", type=Path, default=DEFAULT_GEM_CORE)
    parser.add_argument("--query-limit", type=int, default=None)
    parser.add_argument("--corpus-limit", type=int, default=None)
    parser.add_argument("--compare-semantic", action="store_true")
    parser.add_argument("--ablate-flyhash", action="store_true")
    parser.add_argument("--output", type=Path, default=None)
    args = parser.parse_args(argv)
    report = run_cosqa_benchmark(
        binary=args.binary,
        query_limit=args.query_limit,
        corpus_limit=args.corpus_limit,
        compare_semantic=args.compare_semantic,
        ablate_flyhash=args.ablate_flyhash,
        output_path=args.output,
    )
    print(json.dumps(report, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
