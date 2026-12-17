"""REA projections must retain the graph's exact source provenance."""

import copy
import hashlib

import pytest

from anisguard.core import source_graph as graph


def test_derived_facts_validate_hash_pin_range_and_unique_identity():
    sha = hashlib.sha256(b'fetch("/api/x");\n').hexdigest()
    where = {"path": "main.js", "sha256": sha, "line": 1, "end_line": 1}
    fact = {
        **where,
        "id": "rea:" + "a" * 24,
        "engine": "rea-static",
        "pin": "e" * 40,
        "kind": "call",
        "name": "fetch",
    }
    value = {"derived_packets": [fact]}
    manifest = {"main.js": {"sha256": sha}}
    graph._validate_application_records(value, manifest)
    for patch in (
        {"path": "../other.js"},
        {"sha256": "f" * 64},
        {"line": 0},
        {"pin": "invented"},
        {"kind": "runtime_use"},
    ):
        broken = copy.deepcopy(value)
        broken["derived_packets"][0].update(patch)
        with pytest.raises(graph.SourceGraphError):
            graph._validate_application_records(broken, manifest)
    value["derived_packets"].append(dict(fact))
    with pytest.raises(graph.SourceGraphError):
        graph._validate_application_records(value, manifest)


def test_derived_packet_cannot_claim_lines_beyond_source_bytes():
    value = {
        "nodes": [],
        "unresolved": [],
        "http_clients": [],
        "edges": [],
        "derived_packets": [{"path": "main.js", "line": 1, "end_line": 9}],
    }
    with pytest.raises(graph.SourceGraphError):
        graph._check_ranges(value, {"main.js": b"one line"})


def test_actual_thin_graph_identity_keeps_freshness_without_copying_relations(
    tmp_path, monkeypatch
):

    root = tmp_path / "project"
    root.mkdir()
    (root / ".git").mkdir()
    source = root / "main.js"
    source.write_text("export function leaf(){return 1;} leaf();\n")
    monkeypatch.setattr(graph, "CACHE_DIR", tmp_path / "cache")
    if not graph.GRAPH_CLI.is_file():
        pytest.skip("Built Source Lens engine is unavailable")
    full = graph.analyze(str(root))

    def refuse_copy(*_args, **_kwargs):
        raise AssertionError("Identity inspection must not copy the whole graph")

    monkeypatch.setattr(graph.copy, "deepcopy", refuse_copy)
    packet = graph.inspect_identity(str(root))
    assert packet["graph_id"] == full["graph_id"]
    assert packet["freshness"] == "current"
    assert packet["edge_count"] == len(full["edges"])
    assert "edges" not in packet and "nodes" not in packet
    assert len(str(packet)) < 1000
    source.write_text("export function leaf(){return 2;} leaf();\n")
    stale = graph.inspect_identity(str(root))
    assert stale["status"] == "stale" and stale["freshness"] == "source_changed"
