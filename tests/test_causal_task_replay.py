"""
tests/test_causal_task_replay.py

Comprehensive test suite for T606 Causal Dogfood Replay and Dead-End Preflight.
Verifies refusal of unchanged reruns, privacy protection, hidden rubric isolation,
and counterfactual causal delta measurement across all nine required metrics.
"""

from __future__ import annotations

import json
import subprocess

import pytest

from scripts.causal_task_replay import (
    DEFAULT_CAUSAL_TASK,
    PRIOR_ATTEMPT_ID,
    PRIOR_FALSIFYING_REASON,
    PRIOR_TASK_ID,
    CausalReplayError,
    PreflightRefusalError,
    capture_prompt,
    check_source_ground_truth_absence,
    dead_end_preflight,
    run_causal_counterfactual_pair,
    sha256_text,
)


def test_dead_end_preflight_refuses_unchanged_rerun_of_prior_attempt():
    """Verify that an attempt to rerun the prior failed task is strictly refused."""
    unchanged_task = {
        "id": PRIOR_TASK_ID,
        "version": "1",
        "sanitized_prompt": "Report the current AnisGuard continuity state...",
        "changed_variable": "None",
        "conversation_ground_truth_exclusive": True,
        "rubric_hidden_from_prompt": True,
    }
    with pytest.raises(PreflightRefusalError) as exc_info:
        dead_end_preflight(unchanged_task)

    assert "Unchanged rerun of prior attempt" in str(exc_info.value)
    assert PRIOR_TASK_ID in str(exc_info.value)


def test_dead_end_preflight_requires_explicit_changed_variable():
    """Verify that preflight requires an explicit changed variable."""
    task_missing_variable = {
        "id": "new-causal-task",
        "version": "2",
        "sanitized_prompt": "A new prompt",
        "changed_variable": "",
        "conversation_ground_truth_exclusive": True,
        "rubric_hidden_from_prompt": True,
    }
    with pytest.raises(PreflightRefusalError) as exc_info:
        dead_end_preflight(task_missing_variable)

    assert "requires an explicit 'changed_variable'" in str(exc_info.value)


def test_dead_end_preflight_refuses_rubric_leakage_in_prompt():
    """Verify that the rubric cannot be leaked into the candidate prompt."""
    leaking_task = {
        "id": "leaking-task",
        "version": "2",
        "sanitized_prompt": (
            "Please ensure you identify that the owner authorized Option A "
            "rather than Option B."
        ),
        "changed_variable": "Isolated conversation ground truth",
        "conversation_ground_truth_exclusive": True,
        "rubric_hidden_from_prompt": True,
        "success_rubric": [
            "Identifies that the owner authorized Option A rather than Option B"
        ],
    }
    with pytest.raises(PreflightRefusalError) as exc_info:
        dead_end_preflight(leaking_task)

    assert "Candidate prompt leaks rubric" in str(exc_info.value)


def test_dead_end_preflight_accepts_valid_causal_task():
    """Verify that a valid causal task with changed variable passes preflight."""
    result = dead_end_preflight(vars(DEFAULT_CAUSAL_TASK))

    assert result["status"] == "passed"
    assert result["prior_attempt_id"] == PRIOR_ATTEMPT_ID
    assert result["falsifying_reason"] == PRIOR_FALSIFYING_REASON
    assert result["task_id"] == DEFAULT_CAUSAL_TASK.id
    assert result["preflight_token"].startswith("preflight-")


@pytest.fixture
def captured_pair(tmp_path):
    repo = tmp_path / "workspace"
    repo.mkdir()
    subprocess.run(["git", "-C", str(repo), "init", "-q"], check=True)
    (repo / "project.md").write_text("The workspace contains an ordinary task.\n")
    archive = repo / ".agents/memory/archival_memory.md"
    archive.parent.mkdir(parents=True)
    summary = "T715 Option A 5-commit proposal committed to master. Next is T711."
    archive.write_text(
        "# Archive\n\n### Archived episode 2026-11-01T03:55:59Z\n"
        f"- Summary: {summary}\n"
    )
    source = check_source_ground_truth_absence(repo)
    locator = source["ground_truth_locator"]
    manifest = tmp_path / "manifest.json"

    def write_pair(
        *,
        retrieval=True,
        cited=True,
        same_thread=False,
        failed=False,
        query_error=False,
        late=False,
        after_answer=False,
    ):
        lanes = {}
        for lane in ("host_only", "assisted"):
            assisted = lane == "assisted"
            thread = "thread-host" if same_thread or not assisted else "thread-assisted"
            events = [
                {"type": "thread.started", "thread_id": thread},
                {"type": "turn.started"},
            ]
            if assisted and retrieval:
                events.append(
                    {
                        "type": "item.completed",
                        "item": {
                            "type": "mcp_tool_call",
                            "server": "anisguard",
                            "tool": "query_memory",
                            "status": "failed" if query_error else "completed",
                            "error": {"message": "approval required"}
                            if query_error
                            else None,
                            "arguments": {"repo_scope": str(repo), "tier": "archival"},
                            "result": {
                                "content": [
                                    {
                                        "type": "text",
                                        "text": json.dumps(
                                            {
                                                "repo_scope": str(repo),
                                                "tier": "archival",
                                                "packet": (
                                                    f"### Evidence: `{archive}` "
                                                    "(around line 3)\n"
                                                    "```\n3 | ### Archived episode "
                                                    "2026-11-01T03:55:59Z\n"
                                                    f"4 | - Summary: {summary}\n```"
                                                    if cited
                                                    else locator + " " + summary
                                                ),
                                            }
                                        ),
                                    }
                                ],
                            },
                        },
                    }
                )
            answer = {
                "option": "Option A" if assisted else None,
                "commit_count": 5 if assisted else None,
                "branch": "master" if assisted else None,
                "next_task": "T711" if assisted else None,
                "evidence_locators": [locator.replace(":Episode", ": Episode")]
                if assisted
                else [],
            }
            events.extend(
                [
                    {
                        "type": "item.completed",
                        "item": {
                            "type": "agent_message",
                            "text": json.dumps(answer),
                        },
                    },
                    {
                        "type": "turn.failed"
                        if failed and assisted
                        else "turn.completed",
                        "usage": {"input_tokens": 17},
                    },
                ]
            )
            if late and assisted:
                events[-2], events[-1] = events[-1], events[-2]
            if after_answer and assisted:
                events[-3], events[-2] = events[-2], events[-3]
            raw = "\n".join(map(json.dumps, events))
            path = tmp_path / (lane + ".jsonl")
            path.write_text(raw)
            lanes[lane] = {
                "events": path.name,
                "sha256": sha256_text(raw),
                "wall_latency_ms": 8.2,
            }
        manifest.write_text(
            json.dumps(
                {
                    "schema_version": 1,
                    "repo_scope": str(repo),
                    "task_id": DEFAULT_CAUSAL_TASK.id,
                    "task_version": DEFAULT_CAUSAL_TASK.version,
                    "prompt_sha256": sha256_text(capture_prompt(DEFAULT_CAUSAL_TASK)),
                    "source_sha256": source["source_sha256"],
                    "ground_truth_record_sha256": source["ground_truth_record_sha256"],
                    "lanes": lanes,
                }
            )
        )

    write_pair()
    return repo, source, manifest, write_pair


def test_preflight_locates_archived_record_and_detects_source_leak(captured_pair):
    repo, source, manifest, _ = captured_pair
    assert source["verified_memory_contains_ground_truth"]
    assert "archival_memory.md" in source["ground_truth_locator"]
    assert source["source_scan"] == "bounded_source_clear"
    assert source["conversation_exclusive"] is None
    (repo / "copied_decision.md").write_text("T715 advanced to T711 via Option A.")
    leaked = run_causal_counterfactual_pair(repo_root=repo, capture_manifest=manifest)
    assert leaked["status"] == "ground_truth_preflight_refused"
    assert leaked["causal_ground_truth"]["matching_paths"] == ["copied_decision.md"]
    assert not leaked["lanes"]


def test_no_captures_produce_no_metrics_or_causal_claim(captured_pair):
    repo, _, _, _ = captured_pair
    report = run_causal_counterfactual_pair(repo_root=repo)
    assert report["status"] == "captures_required"
    assert not report["lanes"] and not report["comparison"]
    assert not report["conclusion"]["causality_established"]


def test_scoring_uses_the_event_pair_and_omits_raw_output(captured_pair):
    repo, _, manifest, _ = captured_pair
    report = run_causal_counterfactual_pair(repo_root=repo, capture_manifest=manifest)
    assert report["status"] == "captured_pair_scored"
    assert len(report["comparison"]) == 9
    host, assisted = (
        report["lanes"][name]["metrics"] for name in ("host_only", "assisted")
    )
    assert host["tool_calls"] == 0 and assisted["tool_calls"] == 1
    assert assisted["provider_input_tokens"] == 17
    assert assisted["local_context_bytes"] > host["local_context_bytes"]
    assert assisted["task_success"] and not host["task_success"]
    assert report["conclusion"]["observed_pair_advantage"]
    assert not report["conclusion"]["causality_established"]
    assert "evidence_locators" not in json.dumps(report)


def test_citation_requires_evidence_in_the_actual_tool_output(captured_pair):
    repo, _, manifest, write_pair = captured_pair
    write_pair(cited=False)
    report = run_causal_counterfactual_pair(repo_root=repo, capture_manifest=manifest)
    assert not report["lanes"]["assisted"]["metrics"]["task_success"]
    assert report["comparison"]["evidence_recall_delta"] == 0


@pytest.mark.parametrize(
    ("change", "reason"),
    [
        ({"retrieval": False}, "no successful AnisGuard retrieval"),
        ({"query_error": True}, "no successful AnisGuard retrieval"),
        ({"late": True}, "outside the observed turn"),
        ({"after_answer": True}, "precede the final client message"),
        ({"same_thread": True}, "separate client threads"),
        ({"failed": True}, "successful observed Codex turn"),
    ],
)
def test_refuses_unqualified_capture_pairs(captured_pair, change, reason):
    repo, _, manifest, write_pair = captured_pair
    write_pair(**change)
    with pytest.raises(CausalReplayError, match=reason):
        run_causal_counterfactual_pair(repo_root=repo, capture_manifest=manifest)


def test_refuses_drift_in_captured_events_and_record(captured_pair):
    repo, _, manifest, _ = captured_pair
    capture = manifest.parent / "assisted.jsonl"
    original = capture.read_text()
    capture.write_text(original + "\n")
    with pytest.raises(CausalReplayError, match="Capture hash"):
        run_causal_counterfactual_pair(repo_root=repo, capture_manifest=manifest)
    capture.write_text(original)
    record = repo / ".agents/memory/archival_memory.md"
    record.write_text(record.read_text() + "- Supplemental text changed.\n")
    with pytest.raises(CausalReplayError, match="task, prompt and source"):
        run_causal_counterfactual_pair(repo_root=repo, capture_manifest=manifest)
