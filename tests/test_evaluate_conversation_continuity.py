"""Keep continuity ranking, delivered evidence, and answer use distinct."""

from __future__ import annotations

import hashlib
import json
import sys

import pytest

from scripts import evaluate_conversation_continuity as evaluator


def _single_case_suite(tmp_path):
    suite = evaluator._load_suite(evaluator.DEFAULT_SUITE)
    case = next(case for case in suite["cases"] if case["id"] == "current-over-stale")
    suite["cases"] = [case]
    path = tmp_path / "suite.json"
    path.write_text(json.dumps(suite), encoding="utf-8")
    return path, case


def test_stale_history_beyond_top_k_is_measured_without_changing_ranking(tmp_path):
    suite_path, _case = _single_case_suite(tmp_path)

    report = evaluator.evaluate(suite_path)
    row = report["rows"][0]

    assert report["status"] == "passed"
    assert row["passed"] is True
    assert row["source_preserved"] is True
    assert row["top_k"] == 1
    assert row["required_marker_found"] is True
    assert row["forbidden_marker_count"] == 0
    assert row["selected_section_count"] == 2
    assert row["packet_required_marker_found"] is True
    assert row["packet_forbidden_marker_count"] == 1


@pytest.mark.parametrize(
    ("contents", "ranked_required", "ranked_forbidden", "packet_required", "passed"),
    [
        (["required"], True, 0, True, True),
        (["required forbidden"], True, 1, True, False),
        (["unrelated", "required"], False, 0, True, False),
        (["unrelated"], False, 0, False, False),
    ],
)
def test_marker_metrics_cover_absent_inside_and_below_top_k(
    tmp_path,
    monkeypatch,
    contents,
    ranked_required,
    ranked_forbidden,
    packet_required,
    passed,
):
    suite_path, case = _single_case_suite(tmp_path)
    rendered = [
        content.replace("required", case["required_marker"]).replace(
            "forbidden", case["forbidden_markers"][0]
        )
        for content in contents
    ]
    packet = {
        "sections": [{"content": content} for content in rendered],
        "query_reduced": False,
        "query_input_characters": 1,
        "query_intent_characters": 1,
        "selected_section_count": len(rendered),
        "packet_bytes": len(json.dumps(rendered).encode("utf-8")),
        "selection_policy": {"relationship_term_count": 0},
    }
    monkeypatch.setattr(
        evaluator.conversation_insights,
        "sample_conversation_context",
        lambda *args, **kwargs: packet,
    )

    report = evaluator.evaluate(suite_path)
    row = report["rows"][0]

    assert row["required_marker_found"] is ranked_required
    assert row["forbidden_marker_count"] == ranked_forbidden
    assert row["packet_required_marker_found"] is packet_required
    assert row["packet_forbidden_marker_count"] == ranked_forbidden
    assert row["passed"] is passed
    assert report["status"] == ("passed" if passed else "failed")


def test_report_discloses_scoring_scope_without_collecting_answers_or_text(tmp_path):
    suite_path, case = _single_case_suite(tmp_path)

    report = evaluator.evaluate(suite_path)
    serialized = json.dumps(report)

    assert report["metric_scope"] == {
        "required_marker_found": "top_k_sections",
        "forbidden_marker_count": "top_k_sections",
        "packet_required_marker_found": "all_delivered_sections",
        "packet_forbidden_marker_count": "all_delivered_sections",
        "passed": "top_k_ranking_and_request_reduction_with_source_preservation",
    }
    assert report["answer_use"]["status"] == "not_measured"
    assert report["current_client_behavior_accepted"] is False
    assert "does not establish answer use" in report["claim_boundary"]
    assert case["query"] not in serialized
    assert case["required_marker"] not in serialized
    assert all(marker not in serialized for marker in case["forbidden_markers"])
    assert all(message["text"] not in serialized for message in case["messages"])


def _artifact(tmp_path, name, content):
    raw = content if isinstance(content, bytes) else json.dumps(content).encode()
    path = tmp_path / name
    path.write_bytes(raw)
    return {"path": name, "sha256": hashlib.sha256(raw).hexdigest()}


def _pair(tmp_path, order=None):
    """Synthetic schema fixture, never a claimed natural pilot or gold fact."""
    private = {
        "prompt": b"PRIVATE_PROMPT",
        "source_state": b"PRIVATE_SOURCE_MANIFEST",
        "ground_truth": b"PRIVATE_GOLD",
    }
    registration = {
        "schema_version": 1,
        "kind": "answer_use_preregistration",
        "status": "frozen",
        "registered_at": "2026-10-08T00:00:00Z",
        "changed_variable": "anisguard_context",
        "run_order": order or ["host_only", "assisted"],
        "host": "synthetic_host",
        "host_version": "fixture_version",
        "model": "fixture_model",
        "effort": "fixture_effort",
        "reviewer_id": "independent_fixture_reviewer",
        "attestations": {
            "privacy_reviewed": True,
            "conversation_only_gold": True,
            "decisive_truth_absent_from_prompt_and_repository": True,
            "independent_rubric": True,
        },
        **{
            name: _artifact(tmp_path, f"{name}.txt", raw)
            for name, raw in private.items()
        },
        "rubric": _artifact(
            tmp_path,
            "rubric.json",
            {
                "schema_version": 1,
                "kind": "answer_use_rubric",
                "required_facts_total": 2,
                "metrics": list(evaluator.ANSWER_METRICS),
                "private_rubric_text": "PRIVATE_RUBRIC",
            },
        ),
    }
    registration_ref = _artifact(tmp_path, "registration.json", registration)
    paths = []
    for position, condition in enumerate(registration["run_order"]):
        answer = _artifact(
            tmp_path, f"{condition}-answer.txt", f"PRIVATE_ANSWER_{condition}".encode()
        )
        review = {
            "schema_version": 1,
            "kind": "independent_answer_review",
            "registration_sha256": registration_ref["sha256"],
            "answer_sha256": answer["sha256"],
            "rubric_sha256": registration["rubric"]["sha256"],
            "ground_truth_sha256": registration["ground_truth"]["sha256"],
            "conversation_id": f"PRIVATE_CONVERSATION_{position}",
            "reviewer_id": registration["reviewer_id"],
            "reviewed_at": "2026-10-08T00:30:00+00:00",
            "independence_attested": True,
            "condition_blinded_attested": True,
            "observations": {
                "required_facts_used": position * 2,
                "stale_intrusion_count": 1 - position,
                "justified_abstention": None,
                "task_success": bool(position),
                "repeated_work_count": 1 - position,
            },
            "private_review_notes": "PRIVATE_REVIEW",
        }
        run = {
            "schema_version": 1,
            "kind": "recorded_answer_run",
            "registration_sha256": registration_ref["sha256"],
            "condition": condition,
            "anisguard_context": condition == "assisted",
            **{
                name: registration[name]
                for name in ("host", "host_version", "model", "effort")
            },
            "conversation_id": f"PRIVATE_CONVERSATION_{position}",
            "answer_author_id": "fixture_answer_author",
            "started_at": f"2026-10-08T00:{1 + position * 10:02d}:00Z",
            "completed_at": f"2026-10-08T00:{5 + position * 10:02d}:00Z",
            "attestations": dict.fromkeys(evaluator.RUN_ATTESTATIONS, True),
            "prompt": registration["prompt"],
            "source_state": registration["source_state"],
            "answer": answer,
            "review": _artifact(tmp_path, f"{condition}-review.json", review),
        }
        paths.append(
            tmp_path / _artifact(tmp_path, f"{condition}-run.json", run)["path"]
        )
    return tmp_path / "registration.json", paths


def _rewrite(path, update):
    record = json.loads(path.read_bytes())
    update(record)
    path.write_text(json.dumps(record))


def _update_review(run_path, update):
    run = json.loads(run_path.read_bytes())
    review_path = run_path.parent / run["review"]["path"]
    _rewrite(review_path, update)
    run["review"]["sha256"] = hashlib.sha256(review_path.read_bytes()).hexdigest()
    run_path.write_text(json.dumps(run))


def _identical_answer_pair(tmp_path):
    registration, runs = _pair(tmp_path)
    answer = _artifact(tmp_path, "shared-answer.txt", b"PRIVATE_IDENTICAL_ANSWER")
    for path in runs:
        _rewrite(path, lambda run: run.update({"answer": answer}))
        _update_review(
            path,
            lambda review: review.update(
                {
                    "answer_sha256": answer["sha256"],
                }
            ),
        )
    return registration, runs


def test_identical_answers_preserve_separately_bound_run_observations(tmp_path):
    registration, runs = _identical_answer_pair(tmp_path)
    report = evaluator.evaluate_answer_use(registration, runs)
    baseline = report["rows"]["host_only"]
    assisted = report["rows"]["assisted"]
    assert (
        baseline["verified_artifacts"]["answer"]
        == assisted["verified_artifacts"]["answer"]
    )
    assert (
        baseline["verified_artifacts"]["review"]
        != assisted["verified_artifacts"]["review"]
    )
    assert baseline["observations"]["repeated_work_count"] == 1
    assert assisted["observations"]["repeated_work_count"] == 0
    assert "PRIVATE_CONVERSATION" not in json.dumps(report)


@pytest.mark.parametrize("reuse", ["reuse", "swap"])
def test_identical_answers_reject_reused_or_swapped_run_reviews(tmp_path, reuse):
    registration, runs = _identical_answer_pair(tmp_path)
    records = [json.loads(path.read_bytes()) for path in runs]
    if reuse == "reuse":
        records[1]["review"] = records[0]["review"]
    else:
        records[0]["review"], records[1]["review"] = (
            records[1]["review"],
            records[0]["review"],
        )
    for path, record in zip(runs, records):
        path.write_text(json.dumps(record))
    with pytest.raises(
        evaluator.ContinuityEvaluationError, match="review: frozen contract mismatch"
    ):
        evaluator.evaluate_answer_use(registration, runs)


def test_offline_pair_measures_review_annotations_and_preserves_private_files(tmp_path):
    registration, runs = _pair(tmp_path)
    before = {path.name: path.read_bytes() for path in tmp_path.iterdir()}

    report = evaluator.evaluate_answer_use(registration, runs)

    assert report["status"] == "harness_source_verified_pilot_open"
    assert report["answer_use"]["status"] == "partially_measured"
    assert report["answer_use"]["independent_observations"]["required_facts_used"] == {
        "observed_runs": 2,
        "total": 2,
    }
    assert report["answer_use"]["independent_observations"]["justified_abstention"] == {
        "observed_runs": 0,
        "total": None,
    }
    for condition in ("host_only", "assisted"):
        row = report["rows"][condition]
        answer_path = tmp_path / f"{condition}-answer.txt"
        assert row["verified_artifacts"]["answer"] == {
            "sha256": hashlib.sha256(answer_path.read_bytes()).hexdigest(),
            "bytes": len(answer_path.read_bytes()),
        }
        assert row["packet_bytes"] is None
        assert row["usage"] == {"status": "not_measured"}
    serialized = json.dumps(report)
    assert "PRIVATE_" not in serialized
    assert str(tmp_path) not in serialized
    assert "fixture_model" not in serialized
    assert (
        report["evidence_boundary"]["freshness_and_independence"]
        == "caller_attestations_only"
    )
    for name in (
        "natural_pilot_accepted",
        "current_client_behavior_accepted",
        "causal_benefit_established",
        "savings_established",
    ):
        assert report[name] is False
    assert before == {path.name: path.read_bytes() for path in tmp_path.iterdir()}


@pytest.mark.parametrize(
    "field,value",
    [
        ("host", "different"),
        ("host_version", "different"),
        ("model", "different"),
        ("effort", "different"),
        ("anisguard_context", True),
        ("registration_sha256", "0" * 64),
    ],
)
def test_rejects_unmatched_pair_contract(tmp_path, field, value):
    registration, runs = _pair(tmp_path)
    _rewrite(runs[0], lambda run: run.update({field: value}))
    with pytest.raises(evaluator.ContinuityEvaluationError, match="contract mismatch"):
        evaluator.evaluate_answer_use(registration, runs)


@pytest.mark.parametrize("field", ["prompt", "source_state"])
def test_rejects_changed_actual_prompt_or_source_snapshot(tmp_path, field):
    registration, runs = _pair(tmp_path)
    _rewrite(
        runs[0],
        lambda run: run.update(
            {
                field: _artifact(tmp_path, "different.txt", b"PRIVATE_DIFFERENCE"),
            }
        ),
    )
    with pytest.raises(evaluator.ContinuityEvaluationError, match="frozen artifact"):
        evaluator.evaluate_answer_use(registration, runs)


@pytest.mark.parametrize("name", evaluator.RUN_ATTESTATIONS)
def test_rejects_tainted_or_nonfresh_run(tmp_path, name):
    registration, runs = _pair(tmp_path)
    _rewrite(runs[0], lambda run: run["attestations"].update({name: False}))
    with pytest.raises(evaluator.ContinuityEvaluationError, match="tainted"):
        evaluator.evaluate_answer_use(registration, runs)


@pytest.mark.parametrize(
    "change,error",
    [
        ({"started_at": "2026-10-08T00:00:00Z"}, "registration must precede"),
        ({"started_at": "2026-10-08T00:01:00"}, "timezone"),
        ({"completed_at": "2026-10-08T00:12:00Z"}, "preregistered order"),
        ({"conversation_id": "PRIVATE_CONVERSATION_1"}, "must be distinct"),
        ({"answer_author_id": "independent_fixture_reviewer"}, "both answer authors"),
    ],
)
def test_rejects_order_identity_and_independence_violations(tmp_path, change, error):
    registration, runs = _pair(tmp_path)
    _rewrite(runs[0], lambda run: run.update(change))
    with pytest.raises(evaluator.ContinuityEvaluationError, match=error):
        evaluator.evaluate_answer_use(registration, runs)


def test_registration_is_validated_before_any_run_is_opened(tmp_path):
    registration, _runs = _pair(tmp_path)
    _rewrite(registration, lambda record: record.update({"status": "draft"}))
    with pytest.raises(evaluator.ContinuityEvaluationError, match="registration"):
        evaluator.evaluate_answer_use(registration, [tmp_path / "absent.json"] * 2)


@pytest.mark.parametrize("number", [0, 1, 3])
def test_requires_exactly_two_recorded_runs(tmp_path, number):
    registration, runs = _pair(tmp_path)
    with pytest.raises(evaluator.ContinuityEvaluationError, match="exactly two"):
        evaluator.evaluate_answer_use(registration, (runs + runs)[:number])


@pytest.mark.parametrize("target", ["answer", "review", "rubric", "ground_truth"])
def test_rejects_artifact_drift_without_echoing_private_text(tmp_path, target):
    registration, runs = _pair(tmp_path)
    record_path = registration if target in ("rubric", "ground_truth") else runs[0]
    record = json.loads(record_path.read_bytes())
    (tmp_path / record[target]["path"]).write_bytes(b"PRIVATE_CHANGED_TEXT")
    with pytest.raises(
        evaluator.ContinuityEvaluationError, match="hash mismatch"
    ) as error:
        evaluator.evaluate_answer_use(registration, runs)
    assert "PRIVATE" not in str(error.value)
    assert str(tmp_path) not in str(error.value)


@pytest.mark.parametrize(
    "update,error",
    [
        ({"answer_sha256": "0" * 64}, "review answer"),
        ({"rubric_sha256": "0" * 64}, "review"),
        ({"ground_truth_sha256": "0" * 64}, "review"),
        ({"independence_attested": False}, "review"),
        ({"condition_blinded_attested": False}, "review"),
        ({"reviewed_at": "2026-10-08T00:10:00Z"}, "follow both runs"),
    ],
)
def test_rejects_unbound_or_nonindependent_reviews(tmp_path, update, error):
    registration, runs = _pair(tmp_path)
    _update_review(runs[0], lambda review: review.update(update))
    with pytest.raises(evaluator.ContinuityEvaluationError, match=error):
        evaluator.evaluate_answer_use(registration, runs)


@pytest.mark.parametrize(
    "field,value",
    [
        ("required_facts_used", True),
        ("required_facts_used", 3),
        ("stale_intrusion_count", -1),
        ("repeated_work_count", 1.0),
        ("task_success", 1),
        ("justified_abstention", "yes"),
    ],
)
def test_rejects_invalid_independent_annotation_types(tmp_path, field, value):
    registration, runs = _pair(tmp_path)
    _update_review(
        runs[0], lambda review: review["observations"].update({field: value})
    )
    with pytest.raises(evaluator.ContinuityEvaluationError, match="review"):
        evaluator.evaluate_answer_use(registration, runs)


@pytest.mark.parametrize("missing", ["answer", "review", "fresh_conversation"])
def test_missing_evidence_is_unmeasured_never_zero_or_success(tmp_path, missing):
    registration, runs = _pair(tmp_path)
    for path in runs:

        def remove(run):
            if missing in evaluator.RUN_ATTESTATIONS:
                run["attestations"].pop(missing)
            else:
                run.pop(missing)

        _rewrite(path, remove)
    report = evaluator.evaluate_answer_use(registration, runs)
    assert report["answer_use"]["status"] == "not_measured"
    assert all(
        item == {"observed_runs": 0, "total": None}
        for item in report["answer_use"]["independent_observations"].values()
    )
    assert all(
        row["answer_use_status"] == "not_measured" for row in report["rows"].values()
    )


def test_optional_packet_bytes_and_sourced_usage_remain_separate(tmp_path):
    registration, runs = _pair(tmp_path)
    run = json.loads(runs[1].read_bytes())
    usage = {
        "schema_version": 1,
        "kind": "recorded_usage",
        "origin": "host_reported",
        "captured_at": "2026-10-08T00:31:00Z",
        **{
            name: run[name]
            for name in ("registration_sha256", "conversation_id", "condition")
        },
        "input_tokens": 25,
        "output_tokens": None,
        "billed_amount": None,
        "currency": None,
        "record": _artifact(tmp_path, "usage-source.txt", b"PRIVATE_TELEMETRY"),
    }
    _rewrite(
        runs[1],
        lambda run: run.update(
            {
                "packet": _artifact(tmp_path, "packet.txt", b"PRIVATE_PACKET"),
                "usage": _artifact(tmp_path, "usage.json", usage),
            }
        ),
    )
    report = evaluator.evaluate_answer_use(registration, runs)
    assert report["rows"]["assisted"]["packet_bytes"] == len(b"PRIVATE_PACKET")
    assert report["rows"]["host_only"]["packet_bytes"] is None
    recorded = report["rows"]["assisted"]["usage"]
    assert recorded["input_tokens"] == 25
    assert recorded["output_tokens"] is None
    assert recorded["billed_amount"] is None
    assert recorded["provenance"] == "caller_attributed_hash_bound_record"
    assert recorded["source_record"]["sha256"] == usage["record"]["sha256"]
    assert report["savings_established"] is False
    assert "PRIVATE" not in json.dumps(report)


@pytest.mark.parametrize(
    "change",
    [
        {"origin": "local_estimate"},
        {"input_tokens": True},
        {"output_tokens": -1},
        {"conversation_id": "different"},
        {"registration_sha256": "0" * 64},
        {"condition": "host_only"},
        {"captured_at": "2026-10-08T00:01:00Z"},
        {"billed_amount": "NaN", "currency": "USD"},
    ],
)
def test_rejects_unsourced_or_unmatched_usage(tmp_path, change):
    registration, runs = _pair(tmp_path)
    run = json.loads(runs[1].read_bytes())
    usage = {
        "schema_version": 1,
        "kind": "recorded_usage",
        "origin": "provider_reported",
        "captured_at": "2026-10-08T00:31:00Z",
        **{
            name: run[name]
            for name in ("registration_sha256", "conversation_id", "condition")
        },
        "record": _artifact(tmp_path, "usage-source.txt", b"PRIVATE_USAGE"),
        **change,
    }
    _rewrite(
        runs[1],
        lambda record: record.update(
            {
                "usage": _artifact(tmp_path, "usage.json", usage),
            }
        ),
    )
    with pytest.raises(evaluator.ContinuityEvaluationError, match="usage"):
        evaluator.evaluate_answer_use(registration, runs)


def test_reverse_preregistered_order_is_accepted_without_retrieval_or_judging(
    tmp_path,
    monkeypatch,
):
    registration, runs = _pair(tmp_path, ["assisted", "host_only"])

    def forbid_retrieval(*args, **kwargs):
        raise AssertionError("Offline mode must never invoke retrieval")

    monkeypatch.setattr(
        evaluator.conversation_insights, "sample_conversation_context", forbid_retrieval
    )
    report = evaluator.evaluate_answer_use(registration, list(reversed(runs)))
    assert list(report["rows"]) == ["assisted", "host_only"]
    assert (
        report["answer_use"]["independent_observations"]["required_facts_used"]["total"]
        == 2
    )


def test_answer_text_is_never_used_as_a_scoring_substring(tmp_path):
    registration, runs = _pair(tmp_path)
    before = evaluator.evaluate_answer_use(registration, runs)
    changed = _artifact(tmp_path, "host_only-answer.txt", b"No fixture marker or gold")
    _rewrite(runs[0], lambda run: run.update({"answer": changed}))
    _update_review(
        runs[0],
        lambda review: review.update(
            {
                "answer_sha256": changed["sha256"],
            }
        ),
    )
    after = evaluator.evaluate_answer_use(registration, runs)
    assert before["answer_use"] == after["answer_use"]
    assert (
        before["rows"]["host_only"]["verified_artifacts"]["answer"]
        != after["rows"]["host_only"]["verified_artifacts"]["answer"]
    )


def test_explicit_cli_mode_preserves_default_legacy_path(tmp_path, monkeypatch, capsys):
    registration, runs = _pair(tmp_path)
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "evaluate",
            "--answer-use",
            "--registration",
            str(registration),
            "--run",
            str(runs[0]),
            "--run",
            str(runs[1]),
        ],
    )
    assert evaluator.main() == 0
    assert json.loads(capsys.readouterr().out)["mode"] == "offline_paired_answer_use"
    monkeypatch.setattr(sys, "argv", ["evaluate"])
    assert evaluator.main() == 0
    report = json.loads(capsys.readouterr().out)
    assert report["status"] == "passed"
    assert report["answer_use"]["status"] == "not_measured"


def test_cli_requires_explicit_mode_and_sanitizes_invalid_evidence(
    tmp_path,
    monkeypatch,
    capsys,
):
    registration, runs = _pair(tmp_path)
    monkeypatch.setattr(sys, "argv", ["evaluate", "--registration", str(registration)])
    with pytest.raises(SystemExit) as error:
        evaluator.main()
    assert error.value.code == 2
    capsys.readouterr()
    (tmp_path / "host_only-answer.txt").write_bytes(b"PRIVATE_DRIFT")
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "evaluate",
            "--answer-use",
            "--registration",
            str(registration),
            "--run",
            str(runs[0]),
            "--run",
            str(runs[1]),
        ],
    )
    assert evaluator.main() == 2
    output = capsys.readouterr().out
    assert json.loads(output)["status"] == "invalid_evidence"
    assert "PRIVATE" not in output
    assert str(tmp_path) not in output
