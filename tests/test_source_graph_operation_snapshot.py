"""Focused tests for operation-local, cache-identity-bound graph reuse."""

import asyncio
import contextvars
import json
import os
from concurrent.futures import ThreadPoolExecutor

import pytest

from anisguard.core import repository_library as library
from anisguard.core import source_graph as graph


@pytest.fixture
def project(tmp_path, monkeypatch):
    root = tmp_path / "project"
    root.mkdir()
    (root / ".git").mkdir()
    monkeypatch.setattr(graph, "CACHE_DIR", tmp_path / "graph-cache")
    monkeypatch.setattr(graph, "_engine_identity", lambda: "engine-1")
    return root


def graph_value(root, graph_id="first", *, selection=".", source_stats=None):
    return {
        "version": 1,
        "repo_scope": str(root),
        "selection": selection,
        "engine_id": "engine-1",
        "source_stats": source_stats or {},
        "directory_stats": {},
        "graph": {
            "repo_scope": str(root),
            "selection": selection,
            "graph_id": graph_id,
            "status": "ready",
            "edges": [],
            "derived_packets": [],
        },
    }


def install_graph(root, graph_id="first", *, selection=".", source_stats=None):
    graph._save(
        root,
        selection,
        graph_value(root, graph_id, selection=selection, source_stats=source_stats),
    )


@pytest.fixture
def validation_counter(monkeypatch):
    calls = []
    monkeypatch.setattr(
        graph, "_validate_graph", lambda value, *_a, **_kw: calls.append(value)
    )
    return calls


def test_four_inspections_reuse_only_inside_one_operation(project, validation_counter):
    install_graph(project)

    with graph.read_operation(str(project)):
        assert [graph.inspect(str(project))["graph_id"] for _ in range(4)] == [
            "first",
            "first",
            "first",
            "first",
        ]
        assert len(validation_counter) == 1

    with graph.read_operation(str(project)):
        assert graph.inspect(str(project))["graph_id"] == "first"
    assert len(validation_counter) == 2


def test_cache_replacement_and_in_place_change_invalidate_snapshot(
    project, validation_counter
):
    install_graph(project, "first")
    cache_path = graph.CACHE_DIR / graph._cache_name(project, ".")
    with graph.read_operation(str(project)):
        assert graph.inspect(str(project))["graph_id"] == "first"
        replacement = graph.CACHE_DIR / "replacement.json"
        replacement.write_bytes(
            json.dumps(graph_value(project, "replacement")).encode()
        )
        replacement.chmod(0o600)
        os.replace(replacement, cache_path)
        assert graph.inspect(str(project))["graph_id"] == "replacement"
        assert len(validation_counter) == 2

        current = cache_path.read_bytes()
        value = graph_value(project, "in-place")
        cache_path.write_text(json.dumps(value), encoding="utf-8")
        cache_path.chmod(0o600)
        assert graph.inspect(str(project))["graph_id"] == "in-place"
        assert len(validation_counter) == 3
        assert current != cache_path.read_bytes()


@pytest.mark.parametrize(
    "mutation",
    [
        "corrupt",
        "empty_object",
        "foreign_repo",
        "missing_source_stats",
        "symlink",
        "mode",
    ],
)
def test_corrupt_link_and_mode_drift_are_never_reused(
    project, validation_counter, mutation, tmp_path
):
    install_graph(project)
    cache_path = graph.CACHE_DIR / graph._cache_name(project, ".")
    with graph.read_operation(str(project)):
        assert graph.inspect(str(project))["graph_id"] == "first"
        if mutation == "corrupt":
            cache_path.write_text("{broken", encoding="utf-8")
            cache_path.chmod(0o600)
        elif mutation in {"empty_object", "foreign_repo", "missing_source_stats"}:
            value = graph_value(project)
            if mutation == "empty_object":
                value = {}
            elif mutation == "foreign_repo":
                value["repo_scope"] = str(tmp_path / "foreign")
            else:
                value.pop("source_stats")
            cache_path.write_text(json.dumps(value), encoding="utf-8")
            cache_path.chmod(0o600)
        elif mutation == "symlink":
            target = tmp_path / "outside-cache.json"
            target.write_text(json.dumps(graph_value(project, "outside")))
            cache_path.unlink()
            cache_path.symlink_to(target)
        else:
            cache_path.chmod(0o644)
        result = graph.inspect(str(project))
        assert result["status"] == "not_analyzed"
        assert result["freshness"] == "not_analyzed"
        assert len(validation_counter) == 1


def test_source_and_engine_freshness_are_still_checked_each_inspection(
    project, monkeypatch, validation_counter
):
    source = project / "main.py"
    source.write_text("x = 1\n", encoding="utf-8")
    source_stat = graph._source(project, "main.py", read=False)[1]
    install_graph(project, source_stats={"main.py": source_stat})
    engine = ["engine-1"]
    monkeypatch.setattr(graph, "_engine_identity", lambda: engine[0])

    with graph.read_operation(str(project)):
        assert graph.inspect(str(project))["freshness"] == "current"
        source.write_text("x = 22\n", encoding="utf-8")
        assert graph.inspect(str(project))["freshness"] == "source_changed"
        engine[0] = "engine-2"
        assert graph.inspect(str(project))["freshness"] == "engine_changed"
    assert len(validation_counter) == 1


def test_replacement_during_freshness_reloads_before_return(
    project, monkeypatch, validation_counter
):
    install_graph(project, "first")
    original_freshness = graph._freshness
    replaced = [False]

    def replace_after_check(root, cache):
        result = original_freshness(root, cache)
        if not replaced[0]:
            replaced[0] = True
            install_graph(root, "second")
        return result

    monkeypatch.setattr(graph, "_freshness", replace_after_check)
    with graph.read_operation(str(project)):
        assert graph.inspect(str(project))["graph_id"] == "second"
    assert len(validation_counter) == 2


def test_public_graph_mutation_does_not_change_retained_snapshot(
    project, validation_counter
):
    install_graph(project)
    with graph.read_operation(str(project)):
        first = graph.inspect(str(project))
        first["edges"].append({"id": "caller mutation"})
        assert graph.inspect(str(project))["edges"] == []
    assert len(validation_counter) == 1


def test_nested_operation_and_exception_restore_outer_state(
    project, validation_counter
):
    install_graph(project)
    with graph.read_operation(str(project)):
        graph.inspect(str(project))
        with pytest.raises(RuntimeError):
            with graph.read_operation(str(project)):
                graph.inspect(str(project))
                raise RuntimeError("nested failure")
        graph.inspect(str(project))
    assert len(validation_counter) == 2


def test_inherited_async_child_does_not_share_parent_snapshot(
    project, validation_counter
):
    install_graph(project)

    async def run():
        with graph.read_operation(str(project)):
            graph.inspect(str(project))

            async def child():
                graph.inspect(str(project))

            await asyncio.create_task(child())
            graph.inspect(str(project))

    asyncio.run(run())
    assert len(validation_counter) == 2


def test_copied_context_in_worker_thread_does_not_share_snapshot(
    project, validation_counter
):
    install_graph(project)
    with graph.read_operation(str(project)):
        graph.inspect(str(project))
        context = contextvars.copy_context()
        with ThreadPoolExecutor(max_workers=1) as pool:
            pool.submit(context.run, graph.inspect, str(project)).result()
        graph.inspect(str(project))
    assert len(validation_counter) == 2


def test_captured_same_thread_context_cannot_reuse_after_operation_exit(
    project, validation_counter
):
    install_graph(project)
    with graph.read_operation(str(project)):
        graph.inspect(str(project))
        captured_state = graph._READ_OPERATION.get()
        context = contextvars.copy_context()

    assert captured_state.active is False
    assert captured_state.snapshots == {}
    for _ in range(2):
        assert context.run(graph.inspect, str(project))["graph_id"] == "first"
    assert len(validation_counter) == 3


def test_root_and_selection_are_separate_cache_keys(
    project, tmp_path, validation_counter
):
    other = tmp_path / "other"
    other.mkdir()
    (other / ".git").mkdir()
    install_graph(project, "root-one")
    install_graph(project, "selection-two", selection="src")
    install_graph(other, "root-two")

    with graph.read_operation(str(project)):
        assert graph.inspect(str(project))["graph_id"] == "root-one"
        assert graph.inspect(str(project), "src")["graph_id"] == "selection-two"
        assert graph.inspect(str(other))["graph_id"] == "root-two"
        assert graph.inspect(str(project))["graph_id"] == "root-one"
    assert len(validation_counter) == 3


def test_library_inspect_uses_identity_only_and_keeps_markdown_freshness(
    project, monkeypatch
):
    monkeypatch.setattr(library, "_scope", lambda _scope: project)
    monkeypatch.setattr(
        library,
        "_database_status",
        lambda _root: {
            "state": "recognized",
            "current_build_id": "build-1",
            "built_at": "test",
            "source_count": 1,
            "markdown_count": 1,
            "graph_id": "graph-1",
            "graph_state": "current",
            "inventory_fingerprint": "before-markdown-edit",
            "skipped": {},
        },
    )
    monkeypatch.setattr(
        library,
        "_inventory_fingerprint",
        lambda _root: ("after-markdown-edit", {}, {}),
    )
    calls = []

    def graph_snapshot(_root, *, identity_only=False):
        calls.append(identity_only)
        assert identity_only is True
        return {
            "state": "current",
            "freshness": "current",
            "graph_id": "graph-1",
            "edge_count": 128,
            "derived_count": 0,
            "unknown_reason": None,
        }

    monkeypatch.setattr(library, "_graph_snapshot", graph_snapshot)
    result = library.inspect(str(project))
    assert calls == [True]
    assert result["freshness"] == "stale"
    assert result["source_inventory_changed"] is True
    assert result["graph"]["edge_count"] == 128


@pytest.mark.parametrize("inspect", [graph.inspect, graph.inspect_identity])
def test_repeated_publication_during_validation_is_retryable_not_absence(
    project, monkeypatch, validation_counter, inspect
):
    install_graph(project)
    monkeypatch.setattr(graph, "_cache_file_token", lambda *_args: None)
    with graph.read_operation(str(project)):
        with pytest.raises(
            graph.SourceGraphError, match="Graph cache changed during inspection; retry"
        ) as raised:
            inspect(str(project))
    assert raised.value.http_status == 409
    assert len(validation_counter) == 2


@pytest.mark.parametrize("inspect", [graph.inspect, graph.inspect_identity])
def test_publication_churn_then_disappearance_is_not_reported_as_initial_absence(
    project, monkeypatch, validation_counter, inspect
):
    install_graph(project)
    original_token = graph._cache_file_token
    cache_path = graph.CACHE_DIR / graph._cache_name(project, ".")
    removed = [False]

    def disappear_after_validation(*args):
        if not removed[0]:
            removed[0] = True
            cache_path.unlink()
        return original_token(*args)

    monkeypatch.setattr(graph, "_cache_file_token", disappear_after_validation)
    with graph.read_operation(str(project)):
        with pytest.raises(graph.SourceGraphError) as raised:
            inspect(str(project))
        assert raised.value.http_status == 409
    # On a later independent observation the absence can be established.
    assert inspect(str(project))["status"] == "not_analyzed"
    assert len(validation_counter) == 1


@pytest.mark.parametrize("inspect", [graph.inspect, graph.inspect_identity])
def test_cache_disappearing_after_freshness_is_retryable_within_observation(
    project, monkeypatch, validation_counter, inspect
):
    install_graph(project)
    original_freshness = graph._freshness
    cache_path = graph.CACHE_DIR / graph._cache_name(project, ".")
    removed = [False]

    def disappear_after_freshness(root, cache):
        result = original_freshness(root, cache)
        if not removed[0]:
            removed[0] = True
            cache_path.unlink()
        return result

    monkeypatch.setattr(graph, "_freshness", disappear_after_freshness)
    with graph.read_operation(str(project)):
        with pytest.raises(graph.SourceGraphError) as raised:
            inspect(str(project))
        assert raised.value.http_status == 409
    assert inspect(str(project))["status"] == "not_analyzed"
    assert len(validation_counter) == 1
