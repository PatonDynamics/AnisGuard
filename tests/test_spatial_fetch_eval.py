# ruff: noqa: E402
# Standalone pytest entry points need the repository import bootstrap below.
"""Real native retrieval comparisons, never estimated packet sizes."""

from __future__ import annotations

import hashlib
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from scripts.spatial_fetch_eval import (
    compute_tree_distance,
    get_topological_neighbors,
    run_benchmark,
)
from tests.test_controller_source_chain import chain_repo  # noqa: F401


@pytest.mark.parametrize(
    "left,right,distance",
    [
        ("server.py", "server.ps1", 2),
        ("server.py", "server.py", 0),
        ("ui/app.js", "ui/style.css", 2),
        ("ui/app.js", "tests/test_server.py", 4),
    ],
)
def test_tree_distance(left, right, distance):
    assert compute_tree_distance(left, right) == distance


def test_foreign_database_never_becomes_a_neighbor_source(tmp_path, monkeypatch):
    import scripts.spatial_fetch_eval as evaluator

    root = tmp_path / "repo"
    root.mkdir()
    foreign = tmp_path / "foreign.sqlite3"
    foreign.write_bytes(b"not opened")
    monkeypatch.setattr(
        evaluator, "_relation_plan", lambda *_: pytest.fail("foreign DB was inspected")
    )
    assert get_topological_neighbors(foreign, "server.py", repo_scope=root) == {}


@pytest.mark.parametrize("budget", [512, 8192])
def test_actual_packets_share_frozen_index_and_obey_exact_utf8_budget(
    chain_repo,  # noqa: F811
    experimental_core_binary,
    budget,
):
    root, _ = chain_repo
    before = {
        p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in root.glob("*.py")
    }
    result = run_benchmark(
        "orchid_marker",
        "caller.py",
        budget,
        repo_scope=root,
        binary=experimental_core_binary,
    )
    assert result["status"] == "measured"
    assert result["learning_performed"] is False
    assert result["answer_quality"] == "unknown_without_independent_reviewed_labels"
    assert set(result["conditions"]) == {"lexical", "relation", "relation_dense"}
    for condition in result["conditions"].values():
        raw = condition["packet"].encode("utf-8")
        assert condition["packet_utf8_bytes"] == len(raw) <= budget
        assert condition["packet_sha256"] == hashlib.sha256(raw).hexdigest()
    if budget == 8192:
        assert "return 73" not in result["conditions"]["lexical"]["packet"]
        assert "return 73" in result["conditions"]["relation"]["packet"]
        assert "return 73" in result["conditions"]["relation_dense"]["packet"]
    native = result["conditions"]["relation_dense"]["native_selection"]
    assert native["dense_execution"] is True
    assert 0 < native["dense_vectors_computed"] <= 100
    assert 0 < native["dense_clusters_formed"] <= 16
    assert (
        result["packed_envelope_bytes"]
        == result["conditions"]["relation_dense"]["packet_utf8_bytes"]
    )
    assert before == {
        p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in root.glob("*.py")
    }


def test_old_native_is_reported_unavailable_instead_of_measured(
    chain_repo,  # noqa: F811
    monkeypatch,
):
    from anisguard.controller import context_controller_native as native

    root, _ = chain_repo

    class Older:
        capabilities = ()

        def __init__(self, *_):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *_):
            pass

    monkeypatch.setattr(native, "NativeEvidence", Older)
    with pytest.raises(native.NativeEvidenceError, match="lacks source_plan_v1"):
        run_benchmark(
            "orchid_marker", "caller.py", repo_scope=root, binary=root / "unused"
        )
