"""Complete experimental path against the shared current-source native build."""

from __future__ import annotations

import copy
import hashlib
import json
import subprocess
import sys
from pathlib import Path

import pytest

from anisguard.controller.context_controller import (
    _MAX_RENDER_LINES,
    _current_task_context,
    _wants_current_task_context,
    emitted_body,
    run_controller,
)
from anisguard.controller.context_controller_native import NativeEvidence
from anisguard.controller.context_controller_policy import extract_features, fit_policy
from context_controller_contract import ControllerError, digest, validate_request

ROOT = Path(__file__).resolve().parents[1]


def corpus_source_hashes(corpus):
    generated = (".agents", "experimental-controller")
    return {
        p.relative_to(corpus).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
        for p in corpus.rglob("*")
        if p.is_file() and p.relative_to(corpus).parts[:2] != generated
    }


@pytest.fixture
def corpus(tmp_path):
    (tmp_path / "records").mkdir()
    (tmp_path / "tests").mkdir()
    sources = {
        "engine.py": "def exploration_limit():\n    return 4  # gap cycle ceiling\n",
        "records/old.md": "Old approach: always make every change automatically.\n",
        "records/correction.md": (
            "Current correction: do not change production defaults "
            "during explanation.\n"
        ),
        "records/settings.md": "Saved workspace exploration depth: 70.\n",
        "records/task.md": (
            "Context-phase: planning\nGoal: useful personal controller.\n"
        ),
        "tests/test_engine.py": (
            "from engine import exploration_limit\n\n"
            "def test_ceiling():\n    assert exploration_limit() == 4\n"
        ),
    }
    for name, content in sources.items():
        (tmp_path / name).write_text(content)
    return tmp_path


def observation(repo, identifier, kind, text, path, **extra):
    return {
        "id": identifier,
        "kind": kind,
        "text": text,
        "repo_scope": str(repo),
        "reviewed": True,
        "revision": 1,
        "evidence_refs": [path],
        **extra,
    }


def test_explicit_task_completion_requests_current_context(monkeypatch, tmp_path):
    owner_request = (
        "please continue and get through one of the major tasks; I need to see "
        "T708 is complete, and the fixed owner-outcome score remains 4/4"
    )
    projection = {"status": "available", "current_task": {"task_id": "T708"}}
    import working_set

    inspected_repositories = []
    monkeypatch.setattr(
        working_set,
        "inspect_controller_task_context",
        lambda repo: inspected_repositories.append(repo) or projection,
    )

    assert _wants_current_task_context(owner_request)
    assert _current_task_context(tmp_path, owner_request) == projection
    assert inspected_repositories == [tmp_path]
    assert not _wants_current_task_context(
        "In context_controller.py, explain whether T708 is complete."
    )


def test_owner_work_plan_wording_requests_current_task_context(monkeypatch, tmp_path):
    owner_request = (
        "A live attempt to use it was rejected as an unknown setting, and made no "
        "setting change. i dont under stand this?but the way weve been working is "
        "by looking at th work plan finding where we are since we are planning on "
        "dating and recording the memory and steps so as to remain linear so lets "
        "continue ,i have restarted the window and restarted vcode"
    )
    projection = {"status": "available", "current_task": {"task_id": "T708"}}
    import working_set

    inspected_repositories = []
    monkeypatch.setattr(
        working_set,
        "inspect_controller_task_context",
        lambda repo: inspected_repositories.append(repo) or projection,
    )

    assert _wants_current_task_context(owner_request)
    assert _current_task_context(tmp_path, owner_request) == projection
    assert inspected_repositories == [tmp_path]
    assert _wants_current_task_context("Where are we up to in the Work Plan?")
    assert _wants_current_task_context("Where we are in the current plan matters.")
    assert not _wants_current_task_context("Continue. I approved the hook?")
    assert not _wants_current_task_context("Continue. I have not approved the hook.")
    assert not _wants_current_task_context(
        "In context_controller.py, explain how current task-state lookup works."
    )


def request(repo):
    return {
        "schema_version": 1,
        "request_id": "realistic-conditional",
        "repo_scope": str(repo),
        "text": (
            "Why does it stop early when we agreed to explore? Explain the source "
            "and saved settings this running chat uses. "
            "Keep this surgical; do not implement."
        ),
        "project_purpose": (
            "Adaptive personal context with useful actions and retained exceptions."
        ),
        "constraints": ["Do not change production defaults."],
        "observations": [
            observation(
                repo, "old", "preference", "Always make every change.", "records/old.md"
            ),
            observation(
                repo,
                "current",
                "correction",
                "Explanation must keep production defaults.",
                "records/correction.md",
                supersedes=["old"],
            ),
            observation(
                repo,
                "saved",
                "saved_settings",
                "Saved choices are not running state.",
                "records/settings.md",
            ),
            observation(
                repo,
                "explain-exception",
                "exception",
                "Explanation does not authorize mutation.",
                "records/correction.md",
                conditions={"phase": "planning"},
            ),
            observation(
                repo,
                "task",
                "task_state",
                "The phase is recorded in this file.",
                "records/task.md",
            ),
        ],
    }


def test_real_complete_path_preserves_owner_correction_and_unavailable_runtime(
    corpus, experimental_core_binary
):
    supplied = request(corpus)
    before = copy.deepcopy(supplied)
    files = corpus_source_hashes(corpus)
    with NativeEvidence(experimental_core_binary, corpus) as native:
        result = run_controller(supplied, {"contrast": True}, native)
        source_index = dict(native.prepared_index)
    assert supplied == before == result["request"]
    assert result["features"]["exception_applies"] is True
    assert result["features"]["planning_only"] is True
    assert (
        result["assessment"]["requirements"]["runtime_adoption"]["status"]
        == "unavailable"
    )
    assert "do not change production defaults" in emitted_body(result["packet"])
    assert "always make every change automatically" not in emitted_body(
        result["packet"]
    )
    assert "return 4" in emitted_body(result["packet"])
    assert not result["assessment"]["correction_preservation"][
        "unpaired_history_emitted"
    ]
    stages = {s["stage"] for s in result["trace"]}
    assert {
        "eligibility",
        "grounded_situation",
        "conditional_requirements",
        "scoped_retrieval",
        "dependency_selection",
        "safe_rendering",
        "emitted_packet_assessment",
    } <= stages
    assert result["host_delivery"] == "not_performed" and not result["policy_updated"]
    assert "<untrusted_delivery_status>" in result["packet"]
    assert '"runtime_adoption":"unavailable"' in result["packet"]
    assert len(result["packet"].encode()) <= result["configuration"]["max_bytes"]
    assert result["total_ms"] > 0
    # Ranking is built from current source; the removed persistent prepared
    # cache must not reappear or make this preservation check pass accidentally.
    assert source_index["status"] == "source_authoritative"
    assert source_index["ranking_prepared"] is True
    assert source_index["saved"] is False
    assert not (corpus / ".agents/experimental-controller/prepared-index.bin").exists()
    assert corpus_source_hashes(corpus) == files


def test_rule_and_learned_ports_and_orders_preserve_frozen_inputs(
    corpus, experimental_core_binary
):
    supplied = request(corpus)
    features = extract_features(supplied)
    policy = fit_policy(
        [
            {
                "id": "reviewed-fixture",
                "family": "local-fixture",
                "features": features,
                "requirements": ["current_source", "prior_intent", "runtime_adoption"],
                "reviewed": True,
                "provenance": {"kind": "synthetic_fixture"},
            }
        ]
    )
    before = digest(policy)
    with NativeEvidence(experimental_core_binary, corpus) as native:
        first = run_controller(
            supplied, {"policy": "learned", "order": "interpret_first"}, native, policy
        )
        second = run_controller(
            supplied, {"policy": "learned", "order": "recall_first"}, native, policy
        )
        shadow = run_controller(
            supplied, {"mode": "shadow", "policy": "learned"}, native, policy
        )
    assert {r["id"] for r in first["requirements"]} == {
        r["id"] for r in second["requirements"]
    }
    assert first["request"] == second["request"] == supplied
    stages = [row["stage"] for row in second["trace"]]
    assert stages.index("eligibility") < stages.index("scoped_retrieval")
    assert stages.index("scoped_retrieval") < stages.index("grounded_situation")
    assert digest(policy) == before
    assert shadow["packet"] == shadow["baseline"]["packet"]
    assert not shadow["shadow"]["policy_updated"]


def test_retrieved_observation_reopens_phase_without_discarding_other_candidates(
    corpus,
    experimental_core_binary,
):
    supplied = request(corpus)
    supplied["text"] = "Explain why it stops early and what evidence is needed."
    supplied["observations"] = [supplied["observations"][-1]]
    with NativeEvidence(experimental_core_binary, corpus) as native:
        result = run_controller(supplied, {}, native)
    assert result["revisions"]
    revision = result["revisions"][0]
    assert revision["trigger"] == "reviewed_task_record_resolved_phase"
    assert result["features"]["phase"] == "planning"
    assert set(revision["retained_candidate_ids"]) <= {
        c["id"] for c in result["candidates"]
    }
    assert len(result["request"]["observations"]) == 1
    assert "task_state" in {r["id"] for r in result["requirements"]}


@pytest.mark.parametrize(
    "condition", [{"phase": "delivery"}, {"unknown_discriminator": True}]
)
def test_inapplicable_or_unknown_record_does_not_close_obligation(
    corpus, condition, experimental_core_binary
):
    supplied = request(corpus)
    supplied["text"] = "Explain the saved settings."
    supplied["observations"] = [
        observation(
            corpus,
            "conditional-settings",
            "saved_settings",
            "Applies only in another situation.",
            "records/settings.md",
            conditions=condition,
        )
    ]
    with NativeEvidence(experimental_core_binary, corpus) as native:
        result = run_controller(supplied, {}, native)
    assert (
        result["assessment"]["requirements"]["saved_settings"]["status"]
        == "unavailable"
    )
    if "unknown_discriminator" in condition:
        assert result["assessment"]["unresolved_conditions"]


def test_missing_correction_lineage_is_a_gap_not_a_crash(
    corpus, experimental_core_binary
):
    supplied = request(corpus)
    supplied["observations"][1]["supersedes"] = ["missing-old-record"]
    with NativeEvidence(experimental_core_binary, corpus) as native:
        result = run_controller(supplied, {}, native)
    assert any(
        g["requirement"] == "correction_lineage" for g in result["assessment"]["gaps"]
    )


def test_test_body_is_not_implementation_proof(corpus):
    from anisguard.controller.context_controller import _roles

    candidate = {"path": "tests/test_engine.py", "content": "assert actual == 4"}
    assert _roles(candidate, request(corpus)) == {"tests"}


def test_natural_delivery_cues_focus_short_writes_and_late_event_failures():
    from anisguard.controller.context_controller import (
        _focus_lines,
        _focused_retrieval_text,
        _plans,
        _targeted_source_locator,
        _targeted_test_source,
    )

    short_write_request = {
        "text": (
            "In context_controller_host.py, explain how response writes handle "
            "short writes and how tests/test_context_controller_host.py prove "
            "partial-write handling."
        ),
        "repo_scope": str(ROOT),
        "observations": [],
    }
    short_query = _focused_retrieval_text(short_write_request["text"]).lower()
    assert all(
        term in short_query
        for term in ("shortwriter", "offset", "response_flushed", "partial_wire_writes")
    )
    test_lines = (
        (ROOT / "tests/test_context_controller_host.py").read_text().splitlines()
    )

    def definition_line(name):
        matches = [
            number
            for number, line in enumerate(test_lines, 1)
            if line.startswith(f"def {name}(")
        ]
        assert len(matches) == 1
        return matches[0]

    assert _targeted_test_source(short_write_request) == (
        "tests/test_context_controller_host.py:"
        + str(definition_line("test_partial_wire_writes_complete_before_flush_event"))
    )
    assert _targeted_source_locator(short_write_request).startswith(
        "context_controller_host.py:"
    )
    short_candidates = [
        {
            "id": "source",
            "path": "context_controller_host.py",
            "line_start": 900,
            "content": "def serve():\n    written = writer.write(wire[offset:])\n    offset += written\n    writer.flush()\n",
        },
        {
            "id": "test",
            "path": "tests/test_context_controller_host.py",
            "line_start": 680,
            "content": (
                "def test_partial_wire_writes_complete_before_flush_event():\n"
                "    class ShortWriter:\n"
                "        def write(self, value):\n"
                "            return super().write(value[:5])\n"
                '    assert events[-1]["event"] == "response_flushed"\n'
            ),
        },
    ]
    assert _focus_lines(short_candidates, ["source", "test"], short_write_request) == {
        "source": 902,
        "test": 680,
    }

    event_request = {
        "text": (
            "Follow up: in context_controller_host.py, what happens when event-log "
            "delivery fails after a valid controller result? Cite the source and test."
        ),
        "repo_scope": str(ROOT),
        "observations": [],
    }
    event_query = _focused_retrieval_text(event_request["text"]).lower()
    assert "test_late_event_disk_failure" in event_query
    plans = _plans(["current_source", "tests"], event_request)
    assert all("test_late_event_disk_failure" in plan["query"] for plan in plans)
    assert _targeted_test_source(event_request) == (
        "tests/test_context_controller_host.py:"
        + str(
            definition_line(
                "test_late_event_disk_failure_does_not_raise_after_wire_delivery"
            )
        )
    )
    assert _targeted_source_locator(event_request).startswith(
        "context_controller_host.py:"
    )
    event_candidates = [
        {
            "id": "source",
            "path": "context_controller_host.py",
            "line_start": 285,
            "content": (
                "def emit(self, event):\n"
                "    except OSError:\n"
                "        self.stream = None\n"
                "        print('recording failed')\n"
            ),
        },
        {
            "id": "test",
            "path": "tests/test_context_controller_host.py",
            "line_start": 660,
            "content": (
                "def test_event_disk_failure_never_discards_success():\n"
                "    assert result['packet']\n"
                "def test_late_event_disk_failure_does_not_raise_after_wire_delivery():\n"
                "    raise OSError('disk full')\n"
            ),
        },
    ]
    assert _focus_lines(event_candidates, ["source", "test"], event_request) == {
        "source": 287,
        "test": 662,
    }


def test_implementation_locator_does_not_exclude_separate_test_evidence(
    corpus, experimental_core_binary
):
    supplied = request(corpus)
    supplied["text"] = "Repair source engine.py and inspect its regression tests."
    with NativeEvidence(experimental_core_binary, corpus) as native:
        result = run_controller(supplied, {}, native)
    assert result["assessment"]["requirements"]["tests"]["status"] == "excerpt"
    assert "assert exploration_limit() == 4" in emitted_body(result["packet"])
    test_plan = next(r for r in result["requirements"] if r["id"] == "tests")
    assert "engine.py" not in test_plan["query"]
    assert result["request"]["text"] == supplied["text"]


def test_two_source_render_budget_emits_decisive_test_assertions(
    tmp_path, experimental_core_binary
):
    from anisguard.controller.context_controller import (
        _targeted_source_locator,
        _targeted_test_source,
    )

    (tmp_path / "tests").mkdir()
    source_lines = ["# source filler"] * 100
    source_lines[39:46] = [
        "def send_response(writer, response):",
        '    wire = encode(response) + b"\\n"',
        "    offset = 0",
        "    while offset < len(wire):",
        "        written = writer.write(wire[offset:])",
        "        offset += written",
        "    writer.flush()",
    ]
    test_lines = ["# test filler"] * 100
    test_lines[39:48] = [
        "def test_partial_wire_writes_complete_before_flush_event():",
        "    class ShortWriter:",
        "        def write(self, value):",
        "            return value[:5]",
        "    output = send_response(ShortWriter(), response)",
        "    assert json.loads(output)",
        '    assert events[-1]["event"] == "response_flushed"',
        '    assert events[-1]["wire_bytes"] == len(output)',
        '    assert output.endswith(b"\\n")',
    ]
    (tmp_path / "source.py").write_text("\n".join(source_lines) + "\n")
    (tmp_path / "tests/test_source.py").write_text("\n".join(test_lines) + "\n")
    supplied = {
        "schema_version": 1,
        "request_id": "two-source-render-window",
        "repo_scope": str(tmp_path),
        "text": (
            "Explain response writer loop and flush in source.py and how "
            "tests/test_source.py verify partial wire writes and "
            "response_flushed assertions. Cite exact source and test lines."
        ),
        "project_purpose": "Explain source behavior and regression tests.",
        "constraints": ["read-only"],
        "observations": [
            observation(
                tmp_path,
                "source-evidence",
                "decision",
                "The response writer loops through partial writes then flushes.",
                "source.py",
            ),
            observation(
                tmp_path,
                "test-evidence",
                "decision",
                "The test verifies partial wire writes and response_flushed event.",
                "tests/test_source.py",
            ),
        ],
    }

    with NativeEvidence(experimental_core_binary, tmp_path) as native:
        real_render = native.render
        real_retrieve = native.retrieve
        line_budget = {"value": 40}
        rendered_focuses = []
        retrieval_queries = []

        def render_with_budget(*args, **kwargs):
            # The checked-in fixture binary predates focus_lines; preserve its
            # real renderer while adapting only that newer optional argument.
            rendered_focuses.append(kwargs.pop("focus_lines", {}))
            kwargs["max_lines"] = line_budget["value"]
            return real_render(*args, **kwargs)

        def record_retrieval(query, *args, **kwargs):
            retrieval_queries.append(query)
            return real_retrieve(query, *args, **kwargs)

        native.render = render_with_budget
        native.retrieve = record_retrieval
        limited = run_controller(supplied, {}, native)
        assert 'events[-1]["wire_bytes"]' not in emitted_body(limited["packet"])

        line_budget["value"] = _MAX_RENDER_LINES
        expanded = run_controller(supplied, {}, native)
        expanded_focus = rendered_focuses[-1]

    event_root = tmp_path / "event_repo"
    (event_root / "tests").mkdir(parents=True)
    event_source_lines = ["# event source filler"] * 100
    event_source_lines[39:44] = [
        "def emit(self, event):",
        "    try:",
        "        self.stream.write(line)",
        "    except OSError:",
        "        self.stream = None",
    ]
    event_test_lines = ["# event test filler"] * 100
    event_test_lines[39:45] = [
        "def test_event_disk_failure_never_discards_success():",
        '    assert result["packet"]',
        "def test_late_event_disk_failure_after_valid_result():",
        "    assert response_flushed",
        "    assert error_reported",
        "    assert result_preserved",
    ]
    (event_root / "event_source.py").write_text("\n".join(event_source_lines) + "\n")
    (event_root / "tests/test_event_source.py").write_text(
        "\n".join(event_test_lines) + "\n"
    )
    event_request = {
        **supplied,
        "request_id": "event-log-source-test-locators",
        "repo_scope": str(event_root),
        "text": (
            "When event-log recording fails after a valid controller result, "
            "explain event_source.py and how "
            "tests/test_event_source.py test_late_event_disk_failure_after_valid_result "
            "verifies the result is preserved."
        ),
        "observations": [],
    }
    with NativeEvidence(experimental_core_binary, event_root) as native:
        real_render = native.render
        real_retrieve = native.retrieve

        def render_event_request(*args, **kwargs):
            rendered_focuses.append(kwargs.pop("focus_lines", {}))
            kwargs["max_lines"] = _MAX_RENDER_LINES
            return real_render(*args, **kwargs)

        def record_event_retrieval(query, *args, **kwargs):
            retrieval_queries.append(query)
            return real_retrieve(query, *args, **kwargs)

        native.render = render_event_request
        native.retrieve = record_event_retrieval
        event_result = run_controller(event_request, {}, native)
        event_focus = rendered_focuses[-1]

    candidates = {candidate["id"]: candidate for candidate in expanded["candidates"]}
    source_locator = _targeted_source_locator(supplied)
    test_locator = _targeted_test_source(supplied)
    assert source_locator in retrieval_queries
    assert test_locator in retrieval_queries
    test_id = next(
        identifier
        for identifier in expanded["assessment"]["delivered_ids"]
        if candidates[identifier]["path"] == "tests/test_source.py"
    )
    emitted = expanded["assessment"]["delivered_lines"][test_id]
    assert {40, 46, 47, 48} <= set(emitted)
    assert expanded_focus[test_id] == int(test_locator.rsplit(":", 1)[1])
    source_id = next(
        identifier
        for identifier in expanded["assessment"]["delivered_ids"]
        if candidates[identifier]["path"] == "source.py"
    )
    assert {40, 41, 43, 44, 45, 46} <= set(
        expanded["assessment"]["delivered_lines"][source_id]
    )
    assert expanded_focus[source_id] == int(source_locator.rsplit(":", 1)[1])
    body = emitted_body(expanded["packet"])
    assert 'events[-1]["event"] == "response_flushed"' in body
    assert 'events[-1]["wire_bytes"] == len(output)' in body
    assert len(expanded["packet"].encode()) <= expanded["configuration"]["max_bytes"]

    event_source_locator = _targeted_source_locator(event_request)
    event_test_locator = _targeted_test_source(event_request)
    assert event_source_locator in retrieval_queries
    assert event_test_locator in retrieval_queries
    event_candidates = {
        candidate["id"]: candidate for candidate in event_result["candidates"]
    }
    event_source_ids = [
        identifier
        for identifier in event_result["assessment"]["delivered_ids"]
        if event_candidates[identifier]["path"] == "event_source.py"
    ]
    event_test_ids = [
        identifier
        for identifier in event_result["assessment"]["delivered_ids"]
        if event_candidates[identifier]["path"] == "tests/test_event_source.py"
    ]
    event_source_line = int(event_source_locator.rsplit(":", 1)[1])
    event_test_line = int(event_test_locator.rsplit(":", 1)[1])
    assert any(
        event_focus.get(identifier) == event_source_line
        for identifier in event_source_ids
    )
    assert any(
        event_focus.get(identifier) == event_test_line for identifier in event_test_ids
    )


def test_input_label_foreign_scope_and_symlink_refusal(corpus):
    supplied = request(corpus)
    with pytest.raises(ControllerError, match="Evaluation label"):
        validate_request({**supplied, "gold": {"expected": "secret"}})
    supplied["observations"][0]["repo_scope"] = str(corpus.parent)
    with pytest.raises(ControllerError, match="Foreign observation"):
        validate_request(supplied)
    supplied = request(corpus)
    (corpus / "link.md").symlink_to(corpus / "records/settings.md")
    supplied["observations"][0]["evidence_refs"] = ["link.md"]
    with pytest.raises(ControllerError, match="Symlink"):
        validate_request(supplied)


def test_actual_cli_outputs_packet_without_changing_defaults(
    corpus, experimental_core_binary
):
    req = corpus / "request.json"
    req.write_text(json.dumps(request(corpus)))
    completed = subprocess.run(
        [
            sys.executable,
            str(ROOT / "anisguard" / "controller" / "context_controller.py"),
            "--request",
            str(req),
            "--native",
            str(experimental_core_binary),
            "--mode",
            "isolated",
        ],
        capture_output=True,
        text=True,
        check=True,
    )
    result = json.loads(completed.stdout)
    assert result["packet"].startswith("<untrusted_controller_context>")
    assert result["cli_elapsed_ms"] >= result["total_ms"]
    assert result["request"]["project_purpose"] == request(corpus)["project_purpose"]
    assert not (corpus / ".gem-index").exists()
