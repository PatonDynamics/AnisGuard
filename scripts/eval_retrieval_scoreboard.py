#!/usr/bin/env python3
"""Real-repo 50-query retrieval scoreboard harness for AnisGuard.

Runs strictly read-only (ANISGUARD_HELA_MODE=off or read_only) against a warm
`gem-core mcp` process per repository so every retrieval change is gated by
reproducible MRR, nDCG@5, Recall@5, Recall@10, Top-1 Hit Rate, and p50/p95 ms.
"""

from __future__ import annotations

import argparse
import json
import math
import os
import re
import subprocess
import time
from collections import defaultdict
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_SUITE = ROOT / "evaluation" / "real_repo_scoreboard_v3.json"
DEFAULT_REPOS = {
    "workspace-shield": ROOT,
    "peer-workstation": ROOT.parent / "peer-workstation",
}
DEFAULT_INDEXES = {
    "workspace-shield": ROOT / ".agents" / "anisguard-antigravity-index.bin",
    "peer-workstation": ROOT.parent
    / "peer-workstation"
    / ".agents"
    / "anisguard-antigravity-global-live-20261014.bin",
}

EVIDENCE_RE = re.compile(r"^### Evidence:\s+`([^`]+)`", re.MULTILINE)


class WarmGemCoreMCP:
    """Single warm read-only `gem-core mcp` stdio client for fast batch eval."""

    def __init__(
        self,
        binary: Path,
        repo_root: Path,
        index_path: Path,
        *,
        hela_mode: str = "off",
        extra_env: dict[str, str] | None = None,
    ) -> None:
        self.binary = binary
        self.repo_root = repo_root.resolve()
        self.index_path = index_path
        self.hela_mode = hela_mode
        self.extra_env = extra_env or {}
        self.proc: subprocess.Popen[str] | None = None
        self._req_id = 0

    def __enter__(self) -> "WarmGemCoreMCP":
        env = os.environ.copy()
        env["ANISGUARD_REPO_ROOT"] = str(self.repo_root)
        env["GEM_CORE_INDEX_PATH"] = str(self.index_path)
        env["ANISGUARD_HELA_STATE_PATH"] = str(
            self.repo_root / ".agents" / "anisguard-hela-state-v2.txt"
        )
        env["ANISGUARD_HELA_MODE"] = self.hela_mode
        env["ANISGUARD_RUNTIME_ROOT"] = str(self.binary.parent)
        env["PYTHONDONTWRITEBYTECODE"] = "1"
        env.update(self.extra_env)

        self.proc = subprocess.Popen(
            [str(self.binary), "mcp"],
            cwd=str(self.repo_root),
            env=env,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            bufsize=1,
        )
        self._rpc(
            "initialize",
            {
                "protocolVersion": "2024-11-05",
                "capabilities": {},
                "clientInfo": {"name": "scoreboard-eval", "version": "1.0"},
            },
        )
        self._notify("notifications/initialized", {})
        return self

    def __exit__(self, *_exc: Any) -> None:
        if self.proc is not None:
            try:
                if self.proc.stdin:
                    self.proc.stdin.close()
                self.proc.wait(timeout=3)
            except Exception:
                self.proc.kill()
            self.proc = None

    def _notify(self, method: str, params: dict[str, Any]) -> None:
        assert self.proc and self.proc.stdin
        msg = {"jsonrpc": "2.0", "method": method, "params": params}
        self.proc.stdin.write(json.dumps(msg) + "\n")
        self.proc.stdin.flush()

    def _rpc(self, method: str, params: dict[str, Any]) -> dict[str, Any]:
        assert self.proc and self.proc.stdin and self.proc.stdout
        self._req_id += 1
        rid = self._req_id
        msg = {"jsonrpc": "2.0", "id": rid, "method": method, "params": params}
        self.proc.stdin.write(json.dumps(msg) + "\n")
        self.proc.stdin.flush()
        while True:
            line = self.proc.stdout.readline()
            if not line:
                err = self.proc.stderr.read() if self.proc.stderr else ""
                raise RuntimeError(f"gem-core mcp EOF on {method}: {err[:600]}")
            line = line.strip()
            if not line:
                continue
            resp = json.loads(line)
            if resp.get("id") == rid:
                return resp

    def query_memory(
        self, query: str, *, tier: str = "all", retrieval_mode: str = "lexical"
    ) -> tuple[str, float]:
        t0 = time.perf_counter()
        resp = self._rpc(
            "tools/call",
            {
                "name": "query_memory",
                "arguments": {
                    "repo_scope": str(self.repo_root),
                    "query": query,
                    "tier": tier,
                    "retrieval_mode": retrieval_mode,
                    "response_mode": "compact",
                },
            },
        )
        elapsed_ms = (time.perf_counter() - t0) * 1000.0
        result = resp.get("result") or {}
        content = result.get("content") or []
        text = "\n".join(
            part.get("text", "") for part in content if isinstance(part, dict)
        )
        return text, elapsed_ms


def extract_ranked_files(payload: str, repo_root: Path) -> list[str]:
    text = payload
    stripped = payload.strip()
    if stripped.startswith("{"):
        try:
            obj = json.loads(stripped)
            if isinstance(obj, dict) and isinstance(obj.get("packet"), str):
                text = obj["packet"]
        except json.JSONDecodeError:
            pass
    root_prefix = repo_root.resolve().as_posix().rstrip("/") + "/"
    seen: set[str] = set()
    ordered: list[str] = []
    for m in EVIDENCE_RE.finditer(text):
        raw = m.group(1).strip().replace("\\", "/")
        if raw.startswith(root_prefix):
            rel = raw[len(root_prefix) :]
        else:
            try:
                rel = Path(raw).resolve().relative_to(repo_root.resolve()).as_posix()
            except Exception:
                rel = raw
        if rel not in seen:
            seen.add(rel)
            ordered.append(rel)
    return ordered


def score_query(
    ranked_files: list[str],
    gold_primary: list[str],
    gold_companion: list[str],
) -> dict[str, Any]:
    primary_set = set(gold_primary)
    all_gold = primary_set | set(gold_companion)

    # Graded relevance: primary=2, companion=1
    def rel_grade(path: str) -> int:
        if path in primary_set:
            return 2
        if path in all_gold:
            return 1
        return 0

    # MRR (first primary hit; fallback 0.5x weight for companion-only hit if no primary)
    mrr_primary = 0.0
    mrr_any = 0.0
    for idx, f in enumerate(ranked_files, start=1):
        if mrr_any == 0.0 and f in all_gold:
            mrr_any = 1.0 / idx
        if mrr_primary == 0.0 and f in primary_set:
            mrr_primary = 1.0 / idx
            break

    # nDCG@5 (graded primary=2, companion=1)
    dcg5 = 0.0
    for idx, f in enumerate(ranked_files[:5], start=1):
        g = rel_grade(f)
        if g > 0:
            dcg5 += (2**g - 1) / math.log2(idx + 1)
    ideal_grades = sorted(
        [2] * len(primary_set) + [1] * len(set(gold_companion) - primary_set),
        reverse=True,
    )[:5]
    idcg5 = sum((2**g - 1) / math.log2(i + 1) for i, g in enumerate(ideal_grades, 1))
    ndcg5 = (dcg5 / idcg5) if idcg5 > 0 else 0.0

    # Recall@5 and Recall@10 over primary gold files
    top5 = set(ranked_files[:5])
    top10 = set(ranked_files[:10])
    recall5 = len(primary_set & top5) / max(1, len(primary_set))
    recall10 = len(primary_set & top10) / max(1, len(primary_set))
    all_gold_cov10 = len(all_gold & top10) / max(1, len(all_gold))
    top1_hit = 1.0 if (ranked_files and ranked_files[0] in primary_set) else 0.0
    zero_hit = 1.0 if not (all_gold & top10) else 0.0

    return {
        "mrr": mrr_primary,
        "mrr_any": mrr_any,
        "ndcg5": ndcg5,
        "recall5": recall5,
        "recall10": recall10,
        "bundle_gold_cov10": all_gold_cov10,
        "top1": top1_hit,
        "zero_hit": zero_hit,
    }


def percentile(values: list[float], p: float) -> float:
    if not values:
        return 0.0
    s = sorted(values)
    k = (len(s) - 1) * (p / 100.0)
    lo = math.floor(k)
    hi = math.ceil(k)
    if lo == hi:
        return s[lo]
    return s[lo] + (s[hi] - s[lo]) * (k - lo)


def summarize(rows: list[dict[str, Any]]) -> dict[str, float]:
    n = max(1, len(rows))
    latencies = [r["latency_ms"] for r in rows]
    return {
        "count": len(rows),
        "mrr": sum(r["mrr"] for r in rows) / n,
        "ndcg5": sum(r["ndcg5"] for r in rows) / n,
        "recall5": sum(r["recall5"] for r in rows) / n,
        "recall10": sum(r["recall10"] for r in rows) / n,
        "bundle_cov10": sum(r["bundle_gold_cov10"] for r in rows) / n,
        "top1": sum(r["top1"] for r in rows) / n,
        "zero_hit": sum(r["zero_hit"] for r in rows) / n,
        "p50_ms": percentile(latencies, 50),
        "p95_ms": percentile(latencies, 95),
    }


def _parse_extra_env(pairs: list[str]) -> dict[str, str]:
    extra_env: dict[str, str] = {}
    for pair in pairs:
        if "=" in pair:
            k, v = pair.split("=", 1)
            extra_env[k] = v
    return extra_env


def _evaluate_repo_queries(
    repo_name: str,
    repo_queries: list[dict[str, Any]],
    args: argparse.Namespace,
    extra_env: dict[str, str],
) -> list[dict[str, Any]]:
    repo_root = DEFAULT_REPOS.get(repo_name)
    if repo_root is None or not repo_root.is_dir():
        print(f"[scoreboard] Skipping absent local sibling repo: {repo_name}")
        return []
    index_path = DEFAULT_INDEXES[repo_name]
    if not index_path.is_file():
        index_path = repo_root / ".agents" / "anisguard-index.bin"
    repo_results: list[dict[str, Any]] = []
    with WarmGemCoreMCP(
        args.binary,
        repo_root,
        index_path,
        hela_mode=args.hela_mode,
        extra_env=extra_env,
    ) as client:
        # 1 warm-up call so index load time isn't conflated with query latency
        client.query_memory(
            "project genesis", tier="all", retrieval_mode=args.retrieval_mode
        )
        for q in repo_queries:
            text, ms = client.query_memory(
                q["query"], tier="all", retrieval_mode=args.retrieval_mode
            )
            ranked = extract_ranked_files(text, repo_root)
            metrics = score_query(ranked, q["gold_primary"], q["gold_companion"])
            repo_results.append(
                {
                    "id": q["id"],
                    "repo": repo_name,
                    "category": q["category"],
                    "query": q["query"],
                    "gold_primary": q["gold_primary"],
                    "gold_companion": q["gold_companion"],
                    "ranked_top10": ranked[:10],
                    "latency_ms": round(ms, 2),
                    **metrics,
                }
            )
    return repo_results


def _print_scoreboard_report(
    args: argparse.Namespace,
    overall: dict[str, Any],
    per_repo: dict[str, dict[str, Any]],
    per_cat: dict[str, dict[str, Any]],
    results: list[dict[str, Any]],
) -> None:
    print(
        f"=== SCOREBOARD: {args.label} (binary={args.binary.name}, mode={args.retrieval_mode}, hela={args.hela_mode}) ==="
    )
    print(
        f"OVERALL ({overall['count']}q): "
        f"MRR={overall['mrr']:.4f} | nDCG@5={overall['ndcg5']:.4f} | "
        f"R@5={overall['recall5']:.4f} | R@10={overall['recall10']:.4f} | "
        f"BundleCov@10={overall['bundle_cov10']:.4f} | Top1={overall['top1']:.4f} | "
        f"ZeroHit={overall['zero_hit']:.4f} | p50={overall['p50_ms']:.1f}ms | p95={overall['p95_ms']:.1f}ms"
    )
    print("\nBy Repository:")
    for r, s in per_repo.items():
        print(
            f"  {r:18s} ({s['count']:2d}q): MRR={s['mrr']:.4f} nDCG@5={s['ndcg5']:.4f} "
            f"R@5={s['recall5']:.4f} R@10={s['recall10']:.4f} Top1={s['top1']:.4f} "
            f"Zero={s['zero_hit']:.4f} p50={s['p50_ms']:.1f}ms p95={s['p95_ms']:.1f}ms"
        )
    print("\nBy Category:")
    for c, s in per_cat.items():
        print(
            f"  {c:26s} ({s['count']:2d}q): MRR={s['mrr']:.4f} nDCG@5={s['ndcg5']:.4f} "
            f"R@5={s['recall5']:.4f} R@10={s['recall10']:.4f} Bundle={s['bundle_cov10']:.4f} "
            f"Top1={s['top1']:.4f} Zero={s['zero_hit']:.4f}"
        )
    if args.show_misses:
        print("\nLowest-scoring queries (MRR < 0.5):")
        for x in sorted(results, key=lambda r: (r["mrr"], r["ndcg5"])):
            if x["mrr"] < 0.5:
                print(
                    f"  {x['id']} [{x['category']}] MRR={x['mrr']:.2f} R@10={x['recall10']:.2f} "
                    f"gold={x['gold_primary']} got={x['ranked_top10'][:5]}"
                )


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Run AnisGuard 50-query real-repo scoreboard"
    )
    parser.add_argument("--binary", type=Path, default=ROOT / "gem-core")
    parser.add_argument("--suite", type=Path, default=DEFAULT_SUITE)
    parser.add_argument("--label", type=str, default="baseline")
    parser.add_argument(
        "--retrieval-mode",
        choices=("lexical", "adaptive"),
        default="adaptive",
    )
    parser.add_argument(
        "--hela-mode",
        choices=("off", "read_only"),
        default="read_only",
    )
    parser.add_argument(
        "--env",
        action="append",
        default=[],
        help="Extra KEY=VALUE env var for ablation toggles",
    )
    parser.add_argument("--out", type=Path, default=None)
    parser.add_argument("--show-misses", action="store_true")
    args = parser.parse_args()

    extra_env = _parse_extra_env(args.env)

    suite = json.loads(args.suite.read_text(encoding="utf-8"))
    queries = suite["queries"]
    by_repo: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for q in queries:
        by_repo[q["repo"]].append(q)

    results: list[dict[str, Any]] = []
    for repo_name, repo_queries in by_repo.items():
        results.extend(_evaluate_repo_queries(repo_name, repo_queries, args, extra_env))

    overall = summarize(results)
    per_repo = {
        r: summarize([x for x in results if x["repo"] == r]) for r in sorted(by_repo)
    }
    cats = sorted({x["category"] for x in results})
    per_cat = {c: summarize([x for x in results if x["category"] == c]) for c in cats}
    _print_scoreboard_report(args, overall, per_repo, per_cat, results)

    report = {
        "label": args.label,
        "binary": str(args.binary),
        "retrieval_mode": args.retrieval_mode,
        "hela_mode": args.hela_mode,
        "extra_env": extra_env,
        "overall": overall,
        "per_repo": per_repo,
        "per_category": per_cat,
        "results": results,
    }
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
