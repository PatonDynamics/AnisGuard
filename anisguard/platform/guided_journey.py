#!/usr/bin/env python3
"""Read-only T609 journey evidence plus an explicit client launch transaction."""

from __future__ import annotations

import hashlib
import json
import math
import os
import platform
import re
import shlex
import shutil
import stat
import subprocess
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Mapping, cast

import conversation_insights
import working_set
from anisguard.core import workflow_profiles
from anisguard.platform import client_capability
from anisguard.platform.context_estimator import estimate_repository_context
from anisguard.platform.deployment_transaction import safe
from scripts import audit_codex_session_context
from scripts.task_close_check import validate_task_closure_policy

SCHEMA_VERSION = 1
OWNER_OUTCOME_TASK_IDS = ("T707", "T708", "T709", "T710")
_safe_programme_path = cast(Callable[[str | Path], Path], safe)


def _progress_mapping(value: Any, field: str) -> Mapping[str, Any]:
    if not isinstance(value, dict):
        raise ValueError(f"Progress {field} must be an object.")
    return value


def _progress_require_fields(
    value: Mapping[str, Any], fields: tuple[str, ...], field: str
) -> None:
    if not set(fields) <= value.keys():
        raise ValueError(f"Progress {field} is missing required fields.")


def _progress_text(value: Any, field: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"Progress {field} must be non-empty text.")
    return value


def _progress_date(value: Any, field: str) -> tuple[str, datetime]:
    if not isinstance(value, str) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", value):
        raise ValueError(f"Progress {field} must use YYYY-MM-DD.")
    try:
        parsed = datetime.strptime(value, "%Y-%m-%d")
    except ValueError as exc:
        raise ValueError(f"Progress {field} is not a valid date.") from exc
    return value, parsed


def _progress_count(value: Any, field: str) -> int | None:
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise ValueError(f"Progress {field} must be a non-negative integer or null.")
    return value


def _progress_percent(value: Any, field: str) -> float | int | None:
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"Progress {field} must be a number or null.")
    if not math.isfinite(value) or not 0 <= value <= 100:
        raise ValueError(f"Progress {field} must be between 0 and 100.")
    return value


def _progress_path(value: Any, field: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"Progress {field} must be a relative path.")
    # References are repository-relative. Reject both POSIX and Windows
    # absolute/traversal forms before they can be displayed as trusted evidence.
    if (
        value.startswith(("/", "\\", "~"))
        or "\x00" in value
        or "\\" in value
        or re.match(r"^[A-Za-z]:", value)
        or "://" in value
        or any(part in {"", ".", ".."} for part in value.split("/"))
    ):
        raise ValueError(f"Progress {field} must be a safe relative path.")
    return value


def _progress_refs(value: Any, field: str) -> list[str]:
    if not isinstance(value, list):
        raise ValueError(f"Progress {field} must be a list of relative paths.")
    return [_progress_path(ref, field) for ref in value]


def _progress_calculated_percent(
    accepted: int | None, total: int | None
) -> float | None:
    if accepted is None or total is None or total == 0:
        return None
    return round(accepted * 100 / total, 2)


def _progress_counts(
    accepted_value: Any, total_value: Any, percent_value: Any, field: str
) -> tuple[int | None, int | None, float | int | None]:
    accepted = _progress_count(accepted_value, f"{field}.accepted")
    total = _progress_count(total_value, f"{field}.total")
    percent = _progress_percent(percent_value, f"{field}.percent")
    if accepted is not None and total is not None:
        if accepted > total:
            raise ValueError(f"Progress {field} accepted count exceeds total.")
        calculated = _progress_calculated_percent(accepted, total)
        if total == 0:
            if percent is not None:
                raise ValueError(
                    f"Progress {field} percent is undefined for zero total."
                )
        elif percent is None or not math.isclose(percent, calculated, abs_tol=0.005):
            raise ValueError(f"Progress {field} percent does not match its counts.")
    elif percent is not None:
        raise ValueError(f"Progress {field} percent requires known counts.")
    return accepted, total, percent


def _progress_task_inventory(value: Any, field: str) -> dict[str, int]:
    inventory = _progress_mapping(value, field)
    fields = ("total", "done", "in_progress", "todo", "blocked", "deferred")
    _progress_require_fields(inventory, fields, field)
    counts: dict[str, int] = {}
    for key in fields:
        count = _progress_count(inventory.get(key), f"{field}.{key}")
        if count is None:
            raise ValueError(f"Progress {field}.{key} must be a known count.")
        counts[key] = count
    if sum(counts[key] for key in fields[1:]) != counts["total"]:
        raise ValueError(f"Progress {field} task states must sum to total.")
    return counts


WORK_RECORD_KINDS = {
    "implementation": "Implementation and repair",
    "verification": "Verification only",
    "review": "Review and planning",
    "guidance": "Guidance and procedures",
    "deployment": "Client and runtime deployment",
}
DELIVERY_KINDS = {
    "application": "Application and support",
    "experiment": "Experimental behavior",
    "guidance": "Guidance and procedures",
    "external_client": "External client",
    "runtime": "Connected runtime",
}


def _progress_identifier(value, label):
    result = _progress_text(value, label)
    if len(result) > 80 or any(
        char not in "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789-_.:"
        for char in result
    ):
        raise ValueError(f"Invalid progress identifier: {label}")
    return result


def _progress_delivery_families(source, delivery_counts):
    if not isinstance(source, list):
        raise ValueError("Progress delivery_catalogue must be a list.")
    catalogue = []
    families = {}
    for index, item in enumerate(source):
        record = _progress_mapping(item, f"delivery_catalogue[{index}]")
        _progress_require_fields(
            record,
            ("id", "title", "kind", "summary", "boundary", "evidence_refs"),
            f"delivery_catalogue[{index}]",
        )
        family_id = _progress_identifier(record["id"], "delivery_catalogue.id")
        if family_id in families:
            raise ValueError("Progress delivery IDs must be unique.")
        kind = _progress_text(record["kind"], "delivery_catalogue.kind")
        if kind not in DELIVERY_KINDS:
            raise ValueError("Unsupported progress delivery kind.")
        evidence = _progress_refs(
            record["evidence_refs"], "delivery_catalogue.evidence_refs"
        )
        if not evidence:
            raise ValueError("Each delivery requires evidence references.")
        family = {
            "id": family_id,
            "title": _progress_text(record["title"], "delivery_catalogue.title"),
            "kind": kind,
            "summary": _progress_text(record["summary"], "delivery_catalogue.summary"),
            "boundary": _progress_text(
                record["boundary"], "delivery_catalogue.boundary"
            ),
            "evidence_refs": evidence,
            "entry_ids": [],
        }
        catalogue.append(family)
        families[family_id] = family
        delivery_counts[kind] += 1

    return catalogue, families


def _link_progress_work_records(originals, work_log, metadata, families, record_counts):
    entry_ids = set()
    for original, projected in zip(originals, work_log):
        _progress_require_fields(original, metadata, "typed work_log record")
        entry_id = _progress_identifier(original["entry_id"], "work_log.entry_id")
        if entry_id in entry_ids:
            raise ValueError("Progress work entry IDs must be unique.")
        entry_ids.add(entry_id)
        kind = _progress_text(original["record_kind"], "work_log.record_kind")
        if kind not in WORK_RECORD_KINDS:
            raise ValueError("Unsupported progress work record kind.")
        links = original["delivery_ids"]
        if not isinstance(links, list):
            raise ValueError("Progress delivery_ids must be a list.")
        seen = set()
        for value in links:
            family_id = _progress_identifier(value, "work_log.delivery_ids")
            if family_id in seen or family_id not in families:
                raise ValueError(
                    "Progress delivery references must be unique and known."
                )
            seen.add(family_id)
            families[family_id]["entry_ids"].append(entry_id)
        projected.update(entry_id=entry_id, record_kind=kind, delivery_ids=list(links))
        record_counts[kind] += 1


def _progress_work_evidence(tracker: dict, work_log: list[dict]) -> tuple[list, dict]:
    """Classify activity separately from stable behavior identities and acceptance."""
    record_counts = dict.fromkeys(WORK_RECORD_KINDS, 0)
    delivery_counts = dict.fromkeys(DELIVERY_KINDS, 0)
    summary = {
        "classification_status": "legacy_unclassified",
        "record_count": len(work_log),
        "record_counts": record_counts,
        "record_kind_labels": dict(WORK_RECORD_KINDS),
        "delivery_kind_labels": dict(DELIVERY_KINDS),
        "delivery_count": None,
        "delivery_counts": delivery_counts,
        "unclassified_records": len(work_log),
        "provenance_note": _progress_text(
            tracker.get("classification_note", "Classification date not recorded."),
            "classification_note",
        ),
    }
    metadata = ("entry_id", "record_kind", "delivery_ids")
    if "delivery_catalogue" not in tracker:
        if any(any(key in item for key in metadata) for item in tracker["work_log"]):
            raise ValueError("Typed work records require a delivery catalogue.")
        return [], summary

    catalogue, families = _progress_delivery_families(
        tracker["delivery_catalogue"], delivery_counts
    )
    _link_progress_work_records(
        tracker["work_log"], work_log, metadata, families, record_counts
    )
    if any(not family["entry_ids"] for family in catalogue):
        raise ValueError("Every delivery must have a linked work record.")
    summary.update(
        classification_status="complete",
        delivery_count=len(catalogue),
        unclassified_records=0,
    )
    return catalogue, summary


def _progress_metric_projection(tracker):
    metric_source = _progress_mapping(tracker["metric"], "metric")
    _progress_require_fields(
        metric_source,
        (
            "id",
            "label",
            "scope_note",
            "formula",
            "accepted",
            "total",
            "percent",
            "as_of",
        ),
        "metric",
    )
    metric = {
        key: _progress_text(metric_source.get(key), f"metric.{key}")
        for key in ("id", "label", "scope_note", "formula")
    }
    metric_total = _progress_count(metric_source.get("total"), "metric.total")
    if metric_total != len(OWNER_OUTCOME_TASK_IDS):
        raise ValueError("Progress must use the fixed T707-T710 outcome denominator.")
    accepted, total, percent = _progress_counts(
        metric_source.get("accepted"),
        metric_source.get("total"),
        metric_source.get("percent"),
        "metric",
    )
    if total != len(OWNER_OUTCOME_TASK_IDS):
        raise ValueError("Progress must use the fixed T707-T710 outcome denominator.")
    as_of, as_of_date = _progress_date(metric_source.get("as_of"), "metric.as_of")
    metric.update(
        {"accepted": accepted, "total": total, "percent": percent, "as_of": as_of}
    )
    return metric, as_of_date


def _require_latest_progress_snapshot(snapshots, metric):
    latest = snapshots[-1]
    if latest["date"] != metric["as_of"]:
        raise ValueError("Progress metric date must match the latest snapshot.")
    fields = ("accepted", "total", "percent")
    if tuple(metric[key] for key in fields) != tuple(latest[key] for key in fields):
        raise ValueError("Progress metric values must match the latest snapshot.")


def _progress_snapshot_projection(tracker, metric):
    snapshots_source = tracker["snapshots"]
    if not isinstance(snapshots_source, list) or len(snapshots_source) < 2:
        raise ValueError("Progress requires a dated baseline and a later checkpoint.")
    snapshots: list[dict[str, Any]] = []
    snapshot_by_date: dict[str, dict[str, Any]] = {}
    previous_date: datetime | None = None
    for index, source in enumerate(snapshots_source):
        record = _progress_mapping(source, f"snapshots[{index}]")
        _progress_require_fields(
            record,
            (
                "date",
                "accepted",
                "total",
                "percent",
                "kind",
                "task_register",
                "note",
                "evidence_refs",
            ),
            f"snapshots[{index}]",
        )
        date_value, date = _progress_date(
            record.get("date"), f"snapshots[{index}].date"
        )
        if previous_date is not None and date <= previous_date:
            raise ValueError("Progress snapshot dates must be strictly increasing.")
        previous_date = date
        snap_accepted, snap_total, snap_percent = _progress_counts(
            record.get("accepted"),
            record.get("total"),
            record.get("percent"),
            f"snapshots[{index}]",
        )
        item = {
            "date": date_value,
            "accepted": snap_accepted,
            "total": snap_total,
            "percent": snap_percent,
            "kind": _progress_text(record.get("kind"), f"snapshots[{index}].kind"),
            "task_register": _progress_path(
                record.get("task_register"), f"snapshots[{index}].task_register"
            ),
            "note": _progress_text(record.get("note"), f"snapshots[{index}].note"),
            "evidence_refs": _progress_refs(
                record.get("evidence_refs"), f"snapshots[{index}].evidence_refs"
            ),
        }
        if item["kind"] not in {
            "retrospective_reconstruction",
            "first_live_checkpoint",
            "live_checkpoint",
        }:
            raise ValueError(
                "Progress snapshot kind must identify a reconstruction "
                "or live checkpoint."
            )
        if not item["evidence_refs"]:
            raise ValueError("Each progress snapshot requires evidence references.")
        if item["total"] != len(OWNER_OUTCOME_TASK_IDS):
            raise ValueError(
                "Progress snapshots must use the fixed T707-T710 outcome denominator."
            )
        if item["task_register"] != "capability_ledger.json":
            raise ValueError(
                "Progress snapshots must point to the canonical capability ledger."
            )
        if "task_inventory" in record:
            item["task_inventory"] = _progress_task_inventory(
                record["task_inventory"], f"snapshots[{index}].task_inventory"
            )
        snapshots.append(item)
        snapshot_by_date[date_value] = item
    _require_latest_progress_snapshot(snapshots, metric)
    return snapshots, snapshot_by_date


def _progress_comparison_delta(comparison_source, from_percent, to_percent):
    delta_value = comparison_source.get("delta_percentage_points")
    if delta_value is None:
        delta = None
    elif (
        isinstance(delta_value, bool)
        or not isinstance(delta_value, (int, float))
        or not math.isfinite(delta_value)
        or not -100 <= delta_value <= 100
    ):
        raise ValueError(
            "Progress comparison delta must be between -100 and 100 or null."
        )
    else:
        delta = delta_value
    expected_delta = (
        None
        if from_percent is None or to_percent is None
        else round(to_percent - from_percent, 2)
    )
    if (delta is None) != (expected_delta is None) or (
        delta is not None and not math.isclose(delta, expected_delta, abs_tol=0.005)
    ):
        raise ValueError("Progress comparison delta does not match its snapshots.")
    return delta


def _progress_comparison_projection(tracker, snapshots, snapshot_by_date):
    comparison_source = _progress_mapping(tracker["comparison"], "comparison")
    _progress_require_fields(
        comparison_source,
        (
            "from",
            "to",
            "accepted_from",
            "accepted_to",
            "percent_from",
            "percent_to",
            "delta_percentage_points",
            "from_register",
            "to_register",
        ),
        "comparison",
    )
    from_date, from_day = _progress_date(
        comparison_source.get("from"), "comparison.from"
    )
    to_date, to_day = _progress_date(comparison_source.get("to"), "comparison.to")
    if (
        from_day >= to_day
        or from_date not in snapshot_by_date
        or to_date not in snapshot_by_date
    ):
        raise ValueError("Progress comparison must refer to ordered snapshots.")
    if from_date != snapshots[0]["date"] or to_date != snapshots[-1]["date"]:
        raise ValueError(
            "Progress comparison must use the original baseline and latest checkpoint."
        )
    from_accepted, from_total, from_percent = _progress_counts(
        comparison_source.get("accepted_from"),
        snapshot_by_date[from_date]["total"],
        comparison_source.get("percent_from"),
        "comparison.from",
    )
    to_accepted, to_total, to_percent = _progress_counts(
        comparison_source.get("accepted_to"),
        snapshot_by_date[to_date]["total"],
        comparison_source.get("percent_to"),
        "comparison.to",
    )
    if (from_accepted, from_total, from_percent) != tuple(
        snapshot_by_date[from_date][key] for key in ("accepted", "total", "percent")
    ) or (to_accepted, to_total, to_percent) != tuple(
        snapshot_by_date[to_date][key] for key in ("accepted", "total", "percent")
    ):
        raise ValueError("Progress comparison values must match their snapshots.")
    delta = _progress_comparison_delta(comparison_source, from_percent, to_percent)
    comparison = {
        "from": from_date,
        "to": to_date,
        "accepted_from": from_accepted,
        "accepted_to": to_accepted,
        "percent_from": from_percent,
        "percent_to": to_percent,
        "delta_percentage_points": delta,
        "from_register": _progress_path(
            comparison_source.get("from_register"), "comparison.from_register"
        ),
        "to_register": _progress_path(
            comparison_source.get("to_register"), "comparison.to_register"
        ),
    }
    if (
        comparison["from_register"] != snapshot_by_date[from_date]["task_register"]
        or comparison["to_register"] != snapshot_by_date[to_date]["task_register"]
    ):
        raise ValueError("Progress comparison registers must match their snapshots.")
    return comparison


def _validate_registered_outcomes(outcomes, tasks, snapshots):
    by_id = {task["id"]: task for task in tasks}
    for outcome in outcomes:
        task = by_id.get(outcome["task_id"])
        if task is None:
            raise ValueError(
                "A fixed owner outcome is missing from the canonical task register."
            )
        if outcome["accepted"] != (task["state"] == "done"):
            raise ValueError(
                "Owner acceptance must agree with the canonical outcome task state."
            )
        if outcome["accepted"] and not outcome["current_evidence"]:
            raise ValueError("An accepted owner outcome requires evidence references.")
    expected_inventory = {
        "total": len(tasks),
        **{
            state: sum(task["state"] == state for task in tasks)
            for state in ("done", "in_progress", "todo", "blocked", "deferred")
        },
    }
    if snapshots[-1].get("task_inventory") != expected_inventory:
        raise ValueError(
            "Latest progress task inventory is stale relative to "
            "the canonical register."
        )


def _progress_outcomes_projection(tracker, accepted, tasks, snapshots):
    outcomes_source = tracker["outcomes"]
    if not isinstance(outcomes_source, list):
        raise ValueError("Progress outcomes must be a list.")
    outcomes = []
    outcome_ids: set[str] = set()
    for index, source in enumerate(outcomes_source):
        record = _progress_mapping(source, f"outcomes[{index}]")
        _progress_require_fields(
            record,
            (
                "task_id",
                "title",
                "accepted",
                "stage",
                "work_summary",
                "current_evidence",
                "next_proof",
            ),
            f"outcomes[{index}]",
        )
        task_id = _progress_text(record.get("task_id"), f"outcomes[{index}].task_id")
        if task_id in outcome_ids:
            raise ValueError("Progress outcome task IDs must be unique.")
        outcome_ids.add(task_id)
        accepted_flag = record.get("accepted")
        if accepted_flag is not None and not isinstance(accepted_flag, bool):
            raise ValueError(
                f"Progress outcomes[{index}].accepted must be boolean or null."
            )
        outcomes.append(
            {
                "task_id": task_id,
                "title": _progress_text(
                    record.get("title"), f"outcomes[{index}].title"
                ),
                "accepted": accepted_flag,
                "stage": _progress_text(
                    record.get("stage"), f"outcomes[{index}].stage"
                ),
                "work_summary": _progress_text(
                    record.get("work_summary"), f"outcomes[{index}].work_summary"
                ),
                "current_evidence": _progress_refs(
                    record.get("current_evidence"),
                    f"outcomes[{index}].current_evidence",
                ),
                "next_proof": _progress_text(
                    record.get("next_proof"), f"outcomes[{index}].next_proof"
                ),
            }
        )

    if tuple(item["task_id"] for item in outcomes) != OWNER_OUTCOME_TASK_IDS:
        raise ValueError(
            "Progress outcomes must list T707, T708, T709, and T710 in order."
        )
    if any(item["accepted"] is None for item in outcomes):
        raise ValueError(
            "Each fixed owner outcome must have an explicit acceptance state."
        )
    if accepted != sum(item["accepted"] is True for item in outcomes):
        raise ValueError("Progress metric must match the fixed owner outcome register.")
    if tasks is not None:
        _validate_registered_outcomes(outcomes, tasks, snapshots)
    return outcomes, outcome_ids


def _progress_work_log_projection(tracker, as_of_date):
    work_log_source = tracker["work_log"]
    if not isinstance(work_log_source, list):
        raise ValueError("Progress work_log must be a list.")
    work_log = []
    previous_date = None
    for index, source in enumerate(work_log_source):
        record = _progress_mapping(source, f"work_log[{index}]")
        _progress_require_fields(
            record,
            (
                "date",
                "summary",
                "changed_paths",
                "verification",
                "outcome_effect",
                "evidence_refs",
                "remaining_acceptance",
            ),
            f"work_log[{index}]",
        )
        date_value, date = _progress_date(record.get("date"), f"work_log[{index}].date")
        if previous_date is not None and date < previous_date:
            raise ValueError("Progress work log dates must be increasing.")
        if date > as_of_date:
            raise ValueError("Progress work log cannot postdate the metric.")
        previous_date = date
        changed_paths = record.get("changed_paths")
        if not isinstance(changed_paths, list):
            raise ValueError(
                f"Progress work_log[{index}].changed_paths must be a list."
            )
        evidence_refs = _progress_refs(
            record.get("evidence_refs"), f"work_log[{index}].evidence_refs"
        )
        if not evidence_refs:
            raise ValueError("Each dated work entry requires evidence references.")
        work_log.append(
            {
                "date": date_value,
                "summary": _progress_text(
                    record.get("summary"), f"work_log[{index}].summary"
                ),
                "changed_paths": [
                    _progress_path(path, f"work_log[{index}].changed_paths")
                    for path in changed_paths
                ],
                "verification": _progress_text(
                    record.get("verification"), f"work_log[{index}].verification"
                ),
                "outcome_effect": _progress_text(
                    record.get("outcome_effect"), f"work_log[{index}].outcome_effect"
                ),
                "evidence_refs": evidence_refs,
                "remaining_acceptance": _progress_text(
                    record.get("remaining_acceptance"),
                    f"work_log[{index}].remaining_acceptance",
                ),
            }
        )
    return work_log


def _progress_interjections(tracker, as_of_date):
    interjections_source = tracker["scope_interjections"]
    if not isinstance(interjections_source, list):
        raise ValueError("Progress scope_interjections must be a list.")
    scope_interjections = []
    previous_date = None
    for index, source in enumerate(interjections_source):
        record = _progress_mapping(source, f"scope_interjections[{index}]")
        _progress_require_fields(
            record,
            ("date", "request", "disposition", "denominator_effect"),
            f"scope_interjections[{index}]",
        )
        date_value, date = _progress_date(
            record.get("date"), f"scope_interjections[{index}].date"
        )
        if previous_date is not None and date < previous_date:
            raise ValueError("Progress scope interjection dates must be increasing.")
        if date > as_of_date:
            raise ValueError("Progress scope interjection cannot postdate the metric.")
        previous_date = date
        scope_interjections.append(
            {
                "date": date_value,
                "request": _progress_text(
                    record.get("request"), f"scope_interjections[{index}].request"
                ),
                "disposition": _progress_text(
                    record.get("disposition"),
                    f"scope_interjections[{index}].disposition",
                ),
                "denominator_effect": _progress_text(
                    record.get("denominator_effect"),
                    f"scope_interjections[{index}].denominator_effect",
                ),
            }
        )
    return scope_interjections


def _progress_gates(tracker, outcome_ids, tasks):
    gates_source = tracker["separate_gates"]
    if not isinstance(gates_source, list):
        raise ValueError("Progress separate_gates must be a list.")
    separate_gates = []
    gate_ids: set[str] = set()
    for index, source in enumerate(gates_source):
        record = _progress_mapping(source, f"separate_gates[{index}]")
        _progress_require_fields(
            record,
            ("task_id", "status", "reason", "evidence_refs", "next_proof"),
            f"separate_gates[{index}]",
        )
        task_id = _progress_text(
            record.get("task_id"), f"separate_gates[{index}].task_id"
        )
        if task_id in gate_ids:
            raise ValueError("Progress separate gate task IDs must be unique.")
        if task_id in outcome_ids:
            raise ValueError("A fixed owner outcome cannot also be a separate gate.")
        if tasks is not None and task_id not in {task["id"] for task in tasks}:
            raise ValueError("A separate gate must refer to a canonical task.")
        gate_ids.add(task_id)
        separate_gates.append(
            {
                "task_id": task_id,
                "status": _progress_text(
                    record.get("status"), f"separate_gates[{index}].status"
                ),
                "reason": _progress_text(
                    record.get("reason"), f"separate_gates[{index}].reason"
                ),
                "evidence_refs": _progress_refs(
                    record.get("evidence_refs"),
                    f"separate_gates[{index}].evidence_refs",
                ),
                "next_proof": _progress_text(
                    record.get("next_proof"), f"separate_gates[{index}].next_proof"
                ),
            }
        )
    return separate_gates


def _validate_progress_evidence_paths(
    evidence_root, outcomes, snapshots, work_log, delivery_catalogue, separate_gates
):
    root = Path(evidence_root).resolve(strict=True)
    references = {
        ref
        for records, field in (
            (outcomes, "current_evidence"),
            (snapshots, "evidence_refs"),
            (work_log, "evidence_refs"),
            (delivery_catalogue, "evidence_refs"),
            (separate_gates, "evidence_refs"),
        )
        for record in records
        for ref in record[field]
    }
    for reference in references:
        path = root
        for component in Path(reference).parts:
            path = path / component
            if path.is_symlink():
                raise ValueError(
                    f"Progress evidence must not use linked paths: {reference}"
                )
        if not path.is_file():
            raise ValueError(f"Progress evidence file is missing: {reference}")


def validate_progress_tracking(
    value: Any,
    tasks: list[dict[str, Any]] | None = None,
    *,
    evidence_root: str | Path | None = None,
) -> dict[str, Any]:
    """Validate and whitelist the canonical progress tracker for read-only display."""
    tracker = _progress_mapping(value, "tracking")
    required = {
        "metric",
        "comparison",
        "outcomes",
        "snapshots",
        "work_log",
        "scope_interjections",
        "separate_gates",
    }
    if not required <= tracker.keys():
        raise ValueError("Progress tracking is missing required fields.")

    metric, as_of_date = _progress_metric_projection(tracker)

    snapshots, snapshot_by_date = _progress_snapshot_projection(tracker, metric)

    comparison = _progress_comparison_projection(tracker, snapshots, snapshot_by_date)

    outcomes, outcome_ids = _progress_outcomes_projection(
        tracker, metric["accepted"], tasks, snapshots
    )

    work_log = _progress_work_log_projection(tracker, as_of_date)

    delivery_catalogue, work_evidence = _progress_work_evidence(tracker, work_log)

    scope_interjections = _progress_interjections(tracker, as_of_date)

    separate_gates = _progress_gates(tracker, outcome_ids, tasks)

    if evidence_root is not None:
        _validate_progress_evidence_paths(
            evidence_root,
            outcomes,
            snapshots,
            work_log,
            delivery_catalogue,
            separate_gates,
        )

    return {
        "metric": metric,
        "comparison": comparison,
        "outcomes": outcomes,
        "snapshots": snapshots,
        "work_log": work_log,
        "delivery_catalogue": delivery_catalogue,
        "work_evidence": work_evidence,
        "scope_interjections": scope_interjections,
        "separate_gates": separate_gates,
    }


def _programme_row(task: dict[str, Any]) -> dict[str, Any]:
    fields = ("id", "title", "state", "acceptance")
    if any(not isinstance(task.get(key), str) or not task[key] for key in fields):
        raise ValueError("Programme task text is invalid.")
    deps = task.get("depends_on")
    if not isinstance(deps, list) or any(not isinstance(v, str) for v in deps):
        raise ValueError("Programme task dependencies are invalid.")
    row = {key: task[key] for key in (*fields, "depends_on")}
    execution = task.get("execution", {})
    row["execution"] = {
        key: execution[key]
        for key in ("disposition", "next_action", "condition", "target")
        if key in execution
    }
    if any(not isinstance(v, str) for v in row["execution"].values()):
        raise ValueError("Programme execution text is invalid.")
    waiting = execution.get("waiting_on", [])
    if not isinstance(waiting, list) or any(not isinstance(v, str) for v in waiting):
        raise ValueError("Programme wait conditions are invalid.")
    row["execution"]["waiting_on"] = waiting
    receipt = task.get("closure_receipt")
    source_revision = task.get("closure_source_revision")
    if receipt is not None or source_revision is not None:
        if not isinstance(receipt, str) or not receipt.strip():
            raise ValueError("Programme closure receipt path is invalid.")
        invalid_revision = isinstance(source_revision, bool) or not isinstance(
            source_revision, (str, int)
        )
        blank_revision = (
            isinstance(source_revision, str) and not source_revision.strip()
        )
        if invalid_revision or blank_revision:
            raise ValueError("Programme closure source revision is invalid.")
        row["closure_receipt"] = receipt
        row["closure_source_revision"] = source_revision
    return row


def _require_no_exported_programme_records(ledger):
    shared = {"evidence", "notes", "private_note", "owner_acceptance"}
    checks = (
        (
            "tasks",
            shared
            | {"closure_receipt", "closure_source_revision", "progress_tracking"},
            "Source-export task contains private programme fields.",
        ),
        (
            "capabilities",
            shared,
            "Source-export capability contains private evidence fields.",
        ),
        ("documents", shared, "Source-export document contains private fields."),
    )
    for section, private_fields, message in checks:
        if any(
            isinstance(row, dict) and private_fields & row.keys()
            for row in ledger.get(section, [])
        ):
            raise ValueError(message)


def _source_export_programme(ledger):
    marker = ledger["source_export"]
    expected = {
        "schema_version",
        "kind",
        "owner_programme",
        "acceptance_evidence",
        "source_commit",
    }
    if (
        not isinstance(marker, dict)
        or set(marker) != expected
        or marker.get("schema_version") != 1
        or marker.get("kind") != "developer_source"
        or marker.get("owner_programme") != "omitted_private"
        or marker.get("acceptance_evidence") != "not_distributed"
        or not isinstance(marker.get("source_commit"), str)
        or len(marker["source_commit"]) != 40
        or any(ch not in "0123456789abcdef" for ch in marker["source_commit"])
        or "completion_programme" in ledger
        or {
            "progress_tracking",
            "private_acceptance",
            "owner_acceptance",
            "owner_outcomes",
            "scope_interjections",
            "separate_gates",
            "work_log",
            "closure_receipt",
            "closure_source_revision",
            "private_note",
        }
        & ledger.keys()
    ):
        raise ValueError("Source-export programme marker is invalid.")
    _require_no_exported_programme_records(ledger)
    return {
        "success": False,
        "status": "unavailable_private_owner_programme",
        "reason": "This developer-source export omits private owner programme and"
        " acceptance evidence.",
        "error": "Owner programme and acceptance evidence were omitted from this "
        "developer-source export.",
        "source_commit": marker["source_commit"],
        "read_only": True,
    }


def build_programme(runtime_root: str | Path) -> dict[str, Any]:
    """Project the plan and refresh bounded engineering evidence, not acceptance."""
    path = _safe_programme_path(Path(runtime_root).resolve() / "capability_ledger.json")
    before = path.stat()
    if before.st_size > 2 * 1024 * 1024:
        raise ValueError("Programme ledger exceeds its read limit.")
    raw = path.read_bytes()
    after = path.stat()
    # Reading can change atime; only identity and content metadata signal drift.
    stable_fields = ("st_dev", "st_ino", "st_size", "st_mtime_ns", "st_ctime_ns")
    if any(getattr(after, field) != getattr(before, field) for field in stable_fields):
        raise ValueError("Programme changed during read; refresh it.")
    ledger = json.loads(raw)
    if "source_export" in ledger:
        return _source_export_programme(ledger)
    tasks = ledger["tasks"]
    programme = ledger["completion_programme"]
    if not isinstance(tasks, list) or not 1 <= len(tasks) <= 256:
        raise ValueError("Programme task list is invalid.")
    rows = []
    ids: set[str] = set()
    for task in tasks:
        task_id = task["id"]
        if not isinstance(task_id, str) or task_id in ids:
            raise ValueError("Programme task identities are invalid.")
        ids.add(task_id)
        row = _programme_row(task)
        if row["state"] not in {"done", "in_progress", "todo", "blocked", "deferred"}:
            raise ValueError("Programme contains an unknown task state.")
        rows.append(row)
    if programme["current_task"] not in ids:
        raise ValueError("Current programme task is missing.")
    action_binding = working_set.validate_programme_next_action(ledger)
    validate_task_closure_policy(ledger, ids, path.parent)
    progress = programme.get("progress_tracking")
    from anisguard.platform.programme_verification import collect_current_verification

    return {
        "success": True,
        "source_sha256": hashlib.sha256(raw).hexdigest(),
        "current_task": programme["current_task"],
        "priority": programme["current_priority_rationale"],
        "next_action": programme["owner_next_action"],
        "next_action_id": action_binding["id"] if action_binding else None,
        "counts": {
            "total": len(rows),
            "done": sum(t["state"] == "done" for t in rows),
            "open": sum(t["state"] != "done" for t in rows),
            "in_progress": sum(t["state"] == "in_progress" for t in rows),
            "todo": sum(t["state"] == "todo" for t in rows),
            "blocked": sum(t["state"] == "blocked" for t in rows),
            "deferred": sum(t["state"] == "deferred" for t in rows),
        },
        "tasks": rows,
        "progress": None
        if progress is None
        else validate_progress_tracking(progress, rows, evidence_root=path.parent),
        "current_verification": collect_current_verification(path.parent),
        "auxiliary_verification_cache_may_update": True,
        "read_only": True,
    }


CLIENT_LAUNCH_ENVIRONMENT_REMOVALS = ("ELECTRON_RUN_AS_NODE",)
CLIENT_LAUNCH_OBSERVATION_SECONDS = 1.0
PROJECT_MAP_MAXIMUM_ENTRIES = 1500
PROJECT_MAP_MAXIMUM_DEPTH = 8
PROJECT_MAP_MAXIMUM_ELAPSED_MS = 1200
PROJECT_MAP_EXCLUDED_NAMES = frozenset(
    {
        ".git",
        ".hg",
        ".svn",
        ".mypy_cache",
        ".pytest_cache",
        ".ruff_cache",
        ".tox",
        ".venv",
        "__pycache__",
        "build",
        "dist",
        "node_modules",
        "out",
        "target",
        "vendor",
        "venv",
    }
)
PROJECT_MAP_EXCLUSION_POLICY = "anisguard_project_map_v1"

REPOSITORY_MEMORY_FILES = {
    "core": "core_memory.md",
    "episodic": "episodic_memory.md",
    "archival": "archival_memory.md",
}
GLOBAL_MEMORY_FILES = {
    "core": "global_core.md",
    "episodic": "global_episodic.md",
    "archival": "global_archival.md",
}

ANISGUARD_SURFACES = {
    "AGENTS.md": "repository_instructions",
    ".agents/shield_config.json": "repository_configuration",
    ".agents/mcp_config.json": "antigravity_client_binding",
    ".codex/config.toml": "codex_client_binding",
    ".vscode/mcp.json": "vscode_client_binding",
    ".mcp.json": "portable_client_binding",
    ".agents/memory/core_memory.md": "repository_core_memory",
    ".agents/memory/episodic_memory.md": "repository_episodic_memory",
    ".agents/memory/archival_memory.md": "repository_archival_memory",
    ".agents/working/working-set-v1.json": "working_frontier",
    ".agents/anisguard-hela-state-v2.txt": "hela_association_state",
}


class GuidedJourneyError(ValueError):
    """Raised when a journey request violates its exact-scope contract."""


def _timestamp() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def canonical_repository(value: Any) -> Path:
    if not isinstance(value, (str, os.PathLike)) or not str(value).strip():
        raise GuidedJourneyError("repo_scope must be an existing directory")
    try:
        path = Path(value).expanduser().resolve(strict=True)
    except OSError as exc:
        raise GuidedJourneyError("repo_scope must be an existing directory") from exc
    if not path.is_dir():
        raise GuidedJourneyError("repo_scope must be an existing directory")
    return path


def _bounded_integer(value: Any, default: int, maximum: int, field: str) -> int:
    if value is None:
        return default
    if isinstance(value, bool):
        raise GuidedJourneyError(f"{field} must be a positive integer")
    try:
        parsed = int(value)
    except (TypeError, ValueError) as exc:
        raise GuidedJourneyError(f"{field} must be a positive integer") from exc
    if parsed < 1 or parsed > maximum:
        raise GuidedJourneyError(f"{field} must be from 1 to {maximum}")
    return parsed


def _git_states(repo: Path) -> tuple[dict[str, str], dict[str, Any]]:
    executable = shutil.which("git")
    if executable is None or not (repo / ".git").exists():
        return {}, {
            "state": "unavailable",
            "reason": "git_not_found_or_repository_has_no_git_metadata",
        }
    try:
        completed = subprocess.run(
            [
                executable,
                "status",
                "--porcelain=v1",
                "-z",
                "--ignored=matching",
                "--untracked-files=all",
            ],
            cwd=repo,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            timeout=5,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return {}, {"state": "unavailable", "reason": "git_status_failed"}
    if completed.returncode != 0:
        return {}, {
            "state": "unavailable",
            "reason": "git_status_failed",
            "exit_code": completed.returncode,
        }
    states: dict[str, str] = {}
    for record in completed.stdout.split(b"\0"):
        if len(record) < 4:
            continue
        status_code = record[:2].decode("ascii", "replace")
        path = record[3:].decode("utf-8", "surrogateescape").replace("\\", "/")
        states[path] = (
            "ignored"
            if status_code == "!!"
            else "untracked"
            if status_code == "??"
            else "tracked_change"
        )
    return states, {
        "state": "observed",
        "command": (
            "git status --porcelain=v1 -z --ignored=matching --untracked-files=all"
        ),
    }


def _git_state(relative_path: str, states: Mapping[str, str]) -> str:
    direct = states.get(relative_path)
    if direct:
        return direct
    prefix = f"{relative_path.rstrip('/')}/"
    descendants = {state for path, state in states.items() if path.startswith(prefix)}
    if "tracked_change" in descendants:
        return "tracked_change"
    if "untracked" in descendants:
        return "untracked"
    if "ignored" in descendants:
        return "ignored"
    return "clean_or_untracked_parent_unknown"


def _entry_kind(entry: os.DirEntry[str]) -> tuple[str, str]:
    try:
        if entry.is_symlink():
            return "symlink", "skipped_symlink"
        if entry.is_dir(follow_symlinks=False):
            return "directory", "observed"
        if entry.is_file(follow_symlinks=False):
            return "file", "observed"
        mode = entry.stat(follow_symlinks=False).st_mode
        return (
            ("special", "skipped_special")
            if not stat.S_ISREG(mode)
            else ("file", "observed")
        )
    except OSError:
        return "unavailable", "metadata_unreadable"


def _mark_directory_unreadable(
    entries: list[dict[str, Any]], relative_directory: str
) -> None:
    for item in entries:
        if item["path"] == relative_directory:
            item["scan_state"] = "directory_unreadable"
            return


def _queue_project_map_directory(
    item: dict[str, Any],
    path: Path,
    depth: int,
    depth_limit: int,
    excluded: bool,
    queued_directories: list[tuple[Path, int]],
) -> bool:
    if item["kind"] != "directory" or excluded:
        return False
    if depth < depth_limit:
        queued_directories.append((path, depth))
        return False
    item["scan_state"] = "depth_limit_reached"
    return True


def _scan_project_map_directory(
    repo: Path,
    directory: Path,
    parent_depth: int,
    entries: list[dict[str, Any]],
    git_states: Mapping[str, str],
    *,
    entry_limit: int,
    depth_limit: int,
    show_ignored: bool,
) -> tuple[list[tuple[Path, int]], bool, bool]:
    try:
        children = sorted(
            os.scandir(directory),
            key=lambda item: (item.name.casefold(), item.name),
        )
    except OSError:
        relative_directory = directory.relative_to(repo).as_posix() or "."
        _mark_directory_unreadable(entries, relative_directory)
        return [], False, False

    queued_directories: list[tuple[Path, int]] = []
    depth_limit_reached = False
    for child in children:
        if len(entries) >= entry_limit:
            return queued_directories, True, depth_limit_reached
        relative = Path(child.path).relative_to(repo).as_posix()
        excluded = child.name in PROJECT_MAP_EXCLUDED_NAMES or relative.startswith(
            ".codex/recovery/"
        )
        if excluded and not show_ignored:
            continue
        depth = parent_depth + 1
        kind, scan_state = _entry_kind(child)
        if excluded:
            scan_state = "excluded_by_policy"
        item = {
            "id": relative,
            "path": relative,
            "name": child.name,
            "parent": Path(relative).parent.as_posix()
            if Path(relative).parent.as_posix() != "."
            else ".",
            "depth": depth,
            "kind": kind,
            "git_state": _git_state(relative, git_states),
            "scan_state": scan_state,
            "anisguard_surface": ANISGUARD_SURFACES.get(relative),
        }
        entries.append(item)
        depth_limit_reached |= _queue_project_map_directory(
            item,
            Path(child.path),
            depth,
            depth_limit,
            excluded,
            queued_directories,
        )
    return queued_directories, False, depth_limit_reached


def build_project_map(
    repo_scope: Any,
    *,
    maximum_entries: Any = None,
    maximum_depth: Any = None,
    maximum_elapsed_ms: Any = None,
    show_ignored: bool = False,
    clock: Callable[[], float] = time.monotonic,
) -> dict[str, Any]:
    """Return a deterministic, bounded repository tree without reading bodies."""
    repo = canonical_repository(repo_scope)
    entry_limit = _bounded_integer(
        maximum_entries,
        PROJECT_MAP_MAXIMUM_ENTRIES,
        PROJECT_MAP_MAXIMUM_ENTRIES,
        "maximum_entries",
    )
    depth_limit = _bounded_integer(
        maximum_depth,
        PROJECT_MAP_MAXIMUM_DEPTH,
        PROJECT_MAP_MAXIMUM_DEPTH,
        "maximum_depth",
    )
    elapsed_limit = _bounded_integer(
        maximum_elapsed_ms,
        PROJECT_MAP_MAXIMUM_ELAPSED_MS,
        PROJECT_MAP_MAXIMUM_ELAPSED_MS,
        "maximum_elapsed_ms",
    )
    git_states, git_evidence = _git_states(repo)
    started = clock()
    entries: list[dict[str, Any]] = [
        {
            "id": ".",
            "path": ".",
            "name": repo.name,
            "parent": None,
            "depth": 0,
            "kind": "directory",
            "git_state": "repository_root",
            "scan_state": "observed",
            "anisguard_surface": None,
        }
    ]
    pending: list[tuple[Path, int]] = [(repo, 0)]
    truncated = False
    truncation_reason: str | None = None

    while pending:
        if (clock() - started) * 1000 >= elapsed_limit:
            truncated = True
            truncation_reason = "time_limit"
            break
        directory, parent_depth = pending.pop()
        queued_directories, entry_limited, depth_limited = _scan_project_map_directory(
            repo,
            directory,
            parent_depth,
            entries,
            git_states,
            entry_limit=entry_limit,
            depth_limit=depth_limit,
            show_ignored=show_ignored,
        )
        if depth_limited:
            truncated = True
            truncation_reason = truncation_reason or "depth_limit"
        if entry_limited:
            truncated = True
            truncation_reason = "entry_limit"
            break
        pending.extend(reversed(queued_directories))

    elapsed_ms = max(0, round((clock() - started) * 1000, 2))
    return {
        "success": True,
        "schema_version": SCHEMA_VERSION,
        "state": "truncated" if truncated else "complete",
        "repo_scope": str(repo),
        "generated_at": _timestamp(),
        "read_only": True,
        "file_contents_read": False,
        "truncated": truncated,
        "truncation_reason": truncation_reason,
        "scanned_entries": len(entries),
        "maximum_entries": entry_limit,
        "maximum_depth": depth_limit,
        "maximum_elapsed_ms": elapsed_limit,
        "elapsed_ms": elapsed_ms,
        "show_ignored": bool(show_ignored),
        "exclusion_policy": {
            "id": PROJECT_MAP_EXCLUSION_POLICY,
            "names": sorted(PROJECT_MAP_EXCLUDED_NAMES),
            "recovery_subtrees_excluded": True,
        },
        "git_evidence": git_evidence,
        "entries": entries,
    }


def _platform_id() -> str:
    value = platform.system().lower()
    return "windows" if value.startswith("win") else value


def _which_one(names: list[str]) -> str | None:
    for name in names:
        candidate = shutil.which(name)
        if candidate:
            try:
                return str(Path(candidate).resolve(strict=True))
            except OSError:
                continue
    return None


def _file_identity(path: str) -> dict[str, Any]:
    resolved = Path(path).resolve(strict=True)
    if not resolved.is_file():
        raise GuidedJourneyError("resolved launch executable is not a regular file")
    observed = resolved.stat()
    return {
        "path": str(resolved),
        "device": observed.st_dev,
        "inode": observed.st_ino,
        "size": observed.st_size,
        "mtime_ns": observed.st_mtime_ns,
    }


def _terminal_argv(
    executable: str, repo: Path, nested: list[str] | None = None
) -> list[str]:
    name = Path(executable).name.casefold()
    if name in {"gnome-terminal", "gnome-terminal.real"}:
        argv = [executable, f"--working-directory={repo}"]
        return [*argv, "--", *(nested or [])] if nested else argv
    if name in {"konsole"}:
        argv = [executable, "--workdir", str(repo)]
        return [*argv, "-e", *(nested or [])] if nested else argv
    if name in {"xfce4-terminal"}:
        argv = [executable, "--working-directory", str(repo)]
        return [*argv, "--command", shlex.join(nested)] if nested else argv
    if name in {"wt", "wt.exe", "windows terminal", "windowsterminal.exe"}:
        return [executable, "-d", str(repo), *(nested or [])]
    return [executable, "-e", *(nested or [])] if nested else [executable]


def _terminal_executable(system: str) -> str | None:
    if system == "windows":
        return _which_one(["wt.exe", "WindowsTerminal.exe"])
    if system == "darwin":
        return None
    return _which_one(
        [
            "x-terminal-emulator",
            "gnome-terminal",
            "konsole",
            "xfce4-terminal",
            "xterm",
        ]
    )


def _client_definition(client_id: str) -> dict[str, Any] | None:
    contract = client_capability.load_contract()
    return next(
        (client for client in contract["clients"] if client["id"] == client_id),
        None,
    )


def _resolve_terminal_launch(repo: Path, system: str) -> dict[str, Any]:
    terminal = _terminal_executable(system)
    if terminal is None:
        raise GuidedJourneyError("No supported terminal executable was observed")
    return {
        "label": "Terminal",
        "argv": _terminal_argv(terminal, repo),
        "executables": [_file_identity(terminal)],
        "adapter": "terminal_working_directory",
    }


def _resolve_direct_client_launch(
    repo: Path, definition: Mapping[str, Any], names: list[str], extra_argv: list[str]
) -> dict[str, Any]:
    executable = _which_one(names)
    if executable is None:
        raise GuidedJourneyError(f"{definition['label']} executable was not observed")
    return {
        "label": definition["label"],
        "argv": [executable, *extra_argv, str(repo)],
        "executables": [_file_identity(executable)],
        "adapter": "direct_workspace_argument",
    }


def _resolve_codex_launch(
    repo: Path, system: str, definition: Mapping[str, Any]
) -> dict[str, Any]:
    codex = _which_one(["codex", "codex.exe"])
    terminal = _terminal_executable(system)
    if codex is None:
        raise GuidedJourneyError("Codex executable was not observed")
    if terminal is None:
        raise GuidedJourneyError(
            "Codex is installed, but no supported interactive terminal was observed"
        )
    return {
        "label": definition["label"],
        "argv": _terminal_argv(terminal, repo, [codex]),
        "executables": [_file_identity(terminal), _file_identity(codex)],
        "adapter": "interactive_terminal_client",
    }


def _resolve_launch(client_id: str, repo: Path, system: str) -> dict[str, Any]:
    if client_id == "terminal":
        return _resolve_terminal_launch(repo, system)
    definition = _client_definition(client_id)
    if definition is None or not definition.get("advertised"):
        raise GuidedJourneyError("Client is unsupported or not advertised by AnisGuard")
    if client_id == "antigravity":
        return _resolve_direct_client_launch(
            repo, definition, ["antigravity", "antigravity.exe"], []
        )
    if client_id == "vscode_copilot":
        return _resolve_direct_client_launch(
            repo, definition, ["code", "Code.exe"], ["--new-window"]
        )
    if client_id == "codex":
        return _resolve_codex_launch(repo, system, definition)
    raise GuidedJourneyError("Client has no approved no-shell launch adapter")


def available_launch_options(
    repo_scope: Any, capability_report: Mapping[str, Any]
) -> list[dict[str, Any]]:
    """Return installed launchable options without starting or configuring them."""
    repo = canonical_repository(repo_scope)
    system = _platform_id()
    options: list[dict[str, Any]] = []
    for client in capability_report.get("clients", []):
        if (
            not client.get("advertised")
            or client.get("version", {}).get("state") != "observed"
        ):
            continue
        try:
            resolved = _resolve_launch(str(client["id"]), repo, system)
        except GuidedJourneyError:
            continue
        options.append(
            {
                "id": client["id"],
                "label": client["label"],
                "version": client["version"].get("current_version"),
                "adapter": resolved["adapter"],
                "restart_instruction": (
                    "Open a fresh workspace, refresh AnisGuard tools, then "
                    "verify the exact scope."
                ),
            }
        )
    try:
        terminal = _resolve_launch("terminal", repo, system)
    except GuidedJourneyError:
        terminal = None
    if terminal:
        options.append(
            {
                "id": "terminal",
                "label": "Terminal",
                "version": None,
                "adapter": terminal["adapter"],
                "restart_instruction": (
                    "Start the supported client from this exact working directory."
                ),
            }
        )
    return options


def _display_command(argv: list[str], system: str) -> str:
    if system == "windows":
        return subprocess.list2cmdline(argv)
    display_argv = ["env"]
    for name in CLIENT_LAUNCH_ENVIRONMENT_REMOVALS:
        display_argv.extend(["-u", name])
    return shlex.join([*display_argv, *argv])


def _preview_id(payload: Mapping[str, Any]) -> str:
    canonical = json.dumps(
        payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")
    ).encode("utf-8")
    return "client-launch-" + hashlib.sha256(canonical).hexdigest()[:24]


def build_client_launch_preview(
    repo_scope: Any,
    client_id: Any,
    *,
    system: str | None = None,
    capability_report: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """Build a no-shell, no-write launch preview for one exact repository."""
    repo = canonical_repository(repo_scope)
    if not isinstance(client_id, str) or not client_id.strip():
        raise GuidedJourneyError("client_id must name a supported client")
    normalized_id = client_id.strip()
    host = (system or _platform_id()).lower()
    try:
        resolved = _resolve_launch(normalized_id, repo, host)
    except GuidedJourneyError as exc:
        return {
            "success": True,
            "schema_version": SCHEMA_VERSION,
            "action": "client_launch_preview",
            "available": False,
            "client_id": normalized_id,
            "repo_scope": str(repo),
            "platform": host,
            "reason": str(exc),
            "installation_guidance": (
                "Install the client from its official source or add its executable "
                "to PATH, then refresh. AnisGuard made no installation or config "
                "change."
            ),
            "mutation_performed": False,
        }

    report = dict(capability_report or client_capability.build_report(repo))
    evidence = next(
        (item for item in report.get("clients", []) if item.get("id") == normalized_id),
        None,
    )
    if normalized_id == "terminal":
        evidence = {
            "configured": {"state": "not_applicable"},
            "process_observed": {"state": "not_tested"},
            "protocol_responsive": {"state": "not_applicable"},
            "client_loaded": {"state": "not_applicable"},
            "behavior_accepted": {"state": "not_tested"},
            "version": {"state": "not_probed"},
        }
    preview_basis = {
        "schema_version": SCHEMA_VERSION,
        "action": "client_launch",
        "client_id": normalized_id,
        "client_label": resolved["label"],
        "repo_scope": str(repo),
        "working_directory": str(repo),
        "platform": host,
        "adapter": resolved["adapter"],
        "argv": resolved["argv"],
        "display_command": _display_command(resolved["argv"], host),
        "resolved_executables": resolved["executables"],
        "environment_additions": [],
        "environment_removals": list(CLIENT_LAUNCH_ENVIRONMENT_REMOVALS),
        "process_observation_seconds": CLIENT_LAUNCH_OBSERVATION_SECONDS,
        "configuration": evidence.get("configured")
        if evidence
        else {"state": "unknown"},
        "version": evidence.get("version") if evidence else {"state": "unknown"},
        "evidence_ladder": {
            "configured": (evidence or {}).get("configured", {"state": "unknown"}),
            "process_observed": (evidence or {}).get(
                "process_observed", {"state": "not_tested"}
            ),
            "protocol_responsive": (evidence or {}).get(
                "protocol_responsive", {"state": "not_tested"}
            ),
            "client_loaded": (evidence or {}).get(
                "client_loaded", {"state": "not_tested"}
            ),
            "behavior_accepted": (evidence or {}).get(
                "behavior_accepted", {"state": "not_tested"}
            ),
            "restart_persistent": {"state": "not_tested"},
        },
        "build_package_provenance": report.get(
            "build_package_provenance", {"package_state": "not_tested"}
        ),
        "shell": False,
        "confirmation_required": True,
        "mutation_performed": False,
    }
    return {
        "success": True,
        "available": True,
        "preview_id": _preview_id(preview_basis),
        "generated_at": _timestamp(),
        **preview_basis,
    }


def _validated_launch_argv(preview: Mapping[str, Any]) -> tuple[list[str], list[str]]:
    """Recheck the executable and bounded launch fields captured by a preview."""
    for expected in preview.get("resolved_executables", []):
        if not isinstance(expected, Mapping) or _file_identity(
            str(expected.get("path"))
        ) != dict(expected):
            raise GuidedJourneyError(
                "Launch executable identity changed; refresh preview"
            )
    argv = preview.get("argv")
    if (
        not isinstance(argv, list)
        or not argv
        or not all(isinstance(v, str) for v in argv)
    ):
        raise GuidedJourneyError("Launch preview argv is invalid")
    environment_removals = preview.get("environment_removals")
    if environment_removals != list(CLIENT_LAUNCH_ENVIRONMENT_REMOVALS):
        raise GuidedJourneyError(
            "Launch preview environment removals changed; refresh preview"
        )
    observation_seconds = preview.get("process_observation_seconds")
    if (
        isinstance(observation_seconds, bool)
        or observation_seconds != CLIENT_LAUNCH_OBSERVATION_SECONDS
    ):
        raise GuidedJourneyError(
            "Launch preview observation window changed; refresh preview"
        )
    return argv, environment_removals


def _launch_options(
    repo: Path, preview: Mapping[str, Any], environment_removals: list[str]
) -> dict[str, Any]:
    """Build the no-shell child options after the preview has been validated."""
    launch_environment = os.environ.copy()
    for name in environment_removals:
        launch_environment.pop(name, None)
    options: dict[str, Any] = {
        "cwd": str(repo),
        "stdin": subprocess.DEVNULL,
        "stdout": subprocess.DEVNULL,
        "stderr": subprocess.DEVNULL,
        "shell": False,
        "env": launch_environment,
    }
    if preview.get("platform") == "windows":
        options["creationflags"] = getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
    else:
        options["start_new_session"] = True
    return options


def launch_client(
    preview: Mapping[str, Any],
    acknowledgement: Any,
    *,
    popen: Callable[..., Any] = subprocess.Popen,
    sleeper: Callable[[float], None] = time.sleep,
) -> dict[str, Any]:
    """Launch one stored preview after identity, scope, and acknowledgement checks."""
    if not isinstance(preview, Mapping) or preview.get("available") is not True:
        raise GuidedJourneyError("A launch-ready preview is required")
    if acknowledgement != preview.get("preview_id"):
        raise GuidedJourneyError("Exact preview acknowledgement is required")
    repo = canonical_repository(preview.get("repo_scope"))
    if str(repo) != preview.get("working_directory"):
        raise GuidedJourneyError(
            "Launch preview working directory no longer matches scope"
        )
    argv, environment_removals = _validated_launch_argv(preview)
    options = _launch_options(repo, preview, environment_removals)
    try:
        process = popen(argv, **options)
    except OSError as exc:
        raise GuidedJourneyError(f"Client launch failed: {exc}") from exc
    sleeper(CLIENT_LAUNCH_OBSERVATION_SECONDS)
    exit_code = process.poll()
    observed = exit_code is None
    return {
        "success": True,
        "schema_version": SCHEMA_VERSION,
        "action": "client_launch",
        "preview_id": preview["preview_id"],
        "client_id": preview["client_id"],
        "repo_scope": str(repo),
        "launch_requested": True,
        "process_observed": observed,
        "pid": process.pid if observed else None,
        "process_exit_code": exit_code,
        "evidence_ladder": {
            "process_observed": "observed_running" if observed else "not_observed",
            "protocol_responsive": "not_tested",
            "client_loaded": "not_tested_requires_fresh_client",
            "behavior_accepted": "not_tested",
            "restart_persistent": "not_tested",
        },
        "message": (
            "Client remained open; verifying the AnisGuard connection is still "
            "required."
            if observed
            else "Client launch process exited during the observation window."
        ),
    }


def _file_observation(path: Path, *, reader: str, writer: str) -> dict[str, Any]:
    if path.is_symlink():
        return {
            "path": str(path),
            "state": "symlink_refused",
            "reader": reader,
            "writer": writer,
        }
    try:
        observed = path.stat()
    except FileNotFoundError:
        return {
            "path": str(path),
            "state": "missing",
            "reader": reader,
            "writer": writer,
        }
    except OSError:
        return {
            "path": str(path),
            "state": "unreadable",
            "reader": reader,
            "writer": writer,
        }
    return {
        "path": str(path),
        "state": "observed" if path.is_file() else "unexpected_kind",
        "bytes": observed.st_size,
        "modified_at": datetime.fromtimestamp(observed.st_mtime, timezone.utc)
        .isoformat()
        .replace("+00:00", "Z"),
        "reader": reader,
        "writer": writer,
    }


def _memory_health(repo: Path, state_root: Path) -> dict[str, Any]:
    repository_root = repo / ".agents" / "memory"
    global_root = state_root / "memory" / "global"
    repository = {
        tier: _file_observation(
            repository_root / filename,
            reader="gem-core and native MCP",
            writer="reviewed repository lifecycle",
        )
        for tier, filename in REPOSITORY_MEMORY_FILES.items()
    }
    shared_global = {
        tier: _file_observation(
            global_root / filename,
            reader="typed global-context native MCP path",
            writer="reviewed global lifecycle",
        )
        for tier, filename in GLOBAL_MEMORY_FILES.items()
    }
    return {
        "repository": repository,
        "shared_global": shared_global,
        "repository_tiers_observed": sum(
            item["state"] == "observed" for item in repository.values()
        ),
        "shared_global_tiers_observed": sum(
            item["state"] == "observed" for item in shared_global.values()
        ),
        "expected_tiers_each": 3,
    }


def _continuity_health(repo: Path, home: Path) -> dict[str, Any]:
    discovery = conversation_insights.discover_conversations(
        repo,
        codex_sessions_root=home / ".codex" / "sessions",
        antigravity_root=home / ".gemini" / "antigravity",
    )
    newest: dict[str, str | None] = {"codex": None, "antigravity": None}
    for source in discovery["sources"]:
        client = source["client"]
        stamp = source.get("modified_at")
        if stamp and (newest[client] is None or stamp > newest[client]):
            newest[client] = stamp
    return {
        "state": "sources_available"
        if discovery["source_count"]
        else "no_sources_found",
        "source_count": discovery["source_count"],
        "source_count_by_client": discovery["source_count_by_client"],
        "newest_by_client": newest,
        "truncated": discovery["truncated"],
        "source_content_read": False,
        "selected_section_count": None,
        "packet_bytes": None,
        "sample_state": "not_sampled_in_health_refresh",
    }


def _local_rag_observation(state_root: Path) -> dict[str, Any]:
    result = {
        "queries": 0,
        "uncompressed_bytes": 0,
        "compressed_bytes": 0,
        "compression_delta_estimated_tokens": 0,
        "state": "no_recorded_local_queries",
    }
    path = state_root / "rag_telemetry.json"
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        result.update(
            queries=int(data.get("total_queries", 0)),
            uncompressed_bytes=int(data.get("total_uncompressed_bytes", 0)),
            compressed_bytes=int(data.get("total_compressed_bytes", 0)),
            compression_delta_estimated_tokens=int(data.get("total_saved_tokens", 0)),
            state="local_aggregate_not_provider_usage",
        )
    except (FileNotFoundError, OSError, ValueError, TypeError, json.JSONDecodeError):
        pass
    return result


def build_health_report(
    repo_scope: Any,
    *,
    base_dir: str | os.PathLike[str],
    state_root: str | os.PathLike[str],
    home: str | os.PathLike[str] | None = None,
    config: Mapping[str, Any] | None = None,
    selection_source: str = "guided_workspace_input",
) -> dict[str, Any]:
    """Compose current consumers without flattening or upgrading evidence states."""
    repo = canonical_repository(repo_scope)
    base = Path(base_dir).resolve()
    state = Path(state_root).resolve()
    home_path = Path(home).expanduser().resolve() if home else Path.home().resolve()
    saved = dict(config or {})
    workflow_contract = workflow_profiles.load_workflow_contract(base)
    resolved, preference_source = workflow_profiles.saved_workflow_preference(
        saved, workflow_contract
    )
    try:
        evidence_percent = int(
            saved.get(
                "slider-context",
                workflow_contract["evidence_packet"]["default_percent"],
            )
        )
    except (TypeError, ValueError):
        evidence_percent = int(workflow_contract["evidence_packet"]["default_percent"])
    evidence_percent = max(0, min(100, evidence_percent))
    packet_profile = next(
        profile
        for profile in workflow_contract["evidence_packet"]["profiles"]
        if int(profile["range_min"]) <= evidence_percent <= int(profile["range_max"])
    )
    client_report = client_capability.build_report(repo, home=home_path)
    continuity = _continuity_health(repo, home_path)
    memory = _memory_health(repo, state)
    frontier = working_set.inspect_working_set(repo)
    frontier_summary = {
        key: frontier.get(key)
        for key in (
            "success",
            "state",
            "stored_status",
            "effective_expired",
            "state_hash",
            "serialized_bytes",
            "lock_present",
            "recovery_required",
            "canonical_alignment",
        )
        if key in frontier
    }
    if frontier.get("working_set"):
        document = frontier["working_set"]
        frontier_summary.update(
            working_set_id=document.get("working_set_id"),
            updated_at=document.get("updated_at"),
            expires_at=document.get("expires_at"),
        )
    auxiliary = {
        "working_frontier": frontier_summary,
        "project_patterns": _file_observation(
            repo / ".agents" / "memory" / "project_patterns.md",
            reader="native retrieval and reviewed lifecycle",
            writer="reviewed project-pattern promotion",
        ),
        "pattern_archive": _file_observation(
            repo / ".agents" / "memory" / "pattern_archive.md",
            reader="native archival retrieval",
            writer="reviewed project-pattern lifecycle",
        ),
        "hela": _file_observation(
            repo / ".agents" / "anisguard-hela-state-v2.txt",
            reader="gem-core associated retrieval",
            writer="native HeLa learn process",
        ),
    }
    context_estimate = estimate_repository_context(
        repo, context_percent=evidence_percent
    )
    observed_client_context = audit_codex_session_context.workspace_context_accounting(
        repo, home=home_path
    )
    attention: list[dict[str, str]] = []
    if frontier_summary.get("recovery_required"):
        attention.append(
            {
                "id": "working_frontier_recovery",
                "severity": "requires_separately_previewed_mutation",
                "message": "The working frontier has an unresolved transaction lock.",
            }
        )
    elif frontier_summary.get("effective_expired"):
        attention.append(
            {
                "id": "working_frontier_expired",
                "severity": "informational",
                "message": (
                    "The working frontier is expired; refresh or preview an update "
                    "separately."
                ),
            }
        )
    elif (
        frontier_summary.get("canonical_alignment", {}).get("frontier_guidance_usable")
        is False
    ):
        alignment = frontier_summary["canonical_alignment"]
        attention.append(
            {
                "id": "working_frontier_contradictory_stale",
                "severity": "warning",
                "message": alignment.get(
                    "reason",
                    "The working frontier conflicts with the canonical task ledger.",
                ),
            }
        )
    if memory["repository_tiers_observed"] < memory["expected_tiers_each"]:
        attention.append(
            {
                "id": "repository_memory_incomplete",
                "severity": "informational",
                "message": "Fewer than three repository memory tiers were observed.",
            }
        )
    if client_report["build_package_provenance"].get("package_verified") is not True:
        attention.append(
            {
                "id": "package_evidence_not_tested",
                "severity": "informational",
                "message": "This refresh did not build or verify a release package.",
            }
        )
    return {
        "success": True,
        "schema_version": SCHEMA_VERSION,
        "generated_at": _timestamp(),
        "read_only": True,
        "background_monitor": False,
        "workspace": {
            "requested_path": str(repo_scope),
            "canonical_path": str(repo),
            "selection_source": selection_source,
            "scan_truncation": "not_applicable_exact_repository",
            "foreign_scope_refusal": "not_tested_requires_native_protocol_probe",
        },
        "client_evidence": {
            "evidence_ladder": client_report["evidence_ladder"],
            "clients": client_report["clients"],
            "build_package_provenance": client_report["build_package_provenance"],
            "fresh_client_acceptance_task": client_report[
                "fresh_client_acceptance_task"
            ],
            "restart_persistence": "not_tested",
            "launch_options": available_launch_options(repo, client_report),
        },
        "continuity": continuity,
        "memory": memory,
        "auxiliary": auxiliary,
        "retrieval_controls": {
            "preference_source": preference_source,
            "workflow": resolved,
            "evidence_allowance": {
                "percent": evidence_percent,
                "profile": packet_profile,
                "calibration_status": workflow_contract["evidence_packet"][
                    "calibration_status"
                ],
            },
            "restart_need": "required_after_deploy_for_hela_process_change",
        },
        "context_accounting": {
            "local_estimate": context_estimate,
            "local_retrieval_aggregate": _local_rag_observation(state),
            **observed_client_context,
        },
        "attention": attention,
        "claim_boundary": (
            "Configured, process-observed, protocol-responsive, client-loaded, "
            "package, behavior, and restart evidence remain separate."
        ),
    }


WORK_PLAN_RELATIVE = Path(".agents") / "working" / "work-plan-v1.json"
WORK_PLAN_STATUSES = ("todo", "in_progress", "done", "blocked")
WORK_PLAN_PRIORITIES = ("low", "normal", "high")
WORK_PLAN_MAX_ITEMS = 200
_WORK_PLAN_SYSTEM_ROOTS = frozenset(
    {
        "bin",
        "boot",
        "dev",
        "etc",
        "lib",
        "lib64",
        "proc",
        "root",
        "run",
        "sbin",
        "sys",
        "usr",
        "var",
    }
)


def _resolve_work_plan_repo(repo_scope: str | Path) -> Path:
    raw = str(repo_scope or "").strip()
    if not raw:
        raise ValueError("Choose a project folder to store a Work Plan.")
    path = Path(raw).expanduser()
    if not path.is_absolute() or not path.is_dir():
        raise ValueError("Work Plan requires an existing project directory.")
    resolved = path.resolve()
    home = Path(os.environ.get("ANISGUARD_USER_HOME", str(Path.home()))).resolve()
    if resolved == home or resolved == resolved.parent:
        raise ValueError(
            "Work Plan requires a specific project repository, not your home or root folder."
        )
    if resolved.parent == Path("/") and resolved.name in _WORK_PLAN_SYSTEM_ROOTS:
        raise ValueError("Work Plan refuses system directories.")
    return resolved


def _work_plan_file(repo: Path) -> Path:
    target = repo / WORK_PLAN_RELATIVE
    for ancestor in (repo / ".agents", repo / ".agents" / "working", target):
        if ancestor.is_symlink():
            raise ValueError(f"Refusing symlink inside Work Plan path: {ancestor.name}")
    return target


def _normalize_work_plan_item(raw: Any) -> dict[str, Any] | None:
    if not isinstance(raw, dict):
        return None
    item_id = str(raw.get("id") or "").strip()
    title = str(raw.get("title") or "").strip()[:160]
    if not item_id or not title:
        return None
    status = str(raw.get("status") or "todo").strip()
    if status not in WORK_PLAN_STATUSES:
        status = "todo"
    priority = str(raw.get("priority") or "normal").strip()
    if priority not in WORK_PLAN_PRIORITIES:
        priority = "normal"
    return {
        "id": item_id,
        "title": title,
        "notes": str(raw.get("notes") or "").strip()[:1000],
        "status": status,
        "priority": priority,
        "created_at": str(raw.get("created_at") or _timestamp()),
        "updated_at": str(raw.get("updated_at") or _timestamp()),
    }


def _read_work_plan_items(repo: Path) -> list[dict[str, Any]]:
    path = _work_plan_file(repo)
    if not path.exists():
        return []
    if path.stat().st_size > 512 * 1024:
        raise ValueError("Project Work Plan file exceeds its 512 KiB safety limit.")
    data = json.loads(path.read_text(encoding="utf-8"))
    raw_items = data.get("items") if isinstance(data, dict) else None
    if not isinstance(raw_items, list):
        return []
    items = []
    for entry in raw_items[:WORK_PLAN_MAX_ITEMS]:
        clean = _normalize_work_plan_item(entry)
        if clean is not None:
            items.append(clean)
    return items


def _write_work_plan_items(repo: Path, items: list[dict[str, Any]]) -> None:
    path = _work_plan_file(repo)
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "schema_version": 1,
        "repo_scope": str(repo),
        "updated_at": _timestamp(),
        "items": items[:WORK_PLAN_MAX_ITEMS],
    }
    encoded = (json.dumps(payload, indent=2) + "\n").encode("utf-8")
    fd, tmp_name = tempfile.mkstemp(
        prefix=".work-plan-", suffix=".tmp", dir=path.parent
    )
    try:
        os.fchmod(fd, 0o600)
        with os.fdopen(fd, "wb") as handle:
            handle.write(encoded)
        os.replace(tmp_name, path)
    except OSError:
        if os.path.exists(tmp_name):
            os.unlink(tmp_name)
        raise


def _work_plan_response(repo: Path, items: list[dict[str, Any]]) -> dict[str, Any]:
    return {
        "success": True,
        "supported": True,
        "repo_scope": str(repo),
        "storage_path": str(WORK_PLAN_RELATIVE).replace("\\", "/"),
        "git_ignored": True,
        "items": items,
        "counts": {
            "total": len(items),
            "todo": sum(i["status"] == "todo" for i in items),
            "in_progress": sum(i["status"] == "in_progress" for i in items),
            "done": sum(i["status"] == "done" for i in items),
            "blocked": sum(i["status"] == "blocked" for i in items),
        },
    }


def load_project_work_plan(repo_scope: str | Path) -> dict[str, Any]:
    """Load the active project's local non-git Work Plan (.agents/working/work-plan-v1.json)."""
    repo = _resolve_work_plan_repo(repo_scope)
    return _work_plan_response(repo, _read_work_plan_items(repo))


def _next_work_plan_id(items: list[dict[str, Any]]) -> str:
    highest = 0
    for item in items:
        match = re.fullmatch(r"WP-(\d+)", str(item.get("id") or ""))
        if match:
            highest = max(highest, int(match.group(1)))
    return f"WP-{highest + 1:03d}"


def _apply_work_plan_update(item: dict[str, Any], payload: dict[str, Any]) -> None:
    if "title" in payload:
        title = str(payload.get("title") or "").strip()[:160]
        if not title:
            raise ValueError("Task title cannot be empty.")
        item["title"] = title
    if "notes" in payload:
        item["notes"] = str(payload.get("notes") or "").strip()[:1000]
    if "status" in payload:
        status = str(payload.get("status") or "").strip()
        if status not in WORK_PLAN_STATUSES:
            raise ValueError(f"Unsupported task status: {status}")
        item["status"] = status
    if "priority" in payload:
        priority = str(payload.get("priority") or "").strip()
        if priority not in WORK_PLAN_PRIORITIES:
            raise ValueError(f"Unsupported task priority: {priority}")
        item["priority"] = priority
    item["updated_at"] = _timestamp()


def _add_work_plan_item(items: list[dict[str, Any]], payload: dict[str, Any]) -> None:
    if len(items) >= WORK_PLAN_MAX_ITEMS:
        raise ValueError(f"Work Plan limit reached ({WORK_PLAN_MAX_ITEMS} items).")
    title = str(payload.get("title") or "").strip()[:160]
    if not title:
        raise ValueError("Enter a short task title before adding.")
    status = str(payload.get("status") or "todo").strip()
    if status not in WORK_PLAN_STATUSES:
        raise ValueError(f"Unsupported task status: {status}")
    priority = str(payload.get("priority") or "normal").strip()
    if priority not in WORK_PLAN_PRIORITIES:
        raise ValueError(f"Unsupported task priority: {priority}")
    now = _timestamp()
    items.append(
        {
            "id": _next_work_plan_id(items),
            "title": title,
            "notes": str(payload.get("notes") or "").strip()[:1000],
            "status": status,
            "priority": priority,
            "created_at": now,
            "updated_at": now,
        }
    )


def mutate_project_work_plan(
    repo_scope: str | Path, action: str, payload: dict[str, Any]
) -> dict[str, Any]:
    """Add, update, or delete one task in the repository's non-git Work Plan."""
    repo = _resolve_work_plan_repo(repo_scope)
    items = _read_work_plan_items(repo)
    if action == "add":
        _add_work_plan_item(items, payload)
    elif action == "update":
        target_id = str(payload.get("id") or "").strip()
        target = next((item for item in items if item["id"] == target_id), None)
        if target is None:
            raise ValueError(f"Work Plan task not found: {target_id}")
        _apply_work_plan_update(target, payload)
    elif action == "delete":
        target_id = str(payload.get("id") or "").strip()
        before = len(items)
        items = [item for item in items if item["id"] != target_id]
        if len(items) == before:
            raise ValueError(f"Work Plan task not found: {target_id}")
    else:
        raise ValueError(f"Unknown Work Plan action: {action}")
    _write_work_plan_items(repo, items)
    return _work_plan_response(repo, items)
