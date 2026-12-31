#!/usr/bin/env python3
"""Official princeton-nlp/SWE-bench_Lite File-Localization Benchmark (Live gem-core).

Evaluates real compiled C++17 `gem-core` against real GitHub issues from
`princeton-nlp/SWE-bench_Lite` (test split, 300 real issues across 12 OSS repos):
  - Fetches & caches SWE-bench_Lite metadata via HuggingFace Datasets Server API
  - Clones/caches target OSS repos strictly outside git (~/.cache/anisguard-benchmarks/repos/)
  - Checks out exact `base_commit` per issue and runs raw unmodified `problem_statement`
  - Grades retrieved file paths strictly against the real merged PR gold `patch` files
  - Compares AnisGuard V3 head-to-head against Pure BM25 and Repo-Map baselines
    with Recall@1/@3/@5/@10, Exact-Set@5/@10, MRR, latency p50/p95, and bootstrap CIs.
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
import tempfile
import time
from collections import defaultdict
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
    extract_ranked_rel_paths,
    fetch_hf_rows_cached,
    get_bench_cache_dir,
    paired_bootstrap_ci,
    percentile,
    wilcoxon_signed_rank_p,
)

_DIFF_B_RE = re.compile(r"^\+\+\+\s+b/(.+)$", re.MULTILINE)
_WORD_RE = re.compile(r"[A-Za-z_][A-Za-z0-9_]{2,}")
_DEF_CLASS_RE = re.compile(r"^(?:def|class)\s+([A-Za-z_][A-Za-z0-9_]*)", re.MULTILINE)


def extract_gold_patch_files(patch_text: str) -> set[str]:
    """Extract normalized repo-relative paths modified by a unified diff patch."""
    files: set[str] = set()
    for match in _DIFF_B_RE.finditer(patch_text or ""):
        rel = match.group(1).strip().replace("\\", "/")
        if rel and not rel.endswith("dev/null"):
            files.add(rel)
    return files


def load_swebench_lite(cache_dir: Path) -> list[dict[str, Any]]:
    dest = cache_dir / "swebench" / "swebench_lite_test.json"
    return fetch_hf_rows_cached(
        "princeton-nlp/SWE-bench_Lite",
        "default",
        "test",
        dest,
        page_size=100,
    )


def select_swebench_subset(
    rows: list[dict[str, Any]],
    *,
    mode: str = "stratified60",
    repos_filter: list[str] | None = None,
) -> list[dict[str, Any]]:
    filtered = rows
    if repos_filter:
        allow = {r.strip() for r in repos_filter if r.strip()}
        filtered = [r for r in rows if str(r.get("repo", "")) in allow]
    if mode == "full300":
        return filtered

    target = 60 if mode == "stratified60" else max(1, int(mode))
    by_repo: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for row in filtered:
        by_repo[str(row.get("repo", ""))].append(row)

    selected: list[dict[str, Any]] = []
    repo_names = sorted(by_repo.keys(), key=lambda r: (len(by_repo[r]), r))
    idx = 0
    while len(selected) < target:
        added = False
        for repo in repo_names:
            bucket = by_repo[repo]
            if idx < len(bucket) and len(selected) < target:
                selected.append(bucket[idx])
                added = True
        if not added:
            break
        idx += 1
    return selected


def _ensure_repo_mirror(repo_slug: str, mirrors_dir: Path) -> Path:
    safe_name = repo_slug.replace("/", "__") + ".git"
    mirror = mirrors_dir / safe_name
    if (mirror / "HEAD").is_file():
        return mirror
    mirrors_dir.mkdir(parents=True, exist_ok=True)
    url = f"https://github.com/{repo_slug}.git"
    subprocess.run(
        ["git", "clone", "--bare", "--filter=blob:none", url, str(mirror)],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        check=True,
        timeout=600,
    )
    return mirror


def _export_commit_tree(mirror: Path, commit_sha: str, dest: Path) -> None:
    """Export an exact base_commit tree via `git archive` (clean, no .git noise)."""
    dest.mkdir(parents=True, exist_ok=True)
    archive = subprocess.Popen(
        ["git", "-C", str(mirror), "archive", commit_sha],
        stdout=subprocess.PIPE,
    )
    extract = subprocess.Popen(
        ["tar", "-xf", "-", "-C", str(dest)],
        stdin=archive.stdout,
    )
    if archive.stdout is not None:
        archive.stdout.close()
    extract.wait(timeout=180)
    archive.wait(timeout=180)
    if archive.returncode != 0 or extract.returncode != 0:
        raise RuntimeError(f"git archive failed for {mirror.name}@{commit_sha}")


def _rank_repomap_baseline(repo_dir: Path, query: str, limit: int = 15) -> list[str]:
    """Simple Aider-style Repo-Map baseline: path + top-level def/class overlap."""
    q_toks = {t.lower() for t in _WORD_RE.findall(query or "") if len(t) >= 3}
    if not q_toks:
        return []
    scored: list[tuple[float, str]] = []
    for path in repo_dir.rglob("*.py"):
        rel = path.relative_to(repo_dir).as_posix()
        if rel.startswith(("tests/", "test/", "doc/", "docs/")):
            continue
        p_toks = {t.lower() for t in _WORD_RE.findall(rel)}
        try:
            head = path.read_text(encoding="utf-8", errors="ignore")[:8192]
        except OSError:
            continue
        syms = {m.group(1).lower() for m in _DEF_CLASS_RE.finditer(head)}
        score = 2.0 * len(q_toks & p_toks) + 1.0 * len(q_toks & syms)
        if score > 0.0:
            scored.append((score, rel))
    scored.sort(key=lambda kv: (-kv[0], kv[1]))
    return [rel for _, rel in scored[:limit]]


def compact_issue_query(problem_statement: str, limit: int = 1950) -> str:
    """Compact a raw GitHub issue into gem-core's 2000-char MCP query envelope."""
    flat = " ".join((problem_statement or "").split())
    if len(flat) <= limit:
        return flat
    head_lim = min(1100, limit // 2 + 100)
    head = flat[:head_lim].rsplit(" ", 1)[0]
    tail = flat[head_lim:]
    seen = {t.lower() for t in _WORD_RE.findall(head)}
    extras: list[str] = []
    for tok in re.findall(r"[A-Za-z0-9_./-]{3,}", tail):
        has_code_shape = (
            "_" in tok
            or "." in tok
            or "/" in tok
            or any(ch.isupper() for ch in tok[1:])
        )
        low = tok.lower().strip(".,:;()[]{}\"'`")
        if has_code_shape and low and low not in seen:
            seen.add(low)
            extras.append(tok.strip(".,:;()[]{}\"'`"))
    combined = (head + " " + " ".join(extras)).strip()
    return combined[:limit].rsplit(" ", 1)[0] if len(combined) > limit else combined


def _evaluate_issue_at_commit(
    issue: dict[str, Any],
    mirror: Path,
    *,
    binary: Path,
    systems: list[tuple[str, str, dict[str, str]]],
) -> dict[str, Any]:
    gold = extract_gold_patch_files(str(issue.get("patch", "")))
    problem = str(issue.get("problem_statement", "")).strip()
    native_query = compact_issue_query(problem, limit=1950)
    commit_sha = str(issue["base_commit"])

    with tempfile.TemporaryDirectory(prefix="ag-swe-") as tmp:
        tmp_path = Path(tmp)
        checkout = tmp_path / "src"
        _export_commit_tree(mirror, commit_sha, checkout)
        index_path = tmp_path / "index.bin"
        index_sec = build_isolated_index(checkout, index_path, binary=binary)

        t_rm = time.perf_counter()
        rm_ranked = _rank_repomap_baseline(checkout, problem)
        rm_ms = (time.perf_counter() - t_rm) * 1000.0
        per_sys: dict[str, dict[str, Any]] = {
            "baseline_repo_map": {
                "metrics": compute_ir_metrics(rm_ranked, gold),
                "latency_ms": round(rm_ms, 2),
            }
        }

        for name, mode, env in systems:
            with PersistentGemCoreMCP(
                checkout,
                binary=binary,
                index_path=index_path,
                extra_env=env,
                read_only=True,
            ) as cli:
                pkt, elapsed = cli.query_memory(
                    native_query,
                    tier="source",
                    retrieval_mode=mode,
                    max_bytes=24576,
                )
            ranked = extract_ranked_rel_paths(pkt, checkout)
            per_sys[name] = {
                "metrics": compute_ir_metrics(ranked, gold),
                "latency_ms": round(elapsed, 2),
            }

    return {
        "instance_id": str(issue.get("instance_id", "")),
        "repo": str(issue.get("repo", "")),
        "gold_count": len(gold),
        "index_build_sec": index_sec,
        "systems": per_sys,
    }


def _aggregate_swebench(
    issue_results: list[dict[str, Any]],
    sys_names: list[str],
) -> tuple[dict[str, Any], dict[str, Any]]:
    summary: dict[str, Any] = {}
    for name in sys_names:
        rows = [r["systems"][name]["metrics"] for r in issue_results]
        lats = [r["systems"][name]["latency_ms"] for r in issue_results]
        by_repo: dict[str, list[dict[str, float]]] = defaultdict(list)
        for r in issue_results:
            by_repo[r["repo"]].append(r["systems"][name]["metrics"])
        summary[name] = {
            "issues": len(rows),
            "overall": aggregate_metrics(rows),
            "by_repo": {
                repo: aggregate_metrics(ms) for repo, ms in sorted(by_repo.items())
            },
            "latency_p50_ms": percentile(lats, 50),
            "latency_p95_ms": percentile(lats, 95),
        }

    comparisons: dict[str, Any] = {}
    if "anisguard_v3_no_semantic" in summary and "baseline_bm25" in summary:
        comparisons["v3_vs_bm25_recall5"] = _paired_issue_metric(
            issue_results, "baseline_bm25", "anisguard_v3_no_semantic", "recall5"
        )
        comparisons["v3_vs_bm25_mrr"] = _paired_issue_metric(
            issue_results, "baseline_bm25", "anisguard_v3_no_semantic", "mrr"
        )
    if (
        "anisguard_v3_pillar1_semantic" in summary
        and "anisguard_v3_no_semantic" in summary
    ):
        comparisons["pillar1_vs_v3_recall5"] = _paired_issue_metric(
            issue_results,
            "anisguard_v3_no_semantic",
            "anisguard_v3_pillar1_semantic",
            "recall5",
        )
        comparisons["pillar1_vs_v3_mrr"] = _paired_issue_metric(
            issue_results,
            "anisguard_v3_no_semantic",
            "anisguard_v3_pillar1_semantic",
            "mrr",
        )
    return summary, comparisons


def _paired_issue_metric(
    issue_results: list[dict[str, Any]],
    base_sys: str,
    cand_sys: str,
    key: str,
) -> dict[str, float]:
    b = [r["systems"][base_sys]["metrics"][key] for r in issue_results]
    c = [r["systems"][cand_sys]["metrics"][key] for r in issue_results]
    ci = paired_bootstrap_ci(b, c)
    ci["p_wilcoxon"] = wilcoxon_signed_rank_p(b, c)
    return ci


def run_swebench_localization(
    *,
    binary: Path = DEFAULT_GEM_CORE,
    mode: str = "stratified60",
    repos_filter: list[str] | None = None,
    compare_semantic: bool = False,
    ablate_flyhash: bool = False,
    output_path: Path | None = None,
) -> dict[str, Any]:
    cache_dir = get_bench_cache_dir()
    all_rows = load_swebench_lite(cache_dir)
    selected = select_swebench_subset(all_rows, mode=mode, repos_filter=repos_filter)
    mirrors_dir = cache_dir / "repos"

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
        systems.extend(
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
        systems.append(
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

    # Group by repo so mirrors are cloned cleanly once per repository.
    by_repo: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for row in selected:
        by_repo[str(row["repo"])].append(row)

    issue_results: list[dict[str, Any]] = []
    for repo_slug, repo_issues in sorted(by_repo.items()):
        mirror = _ensure_repo_mirror(repo_slug, mirrors_dir)
        for issue in repo_issues:
            issue_results.append(
                _evaluate_issue_at_commit(issue, mirror, binary=binary, systems=systems)
            )

    sys_names = ["baseline_repo_map", *[s[0] for s in systems]]
    summary, comparisons = _aggregate_swebench(issue_results, sys_names)
    report = {
        "schema_version": 1,
        "benchmark": "princeton-nlp/SWE-bench_Lite (file-localization)",
        "timestamp_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "mode": mode,
        "issues_evaluated": len(issue_results),
        "repos_covered": sorted(by_repo.keys()),
        "median_index_build_sec": percentile(
            [r["index_build_sec"] for r in issue_results], 50
        ),
        "systems": summary,
        "comparisons": comparisons,
    }
    if output_path is not None:
        output_path.parent.mkdir(parents=True, exist_ok=True)
        output_path.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    return report


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Official SWE-bench_Lite file-localization benchmark."
    )
    parser.add_argument("--binary", type=Path, default=DEFAULT_GEM_CORE)
    parser.add_argument(
        "--mode",
        default="stratified60",
        help="stratified60, full300, or integer count",
    )
    parser.add_argument("--repos", nargs="*", default=None)
    parser.add_argument("--compare-semantic", action="store_true")
    parser.add_argument("--ablate-flyhash", action="store_true")
    parser.add_argument("--output", type=Path, default=None)
    args = parser.parse_args(argv)
    report = run_swebench_localization(
        binary=args.binary,
        mode=args.mode,
        repos_filter=args.repos,
        compare_semantic=args.compare_semantic,
        ablate_flyhash=args.ablate_flyhash,
        output_path=args.output,
    )
    print(json.dumps(report, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
