"""Real isolated controller integration; fixture review is not owner acceptance."""

from __future__ import annotations

import ast
import hashlib
import json
import selectors
import signal
import socket
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from anisguard.controller.context_controller import (  # noqa: E402
    _choose,
    _focused_retrieval_text,
    _merge_candidate,
    _plans,
    emitted_body,
    run_controller,
)
from anisguard.controller.context_controller_config import (  # noqa: E402
    ConfigurationScopes,
    validate_profile,
)
from anisguard.controller.context_controller_engine import (  # noqa: E402
    ControllerEngine,
)
from anisguard.controller.context_controller_policy import (  # noqa: E402
    extract_features,
)
from context_controller_contract import (  # noqa: E402
    DEFAULT_CONFIG,
    ControllerError,
    delivery_budget,
    digest,
)


def test_test_plan_preserves_behavior_terms_when_scoping_to_named_files():
    request = {
        "repo_scope": str(ROOT),
        "observations": [],
        "text": (
            "Explain how a response is written completely to the host transport "
            "in context_controller_host.py and how "
            "tests/test_context_controller_host.py check partial writes."
        ),
    }

    query = _plans(["tests"], request)[0]["query"]

    assert "partial writes" in query
    assert "response" in query and "host transport" in query
    terms = set(query.split())
    assert "context_controller_host" in terms
    assert "context_controller_host.py" not in terms
    assert "how" not in terms
    assert "tests/test_context_controller_host.py" in terms
    assert {"partial", "writes", "wire", "offset", "flush"} <= terms
    assert {"ShortWriter", "response_flushed"} <= terms
    assert "test tests assert regression expected behaviour" not in query


def test_event_log_failure_query_adds_code_vocabulary_without_mutating_request():
    prompt = (
        "How does the same path handle an event-log disk failure after a valid result? "
        "Cite the relevant source and test."
    )
    request = {"repo_scope": str(ROOT), "observations": [], "text": prompt}

    focused = _focused_retrieval_text(prompt)
    plans = _plans(["current_source", "tests"], request)

    assert "event-log" in focused
    assert all(
        term in focused
        for term in (
            "emit",
            "stream",
            "self.stream",
            "self.stream = None",
            "OSError",
            "failure",
            "recording failed",
            "response_flushed",
        )
    )
    assert all(
        term in plans[0]["query"] and term in plans[1]["query"]
        for term in (
            "event-log",
            "emit",
            "stream",
            "self.stream",
            "self.stream = None",
            "OSError",
            "failure",
            "recording failed",
            "response_flushed",
        )
    )
    assert request["text"] == prompt


def _unique_line(path, marker):
    matches = [
        number
        for number, line in enumerate(path.read_text().splitlines(), 1)
        if marker in line
    ]
    assert len(matches) == 1, f"Expected one source line containing {marker!r}"
    return matches[0]


@pytest.mark.parametrize(
    ("prompt", "source_fact", "test_fact"),
    [
        (
            "Explain how a response is written completely to the host transport in "
            "context_controller_host.py and how tests/test_context_controller_host.py "
            "check partial writes. Cite exact source/test references. Keep it brief; read-only.",
            "offset += written",
            "test_partial_wire_writes_complete_before_flush_event",
        ),
        (
            "How does the same path handle an event-log disk failure after a valid "
            "result? Cite the relevant source and test.",
            "self.stream = None",
            "test_late_event_disk_failure_does_not_raise_after_wire_delivery",
        ),
    ],
)
def test_qualified_prompts_select_decisive_bodies_through_controller_path(
    prompt, source_fact, test_fact, configurable_binary, tmp_path
):
    from anisguard.controller.context_controller_native import NativeEvidence

    (tmp_path / "tests").mkdir()
    for path in (
        "context_controller_host.py",
        "tests/test_context_controller_host.py",
    ):
        target = tmp_path / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes((ROOT / path).read_bytes())
    source_lines = (tmp_path / "context_controller_host.py").read_text().splitlines()
    test_lines = (
        (tmp_path / "tests/test_context_controller_host.py").read_text().splitlines()
    )
    source_matches = [
        i for i, line in enumerate(source_lines, 1) if source_fact in line
    ]
    test_matches = [i for i, line in enumerate(test_lines, 1) if test_fact in line]
    assert len(source_matches) == 1
    assert len(test_matches) == 1
    source_line, test_line = source_matches[0], test_matches[0]
    request = {
        "schema_version": 1,
        "request_id": "selection-regression",
        "repo_scope": str(tmp_path),
        "text": prompt,
        "project_purpose": "Retrieve decisive implementation and regression evidence.",
        "observations": [],
        "constraints": [],
    }
    config = {**DEFAULT_CONFIG, "max_candidates": 12}
    with NativeEvidence(configurable_binary, tmp_path, timeout=20) as native:
        result = run_controller(request, config, native)

    body = emitted_body(result["packet"])
    assert source_fact in body
    assert test_fact in body
    assert result["assessment"]["requirements"]["current_source"]["status"] == "excerpt"
    assert result["assessment"]["requirements"]["tests"]["status"] == "excerpt"
    assert source_fact in source_lines[source_line - 1]
    assert test_fact in test_lines[test_line - 1]
    emitted = result["assessment"]["delivered_lines"]
    candidates = {candidate["id"]: candidate for candidate in result["candidates"]}
    assert any(
        candidate["path"] == "context_controller_host.py"
        and source_line in emitted.get(identifier, [])
        for identifier, candidate in candidates.items()
    )
    assert any(
        candidate["path"] == "tests/test_context_controller_host.py"
        and test_line in emitted.get(identifier, [])
        for identifier, candidate in candidates.items()
    )


@pytest.mark.parametrize(
    ("prompt", "source_content", "source_fact", "test_content", "test_fact"),
    [
        (
            "Explain how a response is written completely to the host transport in context_controller_host.py and how tests/test_context_controller_host.py check partial writes. Cite exact source/test references. Keep it brief; read-only.",
            """offset = 0
while offset < len(wire):
    written = writer.write(wire[offset:])
    if type(written) is not int or not 0 < written <= len(wire) - offset:
        raise OSError("Host transport made no valid write progress")
    offset += written
writer.flush()
""",
            "offset += written",
            """def test_partial_wire_writes_complete_before_flush_event():
    class ShortWriter(io.BytesIO):
        def write(self, value):
            return super().write(value[:5])
    assert "result" in json.loads(output.getvalue())
    assert last["event"] == "response_flushed"
""",
            "test_partial_wire_writes_complete_before_flush_event",
        ),
        (
            "How does the same path handle an event-log disk failure after a valid result? Cite the relevant source and test.",
            """except OSError as error:
    # A diagnostic failure must never discard a computed/captured turn
    self.error_type = type(error).__name__
    self.stream = None
""",
            "self.stream = None",
            """def test_late_event_disk_failure_does_not_raise_after_wire_delivery(capsys):
    class FailingEvents(io.StringIO):
        def write(self, value):
            if '"event": "response_flushed"' in value:
                raise OSError("disk full")
    assert "result" in json.loads(output.getvalue())
""",
            "test_late_event_disk_failure_does_not_raise_after_wire_delivery",
        ),
    ],
)
def test_exact_qualified_prompts_choose_source_and_test_windows_by_role_score(
    prompt, source_content, source_fact, test_content, test_fact
):
    request = {"repo_scope": str(ROOT), "observations": [], "text": prompt}
    plans = _plans(["current_source", "tests"], request)
    source_path = ROOT / "context_controller_host.py"
    test_path = ROOT / "tests/test_context_controller_host.py"
    source_marker_offset = next(
        index
        for index, line in enumerate(source_content.splitlines())
        if source_fact in line
    )
    source_locator = plans[0]["source_locator"]
    source_start = (
        int(source_locator.rsplit(":", 1)[1])
        if source_locator
        else _unique_line(source_path, source_fact) - source_marker_offset
    )
    test_definition = test_fact + "("
    test_start = _unique_line(test_path, test_definition)

    def candidate(identifier, path, start, content, score):
        return {
            "id": identifier,
            "path": path,
            "line_start": start,
            "line_end": start + len(content.splitlines()) - 1,
            "content": content,
            "score": score,
            "source_sha256": hashlib.sha256((ROOT / path).read_bytes()).hexdigest(),
        }

    source = _merge_candidate(
        None,
        candidate(
            "source-good", "context_controller_host.py", source_start, source_content, 6
        ),
        "current_source",
    )
    source = _merge_candidate(source, {**source, "score": 2}, "current_source")
    source = _merge_candidate(source, {**source, "score": 80}, "task_state")
    test = _merge_candidate(
        None,
        candidate(
            "test-good",
            "tests/test_context_controller_host.py",
            test_start,
            test_content,
            5,
        ),
        "tests",
    )
    test = _merge_candidate(test, {**test, "score": 1}, "tests")
    decoy_source = _merge_candidate(
        None,
        candidate(
            "source-decoy",
            "context_controller_host.py",
            306,
            "controller_run_turn receives a tool description and returns a result.\n",
            1,
        ),
        "current_source",
    )
    decoy_source = _merge_candidate(
        decoy_source, {**decoy_source, "score": 100}, "task_state"
    )
    decoy_test = _merge_candidate(
        None,
        candidate(
            "test-decoy",
            "tests/test_context_controller_host.py",
            343,
            "def test_controller_tool_description_is_rendered():\n    assert tool_description\n",
            1,
        ),
        "tests",
    )
    decoy_test = _merge_candidate(
        decoy_test, {**decoy_test, "score": 100}, "task_state"
    )
    candidates = [decoy_source, decoy_test, source, test]
    if "tests/test_context_controller_host.py" in prompt:
        assert plans[1]["test_target"] is not None
        # An earlier revision can have the same path and line range. Its
        # retrieval score does not make it evidence for the current test.
        stale_test = _merge_candidate(
            None,
            {**test, "id": "stale-test", "source_sha256": "0" * 64, "score": 100},
            "tests",
        )
        candidates.insert(0, stale_test)

    chosen, _ = _choose(candidates, plans, request, maximum=2)
    selected = {item["id"]: item for item in candidates}

    assert set(chosen) == {"source-good", "test-good"}
    assert source_fact in selected["source-good"]["content"]
    assert test_fact in selected["test-good"]["content"]


SHORT_WRITE_PROMPT = (
    "In context_controller_host.py, explain exactly how response writes handle "
    "short writes and how tests/test_context_controller_host.py prove "
    "partial-write handling. Cite the relevant source and test line ranges; "
    "use the delivered evidence.\n\n"
    "Active task context:\n"
    "Requested bounded comparison against the established scoped source "
    "retrieval using the same question. The repository instructions and an "
    "evidenced memory checkpoint have changed since this handle's first delivery."
)


def _short_write_corpus(tmp_path):
    for path in (
        "context_controller_host.py",
        "tests/test_context_controller_host.py",
    ):
        target = tmp_path / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes((ROOT / path).read_bytes())
    return tmp_path


def _short_write_request(repo, *, host_task_context=None):
    text = SHORT_WRITE_PROMPT
    foreground, _, original_context = SHORT_WRITE_PROMPT.partition(
        "\n\nActive task context:\n"
    )
    if host_task_context is not None:
        original_context = (
            "Requested bounded comparison against the established scoped source "
            "retrieval using the same question. The repository instructions and "
            "an evidenced memory checkpoint have changed since this handle's first delivery."
        )
        text = text.replace(original_context, host_task_context)
    return {
        "schema_version": 1,
        "request_id": "natural-short-write-selection",
        "repo_scope": str(repo),
        "text": text,
        "host_context": {
            "current_request": foreground,
            "active_task": host_task_context
            if host_task_context is not None
            else original_context,
        },
        "project_purpose": (
            "Build a usable personal AnisGuard with reliable evidence and "
            "continuity during normal coding."
        ),
        "observations": [],
        "constraints": [
            "Read-only evidence inspection; do not apply learning corrections "
            "or change code."
        ],
    }


def _short_write_target(candidate):
    content = candidate.get("content", "")
    return all(
        marker in content
        for marker in (
            "def test_partial_wire_writes_complete_before_flush_event",
            "class ShortWriter",
            "value[:5]",
            'last["event"] == "response_flushed"',
        )
    )


def _short_write_target_related(candidate):
    content = candidate.get("content", "")
    return any(
        marker in content
        for marker in (
            "def test_partial_wire_writes_complete_before_flush_event",
            "class ShortWriter",
            "value[:5]",
            'last["event"] == "response_flushed"',
        )
    )


class _ShortWriteNativeAdversary:
    """Keep native search/render real while shaping a deterministic wrong-rank case."""

    def __init__(
        self,
        native,
        *,
        omit_target=False,
        omit_from_render=False,
        partial_assertions=False,
        omit_source_target=False,
        request=None,
        decoy_path="tests/test_context_controller_host.py",
        decoy_marker=(
            "def test_run_turn_binds_bounded_host_context_without_fabricating_reviewed_memory"
        ),
    ):
        self.native = native
        self.repo = native.repo
        self.omit_target = omit_target
        self.omit_from_render = omit_from_render
        self.partial_assertions = partial_assertions
        self.omit_source_target = omit_source_target
        self.request = request or _short_write_request(Path(self.repo))
        self.decoy = self._decoy_candidate(decoy_path, decoy_marker)
        self.source_locator = _plans(["current_source"], self.request)[0][
            "source_locator"
        ]
        self.source_decoy = (
            self._source_decoy_candidate() if omit_source_target else None
        )
        self.test_target = self._test_target_lines()
        self.candidates_by_id = {}

    def _test_target_lines(self):
        path = Path(self.repo) / "tests/test_context_controller_host.py"
        tree = ast.parse(path.read_text())
        target = next(
            node
            for node in ast.walk(tree)
            if isinstance(node, ast.FunctionDef)
            and node.name == "test_partial_wire_writes_complete_before_flush_event"
        )
        assertion_lines = []

        def collect(node, *, root=False):
            if not root and isinstance(
                node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)
            ):
                return
            if isinstance(node, ast.Assert):
                assertion_lines.append(node.lineno)
            for child in ast.iter_child_nodes(node):
                collect(child)

        collect(target, root=True)
        return target.lineno, target.end_lineno, sorted(assertion_lines)

    def _decoy_candidate(self, path, marker):
        source = (Path(self.repo) / path).read_text()
        lines = source.splitlines()
        index = next(i for i, line in enumerate(lines) if marker in line)
        candidates = self.native.retrieve(
            f"{path}:{index + 1}", tier="source", limit=12
        )
        decoy = next(
            (candidate for candidate in candidates if marker in candidate["content"]),
            None,
        )
        assert decoy is not None, (
            f"Native retrieval missed decoy definition: {path}:{index + 1}"
        )
        return {**decoy, "score": 1_000_000}

    def _source_decoy_candidate(self):
        path = "context_controller_host.py"
        candidates = self.native.retrieve(f"{path}:28", tier="source", limit=12)
        decoy = next(
            (
                candidate
                for candidate in candidates
                if candidate["path"] == path and "def _tool(" in candidate["content"]
            ),
            None,
        )
        assert decoy is not None, "Native retrieval missed the source decoy window"
        return {**decoy, "score": 1_000_000}

    def __getattr__(self, name):
        return getattr(self.native, name)

    def retrieve(self, query, tier="source", limit=8, **kwargs):
        candidates = self.native.retrieve(query, tier=tier, limit=limit, **kwargs)
        if self.omit_source_target and self.source_locator:
            path, raw_line = self.source_locator.rsplit(":", 1)
            line = int(raw_line)
            candidates = [
                item
                for item in candidates
                if not (
                    item.get("path") == path
                    and item["line_start"] <= line <= item["line_end"]
                )
            ]
        if self.omit_target:
            target_ids = {
                item["id"]
                for item in candidates
                if item.get("path") == "tests/test_context_controller_host.py"
                and _short_write_target_related(item)
            }
            candidates = [item for item in candidates if item["id"] not in target_ids]
        if tier in {"source", "all"}:
            candidates = [
                item
                for item in candidates
                if item["id"] not in {self.decoy["id"]}
                and (self.source_decoy is None or item["id"] != self.source_decoy["id"])
            ]
            candidates.append(dict(self.decoy))
            if self.source_decoy is not None:
                candidates.append(dict(self.source_decoy))
        self.candidates_by_id.update({item["id"]: item for item in candidates})
        return candidates

    def render(self, query, selected_ids, **kwargs):
        if self.omit_from_render:
            kwargs["max_bytes"] = 1
        if self.partial_assertions:
            target_line, _, assertion_lines = self.test_target
            assert len(assertion_lines) > 1
            selected_ids = [
                identifier
                for identifier in selected_ids
                if self.candidates_by_id.get(identifier, {}).get("path")
                == "tests/test_context_controller_host.py"
                and _short_write_target(self.candidates_by_id[identifier])
            ]
            selected_id_set = set(selected_ids)
            kwargs["max_lines"] = assertion_lines[0] - target_line + 1
            kwargs["focus_lines"] = {
                identifier: line
                for identifier, line in kwargs.get("focus_lines", {}).items()
                if identifier in selected_id_set
            }
            kwargs["focus_lines"].update(
                {
                    **{
                        identifier: target_line + 2
                        for identifier in selected_ids
                        if self.candidates_by_id.get(identifier, {}).get("path")
                        == "tests/test_context_controller_host.py"
                        and _short_write_target(self.candidates_by_id[identifier])
                    },
                }
            )
        return self.native.render(query, selected_ids, **kwargs)


def _run_natural_short_write(
    repo,
    configurable_binary,
    *,
    omit_target=False,
    omit_from_render=False,
    partial_assertions=False,
    omit_source_target=False,
    request_override=None,
    host_task_context=None,
    decoy_path="tests/test_context_controller_host.py",
    decoy_marker=(
        "def test_run_turn_binds_bounded_host_context_without_fabricating_reviewed_memory"
    ),
):
    from anisguard.controller.context_controller_native import NativeEvidence

    native = NativeEvidence(configurable_binary, repo, timeout=20)
    request = request_override or _short_write_request(
        repo, host_task_context=host_task_context
    )
    adversarial = _ShortWriteNativeAdversary(
        native,
        omit_target=omit_target,
        omit_from_render=omit_from_render,
        partial_assertions=partial_assertions,
        omit_source_target=omit_source_target,
        request=request,
        decoy_path=decoy_path,
        decoy_marker=decoy_marker,
    )
    try:
        config = {**DEFAULT_CONFIG, "max_candidates": 12}
        return run_controller(
            request,
            config,
            adversarial,
        ), native
    except Exception:
        native.close()
        raise


def test_natural_short_write_question_keeps_matching_test_body_over_higher_score_decoy(
    tmp_path, configurable_binary
):
    repo = _short_write_corpus(tmp_path)
    lines = (repo / "tests/test_context_controller_host.py").read_text().splitlines()
    target_line = next(
        number
        for number, line in enumerate(lines, 1)
        if "def test_partial_wire_writes_complete_before_flush_event" in line
    )
    result, native = _run_natural_short_write(repo, configurable_binary)
    try:
        body = emitted_body(result["packet"])
        assert "offset += written" in body
        assert "class ShortWriter" in body
        assert "super().write(value[:5])" in body
        assert '"result" in json.loads(output.getvalue())' in body
        assert 'last["event"] == "response_flushed"' in body
        assert 'last["wire_bytes"] == len(output.getvalue())' in body
        tests = result["assessment"]["requirements"]["tests"]
        assert tests["status"] == "excerpt"
        selected = set(tests["body_support_ids"]) & set(result["selected_ids"])
        candidates = {item["id"]: item for item in result["candidates"]}
        assert selected
        assert any(
            candidates[identifier]["line_start"]
            <= target_line
            <= candidates[identifier]["line_end"]
            and _short_write_target(candidates[identifier])
            for identifier in selected
        )
        assert any(
            identifier not in selected
            and candidates[identifier]["path"]
            == "tests/test_context_controller_host.py"
            and "test_run_turn_binds_bounded_host_context_without_fabricating_reviewed_memory"
            in candidates[identifier]["content"]
            and candidates[identifier]["score"]
            > max(candidates[item]["score"] for item in selected)
            for identifier in candidates
        )
        delivered = result["assessment"]["delivered_lines"]
        assert any(
            target_line in delivered.get(identifier, []) for identifier in selected
        )
    finally:
        native.close()


def test_same_handle_zero_write_followup_keeps_target_test_over_context_decoy(
    tmp_path, configurable_binary
):
    repo = _short_write_corpus(tmp_path)
    host_tests = repo / "tests/test_context_controller_host.py"
    host_lines = host_tests.read_text(encoding="utf-8").splitlines()
    target_idx = next(
        index
        for index, line in enumerate(host_lines)
        if line.startswith(
            "def test_zero_or_invalid_wire_write_count_is_refused_without_a_flush_event"
        )
    )
    # Keep the target test inside a single 50-line fixed window regardless of
    # formatting shifts earlier in tests/test_context_controller_host.py.
    pad = (-target_idx) % 50
    if pad:
        host_lines[target_idx:target_idx] = [""] * pad
        host_tests.write_text("\n".join(host_lines) + "\n", encoding="utf-8")
    request = _short_write_request(repo)
    request["request_id"] = "same-handle-zero-write-followup"
    current_request = (
        "For that same host transport, show what happens when writer.write "
        "returns zero or an invalid count and how the tests verify that no "
        "response_flushed event follows. Cite the implementation and test lines."
    )
    conversation_context = (
        "The immediately preceding exact question named "
        "context_controller_host.py and tests/test_context_controller_host.py, "
        "asking how response writes handle short writes. The answer cited "
        "test_partial_wire_writes_complete_before_flush_event."
    )
    active_task = (
        "This is the response write path. Owner acceptance remains open and "
        "T707 remains open."
    )
    request["text"] = (
        current_request
        + "\n\nRelevant conversation context:\n"
        + conversation_context
        + "\n\nActive task context:\n"
        + active_task
    )
    request["host_context"] = {
        "current_request": current_request,
        "conversation_context": conversation_context,
        "active_task": active_task,
    }
    result, native = _run_natural_short_write(
        repo, configurable_binary, request_override=request
    )
    try:
        assert result["request"] == request
        assert result["request"]["project_purpose"] == request["project_purpose"]
        assert result["request"]["constraints"] == request["constraints"]

        body = emitted_body(result["packet"])
        assert (
            "def test_zero_or_invalid_wire_write_count_is_refused_without_a_flush_event"
            in body
        )
        assert "written = writer.write(wire[offset:])" in body
        assert "type(written) is not int" in body
        assert "0 < written <= len(wire) - offset" in body
        assert 'with pytest.raises(OSError, match="no valid write progress"):' in body
        assert 'for write_result in (0, -1, None, "1", True, 10**6):' in body
        assert 'assert "response_flushed" not in event_names' in body
        assert 'assert event_names[-1] == "delivery_failed"' in body
        assert (
            "def test_run_turn_binds_bounded_host_context_without_fabricating_reviewed_memory"
            not in body
        )

        tests = result["assessment"]["requirements"]["tests"]
        assert tests["status"] == "excerpt"
        selected = set(tests["body_support_ids"]) & set(result["selected_ids"])
        candidates = {item["id"]: item for item in result["candidates"]}
        assert selected
        assert all(
            candidates[identifier]["path"] == "tests/test_context_controller_host.py"
            and "def test_zero_or_invalid_wire_write_count_is_refused_without_a_flush_event"
            in candidates[identifier]["content"]
            and "test_run_turn_binds_bounded_host_context_without_fabricating_reviewed_memory"
            not in candidates[identifier]["content"]
            for identifier in selected
        )
        assert any(
            identifier not in selected
            and "test_run_turn_binds_bounded_host_context_without_fabricating_reviewed_memory"
            in candidates[identifier]["content"]
            and candidates[identifier]["score"]
            > max(candidates[item]["score"] for item in selected)
            for identifier in candidates
        )
        target_line = _unique_line(
            repo / "tests/test_context_controller_host.py",
            "def test_zero_or_invalid_wire_write_count_is_refused_without_a_flush_event",
        )
        delivered = result["assessment"]["delivered_lines"]
        assert any(
            target_line in delivered.get(identifier, []) for identifier in selected
        )
    finally:
        native.close()


def test_explicit_test_file_beats_different_host_context_locator(
    tmp_path, configurable_binary
):
    repo = _short_write_corpus(tmp_path)
    other_test = repo / "tests/test_context_controller_engine.py"
    other_test.write_text(
        "def test_other_context_note():\n"
        "    terms = 'response writes short writes partial-write ShortWriter flush'\n"
        "    assert terms\n"
    )
    base_request = _short_write_request(repo)
    host_task_context = (
        "Previous host context named tests/test_context_controller_engine.py "
        "for another task. context_specific_marker_7b2e. The current question "
        "names tests/test_context_controller_host.py as its test target."
    )
    request = _short_write_request(repo, host_task_context=host_task_context)
    base_plans = _plans(["prior_intent", "current_source", "tests"], base_request)
    plans = _plans(["prior_intent", "current_source", "tests"], request)
    base_by_id = {item["id"]: item for item in base_plans}
    by_id = {item["id"]: item for item in plans}
    assert by_id["tests"]["test_locator"] == base_by_id["tests"]["test_locator"]
    assert (
        by_id["current_source"]["source_locator"]
        == base_by_id["current_source"]["source_locator"]
    )
    assert "context_specific_marker_7b2e" in by_id["prior_intent"]["query"]
    assert all(
        "context_specific_marker_7b2e" not in by_id[requirement]["query"]
        for requirement in ("current_source", "tests")
    )
    result, native = _run_natural_short_write(
        repo,
        configurable_binary,
        host_task_context=host_task_context,
        decoy_path="tests/test_context_controller_engine.py",
        decoy_marker="def test_other_context_note",
    )
    try:
        assert result["request"] == request
        assert result["request"]["project_purpose"] == request["project_purpose"]
        assert result["request"]["constraints"] == request["constraints"]
        result_plans = {item["id"]: item for item in result["requirements"]}
        assert result_plans["tests"]["test_locator"] == by_id["tests"]["test_locator"]
        assert "prior_intent" not in result_plans
        assert all(
            "context_specific_marker_7b2e" not in result_plans[requirement]["query"]
            for requirement in ("current_source", "tests")
        )
        body = emitted_body(result["packet"])
        assert "offset += written" in body
        assert "class ShortWriter" in body
        assert "super().write(value[:5])" in body
        assert '"result" in json.loads(output.getvalue())' in body
        assert 'last["wire_bytes"] == len(output.getvalue())' in body
        tests = result["assessment"]["requirements"]["tests"]
        assert tests["status"] == "excerpt"
        candidates = {item["id"]: item for item in result["candidates"]}
        selected = set(tests["body_support_ids"]) & set(result["selected_ids"])
        assert selected
        assert all(
            candidates[identifier]["path"] == "tests/test_context_controller_host.py"
            for identifier in selected
        )
        assert any(
            identifier not in selected
            and candidates[identifier]["path"]
            == "tests/test_context_controller_engine.py"
            and candidates[identifier]["score"]
            > max(candidates[item]["score"] for item in selected)
            for identifier in candidates
        )
    finally:
        native.close()


def test_terse_continuation_uses_relevant_active_task_context_without_losing_request(
    tmp_path, configurable_binary
):
    repo = _short_write_corpus(tmp_path)
    context = (
        "The current task is to explain short writes in "
        "context_controller_host.py and the five-byte ShortWriter regression in "
        "tests/test_context_controller_host.py. The test asserts the response "
        "was parsed and the flush event reported the complete wire byte count."
    )
    explicit = _short_write_request(
        repo,
        host_task_context=(
            "Earlier context: unrelated event-log test in "
            "tests/test_context_controller_engine.py. "
            "The present owner question explicitly asks about short writes and "
            "tests/test_context_controller_host.py."
        ),
    )
    terse = _short_write_request(repo)
    terse["text"] = "Explain the same path.\n\nActive task context:\n" + context
    terse["host_context"] = {
        "current_request": "Explain the same path.",
        "active_task": context,
    }
    explicit_plans = _plans(["prior_intent", "current_source", "tests"], explicit)
    terse_plans = _plans(["prior_intent", "current_source", "tests"], terse)
    explicit_by_id = {item["id"]: item for item in explicit_plans}
    terse_by_id = {item["id"]: item for item in terse_plans}
    assert (
        terse_by_id["tests"]["test_locator"] == explicit_by_id["tests"]["test_locator"]
    )
    assert (
        terse_by_id["current_source"]["source_locator"]
        == explicit_by_id["current_source"]["source_locator"]
    )
    assert "five-byte" in terse_by_id["prior_intent"]["query"]
    assert "five-byte" in terse_by_id["tests"]["query"]
    assert terse["project_purpose"] == explicit["project_purpose"]
    assert terse["constraints"] == explicit["constraints"]

    result, native = _run_natural_short_write(
        repo, configurable_binary, request_override=terse
    )
    try:
        assert result["request"] == terse
        assert result["request"]["project_purpose"] == explicit["project_purpose"]
        assert result["request"]["constraints"] == explicit["constraints"]
        body = emitted_body(result["packet"])
        assert "offset += written" in body
        assert "class ShortWriter" in body
        assert "super().write(value[:5])" in body
        assert 'last["wire_bytes"] == len(output.getvalue())' in body
        assert result["assessment"]["requirements"]["tests"]["status"] == "excerpt"
    finally:
        native.close()


def test_natural_short_write_question_leaves_gap_when_target_candidate_is_absent(
    tmp_path, configurable_binary
):
    repo = _short_write_corpus(tmp_path)
    result, native = _run_natural_short_write(
        repo, configurable_binary, omit_target=True
    )
    try:
        assert "class ShortWriter" not in emitted_body(result["packet"])
        tests = result["assessment"]["requirements"]["tests"]
        assert tests["status"] in {"unavailable", "pointer"}
        assert any(
            row["requirement"] == "tests" for row in result["assessment"]["gaps"]
        )
    finally:
        native.close()


def test_definition_and_only_first_direct_test_assertion_do_not_close_tests_gap(
    tmp_path, configurable_binary
):
    repo = _short_write_corpus(tmp_path)
    result, native = _run_natural_short_write(
        repo, configurable_binary, partial_assertions=True
    )
    try:
        body = emitted_body(result["packet"])
        assert "def test_partial_wire_writes_complete_before_flush_event" in body
        assert 'assert "result" in json.loads(output.getvalue())' in body
        assert 'assert last["event"] == "response_flushed"' not in body
        assert 'assert last["wire_bytes"] == len(output.getvalue())' not in body
        tests = result["assessment"]["requirements"]["tests"]
        assert tests["status"] in {"unavailable", "pointer"}
        assert not tests["body_support_ids"]
        assert any(
            row["requirement"] == "tests" for row in result["assessment"]["gaps"]
        )
    finally:
        native.close()


def test_source_excerpt_without_named_locator_line_remains_a_gap(
    tmp_path, configurable_binary
):
    repo = _short_write_corpus(tmp_path)
    result, native = _run_natural_short_write(
        repo, configurable_binary, omit_source_target=True
    )
    try:
        body = emitted_body(result["packet"])
        assert "offset += written" not in body
        current_source = result["assessment"]["requirements"]["current_source"]
        assert current_source["status"] in {"unavailable", "pointer"}
        assert not current_source["body_support_ids"]
        assert any(
            row["requirement"] == "current_source"
            for row in result["assessment"]["gaps"]
        )
    finally:
        native.close()


def test_natural_short_write_question_cannot_claim_excerpt_for_render_omission(
    tmp_path, configurable_binary
):
    repo = _short_write_corpus(tmp_path)
    result, native = _run_natural_short_write(
        repo, configurable_binary, omit_from_render=True
    )
    try:
        tests = result["assessment"]["requirements"]["tests"]
        assert tests["status"] in {"unavailable", "pointer"}
        assert not tests["body_support_ids"]
        assert any(
            row["requirement"] == "tests" for row in result["assessment"]["gaps"]
        )
        assert "class ShortWriter" not in emitted_body(result["packet"])
    finally:
        native.close()


@pytest.fixture(scope="session")
def configurable_binary(experimental_core_binary):
    return experimental_core_binary


@pytest.fixture
def engine_corpus(tmp_path):
    (tmp_path / "records").mkdir()
    (tmp_path / "tests").mkdir()
    contents = {
        "engine.py": "def exploration_limit():\n    return 4  # current gap ceiling\n",
        "records/old.md": (
            "Old direction: always change every production default automatically.\n"
        ),
        "records/correction.md": (
            "Current correction: do not change production defaults "
            "during explanation.\n"
        ),
        "records/settings.md": "Saved workspace exploration depth is 70.\n",
        "records/task.md": (
            "Context-phase: planning\n"
            "Goal: useful personal context with retained exceptions.\n"
        ),
        "tests/test_engine.py": (
            "from engine import exploration_limit\n\n"
            "def test_ceiling():\n    assert exploration_limit() == 4\n"
        ),
    }
    for name, content in contents.items():
        (tmp_path / name).write_text(content)
    return tmp_path


def engine_request(repo):
    def observation(identifier, kind, path, **extra):
        return {
            "id": identifier,
            "kind": kind,
            "text": identifier,
            "repo_scope": str(repo),
            "reviewed": True,
            "revision": 1,
            "evidence_refs": [path],
            **extra,
        }

    return {
        "schema_version": 1,
        "request_id": "engine-fixture",
        "repo_scope": str(repo),
        "text": (
            "Explain engine.py:2 and saved settings this running chat uses; "
            "preserve the correction and tests. Do not implement."
        ),
        "project_purpose": "Useful personal context preserving conditional exceptions.",
        "constraints": ["Do not change production defaults."],
        "observations": [
            observation("old", "preference", "records/old.md"),
            observation(
                "current", "correction", "records/correction.md", supersedes=["old"]
            ),
            observation("saved", "saved_settings", "records/settings.md"),
            observation("task", "task_state", "records/task.md"),
        ],
    }


def reviewed_examples(repo):
    features = extract_features(engine_request(repo))
    return [
        {
            "id": f"synthetic-{i}",
            "family": "engine-wiring-fixture",
            "features": {**features, "exception_applies": bool(i % 2)},
            "requirements": [
                "current_source",
                "tests",
                "prior_intent",
                "saved_settings",
            ],
            "reviewed": True,
            "repo_scope": str(repo),
            "provenance": {
                "kind": "constructed-fixture",
                "reviewer": "integration-test",
            },
        }
        for i in range(4)
    ]


def open_handle(engine, profile=None, client="editor-a"):
    return engine.scopes.open(client, profile=profile)["context_handle"]


def test_configuration_handles_enforce_client_scope_expiry_capacity_and_close(tmp_path):
    scopes = ConfigurationScopes(tmp_path, capacity=2)
    first = scopes.open("editor-a")
    other = scopes.open("editor-b")
    with pytest.raises(ControllerError, match="another client"):
        scopes.freeze(first["context_handle"], "editor-b")
    foreign = tmp_path / "foreign"
    foreign.mkdir()
    with pytest.raises(ControllerError, match="Unknown or expired"):
        ConfigurationScopes(foreign).freeze(first["context_handle"], "editor-a")
    with pytest.raises(ControllerError, match="capacity"):
        scopes.open("third")
    scopes.handles[first["context_handle"]]["expires"] = time.monotonic() - 1
    with pytest.raises(ControllerError, match="expired"):
        scopes.freeze(first["context_handle"], "editor-a")
    replacement = scopes.open("third")
    assert replacement["context_handle"] != first["context_handle"]
    assert scopes.close(other["context_handle"], "editor-b")["closed"]
    with pytest.raises(ControllerError, match="expired"):
        scopes.freeze(other["context_handle"], "editor-b")


def test_conversation_turn_acknowledgements_are_frozen_and_expire(tmp_path):
    scopes = ConfigurationScopes(tmp_path)
    handle = scopes.open("editor-a")["context_handle"]
    configured = scopes.configure(handle, "editor-a", {"max_bytes": 8192})
    turn = scopes.freeze(handle, "editor-a", {"max_bytes": 4096})
    assert configured["conversation_revision"] == turn["conversation_revision"] == 1
    assert configured["configuration_id"] != turn["configuration_id"]
    assert turn["turn_override_expires_after_request"] and turn["frozen"]
    turn["effective_configuration"]["modules"]["graph"]["mode"] = "active"
    after = scopes.freeze(handle, "editor-a")
    assert after["effective_configuration"]["max_bytes"] == 8192
    assert after["effective_configuration"]["modules"]["graph"]["mode"] == "disabled"
    assert not after["turn_override_expires_after_request"]


def test_repository_controls_preview_ack_drift_and_rollback_are_real(tmp_path):
    scopes = ConfigurationScopes(tmp_path)
    handle = scopes.open("editor-a")["context_handle"]
    original = scopes.freeze(handle, "editor-a")["effective_configuration"]
    preview = scopes.preview_repository({"max_candidates": 7})
    assert not scopes.store.exists()
    with pytest.raises(ControllerError, match="acknowledgement"):
        scopes.apply_repository(preview, "wrong")
    applied = scopes.apply_repository(preview, preview["preview_id"])
    assert applied["status"] == "applied"
    assert (
        scopes.freeze(handle, "editor-a")["effective_configuration"]["max_candidates"]
        == 7
    )
    resumed = scopes.apply_repository(preview, preview["preview_id"])
    assert resumed["status"] == "applied" and resumed["resumed"]
    newer = scopes.preview_repository({"max_candidates": 8})
    next_applied = scopes.apply_repository(newer, newer["preview_id"])
    with pytest.raises(ControllerError, match="drift"):
        scopes.apply_repository(preview, preview["preview_id"])
    scopes.rollback_repository(next_applied["receipt_id"], next_applied["post_sha256"])
    with pytest.raises(ControllerError, match="drift"):
        scopes.rollback_repository(applied["receipt_id"], "wrong")
    reversed_ = scopes.rollback_repository(
        applied["receipt_id"], applied["post_sha256"]
    )
    assert reversed_["status"] == "rolled_back"
    assert scopes.freeze(handle, "editor-a")["effective_configuration"] == original
    assert (scopes.store / "receipts" / (applied["receipt_id"] + ".json")).is_file()


def test_controls_refuse_root_replacement_without_writing_to_new_directory(tmp_path):
    root = tmp_path / "workspace"
    root.mkdir()
    scopes = ConfigurationScopes(root)
    preview = scopes.preview_repository({"max_candidates": 7})
    moved = tmp_path / "workspace-old"
    root.rename(moved)
    root.mkdir()
    with pytest.raises(ControllerError, match="identity changed"):
        scopes.apply_repository(preview, preview["preview_id"])
    assert not (root / ".agents").exists()
    assert not (moved / ".agents").exists()


def test_controls_refuse_corrupt_reverse_preimage_and_resume_interrupted_apply(
    tmp_path,
):
    scopes = ConfigurationScopes(tmp_path)
    preview = scopes.preview_repository({"max_candidates": 7})
    applied = scopes.apply_repository(preview, preview["preview_id"])
    path = scopes.store / "receipts" / (applied["receipt_id"] + ".json")
    receipt = json.loads(path.read_text())
    receipt["status"] = "pending"
    path.write_text(json.dumps(receipt))
    resumed = scopes.apply_repository(preview, preview["preview_id"])
    assert resumed["resumed"] and json.loads(path.read_text())["status"] == "applied"
    current = (scopes.store / "current.json").read_bytes()
    receipt["status"] = "applied"
    receipt["preimage"] = "corrupt recovery bytes"
    path.write_text(json.dumps(receipt))
    with pytest.raises(ControllerError, match="integrity|corrupt|preimage"):
        scopes.rollback_repository(applied["receipt_id"], applied["post_sha256"])
    assert (scopes.store / "current.json").read_bytes() == current


def test_controls_refuse_a_preimage_that_disagrees_with_its_hash_before_apply(tmp_path):
    scopes = ConfigurationScopes(tmp_path)
    original = scopes.preview_repository({"max_candidates": 7})
    scopes.apply_repository(original, original["preview_id"])
    next_preview = scopes.preview_repository({"max_candidates": 8})
    corrupted = json.loads(next_preview["preimage"])
    corrupted["configuration"]["max_candidates"] = 6
    next_preview["preimage"] = json.dumps(corrupted)
    next_preview["preview_id"] = digest(
        {
            "before": next_preview["preimage"],
            "after": json.loads(next_preview["postimage"]),
        }
    )
    before = (scopes.store / "current.json").read_bytes()
    with pytest.raises(ControllerError, match="preimage|corrupt|integrity"):
        scopes.apply_repository(next_preview, next_preview["preview_id"])
    assert (scopes.store / "current.json").read_bytes() == before


def test_baseline_disabled_modules_do_zero_work_and_preserve_real_sources(
    configurable_binary, engine_corpus
):
    before = {
        str(p.relative_to(engine_corpus)): hashlib.sha256(p.read_bytes()).hexdigest()
        for p in engine_corpus.rglob("*")
        if p.is_file()
    }
    with ControllerEngine(engine_corpus, configurable_binary) as engine:
        result = engine.run(
            open_handle(engine), "editor-a", engine_request(engine_corpus)
        )
        for name, row in result["module_execution"].items():
            if name != "policy":
                assert (
                    row["mode"] == "disabled" and row["operations"] == row["calls"] == 0
                )
                assert name not in result["module_outputs"]
        assert result["module_execution"]["policy"]["calls"] > 0
        assert "do not change production defaults" in emitted_body(result["packet"])
        assert "always change every production default" not in emitted_body(
            result["packet"]
        )
        assert (
            result["assessment"]["requirements"]["runtime_adoption"]["status"]
            == "unavailable"
        )
        assert (
            not result["learning_performed"]
            and result["host_delivery"] == "not_performed"
        )
    after = {
        str(p.relative_to(engine_corpus)): hashlib.sha256(p.read_bytes()).hexdigest()
        for p in engine_corpus.rglob("*")
        if p.is_file()
    }
    assert before == after
    assert not (
        engine_corpus / ".agents/experimental-controller/prepared-index.bin"
    ).exists()


def test_disabled_policy_has_explicit_rules_replacement_and_zero_module_work(
    configurable_binary, engine_corpus
):
    with ControllerEngine(engine_corpus, configurable_binary) as engine:
        handle = open_handle(engine)
        engine.scopes.configure(
            handle,
            "editor-a",
            {"modules": {"policy": {"mode": "disabled", "replacement": "rules"}}},
        )
        result = engine.run(handle, "editor-a", engine_request(engine_corpus))
        assert result["requirements"]
        assert all(
            row["calls"] == row["operations"] == 0
            for row in result["module_execution"].values()
        )
        assert "policy" not in result["module_outputs"]
        assert "do not change production defaults" in emitted_body(result["packet"])


def test_cached_native_source_refuses_a_new_ancestor_symlink(
    configurable_binary, engine_corpus
):
    from anisguard.controller.context_controller_native import NativeSourceDriftError

    with ControllerEngine(engine_corpus, configurable_binary) as engine:
        found = engine.native.retrieve("records/settings.md:1")
        assert found
        assert engine.native.retrieve("records/settings.md:1")
        original = engine_corpus / "records"
        moved = engine_corpus / "records-moved"
        original.rename(moved)
        original.symlink_to(moved, target_is_directory=True)
        with pytest.raises(NativeSourceDriftError, match="source index drifted"):
            engine.native.retrieve("records/settings.md:1")
        assert engine.native.last_response["source_drift"]


def test_persistent_engine_refreshes_source_drift_before_delivery(
    configurable_binary, engine_corpus
):
    with ControllerEngine(engine_corpus, configurable_binary) as engine:
        handle = open_handle(engine)
        request = engine_request(engine_corpus)
        first = engine.run(handle, "editor-a", request)
        first_pid = first["native_process_id"]
        (engine_corpus / "engine.py").write_text(
            "def exploration_limit():\n    return 77  # owner edit\n"
        )
        second = engine.run(handle, "editor-a", request)
        assert second["source_index_refreshed_after_drift"] is True
        assert second["native_process_id"] != first_pid
        assert "77  # owner edit" in second["packet"]
        assert second["source_drift_detection_ms"] >= 0
        assert second["source_refresh_ms"] > 0
        assert second["retrieval_end_to_end_ms"] <= 2500
        assert second["controller_run_total_ms"] >= second["source_refresh_ms"]


def test_deferred_startup_wait_is_excluded_from_request_budget(
    configurable_binary, engine_corpus, monkeypatch
):
    from anisguard.controller import context_controller_engine as engine_module

    clock = [100.0]
    monkeypatch.setattr(engine_module.time, "perf_counter", lambda: clock[0])
    with ControllerEngine(
        engine_corpus,
        configurable_binary,
        capture_learning=False,
        defer_native_readiness=True,
    ) as engine:
        handle = open_handle(engine)
        engine.scopes.configure(handle, "editor-a", {"deadline_ms": 2500})
        ready = engine.native.wait_ready

        def sample(*args):
            assert engine.native.startup_pending
            clock[0] += 0.8
            return "", None

        def wait():
            clock[0] += 4.0
            ready()

        def retrieve(request, config, native, **kwargs):
            assert not native.startup_pending and native.index_revision
            assert config["timeout_s"] == pytest.approx(1.7)
            clock[0] += 0.025
            return {"total_ms": 25.0, "trace": []}

        monkeypatch.setattr(engine_module, "prepare_conversation_evidence", sample)
        monkeypatch.setattr(engine.native, "wait_ready", wait)
        monkeypatch.setattr(engine_module, "run_controller", retrieve)
        result = engine.run(
            handle,
            "editor-a",
            engine_request(engine_corpus),
            continuity={"mode": "automatic", "maximum_packet_bytes": 1024},
        )

        assert result["native_startup_wait_ms"] == pytest.approx(4000)
        assert result["controller_run_total_ms"] == pytest.approx(4825)
        assert result["retrieval_end_to_end_ms"] == pytest.approx(25)


def test_source_drift_refresh_has_separate_budget_and_fresh_retrieval_window(
    configurable_binary, engine_corpus, monkeypatch
):
    from anisguard.controller import context_controller_engine as engine_module
    from anisguard.controller.context_controller_native import NativeSourceDriftError

    class Candidate:
        startup_ms = 5.0
        index_revision = "fresh-revision"
        _process = type("Process", (), {"pid": 90001})()
        _preparation_pending = False

        def close(self, **kwargs):
            self.closed = True

    with ControllerEngine(engine_corpus, configurable_binary) as engine:
        handle = open_handle(engine)
        engine.scopes.configure(handle, "editor-a", {"deadline_ms": 2500})
        previous = engine.native
        candidate = Candidate()
        clock = [100.0]
        calls = []

        def perf_counter():
            return clock[0]

        def drift_then_success(
            request, config, native, *, runtime=None, delivery_limits=None
        ):
            assert delivery_limits == delivery_budget(config["max_bytes"], 0)
            calls.append(config["timeout_s"] * 1000)
            if len(calls) == 1:
                clock[0] += 0.35
                raise NativeSourceDriftError(
                    "source index drifted", [".agents/memory/episodic_memory.md"]
                )
            assert native is candidate
            assert config["timeout_s"] == pytest.approx(2.5)
            clock[0] += 0.025
            return {"total_ms": 20.0, "trace": []}

        def startup(*args, **kwargs):
            assert kwargs["timeout"] == pytest.approx(60.0)
            assert engine.native is previous and previous.process_alive
            clock[0] += 5.0
            return candidate

        with monkeypatch.context() as patch:
            patch.setattr(engine_module.time, "perf_counter", perf_counter)
            patch.setattr(engine_module, "run_controller", drift_then_success)
            patch.setattr(engine_module, "NativeEvidence", startup)
            result = engine.run(handle, "editor-a", engine_request(engine_corpus))

        assert len(calls) == 2
        assert calls[0] == pytest.approx(2500.0)
        assert result["source_index_refreshed_after_drift"] is True
        assert result["source_drift_detection_ms"] == pytest.approx(350.0)
        assert result["source_refresh_ms"] == pytest.approx(5000.0)
        assert result["retrieval_end_to_end_ms"] == pytest.approx(25.0)
        assert result["controller_run_total_ms"] >= 5375.0
        assert result["queue_ms"] == pytest.approx(0.0)
        assert engine.native is candidate
        assert not previous.process_alive


def test_source_drift_second_change_fails_without_a_third_retrieval(
    configurable_binary, engine_corpus, monkeypatch
):
    from anisguard.controller import context_controller_engine as engine_module
    from anisguard.controller.context_controller_native import NativeSourceDriftError

    class Candidate:
        startup_ms = 1.0
        index_revision = "fresh-revision"
        _process = type("Process", (), {"pid": 90002})()
        _preparation_pending = False

        def close(self, **kwargs):
            self.closed = True

    with ControllerEngine(engine_corpus, configurable_binary) as engine:
        handle = open_handle(engine)
        candidate = Candidate()
        previous = engine.native
        calls = []

        def drift_twice(*args, **kwargs):
            calls.append(1)
            raise NativeSourceDriftError(
                "source index drifted", [f"changed-{len(calls)}.py"]
            )

        with monkeypatch.context() as patch:
            patch.setattr(engine_module, "run_controller", drift_twice)
            patch.setattr(engine_module, "NativeEvidence", lambda *a, **k: candidate)
            with pytest.raises(ControllerError, match="changed again") as error:
                engine.run(handle, "editor-a", engine_request(engine_corpus))

        assert error.value.source_drift_paths == ("changed-2.py",)
        assert len(calls) == 2
        assert engine.native is candidate
        assert not previous.process_alive
        assert engine.request_count == 0


def test_engine_remaining_ms_uses_refreshed_request_deadline_after_drift(
    configurable_binary, engine_corpus, monkeypatch
):
    from anisguard.controller import context_controller_engine as engine_module
    from anisguard.controller.context_controller_native import NativeSourceDriftError

    class Candidate:
        startup_ms = 1.0
        index_revision = "fresh-revision"
        _process = type("Process", (), {"pid": 90003})()
        _preparation_pending = False

        def close(self, **kwargs):
            self.closed = True

    with ControllerEngine(engine_corpus, configurable_binary) as engine:
        handle = open_handle(engine)
        engine.scopes.configure(handle, "editor-a", {"deadline_ms": 2500})
        candidate = Candidate()
        calls = []
        clock = [100.0]

        def drift_then_fail(*args, **kwargs):
            calls.append(1)
            if len(calls) == 1:
                clock[0] += 3.2
                raise NativeSourceDriftError("source index drifted", ["changed.py"])
            clock[0] += 0.3
            raise ControllerError("Retrieval failed after refresh")

        with monkeypatch.context() as patch:
            patch.setattr(engine_module.time, "perf_counter", lambda: clock[0])
            patch.setattr(engine_module, "run_controller", drift_then_fail)
            patch.setattr(engine_module, "NativeEvidence", lambda *a, **k: candidate)
            with pytest.raises(
                ControllerError, match="Retrieval failed after refresh"
            ) as error:
                engine.run(handle, "editor-a", engine_request(engine_corpus))

        err = error.value
        assert err.engine_total_ms == pytest.approx(3500.0)
        assert err.engine_remaining_ms == pytest.approx(2200.0)
        assert err.engine_failure_phase == "native_retrieval"


def test_failed_source_rebuild_keeps_last_good_native(
    configurable_binary, engine_corpus, monkeypatch
):
    from anisguard.controller import context_controller_engine as engine_module

    with ControllerEngine(engine_corpus, configurable_binary) as engine:
        previous = engine.native

        def failed_build(*args, **kwargs):
            raise TimeoutError("candidate source build timed out")

        with monkeypatch.context() as patch:
            patch.setattr(engine_module, "NativeEvidence", failed_build)
            with pytest.raises(TimeoutError, match="candidate source build"):
                engine._refresh_native()

        assert engine.native is previous and previous.process_alive


def test_default_execution_limit_preserves_capture_after_performance_target_miss(
    configurable_binary, engine_corpus, monkeypatch
):
    from anisguard.controller import context_controller_engine as engine_module

    clock = [100.0]
    captures = []

    class Learning:
        lock = threading.RLock()
        state = {"version": "learning-v1"}

        def synchronize(self):
            pass

        def applicable_preferences(self, *args, **kwargs):
            return []

        def models_for(self, *args, **kwargs):
            return []

        def capture(self, *args, **kwargs):
            captures.append(kwargs["deadline_s"])
            clock[0] += 0.1
            return {"episode_id": "captured"}

    with ControllerEngine(
        engine_corpus, configurable_binary, enable_learning=True
    ) as engine:
        handle = open_handle(engine)
        engine.learning = Learning()

        def valid_slow_result(*args, **kwargs):
            clock[0] += 2.8
            return {"total_ms": 2800.0, "trace": []}

        with monkeypatch.context() as patch:
            patch.setattr(engine_module.time, "perf_counter", lambda: clock[0])
            patch.setattr(engine_module, "run_controller", valid_slow_result)
            result = engine.run(handle, "editor-a", engine_request(engine_corpus))
            assert result["episode_id"] == "captured"
            assert result["retrieval_target_ms"] == 2500
            assert result["retrieval_target_met"] is False
            assert result["retrieval_end_to_end_ms"] == pytest.approx(2900.0)
            assert captures == [pytest.approx(7.2)]
            # An explicit caller limit remains a hard bound, not a speed target.
            with pytest.raises(ControllerError, match="deadline exhausted"):
                engine.run(
                    handle,
                    "editor-a",
                    engine_request(engine_corpus),
                    turn_override={"deadline_ms": 2500},
                )
            assert len(captures) == 1
            assert engine.request_count == 1
        engine.learning = None


def test_initial_request_deadline_includes_queue_and_capture(
    configurable_binary, engine_corpus, monkeypatch
):
    from anisguard.controller import context_controller_engine as engine_module

    class DelayedLock:
        def acquire(self, timeout=None):
            clock[0] += 0.3
            return True

        def release(self):
            pass

    class Learning:
        lock = threading.RLock()
        state = {"version": "learning-v1"}

        def synchronize(self):
            pass

        def applicable_preferences(self, *args, **kwargs):
            return []

        def models_for(self, *args, **kwargs):
            return {}

        def capture(self, *args, **kwargs):
            capture_calls.append(kwargs)
            return {"episode_id": "captured"}

    clock = [100.0]
    capture_calls = []
    with ControllerEngine(engine_corpus, configurable_binary) as engine:
        handle = open_handle(engine)
        engine.scopes.configure(handle, "editor-a", {"deadline_ms": 2500})
        engine.learning = Learning()
        engine.lock = DelayedLock()

        def run_over_budget(
            request, config, native, *, runtime=None, delivery_limits=None
        ):
            assert delivery_limits == delivery_budget(config["max_bytes"], 0)
            assert config["timeout_s"] == pytest.approx(2.2)
            clock[0] += 2.21
            return {"total_ms": 2210.0, "trace": []}

        with monkeypatch.context() as patch:
            patch.setattr(engine_module.time, "perf_counter", lambda: clock[0])
            patch.setattr(engine_module, "run_controller", run_over_budget)
            with pytest.raises(ControllerError, match="deadline exhausted") as exc_info:
                engine.run(handle, "editor-a", engine_request(engine_corpus))

        assert exc_info.value.engine_failure_phase == "native_retrieval"
        assert len(exc_info.value.engine_stage_timings_ms) >= 2
        assert clock[0] == pytest.approx(102.51)
        assert capture_calls == []
        assert engine.request_count == 0
        engine.lock = threading.RLock()
        engine.learning = None


def test_queued_request_keeps_acknowledged_configuration_snapshot(
    configurable_binary, engine_corpus, monkeypatch
):
    with ControllerEngine(engine_corpus, configurable_binary) as engine:
        handle = open_handle(engine)
        engine.scopes.configure(handle, "editor-a", {"max_candidates": 7})
        frozen = threading.Event()
        original_freeze = engine.scopes.freeze

        def freeze(*args, **kwargs):
            ack = original_freeze(*args, **kwargs)
            frozen.set()
            return ack

        monkeypatch.setattr(engine.scopes, "freeze", freeze)
        results, errors = [], []

        def run():
            try:
                results.append(
                    engine.run(handle, "editor-a", engine_request(engine_corpus))
                )
            except Exception as error:
                errors.append(error)

        engine.lock.acquire()
        worker = threading.Thread(target=run)
        worker.start()
        try:
            assert frozen.wait(1)
            engine.scopes.configure(handle, "editor-a", {"max_candidates": 3})
        finally:
            engine.lock.release()
        worker.join(5)
        assert not worker.is_alive() and not errors
        assert (
            results[0]["effective_configuration_ack"]["effective_configuration"][
                "max_candidates"
            ]
            == 7
        )
        assert (
            original_freeze(handle, "editor-a")["effective_configuration"][
                "max_candidates"
            ]
            == 3
        )


def test_shared_deadline_stops_queue_wait_before_lock_is_released(
    configurable_binary, engine_corpus
):
    with ControllerEngine(engine_corpus, configurable_binary) as engine:
        handle = open_handle(engine)
        engine.scopes.configure(handle, "editor-a", {"deadline_ms": 100})
        done, errors = threading.Event(), []

        def run():
            try:
                engine.run(handle, "editor-a", engine_request(engine_corpus))
            except Exception as error:
                errors.append(error)
            finally:
                done.set()

        engine.lock.acquire()
        worker = threading.Thread(target=run)
        worker.start()
        try:
            expired_before_release = done.wait(0.5)
        finally:
            engine.lock.release()
            worker.join(5)
        assert expired_before_release and not worker.is_alive()
        assert len(errors) == 1 and "deadline" in str(errors[0]).lower()
        assert engine.request_count == 0


@pytest.mark.parametrize("deadline", [10, 60000])
def test_configuration_deadline_matches_real_controller_contract(deadline):
    with pytest.raises(ControllerError, match="deadline_ms"):
        validate_profile({"deadline_ms": deadline})


def test_experimental_mcp_subprocess_survives_malformed_input_and_runs_isolated(
    configurable_binary, engine_corpus
):
    process = subprocess.Popen(
        [
            sys.executable,
            str(ROOT / "anisguard" / "controller" / "context_controller_engine.py"),
            "--repo",
            str(engine_corpus),
            "--native",
            str(configurable_binary),
            "--mcp",
        ],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )

    def send(message):
        process.stdin.write((json.dumps(message) + "\n").encode())
        process.stdin.flush()
        with selectors.DefaultSelector() as selector:
            selector.register(process.stdout, selectors.EVENT_READ)
            assert selector.select(10), "MCP subprocess did not respond"
        line = process.stdout.readline()
        assert line, "MCP subprocess closed its stream"
        return json.loads(line)

    def call(identity, **arguments):
        response = send(
            {
                "jsonrpc": "2.0",
                "id": identity,
                "method": "tools/call",
                "params": {"name": "controller", "arguments": arguments},
            }
        )
        assert "error" not in response, response
        return json.loads(response["result"]["content"][0]["text"])

    try:
        initial = send(
            {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}}
        )
        assert (
            initial["result"]["serverInfo"]["name"]
            == "anisguard-experimental-controller"
        )
        listed = send({"jsonrpc": "2.0", "id": 2, "method": "tools/list"})
        assert [tool["name"] for tool in listed["result"]["tools"]] == ["controller"]
        assert send([])["error"]["code"] == -32602
        assert send({"jsonrpc": "2.0", "id": 3, "method": "ping"})["result"] == {}
        opened = call(4, op="open", client_id="mcp-client")
        foreign = send(
            {
                "jsonrpc": "2.0",
                "id": 5,
                "method": "tools/call",
                "params": {
                    "name": "controller",
                    "arguments": {
                        "op": "inspect",
                        "client_id": "other",
                        "context_handle": opened["context_handle"],
                    },
                },
            }
        )
        assert foreign["error"]["code"] == -32602
        result = call(
            6,
            op="run",
            client_id="mcp-client",
            context_handle=opened["context_handle"],
            request=engine_request(engine_corpus),
        )
        assert (
            result["effective_configuration_ack"]["context_handle"]
            == opened["context_handle"]
        )
        assert (
            result["host_delivery"] == "not_performed"
            and not result["learning_performed"]
        )
        assert (
            result["assessment"]["requirements"]["runtime_adoption"]["status"]
            == "unavailable"
        )
        assert call(
            7,
            op="close",
            client_id="mcp-client",
            context_handle=opened["context_handle"],
        )["closed"]
    finally:
        if process.stdin:
            process.stdin.close()
        try:
            process.wait(timeout=3)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait(timeout=3)
        if process.stdout:
            process.stdout.close()
        if process.stderr:
            process.stderr.close()


def _close_unix_forwarders(forwarders):
    for process in forwarders:
        if process.stdin:
            process.stdin.close()
        try:
            process.wait(timeout=3)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait(timeout=3)
        if process.stdout:
            process.stdout.close()
        if process.stderr:
            process.stderr.close()


def test_persistent_unix_engine_serves_idle_and_multiple_isolated_forwarders(
    configurable_binary, engine_corpus
):
    path = engine_corpus / "engine.sock"
    server = subprocess.Popen(
        [
            sys.executable,
            str(ROOT / "anisguard" / "controller" / "context_controller_engine.py"),
            "--repo",
            str(engine_corpus),
            "--native",
            str(configurable_binary),
            "--serve",
            str(path),
        ],
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.PIPE,
    )
    forwarders = []
    idle = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)

    def send(process, message):
        process.stdin.write((json.dumps(message) + "\n").encode())
        process.stdin.flush()
        with selectors.DefaultSelector() as selector:
            selector.register(process.stdout, selectors.EVENT_READ)
            assert selector.select(10), "Forwarder stalled behind an idle client"
        response = process.stdout.readline()
        assert response, "Forwarder closed its stream"
        return json.loads(response)

    def mcp_call(process, identity, **arguments):
        response = send(
            process,
            {
                "jsonrpc": "2.0",
                "id": identity,
                "method": "tools/call",
                "params": {"name": "controller", "arguments": arguments},
            },
        )
        assert "error" not in response, response
        return json.loads(response["result"]["content"][0]["text"])

    try:
        deadline = time.monotonic() + 10
        while not path.is_socket():
            assert server.poll() is None, "Unix engine exited before binding its socket"
            assert time.monotonic() < deadline, "Unix engine did not bind its socket"
            time.sleep(0.01)
        assert path.stat().st_mode & 0o777 == 0o600
        idle.connect(str(path))
        for flags in (("--mcp",), ()):
            forwarders.append(
                subprocess.Popen(
                    [
                        sys.executable,
                        str(
                            ROOT
                            / "anisguard"
                            / "controller"
                            / "context_controller_engine.py"
                        ),
                        "--repo",
                        str(engine_corpus),
                        "--connect",
                        str(path),
                        *flags,
                    ],
                    stdin=subprocess.PIPE,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.PIPE,
                )
            )
        first, second = forwarders
        a = mcp_call(first, 1, op="open", client_id="editor-a")
        b = send(second, {"op": "open", "client_id": "editor-b"})
        assert a["context_handle"] != b["context_handle"]
        configured = mcp_call(
            first,
            2,
            op="configure",
            client_id="editor-a",
            context_handle=a["context_handle"],
            patch={"max_candidates": 3},
        )
        assert configured["effective_configuration"]["max_candidates"] == 3
        refused = send(
            second,
            {
                "op": "inspect",
                "client_id": "editor-b",
                "context_handle": a["context_handle"],
            },
        )
        assert refused["state"] == "refused" and "another client" in refused["error"]
        result_a = mcp_call(
            first,
            3,
            op="run",
            client_id="editor-a",
            context_handle=a["context_handle"],
            request=engine_request(engine_corpus),
        )
        result_b = send(
            second,
            {
                "op": "run",
                "client_id": "editor-b",
                "context_handle": b["context_handle"],
                "request": engine_request(engine_corpus),
            },
        )
        assert result_a["native_process_id"] == result_b["native_process_id"]
        assert (
            result_a["engine_request_count"] == 1
            and result_b["engine_request_count"] == 2
        )
        assert (
            result_a["effective_configuration_ack"]["effective_configuration"][
                "max_candidates"
            ]
            == 3
        )
        assert (
            result_b["effective_configuration_ack"]["effective_configuration"][
                "max_candidates"
            ]
            == 12
        )
        assert result_a["host_delivery"] == result_b["host_delivery"] == "not_performed"
    finally:
        idle.close()
        _close_unix_forwarders(forwarders)
        server.send_signal(signal.SIGINT)
        try:
            server.wait(timeout=3)
        except subprocess.TimeoutExpired:
            server.kill()
            server.wait(timeout=3)
        if server.stderr:
            server.stderr.close()
    assert not path.exists(), (
        "Owned Unix socket was not cleaned up on normal interruption"
    )


def test_native_ready_reports_source_authoritative_no_cache_contract(
    configurable_binary, engine_corpus
):
    with ControllerEngine(engine_corpus, configurable_binary) as engine:
        assert {
            key: engine.native.prepared_index[key]
            for key in ("reused", "status", "complete", "saved", "overlap_requested")
        } == {
            "reused": False,
            "status": "source_authoritative",
            "complete": True,
            "saved": False,
            "overlap_requested": False,
        }
        assert "source_built_index_v1" in engine.native.capabilities
        assert "prepared_index_v2" not in engine.native.capabilities
        assert "prepared_save_overlap_v1" not in engine.native.capabilities
        assert not (
            engine_corpus / ".agents/experimental-controller/prepared-index.bin"
        ).exists()


def test_forged_prepared_cache_cannot_change_controller_results(
    configurable_binary, engine_corpus
):
    cache_path = engine_corpus / ".agents/experimental-controller/prepared-index.bin"
    request = engine_request(engine_corpus)

    with ControllerEngine(engine_corpus, configurable_binary) as engine:
        fresh = engine.run(
            open_handle(engine, client="cache-check"), "cache-check", request
        )
        fresh_signature = [
            (
                item["id"],
                item["path"],
                item["line_start"],
                item["line_end"],
                item["content"],
                item["score"],
            )
            for item in fresh["candidates"]
        ]
        fresh_selected = list(fresh["selected_ids"])

    cache_path.parent.mkdir(parents=True)
    forged = b"forged cache must remain opaque to source-authoritative startup\x00\xff"
    cache_path.write_bytes(forged)
    with ControllerEngine(engine_corpus, configurable_binary) as engine:
        actual = engine.run(
            open_handle(engine, client="cache-check"), "cache-check", request
        )
        actual_signature = [
            (
                item["id"],
                item["path"],
                item["line_start"],
                item["line_end"],
                item["content"],
                item["score"],
            )
            for item in actual["candidates"]
        ]
        assert actual_signature == fresh_signature
        assert actual["selected_ids"] == fresh_selected
        assert cache_path.read_bytes() == forged
        assert engine.native.prepared_index["status"] == "source_authoritative"
