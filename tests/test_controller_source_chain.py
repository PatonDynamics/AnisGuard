"""Source relations must survive acquisition, selection and real rendering."""

from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path
from unittest.mock import Mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import pytest

from anisguard.controller.context_controller import (
    _choose,
    emitted_body,
    run_controller,
)
from anisguard.controller.context_controller_native import NativeEvidence
from context_controller_contract import validate_request


def _request(repo):
    return validate_request(
        {
            "schema_version": 1,
            "request_id": "source-chain",
            "repo_scope": str(repo),
            "text": "Explain orchid_marker in caller.py.",
            "project_purpose": "Explain the actual caller and callee flow.",
            "constraints": [],
            "observations": [],
        }
    )


def _candidate(repo, identifier, path):
    return {
        "id": identifier,
        "path": str(repo / path),
        "content": "def example(): pass\n",
        "line_start": 1,
        "line_end": 1,
        "source_sha256": "a" * 64,
        "score": 1.0,
    }


def test_sparse_source_coverage_retains_required_chain_before_redundant_hits(tmp_path):
    request = _request(tmp_path)
    candidates = [
        _candidate(tmp_path, name, name + ".py")
        for name in ("caller", "callee", "consumer")
    ]
    for item in candidates:
        item["requirement_ids"] = ["current_source"]
    plans = [{"id": "current_source", "dependencies": [], "mandatory": True}]
    selected, _ = _choose(
        candidates, plans, request, 3, protected_ids=["caller", "callee", "consumer"]
    )
    assert selected == ["caller", "callee", "consumer"]


def test_required_chain_does_not_resurrect_superseded_history(tmp_path):
    request = _request(tmp_path)
    request["observations"] = [
        {
            "id": "old",
            "kind": "preference",
            "text": "Old",
            "repo_scope": str(tmp_path),
            "reviewed": True,
            "revision": 1,
            "evidence_refs": ["old.md"],
        },
        {
            "id": "new",
            "kind": "correction",
            "text": "Current",
            "repo_scope": str(tmp_path),
            "reviewed": True,
            "revision": 1,
            "evidence_refs": ["new.md"],
            "supersedes": ["old"],
        },
    ]
    candidates = [_candidate(tmp_path, name, name + ".md") for name in ("old", "new")]
    candidates.append(_candidate(tmp_path, "callee", "callee.py"))
    selected, _ = _choose(candidates, [], request, 2, protected_ids=["old", "callee"])
    assert selected == ["new", "callee"]


def test_current_correction_then_requested_window_then_fair_protected_paths(tmp_path):
    request = _request(tmp_path)
    request["text"] = (
        "Explain function calculate in callee.py:100, including caller.py and consumer.py."
    )
    request["observations"] = [
        {
            "id": "old",
            "kind": "preference",
            "text": "Old guidance",
            "repo_scope": str(tmp_path),
            "reviewed": True,
            "revision": 1,
            "evidence_refs": ["old-correction.md"],
        },
        {
            "id": "current",
            "kind": "correction",
            "text": "Current guidance",
            "repo_scope": str(tmp_path),
            "reviewed": True,
            "revision": 2,
            "evidence_refs": ["current-correction.md"],
            "supersedes": ["old"],
        },
    ]
    correction = _candidate(tmp_path, "correction", "current-correction.md")
    stale = _candidate(tmp_path, "stale", "old-correction.md")
    distractors = []
    for index in range(12):
        item = _candidate(tmp_path, f"same-file-{index}", "context_controller.py")
        item["line_start"] = index * 20 + 1
        item["line_end"] = item["line_start"] + 9
        item["score"] = 1000 - index
        distractors.append(item)
    focus = _candidate(tmp_path, "requested-window", "callee.py")
    focus.update(line_start=100, line_end=105, score=0.01)
    caller = _candidate(tmp_path, "caller", "caller.py")
    caller.update(line_start=10, line_end=14, score=10)
    consumer = _candidate(tmp_path, "consumer", "consumer.py")
    consumer.update(line_start=20, line_end=24, score=9)
    candidates = [correction, stale, *distractors, caller, consumer, focus]
    plans = [
        {
            "id": "current_source",
            "dependencies": [],
            "mandatory": True,
            "source_locator": "callee.py:100",
        }
    ]

    selected, _ = _choose(
        candidates,
        plans,
        request,
        4,
        protected_ids=[item["id"] for item in [*distractors, caller, consumer]],
    )

    assert selected == ["correction", "requested-window", "caller", "consumer"]
    assert len(selected) == 4


def test_three_overlapping_focus_windows_do_not_displace_chain_paths(tmp_path):
    request = _request(tmp_path)
    request["text"] = (
        "Explain function calculate in source.py:200, including caller.py and consumer.py."
    )
    request["observations"] = [
        {
            "id": "old",
            "kind": "preference",
            "text": "Old guidance",
            "repo_scope": str(tmp_path),
            "reviewed": True,
            "revision": 1,
            "evidence_refs": ["old-correction.md"],
        },
        {
            "id": "current",
            "kind": "correction",
            "text": "Current guidance",
            "repo_scope": str(tmp_path),
            "reviewed": True,
            "revision": 2,
            "evidence_refs": ["current-correction.md"],
            "supersedes": ["old"],
        },
    ]
    correction = _candidate(tmp_path, "correction", "current-correction.md")
    focus_windows = []
    for identifier, start in (("focus-a", 160), ("focus-b", 180), ("focus-c", 190)):
        window = _candidate(tmp_path, identifier, "source.py")
        window.update(line_start=start, line_end=start + 49, score=1)
        focus_windows.append(window)
    caller = _candidate(tmp_path, "caller", "caller.py")
    consumer = _candidate(tmp_path, "consumer", "consumer.py")
    candidates = [correction, *focus_windows, caller, consumer]
    plans = [
        {
            "id": "current_source",
            "dependencies": [],
            "mandatory": True,
            "source_locator": "source.py:200",
        }
    ]

    selected, _ = _choose(
        candidates,
        plans,
        request,
        4,
        protected_ids=["focus-a", "focus-b", "focus-c", "caller", "consumer"],
    )

    assert selected[0] == "correction"
    assert selected[1] in {"focus-a", "focus-b", "focus-c"}
    assert selected[2:] == ["caller", "consumer"]
    assert len(selected) == 4


@pytest.fixture
def chain_repo(tmp_path, monkeypatch):
    repo = tmp_path / "repo"
    (repo / ".git").mkdir(parents=True)
    (repo / ".agents").mkdir()
    (repo / ".agents/shield_config.json").write_text(
        json.dumps({"repository_library_mode": "auto"})
    )
    app = tmp_path / "app-state"
    app.mkdir()
    (app / "config.json").write_text(json.dumps({"repository-library-mode": "auto"}))
    monkeypatch.setenv("ANISGUARD_STATE_DIR", str(app))
    monkeypatch.setenv("ANISGUARD_USER_HOME", str(tmp_path / "user-home"))
    (repo / "caller.py").write_text(
        "from callee import calculate\ndef orchid_marker():\n    return calculate()\n"
    )
    (repo / "callee.py").write_text(
        "# header\n" * 70 + "def calculate():\n    return 73  # precise callee body\n"
    )
    (repo / "consumer.py").write_text(
        "def consume_result():\n    return 'DELTA_RESULT'\n"
    )
    identities = {
        p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in repo.glob("*.py")
    }
    anchors = [
        {
            "path": path,
            "source_sha256": identities[path],
            "line_start": line,
            "line_end": line + 1,
            "role": role,
            "required": True,
        }
        for path, line, role in [
            ("caller.py", 2, "caller"),
            ("callee.py", 71, "callee"),
            ("consumer.py", 1, "consumer"),
        ]
    ]
    relations = [
        {
            "source_path": left,
            "source_sha256": identities[left],
            "target_path": right,
            "target_sha256": identities[right],
            "kind": "calls",
        }
        for left, right in [("caller.py", "callee.py"), ("callee.py", "consumer.py")]
    ]
    observed = []

    def scope(root, seeds, **options):
        assert root == str(repo)
        assert all(identities[item["path"]] == item["sha256"] for item in seeds)
        observed.append(seeds)
        return {
            "status": "ready",
            "lexical_fallback_eligible": True,
            "relation_scope": {"status": "ready", "coverage": {"state": "current"}},
            "source_plan": {
                "schema_version": 1,
                "strategy": "bm25",
                "max_pool": 100,
                "anchors": anchors,
                "relations": relations,
            },
        }

    from anisguard.controller import context_controller_library

    monkeypatch.setattr(context_controller_library, "prepare_relation_scope", scope)
    return repo, observed


def test_actual_native_chain_survives_final_sparse_selection_and_render(
    chain_repo, experimental_core_binary
):
    repo, expansions = chain_repo
    with NativeEvidence(experimental_core_binary, repo) as native:
        assert "source_plan_v1" in native.capabilities
        result = run_controller(
            _request(repo), {"max_bytes": 8192, "max_candidates": 6}, native
        )
    assert len(expansions) == 1
    body = emitted_body(result["packet"])
    assert "return 73" in body
    assert "DELTA_RESULT" in body
    receipt = result["assessment"]["source_selection"]
    assert receipt["required_delivered_count"] >= 3
    assert receipt["required_not_selected_count"] == 0
    assert receipt["required_not_rendered_count"] == 0
    assert receipt["relation_scope"]["status"] == "ready"
    assert result["source_library"]["status"] == "lexical_fallback"


@pytest.mark.parametrize("multiline_callsite", [False, True])
def test_native_oversubscribed_chain_keeps_requested_function_and_excerpt(
    chain_repo, experimental_core_binary, monkeypatch, multiline_callsite
):
    from anisguard.controller import context_controller_library as scopes

    repo, _ = chain_repo
    requested_lines = ["# storage layout context"] * 200
    requested_lines += [
        "def read_project_genesis():",
        '    """Read the stable project foundation."""',
    ]
    requested_lines += [f"    part_{index} = {index}" for index in range(1, 45)]
    requested_lines += ["    return GENESIS_PAYLOAD"]
    if multiline_callsite:
        requested_lines[-4:] = [
            "    return build_packet(",
            "        GENESIS_PAYLOAD,",
            "        preserve=True,",
            "    )",
        ]
    assert len(requested_lines) == 247
    requested_path = repo / "storage_layout.py"
    requested_path.write_text("\n".join(requested_lines))
    requested_sha = hashlib.sha256(requested_path.read_bytes()).hexdigest()

    noise_lines = []
    noise_anchors = []
    for index in range(16):
        first = len(noise_lines) + 1
        noise_lines.extend([f"def unrelated_{index}():", f"    return {index}", ""])
        noise_anchors.append(
            {
                "path": "noise.py",
                "source_sha256": "",
                "line_start": first,
                "line_end": first + 1,
                "role": "callee",
                "required": True,
            }
        )
    noise_path = repo / "noise.py"
    noise_path.write_text("\n".join(noise_lines))
    noise_sha = hashlib.sha256(noise_path.read_bytes()).hexdigest()
    for anchor in noise_anchors:
        anchor["source_sha256"] = noise_sha

    original_scope = scopes.prepare_relation_scope

    def oversubscribed_scope(root, seeds, **options):
        assert all(
            item["sha256"]
            == (
                requested_sha
                if item["path"] == "storage_layout.py"
                else noise_sha
                if item["path"] == "noise.py"
                else hashlib.sha256((repo / item["path"]).read_bytes()).hexdigest()
            )
            for item in seeds
        )
        # Reuse the fixture's relation-scope stub for its original seed set;
        # the added current source is independently hash-checked above.
        known_paths = {"caller.py", "callee.py", "consumer.py"}
        known_seeds = [item for item in seeds if item["path"] in known_paths]
        result = original_scope(root, known_seeds, **options)
        result = json.loads(json.dumps(result))
        result["source_plan"]["anchors"].extend(
            noise_anchors
            + [
                {
                    "path": "storage_layout.py",
                    "source_sha256": requested_sha,
                    "line_start": 201,
                    "line_end": 247,
                    "role": "callee",
                    "required": True,
                }
            ]
        )
        if multiline_callsite:
            result["source_plan"]["anchors"].append(
                {
                    "path": "storage_layout.py",
                    "source_sha256": requested_sha,
                    "line_start": 244,
                    "line_end": 247,
                    "role": "caller",
                    "required": True,
                }
            )
        return result

    monkeypatch.setattr(scopes, "prepare_relation_scope", oversubscribed_scope)
    request = _request(repo)
    request["text"] = (
        "Explain function read_project_genesis in storage_layout.py:201, "
        "including its caller and consumer, especially GENESIS_PAYLOAD."
    )
    with NativeEvidence(experimental_core_binary, repo) as native:
        result = run_controller(
            request, {"max_bytes": 16384, "max_candidates": 4}, native
        )

    body = emitted_body(result["packet"])
    if multiline_callsite:
        assert "return build_packet(" in body and "preserve=True" in body
    else:
        assert "return GENESIS_PAYLOAD" in body
    assert result["assessment"]["requirements"]["current_source"]["status"] == "excerpt"
    selection = result["assessment"]["source_selection"]
    assert selection["required_not_selected_count"] > 0
    assert selection["required_not_rendered_count"] > 0
    assert selection["semantic_sufficiency_proved"] is False
    assert "def read_project_genesis():" in body
    requested_window = next(
        window
        for window in selection["required_window_coverage"]["windows"]
        if window["path"] == "storage_layout.py" and window["line_start"] == 201
    )
    assert requested_window["source_sha256"] == requested_sha
    assert requested_window["status"] == "complete"
    assert requested_window["delivered_line_count"] == 47
    emitted_lines = {
        line
        for identifier, lines in result["assessment"]["delivered_lines"].items()
        if any(
            candidate["id"] == identifier
            and candidate["source_sha256"] == requested_sha
            for candidate in result["candidates"]
        )
        for line in lines
    }
    assert set(range(201, 248)) <= emitted_lines
    assert len(result["packet"].encode("utf-8")) <= 16384


def test_tight_final_budget_reports_chain_omissions(
    chain_repo, experimental_core_binary
):
    repo, _ = chain_repo
    with NativeEvidence(experimental_core_binary, repo) as native:
        result = run_controller(
            _request(repo), {"max_bytes": 2048, "max_candidates": 1}, native
        )
    receipt = result["assessment"]["source_selection"]
    assert receipt["required_not_selected_count"] > 0
    assert any(
        row["reason"] == "required_source_chain_not_delivered"
        for row in result["assessment"]["gaps"]
    )
    assert result["assessment"]["semantic_sufficiency_proved"] is False


def test_real_parser_library_native_and_final_packet_find_called_declaration(
    tmp_path, monkeypatch, experimental_core_binary
):
    from anisguard.core import repository_library as library
    from anisguard.core import source_graph

    root = tmp_path / "real-repo"
    (root / ".git").mkdir(parents=True)
    (root / ".agents").mkdir()
    (root / ".agents/shield_config.json").write_text(
        json.dumps({"repository_library_mode": "auto"})
    )
    app = tmp_path / "app-state"
    app.mkdir()
    (app / "config.json").write_text(json.dumps({"repository-library-mode": "auto"}))
    monkeypatch.setenv("ANISGUARD_STATE_DIR", str(app))
    monkeypatch.setenv("ANISGUARD_USER_HOME", str(tmp_path / "user-home"))
    monkeypatch.setattr(source_graph, "CACHE_DIR", tmp_path / "source-cache")
    (root / "entry.py").write_text(
        "from endpoint import actual\ndef orchid_marker():\n    return actual()\n"
    )
    (root / "endpoint.py").write_text(
        "def unrelated():\n    return 0\n"
        + "\n" * 299
        + "from consumer import consume\ndef actual():\n    return consume()\n"
    )
    (root / "consumer.py").write_text("def consume():\n    return 73\n")
    hashes = {
        p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in root.glob("*.py")
    }
    graph = source_graph.analyze(str(root))
    assert any(
        node.get("path") == "endpoint.py"
        and node.get("label") == "actual"
        and node.get("line") == 303
        for node in graph["nodes"]
    )
    preview = library.preview_build(str(root))
    library.apply_build(str(root), preview, preview["preview_id"])
    request = _request(root)
    request["text"] = "Explain orchid_marker in entry.py and its downstream code."
    with NativeEvidence(experimental_core_binary, root) as native:
        assert "source_plan_v1" in native.capabilities
        result = run_controller(request, {"max_bytes": 16384}, native)
    body = emitted_body(result["packet"])
    assert "def actual():" in body
    assert "return consume()" in body
    assert "return 73" in body
    assert "def unrelated():" not in body
    selected = result["assessment"]["source_selection"]
    assert selected["required_delivered_count"] >= 3
    assert selected["required_not_rendered_count"] == 0
    assert selected["required_not_acquired_count"] == 0
    assert not selected["relation_scope"].get("missing_locators")
    assert hashes == {
        p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in root.glob("*.py")
    }


def _receipt_provider(response):
    provider = NativeEvidence.__new__(NativeEvidence)
    provider.capabilities = frozenset({"source_plan_v1"})
    provider.wait_ready = Mock()
    provider._request = Mock(return_value=response)
    return provider


@pytest.mark.parametrize(
    "damage",
    [
        "missing_fields",
        "wrong_strategy",
        "cache_type",
        "pool_overflow",
        "vector_overflow",
        "cluster_overflow",
        "unissued_protected",
        "protected_count",
        "false_complete",
        "foreign_omission",
        "unexpected_shadow",
        "no_cache_no_compute",
    ],
)
def test_incomplete_native_receipt_cannot_become_learning_execution(damage):
    import copy

    from anisguard.controller.context_controller_native import NativeEvidenceError

    candidate = {"id": "candidate-" + "a" * 64, "path": "one.py", "protected": False}
    metadata = {
        "strategy": "dense_spatial",
        "pool_count": 1,
        "protected_count": 0,
        "dense_execution": True,
        "dense_vectors_computed": 1,
        "dense_clusters_formed": 1,
        "shadow_execution": False,
        "shadow_dense_vectors_computed": 0,
        "shadow_dense_clusters_formed": 0,
        "shadow_candidate_ids": [],
        "protected_ids": [],
        "omissions": [],
        "plan_union_complete": True,
        "cache_hit": False,
        "computed_now": True,
    }
    damage_fields = {
        "wrong_strategy": {"strategy": "bm25"},
        "cache_type": {"cache_hit": "yes"},
        "pool_overflow": {"pool_count": 100000000},
        "vector_overflow": {"dense_vectors_computed": 100000000},
        "cluster_overflow": {"dense_clusters_formed": 17},
        "unissued_protected": {"protected_ids": ["candidate-" + "b" * 64]},
        "protected_count": {"protected_count": 1},
        "false_complete": {
            "omissions": [
                {
                    "path": "one.py",
                    "line_start": 1,
                    "line_end": 1,
                    "reason": "result_limit",
                }
            ],
        },
        "foreign_omission": {
            "plan_union_complete": False,
            "omissions": [
                {
                    "path": "../private.py",
                    "line_start": 1,
                    "line_end": 1,
                    "reason": "result_limit",
                }
            ],
        },
        "unexpected_shadow": {"shadow_candidate_ids": [candidate["id"]]},
        "no_cache_no_compute": {"computed_now": False},
    }
    if damage == "missing_fields":
        metadata = {"strategy": "dense_spatial", "protected_ids": []}
    else:
        metadata.update(damage_fields[damage])
    provider = _receipt_provider(
        {"candidates": [candidate], "source_selection": copy.deepcopy(metadata)}
    )
    plan = {
        "schema_version": 1,
        "strategy": "dense_spatial",
        "max_pool": 100,
        "anchors": [],
        "relations": [],
    }
    with pytest.raises(NativeEvidenceError):
        provider.retrieve("one", source_plan=plan)
    provider._request.assert_called_once()


def test_cached_native_receipt_preserves_selection_but_marks_no_new_computation():
    candidate = {"id": "candidate-" + "a" * 64, "path": "one.py", "protected": False}
    metadata = {
        "strategy": "dense_spatial",
        "pool_count": 1,
        "protected_count": 0,
        "dense_execution": True,
        "dense_vectors_computed": 1,
        "dense_clusters_formed": 1,
        "shadow_execution": False,
        "shadow_dense_vectors_computed": 0,
        "shadow_dense_clusters_formed": 0,
        "shadow_candidate_ids": [],
        "protected_ids": [],
        "omissions": [],
        "plan_union_complete": True,
        "cache_hit": True,
        "computed_now": False,
    }
    provider = _receipt_provider(
        {"candidates": [candidate], "source_selection": metadata}
    )
    plan = {
        "schema_version": 1,
        "strategy": "dense_spatial",
        "max_pool": 100,
        "anchors": [],
        "relations": [],
    }
    assert provider.retrieve("one", source_plan=plan) == [candidate]
    assert provider.last_source_selection["cache_hit"] is True
    assert provider.last_source_selection["computed_now"] is False


@pytest.mark.parametrize("large_declaration", [False, True])
def test_actual_final_packet_reports_every_required_window(
    chain_repo, experimental_core_binary, monkeypatch, large_declaration
):
    from anisguard.controller import context_controller_library as scopes

    root, _ = chain_repo
    if large_declaration:
        lines = (
            ["def orchid_marker():"]
            + [f"    value_{i} = {i}" for i in range(1, 201)]
            + ["    return value_200"]
        )
        ranges = [(1, len(lines))]
    else:
        lines = (
            ["def orchid_marker():"]
            + [f"    row_{i} = '" + "x" * 180 + "'" for i in range(1, 50)]
            + ["    return row_49"]
        )
        ranges = [(2, 2), (24, 24)]
    path = root / "caller.py"
    path.write_text("\n".join(lines) + "\n")
    sha = hashlib.sha256(path.read_bytes()).hexdigest()
    anchors = [
        {
            "path": "caller.py",
            "source_sha256": sha,
            "line_start": start,
            "line_end": end,
            "role": "caller",
            "required": True,
        }
        for start, end in ranges
    ]
    monkeypatch.setattr(
        scopes,
        "prepare_relation_scope",
        lambda *_a, **_k: {
            "status": "ready",
            "relation_scope": {"status": "ready", "coverage": {"state": "current"}},
            "source_plan": {
                "schema_version": 1,
                "strategy": "bm25",
                "max_pool": 100,
                "anchors": anchors,
                "relations": [],
            },
        },
    )
    with NativeEvidence(experimental_core_binary, root) as native:
        result = run_controller(_request(root), {"max_bytes": 8192}, native)
    selection = result["assessment"]["source_selection"]
    coverage = selection["required_window_coverage"]
    # Sparse native anchors do not replace the actual named declaration.
    assert coverage["window_count"] == (1 if large_declaration else 3)
    assert {
        (window["line_start"], window["line_end"]) for window in coverage["windows"]
    } >= set(ranges)
    assert coverage["partial_window_count"] + coverage["missing_window_count"] > 0
    assert coverage["omitted_line_count"] > 0
    assert any(
        gap["reason"] == "required_source_windows_incomplete"
        for gap in result["assessment"]["gaps"]
    )
    if not large_declaration:
        assert len(selection["required_ids"]) == 1
    assert result["assessment"]["semantic_sufficiency_proved"] is False


def test_standalone_staged_render_does_not_start_later_work_after_deadline(
    chain_repo, experimental_core_binary, monkeypatch
):
    from anisguard.controller import context_controller as controller

    repo, _ = chain_repo
    source = repo / "caller.py"
    source.write_text(
        "def orchid_marker():\n"
        + "".join(f"    part_{i} = {i}\n" for i in range(1, 39))
        + "    return part_38\n"
    )
    from anisguard.controller import context_controller_library as scopes

    anchors = [
        {
            "path": name,
            "source_sha256": hashlib.sha256((repo / name).read_bytes()).hexdigest(),
            "line_start": start,
            "line_end": end,
            "role": role,
            "required": True,
        }
        for name, start, end, role in [
            ("caller.py", 1, 40, "caller"),
            ("callee.py", 71, 72, "callee"),
            ("consumer.py", 1, 2, "consumer"),
        ]
    ]
    monkeypatch.setattr(
        scopes,
        "prepare_relation_scope",
        lambda *_a, **_k: {
            "status": "ready",
            "relation_scope": {"status": "ready", "coverage": {"state": "current"}},
            "source_plan": {
                "schema_version": 1,
                "strategy": "bm25",
                "max_pool": 100,
                "anchors": anchors,
                "relations": [],
            },
        },
    )
    original_staged_render = controller._render_selected_evidence
    staged_selection = []

    def inspect_staging(*args, **kwargs):
        staged_selection.extend(args[2])
        assert len(args[2]) >= 3
        return original_staged_render(*args, **kwargs)

    monkeypatch.setattr(controller, "_render_selected_evidence", inspect_staging)
    request = _request(repo)
    request["text"] = "Explain function orchid_marker in caller.py, especially part_38."
    clock = [0.0]
    with NativeEvidence(experimental_core_binary, repo) as native:
        original_render = native.render
        calls = []

        def render(*args, **kwargs):
            calls.append({"deadline": kwargs.get("deadline_s"), "ids": list(args[1])})
            result = original_render(*args, **kwargs)
            clock[0] += 1.0
            return result

        monkeypatch.setattr(native, "render", render)
        monkeypatch.setattr(controller.time, "perf_counter", lambda: clock[0])
        with pytest.raises(controller.ControllerError, match="deadline exceeded"):
            run_controller(
                request,
                {"max_bytes": 16384, "max_candidates": 4, "timeout_s": 0.1},
                native,
            )
    assert calls and all(0 < row["deadline"] <= 0.1 for row in calls)
    assert len(calls) == 1 and len(calls[0]["ids"]) == 1
    assert len(staged_selection) >= 3


@pytest.mark.parametrize("source_plan_supported", [False, True])
def test_no_graph_partial_named_declaration_keeps_its_full_obligation(
    chain_repo, experimental_core_binary, monkeypatch, source_plan_supported
):
    from anisguard.controller import context_controller_library as scopes

    repo, _ = chain_repo
    path = repo / "example.py"
    source = ["def read_project_genesis():", "    early_marker = 'genesis'"]
    source += [f"    filler_{i} = '" + "content_" * 35 + "'" for i in range(1, 45)]
    source += ["    return 'done'"]
    assert len(source) == 47
    path.write_text("\n".join(source) + "\n")
    monkeypatch.setattr(
        scopes,
        "prepare_relation_scope",
        lambda *_a, **_k: {"status": "unavailable", "reason": "fixture_no_graph"},
    )
    request = _request(repo)
    request["text"] = (
        "Explain function read_project_genesis in example.py, especially early_marker."
    )
    with NativeEvidence(experimental_core_binary, repo) as native:
        if not source_plan_supported:
            # Exercise a consumer that does not advertise the optional plan;
            # this is not qualification of a different installed binary.
            native.capabilities = frozenset(
                set(native.capabilities) - {"source_plan_v1"}
            )
        result = run_controller(
            request, {"max_bytes": 4096, "max_candidates": 4}, native
        )
    assert result["assessment"]["requirements"]["current_source"]["status"] == "excerpt"
    selection = result["source_selection"]
    assert selection["native_plan_supported"] is source_plan_supported
    coverage = selection["required_window_coverage"]
    window = next(
        window for window in coverage["windows"] if window["path"] == "example.py"
    )
    assert window["source_sha256"] == hashlib.sha256(path.read_bytes()).hexdigest()
    assert (window["line_start"], window["line_end"]) == (1, 47)
    assert window["status"] == "partial" and 0 < window["delivered_line_count"] < 47
    assert window["omitted_line_count"] > 0
    assert any(
        gap["reason"] == "required_source_windows_incomplete"
        for gap in result["assessment"]["gaps"]
    )
