"""Focused tests for the preservation-first T606 controlled runner."""

from __future__ import annotations

import json

from scripts import run_real_task_replays as runner


def _replay_config_bytes() -> bytes:
    if runner.CONFIG_PATH.is_file():
        return runner.CONFIG_PATH.read_bytes()
    return json.dumps(
        {
            "context_limit_percent": 50,
            "workflow_depth": 50,
            "workflow_profile": "balanced",
            "hela_process_mode": "learn",
        }
    ).encode("utf-8")


def test_baseline_removes_only_owned_anisguard_outer_block():
    agents = runner.AGENTS_PATH.read_bytes()
    config = _replay_config_bytes()

    staged_agents, staged_config, hela_mode, instruction_bytes = (
        runner._profile_documents("no_anisguard_baseline", agents, config)
    )

    staged_text = staged_agents.decode("utf-8")
    assert runner.OUTER_BEGIN not in staged_text
    assert runner.OUTER_END not in staged_text
    assert "# AnisGuard repository contract" in staged_text
    assert staged_config == config
    assert hela_mode == "off"
    assert instruction_bytes == 0


def test_every_profile_changes_only_generated_workflow_values():
    agents = runner.AGENTS_PATH.read_bytes()
    config_bytes = _replay_config_bytes()
    original = json.loads(config_bytes)

    for profile, depth in runner.PROFILE_DEPTHS.items():
        staged_agents, staged_config, hela_mode, instruction_bytes = (
            runner._profile_documents(profile, agents, config_bytes)
        )
        staged = json.loads(staged_config)
        assert staged["workflow_profile"] == profile
        assert staged["workflow_depth"] == depth
        assert staged["context_limit_percent"] == original["context_limit_percent"]
        assert hela_mode == staged["hela_process_mode"]
        assert instruction_bytes > 0
        assert f"depth {depth}/100" in staged_agents.decode("utf-8")


def test_two_task_matrix_reverses_second_task_order():
    tasks = [{"id": "one", "version": "1"}, {"id": "two", "version": "1"}]

    matrix = runner._matrix(tasks)

    assert [variant for _, variant in matrix[:6]] == list(runner.PROFILE_ORDER)
    assert [variant for _, variant in matrix[6:]] == list(
        reversed(runner.PROFILE_ORDER)
    )


def test_run_row_keeps_preference_unavailable_and_discards_raw_outcome():
    task = {
        "id": "bounded-task",
        "version": "1",
        "success_rubric": ["one", "two"],
        "relevant_question_ids": ["needed"],
        "required_evidence_locators": ["capability_ledger.json:T606"],
        "repository_snapshot": {"source_state_hash": "snapshot"},
    }
    observation = runner.ClientObservation(
        structured={
            "bound_repository": str(runner.ROOT),
            "build_provenance": "build",
            "configured_profile": "focused",
            "outcome_summary": "This content must not be retained in the run row.",
            "evidence_locators": ["capability_ledger.json:2440"],
            "questions": [{"id": "needed", "relevant": True}],
            "rubric_checks": [
                {"criterion_index": 0, "met": True, "evidence_locator": "one"},
                {"criterion_index": 1, "met": True, "evidence_locator": "two"},
            ],
            "unsupported_claims": 0,
        },
        tool_calls=3,
        repeated_loops=0,
        local_context_bytes=512,
        wall_latency_ms=125.5,
        provider_input_tokens=900,
        mcp_tools=frozenset(
            {
                "anisguard.begin_session",
                "anisguard.get_memory_status",
                "anisguard.query_memory",
            }
        ),
    )

    row = runner._run_row(
        task=task,
        variant="focused",
        observation=observation,
        model="test-model",
        build_provenance="build",
        workflow_revision="revision",
        receipt_locator="receipt",
    )

    serialized = json.dumps(row)
    assert row["metrics"]["task_success"]["state"] == "unavailable"
    assert row["metrics"]["evidence_recall"]["value"] == 1.0
    assert row["metrics"]["developer_preference"]["state"] == "unavailable"
    assert row["provider_reported_usage"]["input_tokens"] == 900
    assert row["review"]["status"] == "instrumentation_reviewed"
    assert "This content must not be retained" not in serialized
    assert "outcome_summary" not in serialized


def test_preview_is_hash_bound_and_contains_exactly_twelve_rows():
    suite = {
        "suite_version": "test",
        "tasks": [{"id": "a", "version": "1"}, {"id": "b", "version": "1"}],
    }

    first = runner._preview_payload(
        suite,
        runner.ROOT / "candidate",
        "candidate-hash",
        "model",
        "agents-hash",
        "config-hash",
        "suite-hash",
    )
    second = runner._preview_payload(
        suite,
        runner.ROOT / "candidate",
        "candidate-hash",
        "model",
        "agents-hash",
        "config-hash",
        "suite-hash",
    )

    assert first["preview_id"] == second["preview_id"]
    assert len(first["rows"]) == 12
    assert first["installed_binary_mutated"] is False
    assert first["raw_client_content_persisted"] is False


def test_command_signature_includes_command_text():
    first = runner._tool_signature({"type": "command_execution", "command": "rg first"})
    second = runner._tool_signature(
        {"type": "command_execution", "command": "rg second"}
    )
    repeated = runner._tool_signature(
        {"type": "command_execution", "command": "rg first"}
    )

    assert first != second
    assert first == repeated
