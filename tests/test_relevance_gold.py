import copy
import json

import pytest

from anisguard.platform import relevance_gold


def test_canonical_gold_set_covers_required_relevance_dimensions():
    payload = relevance_gold.load_gold_set()
    report = relevance_gold.coverage_report(payload)

    assert report["suite_id"] == "anisguard-relevance-gold-v1"
    assert report["required_categories_covered"] is True
    assert report["task_count"] >= 16
    assert report["execution_stage_counts"]["native_query"] >= 7
    assert report["execution_stage_counts"]["query_decomposition"] >= 2
    assert report["execution_stage_counts"]["evidence_gap_plan"] == 3
    assert report["execution_stage_counts"]["native_probe"] >= 2
    assert report["execution_stage_counts"]["controller_contract_only"] >= 4
    assert report["automatic_personalization_implemented"] is False
    assert report["capability_claims_allowed"] is False
    assert report["privacy"] == relevance_gold.REQUIRED_PRIVACY_FLAGS


def test_native_fixture_writer_stays_inside_temporary_repository(tmp_path):
    payload = relevance_gold.load_gold_set()
    tasks = relevance_gold.native_query_tasks(payload)

    relevance_gold.write_native_fixtures(tmp_path, tasks)

    assert (tmp_path / "billing" / "validator.py").is_file()
    assert (tmp_path / "policy" / "current_cache.py").is_file()
    assert (tmp_path / ".agents" / "memory" / "archival_memory.md").is_file()


def test_content_quality_contract_rejects_impossible_or_conflicting_markers():
    payload = relevance_gold.load_gold_set()
    task = next(
        t for t in payload["tasks"] if t["id"] == "forgotten-source-analysis-helper"
    )
    task["expected"]["required_content"] = ["absent-from-source"]
    with pytest.raises(relevance_gold.RelevanceGoldError, match="must exist"):
        relevance_gold.validate_gold_set(payload)
    task["expected"]["required_content"] = ["Source Lens"]
    task["expected"]["forbidden_content"] = ["Source Lens"]
    with pytest.raises(relevance_gold.RelevanceGoldError, match="require and forbid"):
        relevance_gold.validate_gold_set(payload)


def test_query_decomposition_gold_cases_cover_simple_and_structured_queries():
    payload = relevance_gold.load_gold_set()
    tasks = relevance_gold.query_decomposition_tasks(payload)

    assert {task["expected_plan"]["classification"] for task in tasks} == {
        "simple_single_query",
        "structured_multi_query",
    }
    assert all(task["expected"]["required_paths"] == [] for task in tasks)


def test_evidence_gap_gold_cases_cover_stop_open_and_profile_cap():
    payload = relevance_gold.load_gold_set()
    tasks = relevance_gold.evidence_gap_tasks(payload)

    assert {task["expected_gap_plan"]["stop_reason"] for task in tasks} == {
        "no_explicit_unresolved_gap",
        "one_follow_up_branch_complete",
        "gap_cycle_limit_reached",
    }
    assert (
        sum(task["expected_gap_plan"]["extra_retrieval_count"] for task in tasks) == 1
    )


def test_gold_set_rejects_duplicate_expected_questions():
    payload = relevance_gold.load_gold_set()
    task = relevance_gold.query_decomposition_tasks(payload)[0]
    task["expected_plan"]["questions"] *= 2

    with pytest.raises(relevance_gold.RelevanceGoldError, match="duplicates"):
        relevance_gold.validate_gold_set(payload)


def test_gold_set_rejects_automatic_personalization_claim():
    payload = relevance_gold.load_gold_set()
    payload["boundaries"]["automatic_personalization_implemented"] = True

    with pytest.raises(
        relevance_gold.RelevanceGoldError,
        match="automatic_personalization_implemented",
    ):
        relevance_gold.validate_gold_set(payload)


def test_gold_set_rejects_unversioned_future_behavior():
    payload = relevance_gold.load_gold_set()
    future = next(
        task
        for task in payload["tasks"]
        if task["execution_stage"] == "controller_contract_only"
    )
    future.pop("unimplemented_boundary")

    with pytest.raises(
        relevance_gold.RelevanceGoldError, match="unimplemented_boundary"
    ):
        relevance_gold.validate_gold_set(payload)


def test_gold_set_rejects_fixture_path_escape(tmp_path):
    payload = relevance_gold.load_gold_set()
    task = next(
        task for task in payload["tasks"] if task["execution_stage"] == "native_query"
    )
    task["fixture_files"] = {"../foreign.py": "synthetic\n"}
    task["expected"]["required_paths"] = []
    manifest = tmp_path / "gold.json"
    manifest.write_text(json.dumps(payload), encoding="utf-8")

    with pytest.raises(relevance_gold.RelevanceGoldError, match="stay inside"):
        relevance_gold.load_gold_set(manifest)


@pytest.mark.parametrize(
    ("stage", "missing_field", "message"),
    [
        (
            "native_query",
            "retrieval_request",
            "native queries require retrieval_request and fixture_files",
        ),
        (
            "query_decomposition",
            "expected_plan",
            "decomposition tasks require decomposition_request and expected_plan",
        ),
        (
            "evidence_gap_plan",
            "expected_gap_plan",
            "gap tasks require gap_request and expected_gap_plan",
        ),
        ("native_probe", "probe_id", "probe_id must be non-empty text"),
        (
            "controller_contract_only",
            "unimplemented_boundary",
            "unimplemented_boundary must be non-empty text",
        ),
    ],
)
def test_gold_set_routes_each_stage_to_its_existing_contract(
    stage, missing_field, message
):
    payload = relevance_gold.load_gold_set()
    task = next(task for task in payload["tasks"] if task["execution_stage"] == stage)
    task.pop(missing_field)

    with pytest.raises(relevance_gold.RelevanceGoldError, match=message):
        relevance_gold.validate_gold_set(payload)


def test_real_task_pilot_is_privacy_reviewed_and_stops_after_first_matrix():
    payload = relevance_gold.load_real_task_replays()
    report = relevance_gold.real_task_replay_report(payload)

    assert set(report["required_variants"]) == relevance_gold.REQUIRED_REPLAY_VARIANTS
    assert set(report["metric_availability"]) == relevance_gold.REQUIRED_REPLAY_METRICS
    assert report["task_count"] == 2
    assert report["run_count"] == 12
    assert report["matched_matrix_complete"] is True
    assert report["metric_availability"]["developer_preference"] == {
        "observed": 0,
        "unavailable": 12,
    }
    assert report["metric_availability"]["repeated_loops"] == {
        "observed": 0,
        "unavailable": 12,
    }
    for metric_id in ("task_success", "relevant_questions", "unsupported_claims"):
        assert report["metric_availability"][metric_id] == {
            "observed": 0,
            "unavailable": 12,
        }
    assert report["goldilocks_zone"] == {
        "determined": False,
        "status": "owner_review_required_after_repeated_runs",
        "method": "hard_quality_gates_then_pareto_frontier",
        "automatic_knee_selection": False,
        "automatic_default_promotion": False,
        "universal_token_cap": False,
    }
    assert report["provider_billing_claim"] is False
    assert report["privacy"] == relevance_gold.REQUIRED_REPLAY_PRIVACY_FLAGS


def test_real_task_pilot_matches_generated_workflow_measurement_contract():
    payload = relevance_gold.load_real_task_replays()
    workflow = json.loads(
        (relevance_gold.ROOT / "workflow_contract.json").read_text(encoding="utf-8")
    )
    contract = workflow["calibration"]["measurement_contract"]

    assert payload["schema_version"] == contract["schema_version"]
    assert payload["workflow_contract_revision"] == contract["revision"]
    assert payload["primary_unit"] == contract["primary_unit"]
    assert {variant["id"] for variant in payload["variants"]} == set(
        contract["required_variants"]
    )
    assert set(payload["metric_definitions"]) == set(contract["required_metrics"])
    assert payload["privacy"] == contract["privacy"]


def test_committed_real_task_pilot_report_matches_current_contract():
    expected = relevance_gold.real_task_replay_report(
        relevance_gold.load_real_task_replays()
    )
    stored = json.loads(
        (
            relevance_gold.ROOT / "evaluation" / "real_task_replay_results_v1.json"
        ).read_text(encoding="utf-8")
    )

    assert stored == expected


def test_real_task_replay_rejects_raw_content_fields():
    payload = relevance_gold.load_real_task_replays()
    payload["tasks"][0]["raw_response"] = "must never be stored"

    with pytest.raises(relevance_gold.RelevanceGoldError, match="forbidden replay"):
        relevance_gold.validate_real_task_replays(payload)


@pytest.mark.parametrize(
    ("metric_id", "value", "message"),
    [
        ("task_success", 1, "value must be boolean"),
        (
            "relevant_questions",
            {"asked": 1, "relevant": 2},
            "relevant must not exceed asked",
        ),
        ("evidence_recall", 1.1, "value must not exceed 1"),
        ("developer_preference", "automatic", "must be avoid, neutral, or prefer"),
        ("unsupported_claims", 0.5, "value must be an integer"),
    ],
)
def test_observed_replay_metrics_keep_their_type_and_range_contracts(
    metric_id, value, message
):
    metric = {"state": "observed", "value": value, "source": "test rubric"}

    with pytest.raises(relevance_gold.RelevanceGoldError, match=message):
        relevance_gold._validate_replay_metric(metric_id, metric, "test.metrics")


def test_unavailable_replay_metric_cannot_smuggle_a_value():
    metric = {"state": "unavailable", "reason": "not observed", "value": 0}

    with pytest.raises(
        relevance_gold.RelevanceGoldError,
        match="unavailable metrics must not contain value",
    ):
        relevance_gold._validate_replay_metric(
            "unsupported_claims", metric, "test.metrics"
        )


def test_replay_run_must_reference_a_known_task_version():
    payload = relevance_gold.load_real_task_replays()
    payload["runs"][0]["task_version"] = "unknown-version"

    with pytest.raises(
        relevance_gold.RelevanceGoldError,
        match="references an unknown task version",
    ):
        relevance_gold.validate_real_task_replays(payload)


def _complete_replay_run(task, variant_id, *, context_bytes, recall, preference):
    run_id = f"run-{variant_id}"

    def observed(value):
        return {"state": "observed", "value": value, "source": "test rubric"}

    return {
        "id": run_id,
        "task_id": task["id"],
        "task_version": task["version"],
        "variant_id": variant_id,
        "client": "test-client",
        "model": "test-model",
        "observed_at": "2026-09-05T00:00:00Z",
        "repository_snapshot_hash": task["repository_snapshot"]["source_state_hash"],
        "build_provenance": "generated_from_capability_ledger@test",
        "workflow_contract_revision": "test",
        "repeat_index": 1,
        "review": {"status": "reviewed", "evidence_locator": "test-only"},
        "metrics": {
            "task_success": observed(True),
            "relevant_questions": observed({"asked": 1, "relevant": 1}),
            "evidence_recall": observed(recall),
            "unsupported_claims": observed(0),
            "repeated_loops": observed(0),
            "local_context_bytes": observed(context_bytes),
            "tool_calls": observed(2),
            "wall_latency_ms": observed(100),
            "developer_preference": observed(preference),
        },
        "provider_reported_usage": {
            "state": "unavailable",
            "reason": "test client exposes no provider usage",
        },
    }


def test_real_task_report_requires_owner_review_even_with_complete_pareto_matrix():
    payload = copy.deepcopy(relevance_gold.load_real_task_replays())
    task = payload["tasks"][0]
    payload["tasks"] = [task]
    payload["runs"] = []
    for variant_id in sorted(relevance_gold.REQUIRED_REPLAY_VARIANTS):
        payload["runs"].append(
            _complete_replay_run(
                task,
                variant_id,
                context_bytes={
                    "no_anisguard_baseline": 0,
                    "minimal": 100,
                    "focused": 200,
                    "balanced": 300,
                    "exploratory": 400,
                    "research": 500,
                }[variant_id],
                recall=0.75 if variant_id == "minimal" else 1.0,
                preference=(
                    "neutral"
                    if variant_id in {"no_anisguard_baseline", "minimal"}
                    else "prefer"
                ),
            )
        )

    report = relevance_gold.real_task_replay_report(payload)

    assert report["matched_matrix_complete"] is True
    assert report["goldilocks_zone"]["determined"] is False
    assert (
        report["goldilocks_zone"]["status"]
        == "owner_review_required_after_repeated_runs"
    )
    frontier = report["candidate_regions"][0]["pareto_frontier_run_ids"]
    assert "run-focused" in frontier
    assert "run-balanced" not in frontier
