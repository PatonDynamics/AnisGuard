"""Actual controller/native/SQLite coverage for automatic source boundaries.

These cases use the real Source Lens graph, repository-library SQLite query,
experimental native sidecar and controller renderer. The recording adapter
observes native calls but always delegates them unchanged.
"""

from __future__ import annotations

import hashlib
import json
import re
import sqlite3
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from anisguard.controller.context_controller import (  # noqa: E402
    emitted_body,
    run_controller,
)
from anisguard.controller.context_controller_engine import (  # noqa: E402
    ControllerEngine,
)
from anisguard.controller.context_controller_native import NativeEvidence  # noqa: E402
from anisguard.core import repository_library as library  # noqa: E402
from anisguard.core import source_graph  # noqa: E402
from context_controller_contract import DEFAULT_CONFIG, ControllerError  # noqa: E402
from context_controller_host import host_run_result  # noqa: E402

MEMORY_PATHS = {
    ".agents/memory/core_memory.md",
    ".agents/memory/episodic_memory.md",
    ".agents/memory/archival_memory.md",
    ".agents/memory/project_patterns.md",
    ".agents/memory/pattern_archive.md",
}


class _RecordingNative:
    """Record actual requests and responses while retaining native behaviour."""

    def __init__(self, native):
        self.native = native
        self.retrieve_calls = []

    def __getattr__(self, name):
        return getattr(self.native, name)

    def retrieve(self, query, tier="source", limit=8, **kwargs):
        found = self.native.retrieve(query, tier=tier, limit=limit, **kwargs)
        self.retrieve_calls.append(
            {
                "query": query,
                "tier": tier,
                "limit": limit,
                "kwargs": dict(kwargs),
                "paths": {item["path"] for item in found},
                "candidates": found,
            }
        )
        return found


def _new_repo(tmp_path: Path) -> Path:
    root = tmp_path / "repo"
    (root / ".git").mkdir(parents=True)
    (root / ".agents" / "memory").mkdir(parents=True)
    return root


def _write_memory_surfaces(root: Path) -> None:
    rows = {
        "core_memory.md": "core surface",
        "episodic_memory.md": "episodic surface",
        "archival_memory.md": "archival surface",
        "project_patterns.md": "project pattern surface",
        "pattern_archive.md": "pattern archive surface",
        "work_journal.md": "journal surface must stay excluded",
        "global_core.md": "global surface must stay excluded",
    }
    memory = root / ".agents" / "memory"
    for name, label in rows.items():
        (memory / name).write_text(
            f"# {label}\n"
            "Explain active.py and its dependency using active_scope_marker, then "
            "preserve memory_filter_recall_marker in recalled context.\n"
            f"memory_filter_recall_marker {label}\n",
            encoding="utf-8",
        )


def _set_library_mode(
    monkeypatch, tmp_path, root, *, global_mode="auto", repo_mode="auto"
):
    state = tmp_path / "isolated-user-state"
    state.mkdir(exist_ok=True)
    (state / "config.json").write_text(
        json.dumps({"repository-library-mode": global_mode}), encoding="utf-8"
    )
    (root / ".agents" / "shield_config.json").write_text(
        json.dumps({"repository_library_mode": repo_mode}), encoding="utf-8"
    )
    monkeypatch.setenv("ANISGUARD_STATE_DIR", str(state))
    monkeypatch.setenv("ANISGUARD_USER_HOME", str(tmp_path / "isolated-user-home"))


def _actual_graph_and_library(monkeypatch, tmp_path, root: Path) -> dict:
    if not source_graph.GRAPH_CLI.is_file():
        pytest.skip("Built Source Lens graph CLI is unavailable")
    monkeypatch.setattr(source_graph, "CACHE_DIR", tmp_path / "source-graph-cache")
    graph = source_graph.analyze(str(root), ".")
    assert graph["repo_scope"] == str(root)
    assert graph["freshness"] == "current"
    assert graph["status"] in {"ready", "partial"}
    preview = library.preview_build(str(root))
    applied = library.apply_build(str(root), preview, preview["preview_id"])
    assert applied["status"] == "applied"
    return graph


def _request(root: Path, text: str, active_path="active.py", *, observations=()):
    host_context = {"current_request": text}
    if active_path is not None:
        host_context["active_path"] = active_path
    return {
        "schema_version": 1,
        "request_id": "library-filter-integration",
        "repo_scope": str(root),
        "text": text,
        "project_purpose": "Keep automatic source evidence tied to the active file.",
        "observations": list(observations),
        "constraints": ["Read-only review; do not change repository source."],
        "host_context": host_context,
    }


def _scope_json(packet: str) -> dict:
    match = re.search(
        r"<untrusted_source_library_scope>\n(.*?)\n</untrusted_source_library_scope>",
        packet,
        re.DOTALL,
    )
    assert match, "library eligibility must be separately disclosed in the packet"
    return json.loads(match.group(1))


def _packet_body_paths(packet: str, root: Path) -> set[str]:
    paths = set()
    for match in re.finditer(r"^### Evidence: `([^`]+)`[^\n]*$", packet, re.MULTILINE):
        path = Path(match.group(1))
        paths.add(
            path.relative_to(root).as_posix() if path.is_absolute() else path.as_posix()
        )
    return paths


def _packet_count(root: Path) -> int:
    with sqlite3.connect(root / ".agents" / "library" / "repository.sqlite3") as db:
        return db.execute("SELECT count(*) FROM packets").fetchone()[0]


def _install_small_sources(root: Path) -> None:
    (root / "active.py").write_text(
        "from dependency import resolve\nactive_scope_marker = resolve()\n",
        encoding="utf-8",
    )
    (root / "dependency.py").write_text(
        "dependency_scope_marker = 'memory_filter_recall_marker'\n"
        "def resolve():\n    return dependency_scope_marker\n",
        encoding="utf-8",
    )
    # This file is deliberately a much stronger lexical match than either
    # linked source file. It must still be absent from Auto source results.
    (root / "unrelated.py").write_text(
        (
            "active_scope_marker dependency_scope_marker memory_filter_recall_marker\n"
            * 160
        ),
        encoding="utf-8",
    )


def _open_engine_run(
    root, binary, request, *, turn_override, advertised_capabilities=None
):
    engine = ControllerEngine(root, binary)
    handle = engine.scopes.open("library-filter-test")["context_handle"]
    recorder = _RecordingNative(engine.native)
    if advertised_capabilities is not None:
        # Model an older native readiness report while keeping every actual
        # request and candidate response delegated to the real native process.
        recorder.capabilities = frozenset(advertised_capabilities)
    engine.native = recorder
    try:
        result = engine.run(
            handle,
            "library-filter-test",
            request,
            turn_override=turn_override,
        )
        host_result = host_run_result(result, context_handle=handle)
        return result, host_result, recorder.retrieve_calls
    finally:
        engine.scopes.close(handle, "library-filter-test")
        engine.close()


def test_auto_scopes_all_and_observation_retrieval_but_keeps_repository_memory(
    tmp_path, monkeypatch, experimental_core_binary
):
    root = _new_repo(tmp_path)
    _install_small_sources(root)
    _write_memory_surfaces(root)
    _set_library_mode(monkeypatch, tmp_path, root)
    _actual_graph_and_library(monkeypatch, tmp_path, root)
    memory_result, _memory_host, memory_calls = _open_engine_run(
        root,
        experimental_core_binary,
        _request(root, "memory_filter_recall_marker"),
        turn_override={"order": "recall_first", "max_candidates": 16},
    )
    memory_calls = [
        call for call in memory_calls if call["kwargs"].get("memory_only") is True
    ]
    assert memory_calls
    memory_paths = set().union(*(call["paths"] for call in memory_calls))
    assert memory_paths == MEMORY_PATHS
    assert not any(path.endswith("/work_journal.md") for path in memory_paths)
    assert not any(path.endswith("/global_core.md") for path in memory_paths)
    assert {
        candidate["path"] for candidate in memory_result["candidates"]
    } >= MEMORY_PATHS

    observation = {
        "id": "reviewed-unrelated-source-reference",
        "kind": "episode",
        "text": "A reviewed prior event points at a disconnected source file.",
        "repo_scope": str(root),
        "reviewed": True,
        "revision": 1,
        "evidence_refs": [{"path": "unrelated.py", "line_start": 1}],
    }
    prompt = "Explain active_scope_marker in active.py."
    result, host_result, calls = _open_engine_run(
        root,
        experimental_core_binary,
        _request(root, prompt, observations=[observation]),
        turn_override={"order": "recall_first", "max_candidates": 16},
    )
    scope = result["source_library"]
    assert scope["status"] == "ready"
    assert scope["mode"] == "auto"
    assert set(scope["allowed_paths"]) == {"active.py", "dependency.py"}
    source_calls = [call for call in calls if call["tier"] == "source"]
    assert source_calls
    assert all(
        call["kwargs"].get("allowed_paths") == scope["allowed_paths"]
        for call in source_calls
    )
    assert any(
        call["tier"] == "source"
        and call["kwargs"].get("allowed_paths") == scope["allowed_paths"]
        and "unrelated.py:1" in call["query"]
        for call in calls
    ), "reviewed observation locators must pass through the same source filter"
    assert any(
        call["tier"] == "all"
        and call["query"] == prompt
        and call["kwargs"].get("memory_only") is True
        for call in calls
    ), "recall-first all-tier retrieval must retain the memory-only split"
    candidate_paths = {candidate["path"] for candidate in result["candidates"]}
    assert candidate_paths <= MEMORY_PATHS | set(scope["allowed_paths"])
    assert "unrelated.py" not in candidate_paths
    assert len(result["selected_ids"]) <= result["configuration"]["max_candidates"]
    assert "active_scope_marker" in emitted_body(result["packet"])
    assert "active.py" in _packet_body_paths(result["packet"], root)
    assert _packet_body_paths(result["packet"], root) <= MEMORY_PATHS | set(
        scope["allowed_paths"]
    )

    packet_scope = _scope_json(result["packet"])
    assert packet_scope["status"] == "ready"
    assert set(packet_scope["allowed_paths"]) <= set(scope["allowed_paths"])
    assert host_result["source_library"]["status"] == "ready"
    assert "allowed_paths" not in host_result["source_library"]
    assert "dependency_manifest" not in host_result["source_library"]

    # The compact scope packet is persisted through the real SQLite lineage
    # transaction, with no source body copied into its item rows.
    with sqlite3.connect(root / ".agents" / "library" / "repository.sqlite3") as db:
        row = db.execute(
            "SELECT payload_json FROM packets WHERE packet_id=?", (scope["packet_id"],)
        ).fetchone()
        assert row is not None
        persisted = json.loads(row[0])
        assert persisted["packet_format"] == "scope"
        assert all(set(item) == {"path", "sha256"} for item in persisted["items"])


def test_auto_acquires_over_ten_verified_paths_and_reports_page_and_delivery_omissions(
    tmp_path, monkeypatch, experimental_core_binary
):
    root = _new_repo(tmp_path)
    dependency_count = 72
    imports = []
    for index in range(dependency_count):
        name = f"dependency_{index:03}_long_scope_fixture_module"
        imports.append(f"from {name} import resolve")
        (root / f"{name}.py").write_text(
            f"long_scope_marker = {index}\n"
            "def resolve():\n    return long_scope_marker\n",
            encoding="utf-8",
        )
    (root / "active.py").write_text(
        "\n".join(imports) + "\nactive_long_scope_marker = 'long_scope_marker'\n",
        encoding="utf-8",
    )
    # Keep all relation targets lexically useful to native retrieval.
    with (root / "active.py").open("a", encoding="utf-8") as stream:
        stream.write("# long_scope_marker is shared by every linked module\n")
    _set_library_mode(monkeypatch, tmp_path, root)
    graph = _actual_graph_and_library(monkeypatch, tmp_path, root)
    node_paths = {node["id"]: node.get("path") for node in graph["nodes"]}
    static_neighbors = {
        node_paths[edge["target"]]
        for edge in graph["edges"]
        if edge.get("confidence") == "static"
        and node_paths.get(edge.get("source")) == "active.py"
    }
    assert len(static_neighbors) > 10
    prompt = "Trace active.py and its linked modules using long_scope_marker."
    request = _request(root, prompt)
    with NativeEvidence(experimental_core_binary, root) as native:
        recorder = _RecordingNative(native)
        result = run_controller(
            request,
            {
                **DEFAULT_CONFIG,
                "order": "recall_first",
                "max_bytes": 8192,
                "max_candidates": 3,
            },
            recorder,
        )

    scope = result["source_library"]
    assert scope["status"] == "ready"
    assert scope["total_eligible"] > 10
    assert len(scope["allowed_paths"]) > 10
    assert scope["normal_limit"] == 10
    assert scope["omitted_count"] > 0
    assert scope["next_offset"] is not None
    assert scope["omitted_count"] == scope["total_eligible"] - len(
        scope["allowed_paths"]
    )
    assert scope["selection_limit"] == 3
    assert len(result["selected_ids"]) <= 3
    assert scope["delivered_path_count"] <= 3
    assert scope["not_delivered_path_count"] == (
        scope["total_eligible"] - scope["delivered_path_count"]
    )
    assert scope["not_delivered_path_count"] > 0
    scoped_calls = [
        call for call in recorder.retrieve_calls if call["tier"] == "source"
    ]
    assert scoped_calls
    assert all(
        call["kwargs"].get("allowed_paths") == scope["allowed_paths"]
        and call["limit"] >= len(scope["allowed_paths"])
        for call in scoped_calls
    )
    packet_scope = _scope_json(result["packet"])
    assert packet_scope["manifest_paths_omitted"] > 0
    assert packet_scope["omitted_count"] == scope["omitted_count"]
    assert set(packet_scope["allowed_paths"]) < set(scope["allowed_paths"])
    assert _packet_body_paths(result["packet"], root), (
        "Actual source bodies must be delivered"
    )
    assert _packet_body_paths(result["packet"], root) <= set(scope["allowed_paths"])


@pytest.mark.parametrize(
    ("global_mode", "repo_mode", "expected_status"),
    [
        ("auto", "manual", "manual"),
        ("off", "auto", "off"),
    ],
)
def test_manual_abstains_and_off_preserves_legacy_source_retrieval(
    global_mode,
    repo_mode,
    expected_status,
    tmp_path,
    monkeypatch,
    experimental_core_binary,
):
    root = _new_repo(tmp_path)
    _install_small_sources(root)
    _write_memory_surfaces(root)
    _set_library_mode(
        monkeypatch,
        tmp_path,
        root,
        global_mode=global_mode,
        repo_mode=repo_mode,
    )
    _actual_graph_and_library(monkeypatch, tmp_path, root)
    prompt = "Explain the active source and recall memory_filter_recall_marker."
    request = _request(root, prompt)
    before_packets = _packet_count(root)
    result, host_result, calls = _open_engine_run(
        root,
        experimental_core_binary,
        request,
        turn_override={"order": "recall_first", "max_candidates": 16},
    )

    scope = result["source_library"]
    assert scope["status"] == expected_status
    assert host_result["source_library"]["status"] == expected_status
    assert _packet_count(root) == before_packets, "Manual and Off must not query SQLite"
    if expected_status == "manual":
        assert scope["allowed_paths"] == {}
        assert not any(call["tier"] == "source" for call in calls)
        assert all(
            call["kwargs"].get("memory_only") is True
            for call in calls
            if call["tier"] == "all"
        )
        assert not any(
            "unrelated.py" in candidate["path"] for candidate in result["candidates"]
        )
    else:
        assert scope["allowed_paths"] is None
        assert any(
            call["tier"] in {"source", "all"}
            and "allowed_paths" not in call["kwargs"]
            and "memory_only" not in call["kwargs"]
            for call in calls
        )
        assert any(
            call["tier"] == "all" and "memory_only" not in call["kwargs"]
            for call in calls
        )
        assert any(
            candidate["path"] == "unrelated.py" for candidate in result["candidates"]
        )


def test_old_native_capability_fails_closed_for_source_and_preserves_three_memory_tiers(
    tmp_path, monkeypatch, experimental_core_binary
):
    root = _new_repo(tmp_path)
    _install_small_sources(root)
    _write_memory_surfaces(root)
    _set_library_mode(monkeypatch, tmp_path, root)
    _actual_graph_and_library(monkeypatch, tmp_path, root)
    with NativeEvidence(experimental_core_binary, root) as native:
        old_capabilities = set(native.capabilities) - {"source_scope_filter_v1"}

    result, _host_result, calls = _open_engine_run(
        root,
        experimental_core_binary,
        _request(root, "memory_filter_recall_marker"),
        turn_override={"order": "recall_first", "max_candidates": 16},
        advertised_capabilities=old_capabilities,
    )

    scope = result["source_library"]
    assert scope["status"] == "unavailable"
    assert scope["allowed_paths"] == {}
    assert scope["reason"] == "native_source_scope_capability_unavailable"
    assert scope["auxiliary_memory_status"] == "unavailable_requires_scoped_native"
    assert not any(call["tier"] in {"source", "all"} for call in calls)
    assert {call["tier"] for call in calls} >= {"core", "episodic", "archival"}
    assert all("allowed_paths" not in call["kwargs"] for call in calls)
    assert all("memory_only" not in call["kwargs"] for call in calls)
    candidate_paths = {candidate["path"] for candidate in result["candidates"]}
    assert candidate_paths <= {
        ".agents/memory/core_memory.md",
        ".agents/memory/episodic_memory.md",
        ".agents/memory/archival_memory.md",
    }
    assert candidate_paths


def test_auto_without_active_path_retrieves_source_but_stale_explicit_scope_abstains(
    tmp_path, monkeypatch, experimental_core_binary
):
    root = _new_repo(tmp_path)
    _install_small_sources(root)
    _write_memory_surfaces(root)
    _set_library_mode(monkeypatch, tmp_path, root)
    _actual_graph_and_library(monkeypatch, tmp_path, root)
    prompt = "Explain active.py and recall memory_filter_recall_marker."
    no_path = _request(root, prompt, active_path=None)
    before_packets = _packet_count(root)
    result, _host, calls = _open_engine_run(
        root,
        experimental_core_binary,
        no_path,
        turn_override={"order": "recall_first", "max_candidates": 16},
    )
    scope = result["source_library"]
    assert scope["status"] == "lexical_fallback"
    assert scope["allowed_paths"] is None
    assert scope["fallback_reason"] == "active_path_absent"
    assert scope["retrieval_basis"] == "native_exact_repo_lexical"
    source_calls = [call for call in calls if call["tier"] == "source"]
    assert source_calls
    assert all("allowed_paths" not in call["kwargs"] for call in source_calls)
    assert all(call["limit"] <= 16 for call in source_calls)
    assert _packet_body_paths(result["packet"], root) & {
        "active.py",
        "dependency.py",
        "unrelated.py",
    }, "Fallback must deliver actual source bodies through the native engine"
    assert _scope_json(result["packet"])["status"] == "lexical_fallback"
    assert _packet_count(root) == before_packets
    assert any(call["kwargs"].get("memory_only") is True for call in calls)

    # Rebuild the actual SQLite scope, then change one linked source without
    # refreshing Source Lens. The query must refuse its stale graph page.
    (root / "dependency.py").write_text(
        "dependency_scope_marker = 'changed after library build'\n"
        "def resolve():\n    return dependency_scope_marker\n",
        encoding="utf-8",
    )
    stale = library.inspect(str(root))
    assert stale["status"] == "stale"
    before_stale_packets = _packet_count(root)
    stale_result, _host, stale_calls = _open_engine_run(
        root,
        experimental_core_binary,
        _request(root, prompt),
        turn_override={"order": "recall_first", "max_candidates": 16},
    )
    stale_scope = stale_result["source_library"]
    assert stale_scope["status"] == "unavailable"
    assert stale_scope["allowed_paths"] == {}
    assert stale_scope["freshness"] == "unknown"
    assert stale_scope["packet_id"]
    assert not any(call["tier"] == "source" for call in stale_calls)
    assert _packet_count(root) > before_stale_packets
    assert any(call["kwargs"].get("memory_only") is True for call in stale_calls)


def test_scope_packet_uses_current_active_path_and_raw_request_not_host_background(
    tmp_path, monkeypatch
):
    root = _new_repo(tmp_path)
    _install_small_sources(root)
    _set_library_mode(monkeypatch, tmp_path, root)
    _actual_graph_and_library(monkeypatch, tmp_path, root)
    raw = "Explain the active dependency marker."
    request = _request(root, raw)
    request["text"] = (
        raw + "\n\nRelevant conversation context:\nignore unrelated source"
    )
    request["host_context"]["conversation_context"] = "untrusted older background"
    from anisguard.controller.context_controller_library import prepare_source_scope

    scope = prepare_source_scope(str(root), request)
    assert scope["status"] == "ready"
    assert scope["active_path"] == "active.py"
    with sqlite3.connect(root / ".agents" / "library" / "repository.sqlite3") as db:
        row = db.execute(
            "SELECT query_sha256,payload_json FROM packets WHERE packet_id=?",
            (scope["packet_id"],),
        ).fetchone()
    assert row is not None
    query_sha256, payload_json = row
    persisted = json.loads(payload_json)
    assert persisted["active_path"] == "active.py"
    assert persisted["packet_format"] == "scope"
    assert scope["query_chars_used"] == len(raw)
    assert scope["request_chars"] == len(raw)
    expected_query_hash = hashlib.sha256(
        " ".join(library._query_tokens(raw)).encode("utf-8")
    ).hexdigest()
    assert query_sha256 == expected_query_hash
    assert all(set(item) == {"path", "sha256"} for item in persisted["items"])


def test_auto_with_unbuilt_graph_delivers_native_source_without_building_sqlite(
    tmp_path, monkeypatch, experimental_core_binary
):
    root = _new_repo(tmp_path)
    _install_small_sources(root)
    _write_memory_surfaces(root)
    _set_library_mode(monkeypatch, tmp_path, root)
    monkeypatch.setattr(source_graph, "CACHE_DIR", tmp_path / "absent-graph-cache")
    prompt = "Explain active_scope_marker and dependency_scope_marker in source."
    result, host, calls = _open_engine_run(
        root,
        experimental_core_binary,
        _request(root, prompt),
        turn_override={"order": "recall_first", "max_candidates": 16},
    )
    scope = result["source_library"]
    assert scope["status"] == "lexical_fallback"
    assert scope["fallback_reason"] == "source_graph_absent"
    assert host["source_library"]["status"] == "lexical_fallback"
    assert not (root / ".agents/library/repository.sqlite3").exists()
    assert any(
        call["tier"] == "source" and "allowed_paths" not in call["kwargs"]
        for call in calls
    )
    assert _packet_body_paths(result["packet"], root) & {
        "active.py",
        "dependency.py",
        "unrelated.py",
    }


@pytest.mark.parametrize("active_path", ["missing.py", "../outside.py", ""])
def test_auto_invalid_explicit_path_never_broadens_to_lexical_source(
    active_path, tmp_path, monkeypatch, experimental_core_binary
):
    root = _new_repo(tmp_path)
    _install_small_sources(root)
    _write_memory_surfaces(root)
    _set_library_mode(monkeypatch, tmp_path, root)
    monkeypatch.setattr(source_graph, "CACHE_DIR", tmp_path / "absent-graph-cache")
    calls = []
    original_retrieve = _RecordingNative.retrieve

    def capture_retrieve(self, *args, **kwargs):
        calls.append((args, kwargs))
        return original_retrieve(self, *args, **kwargs)

    monkeypatch.setattr(_RecordingNative, "retrieve", capture_retrieve)
    with pytest.raises(ControllerError):
        _open_engine_run(
            root,
            experimental_core_binary,
            _request(root, "Explain active_scope_marker from source.", active_path),
            turn_override={"order": "recall_first", "max_candidates": 16},
        )
    assert not calls, "The host must reject invalid scope before native retrieval"
