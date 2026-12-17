"""Versioned, privacy-safe relevance gold-set contract for AnisGuard."""

from __future__ import annotations

import json
from collections import Counter
from pathlib import Path
from typing import Any, Mapping

from anisguard.paths import REPO_ROOT as ROOT

DEFAULT_GOLD_PATH = ROOT / "evaluation" / "relevance_gold_v1.json"
DEFAULT_REAL_TASK_REPLAY_PATH = ROOT / "evaluation" / "real_task_replays_v1.json"
ALLOWED_EXECUTION_STAGES = {
    "native_query",
    "query_decomposition",
    "evidence_gap_plan",
    "native_probe",
    "controller_contract_only",
}
REQUIRED_PRIVACY_FLAGS = {
    "synthetic_only": True,
    "raw_chats_included": False,
    "credentials_included": False,
    "repository_source_copied": False,
    "aggregate_reports_only": True,
}
REQUIRED_BOUNDARIES = {
    "workflow_profile_is_baseline_envelope": True,
    "evidence_allowance_is_quantity_not_relevance": True,
    "current_turn_may_override_reviewed_preferences": True,
    "repository_authority_beats_personal_preference": True,
    "automatic_personalization_implemented": False,
    "automatic_memory_promotion": False,
    "psychological_profile_inference": False,
}
REQUIRED_REPLAY_VARIANTS = {
    "no_anisguard_baseline",
    "minimal",
    "focused",
    "balanced",
    "exploratory",
    "research",
}
REQUIRED_REPLAY_METRICS = {
    "task_success",
    "relevant_questions",
    "evidence_recall",
    "unsupported_claims",
    "repeated_loops",
    "local_context_bytes",
    "tool_calls",
    "wall_latency_ms",
    "developer_preference",
}
REQUIRED_REPLAY_PRIVACY_FLAGS = {
    "review_required": True,
    "raw_chats_stored": False,
    "raw_prompts_stored": False,
    "raw_responses_stored": False,
    "source_bodies_stored": False,
    "credentials_stored": False,
    "free_text_preference_rationale_stored": False,
    "aggregate_results_only": True,
    "cross_repository_join_automatic": False,
}
FORBIDDEN_REPLAY_KEYS = {
    "raw_chat",
    "raw_chats",
    "prompt",
    "raw_prompt",
    "response",
    "raw_response",
    "source_body",
    "source_bodies",
    "credentials",
    "reasoning",
    "preference_rationale",
}
REPLAY_METRIC_STATES = {"observed", "unavailable"}
DEVELOPER_PREFERENCE_VALUES = {"avoid", "neutral", "prefer"}
REPLAY_REVIEW_STATES = {"reviewed", "instrumentation_reviewed"}


class RelevanceGoldError(ValueError):
    """Raised when the versioned relevance suite violates its contract."""


def _non_empty_text(value: Any, field: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise RelevanceGoldError(f"{field} must be non-empty text")
    return value.strip()


def _string_list(value: Any, field: str, *, allow_empty: bool = False) -> list[str]:
    if not isinstance(value, list) or any(
        not isinstance(item, str) or not item.strip() for item in value
    ):
        raise RelevanceGoldError(f"{field} must be a string list")
    if not allow_empty and not value:
        raise RelevanceGoldError(f"{field} must not be empty")
    if len(value) != len(set(value)):
        raise RelevanceGoldError(f"{field} must not contain duplicates")
    return value


def _validate_relative_path(value: str, field: str) -> str:
    path = Path(value)
    if path.is_absolute() or not path.parts or ".." in path.parts:
        raise RelevanceGoldError(f"{field} must stay inside the synthetic repository")
    return path.as_posix()


def _validate_task_expectations(
    task: Mapping[str, Any], facets: set[str], task_id: str
) -> list[str]:
    expected = task.get("expected")
    if not isinstance(expected, Mapping):
        raise RelevanceGoldError(f"{task_id}.expected must be an object")
    required = _string_list(
        expected.get("required_paths"),
        f"{task_id}.expected.required_paths",
        allow_empty=True,
    )
    forbidden = _string_list(
        expected.get("forbidden_paths"),
        f"{task_id}.expected.forbidden_paths",
        allow_empty=True,
    )
    required = [
        _validate_relative_path(path, f"{task_id}.expected.required_paths")
        for path in required
    ]
    forbidden = [
        _validate_relative_path(path, f"{task_id}.expected.forbidden_paths")
        for path in forbidden
    ]
    if set(required) & set(forbidden):
        raise RelevanceGoldError(f"{task_id} cannot require and forbid the same path")
    required_content = _string_list(
        expected.get("required_content", []),
        f"{task_id}.expected.required_content",
        allow_empty=True,
    )
    forbidden_content = _string_list(
        expected.get("forbidden_content", []),
        f"{task_id}.expected.forbidden_content",
        allow_empty=True,
    )
    if set(required_content) & set(forbidden_content):
        raise RelevanceGoldError(
            f"{task_id} cannot require and forbid the same content"
        )
    task_facets = set(
        _string_list(
            expected.get("required_facets"),
            f"{task_id}.expected.required_facets",
        )
    )
    if unknown := task_facets - facets:
        raise RelevanceGoldError(
            f"{task_id} uses unknown relevance facets: {sorted(unknown)}"
        )
    return required


def _validate_native_query_task(
    task: Mapping[str, Any], task_id: str, required: list[str]
) -> None:
    request = task.get("retrieval_request")
    files = task.get("fixture_files")
    if not isinstance(request, Mapping) or not isinstance(files, Mapping) or not files:
        raise RelevanceGoldError(
            f"{task_id} native queries require retrieval_request and fixture_files"
        )
    _non_empty_text(request.get("query"), f"{task_id}.retrieval_request.query")
    if request.get("tier") not in {"all", "core", "episodic", "archival", "source"}:
        raise RelevanceGoldError(f"{task_id}.retrieval_request.tier is invalid")
    if request.get("retrieval_mode") not in {"lexical", "adaptive", "associative"}:
        raise RelevanceGoldError(
            f"{task_id}.retrieval_request.retrieval_mode is invalid"
        )
    normalized_files: set[str] = set()
    for relative, content in files.items():
        relative = _validate_relative_path(relative, f"{task_id}.fixture_files")
        _non_empty_text(content, f"{task_id}.fixture_files.{relative}")
        normalized_files.add(relative)
    if not set(required).issubset(normalized_files):
        raise RelevanceGoldError(
            f"{task_id} required paths must exist in its synthetic fixtures"
        )
    source = "\n".join(files.values())
    for marker in task["expected"].get("required_content", []):
        if marker not in source:
            raise RelevanceGoldError(
                f"{task_id} required content must exist in its synthetic fixtures"
            )


def _validate_decomposition_task(task: Mapping[str, Any], task_id: str) -> None:
    request = task.get("decomposition_request")
    plan = task.get("expected_plan")
    if not isinstance(request, Mapping) or not isinstance(plan, Mapping):
        raise RelevanceGoldError(
            f"{task_id} decomposition tasks require decomposition_request "
            "and expected_plan"
        )
    _non_empty_text(request.get("query"), f"{task_id}.decomposition_request.query")
    if request.get("tier") not in {"all", "core", "episodic", "archival", "source"}:
        raise RelevanceGoldError(f"{task_id}.decomposition_request.tier is invalid")
    if request.get("retrieval_mode") not in {"lexical", "adaptive", "associative"}:
        raise RelevanceGoldError(
            f"{task_id}.decomposition_request.retrieval_mode is invalid"
        )
    if plan.get("classification") not in {
        "simple_single_query",
        "structured_multi_query",
    }:
        raise RelevanceGoldError(f"{task_id}.expected_plan.classification is invalid")
    questions = _string_list(
        plan.get("questions"), f"{task_id}.expected_plan.questions"
    )
    for field in ("duplicates_removed", "omitted_for_limit"):
        value = plan.get(field)
        if isinstance(value, bool) or not isinstance(value, int) or value < 0:
            raise RelevanceGoldError(
                f"{task_id}.expected_plan.{field} must be a non-negative integer"
            )
    if not isinstance(plan.get("branching_performed"), bool):
        raise RelevanceGoldError(
            f"{task_id}.expected_plan.branching_performed must be boolean"
        )
    if plan["classification"] == "simple_single_query" and len(questions) != 1:
        raise RelevanceGoldError(
            f"{task_id} simple decomposition must keep one question"
        )


def _validate_gap_follow_up(follow_up: Any, task_id: str) -> None:
    if follow_up is None:
        return
    if not isinstance(follow_up, Mapping):
        raise RelevanceGoldError(f"{task_id}.gap_follow_up must be an object")
    _non_empty_text(follow_up.get("gap_query"), f"{task_id}.gap_query")
    _non_empty_text(follow_up.get("gap_reason"), f"{task_id}.gap_reason")
    cycle = follow_up.get("gap_cycle")
    if isinstance(cycle, bool) or not isinstance(cycle, int):
        raise RelevanceGoldError(f"{task_id}.gap_cycle must be an integer")


def _validate_gap_task(task: Mapping[str, Any], task_id: str) -> None:
    request = task.get("gap_request")
    expected_plan = task.get("expected_gap_plan")
    if not isinstance(request, Mapping) or not isinstance(expected_plan, Mapping):
        raise RelevanceGoldError(
            f"{task_id} gap tasks require gap_request and expected_gap_plan"
        )
    _non_empty_text(request.get("query"), f"{task_id}.gap_request.query")
    if request.get("tier") not in {"all", "core", "episodic", "archival", "source"}:
        raise RelevanceGoldError(f"{task_id}.gap_request.tier is invalid")
    if request.get("retrieval_mode") not in {"lexical", "adaptive", "associative"}:
        raise RelevanceGoldError(f"{task_id}.gap_request.retrieval_mode is invalid")
    _validate_gap_follow_up(task.get("gap_follow_up"), task_id)
    if not isinstance(expected_plan.get("retrieval_performed"), bool):
        raise RelevanceGoldError(
            f"{task_id}.expected_gap_plan.retrieval_performed must be boolean"
        )
    extra_count = expected_plan.get("extra_retrieval_count")
    if (
        extra_count not in {0, 1}
        or bool(extra_count) is not expected_plan["retrieval_performed"]
    ):
        raise RelevanceGoldError(
            f"{task_id}.expected_gap_plan extra retrieval count is inconsistent"
        )
    _non_empty_text(
        expected_plan.get("stop_reason"),
        f"{task_id}.expected_gap_plan.stop_reason",
    )


def _validate_task(task: Mapping[str, Any], facets: set[str]) -> None:
    task_id = _non_empty_text(task.get("id"), "task.id")
    _non_empty_text(task.get("category"), f"{task_id}.category")
    stage = _non_empty_text(task.get("execution_stage"), f"{task_id}.execution_stage")
    if stage not in ALLOWED_EXECUTION_STAGES:
        raise RelevanceGoldError(f"{task_id}.execution_stage is unsupported")
    _non_empty_text(task.get("current_turn"), f"{task_id}.current_turn")
    required = _validate_task_expectations(task, facets, task_id)

    if stage == "native_query":
        _validate_native_query_task(task, task_id, required)
    elif stage == "query_decomposition":
        _validate_decomposition_task(task, task_id)
    elif stage == "evidence_gap_plan":
        _validate_gap_task(task, task_id)
    elif stage == "native_probe":
        _non_empty_text(task.get("probe_id"), f"{task_id}.probe_id")
    else:
        _non_empty_text(
            task.get("unimplemented_boundary"), f"{task_id}.unimplemented_boundary"
        )


def _validate_gold_header(payload: Mapping[str, Any]) -> None:
    if payload.get("schema_version") != 1:
        raise RelevanceGoldError("schema_version must be 1")
    _non_empty_text(payload.get("suite_id"), "suite_id")
    _non_empty_text(payload.get("suite_version"), "suite_version")
    if payload.get("status") != "calibration_baseline":
        raise RelevanceGoldError("status must remain calibration_baseline")
    _non_empty_text(payload.get("purpose"), "purpose")


def _validate_gold_policy(payload: Mapping[str, Any]) -> set[str]:
    privacy = payload.get("privacy")
    boundaries = payload.get("boundaries")
    if not isinstance(privacy, Mapping) or not isinstance(boundaries, Mapping):
        raise RelevanceGoldError("privacy and boundaries must be objects")
    for field, required in REQUIRED_PRIVACY_FLAGS.items():
        if privacy.get(field) is not required:
            raise RelevanceGoldError(f"privacy.{field} must be {required!r}")
    for field, required in REQUIRED_BOUNDARIES.items():
        if boundaries.get(field) is not required:
            raise RelevanceGoldError(f"boundaries.{field} must be {required!r}")
    _string_list(boundaries.get("future_controller_tasks"), "future_controller_tasks")

    raw_facets = payload.get("relevance_facets")
    if not isinstance(raw_facets, Mapping) or not raw_facets:
        raise RelevanceGoldError("relevance_facets must be a non-empty object")
    facets: set[str] = set()
    for facet, description in raw_facets.items():
        facets.add(_non_empty_text(facet, "relevance_facet"))
        _non_empty_text(description, f"relevance_facets.{facet}")
    return facets


def _validate_gold_execution(payload: Mapping[str, Any]) -> set[str]:
    required_categories = set(
        _string_list(payload.get("required_categories"), "required_categories")
    )
    stages = payload.get("execution_stages")
    if not isinstance(stages, Mapping) or set(stages) != ALLOWED_EXECUTION_STAGES:
        raise RelevanceGoldError("execution_stages must describe every allowed stage")
    for stage, description in stages.items():
        _non_empty_text(description, f"execution_stages.{stage}")
    return required_categories


def _validate_gold_tasks(payload: Mapping[str, Any], facets: set[str]) -> set[str]:
    tasks = payload.get("tasks")
    if not isinstance(tasks, list) or not tasks:
        raise RelevanceGoldError("tasks must be a non-empty list")
    task_ids: set[str] = set()
    categories: set[str] = set()
    for task in tasks:
        if not isinstance(task, Mapping):
            raise RelevanceGoldError("every task must be an object")
        task_id = _non_empty_text(task.get("id"), "task.id")
        if task_id in task_ids:
            raise RelevanceGoldError(f"duplicate task id: {task_id}")
        task_ids.add(task_id)
        categories.add(_non_empty_text(task.get("category"), f"{task_id}.category"))
        _validate_task(task, facets)
    return categories


def validate_gold_set(payload: Mapping[str, Any]) -> dict[str, Any]:
    """Validate and return a plain copy of one relevance gold-set payload."""
    if not isinstance(payload, Mapping):
        raise RelevanceGoldError("gold-set root must be an object")
    _validate_gold_header(payload)
    facets = _validate_gold_policy(payload)
    required_categories = _validate_gold_execution(payload)
    categories = _validate_gold_tasks(payload, facets)
    if missing := required_categories - categories:
        raise RelevanceGoldError(f"required categories are missing: {sorted(missing)}")
    return json.loads(json.dumps(payload))


def load_gold_set(path: Path | str | None = None) -> dict[str, Any]:
    target = Path(path).resolve() if path else DEFAULT_GOLD_PATH
    try:
        payload = json.loads(target.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise RelevanceGoldError(f"cannot read relevance gold set: {exc}") from exc
    return validate_gold_set(payload)


def _reject_forbidden_replay_keys(value: Any, path: str = "root") -> None:
    if isinstance(value, Mapping):
        for key, child in value.items():
            if str(key).lower() in FORBIDDEN_REPLAY_KEYS:
                raise RelevanceGoldError(f"{path}.{key} is forbidden replay content")
            _reject_forbidden_replay_keys(child, f"{path}.{key}")
    elif isinstance(value, list):
        for index, child in enumerate(value):
            _reject_forbidden_replay_keys(child, f"{path}[{index}]")


def _non_negative_number(value: Any, field: str) -> float | int:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or value < 0:
        raise RelevanceGoldError(f"{field} must be a non-negative number")
    return value


def _validate_relevant_questions_metric(value: Any, metric_id: str, owner: str) -> None:
    if not isinstance(value, Mapping):
        raise RelevanceGoldError(f"{owner}.{metric_id}.value must be an object")
    asked = _non_negative_number(value.get("asked"), f"{owner}.{metric_id}.asked")
    relevant = _non_negative_number(
        value.get("relevant"), f"{owner}.{metric_id}.relevant"
    )
    if not isinstance(asked, int) or not isinstance(relevant, int):
        raise RelevanceGoldError(f"{owner}.{metric_id} counts must be integers")
    if relevant > asked:
        raise RelevanceGoldError(f"{owner}.{metric_id}.relevant must not exceed asked")


def _validate_observed_replay_metric(metric_id: str, value: Any, owner: str) -> None:
    if metric_id == "task_success":
        if not isinstance(value, bool):
            raise RelevanceGoldError(f"{owner}.{metric_id}.value must be boolean")
    elif metric_id == "relevant_questions":
        _validate_relevant_questions_metric(value, metric_id, owner)
    elif metric_id == "evidence_recall":
        _non_negative_number(value, f"{owner}.{metric_id}.value")
        if value > 1:
            raise RelevanceGoldError(f"{owner}.{metric_id}.value must not exceed 1")
    elif metric_id == "developer_preference":
        if value not in DEVELOPER_PREFERENCE_VALUES:
            raise RelevanceGoldError(
                f"{owner}.{metric_id}.value must be avoid, neutral, or prefer"
            )
    else:
        number = _non_negative_number(value, f"{owner}.{metric_id}.value")
        if metric_id != "wall_latency_ms" and not isinstance(number, int):
            raise RelevanceGoldError(f"{owner}.{metric_id}.value must be an integer")


def _validate_replay_metric(metric_id: str, metric: Any, owner: str) -> None:
    if not isinstance(metric, Mapping):
        raise RelevanceGoldError(f"{owner}.{metric_id} must be an object")
    state = _non_empty_text(metric.get("state"), f"{owner}.{metric_id}.state")
    if state not in REPLAY_METRIC_STATES:
        raise RelevanceGoldError(f"{owner}.{metric_id}.state is unsupported")
    if state == "unavailable":
        _non_empty_text(metric.get("reason"), f"{owner}.{metric_id}.reason")
        if "value" in metric:
            raise RelevanceGoldError(
                f"{owner}.{metric_id} unavailable metrics must not contain value"
            )
        return
    if "source" not in metric:
        raise RelevanceGoldError(f"{owner}.{metric_id}.source is required")
    _non_empty_text(metric.get("source"), f"{owner}.{metric_id}.source")
    _validate_observed_replay_metric(metric_id, metric.get("value"), owner)


def _validate_replay_header(payload: Mapping[str, Any]) -> None:
    if payload.get("schema_version") != 1:
        raise RelevanceGoldError("real-task replay schema_version must be 1")
    _non_empty_text(payload.get("suite_id"), "suite_id")
    _non_empty_text(payload.get("suite_version"), "suite_version")
    if payload.get("status") != "pilot":
        raise RelevanceGoldError("real-task replay status must remain pilot")
    _non_empty_text(
        payload.get("workflow_contract_revision"), "workflow_contract_revision"
    )
    _non_empty_text(payload.get("primary_unit"), "primary_unit")


def _validate_replay_privacy(payload: Mapping[str, Any]) -> None:
    privacy = payload.get("privacy")
    if not isinstance(privacy, Mapping):
        raise RelevanceGoldError("privacy must be an object")
    for field, required in REQUIRED_REPLAY_PRIVACY_FLAGS.items():
        if privacy.get(field) is not required:
            raise RelevanceGoldError(f"privacy.{field} must be {required!r}")


def _validate_replay_variants(payload: Mapping[str, Any]) -> None:
    variants = payload.get("variants")
    if not isinstance(variants, list) or not variants:
        raise RelevanceGoldError("variants must be a non-empty list")
    variant_ids: list[str] = []
    for variant in variants:
        if not isinstance(variant, Mapping):
            raise RelevanceGoldError("every variant must be an object")
        variant_ids.append(_non_empty_text(variant.get("id"), "variant.id"))
        _non_empty_text(variant.get("kind"), f"{variant_ids[-1]}.kind")
        _non_empty_text(variant.get("description"), f"{variant_ids[-1]}.description")
    if len(variant_ids) != len(set(variant_ids)):
        raise RelevanceGoldError("variant ids must not contain duplicates")
    if set(variant_ids) != REQUIRED_REPLAY_VARIANTS:
        raise RelevanceGoldError(
            "variants must contain baseline and every workflow profile"
        )


def _validate_replay_metric_definitions(payload: Mapping[str, Any]) -> None:
    metric_definitions = payload.get("metric_definitions")
    if not isinstance(metric_definitions, Mapping):
        raise RelevanceGoldError("metric_definitions must be an object")
    if set(metric_definitions) != REQUIRED_REPLAY_METRICS:
        raise RelevanceGoldError("metric_definitions must contain every T606 metric")
    for metric_id, definition in metric_definitions.items():
        if not isinstance(definition, Mapping):
            raise RelevanceGoldError(
                f"metric_definitions.{metric_id} must be an object"
            )
        _non_empty_text(
            definition.get("direction"), f"metric_definitions.{metric_id}.direction"
        )
        _non_empty_text(
            definition.get("evidence"), f"metric_definitions.{metric_id}.evidence"
        )


def _validate_replay_task_review(task: Mapping[str, Any], task_id: str) -> None:
    review = task.get("privacy_review")
    if (
        not isinstance(review, Mapping)
        or review.get("status") != "owner_supplied_scope_approved"
    ):
        raise RelevanceGoldError(f"{task_id}.privacy_review must be owner approved")
    _non_empty_text(review.get("reviewed_at"), f"{task_id}.privacy_review.reviewed_at")
    for field in (
        "raw_request_stored",
        "raw_response_stored",
        "source_bodies_stored",
    ):
        if review.get(field) is not False:
            raise RelevanceGoldError(f"{task_id}.privacy_review.{field} must be false")


def _validate_replay_task_snapshot(task: Mapping[str, Any], task_id: str) -> None:
    snapshot = task.get("repository_snapshot")
    if not isinstance(snapshot, Mapping):
        raise RelevanceGoldError(f"{task_id}.repository_snapshot must be an object")
    for field in ("repo_scope", "source_state_hash", "source_locator"):
        _non_empty_text(snapshot.get(field), f"{task_id}.repository_snapshot.{field}")


def _validate_replay_task(task: Any, task_keys: set[tuple[str, str]]) -> None:
    if not isinstance(task, Mapping):
        raise RelevanceGoldError("every real task must be an object")
    task_id = _non_empty_text(task.get("id"), "task.id")
    version = _non_empty_text(task.get("version"), f"{task_id}.version")
    key = (task_id, version)
    if key in task_keys:
        raise RelevanceGoldError(f"duplicate real task version: {task_id}@{version}")
    task_keys.add(key)
    for field in ("task_class", "source_kind", "sanitized_summary"):
        _non_empty_text(task.get(field), f"{task_id}.{field}")
    _validate_replay_task_review(task, task_id)
    _validate_replay_task_snapshot(task, task_id)
    for field in (
        "success_rubric",
        "relevant_question_ids",
        "required_evidence_locators",
        "unsupported_claim_rules",
    ):
        _string_list(task.get(field), f"{task_id}.{field}")


def _validate_replay_tasks(payload: Mapping[str, Any]) -> set[tuple[str, str]]:
    tasks = payload.get("tasks")
    if not isinstance(tasks, list) or not tasks:
        raise RelevanceGoldError("tasks must be a non-empty list")
    task_keys: set[tuple[str, str]] = set()
    for task in tasks:
        _validate_replay_task(task, task_keys)
    return task_keys


def _validate_replay_run_identity(
    run: Any,
    run_ids: set[str],
    task_keys: set[tuple[str, str]],
) -> tuple[Mapping[str, Any], str]:
    if not isinstance(run, Mapping):
        raise RelevanceGoldError("every run must be an object")
    run_id = _non_empty_text(run.get("id"), "run.id")
    if run_id in run_ids:
        raise RelevanceGoldError(f"duplicate run id: {run_id}")
    run_ids.add(run_id)
    task_key = (
        _non_empty_text(run.get("task_id"), f"{run_id}.task_id"),
        _non_empty_text(run.get("task_version"), f"{run_id}.task_version"),
    )
    if task_key not in task_keys:
        raise RelevanceGoldError(f"{run_id} references an unknown task version")
    if run.get("variant_id") not in REQUIRED_REPLAY_VARIANTS:
        raise RelevanceGoldError(f"{run_id}.variant_id is unsupported")
    return run, run_id


def _validate_replay_run_observation(run: Mapping[str, Any], run_id: str) -> None:
    for field in (
        "client",
        "model",
        "observed_at",
        "repository_snapshot_hash",
        "build_provenance",
        "workflow_contract_revision",
    ):
        _non_empty_text(run.get(field), f"{run_id}.{field}")
    repeat_index = run.get("repeat_index")
    if (
        isinstance(repeat_index, bool)
        or not isinstance(repeat_index, int)
        or repeat_index < 1
    ):
        raise RelevanceGoldError(f"{run_id}.repeat_index must be a positive integer")
    review = run.get("review")
    if (
        not isinstance(review, Mapping)
        or review.get("status") not in REPLAY_REVIEW_STATES
    ):
        raise RelevanceGoldError(
            f"{run_id}.review.status must be reviewed or instrumentation_reviewed"
        )
    _non_empty_text(review.get("evidence_locator"), f"{run_id}.review.evidence_locator")


def _validate_provider_usage(provider: Any, run_id: str) -> None:
    if not isinstance(provider, Mapping) or provider.get("state") not in {
        "reported",
        "unavailable",
    }:
        raise RelevanceGoldError(
            f"{run_id}.provider_reported_usage needs reported or unavailable state"
        )
    if provider["state"] == "reported":
        _non_negative_number(
            provider.get("input_tokens"), f"{run_id}.provider input_tokens"
        )
        _non_empty_text(provider.get("source"), f"{run_id}.provider source")
    else:
        _non_empty_text(provider.get("reason"), f"{run_id}.provider reason")


def _validate_replay_run_metrics(run: Mapping[str, Any], run_id: str) -> None:
    metrics = run.get("metrics")
    if not isinstance(metrics, Mapping) or set(metrics) != REQUIRED_REPLAY_METRICS:
        raise RelevanceGoldError(f"{run_id}.metrics must contain every T606 metric")
    for metric_id, metric in metrics.items():
        _validate_replay_metric(metric_id, metric, f"{run_id}.metrics")
    _validate_provider_usage(run.get("provider_reported_usage"), run_id)


def _validate_replay_runs(
    payload: Mapping[str, Any], task_keys: set[tuple[str, str]]
) -> None:
    runs = payload.get("runs")
    if not isinstance(runs, list):
        raise RelevanceGoldError("runs must be a list")
    run_ids: set[str] = set()
    for run in runs:
        validated_run, run_id = _validate_replay_run_identity(run, run_ids, task_keys)
        _validate_replay_run_observation(validated_run, run_id)
        _validate_replay_run_metrics(validated_run, run_id)


def validate_real_task_replays(payload: Mapping[str, Any]) -> dict[str, Any]:
    """Validate privacy-reviewed real-task definitions and aggregate run rows."""
    if not isinstance(payload, Mapping):
        raise RelevanceGoldError("real-task replay root must be an object")
    _reject_forbidden_replay_keys(payload)
    _validate_replay_header(payload)
    _validate_replay_privacy(payload)
    _validate_replay_variants(payload)
    _validate_replay_metric_definitions(payload)
    task_keys = _validate_replay_tasks(payload)
    _validate_replay_runs(payload, task_keys)
    return json.loads(json.dumps(payload))


def load_real_task_replays(path: Path | str | None = None) -> dict[str, Any]:
    target = Path(path).resolve() if path else DEFAULT_REAL_TASK_REPLAY_PATH
    try:
        payload = json.loads(target.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise RelevanceGoldError(f"cannot read real-task replays: {exc}") from exc
    return validate_real_task_replays(payload)


def _observed_metric_value(run: Mapping[str, Any], metric_id: str) -> Any | None:
    metric = run["metrics"][metric_id]
    return metric.get("value") if metric.get("state") == "observed" else None


def _relevant_question_score(value: Mapping[str, Any]) -> float:
    asked = int(value["asked"])
    relevant = int(value["relevant"])
    if asked == 0:
        return 1.0
    return relevant / asked


def _dominates(left: Mapping[str, Any], right: Mapping[str, Any]) -> bool:
    preference = {"avoid": 0, "neutral": 1, "prefer": 2}
    left_questions = _relevant_question_score(
        _observed_metric_value(left, "relevant_questions")
    )
    right_questions = _relevant_question_score(
        _observed_metric_value(right, "relevant_questions")
    )
    maximize_left = (
        left_questions,
        float(_observed_metric_value(left, "evidence_recall")),
        preference[_observed_metric_value(left, "developer_preference")],
    )
    maximize_right = (
        right_questions,
        float(_observed_metric_value(right, "evidence_recall")),
        preference[_observed_metric_value(right, "developer_preference")],
    )
    minimize_ids = (
        "repeated_loops",
        "local_context_bytes",
        "tool_calls",
        "wall_latency_ms",
    )
    minimize_left = tuple(
        float(_observed_metric_value(left, key)) for key in minimize_ids
    )
    minimize_right = tuple(
        float(_observed_metric_value(right, key)) for key in minimize_ids
    )
    no_worse = all(a >= b for a, b in zip(maximize_left, maximize_right)) and all(
        a <= b for a, b in zip(minimize_left, minimize_right)
    )
    strictly_better = any(a > b for a, b in zip(maximize_left, maximize_right)) or any(
        a < b for a, b in zip(minimize_left, minimize_right)
    )
    return no_worse and strictly_better


def real_task_replay_report(payload: Mapping[str, Any]) -> dict[str, Any]:
    """Return aggregate coverage and candidates without choosing defaults."""
    validated = validate_real_task_replays(payload)
    runs = validated["runs"]
    availability = {
        metric_id: {"observed": 0, "unavailable": 0}
        for metric_id in sorted(REQUIRED_REPLAY_METRICS)
    }
    for run in runs:
        for metric_id, metric in run["metrics"].items():
            availability[metric_id][metric["state"]] += 1
    coverage = []
    candidate_regions = []
    all_complete = True
    for task in validated["tasks"]:
        task_runs = [
            run
            for run in runs
            if run["task_id"] == task["id"] and run["task_version"] == task["version"]
        ]
        observed_variants = sorted({run["variant_id"] for run in task_runs})
        missing = sorted(REQUIRED_REPLAY_VARIANTS - set(observed_variants))
        all_complete = all_complete and not missing
        eligible = [
            run
            for run in task_runs
            if all(metric["state"] == "observed" for metric in run["metrics"].values())
            and _observed_metric_value(run, "task_success") is True
            and _observed_metric_value(run, "unsupported_claims") == 0
        ]
        frontier = [
            run["id"]
            for run in eligible
            if not any(
                other["id"] != run["id"] and _dominates(other, run)
                for other in eligible
            )
        ]
        coverage.append(
            {
                "task_id": task["id"],
                "task_version": task["version"],
                "observed_variants": observed_variants,
                "missing_variants": missing,
                "run_count": len(task_runs),
            }
        )
        candidate_regions.append(
            {
                "task_id": task["id"],
                "eligible_run_count": len(eligible),
                "pareto_frontier_run_ids": sorted(frontier),
            }
        )
    return {
        "schema_version": 1,
        "aggregate_only": True,
        "suite_id": validated["suite_id"],
        "suite_version": validated["suite_version"],
        "status": "pilot",
        "primary_unit": validated["primary_unit"],
        "task_count": len(validated["tasks"]),
        "run_count": len(runs),
        "required_variants": sorted(REQUIRED_REPLAY_VARIANTS),
        "metric_availability": availability,
        "task_coverage": coverage,
        "matched_matrix_complete": all_complete,
        "candidate_regions": candidate_regions,
        "goldilocks_zone": {
            "determined": False,
            "status": (
                "owner_review_required_after_repeated_runs"
                if all_complete
                else "insufficient_matched_replays"
            ),
            "method": "hard_quality_gates_then_pareto_frontier",
            "automatic_knee_selection": False,
            "automatic_default_promotion": False,
            "universal_token_cap": False,
        },
        "provider_billing_claim": False,
        "privacy": validated["privacy"],
    }


def native_query_tasks(payload: Mapping[str, Any]) -> list[dict[str, Any]]:
    return [
        dict(task)
        for task in payload["tasks"]
        if task["execution_stage"] == "native_query"
    ]


def query_decomposition_tasks(payload: Mapping[str, Any]) -> list[dict[str, Any]]:
    return [
        dict(task)
        for task in payload["tasks"]
        if task["execution_stage"] == "query_decomposition"
    ]


def evidence_gap_tasks(payload: Mapping[str, Any]) -> list[dict[str, Any]]:
    return [
        dict(task)
        for task in payload["tasks"]
        if task["execution_stage"] == "evidence_gap_plan"
    ]


def coverage_report(payload: Mapping[str, Any]) -> dict[str, Any]:
    validated = validate_gold_set(payload)
    stages = Counter(task["execution_stage"] for task in validated["tasks"])
    categories = Counter(task["category"] for task in validated["tasks"])
    facets = Counter(
        facet
        for task in validated["tasks"]
        for facet in task["expected"]["required_facets"]
    )
    return {
        "suite_id": validated["suite_id"],
        "suite_version": validated["suite_version"],
        "status": validated["status"],
        "task_count": len(validated["tasks"]),
        "execution_stage_counts": dict(sorted(stages.items())),
        "category_counts": dict(sorted(categories.items())),
        "facet_counts": dict(sorted(facets.items())),
        "required_categories_covered": all(
            categories[category] > 0 for category in validated["required_categories"]
        ),
        "privacy": validated["privacy"],
        "automatic_personalization_implemented": False,
        "capability_claims_allowed": False,
    }


def write_native_fixtures(root: Path, tasks: list[Mapping[str, Any]]) -> None:
    """Write only declared synthetic fixtures inside one temporary repository."""
    resolved_root = root.resolve()
    for task in tasks:
        for relative, content in task["fixture_files"].items():
            target = (resolved_root / relative).resolve()
            if target != resolved_root and resolved_root not in target.parents:
                raise RelevanceGoldError("synthetic fixture escaped its repository")
            if target.is_symlink():
                raise RelevanceGoldError(
                    "synthetic fixture target must not be a symlink"
                )
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(content, encoding="utf-8")
