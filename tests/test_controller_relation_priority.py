from __future__ import annotations

import copy
import hashlib
from pathlib import Path

import pytest

from anisguard.controller import (
    context_controller_library as controller_library,  # noqa: E402
)
from anisguard.core import repository_library as library  # noqa: E402
from anisguard.core import repository_library_controls as controls  # noqa: E402

prepare_relation_scope = controller_library.prepare_relation_scope


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


@pytest.fixture
def relation_case(tmp_path, monkeypatch):
    root = tmp_path / "repo"
    (root / ".git").mkdir(parents=True)
    (root / ".agents").mkdir()
    target_lines = ["# existing source declaration\n"] * 200
    target_lines.extend(
        [
            "def read_project_genesis():\n",
            '    """Read the project foundation."""\n',
        ]
    )
    target_lines.extend(f"    value_{i} = {i}\n" for i in range(202, 246))
    target_lines.append("    return GENESIS_PAYLOAD\n")
    target = root / "storage_layout.py"
    target.write_text("".join(target_lines), encoding="utf-8")
    caller = root / "context_controller.py"
    caller_lines = ["# caller source\n"] * 1862
    caller_lines.append("def _run_controller():\n")
    caller_lines.extend(["    # caller body\n"] * 36)
    caller_lines.append("    read_project_genesis()\n")
    caller_lines.extend(["    # caller tail\n"] * (3253 - len(caller_lines)))
    caller.write_text("".join(caller_lines), encoding="utf-8")
    consumer = root / "consumer.py"
    consumer.write_text("def consume():\n    return read_project_genesis()\n")

    hashes = {path.name: _sha(path) for path in (target, caller, consumer)}
    paths = [
        {
            "path": name,
            "sha256": digest,
            "locators": [],
            "locator_status": "missing",
        }
        for name, digest in hashes.items()
    ]
    relations = []
    for index in range(10):
        relations.append(
            {
                "edge_id": f"irrelevant-{index}",
                "source_path": "context_controller.py",
                "source_sha256": hashes["context_controller.py"],
                "target_path": "storage_layout.py",
                "target_sha256": hashes["storage_layout.py"],
                "kind": "calls",
                "confidence": "static",
                "runtime_use": False,
                "evidence": [
                    {
                        "path": "context_controller.py",
                        "sha256": hashes["context_controller.py"],
                        "line": 100 + index,
                        "end_line": 100 + index,
                    },
                    {
                        "path": "storage_layout.py",
                        "sha256": hashes["storage_layout.py"],
                        "line": 10 + index,
                        "end_line": 10 + index,
                        "locator_type": "target_declaration",
                        "name": f"unrelated_{index}",
                    },
                ],
            }
        )
    relations.append(
        {
            "edge_id": "focused-incoming",
            "source_path": "context_controller.py",
            "source_sha256": hashes["context_controller.py"],
            "target_path": "storage_layout.py",
            "target_sha256": hashes["storage_layout.py"],
            "kind": "calls",
            "confidence": "static",
            "runtime_use": False,
            "evidence": [
                {
                    "path": "context_controller.py",
                    "sha256": hashes["context_controller.py"],
                    "line": 1900,
                    "end_line": 1900,
                },
                {
                    "path": "context_controller.py",
                    "sha256": hashes["context_controller.py"],
                    "line": 1863,
                    "end_line": 3253,
                    "locator_type": "source_declaration",
                    "name": "_run_controller",
                },
                {
                    "path": "storage_layout.py",
                    "sha256": hashes["storage_layout.py"],
                    "line": 201,
                    "end_line": 247,
                    "locator_type": "target_declaration",
                    "name": "read_project_genesis",
                },
            ],
        }
    )
    relations.append(
        {
            "edge_id": "focused-outgoing",
            "source_path": "storage_layout.py",
            "source_sha256": hashes["storage_layout.py"],
            "target_path": "consumer.py",
            "target_sha256": hashes["consumer.py"],
            "kind": "calls",
            "confidence": "static",
            "runtime_use": False,
            "evidence": [
                {
                    "path": "storage_layout.py",
                    "sha256": hashes["storage_layout.py"],
                    "line": 246,
                    "end_line": 246,
                },
                {
                    "path": "storage_layout.py",
                    "sha256": hashes["storage_layout.py"],
                    "line": 201,
                    "end_line": 247,
                    "locator_type": "source_declaration",
                    "name": "read_project_genesis",
                },
                {
                    "path": "consumer.py",
                    "sha256": hashes["consumer.py"],
                    "line": 1,
                    "end_line": 2,
                    "locator_type": "target_declaration",
                    "name": "consume",
                },
            ],
        }
    )
    report = {
        "status": "ready",
        "repo_scope": str(root),
        "reason": None,
        "seeds": [{"path": "storage_layout.py", "sha256": hashes["storage_layout.py"]}],
        "paths": paths,
        "relations": relations,
        "coverage": {
            "state": "current",
            "completeness": "complete",
            "examined_edge_visits": len(relations),
            "omitted_paths": 0,
            "omitted_relations": 0,
        },
    }
    monkeypatch.setattr(
        controls,
        "source_scope_mode",
        lambda scope: {"repo_scope": scope, "effective_mode": "auto"},
    )
    calls = []

    def relation_scope(scope, seeds, *, max_paths):
        calls.append((scope, copy.deepcopy(seeds), max_paths))
        return copy.deepcopy(report)

    monkeypatch.setattr(library, "relation_scope", relation_scope)
    seed = {"path": "storage_layout.py", "sha256": hashes["storage_layout.py"]}
    focus = {
        "path": "storage_layout.py",
        "source_sha256": hashes["storage_layout.py"],
        "line_start": 201,
        "line_end": 247,
        "name": "read_project_genesis",
        "declaration_line": 201,
    }
    return root, hashes, report, calls, seed, focus


def test_focus_prioritizes_direct_incoming_callsite_then_outgoing_consumer(
    relation_case,
):
    root, hashes, _report, calls, seed, focus = relation_case

    prepared = prepare_relation_scope(str(root), [seed], focus=focus)

    assert prepared["status"] == "ready"
    assert prepared["focus_status"] == "matched"
    assert prepared["priority_anchors"] == [
        {
            "path": "context_controller.py",
            "source_sha256": hashes["context_controller.py"],
            "line_start": 1900,
            "line_end": 1900,
            "role": "caller",
            "required": True,
        },
        {
            "path": "consumer.py",
            "source_sha256": hashes["consumer.py"],
            "line_start": 1,
            "line_end": 2,
            "role": "callee",
            "required": True,
        },
    ]
    assert len(prepared["priority_anchors"]) <= 24
    assert all(
        anchor in prepared["source_plan"]["anchors"]
        for anchor in prepared["priority_anchors"]
    )
    assert not any(
        anchor["path"] == "context_controller.py" and anchor["line_start"] < 1900
        for anchor in prepared["priority_anchors"]
    )
    assert len(calls) == 1


def test_focus_absent_keeps_legacy_admission_and_no_native_schema_extension(
    relation_case,
):
    root, hashes, _report, _calls, seed, _focus = relation_case

    prepared = prepare_relation_scope(str(root), [seed])

    assert prepared["status"] == "ready"
    assert "priority_anchors" not in prepared
    assert "focus_status" not in prepared
    assert "priority_anchors" not in prepared["source_plan"]
    assert (
        next(
            anchor
            for anchor in prepared["source_plan"]["anchors"]
            if anchor["path"] == "context_controller.py"
        )["line_start"]
        == 100
    )
    assert len(prepared["source_plan"]["anchors"]) <= 24
    assert hashes["storage_layout.py"] == seed["sha256"]


def test_focus_without_a_matching_typed_relation_is_explicitly_empty(
    relation_case,
):
    root, _hashes, report, _calls, seed, focus = relation_case
    report["relations"] = report["relations"][:10]

    prepared = prepare_relation_scope(str(root), [seed], focus=focus)

    assert prepared["status"] == "ready"
    assert prepared["focus_status"] == "no_matching_relation"
    assert prepared["priority_anchors"] == []


def test_focus_name_and_declaration_line_may_be_omitted(relation_case):
    root, _hashes, _report, _calls, seed, focus = relation_case
    focus.pop("name")
    focus.pop("declaration_line")

    prepared = prepare_relation_scope(str(root), [seed], focus=focus)

    assert prepared["focus_status"] == "matched"
    assert prepared["priority_anchors"][0]["line_start"] == 1900


@pytest.mark.parametrize(
    "change",
    [
        {"path": "../storage_layout.py"},
        {"source_sha256": "0" * 64},
        {"line_start": 0},
        {"line_end": 200},
        {"declaration_line": 248},
    ],
)
def test_invalid_focus_is_refused_without_relation_scope_expansion(
    relation_case, change
):
    root, _hashes, _report, calls, seed, focus = relation_case
    focus = {**focus, **change}

    prepared = prepare_relation_scope(str(root), [seed], focus=focus)

    assert prepared["status"] == "unavailable"
    assert prepared["focus_status"] == "invalid"
    assert prepared["priority_anchors"] == []
    assert calls == []
    assert prepared["source_plan"] is None


@pytest.mark.parametrize("mode", ["off", "manual"])
def test_off_and_manual_do_not_read_relation_scope_even_with_focus(
    relation_case, monkeypatch, mode
):
    root, _hashes, _report, calls, seed, focus = relation_case
    monkeypatch.setattr(
        controls,
        "source_scope_mode",
        lambda scope: {"repo_scope": scope, "effective_mode": mode},
    )

    def forbidden(*_args, **_kwargs):
        raise AssertionError("Off and Manual must return before relation-scope I/O")

    monkeypatch.setattr(library, "relation_scope", forbidden)
    prepared = prepare_relation_scope(str(root), [seed], focus=focus)

    assert prepared["status"] == mode
    assert calls == []
