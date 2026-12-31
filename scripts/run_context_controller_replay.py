#!/usr/bin/env python3
"""Isolated experimental replay; synthetic scores are never owner evidence.

Gold labels stay in this evaluator. Native retrieval and safe rendering execute
in a disposable, hash-checked source corpus, without production MCP adoption.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import statistics
import sys
import time
from collections import Counter
from copy import deepcopy
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_FIXTURE = ROOT / "evaluation/context_controller_fixtures_v1.json"
DEFAULT_OUTPUT = (
    ROOT / ".codex/recovery/20261019T-context-controller-implementation/replay"
)
sys.path.insert(0, str(ROOT))


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def load_fixture(path: Path = DEFAULT_FIXTURE) -> dict[str, Any]:
    fixture = json.loads(path.read_text())
    if fixture.get("schema_version") != 1:
        raise ValueError("unsupported fixture schema")
    train = set(fixture["families"]["train"])
    holdout = set(fixture["families"]["holdout"])
    if train & holdout:
        raise ValueError("family leakage between train and frozen holdout")
    ids: set[str] = set()
    for case in fixture["cases"]:
        if case["id"] in ids or case["family"] not in train | holdout:
            raise ValueError("invalid fixture case identity")
        ids.add(case["id"])
        expected = "train" if case["family"] in train else "holdout"
        if case["split"] != expected:
            raise ValueError("case split disagrees with frozen family split")
    if any(example["family"] not in train for example in fixture["training_examples"]):
        raise ValueError("holdout training example refused")
    return fixture


def materialize_fixture(fixture: dict[str, Any], target: Path) -> dict[str, str]:
    """Create only declared source files; refuse drift rather than overwrite it."""
    if target.is_symlink():
        raise ValueError("symlink fixture root")
    target.mkdir(parents=True, exist_ok=True)
    canonical = target.resolve()
    identities = {}
    for source in fixture["corpus"]:
        relative = Path(source["path"])
        if relative.is_absolute() or ".." in relative.parts:
            raise ValueError("unsafe fixture source path")
        path = target / relative
        current = target
        for component in relative.parts:
            current = current / component
            if current.is_symlink():
                raise ValueError("symlink fixture source")
        if not path.resolve().is_relative_to(canonical):
            raise ValueError("fixture source escaped corpus")
        raw = source["text"].encode("utf-8")
        if path.exists() and path.read_bytes() != raw:
            raise ValueError(f"fixture source drift: {relative}")
        if not path.exists():
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(raw)
        identities[str(relative)] = hashlib.sha256(raw).hexdigest()
    return identities


def controller_request(case: dict[str, Any], repo: Path) -> dict[str, Any]:
    """Allow only the request boundary, never the case/gold/training record."""
    request = deepcopy(case["request"])
    request["repo_scope"] = str(repo.resolve())
    for observation in request.get("observations", []):
        if observation.get("repo_scope") == "@fixture_repo":
            observation["repo_scope"] = str(repo.resolve())
    return request


def packet_bodies(packet: str) -> dict[str, str]:
    """Only numbered source lines count as delivered facts, never headers."""
    bodies: dict[str, list[str]] = {}
    current = ""
    for line in packet.splitlines():
        header = re.match(r"### Evidence:\s*`([^`]+)`", line)
        if header:
            current = header.group(1)
            bodies.setdefault(current, [])
        numbered = re.match(r"^\s*\d+\s*\|\s?(.*)$", line)
        if numbered and current:
            bodies[current].append(numbered.group(1))
    return {path: "\n".join(lines) for path, lines in bodies.items()}


def evaluate_packet(result: dict[str, Any], gold: dict[str, Any]) -> dict[str, Any]:
    packet = result.get("packet", "")
    if not isinstance(packet, str):
        raise ValueError("controller packet must be actual rendered text")
    bodies = packet_bodies(packet)
    mandatory = []
    for item in gold.get("mandatory", []):
        matching = [
            body
            for path, body in bodies.items()
            if path == item["path"] or path.endswith("/" + item["path"])
        ]
        mandatory.append(
            {**item, "delivered": any(item["snippet"] in body for body in matching)}
        )
    assessment = result.get("assessment", {}).get("requirements", {})
    unresolved = {}
    for requirement in gold.get("must_remain_unresolved", []):
        status = assessment.get(requirement, {}).get("status", "not_required")
        unresolved[requirement] = {
            "status": status,
            "preserved": status in {"unavailable", "partial", "pointer"},
        }
    all_bodies = "\n".join(bodies.values())
    forbidden = [text for text in gold.get("forbidden_body", []) if text in all_bodies]
    expected_requirements = set(gold.get("requirements", []))
    actual_requirements = {
        r["id"] if isinstance(r, dict) else r for r in result.get("requirements", [])
    }
    observed_features = result.get("features", {})
    extraction_errors = {
        key: {"expected": value, "observed": observed_features.get(key)}
        for key, value in gold.get("features", {}).items()
        if observed_features.get(key) != value
    }
    return {
        "mandatory": mandatory,
        "decisive_fact_success": bool(mandatory)
        and all(item["delivered"] for item in mandatory),
        "requirements_exact": expected_requirements == actual_requirements,
        "missing_requirements": sorted(expected_requirements - actual_requirements),
        "extra_requirements": sorted(actual_requirements - expected_requirements),
        "unresolved": unresolved,
        "unresolved_preserved": all(item["preserved"] for item in unresolved.values()),
        "forbidden_body": forbidden,
        "extraction_errors": extraction_errors,
        "extraction_exact": not extraction_errors,
        "controller_structural_assessment_is_semantic_gold": False,
    }


def latency_summary(values: list[float]) -> dict[str, Any]:
    if not values:
        return {"n": 0}
    ordered = sorted(values)

    def percentile(q: float) -> float:
        return ordered[min(len(ordered) - 1, int((len(ordered) - 1) * q))]

    return {
        "n": len(values),
        "first_request_ms": values[0],
        "warm_median_ms": statistics.median(values[1:]) if len(values) > 1 else None,
        "median_ms": statistics.median(values),
        "p90_ms": percentile(0.9),
        "p95_ms": percentile(0.95),
        "max_ms": max(values),
        "caveat": (
            "Shared-load observations from one process; small tails are descriptive, "
            "not stable speed claims."
        ),
    }


def _write_json(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2, sort_keys=True) + "\n")


def _run_failure_probes(
    fixture: dict[str, Any], repo: Path, native, run_controller
) -> list[dict[str, Any]]:
    failure_probes = []
    for probe in fixture.get("failure_probes", []):
        request = controller_request(probe, repo)
        try:
            result = run_controller(
                request,
                {"schema_version": 1, "mode": "isolated", "policy": "rules"},
                native,
            )
        except ValueError as error:
            expected = probe.get("expected_exception")
            failure_probes.append(
                {
                    "id": probe["id"],
                    "exception": str(error),
                    "expected_refusal": bool(expected and expected in str(error)),
                }
            )
        else:
            excluded_refs = {
                ref["path"]
                for observation in probe["request"].get("observations", [])
                if observation.get("is_exception")
                and probe.get("gold", {}).get("features", {}).get("exception_applies")
                is not True
                for ref in observation.get("evidence_refs", [])
                if isinstance(ref, dict)
            }
            excluded_ids = {
                candidate["id"]
                for candidate in result.get("candidates", [])
                if candidate.get("path") in excluded_refs
            }
            credited = {
                candidate_id
                for assessment in result.get("assessment", {})
                .get("requirements", {})
                .values()
                for candidate_id in assessment.get("body_support_ids", [])
            }
            failure_probes.append(
                {
                    "id": probe["id"],
                    "expected_refusal": False
                    if probe.get("expected_exception")
                    else None,
                    "features": result["features"],
                    "evaluation": evaluate_packet(result, probe.get("gold", {})),
                    "inapplicable_condition_credited_ids": sorted(
                        excluded_ids & credited
                    ),
                }
            )
    return failure_probes


def run_fixture_matrix(
    fixture_path: Path,
    binary: Path,
    output: Path,
    *,
    order_comparison: bool = False,
    repeats: int = 1,
) -> dict[str, Any]:
    from anisguard.controller.context_controller import run_controller
    from anisguard.controller.context_controller_native import NativeEvidence
    from anisguard.controller.context_controller_policy import fit_policy

    fixture = load_fixture(fixture_path)
    repo = output / "corpus"
    sources = materialize_fixture(fixture, repo)
    # Training examples are separate reviewed synthetic records, never requests.
    policy = fit_policy(deepcopy(fixture["training_examples"]), max_depth=3)
    _write_json(output / "synthetic-policy.json", policy)
    identities = {
        "fixture_sha256": sha256(fixture_path),
        "binary_sha256": sha256(binary),
        "corpus_sources": sources,
        "implementation_sha256": {
            name: sha256(ROOT / name)
            for name in (
                "anisguard/controller/context_controller.py",
                "anisguard/controller/context_controller_native.py",
                "anisguard/controller/context_controller_policy.py",
            )
        },
    }
    _write_json(output / "identities.json", identities)
    # Preserve the exact experimental implementation behind this result rather
    # than relying on a subsequently changing dirty worktree.
    for name in identities["implementation_sha256"]:
        destination = output / "implementation" / name
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_bytes((ROOT / name).read_bytes())
    arms = [
        ("A-rules", "rules", False, "interpret_first"),
        ("B-learned", "learned", False, "interpret_first"),
        ("C-learned-contrast", "learned", True, "interpret_first"),
    ]
    if order_comparison:
        arms.append(("D-learned-recall-first", "learned", True, "recall_first"))
    rows = []
    started = time.perf_counter()
    with NativeEvidence(binary, repo, timeout=10) as native:
        native_startup_ms = (time.perf_counter() - started) * 1000
        for repeat in range(repeats):
            for case in fixture["cases"]:
                for name, policy_kind, contrast, order in arms:
                    config = {
                        "schema_version": 1,
                        "mode": "isolated",
                        "policy": policy_kind,
                        "contrast": contrast,
                        "order": order,
                        "max_bytes": 8192,
                        "max_candidates": 12,
                        "max_revisions": 2,
                        "timeout_s": 10,
                    }
                    request = controller_request(case, repo)
                    result = run_controller(
                        request,
                        config,
                        native,
                        policy=policy if policy_kind == "learned" else None,
                    )
                    evaluation = evaluate_packet(result, case["gold"])
                    artifact = f"packets/{name}/{case['id']}.{repeat}.txt"
                    packet_file = output / artifact
                    packet_file.parent.mkdir(parents=True, exist_ok=True)
                    packet_file.write_text(result["packet"])
                    rows.append(
                        {
                            "case": case["id"],
                            "family": case["family"],
                            "split": case["split"],
                            "arm": name,
                            "repeat": repeat,
                            "evaluation": evaluation,
                            "features": result.get("features"),
                            "requirements": result.get("requirements"),
                            "assessment": result.get("assessment"),
                            "trace": result.get("trace"),
                            "total_ms": result.get("total_ms"),
                            "packet": artifact,
                            "packet_sha256": sha256(packet_file),
                            "policy_version": result.get("policy_version"),
                        }
                    )
        failure_probes = _run_failure_probes(fixture, repo, native, run_controller)
    summaries = {}
    for name, *_ in arms:
        for split in ("train", "holdout"):
            subset = [
                row for row in rows if row["arm"] == name and row["split"] == split
            ]
            summaries[name + "/" + split] = {
                "n": len(subset),
                **{
                    key: sum(bool(row["evaluation"][key]) for row in subset)
                    for key in (
                        "decisive_fact_success",
                        "requirements_exact",
                        "extraction_exact",
                        "unresolved_preserved",
                    )
                },
                "forbidden_body_cases": sum(
                    bool(row["evaluation"]["forbidden_body"]) for row in subset
                ),
                "extraction_error_fields": dict(
                    Counter(
                        key
                        for row in subset
                        for key in row["evaluation"]["extraction_errors"]
                    )
                ),
                "latency": latency_summary([row["total_ms"] for row in subset]),
            }
    report = {
        "schema_version": 1,
        "kind": "synthetic_experimental_controller_replay",
        "scope": "Isolated corpus only; production defaults unchanged.",
        "label_provenance": fixture["evaluation_status"],
        "identities": identities,
        "feature_provenance": {
            "training": "separate manually labelled reviewed synthetic feature records",
            "inference": (
                "actual extract_features(request), "
                "compared with independent fixture gold"
            ),
            "gold_used_as_controller_input": False,
        },
        "native_startup_ms": native_startup_ms,
        "summaries": summaries,
        "rows": rows,
        "failure_probes": failure_probes,
        "cold_first_end_to_end_ms": native_startup_ms + rows[0]["total_ms"],
        "identity_drift_during_run": {
            "binary": sha256(binary) != identities["binary_sha256"],
            "implementation": [
                name
                for name, before in identities["implementation_sha256"].items()
                if sha256(ROOT / name) != before
            ],
            "fixture": sha256(fixture_path) != identities["fixture_sha256"],
        },
        "limits": [
            "48 synthetic manually labelled cases in twelve domains; "
            "not natural conversations or owner-reviewed outcomes.",
            "Six heldout families were never fitted. Shared task templates "
            "limit independence and generalisation.",
            "Recall-first is one extra learned-plus-contrast toggle, "
            "not a full crossed ordering/policy experiment.",
            "One native process is shared across interleaved arms; only the "
            "first overall request is cold. Arm first-request values are "
            "descriptive observations.",
            "Decisive facts are scored only in actual emitted numbered source "
            "bodies; metadata labels cannot satisfy gold.",
            "No host answer, host action, fresh client adoption or independent "
            "owner acceptance was measured.",
        ],
    }
    _write_json(output / "fixture-replay.json", report)
    return report


RETAINED_SPECS = {
    "D02": {
        "queries": ["begin_session current_request boundedConversationContextJson"],
        "locators": ["gem-core.cpp:8647", "gem-core.cpp:8662"],
        "facts": [
            {"path": "gem-core.cpp", "snippet": 'toolName == "begin_session"'},
            {
                "path": "gem-core.cpp",
                "snippet": "boundRoot, conversationRuntimeRoot, currentRequest",
            },
        ],
    },
    "D03": {
        "queries": ["normalize_preference anisguard/platform/client_context.py"],
        "locators": ["anisguard/platform/client_context.py:33"],
        "module_path": "anisguard/platform/client_context.py",
        "facts": [],
    },
    "D06": {
        "queries": [
            "test_probe_requires_matching_bounded_identity "
            "test_standalone_launcher_refuses_foreign_tcp_listener"
        ],
        "locators": ["tests/test_launch_readiness.py:92"],
        "facts": [
            {
                "path": "tests/test_launch_readiness.py",
                "snippet": "def test_probe_requires_matching_bounded_identity",
            },
            {
                "path": "tests/test_launch_readiness.py",
                "snippet": (
                    "assert readiness.probe_backend(port, ROOT, timeout=0.1) "
                    "== expected"
                ),
            },
        ],
    },
    "D13": {
        "queries": [
            "_validate_source_unchanged source conversation drifted after preview"
        ],
        "locators": ["conversation_insights.py:701"],
        "facts": [
            {
                "path": "conversation_insights.py",
                "snippet": "def _validate_source_unchanged(",
            },
            {
                "path": "conversation_insights.py",
                "snippet": "source conversation drifted after preview",
            },
        ],
    },
    "D18": {"queries": [], "facts": [], "unanswerable": True},
    "D23": {
        "queries": [
            "saved template project state configuration acknowledged native consumer",
            "client_accepted acknowledgements live_settings.py",
        ],
        "locators": [
            "docs/ANISGUARD_LIVE_SETTINGS.md:62",
            "anisguard/core/live_settings.py:346",
        ],
        "facts": [
            {
                "path": "docs/ANISGUARD_LIVE_SETTINGS.md",
                "snippet": "configuration acknowledged by each native consumer",
            },
            {
                "path": "anisguard/core/live_settings.py",
                "snippet": '"client_accepted": False',
            },
        ],
    },
}


def _diagnostic_score(packet: str, spec: dict[str, Any]) -> dict[str, Any]:
    bodies = packet_bodies(packet)
    if spec.get("unanswerable"):
        return {
            "answerable": False,
            "success": None,
            "gap": (
                "Owner-window usefulness observation absent from frozen "
                "source-only snapshot; no substitution invented."
            ),
        }
    if "module_path" in spec:
        # This query asks which module; a delivered path is sufficient evidence.
        return {
            "answerable": True,
            "success": any(
                path.endswith("/" + spec["module_path"]) or path == spec["module_path"]
                for path in bodies
            ),
            "criterion": (
                "Delivered exact module path; function-body proof not requested."
            ),
        }
    facts = []
    for fact in spec["facts"]:
        delivered = any(
            (path == fact["path"] or path.endswith("/" + fact["path"]))
            and fact["snippet"] in body
            for path, body in bodies.items()
        )
        facts.append({**fact, "delivered": delivered})
    return {
        "answerable": True,
        "success": bool(facts) and all(f["delivered"] for f in facts),
        "facts": facts,
    }


def run_retained_diagnostics(binary: Path, output: Path) -> dict[str, Any]:
    from anisguard.controller.context_controller_native import NativeEvidence

    diagnosis = (
        ROOT / ".codex/recovery/20261019T-hybrid-context-review/SOURCE_DIAGNOSIS.json"
    )
    snapshot_manifest = (
        ROOT
        / ".codex/recovery/20261018T-controls-embeddings-run/embedding"
        / "SOURCE_SNAPSHOT_MANIFEST.json"
    )
    snapshot = ROOT / ".codex/recovery/20261018T-lfm-native-delivery/native/dev-fixture"
    source_data = json.loads(diagnosis.read_text())
    frozen = json.loads(snapshot_manifest.read_text())
    source_identities = {}
    for item in frozen["files"]:
        path = snapshot / item["source"]
        if not path.is_file() or sha256(path) != item["sha256"]:
            raise ValueError(f"retained snapshot missing or drifted: {item['source']}")
        source_identities[item["source"]] = item["sha256"]
    rows = []
    cases = {c["id"]: c for c in source_data["cases"]}
    with NativeEvidence(binary, snapshot, timeout=20) as native:
        for cid, spec in RETAINED_SPECS.items():
            case = cases[cid]
            base = native.retrieve(case["query"], tier="source", limit=12)
            known = []
            for query in spec["queries"]:
                known.extend(native.retrieve(query, tier="source", limit=12))

            def dedupe(cs: list[dict]) -> list[dict]:
                return list({c["id"]: c for c in cs}.values())

            known = dedupe(known)
            locator_candidates = []
            for locator in spec.get("locators", []):
                # Basenames may be ambiguous (root and scripts/live_settings.py).
                # Preserve native fail-closed identity by supplying the full scope.
                locator_candidates.extend(
                    native.retrieve(str(snapshot / locator), tier="source", limit=12)
                )
            relevant_paths = {fact["path"] for fact in spec["facts"]}
            if spec.get("module_path"):
                relevant_paths.add(spec["module_path"])
            decisive = dedupe(
                [c for c in locator_candidates if c.get("path") in relevant_paths]
                + [
                    c
                    for c in known
                    if any(
                        c.get("path") == fact["path"]
                        and fact["snippet"] in c.get("content", "")
                        for fact in spec["facts"]
                    )
                ]
            )
            stages = [
                ("base-native", base[:8], case["query"], 8192, 40),
                (
                    "diagnostic-requirement-substitution",
                    known[:8],
                    " ".join(spec["queries"]) or case["query"],
                    8192,
                    40,
                ),
                (
                    "diagnostic-candidate-substitution",
                    dedupe(decisive + base)[:12],
                    case["query"],
                    8192,
                    40,
                ),
                (
                    "diagnostic-preserved-packet-substitution",
                    decisive[:12],
                    " ".join(spec["queries"]) or case["query"],
                    49152,
                    120,
                ),
            ]
            stages_output = []
            for stage, candidates, query, budget, lines in stages:
                rendered = native.render(
                    query,
                    [c["id"] for c in candidates],
                    max_bytes=budget,
                    max_lines=lines,
                )
                packet = rendered["packet"]
                artifact = output / "retained" / f"{cid}.{stage}.txt"
                artifact.parent.mkdir(parents=True, exist_ok=True)
                artifact.write_text(packet)
                stages_output.append(
                    {
                        "stage": stage,
                        "diagnostic_substitution": stage != "base-native",
                        "candidate_ids": [c["id"] for c in candidates],
                        "candidate_paths": [c["path"] for c in candidates],
                        "packet": str(artifact.relative_to(output)),
                        "packet_sha256": sha256(artifact),
                        "packet_bytes": len(packet.encode()),
                        "score": _diagnostic_score(packet, spec),
                        "renderer": {
                            k: v for k, v in rendered.items() if k != "packet"
                        },
                    }
                )
            rows.append(
                {
                    "case": cid,
                    "query": case["query"],
                    "historical_classification": case["classification"],
                    "base_candidates": base,
                    "known_query_candidates": known,
                    "explicit_locator_candidates": locator_candidates,
                    "stages": stages_output,
                }
            )
    result = {
        "schema_version": 1,
        "kind": "retained_development_diagnostic_preflight",
        "rows": rows,
        "identities": {
            "snapshot_scope": str(snapshot),
            "diagnosis_sha256": sha256(diagnosis),
            "snapshot_manifest_sha256": sha256(snapshot_manifest),
            "sources": source_identities,
            "binary_sha256": sha256(binary),
        },
        "limits": [
            "Exposed retained D02,D03,D06,D13,D18,D23 development history; "
            "not independent holdout evidence.",
            "Substitutions are explicit evaluator interventions. They are never "
            "normal controller input or native policy learning.",
            "Requirement substitution changes query; candidate substitution "
            "changes selected IDs; preserved-packet substitution raises budget "
            "and lines. These are discriminating recovery probes, "
            "not isolated causal estimates.",
            "All emitted packets use actual native retrieval IDs and existing "
            "safe rendering. No host-answer or owner-acceptance claim.",
            "Missing decisive candidates remain diagnostic failures "
            "rather than generated correct evidence.",
        ],
    }
    _write_json(output / "retained-diagnostics.json", result)
    return result


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--binary",
        type=Path,
        default=ROOT
        / ".codex/recovery/20261019T-context-controller-implementation"
        / "gem-core-experimental",
    )
    parser.add_argument("--fixture", type=Path, default=DEFAULT_FIXTURE)
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    parser.add_argument(
        "--retained",
        action="store_true",
        help="also run retained development diagnostic substitutions",
    )
    parser.add_argument("--retained-only", action="store_true")
    parser.add_argument("--order-comparison", action="store_true")
    parser.add_argument("--repeats", type=int, default=1)
    args = parser.parse_args()
    if not args.output.resolve().is_relative_to(ROOT) or not 1 <= args.repeats <= 10:
        parser.error("output must remain repository local; repeats must be 1..10")
    summaries = {}
    if not args.retained_only:
        report = run_fixture_matrix(
            args.fixture,
            args.binary,
            args.output,
            order_comparison=args.order_comparison,
            repeats=args.repeats,
        )
        summaries["synthetic"] = report["summaries"]
    if args.retained or args.retained_only:
        report = run_retained_diagnostics(args.binary, args.output)
        summaries["retained"] = {
            row["case"]: {
                stage["stage"]: stage["score"]["success"] for stage in row["stages"]
            }
            for row in report["rows"]
        }
    print(json.dumps(summaries, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
