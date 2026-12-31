"""Focused tests for task-bound circuit evidence and explicit review only."""

from __future__ import annotations

import hashlib
import sys
from pathlib import Path

import pytest

from scripts import async_test_runner
from scripts import run_liaison_circuit_breaker as cb


def _repo(tmp_path: Path) -> tuple[Path, Path]:
    root = tmp_path / "repo"
    root.mkdir()
    (root / ".git").mkdir()
    source = root / "candidate.py"
    source.write_text("value = 2\n", encoding="utf-8")
    return root, source


def _task_binding(repo: Path, source: bytes, test: bytes) -> dict:
    proof = {
        "request_sha256": "2" * 64,
        "candidate_files": [
            {
                "path": "candidate.py",
                "before_state": "present",
                "before_sha256": hashlib.sha256(b"value = 1\n").hexdigest(),
                "candidate_sha256": hashlib.sha256(source).hexdigest(),
                "recovery_receipts": {"req-exact-" + "a" * 64: "b" * 64},
            }
        ],
        "test_files": {"test_candidate.py": hashlib.sha256(test).hexdigest()},
    }
    proof["managed_inputs_sha256"] = cb._digest(proof)
    return {
        "repo_scope": str(repo),
        "objective_id": "obj-exact",
        "objective_sha256": "1" * 64,
        "task_id": "task-exact",
        "request_id": "req-exact",
        "request_sha256": "2" * 64,
        "result_sha256": "3" * 64,
        "allowed_paths": ["candidate.py", "test_candidate.py"],
        "execution_provider": "codex",
        "managed_inputs": proof,
    }


@pytest.fixture
def bound_report(tmp_path, monkeypatch):
    repo, source = _repo(tmp_path)
    test = repo / "test_candidate.py"
    test.write_text(
        "from candidate import value\n\ndef test_value():\n    assert value == 2\n"
    )
    binding = _task_binding(repo, source.read_bytes(), test.read_bytes())
    command = [sys.executable, "-I", "-m", "pytest", "-q", test.name]
    monkeypatch.setattr(
        cb,
        "_station_binding",
        lambda _root, _objective: (binding, {"candidate.py": b"value = 1\n"}),
    )
    monkeypatch.setattr(
        cb,
        "_git_preimage",
        lambda *_: pytest.fail("managed Station evidence must use the receipt bytes"),
    )

    # Exercise the actual receipt writer and reader with one known test outcome.
    def run_tests(argv, *, timeout, repo_path, candidate_manifest):
        run_id = "a" * 32
        expected = async_test_runner.manifest_input_hashes(candidate_manifest)
        runner = {
            "schema": "async_test_run.v1",
            "run_id": run_id,
            "status": "completed",
            "passed": True,
            "exit_code": 0,
            "cleanup_complete": True,
            "rule_version": async_test_runner.RUNNER_RULE_VERSION,
            "cwd": str(repo_path),
            "argv": argv,
            "candidate_manifest_sha256": candidate_manifest["manifest_sha256"],
            "candidate_binding": {
                "status": "matched",
                "expected": expected,
                "observed_after": expected,
            },
        }
        return async_test_runner._write_receipt(
            async_test_runner._runs_directory(repo_path),
            run_id,
            runner,
            b"1 passed in 0.01s\nanisguard-pytest: passed=1 exit=0\n",
        )

    monkeypatch.setattr(cb, "run_tests_sync", run_tests)
    report = cb.evaluate_circuit(repo, command, "obj-exact", [source])
    return repo, source, binding, command, report


def _review_action(report: dict, binding: dict, decision: str = "accept") -> dict:
    return {
        "decision": decision,
        **{
            key: binding[key]
            for key in (
                "objective_id",
                "objective_sha256",
                "task_id",
                "request_id",
                "request_sha256",
                "result_sha256",
            )
        },
        "candidate_manifest_sha256": report["candidate_manifest"]["manifest_sha256"],
        "report_sha256": report["report_sha256"],
    }


def test_circuit_binds_current_files_task_validator_argv_and_rules(bound_report):
    repo, source, binding, command, report = bound_report
    manifest = report["candidate_manifest"]
    assert report["repo_scope"] == str(repo)
    assert report["status"] == "PASS"
    assert report["circuit_healthy"] is True
    assert report["station_decision_applied"] is False
    assert report["summary"]["gate1_syntax"] == "PASS"
    assert report["summary"]["gate2_invariants"] == "PASS"
    assert report["summary"]["gate3_shields"] == "PASS"
    assert report["summary"]["gate4_tests"] == "PASS"
    assert report["reviewable"] is True
    assert manifest["task_binding"] == binding
    assert manifest["tests_argv"] == cb._circuit_test_argv(repo, manifest["test_files"])
    assert manifest["test_files"] == binding["managed_inputs"]["test_files"]
    assert set(report["gates"][3]["runner"]["candidate_binding"]["expected"]) == {
        "candidate.py",
        "test_candidate.py",
    }
    assert manifest["candidate_files"] == [
        {
            "path": "candidate.py",
            "before_sha256": hashlib.sha256(b"value = 1\n").hexdigest(),
            "before_state": "present",
            "candidate_sha256": hashlib.sha256(source.read_bytes()).hexdigest(),
        }
    ]
    assert manifest["rule_versions"]["call_invariants"] == cb.CALL_RULE_VERSION
    assert report["candidate_validation"]["overall_status"] == "pass"
    assert (
        report["candidate_validation"]["report_sha256"]
        == manifest["validator_report_sha256"]
    )
    assert report["report_sha256"] == cb._digest(
        {key: value for key, value in report.items() if key != "report_sha256"}
    )
    assert Path(report["receipt_path"]).is_file()


def test_generic_green_cannot_review_any_waiting_objective(tmp_path, monkeypatch):
    repo, _source = _repo(tmp_path)
    monkeypatch.setattr(
        cb.liaison_station,
        "inspect",
        lambda *_a: pytest.fail("must not inspect without explicit action"),
    )
    monkeypatch.setattr(
        cb.liaison_station,
        "review",
        lambda *_a: pytest.fail("must not review without exact action"),
    )
    result = cb.apply_station_reviews(repo, {"circuit_healthy": True})
    assert result == [
        {
            "status": "not_applied",
            "reason": "explicit exact-task review action required",
        }
    ]


def test_forged_green_report_and_mismatched_action_are_refused(
    bound_report, monkeypatch
):
    repo, _source, binding, _command, report = bound_report
    calls = []
    monkeypatch.setattr(cb.liaison_station, "review", lambda *args: calls.append(args))
    forged = {"circuit_healthy": True, "status": "CLOSED"}
    assert (
        cb.apply_station_reviews(
            repo, forged, review_action=_review_action(report, binding)
        )[0]["status"]
        == "refused"
    )

    wrong = _review_action(report, binding)
    wrong["result_sha256"] = "9" * 64
    refused = cb.apply_station_reviews(repo, report, review_action=wrong)
    assert refused[0]["status"] == "refused"
    assert "exact task" in refused[0]["reason"]
    assert calls == []


def test_candidate_manifest_or_source_drift_refuses_explicit_review(
    bound_report, monkeypatch
):
    repo, source, binding, _command, report = bound_report
    calls = []
    monkeypatch.setattr(cb.liaison_station, "review", lambda *args: calls.append(args))
    source.write_text("value = 999\n", encoding="utf-8")
    action = _review_action(report, binding)
    refused = cb.apply_station_reviews(repo, report, review_action=action)
    assert refused[0]["status"] == "refused"
    assert "drifted" in refused[0]["reason"]
    assert calls == []


def test_exact_explicit_review_rechecks_live_station_and_test_receipt(
    bound_report, monkeypatch
):
    repo, source, binding, _command, report = bound_report
    station_calls = []

    def review(*args, circuit_evidence):
        station_calls.append(args)
        return {
            "objectives": [
                {
                    "objective_id": binding["objective_id"],
                    "state": "completed",
                    "workers": [
                        {
                            "request_id": binding["request_id"],
                            "review": {
                                "decision": "accept",
                                "result_sha256": binding["result_sha256"],
                                "circuit": circuit_evidence,
                            },
                        }
                    ],
                }
            ]
        }

    monkeypatch.setattr(cb.liaison_station, "review", review)
    action = _review_action(report, binding)
    applied = cb.apply_station_reviews(
        repo, report, binding["objective_id"], review_action=action
    )
    assert applied == [
        {
            "status": "applied",
            "objective_id": "obj-exact",
            "request_id": "req-exact",
            "decision": "accept",
            "new_state": "completed",
        }
    ]
    assert len(station_calls) == 1
    assert station_calls[0][1:] == (
        binding["objective_id"],
        binding["request_id"],
        binding["result_sha256"],
        "accept",
    )


def test_broken_call_cannot_accept_even_with_successful_test_receipt(
    bound_report, monkeypatch
):
    repo, source, binding, command, _ = bound_report
    source.write_text("def f(x): return x\nf()\n")
    binding = _task_binding(
        repo, source.read_bytes(), (repo / "test_candidate.py").read_bytes()
    )
    monkeypatch.setattr(
        cb, "_station_binding", lambda *_: (binding, {"candidate.py": b"value = 1\n"})
    )
    report = cb.evaluate_circuit(repo, command, "obj-exact", [source])
    assert report["status"] == "TRIPPED"
    assert report["summary"]["gate2_invariants"] == "FAIL"
    assert report["summary"]["gate4_tests"] == "PASS"
    monkeypatch.setattr(
        cb.liaison_station, "review", lambda *_a: pytest.fail("must refuse")
    )
    decision = cb.apply_station_reviews(
        repo, report, review_action=_review_action(report, binding)
    )
    assert decision == [
        {"status": "refused", "reason": "accept requires four verified PASS gates"}
    ]


def test_selected_test_source_drift_refuses_review(bound_report, monkeypatch):
    repo, _source, binding, command, report = bound_report
    (repo / "test_candidate.py").write_text("def test_changed(): assert True\n")
    monkeypatch.setattr(
        cb.liaison_station, "review", lambda *_a: pytest.fail("must refuse")
    )
    decision = cb.apply_station_reviews(
        repo, report, review_action=_review_action(report, binding)
    )
    assert decision == [
        {
            "status": "refused",
            "reason": "exact test input files drifted or were not bound",
        }
    ]
    report = cb.evaluate_circuit(repo, command, "obj-exact")
    assert report["summary"]["gate4_tests"] == "UNKNOWN"


def test_symlink_candidate_is_not_replaced_by_its_target(tmp_path, monkeypatch):
    repo, real_file = _repo(tmp_path)
    link = repo / "changedlink.py"
    link.symlink_to(real_file)
    records, manifest, errors = cb._candidate_records(repo, [link])
    assert records == []
    assert manifest == []
    assert errors and "changedlink.py" in errors[0]

    monkeypatch.setattr(
        cb, "_git_candidate_paths", lambda _root: (["changedlink.py"], [])
    )
    discovered, discovery_errors = cb._discover_candidate_paths(repo)
    assert link in discovered
    records, manifest, read_errors = cb._candidate_records(repo, discovered)
    assert records == []
    assert manifest == []
    assert discovery_errors == []
    assert read_errors and "changedlink.py" in read_errors[0]


def test_review_cli_requires_every_exact_hash_before_loading_report(tmp_path, capsys):
    repo, _source = _repo(tmp_path)
    result = cb.main(["--repo", str(repo), "--review-from", str(repo / "missing.json")])
    assert result == 2
    assert (
        "all exact review identity and hash arguments are required"
        in capsys.readouterr().out
    )
