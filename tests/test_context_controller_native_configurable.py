"""Real experimental process: ranking reuse, source safety, graph and solver."""

import copy
import os
from pathlib import Path

import pytest

from anisguard.controller.context_controller_native import (
    NativeEvidence,
    NativeEvidenceError,
    NativeSourceDriftError,
)
from anisguard.controller.context_controller_policy import _condition
from context_controller_contract import digest


def _add_graph_observations(request, features, request_id, add_node, add_edge):
    observations = {o["id"]: o for o in request.get("observations", [])}
    resolved = {}
    for identifier, obs in observations.items():
        applicability = (
            _condition(obs.get("conditions"), request, features)
            if obs.get("reviewed") is True
            else None
        )
        resolved[identifier] = applicability
        add_node(
            "observation:" + identifier, "observation", applicability=applicability
        )
        add_edge("support", [request_id], "observation:" + identifier)
    for identifier, obs in observations.items():
        for relation, kind in (
            ("supersedes", "supersession"),
            ("contradicts", "contradiction"),
        ):
            for old in obs.get(relation, []):
                if old in observations:
                    add_edge(
                        kind,
                        ["observation:" + identifier],
                        "observation:" + old,
                        applicability=resolved[identifier],
                    )
    return observations, resolved


def _add_candidate_observation_edges(
    cand_node, rel_path, req_ids, observations, resolved, add_edge
):
    for obs_id, obs in observations.items():
        if rel_path not in obs.get("evidence_refs", []):
            continue
        for req_id in req_ids:
            add_edge(
                "support",
                ["observation:" + obs_id, "requirement:" + req_id],
                cand_node,
                applicability=resolved[obs_id],
            )
        for newer_id, newer in observations.items():
            for relation, kind in (
                ("supersedes", "supersession"),
                ("contradicts", "contradiction"),
            ):
                if obs_id in newer.get(relation, []):
                    add_edge(
                        kind,
                        ["observation:" + newer_id],
                        cand_node,
                        applicability=resolved[newer_id],
                    )


def _add_graph_candidates(root, candidates, observations, resolved, add_node, add_edge):
    for cand in candidates:
        path = Path(cand["path"])
        rel_path = str(path.relative_to(root)) if path.is_absolute() else cand["path"]
        cand_node = add_node(
            "candidate:" + cand["id"],
            "candidate",
            candidate_id=cand["id"],
            base_score=float(cand["score"]),
            source_identity={
                "candidate_id": cand["id"],
                "path": rel_path,
                "line_start": cand["line_start"],
                "line_end": cand["line_end"],
                "source_sha256": cand["source_sha256"],
            },
        )
        req_ids = sorted(set(cand.get("requirement_ids", [])))
        for req_id in req_ids:
            add_edge("support", ["requirement:" + req_id], cand_node)
        _add_candidate_observation_edges(
            cand_node, rel_path, req_ids, observations, resolved, add_edge
        )


def _build_native_graph(request, features, requirements, candidates, previous=None):
    """Build an exact-scope derived graph payload for native prepare_graph/activate_graph."""
    root = Path(request["repo_scope"])
    nodes = {}
    edges = {}

    def add_node(identifier, kind, **fields):
        nodes[identifier] = {
            "id": identifier,
            "type": kind,
            "repo_scope": str(root),
            "status": "active",
            "applicability": True,
            **fields,
        }
        return identifier

    def add_edge(kind, sources, target, **fields):
        row = {
            "type": kind,
            "sources": sorted(set(sources)),
            "target": target,
            "weight": 1.0,
            "applicability": True,
            **fields,
        }
        row["id"] = "edge-" + digest(row)
        edges[row["id"]] = row

    request_id = add_node("request:" + request["request_id"], "request")
    observations, resolved = _add_graph_observations(
        request, features, request_id, add_node, add_edge
    )
    for req in requirements:
        req_node = add_node("requirement:" + req["id"], "requirement")
        add_edge("support", [request_id], req_node)
    _add_graph_candidates(root, candidates, observations, resolved, add_node, add_edge)
    view = {
        "schema_version": 1,
        "repo_scope": str(root),
        "derived_view": True,
        "durable_memory_tier": False,
        "nodes": [nodes[k] for k in sorted(nodes)],
        "edges": [edges[k] for k in sorted(edges)],
    }
    graph_id = "graph-" + digest(view)
    unchanged = previous is not None and previous.get("graph_id") == graph_id
    view["graph_id"] = graph_id
    view["revision"] = (
        previous["revision"]
        if unchanged
        else int(previous.get("revision", 0) if previous else 0) + 1
    )
    return view


ROOT = Path(__file__).resolve().parents[1]
BINARY = Path(
    os.environ.get(
        "ANISGUARD_EXPERIMENTAL_CORE",
        str(ROOT / "gem-core"),
    )
)


@pytest.fixture
def native(tmp_path):
    if not BINARY.exists():
        pytest.skip("Build the native core or set ANISGUARD_EXPERIMENTAL_CORE")
    (tmp_path / "engine.py").write_text(
        "def active_engine():\n    return 4  # configured ceiling\n"
    )
    (tmp_path / "unrelated.py").write_text("def unrelated():\n    return 1\n")
    with NativeEvidence(BINARY, tmp_path) as engine:
        yield engine


def graph_inputs(native):
    candidates = native.retrieve("Open engine.py:2")
    assert candidates
    for candidate in candidates:
        candidate["requirement_ids"] = ["current_source"]
    request = {
        "schema_version": 1,
        "request_id": "native-graph",
        "repo_scope": str(native.repo),
        "text": "Explain the engine.",
        "project_purpose": "Useful context",
        "constraints": [],
        "observations": [
            {
                "id": "condition",
                "kind": "exception",
                "text": "Planning source.",
                "repo_scope": str(native.repo),
                "reviewed": True,
                "revision": 1,
                "conditions": {"phase": "planning"},
                "evidence_refs": ["engine.py"],
            }
        ],
    }
    requirements = [{"id": "current_source", "mandatory": True, "dependencies": []}]
    return request, requirements, candidates


def test_selected_render_does_no_full_ranking_or_import_work(native):
    candidates = native.retrieve("Open engine.py:2")
    selected = [candidates[0]["id"]]
    result = native.render("configured ceiling", selected, focus_lines={selected[0]: 2})
    assert "return 4" in result["packet"]
    assert result["counters"]["full_rankings"] == 0
    assert result["counters"]["import_preparations"] == 0
    assert 2 in result["emitted"][0]["line_numbers"]


def test_result_cache_checks_source_identity_and_preserves_other_entries(native):
    first = native.retrieve("Open engine.py:2")
    native.retrieve("Open engine.py:2")
    assert native.last_response["counters"]["cache_hits"] == 1
    (native.repo / "unrelated.py").write_text("def unrelated():\n    return 2\n")
    assert native.retrieve("Open engine.py:2") == first
    assert native.last_response["counters"]["cache_hits"] == 2
    path = native.repo / "engine.py"
    before = path.stat()
    path.write_text(path.read_text().replace("return 4", "return 9"))
    os.utime(path, ns=(before.st_atime_ns, before.st_mtime_ns))
    with pytest.raises(NativeSourceDriftError, match="source index drifted"):
        native.retrieve("Open engine.py:2")
    assert native.last_response["source_drift"] is True
    assert native.last_response["counters"]["cache_invalidations"] == 1
    with pytest.raises(NativeSourceDriftError, match="source index drifted"):
        native.render("ceiling", [first[0]["id"]])
    assert "return 4" not in native.last_response.get("packet", "")


def test_cached_body_and_graph_refuse_new_symlink_directory(tmp_path):
    if not BINARY.exists():
        pytest.skip("Build the native core or set ANISGUARD_EXPERIMENTAL_CORE")
    (tmp_path / "records").mkdir()
    (tmp_path / "records" / "engine.py").write_text("return_ceiling = 4\n")
    with NativeEvidence(BINARY, tmp_path) as native:
        candidates = native.retrieve("Open records/engine.py:1")
        candidates[0]["requirement_ids"] = ["current_source"]
        request = {
            "schema_version": 1,
            "request_id": "ancestor-scope",
            "repo_scope": str(tmp_path),
            "text": "Explain source.",
            "project_purpose": "Scope preservation",
            "observations": [],
            "constraints": [],
        }
        graph = _build_native_graph(
            request, {}, [{"id": "current_source", "dependencies": []}], candidates
        )
        native.prepare_graph(graph)
        native.retrieve("Open records/engine.py:1")
        (tmp_path / "records").rename(tmp_path / "records-moved")
        (tmp_path / "records").symlink_to("records-moved", target_is_directory=True)
        with pytest.raises(NativeSourceDriftError, match="source index drifted"):
            native.retrieve("Open records/engine.py:1")
        assert native.last_response["source_drift"] is True
        assert native.last_response["counters"]["cache_invalidations"] == 1
        with pytest.raises(NativeSourceDriftError, match="source index drifted"):
            native.render("ceiling", [candidates[0]["id"]])
        assert "return_ceiling" not in native.last_response.get("packet", "")
        with pytest.raises(NativeEvidenceError, match="source drifted"):
            native.activate_graph(["request:ancestor-scope"])


def test_native_graph_conjunction_ranking_unknown_and_budget_bounds(native):
    request, requirements, candidates = graph_inputs(native)
    graph = _build_native_graph(
        request, {"phase": "planning"}, requirements, candidates
    )
    assert native.prepare_graph(graph)["adjacency_indexed"] is True
    requirement_only = native.activate_graph(["requirement:current_source"])
    both = native.activate_graph(
        ["requirement:current_source", "observation:condition"]
    )
    assert (
        both["candidate_ranking"][0]["score"]
        > requirement_only["candidate_ranking"][0]["score"]
    )
    assert len(both["candidate_ranking"][0]["reasons"]) == 2
    bounded = native.activate_graph(["request:native-graph"], max_nodes=1, max_edges=1)
    assert bounded["truncated"] is True and bounded["edges_examined"] <= 1
    unknown = _build_native_graph(
        request, {"phase": None}, requirements, candidates, graph
    )
    native.prepare_graph(unknown)
    activated = native.activate_graph(["request:native-graph"])
    assert "observation:condition" in activated["unknown_condition_nodes"]


def test_graph_rejects_fabricated_identity_and_drift_between_prepare_activate(native):
    request, requirements, candidates = graph_inputs(native)
    graph = _build_native_graph(request, {}, requirements, candidates)
    forged = copy.deepcopy(graph)
    next(n for n in forged["nodes"] if n["type"] == "candidate")["source_identity"][
        "source_sha256"
    ] = "0" * 64
    with pytest.raises(NativeEvidenceError, match="identity drifted"):
        native.prepare_graph(forged)
    native.prepare_graph(graph)
    (native.repo / "engine.py").write_text("different content\n")
    with pytest.raises(NativeEvidenceError, match="source drifted"):
        native.activate_graph(["request:native-graph"])


@pytest.mark.parametrize(
    "relation,kind,status",
    [
        ("supersedes", "supersession", "superseded"),
        ("contradicts", "contradiction", "contradicted"),
    ],
)
def test_graph_supersession_and_contradiction_affect_rank_reasons(
    native, relation, kind, status
):
    request, requirements, candidates = graph_inputs(native)
    other = native.retrieve("Open unrelated.py:1")
    for candidate in other:
        candidate["requirement_ids"] = ["current_source"]
    request["observations"].extend(
        [
            {
                "id": "old",
                "kind": "preference",
                "text": "Old source choice.",
                "repo_scope": str(native.repo),
                "reviewed": True,
                "revision": 1,
                "evidence_refs": ["unrelated.py"],
            },
            {
                "id": "new",
                "kind": "correction",
                "text": "Supersedes old.",
                "repo_scope": str(native.repo),
                "reviewed": True,
                "revision": 2,
                relation: ["old"],
                "evidence_refs": ["engine.py"],
            },
        ]
    )
    graph = _build_native_graph(
        request, {"phase": "planning"}, requirements, candidates + other
    )
    native.prepare_graph(graph)
    activated = native.activate_graph(
        ["request:native-graph", "requirement:current_source"]
    )
    ranking = {row["id"]: row for row in activated["candidate_ranking"]}
    assert ranking[other[0]["id"]]["status"] == status
    assert ranking[candidates[0]["id"]]["score"] > ranking[other[0]["id"]]["score"]
    assert any(
        reason.startswith(kind + ":") for reason in ranking[other[0]["id"]]["reasons"]
    )


def test_solver_is_native_and_reports_feasible_baseline_and_exhaustion(native):
    problem = {
        "utilities": [2, 1],
        "costs": [10, 10],
        "coverage": [[1, 0], [0, 1]],
        "requirement_weights": [2, 2],
        "max_cost": 20,
        "max_items": 2,
        "dependencies": [[1, 0]],
        "hard_conflicts": [],
        "conflicts": [],
        "redundancy": [],
    }
    for solver in ("discrete", "hamiltonian", "port_hamiltonian"):
        result = native.solve_bundle(problem, solver=solver, deadline_s=0.2)
        assert result["ok"] is True and result["solver"] == solver
        assert result["objective"] >= result["baseline_objective"]
        assert result["selected_cost"] <= 20
        if 1 in result["selected"]:
            assert 0 in result["selected"]
    exhausted = native.solve_bundle(problem, deadline_s=0)
    assert exhausted["time_budget_exhausted"] is True
    assert exhausted["status"] == "time_budget_exhausted"


def test_native_deadlines_scope_and_root_identity_fail_closed(native):
    with pytest.raises(TimeoutError):
        native.retrieve("engine", deadline_s=0)
    with pytest.raises(NativeEvidenceError, match="exact-scope"):
        native.prepare_graph(
            {
                "schema_version": 1,
                "repo_scope": "/foreign",
                "derived_view": True,
                "durable_memory_tier": False,
            }
        )
    original = native.repo
    moved = original.with_name(original.name + "-moved")
    original.rename(moved)
    original.mkdir()
    try:
        with pytest.raises(NativeEvidenceError, match="root identity changed"):
            native.retrieve("engine")
    finally:
        original.rmdir()
        moved.rename(original)
