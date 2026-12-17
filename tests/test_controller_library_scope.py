import hashlib
import json
import sqlite3
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from anisguard.controller.context_controller_library import (  # noqa: E402
    prepare_relation_scope,
    prepare_source_scope,
)
from anisguard.controller.context_controller_native import (  # noqa: E402
    _validated_source_plan,
)
from anisguard.core import repository_library as library  # noqa: E402
from anisguard.core import repository_library_controls as controls  # noqa: E402


def _repo(tmp_path, name="scope-repo"):
    root = tmp_path / name
    (root / ".git").mkdir(parents=True)
    (root / ".agents").mkdir()
    return root


def _install_graph(monkeypatch, root):
    source_rows = []
    nodes = []
    path_to_id = {}
    for path in sorted(root.rglob("*")):
        if not path.is_file():
            continue
        relative = path.relative_to(root).as_posix()
        if library._file_kind(relative) != "source":
            continue
        raw = path.read_bytes()
        digest = hashlib.sha256(raw).hexdigest()
        try:
            line_count = max(1, len(raw.decode("utf-8-sig").splitlines()))
        except UnicodeDecodeError:
            line_count = 0
        node_id = "file:" + relative
        path_to_id[relative] = node_id
        nodes.append(
            {
                "id": node_id,
                "kind": "file",
                "path": relative,
                "sha256": digest,
                "parsed": True,
            }
        )
        source_rows.append(
            {"path": relative, "sha256": digest, "line_count": line_count}
        )

    active_sha = next(
        row["sha256"] for row in source_rows if row["path"] == "active.py"
    )
    edges = []
    for row in source_rows:
        relative = row["path"]
        if relative in {"active.py", "unrelated.py"}:
            continue
        edges.append(
            {
                "id": "edge:" + relative,
                "source": path_to_id["active.py"],
                "target": path_to_id[relative],
                "kind": "imports",
                "confidence": "static",
                "evidence": [
                    {
                        "path": "active.py",
                        "sha256": active_sha,
                        "line": 1,
                        "end_line": 1,
                    }
                ],
            }
        )

    graph_id = hashlib.sha256(
        repr([(row["path"], row["sha256"]) for row in source_rows]).encode()
    ).hexdigest()
    graph = {
        "schema_version": 1,
        "repo_scope": str(root),
        "graph_id": graph_id,
        "status": "ready",
        "freshness": "current",
        "source_manifest": source_rows,
        "nodes": nodes,
        "edges": edges,
        "derived_packets": [],
        "application_analysis": [],
    }
    monkeypatch.setattr(
        library.source_graph, "inspect", lambda _scope, _selection=".": graph
    )
    monkeypatch.setattr(
        library.source_graph,
        "inspect_identity",
        lambda _scope, selection=".": {
            "schema_version": 1,
            "repo_scope": str(root),
            "selection": selection,
            "status": "ready",
            "freshness": "current",
            "graph_id": graph_id,
            "edge_count": len(edges),
            "derived_count": 0,
        },
    )
    return graph


def _set_modes(monkeypatch, tmp_path, root, *, global_mode="auto", repo_mode="auto"):
    state_dir = tmp_path / "isolated-user-state"
    state_dir.mkdir(exist_ok=True)
    (state_dir / "config.json").write_text(
        json.dumps({"repository-library-mode": global_mode}), encoding="utf-8"
    )
    (root / ".agents" / "shield_config.json").write_text(
        json.dumps({"repository_library_mode": repo_mode}), encoding="utf-8"
    )
    monkeypatch.setenv("ANISGUARD_STATE_DIR", str(state_dir))
    monkeypatch.setenv("ANISGUARD_USER_HOME", str(tmp_path / "isolated-user-home"))


def _request(active_path="active.py", current_request="Inspect the active source."):
    return {
        "text": "host-enriched text must not replace the raw request",
        "host_context": {
            "current_request": current_request,
            "active_path": active_path,
        },
    }


def test_off_and_manual_return_before_library_query_or_build(tmp_path, monkeypatch):
    root = _repo(tmp_path)
    _set_modes(monkeypatch, tmp_path, root, global_mode="off", repo_mode="auto")

    def forbidden(*_args, **_kwargs):
        raise AssertionError("mode gate must return before library work")

    monkeypatch.setattr(controls, "dispatch", forbidden)
    monkeypatch.setattr(library, "inspect", forbidden)
    monkeypatch.setattr(library, "preview_build", forbidden)
    monkeypatch.setattr(library, "apply_build", forbidden)
    monkeypatch.setattr(library, "query", forbidden)
    monkeypatch.setattr(library, "relation_scope", forbidden)

    off = prepare_source_scope(str(root), _request())
    assert off["status"] == "off"
    assert off["mode"] == "off"
    assert off["allowed_paths"] is None
    assert off["reason"]
    assert (
        prepare_relation_scope(str(root), [{"path": "active.py", "sha256": "0" * 64}])[
            "status"
        ]
        == "off"
    )

    _set_modes(monkeypatch, tmp_path, root, global_mode="auto", repo_mode="manual")
    manual = prepare_source_scope(str(root), _request())
    assert manual["status"] == "manual"
    assert manual["mode"] == "manual"
    assert manual["allowed_paths"] == {}
    assert "explicit" in manual["reason"].lower()
    assert (
        prepare_relation_scope(str(root), [{"path": "active.py", "sha256": "0" * 64}])[
            "status"
        ]
        == "manual"
    )


def test_auto_distinguishes_an_absent_anchor_from_an_invalid_explicit_path(
    tmp_path, monkeypatch
):
    root = _repo(tmp_path)
    _set_modes(monkeypatch, tmp_path, root)

    def forbidden(*_args, **_kwargs):
        raise AssertionError("missing or stale active path must not trigger auto-build")

    monkeypatch.setattr(controls, "dispatch", forbidden)
    missing = prepare_source_scope(str(root), _request(active_path=None))
    assert missing["status"] == "lexical_fallback"
    assert missing["allowed_paths"] is None
    assert missing["fallback_reason"] == "active_path_absent"

    (root / "active.py").write_text("value = 1\n", encoding="utf-8")
    stale = prepare_source_scope(str(root), _request(active_path="missing.py"))
    assert stale["status"] == "unavailable"
    assert stale["allowed_paths"] == {}


def test_auto_builds_and_returns_only_current_sqlite_scope_metadata(
    tmp_path, monkeypatch
):
    root = _repo(tmp_path)
    (root / "active.py").write_text("from dep import value\n", encoding="utf-8")
    (root / "dep.py").write_text("value = 42\n", encoding="utf-8")
    (root / "unrelated.py").write_text(
        "# value should not enter through lexical similarity\n", encoding="utf-8"
    )
    _install_graph(monkeypatch, root)
    _set_modes(monkeypatch, tmp_path, root)

    def dossier_hydration_forbidden(*_args, **_kwargs):
        raise AssertionError("scope packets must not hydrate dossier metadata")

    monkeypatch.setattr(library, "_packet_item", dossier_hydration_forbidden)
    scope = prepare_source_scope(str(root), _request(), max_bytes=8192, limit=10)

    assert scope["status"] == "ready"
    assert scope["mode"] == "auto"
    assert scope["active_path"] == "active.py"
    assert scope["allowed_paths"] == {
        "active.py": hashlib.sha256((root / "active.py").read_bytes()).hexdigest(),
        "dep.py": hashlib.sha256((root / "dep.py").read_bytes()).hexdigest(),
    }
    assert "unrelated.py" not in scope["allowed_paths"]
    assert scope["packet_id"]
    assert scope["normal_limit"] == 10
    assert scope["effective_limit"] == 10
    assert scope["total_eligible"] == 2
    assert scope["omitted_count"] == 0
    assert scope["next_offset"] is None
    assert scope["freshness"] == "current"
    assert scope["dependency_manifest"]["page_paths"] == ["active.py", "dep.py"]
    assert (
        scope["dependency_manifest"]["expansion_basis"]
        == "current_hash_bound_static_edges_and_matching_user_reported_history"
    )

    database = root / ".agents" / "library" / "repository.sqlite3"
    with sqlite3.connect(database) as connection:
        payload = connection.execute(
            "SELECT payload_json FROM packets WHERE packet_id=?",
            (scope["packet_id"],),
        ).fetchone()[0]
        persisted = json.loads(payload)
        emitted = connection.execute(
            "SELECT path,sha256 FROM packet_items WHERE packet_id=? ORDER BY ordinal",
            (scope["packet_id"],),
        ).fetchall()
    assert persisted["packet_format"] == "scope"
    assert set(persisted["items"][0]) == {"path", "sha256"}
    assert emitted == [
        ("active.py", scope["allowed_paths"]["active.py"]),
        ("dep.py", scope["allowed_paths"]["dep.py"]),
    ]

    raw_request = "  Inspect active source. " + ("older context " * 260)
    request = _request(current_request=raw_request)
    request_before = json.loads(json.dumps(request))
    original_dispatch = controls.dispatch
    observed_params = []

    def capture_dispatch(repo_scope, action, params=None):
        if action == "query":
            observed_params.append(dict(params or {}))
        return original_dispatch(repo_scope, action, params)

    monkeypatch.setattr(controls, "dispatch", capture_dispatch)
    long_scope = prepare_source_scope(str(root), request, max_bytes=8192, limit=10)
    assert request == request_before
    assert long_scope["status"] == "ready"
    assert long_scope["allowed_paths"] == scope["allowed_paths"]
    assert long_scope["query_truncated"] is True
    assert long_scope["query_chars_used"] == library.MAX_QUERY_CHARS
    assert long_scope["request_chars"] == len(raw_request)
    assert len(observed_params) == 1
    assert observed_params[0]["query"] == raw_request[: library.MAX_QUERY_CHARS]
    assert observed_params[0]["packet_format"] == "scope"
    with sqlite3.connect(database) as connection:
        long_payload = connection.execute(
            "SELECT payload_json FROM packets WHERE packet_id=?",
            (long_scope["packet_id"],),
        ).fetchone()[0]
    long_persisted = json.loads(long_payload)
    assert raw_request not in long_payload
    assert long_persisted["side_effects"]["query_text_persisted"] is False

    usage = library.record_usage(
        str(root),
        scope["packet_id"],
        ["dep.py"],
        {"class": "attested", "note": "explicitly used in the fixture"},
    )
    assert usage["used_paths"] == [
        {"path": "dep.py", "sha256": scope["allowed_paths"]["dep.py"]}
    ]


def test_relation_scope_acquires_zero_overlap_two_hop_chain_and_rejects_hash_drift(
    tmp_path, monkeypatch
):
    root = _repo(tmp_path)
    (root / "active.py").write_text("def shared():\n    return 1\n", encoding="utf-8")
    (root / "caller.py").write_text("from active import shared\n", encoding="utf-8")
    (root / "consumer.py").write_text("from active import shared\n", encoding="utf-8")
    (root / "unrelated.py").write_text("def unrelated(): return 0\n", encoding="utf-8")
    graph = _install_graph(monkeypatch, root)
    ids = {node["path"]: node["id"] for node in graph["nodes"]}
    caller_hash = hashlib.sha256((root / "caller.py").read_bytes()).hexdigest()
    active_hash = hashlib.sha256((root / "active.py").read_bytes()).hexdigest()
    graph["edges"] = [
        {
            "id": "edge:caller-active",
            "source": ids["caller.py"],
            "target": ids["active.py"],
            "kind": "calls",
            "confidence": "static",
            "evidence": [
                {
                    "path": "caller.py",
                    "sha256": hashlib.sha256(
                        (root / "caller.py").read_bytes()
                    ).hexdigest(),
                    "line": 1,
                    "end_line": 1,
                }
            ],
        },
        {
            "id": "edge:active-consumer",
            "source": ids["active.py"],
            "target": ids["consumer.py"],
            "kind": "calls",
            "confidence": "static",
            "evidence": [
                {"path": "active.py", "sha256": active_hash, "line": 1, "end_line": 2}
            ],
        },
    ]
    _set_modes(monkeypatch, tmp_path, root)
    preview = library.preview_build(str(root))
    library.apply_build(str(root), preview, preview["preview_id"])

    expanded = library.relation_scope(
        str(root), [{"path": "caller.py", "sha256": caller_hash}], max_depth=2
    )
    paths = {item["path"]: item["sha256"] for item in expanded["paths"]}
    assert expanded["status"] == "ready"
    assert set(paths) == {"active.py", "caller.py", "consumer.py"}
    assert "unrelated.py" not in paths
    assert all(
        edge["confidence"] == "static" and edge["runtime_use"] is False
        for edge in expanded["relations"]
    )

    (root / "consumer.py").write_text("from active import changed\n", encoding="utf-8")
    drifted = library.relation_scope(
        str(root), [{"path": "caller.py", "sha256": caller_hash}], max_depth=2
    )
    assert drifted["status"] == "unavailable"
    assert drifted["reason"] == "library_snapshot_not_current"


def test_relation_scope_preserves_distinct_call_edges_for_same_file_pair(
    tmp_path, monkeypatch
):
    root = _repo(tmp_path)
    (root / "active.py").write_text(
        "def caller():\n    return run() + run()\n", encoding="utf-8"
    )
    (root / "dep.py").write_text("def run():\n    return 1\n", encoding="utf-8")
    graph = _install_graph(monkeypatch, root)
    active_hash = hashlib.sha256((root / "active.py").read_bytes()).hexdigest()
    dep_hash = hashlib.sha256((root / "dep.py").read_bytes()).hexdigest()
    active_id, dep_id = "file:active.py", "file:dep.py"
    caller_id, run_id = "symbol:active.caller", "symbol:dep.run"
    graph["nodes"].extend(
        [
            {
                "id": caller_id,
                "kind": "symbol",
                "path": "active.py",
                "sha256": active_hash,
                "line": 1,
                "end_line": 2,
                "label": "caller",
                "symbol_kind": "function",
                "parent": active_id,
                "file_id": active_id,
            },
            {
                "id": run_id,
                "kind": "symbol",
                "path": "dep.py",
                "sha256": dep_hash,
                "line": 1,
                "end_line": 2,
                "label": "run",
                "symbol_kind": "function",
                "parent": dep_id,
                "file_id": dep_id,
            },
        ]
    )
    graph["edges"] = [
        {
            "id": "edge:call-one",
            "source": caller_id,
            "target": run_id,
            "kind": "calls",
            "confidence": "static",
            "evidence": [
                {"path": "active.py", "sha256": active_hash, "line": 2, "end_line": 2}
            ],
        },
        {
            "id": "edge:call-two",
            "source": caller_id,
            "target": run_id,
            "kind": "calls",
            "confidence": "static",
            "evidence": [
                {"path": "active.py", "sha256": active_hash, "line": 2, "end_line": 2}
            ],
        },
    ]
    _set_modes(monkeypatch, tmp_path, root)
    preview = library.preview_build(str(root))
    library.apply_build(str(root), preview, preview["preview_id"])

    result = library.relation_scope(
        str(root), [{"path": "active.py", "sha256": active_hash}]
    )

    assert {relation["edge_id"] for relation in result["relations"]} == {
        "edge:call-one",
        "edge:call-two",
    }
    assert all(
        any(
            evidence.get("locator_type") == "target_declaration"
            and evidence.get("node_id") == run_id
            for evidence in relation["evidence"]
        )
        for relation in result["relations"]
    )


def test_relation_scope_caps_fanout_and_labels_partial_coverage(tmp_path, monkeypatch):
    root = _repo(tmp_path)
    (root / "active.py").write_text("def active(): return 1\n", encoding="utf-8")
    for index in range(22):
        (root / f"dep{index:02}.py").write_text(
            f"def dep{index}(): return {index}\n", encoding="utf-8"
        )
    _install_graph(monkeypatch, root)
    _set_modes(monkeypatch, tmp_path, root)
    preview = library.preview_build(str(root))
    library.apply_build(str(root), preview, preview["preview_id"])

    result = library.relation_scope(
        str(root),
        [
            {
                "path": "active.py",
                "sha256": hashlib.sha256((root / "active.py").read_bytes()).hexdigest(),
            }
        ],
        max_paths=12,
        max_depth=1,
    )
    assert len(result["paths"]) <= 12
    assert result["freshness"] == "current"
    assert result["coverage"]["state"] == "partial"
    assert result["coverage"]["completeness"] == "partial"
    assert result["coverage"]["fanout_truncated_path_visits"] == 1
    assert result["coverage"]["omitted_edge_visits_lower_bound"] >= 1
    assert result["coverage"]["omitted_paths"] > 0


def test_prepare_relation_scope_builds_hash_bound_plan_but_preserves_lexical_fallback(
    tmp_path, monkeypatch
):
    root = _repo(tmp_path)
    _set_modes(monkeypatch, tmp_path, root)
    seed_hash = hashlib.sha256(b"seed").hexdigest()
    relation_scope = {
        "status": "ready",
        "repo_scope": str(root),
        "reason": None,
        "seeds": [{"path": "seed.py", "sha256": seed_hash}],
        "paths": [
            {
                "path": "seed.py",
                "sha256": seed_hash,
                "locators": [],
                "locator_status": "missing",
            },
            {
                "path": "callee.py",
                "sha256": hashlib.sha256(b"callee").hexdigest(),
                "locators": [
                    {
                        "path": "callee.py",
                        "sha256": hashlib.sha256(b"callee").hexdigest(),
                        "line": 7,
                        "end_line": 9,
                        "kind": "function",
                        "name": "run",
                    }
                ],
                "locator_status": "available",
            },
        ],
        "relations": [
            {
                "edge_id": "edge:seed-callee",
                "source_path": "seed.py",
                "source_sha256": seed_hash,
                "target_path": "callee.py",
                "target_sha256": hashlib.sha256(b"callee").hexdigest(),
                "kind": "calls",
                "confidence": "static",
                "runtime_use": False,
                "evidence": [
                    {"path": "seed.py", "sha256": seed_hash, "line": 3, "end_line": 4},
                    {
                        "path": "callee.py",
                        "sha256": hashlib.sha256(b"callee").hexdigest(),
                        "line": 7,
                        "end_line": 9,
                        "locator_type": "target_declaration",
                        "name": "run",
                        "node_id": "symbol:callee.run",
                    },
                ],
            }
        ],
        "coverage": {"state": "current", "examined_edges": 1, "omitted_paths": 0},
    }
    calls = []

    def relation_scope_once(*args, **kwargs):
        calls.append((args, kwargs))
        return relation_scope

    monkeypatch.setattr(library, "relation_scope", relation_scope_once)
    prepared = prepare_relation_scope(
        str(root), [{"path": "seed.py", "sha256": seed_hash}]
    )
    assert prepared["status"] == "ready"
    assert prepared["lexical_fallback_eligible"] is True
    assert prepared["source_plan"]["strategy"] == "bm25"
    assert set(prepared["source_plan"]["relations"][0]) == {
        "source_path",
        "source_sha256",
        "target_path",
        "target_sha256",
        "kind",
    }
    assert any(
        anchor["role"] == "caller"
        and anchor["line_start"] == 3
        and anchor["required"] is True
        for anchor in prepared["source_plan"]["anchors"]
    )
    assert any(
        anchor["role"] == "callee"
        and anchor["line_start"] == 7
        and anchor["required"] is True
        for anchor in prepared["source_plan"]["anchors"]
    )
    assert prepared["missing_locators"] == []
    assert (
        _validated_source_plan(prepared["source_plan"], None) == prepared["source_plan"]
    )
    assert len(calls) == 1

    # Missing source locations remain explicit; never invent line 1 as a definition.
    calls.clear()
    relation_scope["paths"][0]["locators"] = []
    relation_scope["paths"][0]["locator_status"] = "missing"
    relation_scope["paths"][1]["locators"] = []
    relation_scope["paths"][1]["locator_status"] = "missing"
    relation_scope["relations"][0]["evidence"] = []
    missing = prepare_relation_scope(
        str(root), [{"path": "seed.py", "sha256": seed_hash}]
    )
    assert missing["status"] == "ready"
    assert missing["source_plan"]["anchors"] == []
    assert {item["path"] for item in missing["missing_locators"]} == {
        "seed.py",
        "callee.py",
    }
    assert missing["relation_scope"]["coverage"]["state"] == "partial"
    assert missing["relation_scope"]["coverage"]["completeness"] == "partial"
    assert len(calls) == 1


def test_reciprocal_legacy_calls_do_not_count_callers_as_callee_declarations(
    tmp_path, monkeypatch
):
    root = _repo(tmp_path)
    _set_modes(monkeypatch, tmp_path, root)
    a_hash = hashlib.sha256(b"a source").hexdigest()
    b_hash = hashlib.sha256(b"b source").hexdigest()
    legacy_scope = {
        "status": "ready",
        "repo_scope": str(root),
        "reason": None,
        "seeds": [{"path": "a.py", "sha256": a_hash}],
        "paths": [
            {
                "path": "a.py",
                "sha256": a_hash,
                "locators": [],
                "locator_status": "missing",
            },
            {
                "path": "b.py",
                "sha256": b_hash,
                "locators": [],
                "locator_status": "missing",
            },
        ],
        "relations": [
            {
                "edge_id": "edge:a-b",
                "source_path": "a.py",
                "source_sha256": a_hash,
                "target_path": "b.py",
                "target_sha256": b_hash,
                "kind": "calls",
                "confidence": "static",
                "runtime_use": False,
                "evidence": [
                    {
                        "path": "a.py",
                        "sha256": a_hash,
                        "line": 11,
                        "end_line": 11,
                        "locator_type": "source_declaration",
                        "name": "call_a",
                    }
                ],
            },
            {
                "edge_id": "edge:b-a",
                "source_path": "b.py",
                "source_sha256": b_hash,
                "target_path": "a.py",
                "target_sha256": a_hash,
                "kind": "calls",
                "confidence": "static",
                "runtime_use": False,
                "evidence": [
                    {
                        "path": "b.py",
                        "sha256": b_hash,
                        "line": 22,
                        "end_line": 22,
                        "locator_type": "source_declaration",
                        "name": "call_b",
                    }
                ],
            },
        ],
        "coverage": {
            "state": "current",
            "completeness": "complete",
            "examined_edge_visits": 2,
            "omitted_paths": 0,
            "omitted_relations": 0,
        },
    }
    monkeypatch.setattr(library, "relation_scope", lambda *_a, **_k: legacy_scope)

    prepared = prepare_relation_scope(str(root), [{"path": "a.py", "sha256": a_hash}])

    assert {anchor["path"] for anchor in prepared["source_plan"]["anchors"]} == {
        "a.py",
        "b.py",
    }
    assert all(
        anchor["role"] == "caller" for anchor in prepared["source_plan"]["anchors"]
    )
    coverage = prepared["relation_scope"]["target_declaration_coverage"]
    assert [(item["edge_id"], item["status"]) for item in coverage] == [
        ("edge:a-b", "missing"),
        ("edge:b-a", "missing"),
    ]
    assert {
        (item["path"], item["edge_id"], item["role"])
        for item in prepared["missing_locators"]
    } == {("b.py", "edge:a-b", "callee"), ("a.py", "edge:b-a", "callee")}
    assert prepared["relation_scope"]["coverage"]["state"] == "partial"
    assert prepared["relation_scope"]["coverage"]["completeness"] == "partial"
    assert prepared["relation_scope"]["coverage"]["missing_target_declarations"] == 2


@pytest.mark.parametrize(
    "path", ["../outside.py", "/tmp/private.py", ".agents/secret.py"]
)
def test_relation_scope_rejects_foreign_or_private_seed_paths(
    tmp_path, monkeypatch, path
):
    root = _repo(tmp_path)
    _set_modes(monkeypatch, tmp_path, root)
    monkeypatch.setattr(
        library,
        "relation_scope",
        lambda *_a, **_k: pytest.fail("must reject before lookup"),
    )
    result = prepare_relation_scope(str(root), [{"path": path, "sha256": "0" * 64}])
    assert result["status"] == "unavailable"
    assert result["source_plan"] is None
    assert result["lexical_fallback_eligible"] is True


@pytest.mark.parametrize(
    "corruption", ["foreign_repo", "private_endpoint", "malformed_relation"]
)
def test_relation_scope_refuses_foreign_private_or_malformed_library_results(
    tmp_path, monkeypatch, corruption
):
    root = _repo(tmp_path)
    _set_modes(monkeypatch, tmp_path, root)
    seed_hash = hashlib.sha256(b"seed").hexdigest()
    target_path = (
        ".agents/secret.py" if corruption == "private_endpoint" else "target.py"
    )
    target_hash = hashlib.sha256(b"target").hexdigest()
    packet = {
        "status": "ready",
        "repo_scope": "/foreign/repository"
        if corruption == "foreign_repo"
        else str(root),
        "paths": [
            {
                "path": "seed.py",
                "sha256": seed_hash,
                "locators": [],
                "locator_status": "missing",
            },
            {
                "path": target_path,
                "sha256": target_hash,
                "locators": [],
                "locator_status": "missing",
            },
        ],
        "relations": [
            {
                "source_path": "seed.py",
                "source_sha256": seed_hash,
                "target_path": target_path,
                **(
                    {}
                    if corruption == "malformed_relation"
                    else {"target_sha256": target_hash}
                ),
                "kind": "calls",
                "confidence": "static",
                "runtime_use": False,
                "evidence": [],
            }
        ],
        "coverage": {
            "state": "current",
            "examined_edge_visits": 1,
            "omitted_paths": 0,
            "omitted_relations": 0,
        },
    }
    monkeypatch.setattr(library, "relation_scope", lambda *_a, **_k: packet)
    result = prepare_relation_scope(
        str(root), [{"path": "seed.py", "sha256": seed_hash}]
    )
    assert result["status"] == "unavailable"
    assert result["source_plan"] is None
    assert result["lexical_fallback_eligible"] is True


def test_scope_query_keeps_byte_paging_and_requires_active_path(tmp_path, monkeypatch):
    root = _repo(tmp_path)
    (root / "active.py").write_text("import dep00\n", encoding="utf-8")
    for index in range(18):
        name = f"dep{index:02}_" + ("x" * 150) + ".py"
        (root / name).write_text(f"value = {index}\n", encoding="utf-8")
    _install_graph(monkeypatch, root)
    preview = library.preview_build(str(root))
    library.apply_build(str(root), preview, preview["preview_id"])

    with pytest.raises(library.LibraryError, match="exact active path"):
        library.query(str(root), "current request", packet_format="scope")

    packet = library.query(
        str(root),
        "current request",
        active_path="active.py",
        limit=1,
        max_bytes=2048,
        packet_format="scope",
    )
    payload = json.dumps(packet, ensure_ascii=False, separators=(",", ":")).encode()
    assert len(payload) <= 2048
    assert packet["packet_format"] == "scope"
    assert packet["items"][0]["path"] == "active.py"
    assert all(set(item) == {"path", "sha256"} for item in packet["items"])
    assert packet["total_eligible"] == 19
    assert packet["omitted_count"] == 19 - len(packet["items"])
    assert packet["next_offset"] == len(packet["items"])


def test_manual_mode_keeps_explicit_library_query_available(tmp_path, monkeypatch):
    root = _repo(tmp_path)
    (root / "active.py").write_text("from dep import value\n", encoding="utf-8")
    (root / "dep.py").write_text("value = 7\n", encoding="utf-8")
    _install_graph(monkeypatch, root)
    preview = library.preview_build(str(root))
    library.apply_build(str(root), preview, preview["preview_id"])
    _set_modes(monkeypatch, tmp_path, root, global_mode="auto", repo_mode="manual")

    with pytest.raises(
        controls.LibraryControlsError, match="require effective Auto mode"
    ):
        controls.dispatch(
            str(root),
            "query",
            {
                "query": "manual explicit query",
                "active_path": "active.py",
                "packet_format": "scope",
            },
        )

    explicit = controls.dispatch(
        str(root),
        "query",
        {"query": "manual explicit query", "active_path": "active.py"},
    )
    assert explicit["status"] == "ready"
    assert "packet_format" not in explicit
    assert {item["path"] for item in explicit["items"]} == {"active.py", "dep.py"}


@pytest.mark.parametrize("global_cap", [False, True])
def test_required_anchor_caps_report_omitted_windows(tmp_path, monkeypatch, global_cap):
    root = _repo(tmp_path)
    _set_modes(monkeypatch, tmp_path, root)
    identities = {}
    edges = []

    def edge(left, right, source_line, target_line):
        for path in (left, right):
            identities.setdefault(path, hashlib.sha256(path.encode()).hexdigest())
        edges.append(
            {
                "edge_id": "edge-" + str(len(edges)),
                "source_path": left,
                "target_path": right,
                "source_sha256": identities[left],
                "target_sha256": identities[right],
                "kind": "calls",
                "confidence": "static",
                "runtime_use": False,
                "evidence": [
                    {
                        "path": left,
                        "sha256": identities[left],
                        "line": source_line,
                        "end_line": source_line,
                        "locator_type": "callsite",
                    },
                    {
                        "path": right,
                        "sha256": identities[right],
                        "line": target_line,
                        "end_line": target_line,
                        "locator_type": "target_declaration",
                    },
                ],
            }
        )

    if global_cap:
        for branch in range(3):
            caller = f"caller{branch}.py"
            edge("entry.py", caller, 1 + branch * 10, 1)
            for child in range(2):
                for call in range(2):
                    edge(
                        caller,
                        f"consumer{branch}_{child}.py",
                        101 + (child * 2 + call) * 10,
                        1 + call * 10,
                    )
    else:
        for call in range(10):
            edge("entry.py", "target.py", 1 + call * 100, 1 + call * 100)
    report = {
        "status": "ready",
        "repo_scope": str(root),
        "reason": None,
        "paths": [
            {"path": path, "sha256": sha, "locators": [], "locator_status": "missing"}
            for path, sha in identities.items()
        ],
        "relations": edges,
        "coverage": {"state": "current", "completeness": "complete"},
    }
    monkeypatch.setattr(library, "relation_scope", lambda *_a, **_k: report)
    result = prepare_relation_scope(
        str(root), [{"path": "entry.py", "sha256": identities["entry.py"]}]
    )
    assert result["status"] == "ready"
    coverage = result["source_plan_coverage"]
    assert coverage["state"] == "partial"
    assert coverage["omitted_window_count"] > 0
    assert len(result["source_plan"]["anchors"]) <= 24
    assert result["relation_scope"]["coverage"]["completeness"] == "partial"
    assert all(
        row["status"] == "available"
        for row in result["relation_scope"]["target_declaration_coverage"]
    )
    reason = "plan_anchor_limit" if global_cap else "per_path_anchor_limit"
    assert any(row["reason"] == reason for row in coverage["omitted_windows"])
    assert not result["missing_locators"]
