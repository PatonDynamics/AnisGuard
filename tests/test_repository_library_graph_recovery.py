"""Recover source eligibility after a stale graph capture becomes current again."""

from __future__ import annotations

import hashlib
import json
import os
import sqlite3
from pathlib import Path

import pytest

from anisguard.controller.context_controller_library import prepare_source_scope
from anisguard.core import repository_library as library
from anisguard.core import repository_library_controls as controls
from anisguard.core import source_graph


def _set_modes(monkeypatch, tmp_path: Path, root: Path, mode: str) -> None:
    state = tmp_path / "isolated-user-state"
    state.mkdir(exist_ok=True)
    (state / "config.json").write_text(
        json.dumps({"repository-library-mode": mode}), encoding="utf-8"
    )
    (root / ".agents" / "shield_config.json").write_text(
        json.dumps({"repository_library_mode": mode}), encoding="utf-8"
    )
    monkeypatch.setenv("ANISGUARD_STATE_DIR", str(state))
    monkeypatch.setenv("ANISGUARD_USER_HOME", str(tmp_path / "isolated-user-home"))


def _apply_build(root: Path) -> dict:
    preview = library.preview_build(str(root))
    applied = library.apply_build(str(root), preview, preview["preview_id"])
    assert applied["status"] == "applied"
    return applied


def _current_build(root: Path) -> tuple[str, str | None, str, int, str | None]:
    database = root / ".agents" / "library" / "repository.sqlite3"
    with sqlite3.connect(database) as connection:
        build_id = connection.execute(
            "SELECT value FROM meta WHERE key='current_build_id'"
        ).fetchone()[0]
        graph_id, graph_state = connection.execute(
            "SELECT graph_id,graph_state FROM builds WHERE id=?", (build_id,)
        ).fetchone()
        relation_count = connection.execute(
            "SELECT count(*) FROM relations WHERE graph_id=?", (graph_id,)
        ).fetchone()[0]
        published_id = connection.execute(
            "SELECT value FROM meta WHERE key='current_graph_id'"
        ).fetchone()[0]
    return build_id, graph_id, graph_state, relation_count, published_id


def _graph_snapshot(root: Path, graph_id: str) -> tuple[str, str, int] | None:
    database = root / ".agents" / "library" / "repository.sqlite3"
    with sqlite3.connect(database) as connection:
        return connection.execute(
            "SELECT state,freshness,edge_count FROM graph_snapshots WHERE graph_id=?",
            (graph_id,),
        ).fetchone()


def _source_request() -> dict:
    return {
        "host_context": {
            "active_path": "active.py",
            "current_request": "Explain the active.py dependency path.",
        }
    }


def test_same_id_graph_recovery_requests_rebuild_and_restores_auto_eligibility(
    tmp_path, monkeypatch
):
    if not source_graph.GRAPH_CLI.is_file():
        pytest.skip("Built Source Lens graph CLI is unavailable")

    root = tmp_path / "repo"
    (root / ".git").mkdir(parents=True)
    (root / ".agents").mkdir()
    (root / "active.py").write_text(
        "from dep import resolve\nactive_value = resolve()\n", encoding="utf-8"
    )
    (root / "dep.py").write_text(
        "def resolve():\n    return 'dep marker'\n", encoding="utf-8"
    )
    monkeypatch.setattr(source_graph, "CACHE_DIR", tmp_path / "source-graph-cache")
    _set_modes(monkeypatch, tmp_path, root, "auto")

    original_graph = source_graph.analyze(str(root), ".")
    assert original_graph["freshness"] == "current"
    assert original_graph["status"] in {"ready", "partial"}
    node_paths = {node["id"]: node.get("path") for node in original_graph["nodes"]}
    assert any(
        node_paths.get(edge.get("source")) == "active.py"
        and node_paths.get(edge.get("target")) == "dep.py"
        and edge.get("confidence") == "static"
        for edge in original_graph["edges"]
    ), "the real Source Lens graph must contain active.py -> dep.py"

    # A changed engine identity makes the real cached Source Lens graph stale
    # without changing repository-library source bytes or its inventory.
    engine_identity = source_graph._engine_identity
    monkeypatch.setattr(source_graph, "_engine_identity", lambda: "changed-engine")
    stale_graph = source_graph.inspect(str(root), ".")
    assert stale_graph["status"] == "stale"
    assert stale_graph["freshness"] == "engine_changed"
    assert stale_graph["graph_id"] == original_graph["graph_id"]

    legacy_build = _apply_build(root)
    legacy_receipt = root / legacy_build["receipt_path"]
    expired_mtime = (
        legacy_receipt.stat().st_mtime - library.AUTO_BUILD_COOLDOWN_SECONDS - 1
    )
    os.utime(legacy_receipt, (expired_mtime, expired_mtime))
    stale_build, diagnostic_id, stale_state, stale_relations, published_id = (
        _current_build(root)
    )
    assert diagnostic_id == original_graph["graph_id"]
    assert stale_state != "current"
    assert stale_relations == 0
    assert published_id == ""
    assert _graph_snapshot(root, diagnostic_id) is None

    # Upgrade a temporary SQLite fixture to the legacy layout: old builds kept
    # the diagnostic graph ID in meta and retained a zero-edge stale snapshot.
    database = root / ".agents" / "library" / "repository.sqlite3"
    with sqlite3.connect(database) as connection:
        connection.execute(
            "UPDATE meta SET value=? WHERE key='current_graph_id'", (diagnostic_id,)
        )
        connection.execute(
            "INSERT INTO graph_snapshots(graph_id,state,freshness,edge_count,"
            "derived_count,application_count,unknown_json,created_at) "
            "VALUES(?,?,?,?,?,?,?,?)",
            (
                diagnostic_id,
                "stale",
                "engine_changed",
                0,
                0,
                0,
                "{}",
                "legacy-fixture",
            ),
        )
    assert _graph_snapshot(root, diagnostic_id) == ("stale", "engine_changed", 0)

    monkeypatch.setattr(source_graph, "_engine_identity", engine_identity)
    recovered_graph = source_graph.inspect(str(root), ".")
    assert recovered_graph["status"] in {"ready", "partial"}
    assert recovered_graph["freshness"] == "current"
    assert recovered_graph["graph_id"] == diagnostic_id

    recovery = library.inspect(str(root))
    assert recovery["status"] == "stale"
    assert recovery["needs_build"] is True
    assert recovery["graph_capture_missing"] is True
    assert recovery["source_inventory_changed"] is False
    assert recovery["graph"]["graph_id"] == diagnostic_id

    # Manual reads disclose unavailable graph evidence instead of presenting
    # the missing relation rows as a known-empty current graph.
    _set_modes(monkeypatch, tmp_path, root, "manual")
    before_manual = _current_build(root)[0]
    manual_scope = prepare_source_scope(str(root), _source_request())
    assert manual_scope["status"] == "manual"
    assert _current_build(root)[0] == before_manual

    dossier = controls.dispatch(root, "dossier", {"path": "active.py"})
    query = controls.dispatch(
        root,
        "query",
        {"query": "Explain active.py and dep.py.", "active_path": "active.py"},
    )
    assert dossier["relations"]["status"] == "unknown"
    assert dossier["relations"]["unknown_reason"] == "no_current_graph_id"
    assert query["freshness"] == "unknown"
    assert query["dependency_manifest"]["unknown_reason"] == (
        "library_graph_not_materialized"
    )
    assert _current_build(root)[0] == before_manual

    _set_modes(monkeypatch, tmp_path, root, "off")
    before_off = _current_build(root)[0]
    off_scope = prepare_source_scope(str(root), _source_request())
    assert off_scope["status"] == "off"
    assert _current_build(root)[0] == before_off
    assert library.inspect(str(root))["needs_build"] is True

    _set_modes(monkeypatch, tmp_path, root, "auto")
    auto_scope = prepare_source_scope(str(root), _source_request())
    assert auto_scope["status"] == "ready"
    assert set(auto_scope["allowed_paths"]) == {"active.py", "dep.py"}
    (
        final_build,
        final_graph_id,
        final_state,
        final_relations,
        published_id,
    ) = _current_build(root)
    assert final_build != stale_build
    assert final_graph_id == original_graph["graph_id"]
    assert final_state == "current"
    assert final_relations > 0
    assert published_id == final_graph_id
    assert library.inspect(str(root))["needs_build"] is False
    assert _graph_snapshot(root, final_graph_id) == (
        "current",
        "current",
        final_relations,
    )

    for path in ("active.py", "dep.py"):
        dossier = library.dossier(str(root), path)
        assert dossier["graph_member"] is True
        assert dossier["analysis_coverage"]["state"] == "source_manifest_member"


def test_temporary_cache_absence_preserves_an_existing_materialized_build(
    tmp_path, monkeypatch
):
    if not source_graph.GRAPH_CLI.is_file():
        pytest.skip("Built Source Lens graph CLI is unavailable")
    root = tmp_path / "repo"
    (root / ".git").mkdir(parents=True)
    (root / ".agents").mkdir()
    (root / "active.py").write_text("from dep import value\n")
    (root / "dep.py").write_text("value = 42\n")
    cache = tmp_path / "cache"
    monkeypatch.setattr(source_graph, "CACHE_DIR", cache)
    _set_modes(monkeypatch, tmp_path, root, "manual")
    source_graph.analyze(str(root), ".")
    _apply_build(root)
    before = _current_build(root)
    database = root / ".agents/library/repository.sqlite3"
    before_hash = hashlib.sha256(database.read_bytes()).hexdigest()
    held_cache = tmp_path / "held-cache"
    cache.rename(held_cache)
    try:
        assert source_graph.inspect_identity(str(root))["status"] == "not_analyzed"
        preview = library.preview_build(str(root))
        result = library.apply_build(str(root), preview, preview["preview_id"])
        assert result["status"] == "no_change"
        assert result["receipt_id"] is None
        assert _current_build(root) == before
        assert hashlib.sha256(database.read_bytes()).hexdigest() == before_hash
        dossier = library.dossier(str(root), "active.py")
        assert dossier["relations"]["status"] == "unknown"
    finally:
        held_cache.rename(cache)
    assert library.dossier(str(root), "active.py")["relations"]["outgoing_total"] > 0
