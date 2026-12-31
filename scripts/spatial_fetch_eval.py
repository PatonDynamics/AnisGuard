#!/usr/bin/env python3
"""Compare actual native source packets on one frozen index and relation plan.

The dense path is deterministic token projection, not a trained semantic encoder.
This evaluator measures acquired and rendered evidence, never hypothetical bytes
or provider answer quality. It does not fit models or update reviewed learning.
"""

from __future__ import annotations

import argparse
import copy
import hashlib
import json
import sys
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT))
LIBRARY_DB = REPO_ROOT / ".agents/library/repository.sqlite3"


def compute_tree_distance(path_a: str, path_b: str) -> int:
    left, right = Path(path_a).parts, Path(path_b).parts
    common = 0
    for a, b in zip(left, right):
        if a != b:
            break
        common += 1
    return len(left) + len(right) - 2 * common


def _relation_plan(repo: Path, focus: str) -> dict:
    from anisguard.controller import context_controller_library as scopes
    from anisguard.core import repository_library as library

    raw, _ = library._safe_read(repo, focus)
    return scopes.prepare_relation_scope(
        str(repo),
        [
            {
                "path": focus,
                "sha256": hashlib.sha256(raw).hexdigest(),
            }
        ],
        max_paths=12,
    )


def get_topological_neighbors(
    db_path: Path, target_file: str, *, repo_scope=None
) -> dict[str, float]:
    """Read exact current graph neighbors; no basename matching or writable DB."""
    repo = Path(repo_scope or REPO_ROOT).resolve(strict=True)
    expected = repo / ".agents/library/repository.sqlite3"
    if (
        Path(db_path).absolute() != expected
        or not expected.is_file()
        or expected.is_symlink()
    ):
        return {}
    prepared = _relation_plan(repo, target_file)
    result = {}
    for edge in prepared.get("relation_scope", {}).get("relations", []):
        left, right = edge["source_path"], edge["target_path"]
        if left == target_file:
            result[right] = 1.0
        elif right == target_file:
            result[left] = 1.0
    return result


def _benchmark_repository(query, budget_bytes, candidate_limit, repo_scope):
    if not isinstance(query, str) or not query.strip() or len(query) > 4000:
        raise ValueError("Provide a nonempty query of at most 4000 characters")
    if type(budget_bytes) is not int or not 512 <= budget_bytes <= 49152:
        raise ValueError("Source packet budget must be 512 to 49152 bytes")
    if type(candidate_limit) is not int or not 1 <= candidate_limit <= 24:
        raise ValueError("Candidate limit must be 1 to 24")
    supplied = Path(repo_scope or REPO_ROOT)
    if (
        not supplied.is_absolute()
        or supplied.resolve(strict=True) != supplied
        or any(p.is_symlink() for p in (supplied, *supplied.parents))
    ):
        raise ValueError("Use an exact canonical unlinked repository root")
    return supplied


def run_benchmark(
    query: str,
    focus_file: str,
    budget_bytes: int = 32768,
    *,
    repo_scope=None,
    binary=None,
    candidate_limit: int = 12,
) -> dict[str, Any]:
    """Measure lexical, relation, and relation+dense paths with real rendering."""
    from anisguard.controller.context_controller import (
        _assess,
        required_source_window_coverage,
    )
    from anisguard.controller.context_controller_native import (
        NativeEvidence,
        NativeEvidenceError,
        NativeSourceDriftError,
    )
    from anisguard.platform.runtime_resolver import resolve_runtime
    from context_controller_contract import scoped_path, validate_candidate

    repo = _benchmark_repository(query, budget_bytes, candidate_limit, repo_scope)
    prepared = _relation_plan(repo, focus_file)
    empty = {
        "schema_version": 1,
        "strategy": "bm25",
        "max_pool": 100,
        "anchors": [],
        "relations": [],
    }
    relation = (
        prepared.get("source_plan") if prepared.get("status") == "ready" else empty
    )
    if binary is None:
        runtime = resolve_runtime(REPO_ROOT)
        if not runtime["available"]:
            raise NativeEvidenceError(
                "Canonical native application runtime is unavailable"
            )
        binary = runtime["command"]
    results = {}
    with NativeEvidence(Path(binary), repo) as native:
        if "source_plan_v1" not in native.capabilities:
            raise NativeEvidenceError(
                "Native runtime lacks source_plan_v1; benchmark is unavailable"
            )
        revision = native.index_revision
        for name, plan in [
            ("lexical", empty),
            ("relation", relation),
            ("relation_dense", {**relation, "strategy": "dense_spatial"}),
        ]:
            candidates = [
                validate_candidate(c, repo)
                for c in native.retrieve(
                    query,
                    tier="source",
                    limit=candidate_limit,
                    source_plan=copy.deepcopy(plan),
                )
            ]
            metadata = copy.deepcopy(native.last_source_selection)
            protected = metadata["protected_ids"]
            by_id = {c["id"]: c for c in candidates}
            selected = list(dict.fromkeys(protected + [c["id"] for c in candidates]))[
                :candidate_limit
            ]
            focus = {}
            for identifier in selected:
                candidate = by_id[identifier]
                relative = (
                    scoped_path(repo, candidate["path"], exists=True)
                    .relative_to(repo)
                    .as_posix()
                )
                for anchor in plan["anchors"]:
                    if (
                        anchor["path"] == relative
                        and anchor["line_start"] <= candidate["line_end"]
                        and anchor["line_end"] >= candidate["line_start"]
                    ):
                        focus[identifier] = max(
                            candidate["line_start"], anchor["line_start"]
                        )
                        break
            rendered = native.render(
                query,
                selected,
                max_bytes=budget_bytes,
                max_lines=120,
                focus_lines=focus,
            )
            if rendered.get("source_drift"):
                raise NativeSourceDriftError("Source changed during frozen comparison")
            packet = rendered["packet"]
            actual = packet.encode("utf-8")
            if len(actual) > budget_bytes or native.index_revision != revision:
                raise NativeEvidenceError(
                    "Frozen comparison changed index or exceeded the byte limit"
                )
            emitted = [
                row
                for row in rendered.get("emitted", [])
                if row.get("representation") == "excerpt"
            ]
            assessed = _assess(
                packet,
                rendered,
                candidates,
                [],
                {"repo_scope": str(repo), "text": query},
            )
            windows = required_source_window_coverage(
                plan["anchors"], candidates, assessed["delivered_lines"], repo
            )
            results[name] = {
                "packet": packet,
                "packet_utf8_bytes": len(actual),
                "packet_sha256": hashlib.sha256(actual).hexdigest(),
                "candidate_count": len(candidates),
                "selected_ids": selected,
                "acquired_paths": list(
                    dict.fromkeys(
                        scoped_path(repo, c["path"], exists=True)
                        .relative_to(repo)
                        .as_posix()
                        for c in candidates
                    )
                ),
                "emitted_paths": list(
                    dict.fromkeys(
                        scoped_path(repo, by_id[row["id"]]["path"], exists=True)
                        .relative_to(repo)
                        .as_posix()
                        for row in emitted
                        if row["id"] in by_id
                    )
                ),
                "required_not_delivered_count": windows["partial_window_count"]
                + windows["missing_window_count"],
                "required_window_coverage": windows,
                "native_selection": metadata,
            }
    dense = results["relation_dense"]
    return {
        "schema_version": 2,
        "status": "measured",
        "repo_scope": str(repo),
        "query": query,
        "focus_file": focus_file,
        "budget_bytes": budget_bytes,
        "native_index_revision": revision,
        "relation_scope": {
            key: prepared.get("relation_scope", {}).get(key)
            for key in ("status", "reason", "freshness", "coverage")
        },
        "conditions": results,
        "learning_performed": False,
        "dense_representation": "deterministic_token_hash_projection_64d",
        "answer_quality": "unknown_without_independent_reviewed_labels",
        "lexical_candidate_count": results["lexical"]["candidate_count"],
        "baseline_top5": results["lexical"]["acquired_paths"][:5],
        "spatial_top5": dense["acquired_paths"][:5],
        "packed_envelope_count": len(dense["emitted_paths"]),
        "packed_envelope_bytes": dense["packet_utf8_bytes"],
        "packed_envelope_files": dense["emitted_paths"],
    }


def main():
    parser = argparse.ArgumentParser(
        description="Measure real native source retrieval and rendered bytes"
    )
    parser.add_argument("--repo", default=str(REPO_ROOT))
    parser.add_argument("--native")
    parser.add_argument(
        "--query",
        default="PowerShell HttpListener Start retry loop socket race condition",
    )
    parser.add_argument("--focus", default="server.ps1")
    parser.add_argument("--budget", type=int, default=32768)
    args = parser.parse_args()
    from anisguard.core.repository_library import LibraryError

    try:
        result = run_benchmark(
            args.query,
            args.focus,
            args.budget,
            repo_scope=args.repo,
            binary=args.native,
        )
    except (ValueError, OSError, RuntimeError, LibraryError) as error:
        print(json.dumps({"status": "unavailable", "error": str(error)}))
        return 1
    print(json.dumps(result, indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
