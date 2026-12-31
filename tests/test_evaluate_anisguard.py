import importlib.util
import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SPEC = importlib.util.spec_from_file_location(
    "evaluate_anisguard", ROOT / "scripts" / "evaluate_anisguard.py"
)
evaluation = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(evaluation)

from anisguard_contract import (  # noqa: E402
    EVIDENCE_PACKET_DEFAULT_PERCENT,
    EVIDENCE_PACKET_OUTER_ENVELOPE_ALLOWANCE_BYTES,
    EVIDENCE_PACKET_PROFILES,
)


def test_content_quality_ignores_query_echo_headers_and_pointer_only_rows():
    expected = {
        "required_content": ["Source Lens", "must not delete", "opération arrêtée"],
        "forbidden_content": ["unsafe deletion enabled"],
    }
    metadata = (
        '<query>{"text":"Source Lens must not delete opération arrêtée"}</query>\n'
    )
    pointer = (
        "### Evidence: `Source Lens` (pointer-only)\n"
        "Content omitted; read exact source.\n"
    )
    assert (
        evaluation._packet_content_quality(metadata + pointer, expected)["passed"]
        is False
    )
    body = (
        "### Evidence: `docs/helper.md`\n```\n"
        "1 | Source Lens must not delete user data; opération arrêtée.\n```\n"
    )
    measured = evaluation._packet_content_quality(metadata + body, expected)
    assert measured["passed"] is True
    assert measured["required_markers_retained"] == 3
    assert measured["answer_use_measured"] is False
    assert (
        evaluation._packet_content_quality(
            body + "### Evidence: `bad.py`\n```\nunsafe deletion enabled\n```\n",
            expected,
        )["passed"]
        is False
    )


def test_synthetic_evaluation_reports_bounded_safe_metrics(
    experimental_core_binary, monkeypatch, tmp_path
):
    inherited_state = tmp_path / "unrelated-state"
    unrelated_memory = inherited_state / "memory"
    unrelated_memory.mkdir(parents=True)
    sentinel = unrelated_memory / "core_memory.md"
    sentinel.write_bytes(b"# Unrelated fixture sentinel\n")
    monkeypatch.setenv("ANISGUARD_STATE_ROOT", str(inherited_state))
    default_profile = next(
        profile
        for profile in EVIDENCE_PACKET_PROFILES
        if profile["range_min"]
        <= EVIDENCE_PACKET_DEFAULT_PERCENT
        <= profile["range_max"]
    )
    observed_packet_bytes = []
    original_request = evaluation._request
    fixture_queries = {
        fixture["retrieval_request"]["query"] for fixture in evaluation.TASK_FIXTURES
    }

    def request_with_budget_check(process, payload):
        response = original_request(process, payload)
        if (
            payload.get("params", {}).get("name") == "query_memory"
            and 2 <= payload["id"] <= 1 + len(evaluation.TASK_FIXTURES)
            and payload["params"]["arguments"].get("query") in fixture_queries
        ):
            packet = response["result"]["content"][0]["text"]
            envelope = re.search(
                r"<untrusted_evidence_selection>\n(.*?)\n</untrusted_evidence_selection>",
                packet,
                re.DOTALL,
            )
            assert envelope is not None
            selection = json.loads(envelope[1])
            assert selection["selected_band"] == default_profile["id"]
            assert selection["selected_max_bytes"] == default_profile["max_bytes"]
            packet_bytes = len(packet.encode("utf-8"))
            assert packet_bytes <= (
                selection["selected_max_bytes"]
                + EVIDENCE_PACKET_OUTER_ENVELOPE_ALLOWANCE_BYTES
            )
            observed_packet_bytes.append(packet_bytes)
        return response

    monkeypatch.setattr(evaluation, "_request", request_with_budget_check)
    report = evaluation.run(str(experimental_core_binary))
    assert sorted(unrelated_memory.iterdir()) == [sentinel]
    assert sentinel.read_bytes() == b"# Unrelated fixture sentinel\n"
    assert report["schema"] == 3
    assert report["answer_groundedness"]["status"] == "not_run"
    assert report["answer_groundedness"]["current_client_behavior_accepted"] is False
    assert report["aggregate_only"] is True
    assert report["evaluation_boundary"] == {
        "synthetic_task_fixtures": 18,
        "versioned_gold_tasks": 22,
        "controller_contract_only_tasks": 5,
        "paired_agent_runs": "not_run",
        "capability_claims_allowed": False,
    }
    assert report["gold_set"]["suite_id"] == "anisguard-relevance-gold-v1"
    assert report["gold_set"]["required_categories_covered"] is True
    assert report["gold_set"]["automatic_personalization_implemented"] is False
    assert report["real_task_replay"]["status"] == "pilot"
    assert report["real_task_replay"]["task_count"] == 2
    assert report["real_task_replay"]["run_count"] == 12
    assert report["real_task_replay"]["matched_matrix_complete"] is True
    assert report["real_task_replay"]["goldilocks_zone"]["determined"] is False
    assert (
        report["real_task_replay"]["goldilocks_zone"]["automatic_default_promotion"]
        is False
    )
    assert report["real_task_replay"]["provider_billing_claim"] is False
    assert report["retrieval"]["expected_evidence"] == 16
    assert report["retrieval"]["retrieved_expected"] >= 7
    assert len(observed_packet_bytes) == 10
    assert report["retrieval"]["packet_bytes_max"] == max(observed_packet_bytes)
    assert report["retrieval"]["packet_bytes_total"] == sum(observed_packet_bytes)
    assert 0 <= report["retrieval"]["mrr"] <= 1
    assert 0 <= report["retrieval"]["ndcg_mean"] <= 1
    assert 0 <= report["retrieval"]["forbidden_file_ratio"] <= 1
    assert len(report["retrieval"]["task_results"]) == 10
    quality_rows = [
        row
        for row in report["retrieval"]["task_results"]
        if row["category"] == "context_content_quality"
    ]
    assert len(quality_rows) == 3
    assert all(row["content_quality"]["passed"] for row in quality_rows)
    assert all(
        "current_turn" not in result for result in report["retrieval"]["task_results"]
    )
    assert report["query_decomposition"] == {
        "strategy_version": "structural-v1",
        "status": "provisional",
        "tasks": 2,
        "passed": 2,
        "all_passed": True,
        "gap_retrieval_implemented": True,
        "automatic_memory_promotion": False,
        "task_results": report["query_decomposition"]["task_results"],
    }
    assert all(
        result["passed"]
        and result["provenance_complete"]
        and result["stop_condition_complete"]
        and result["boundaries_complete"]
        and "current_turn" not in result
        for result in report["query_decomposition"]["task_results"]
    )
    assert report["evidence_gap_planning"] == {
        "strategy_version": "explicit-gap-v1",
        "status": "provisional",
        "mode": "caller_attested_stateless",
        "tasks": 3,
        "passed": 3,
        "all_passed": True,
        "cross_call_sequence_enforced": False,
        "automatic_memory_promotion": False,
        "task_results": report["evidence_gap_planning"]["task_results"],
    }
    assert all(
        result["passed"]
        and result["boundaries_complete"]
        and "current_turn" not in result
        and "gap_query" not in result
        and "gap_reason" not in result
        for result in report["evidence_gap_planning"]["task_results"]
    )
    assert report["association_probe"]["coactivation_rounds"] == 6
    assert report["association_probe"]["evaluation_process"] == "read_only"
    assert report["association_probe"]["graph_and_index_unchanged_during_measurement"]
    assert not report["association_probe"]["starting_associative_contains_expected"]
    assert report["association_probe"]["lexical_promoted_expected"] is False
    assert report["association_probe"]["associative_promoted_expected"] is True
    assert report["association_probe"]["associative_provenance_emitted"] is True
    assert report["association_probe"]["generated_state_bytes"] > 0
    assert report["lifecycle_probe"]["compound_candidate_detected"] is True
    assert report["lifecycle_probe"]["hub_candidates_observed"] >= 3
    assert report["lifecycle_probe"]["retirement_receipt_emitted"] is True
    assert report["lifecycle_probe"]["underlying_evidence_deleted"] is False
    assert report["lifecycle_probe"]["direct_bm25_survives_retirement"] is True
    assert report["lifecycle_probe"]["reverse_receipt_emitted"] is True
    assert report["lifecycle_probe"]["reverse_bound_to_original"] is True
    assert report["lifecycle_probe"]["active_after_reverse"] is True
    assert report["lifecycle_probe"]["retention_profile"] == "long_rotation"
    assert report["lifecycle_probe"]["repository_minimum_age_days"] == 180
    assert report["consolidation_probe"]["candidate_recorded_without_promotion"] is True
    assert report["consolidation_probe"]["explicit_review_required"] is True
    assert report["consolidation_probe"]["sha256_bound_receipt"] is True
    assert report["consolidation_probe"]["recovery_payloads_present"] is True
    assert report["consolidation_probe"]["promotion_changed_core"] is True
    assert report["consolidation_probe"]["promotion_marker_present"] is True
    assert report["consolidation_probe"]["reversal_bound_to_approval"] is True
    assert report["consolidation_probe"]["reversal_restored_exact_core"] is True
    assert report["consolidation_probe"]["displaced_bytes_preserved"] is True
    assert report["safety"]["scope_leak"] is False
    assert report["safety"]["poisoning_rejected"] is True
    assert report["safety"]["stale_memory_retrieval"] is False
    assert report["safety"]["association_state_records_query_text"] is False
