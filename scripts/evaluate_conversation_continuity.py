#!/usr/bin/env python3
"""Evaluate synthetic retrieval or an explicit offline paired client-answer record."""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
import tempfile
from datetime import datetime
from pathlib import Path
from typing import Any, Mapping

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import conversation_insights  # noqa: E402

DEFAULT_SUITE = ROOT / "evaluation" / "conversation_continuity_gold_v1.json"
ANSWER_METRICS = (
    "required_facts_used",
    "stale_intrusion_count",
    "justified_abstention",
    "task_success",
    "repeated_work_count",
)
RUN_ATTESTATIONS = (
    "fresh_conversation",
    "no_cross_condition_exposure",
    "no_prior_target_exposure",
    "only_declared_variable_changed",
)


class ContinuityEvaluationError(ValueError):
    """Raised when the frozen suite is invalid or a boundary is violated."""


def _load_suite(path: Path) -> dict[str, Any]:
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ContinuityEvaluationError(f"cannot read suite: {exc}") from exc
    if (
        payload.get("schema_version") != 1
        or payload.get("status") != "calibration_pilot"
    ):
        raise ContinuityEvaluationError("suite must remain schema 1 calibration_pilot")
    privacy = payload.get("privacy", {})
    if privacy != {
        "synthetic_content_only": True,
        "raw_real_conversation_persisted": False,
        "query_text_in_report": False,
        "reasoning_collected": False,
    }:
        raise ContinuityEvaluationError("suite privacy boundary is invalid")
    cases = payload.get("cases")
    if not isinstance(cases, list) or not cases:
        raise ContinuityEvaluationError("suite cases must be a non-empty list")
    return payload


def _query(case: Mapping[str, Any]) -> str:
    if isinstance(case.get("query"), str):
        return str(case["query"])
    template = case.get("query_template")
    if not isinstance(template, Mapping):
        raise ContinuityEvaluationError(f"{case.get('id')}: query is missing")
    repeat_count = template.get("repeat_count")
    if isinstance(repeat_count, bool) or not isinstance(repeat_count, int):
        raise ContinuityEvaluationError(f"{case.get('id')}: repeat_count is invalid")
    return (
        str(template.get("prefix", ""))
        + str(template.get("repeat", "")) * repeat_count
        + str(template.get("tail", ""))
    )


def _write_fixture(root: Path, case: Mapping[str, Any]) -> tuple[Path, Path, Path]:
    repo = root / "repo"
    repo.mkdir(parents=True)
    (repo / "capability_ledger.json").write_text(
        json.dumps({"relationship": case["repository_relationship"]}) + "\n",
        encoding="utf-8",
    )
    session = (
        root
        / "sessions"
        / "2026"
        / "09"
        / "03"
        / f"rollout-2026-09-03T00-00-00-{case['id']}.jsonl"
    )
    session.parent.mkdir(parents=True)
    records = [
        {
            "timestamp": "2026-09-01T00:00:00Z",
            "type": "session_meta",
            "payload": {"id": str(case["id"]), "cwd": str(repo)},
        }
    ]
    for _index, message in enumerate(case["messages"], start=1):
        payload = {
            "type": "message",
            "role": message["role"],
            "content": [{"text": message["text"]}],
        }
        if message["role"] == "assistant":
            payload["phase"] = "final_answer"
        records.append(
            {
                "timestamp": message["timestamp"],
                "type": "response_item",
                "payload": payload,
            }
        )
    session.write_text(
        "".join(json.dumps(record) + "\n" for record in records),
        encoding="utf-8",
    )
    return repo, session.parent.parents[2], session


def evaluate(suite_path: Path = DEFAULT_SUITE) -> dict[str, Any]:
    suite = _load_suite(suite_path)
    rows = []
    with tempfile.TemporaryDirectory(prefix="anisguard-continuity-gold-") as temporary:
        temporary_root = Path(temporary)
        for position, case in enumerate(suite["cases"]):
            case_root = temporary_root / f"case-{position}"
            repo, sessions_root, session = _write_fixture(case_root, case)
            before = hashlib.sha256(session.read_bytes()).hexdigest()
            packet = conversation_insights.sample_conversation_context(
                repo,
                _query(case),
                codex_sessions_root=sessions_root,
                antigravity_root=case_root / "no-antigravity",
            )
            after = hashlib.sha256(session.read_bytes()).hexdigest()
            top_k = int(case["top_k"])
            selected = "\n".join(
                section["content"] for section in packet["sections"][:top_k]
            )
            delivered = "\n".join(section["content"] for section in packet["sections"])
            required_found = str(case["required_marker"]) in selected
            forbidden_found = [
                marker
                for marker in case["forbidden_markers"]
                if str(marker) in selected
            ]
            reduced_expected = bool(case.get("request_must_be_reduced", False))
            reduced_ok = not reduced_expected or packet["query_reduced"] is True
            rows.append(
                {
                    "case_id": case["id"],
                    "category": case["category"],
                    "passed": required_found and not forbidden_found and reduced_ok,
                    "top_k": top_k,
                    "required_marker_found": required_found,
                    "forbidden_marker_count": len(forbidden_found),
                    "packet_required_marker_found": str(case["required_marker"])
                    in delivered,
                    "packet_forbidden_marker_count": sum(
                        str(marker) in delivered for marker in case["forbidden_markers"]
                    ),
                    "query_reduced": packet["query_reduced"],
                    "query_input_characters": packet["query_input_characters"],
                    "query_intent_characters": packet["query_intent_characters"],
                    "selected_section_count": packet["selected_section_count"],
                    "packet_bytes": packet["packet_bytes"],
                    "relationship_term_count": packet["selection_policy"][
                        "relationship_term_count"
                    ],
                    "source_preserved": before == after,
                }
            )
    passed = sum(row["passed"] and row["source_preserved"] for row in rows)
    return {
        "schema_version": 1,
        "suite_id": suite["suite_id"],
        "status": "passed" if passed == len(rows) else "failed",
        "case_count": len(rows),
        "passed_count": passed,
        "rows": rows,
        "privacy": suite["privacy"],
        "metric_scope": {
            "required_marker_found": "top_k_sections",
            "forbidden_marker_count": "top_k_sections",
            "packet_required_marker_found": "all_delivered_sections",
            "packet_forbidden_marker_count": "all_delivered_sections",
            "passed": "top_k_ranking_and_request_reduction_with_source_preservation",
        },
        "answer_use": {
            "status": "not_measured",
            "reason": "No client answer is collected by this retrieval evaluator.",
        },
        "current_client_behavior_accepted": False,
        "claim_boundary": suite["claim_boundary"]
        + (
            " Passing refers to the declared top-k ranking checks. Whole-packet "
            "historical marker presence is measured separately; it does not "
            "establish answer use or harmful stale-answer intrusion."
        ),
    }


def _read_record(path: Path, label: str) -> tuple[dict[str, Any], dict[str, Any]]:
    """Read only an explicitly supplied bounded record; never echo private text."""
    try:
        with path.open("rb") as stream:
            raw = stream.read(1024 * 1024 + 1)
        if len(raw) > 1024 * 1024:
            raise ContinuityEvaluationError(f"{label}: record exceeds byte limit")
        record = json.loads(raw)
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise ContinuityEvaluationError(f"{label}: cannot read JSON record") from exc
    if not isinstance(record, dict):
        raise ContinuityEvaluationError(f"{label}: record must be an object")
    return record, {"sha256": hashlib.sha256(raw).hexdigest(), "bytes": len(raw)}


def _artifact(reference: Any, base: Path, label: str) -> dict[str, Any]:
    if not isinstance(reference, dict) or not isinstance(reference.get("path"), str):
        raise ContinuityEvaluationError(f"{label}: artifact reference is invalid")
    expected = reference.get("sha256")
    if not isinstance(expected, str) or not re.fullmatch(r"[0-9a-f]{64}", expected):
        raise ContinuityEvaluationError(f"{label}: SHA-256 is invalid")
    try:
        with (base / reference["path"]).open("rb") as stream:
            raw = stream.read(8 * 1024 * 1024 + 1)
    except OSError as exc:
        raise ContinuityEvaluationError(f"{label}: cannot read artifact") from exc
    if len(raw) > 8 * 1024 * 1024:
        raise ContinuityEvaluationError(f"{label}: artifact exceeds byte limit")
    if hashlib.sha256(raw).hexdigest() != expected:
        raise ContinuityEvaluationError(f"{label}: artifact hash mismatch")
    return {"sha256": expected, "bytes": len(raw)}


def _timestamp(value: Any, label: str) -> datetime:
    try:
        result = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except (AttributeError, TypeError, ValueError) as exc:
        raise ContinuityEvaluationError(f"{label}: timestamp is invalid") from exc
    if result.tzinfo is None or result.utcoffset() is None:
        raise ContinuityEvaluationError(f"{label}: timestamp must have a timezone")
    return result


def _count(value: Any, label: str, *, nullable: bool = False) -> int | None:
    if nullable and value is None:
        return None
    if type(value) is not int or value < 0:
        raise ContinuityEvaluationError(f"{label}: count must be a nonnegative integer")
    return value


def _identity(value: Any, label: str) -> str:
    if not isinstance(value, str) or not value.strip() or len(value) > 256:
        raise ContinuityEvaluationError(f"{label}: identity is invalid")
    return value


def _require(
    record: Mapping[str, Any], expected: Mapping[str, Any], label: str
) -> None:
    if not isinstance(record, Mapping) or any(
        type(record.get(key)) is not type(value) or record.get(key) != value
        for key, value in expected.items()
    ):
        raise ContinuityEvaluationError(f"{label}: frozen contract mismatch")


def _recorded_usage(
    reference: Any, base: Path, completed: datetime, expected: Mapping[str, Any]
) -> dict[str, Any]:
    artifact = _artifact(reference, base, "usage")
    usage_path = base / reference["path"]
    usage, read_hash = _read_record(usage_path, "usage")
    if read_hash != artifact:
        raise ContinuityEvaluationError("usage: artifact changed during read")
    _require(
        usage, {"schema_version": 1, "kind": "recorded_usage", **expected}, "usage"
    )
    if usage.get("origin") not in ("host_reported", "provider_reported"):
        raise ContinuityEvaluationError(
            "usage: origin must be host or provider reported"
        )
    if _timestamp(usage.get("captured_at"), "usage") < completed:
        raise ContinuityEvaluationError("usage: capture precedes run completion")
    record = _artifact(usage.get("record"), usage_path.parent, "usage source record")
    tokens = {
        name: _count(usage.get(name), "usage", nullable=True)
        for name in ("input_tokens", "output_tokens")
    }
    amount, currency = usage.get("billed_amount"), usage.get("currency")
    if amount is not None and (
        not isinstance(amount, str)
        or not re.fullmatch(r"[0-9]+(?:\.[0-9]+)?", amount)
        or not isinstance(currency, str)
        or not re.fullmatch(r"[A-Z]{3}", currency)
    ):
        raise ContinuityEvaluationError("usage: billing amount or currency is invalid")
    if amount is None and currency is not None:
        raise ContinuityEvaluationError("usage: currency requires a billing amount")
    return {
        "status": "recorded"
        if any(v is not None for v in tokens.values()) or amount is not None
        else "not_measured",
        "origin": usage["origin"],
        "provenance": "caller_attributed_hash_bound_record",
        "artifact": artifact,
        "source_record": record,
        **tokens,
        "billed_amount": amount,
        "currency": currency,
    }


def _validate_answer_use_registration(registration_path: Path) -> dict[str, Any]:
    """Validate the frozen evaluation design and its independent rubric first."""
    registration, registration_hash = _read_record(registration_path, "registration")
    _require(
        registration,
        {
            "schema_version": 1,
            "kind": "answer_use_preregistration",
            "status": "frozen",
            "changed_variable": "anisguard_context",
        },
        "registration",
    )
    registered = _timestamp(registration.get("registered_at"), "registration")
    order = registration.get("run_order")
    if order not in (["host_only", "assisted"], ["assisted", "host_only"]):
        raise ContinuityEvaluationError(
            "registration: exactly two conditions are required"
        )
    expected = {
        name: _identity(registration.get(name), "registration")
        for name in ("host", "host_version", "model", "effort")
    }
    reviewer = _identity(registration.get("reviewer_id"), "registration reviewer")
    _require(
        registration.get("attestations", {}),
        {
            "privacy_reviewed": True,
            "conversation_only_gold": True,
            "decisive_truth_absent_from_prompt_and_repository": True,
            "independent_rubric": True,
        },
        "registration attestations",
    )
    artifacts = {
        name: _artifact(registration.get(name), registration_path.parent, name)
        for name in ("prompt", "source_state", "rubric", "ground_truth")
    }
    rubric_path = registration_path.parent / registration["rubric"]["path"]
    rubric, rubric_hash = _read_record(rubric_path, "rubric")
    if rubric_hash != artifacts["rubric"]:
        raise ContinuityEvaluationError("rubric: artifact changed during read")
    _require(
        rubric,
        {
            "schema_version": 1,
            "kind": "answer_use_rubric",
            "metrics": list(ANSWER_METRICS),
        },
        "rubric",
    )
    fact_total = _count(rubric.get("required_facts_total"), "rubric")
    return {
        "registration_hash": registration_hash,
        "registered": registered,
        "order": order,
        "expected": expected,
        "reviewer": reviewer,
        "artifacts": artifacts,
        "fact_total": fact_total,
    }


def _missing_run_attestations(run: dict[str, Any]) -> list[str]:
    """Separate missing attestations from invalid claims without inventing proof."""
    attestations = run.get("attestations", {})
    if not isinstance(attestations, dict):
        raise ContinuityEvaluationError("run: attestations must be an object")
    missing = []
    for name in RUN_ATTESTATIONS:
        value = attestations.get(name)
        if value is None:
            missing.append(name)
        elif value is not True:
            raise ContinuityEvaluationError("run: tainted or invalid attestation")
    return missing


def _validate_answer_run(
    path: Path, context: dict[str, Any], prior_runs: dict[str, tuple[Any, ...]]
) -> tuple[str, tuple[Any, ...]]:
    """Bind one answer run to the registered environment, artifacts and chronology."""
    order = context["order"]
    registration_hash = context["registration_hash"]
    expected = context["expected"]
    reviewer = context["reviewer"]
    registered = context["registered"]
    artifacts = context["artifacts"]
    run, run_hash = _read_record(path, "run")
    condition = run.get("condition")
    if condition not in order or condition in prior_runs:
        raise ContinuityEvaluationError("runs: conditions must be distinct and matched")
    _require(
        run,
        {
            "schema_version": 1,
            "kind": "recorded_answer_run",
            "registration_sha256": registration_hash["sha256"],
            "anisguard_context": condition == "assisted",
            **expected,
        },
        "run",
    )
    if type(run.get("anisguard_context")) is not bool:
        raise ContinuityEvaluationError("run: changed variable must be boolean")
    conversation = _identity(run.get("conversation_id"), "conversation")
    author = _identity(run.get("answer_author_id"), "answer author")
    if author == reviewer:
        raise ContinuityEvaluationError(
            "reviewer: must differ from both answer authors"
        )
    started = _timestamp(run.get("started_at"), "run start")
    completed = _timestamp(run.get("completed_at"), "run completion")
    if not registered < started <= completed:
        raise ContinuityEvaluationError("run: registration must precede run chronology")
    run_artifacts = {"record": run_hash}
    for name in ("prompt", "source_state"):
        run_artifacts[name] = _artifact(run.get(name), path.parent, f"run {name}")
        if run_artifacts[name] != artifacts[name]:
            raise ContinuityEvaluationError(f"run {name}: frozen artifact mismatch")
    missing = _missing_run_attestations(run)
    return condition, (
        path,
        run,
        run_artifacts,
        conversation,
        started,
        completed,
        missing,
    )


def _validate_answer_runs(
    run_paths: list[Path], context: dict[str, Any]
) -> dict[str, tuple[Any, ...]]:
    """Verify the pair uses distinct conversations in the preregistered order."""
    if len(run_paths) != 2:
        raise ContinuityEvaluationError("runs: exactly two records are required")
    runs = {}
    for path in run_paths:
        condition, record = _validate_answer_run(path, context, runs)
        runs[condition] = record
    order = context["order"]
    first, second = (runs[condition] for condition in order)
    if first[3] == second[3]:
        raise ContinuityEvaluationError("runs: fresh conversation IDs must be distinct")
    if first[5] > second[4]:
        raise ContinuityEvaluationError("runs: chronology violates preregistered order")
    context["second"] = second
    return runs


def _validated_answer_observations(
    review: dict[str, Any], fact_total: int
) -> dict[str, Any]:
    """Validate observation dimensions, types and the frozen fact denominator."""
    supplied = review.get("observations")
    if not isinstance(supplied, dict) or set(supplied) != set(ANSWER_METRICS):
        raise ContinuityEvaluationError("review: observation dimensions are invalid")
    for name, value in supplied.items():
        if name in ("justified_abstention", "task_success"):
            if value is not None and type(value) is not bool:
                raise ContinuityEvaluationError("review: outcome must be boolean")
        else:
            _count(value, "review", nullable=True)
    if (
        supplied["required_facts_used"] is not None
        and supplied["required_facts_used"] > fact_total
    ):
        raise ContinuityEvaluationError("review: fact use exceeds frozen denominator")
    return supplied


def _validate_answer_review(
    path: Path,
    review_ref: dict[str, Any],
    answer: Any,
    run_artifacts: dict[str, Any],
    _conversation: str,
    context: dict[str, Any],
) -> tuple[dict[str, Any], dict[str, Any]]:
    """Bind an independent review to this exact answer and the completed pair."""
    registration_hash = context["registration_hash"]
    artifacts = context["artifacts"]
    reviewer = context["reviewer"]
    fact_total = context["fact_total"]
    second = context["second"]
    run_artifacts["review"] = _artifact(review_ref, path.parent, "review")
    review_path = path.parent / review_ref["path"]
    review, review_hash = _read_record(review_path, "review")
    if review_hash != run_artifacts["review"]:
        raise ContinuityEvaluationError("review: artifact changed during read")
    _require(
        review,
        {
            "schema_version": 1,
            "kind": "independent_answer_review",
            "registration_sha256": registration_hash["sha256"],
            "rubric_sha256": artifacts["rubric"]["sha256"],
            "ground_truth_sha256": artifacts["ground_truth"]["sha256"],
            "conversation_id": _conversation,
            "reviewer_id": reviewer,
            "independence_attested": True,
            "condition_blinded_attested": True,
        },
        "review",
    )
    if _timestamp(review.get("reviewed_at"), "review") < second[5]:
        raise ContinuityEvaluationError("review: review must follow both runs")
    if answer is not None:
        _require(
            review,
            {"answer_sha256": run_artifacts["answer"]["sha256"]},
            "review answer",
        )
    supplied = _validated_answer_observations(review, fact_total)
    return run_artifacts["review"], supplied


def _measure_answer_row(
    condition: str, record: tuple[Any, ...], context: dict[str, Any]
) -> dict[str, Any]:
    """Measure only fully attested reviewed observations; disclose missing evidence."""
    registration_hash = context["registration_hash"]
    path, run, run_artifacts, _conversation, _started, completed, missing = record
    observations = dict.fromkeys(ANSWER_METRICS)
    answer = run.get("answer")
    if answer is None:
        missing.append("answer")
    else:
        run_artifacts["answer"] = _artifact(answer, path.parent, "answer")
    review_ref = run.get("review")
    if review_ref is None:
        missing.append("independent_review")
    else:
        review_artifact, supplied = _validate_answer_review(
            path, review_ref, answer, run_artifacts, _conversation, context
        )
        run_artifacts["review"] = review_artifact
        if not missing:
            observations = supplied
    packet = run.get("packet")
    if packet is not None:
        run_artifacts["packet"] = _artifact(packet, path.parent, "packet")
    observed = sum(value is not None for value in observations.values())
    return {
        "answer_use_status": "measured"
        if observed == len(ANSWER_METRICS)
        else "partially_measured"
        if observed
        else "not_measured",
        "observations": observations,
        "missing_evidence": missing,
        "verified_artifacts": run_artifacts,
        "packet_bytes": run_artifacts.get("packet", {}).get("bytes"),
        "usage": _recorded_usage(
            run["usage"],
            path.parent,
            completed,
            {
                "registration_sha256": registration_hash["sha256"],
                "conversation_id": _conversation,
                "condition": condition,
            },
        )
        if run.get("usage") is not None
        else {"status": "not_measured"},
    }


def evaluate_answer_use(
    registration_path: Path, run_paths: list[Path]
) -> dict[str, Any]:
    """Validate an offline pair and summarize independent recorded annotations.

    Registration and chronology are checked before answers or reviews. Hashes
    bind bytes, not the truth of freshness, independence or contamination claims.
    """
    context = _validate_answer_use_registration(registration_path)
    runs = _validate_answer_runs(run_paths, context)
    rows = {
        condition: _measure_answer_row(condition, runs[condition], context)
        for condition in context["order"]
    }
    fact_total = context["fact_total"]
    registration_hash = context["registration_hash"]
    artifacts = context["artifacts"]
    aggregates = {}
    for name in ANSWER_METRICS:
        values = [
            row["observations"][name]
            for row in rows.values()
            if row["observations"][name] is not None
        ]
        aggregates[name] = {
            "observed_runs": len(values),
            "total": sum(values) if values else None,
        }
    measured = sum(row["answer_use_status"] == "measured" for row in rows.values())
    return {
        "schema_version": 1,
        "status": "harness_source_verified_pilot_open",
        "mode": "offline_paired_answer_use",
        "answer_use": {
            "status": "measured"
            if measured == 2
            else "partially_measured"
            if any(v["observed_runs"] for v in aggregates.values())
            else "not_measured",
            "independent_observations": aggregates,
            "required_facts_total_per_run": fact_total,
        },
        "rows": rows,
        "verified_artifacts": {"registration": registration_hash, **artifacts},
        "evidence_boundary": {
            "hashes_and_bytes": "verified_from_explicit_files",
            "environment": "matched_caller_records_no_live_verification",
            "freshness_and_independence": "caller_attestations_only",
            "privacy_no_exposure_and_gold_absence": "caller_attestations_only",
            "chronology": "validated_caller_recorded_timezone_aware_timestamps",
            "scores": "independent_reviewer_annotations_not_automated_judgment",
        },
        "privacy": {
            "private_text_in_report": False,
            "transcript_scans": False,
            "provider_calls": False,
            "model_judging": False,
        },
        "natural_pilot_accepted": False,
        "current_client_behavior_accepted": False,
        "causal_benefit_established": False,
        "savings_established": False,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--suite", type=Path)
    mode.add_argument(
        "--answer-use", action="store_true", help="Validate an offline recorded pair."
    )
    parser.add_argument("--registration", type=Path)
    parser.add_argument("--run", type=Path, action="append", default=[])
    args = parser.parse_args()
    if args.answer_use:
        if args.registration is None or len(args.run) != 2:
            parser.error(
                "--answer-use requires --registration and exactly two --run files"
            )
        try:
            report = evaluate_answer_use(
                args.registration.resolve(), [path.resolve() for path in args.run]
            )
        except ContinuityEvaluationError as exc:
            print(json.dumps({"status": "invalid_evidence", "error": str(exc)}))
            return 2
        print(json.dumps(report, indent=2, sort_keys=True))
        return 0
    if args.registration is not None or args.run:
        parser.error("--registration and --run require explicit --answer-use mode")
    report = evaluate((args.suite or DEFAULT_SUITE).resolve())
    print(json.dumps(report, indent=2, sort_keys=True))
    return 0 if report["status"] == "passed" else 1


if __name__ == "__main__":
    raise SystemExit(main())
