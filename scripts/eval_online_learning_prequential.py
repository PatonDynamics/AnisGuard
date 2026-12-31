#!/usr/bin/env python3
"""Chronological Prequential ("Test-Then-Train") Online Learning Benchmark.

Evaluates AnisGuard's live online learning stack (`unified_learning.py` PDGD +
`hela_graph.py` co-edit reinforcement + `gem-core` V3 continuous ranker) in
strict chronological order over real git commit histories inside an isolated
sandbox clone (ZERO mutations to live `.agents/` or `~/.anisguard/learning/`):

  1. Extract chronological non-merge commits touching 1..8 indexable source files.
  2. Mask filenames/paths from each commit subject to create an uncheatable query.
  3. At each step t = 1..N:
       - TEST FIRST: score current retrieval (MRR, nDCG@5, Recall@5, Hit@5)
         against the gold files modified by commit t, compared head-to-head
         against frozen default weights w0 (no learning).
       - TRAIN SECOND: emit realistic delayed post-commit feedback (observed
         hits/edits + HeLa co-edit pairs) using `origin="eval"`.
  4. Report 3 distinct temporal regimes with paired bootstrap 95% CIs & Wilcoxon p:
       - Window 1 (Cold-start, t=1..20): empirical shrinkage stability check
       - Window 2 (Adaptation, t=21..N-drift): learning curve every 10 steps
       - Window 3 (Regime shift + 30% noisy worktree): anti-collapse & exact
         `reverse_feedback()` suffix-replay rollback verification.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import random
import re
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import unified_learning  # noqa: E402
from anisguard.core import hela_graph  # noqa: E402
from scripts._bench_common import (  # noqa: E402
    DEFAULT_GEM_CORE,
    PersistentGemCoreMCP,
    aggregate_metrics,
    build_isolated_index,
    compute_ir_metrics,
    extract_ranked_rel_paths,
    paired_bootstrap_ci,
    wilcoxon_signed_rank_p,
)

_CODE_EXTS = frozenset(
    {
        ".py",
        ".cpp",
        ".hpp",
        ".h",
        ".c",
        ".ts",
        ".tsx",
        ".js",
        ".jsx",
        ".ps1",
        ".sh",
        ".go",
        ".rs",
        ".java",
    }
)
_PATH_TOKEN_RE = re.compile(
    r"\b[A-Za-z0-9_./-]+\.(?:py|cpp|hpp|h|ts|tsx|js|jsx|ps1|sh|md|json|yaml|yml|css|html)\b"
)


def mask_commit_query(subject: str, files: list[str]) -> str:
    """Strip explicit paths and file stems from commit subject to avoid leakage."""
    cleaned = _PATH_TOKEN_RE.sub(" ", subject or "")
    for rel in files:
        stem = Path(rel).stem
        if len(stem) >= 4:
            cleaned = re.sub(
                rf"\b{re.escape(stem)}\b", " ", cleaned, flags=re.IGNORECASE
            )
    cleaned = re.sub(r"\b[0-9a-f]{7,40}\b", " ", cleaned)
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    return cleaned


def extract_chronological_commits(
    source_repo: Path,
    *,
    max_commits: int = 180,
) -> list[dict[str, Any]]:
    """Extract chronological non-merge commits whose touched files exist at HEAD."""
    existing = _tracked_source_files(source_repo)
    raw = subprocess.check_output(
        [
            "git",
            "-C",
            str(source_repo),
            "log",
            "--no-merges",
            "--reverse",
            "--name-only",
            "--pretty=format:__COMMIT__%H\t%s",
            f"-n{max_commits * 3}",
        ],
        text=True,
        errors="replace",
        timeout=30,
    )
    commits = _parse_git_log_blocks(raw, existing)
    return commits[-max_commits:] if len(commits) > max_commits else commits


def _tracked_source_files(repo: Path) -> set[str]:
    out = subprocess.check_output(
        ["git", "-C", str(repo), "ls-files"],
        text=True,
        errors="replace",
        timeout=15,
    )
    return {
        ln.strip()
        for ln in out.splitlines()
        if ln.strip() and Path(ln.strip()).suffix.lower() in _CODE_EXTS
    }


def _parse_git_log_blocks(
    raw: str,
    existing_files: set[str],
) -> list[dict[str, Any]]:
    commits: list[dict[str, Any]] = []
    cur_sha = ""
    cur_subj = ""
    cur_files: list[str] = []

    def _flush() -> None:
        if not cur_sha or not cur_files:
            return
        uniq = sorted(set(cur_files))
        if not (1 <= len(uniq) <= 8):
            return
        query = mask_commit_query(cur_subj, uniq)
        if len(query.split()) < 3:
            return
        commits.append({"sha": cur_sha[:12], "query": query, "files": uniq})

    for line in raw.splitlines():
        if line.startswith("__COMMIT__"):
            _flush()
            parts = line[len("__COMMIT__") :].split("\t", 1)
            cur_sha = parts[0].strip()
            cur_subj = parts[1].strip() if len(parts) > 1 else ""
            cur_files = []
        else:
            rel = line.strip()
            if rel in existing_files and not rel.startswith("tests/"):
                cur_files.append(rel)
    _flush()
    return commits


def _resolve_pre_window_ref(
    source_repo: Path, commits: list[dict[str, Any]]
) -> tuple[str, bool]:
    """Return the commit immediately preceding the evaluation window (eliminates HEAD lookahead)."""
    if not commits:
        return "HEAD", False
    first_sha = str(commits[0].get("sha") or "").strip()
    if not first_sha:
        return "HEAD", False
    probe = subprocess.run(
        ["git", "-C", str(source_repo), "rev-parse", "--verify", f"{first_sha}^"],
        capture_output=True,
        text=True,
        check=False,
        timeout=15,
    )
    if probe.returncode == 0 and probe.stdout.strip():
        return probe.stdout.strip(), True
    return "HEAD", False


def _prepare_isolated_sandbox(
    source_repo: Path, sandbox_root: Path, *, git_ref: str = "HEAD"
) -> Path:
    """Create an isolated clean working copy of git_ref via `git archive` (zero .agents)."""
    repo_dir = sandbox_root / "repo"
    repo_dir.mkdir(parents=True, exist_ok=True)
    archive = subprocess.Popen(
        ["git", "-C", str(source_repo), "archive", git_ref],
        stdout=subprocess.PIPE,
    )
    extract = subprocess.Popen(
        ["tar", "-xf", "-", "-C", str(repo_dir)],
        stdin=archive.stdout,
    )
    if archive.stdout is not None:
        archive.stdout.close()
    extract.wait(timeout=120)
    archive.wait(timeout=120)
    if extract.returncode != 0 or archive.returncode != 0:
        raise RuntimeError(
            f"Failed to export clean sandbox for {source_repo}@{git_ref}"
        )
    (repo_dir / ".agents" / "working").mkdir(parents=True, exist_ok=True)
    return repo_dir


def _strip_learning_component(sandbox_repo: Path, mode: str) -> None:
    """For component ablation: isolate PDGD weights vs per-file path boosts."""
    if mode not in {"pdgd_weights_only", "path_boosts_only"}:
        return
    state = unified_learning.load_state(sandbox_repo)
    if mode == "pdgd_weights_only":
        state["path_boosts"] = {}
    elif mode == "path_boosts_only":
        state["pdgd_weights"] = list(unified_learning.DEFAULT_PDGD_WEIGHTS)
    state_file = sandbox_repo / ".agents" / "working" / "unified-learning-v1.json"
    state_file.write_text(json.dumps(state, indent=2) + "\n", encoding="utf-8")


def _apply_online_feedback(
    sandbox_repo: Path,
    *,
    query: str,
    ranked_paths: list[str],
    gold_files: list[str],
    noise_files: list[str],
    global_pdgd_path: Path,
) -> str | None:
    """Apply realistic post-commit PDGD + HeLa feedback in isolated sandbox."""
    prev_global = os.environ.get("ANISGUARD_GLOBAL_PDGD_PATH")
    prev_obs = os.environ.get("ANISGUARD_OBSERVER_MODE")
    prev_ro = os.environ.get("ANISGUARD_CONNECTED_SCOPE_READ_ONLY")
    os.environ["ANISGUARD_GLOBAL_PDGD_PATH"] = str(global_pdgd_path)
    os.environ.pop("ANISGUARD_OBSERVER_MODE", None)
    os.environ.pop("ANISGUARD_CONNECTED_SCOPE_READ_ONLY", None)
    try:
        observed_edits = list(dict.fromkeys([*gold_files, *noise_files]))
        q_sha = hashlib.sha256(query.encode("utf-8")).hexdigest()[:16]
        feature_map = _load_recent_feature_map(sandbox_repo)
        res = unified_learning.record_implicit_retrieval_feedback(
            sandbox_repo,
            retrieved_paths=ranked_paths[:12],
            used_paths=observed_edits,
            feature_map=feature_map,
            source="prequential_eval",
            origin="eval",
            query_sha256=q_sha,
            is_edit=True,
        )
        if len(observed_edits) >= 2:
            hela_graph.reinforce_coedit_files(
                sandbox_repo,
                observed_edits[:5],
            )
        ev_id = res.get("event_id") if isinstance(res, dict) else None
        return str(ev_id) if ev_id else None
    finally:
        _restore_env("ANISGUARD_GLOBAL_PDGD_PATH", prev_global)
        _restore_env("ANISGUARD_OBSERVER_MODE", prev_obs)
        _restore_env("ANISGUARD_CONNECTED_SCOPE_READ_ONLY", prev_ro)


def _load_recent_feature_map(sandbox_repo: Path) -> dict[str, list[float]]:
    feat_file = sandbox_repo / ".agents" / "working" / "last-rank-features-v1.json"
    if not feat_file.is_file():
        return {}
    try:
        raw = json.loads(feat_file.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    out: dict[str, list[float]] = {}
    rows = raw.get("items") or raw.get("candidates") or []
    for row in rows:
        rel = str(row.get("path", "")).strip()
        feats = row.get("features")
        if rel and isinstance(feats, list) and len(feats) == 8:
            out[rel] = [float(x) for x in feats]
    return out


def _restore_env(key: str, value: str | None) -> None:
    if value is None:
        os.environ.pop(key, None)
    else:
        os.environ[key] = value


def _verify_suffix_undo(sandbox_repo: Path, event_ids: list[str]) -> dict[str, Any]:
    """Verify exact deterministic suffix-replay reversal on a middle learning event."""
    if len(event_ids) < 3:
        return {"tested": False, "passed": True}
    target_id = event_ids[-2]
    before = unified_learning.load_state(sandbox_repo)
    before_count = len(before.get("events", []))
    rev = unified_learning.reverse_feedback(sandbox_repo, target_id)
    after = unified_learning.load_state(sandbox_repo)
    after_ids = [str(e.get("event_id", "")) for e in after.get("events", [])]
    passed = (
        rev.get("status") == "reversed"
        and target_id not in after_ids
        and event_ids[-1] in after_ids
        and len(after.get("events", [])) == before_count - 1
    )
    return {
        "tested": True,
        "target_event_id": target_id,
        "retained_latest_event_id": event_ids[-1],
        "passed": passed,
    }


def _window_stats(
    frozen_rows: list[dict[str, float]],
    learned_rows: list[dict[str, float]],
    start: int,
    end: int,
) -> dict[str, Any]:
    f_slice = frozen_rows[start:end]
    l_slice = learned_rows[start:end]
    if not f_slice:
        return {"count": 0}
    f_mrr = [r["mrr"] for r in f_slice]
    l_mrr = [r["mrr"] for r in l_slice]
    f_ndcg = [r["ndcg5"] for r in f_slice]
    l_ndcg = [r["ndcg5"] for r in l_slice]
    mrr_ci = paired_bootstrap_ci(f_mrr, l_mrr)
    mrr_ci["p_wilcoxon"] = wilcoxon_signed_rank_p(f_mrr, l_mrr)
    ndcg_ci = paired_bootstrap_ci(f_ndcg, l_ndcg)
    ndcg_ci["p_wilcoxon"] = wilcoxon_signed_rank_p(f_ndcg, l_ndcg)
    return {
        "count": len(f_slice),
        "frozen": aggregate_metrics(f_slice),
        "learned": aggregate_metrics(l_slice),
        "delta_mrr": mrr_ci,
        "delta_ndcg5": ndcg_ci,
    }


def _learning_curve_bins(
    frozen_rows: list[dict[str, float]],
    learned_rows: list[dict[str, float]],
    bin_size: int = 10,
) -> list[dict[str, Any]]:
    bins: list[dict[str, Any]] = []
    for start in range(0, len(frozen_rows), bin_size):
        end = min(len(frozen_rows), start + bin_size)
        f_sub = frozen_rows[start:end]
        l_sub = learned_rows[start:end]
        f_mrr = sum(r["mrr"] for r in f_sub) / len(f_sub)
        l_mrr = sum(r["mrr"] for r in l_sub) / len(l_sub)
        bins.append(
            {
                "step_range": f"{start + 1}-{end}",
                "frozen_mrr": round(f_mrr, 4),
                "learned_mrr": round(l_mrr, 4),
                "delta_mrr": round(l_mrr - f_mrr, 4),
            }
        )
    return bins


def _run_ablation_arm(
    sandbox_repo: Path,
    *,
    binary: Path,
    index_path: Path,
    commits: list[dict[str, Any]],
    all_code_files: list[str],
    drift_start: int,
    extra_env: dict[str, str],
    mode: str,
) -> list[dict[str, float]]:
    """Run one clean isolated component ablation arm (pdgd_weights_only or path_boosts_only)."""
    rng = random.Random(20261215)
    with tempfile.TemporaryDirectory(prefix=f"ag-preq-{mode}-") as arm_tmp:
        arm_root = Path(arm_tmp)
        arm_repo = arm_root / "repo"
        shutil.copytree(sandbox_repo, arm_repo)
        arm_index = arm_root / "arm_index.bin"
        shutil.copy2(index_path, arm_index)
        for ext in (".agbin", ".agsem"):
            sc = Path(str(index_path) + ext)
            if sc.is_file():
                shutil.copy2(sc, Path(str(arm_index) + ext))
        arm_global = arm_root / "global-pdgd.json"
        arm_env = {
            "ANISGUARD_HELA_MODE": "off",
            "ANISGUARD_GLOBAL_PDGD_PATH": str(arm_global),
            **extra_env,
        }
        rows: list[dict[str, float]] = []
        with PersistentGemCoreMCP(
            arm_repo,
            binary=binary,
            index_path=arm_index,
            extra_env=arm_env,
            read_only=False,
        ) as cli:
            for idx, item in enumerate(commits):
                pkt, _ = cli.query_memory(item["query"], tier="source", max_bytes=16384)
                ranked = extract_ranked_rel_paths(pkt, arm_repo)
                rows.append(compute_ir_metrics(ranked, set(item["files"])))
                noise = (
                    [rng.choice(all_code_files)]
                    if idx >= drift_start and rng.random() < 0.30 and all_code_files
                    else []
                )
                _apply_online_feedback(
                    arm_repo,
                    query=item["query"],
                    ranked_paths=ranked,
                    gold_files=item["files"],
                    noise_files=noise,
                    global_pdgd_path=arm_global,
                )
                _strip_learning_component(arm_repo, mode)
        return rows


def _filter_commits_at_snapshot(
    raw_commits: list[dict[str, Any]], sandbox_repo: Path
) -> list[dict[str, Any]]:
    commits: list[dict[str, Any]] = []
    for item in raw_commits:
        present = [f for f in item["files"] if (sandbox_repo / f).is_file()]
        if present:
            commits.append({**item, "files": present})
    return commits


def run_prequential_repo(
    source_repo: Path,
    *,
    binary: Path = DEFAULT_GEM_CORE,
    max_commits: int = 160,
    extra_env: dict[str, str] | None = None,
    ablate_components: bool = False,
) -> dict[str, Any]:
    raw_commits = extract_chronological_commits(source_repo, max_commits=max_commits)
    if len(raw_commits) < 15:
        return {"repo": source_repo.name, "skipped": True, "commits": len(raw_commits)}

    base_ref, lookahead_free = _resolve_pre_window_ref(source_repo, raw_commits)
    rng = random.Random(20261215)

    with tempfile.TemporaryDirectory(prefix="ag-preq-") as tmp:
        tmp_path = Path(tmp)
        sandbox_repo = _prepare_isolated_sandbox(
            source_repo, tmp_path, git_ref=base_ref
        )
        commits = _filter_commits_at_snapshot(raw_commits, sandbox_repo)
        if len(commits) < 15:
            return {"repo": source_repo.name, "skipped": True, "commits": len(commits)}
        all_code_files = sorted(
            p.relative_to(sandbox_repo).as_posix()
            for p in sandbox_repo.rglob("*")
            if p.is_file() and p.suffix.lower() in _CODE_EXTS
        )
        index_path = tmp_path / "sandbox_index.bin"
        global_pdgd = tmp_path / "global-pdgd-prior-v1.json"
        hela_path = sandbox_repo / ".agents" / "anisguard-hela-state-v2.txt"
        build_isolated_index(sandbox_repo, index_path, binary=binary)

        frozen_env = {
            "ANISGUARD_HELA_MODE": "off",
            "ANISGUARD_GLOBAL_PDGD_DISABLE": "1",
            **(extra_env or {}),
        }
        learned_env = {
            "ANISGUARD_HELA_MODE": "read_only",
            "ANISGUARD_HELA_STATE_PATH": str(hela_path),
            "ANISGUARD_GLOBAL_PDGD_PATH": str(global_pdgd),
            **(extra_env or {}),
        }

        frozen_rows: list[dict[str, float]] = []
        learned_rows: list[dict[str, float]] = []
        event_ids: list[str] = []
        n = len(commits)
        cold_end = min(20, max(5, n // 5))
        drift_start = max(cold_end + 10, int(n * 0.78))

        ablation_summary: dict[str, Any] = {}
        if ablate_components:
            for arm_mode in ("pdgd_weights_only", "path_boosts_only"):
                ablation_summary[arm_mode] = _run_ablation_arm(
                    sandbox_repo,
                    binary=binary,
                    index_path=index_path,
                    commits=commits,
                    all_code_files=all_code_files,
                    drift_start=drift_start,
                    extra_env=extra_env or {},
                    mode=arm_mode,
                )

        with (
            PersistentGemCoreMCP(
                sandbox_repo,
                binary=binary,
                index_path=index_path,
                extra_env=frozen_env,
                read_only=True,
            ) as frozen_cli,
            PersistentGemCoreMCP(
                sandbox_repo,
                binary=binary,
                index_path=index_path,
                extra_env=learned_env,
                read_only=False,
            ) as learned_cli,
        ):
            for idx, item in enumerate(commits):
                q = item["query"]
                gold = set(item["files"])
                f_pkt, _ = frozen_cli.query_memory(q, tier="source", max_bytes=16384)
                l_pkt, _ = learned_cli.query_memory(q, tier="source", max_bytes=16384)
                f_ranked = extract_ranked_rel_paths(f_pkt, sandbox_repo)
                l_ranked = extract_ranked_rel_paths(l_pkt, sandbox_repo)
                frozen_rows.append(compute_ir_metrics(f_ranked, gold))
                learned_rows.append(compute_ir_metrics(l_ranked, gold))

                noise: list[str] = []
                if idx >= drift_start and rng.random() < 0.30 and all_code_files:
                    noise = [rng.choice(all_code_files)]
                ev_id = _apply_online_feedback(
                    sandbox_repo,
                    query=q,
                    ranked_paths=l_ranked,
                    gold_files=item["files"],
                    noise_files=noise,
                    global_pdgd_path=global_pdgd,
                )
                if ev_id:
                    event_ids.append(ev_id)

        final_state = unified_learning.load_state(sandbox_repo)
        final_weights = list(final_state.get("pdgd_weights", []))
        undo_check = _verify_suffix_undo(sandbox_repo, event_ids)

    report_out: dict[str, Any] = {
        "repo": source_repo.name,
        "snapshot_commit": base_ref[:12],
        "lookahead_free": lookahead_free,
        "commits_evaluated": n,
        "pdgd_updates": int(final_state.get("pdgd_updates", 0)),
        "final_weights": [round(float(w), 4) for w in final_weights],
        "weight_saturation_guard_ok": all(
            0.02 < float(w) < 1.20 for w in final_weights
        ),
        "suffix_undo_check": undo_check,
        "overall": _window_stats(frozen_rows, learned_rows, 0, n),
        "window1_cold_start": _window_stats(frozen_rows, learned_rows, 0, cold_end),
        "window2_adaptation": _window_stats(
            frozen_rows, learned_rows, cold_end, drift_start
        ),
        "window3_drift_noisy": _window_stats(frozen_rows, learned_rows, drift_start, n),
        "learning_curve_10step": _learning_curve_bins(frozen_rows, learned_rows, 10),
    }
    if ablation_summary:
        report_out["component_ablation"] = {
            arm: _window_stats(frozen_rows, rows, 0, n)
            for arm, rows in ablation_summary.items()
        }
    return report_out


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Chronological prequential PDGD+HeLa online learning benchmark."
    )
    default_repos = [ROOT]
    sibling_peer = ROOT.parent / "peer-workstation"
    if (sibling_peer / ".git").exists():
        default_repos.append(sibling_peer)
    parser.add_argument(
        "--repos",
        nargs="+",
        type=Path,
        default=default_repos,
    )
    parser.add_argument("--binary", type=Path, default=DEFAULT_GEM_CORE)
    parser.add_argument("--max-commits", type=int, default=140)
    parser.add_argument("--semantic", choices=["off", "on"], default="off")
    parser.add_argument("--ablate-components", action="store_true")
    parser.add_argument("--output", type=Path, default=None)
    args = parser.parse_args(argv)

    extra = {"ANISGUARD_SEMANTIC_EMBED": args.semantic}
    results = [
        run_prequential_repo(
            repo,
            binary=args.binary,
            max_commits=args.max_commits,
            extra_env=extra,
            ablate_components=args.ablate_components,
        )
        for repo in args.repos
    ]
    report = {
        "schema_version": 1,
        "benchmark": "anisguard-prequential-online-learning-v1",
        "timestamp_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "semantic_mode": args.semantic,
        "repos": results,
    }
    if args.output is not None:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(report, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
