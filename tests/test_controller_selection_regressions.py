"""Mechanism regressions from retained losses, independent of evaluator labels."""

from anisguard.controller.context_controller import _choose, _roles


def request(root):
    return {
        "schema_version": 1,
        "request_id": "selection",
        "repo_scope": str(root),
        "text": "Trace widget.py and the regression test.",
        "project_purpose": "Repair exact behaviour",
        "observations": [],
        "constraints": [],
    }


def candidate(name, path, text, score=1):
    return {
        "id": name,
        "path": path,
        "content": text,
        "score": score,
        "line_start": 1,
        "line_end": 3,
        "source_sha256": "a" * 64,
    }


def test_unrelated_test_cannot_close_the_named_module_obligation(tmp_path):
    req = request(tmp_path)
    wrong = candidate(
        "wrong", "tests/test_other.py", "def test_other():\n assert True", 100
    )
    right = candidate(
        "right", "tests/test_widget.py", "def test_widget():\n assert result == 3"
    )
    assert "tests" not in _roles(wrong, req)
    assert "tests" in _roles(right, req)
    picked, _ = _choose([wrong, right], [{"id": "tests", "mandatory": True}], req, 12)
    assert picked == ["right"]


def test_unavailable_history_does_not_fill_the_packet_with_redundant_source(tmp_path):
    req = request(tmp_path)
    req["text"] = "Explain current source."
    pool = [
        candidate(f"source-{n}", f"source{n}.py", "def current():\n return 3", 10 - n)
        for n in range(8)
    ]
    picked, _ = _choose(
        pool,
        [
            {"id": "current_source", "mandatory": True},
            {"id": "prior_intent", "mandatory": True},
        ],
        req,
        12,
    )
    assert picked == ["source-0"]


def test_unrelated_source_cannot_dilute_the_named_module(tmp_path):
    req = request(tmp_path)
    assert "current_source" not in _roles(
        candidate("other", "other.py", "return 3"), req
    )
    assert "current_source" in _roles(candidate("widget", "widget.py", "return 3"), req)
