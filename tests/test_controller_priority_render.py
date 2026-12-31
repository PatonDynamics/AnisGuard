"""Priority allocation uses the real native renderer and its emission receipts."""

import pytest

from anisguard.controller.context_controller import _choose, _render_selected_evidence
from anisguard.controller.context_controller_native import (
    NativeEvidence,
    NativeSourceDriftError,
)
from context_controller_contract import ControllerError, validate_request


def prepare(native_binary, repo, correction_lines):
    memory = repo / ".agents/memory/core_memory.md"
    memory.parent.mkdir(parents=True)
    lines = [
        "## Current direction",
        "- Memory-id: current-direction",
        "- Temporal-status: active",
        "- Summary: orion preserve approved behavior.",
    ]
    lines += [
        f"- Constraint: orion preserve condition {index} and rôle."
        for index in range(correction_lines - len(lines))
    ]
    memory.write_text("\n".join(lines) + "\n")
    focus = repo / "focus.py"
    focus.write_text(
        "def foreground_marker():\n"
        + "".join(f"    part_{index} = {index}\n" for index in range(1, 39))
        + "    return part_38\n"
    )
    other = repo / "companion.py"
    other.write_text(
        "def companion():\n"
        + "".join(f"    companion_{index} = {index}\n" for index in range(1, 10))
    )
    native = NativeEvidence(native_binary, repo)
    correction = next(
        row
        for row in native.retrieve("orion", tier="core")
        if row.get("record_id") == "current-direction"
    )
    focused = native.retrieve("focus.py:1", tier="source", limit=24)
    primary = min(
        (
            row
            for row in focused
            if row["path"] == "focus.py"
            and row["line_start"] == 1
            and row["line_end"] >= 40
        ),
        key=lambda row: row["line_end"] - row["line_start"],
    )
    companion = next(
        row
        for row in native.retrieve("companion.py:1", tier="source", limit=24)
        if row["path"] == "companion.py"
    )
    candidates = {row["id"]: row for row in (correction, primary, companion)}
    selected = [correction["id"], primary["id"], companion["id"]]
    groups = [{"current_ids": [correction["id"]], "historical_ids": []}]
    return native, focus, candidates, selected, groups, primary["id"]


@pytest.mark.parametrize("correction_lines", [55, 80])
def test_uneven_correction_and_foreground_share_actual_remaining_lines(
    experimental_core_binary, tmp_path, correction_lines
):
    native, _, candidates, selected, groups, primary = prepare(
        experimental_core_binary, tmp_path, correction_lines
    )
    with native:
        baseline = native.render(
            "orion foreground marker",
            selected,
            max_bytes=16384,
            max_lines=100,
            focus_lines={primary: 1},
        )
        correction_baseline = next(
            row for row in baseline["emitted"] if row["id"] == selected[0]
        )
        assert correction_baseline["representation"] == "pointer"
        assert correction_baseline["line_numbers"] == []
        rendered = _render_selected_evidence(
            native,
            "orion foreground marker",
            selected,
            candidates,
            groups,
            primary,
            max_bytes=16384,
            max_lines=100,
            render_kwargs={"focus_lines": {primary: 1}},
        )
    by_id = {row["id"]: row for row in rendered["emitted"]}
    assert len(by_id[selected[0]]["line_numbers"]) == correction_lines
    expected_focus_lines = min(40, 100 - correction_lines)
    assert len(by_id[primary]["line_numbers"]) == expected_focus_lines
    assert ("return part_38" in rendered["packet"]) is (correction_lines == 55)
    assert rendered["packet_bytes"] == len(rendered["packet"].encode("utf-8")) <= 16384
    assert sum(len(row["line_numbers"]) for row in rendered["emitted"]) <= 100
    assert rendered["render_stages"][0]["selected_ids"] == [selected[0]]
    assert rendered["omitted_ids"] == [
        identifier for identifier in selected if identifier not in by_id
    ]
    if correction_lines == 80:
        assert selected[2] in rendered["omitted_ids"]


@pytest.mark.parametrize("failure", ["drift", "deadline"])
def test_later_priority_pass_failure_returns_no_earlier_success(
    experimental_core_binary, tmp_path, monkeypatch, failure
):
    native, focus, candidates, selected, groups, primary = prepare(
        experimental_core_binary, tmp_path, 55
    )
    original_render = native.render
    completed = []
    deadline_checks = []

    def render(*args, **kwargs):
        if completed and failure == "drift":
            focus.write_text(
                focus.read_text().replace("return part_38", "return part_37")
            )
        result = original_render(*args, **kwargs)
        completed.append(result)
        return result

    def remaining():
        deadline_checks.append(True)
        if len(deadline_checks) == 2 and failure == "deadline":
            raise ControllerError("Shared request deadline exhausted")
        return 5.0

    monkeypatch.setattr(native, "render", render)
    with native:
        error = NativeSourceDriftError if failure == "drift" else ControllerError
        with pytest.raises(error):
            _render_selected_evidence(
                native,
                "orion foreground marker",
                selected,
                candidates,
                groups,
                primary,
                max_bytes=16384,
                max_lines=100,
                render_kwargs={"focus_lines": {primary: 1}},
                remaining=remaining,
            )
    assert len(completed) == 1
    assert selected[0] in {row["id"] for row in completed[0]["emitted"]}
    assert len(deadline_checks) == 2


def test_foreground_window_that_fits_below_4k_keeps_full_native_body(
    experimental_core_binary, tmp_path
):
    for index in range(2):
        (tmp_path / f"extra_{index}.py").write_text(
            f"def extra_{index}():\n    return {index}\n"
        )
    native, _, candidates, original_selected, _, primary = prepare(
        experimental_core_binary, tmp_path, 55
    )
    with native:
        selected = [primary, original_selected[-1]]
        for index in range(2):
            row = next(
                row
                for row in native.retrieve(
                    f"extra_{index}.py:1", tier="source", limit=24
                )
                if row["path"] == f"extra_{index}.py"
            )
            candidates[row["id"]] = row
            selected.append(row["id"])
        baseline = native.render(
            "foreground marker",
            selected,
            max_bytes=3072,
            max_lines=100,
            focus_lines={primary: 1},
        )
        assert "return part_38" not in baseline["packet"]
        rendered = _render_selected_evidence(
            native,
            "foreground marker",
            selected,
            candidates,
            [],
            primary,
            max_bytes=3072,
            max_lines=100,
            render_kwargs={"focus_lines": {primary: 1}},
        )
    assert "def foreground_marker():" in rendered["packet"]
    assert "return part_38" in rendered["packet"]
    assert (
        len(
            next(row for row in rendered["emitted"] if row["id"] == primary)[
                "line_numbers"
            ]
        )
        == 40
    )
    assert rendered["packet_bytes"] == len(rendered["packet"].encode("utf-8")) <= 3072
    assert sum(len(row["line_numbers"]) for row in rendered["emitted"]) <= 100


@pytest.mark.parametrize("name_caller", [False, True])
def test_direct_related_caller_point_wins_over_same_file_headers_without_displacing_test(
    tmp_path, name_caller
):
    request = validate_request(
        {
            "schema_version": 1,
            "request_id": "direct-call-priority",
            "repo_scope": str(tmp_path),
            "text": "Explain target.py and tests/test_target.py and "
            + ("controller.py" if name_caller else "its caller"),
            "project_purpose": "Keep exact requested code and its direct consumer.",
            "constraints": [],
            "observations": [],
        }
    )

    def candidate(identifier, path, start, end, score=1, sha="a" * 64):
        return {
            "id": identifier,
            "path": str(tmp_path / path),
            "line_start": start,
            "line_end": end,
            "source_sha256": sha,
            "content": "def test_target():\n    assert True\n"
            if path.startswith("tests/")
            else "value = True\n",
            "score": score,
        }

    focus = candidate("focus", "target.py", 90, 110)
    headers = [
        candidate(
            f"header-{index}",
            "controller.py",
            index * 20 + 1,
            index * 20 + 20,
            score=999,
        )
        for index in range(10)
    ]
    wrong_hash = candidate(
        "wrong-hash", "controller.py", 1899, 1901, score=999, sha="b" * 64
    )
    caller = candidate("caller-point", "controller.py", 1899, 1901, score=0.01)
    consumer = candidate("consumer", "consumer.py", 1, 4)
    test = candidate("test", "tests/test_target.py", 5, 6)
    candidates = [focus, *headers, wrong_hash, caller, consumer, test]
    protected = [row["id"] for row in [*headers, wrong_hash, consumer, test, caller]]
    priorities = [
        {
            "path": "controller.py",
            "source_sha256": "a" * 64,
            "line_start": 1900,
            "line_end": 1900,
            "role": "caller",
            "required": True,
        }
    ]
    plans = [
        {
            "id": "current_source",
            "source_locator": "target.py:100",
            "dependencies": [],
            "mandatory": True,
        }
    ]
    selected, _ = _choose(
        candidates[:-1],
        plans,
        request,
        3,
        protected_ids=[identifier for identifier in protected if identifier != "test"],
        source_priorities=priorities,
    )
    assert selected == ["focus", "caller-point", "consumer"]
    selected, _ = _choose(
        candidates,
        plans
        + [
            {
                "id": "tests",
                "test_locator": "tests/test_target.py:5",
                "dependencies": [],
                "mandatory": True,
            }
        ],
        request,
        2,
        protected_ids=protected,
        source_priorities=priorities,
    )
    assert selected == ["focus", "test"]
