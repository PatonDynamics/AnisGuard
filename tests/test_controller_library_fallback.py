"""Automatic lexical fallback is absence recovery, never invalid-scope recovery."""

import hashlib
import json
import os
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from anisguard.controller.context_controller_library import (  # noqa: E402
    prepare_relation_scope,
    prepare_source_scope,
)
from anisguard.core import repository_library as library  # noqa: E402
from anisguard.core import repository_library_controls as controls  # noqa: E402
from anisguard.core import source_graph  # noqa: E402


@pytest.fixture
def auto_repo(tmp_path, monkeypatch):
    root = tmp_path / "repo"
    (root / ".git").mkdir(parents=True)
    (root / ".agents").mkdir()
    (root / "active.py").write_text("fallback_source_marker = 1\n")
    state = tmp_path / "app-state"
    state.mkdir()
    (state / "config.json").write_text(json.dumps({"repository-library-mode": "auto"}))
    (root / ".agents/shield_config.json").write_text(
        json.dumps({"repository_library_mode": "auto"})
    )
    monkeypatch.setenv("ANISGUARD_STATE_DIR", str(state))
    monkeypatch.setenv("ANISGUARD_USER_HOME", str(tmp_path / "user-home"))
    monkeypatch.setattr(source_graph, "CACHE_DIR", tmp_path / "graph-cache")
    return root


def _request(active_path="active.py"):
    return {
        "text": "Inspect fallback_source_marker in the repository source.",
        "host_context": {
            "current_request": "Inspect fallback_source_marker in repository source.",
            "active_path": active_path,
        },
    }


def _forbidden(*_args, **_kwargs):
    raise AssertionError("Absent anchors/graphs must not query or build SQLite")


@pytest.mark.parametrize(
    "host_request",
    [
        {"text": "Inspect the repository source."},
        {"text": "Inspect the repository source.", "host_context": None},
        {"host_context": {"current_request": "Inspect the repository source."}},
        _request(None),
    ],
)
def test_absent_anchor_uses_foreground_request_without_library_work(
    auto_repo, monkeypatch, host_request
):
    monkeypatch.setattr(controls, "dispatch", _forbidden)
    monkeypatch.setattr(library, "inspect", _forbidden)
    result = prepare_source_scope(str(auto_repo), host_request)
    assert result["status"] == "lexical_fallback"
    assert result["allowed_paths"] is None
    assert result["fallback_reason"] == "active_path_absent"
    assert result["retrieval_basis"] == "native_exact_repo_lexical"
    assert result["repo_scope"] == str(auto_repo)
    assert result["request_chars"] > 0


@pytest.mark.parametrize(
    "active_path",
    ["", 42, False, "missing.py", "../other.py", "/tmp/other.py", "./active.py"],
)
def test_invalid_explicit_path_is_never_an_absent_anchor(
    auto_repo, monkeypatch, active_path
):
    monkeypatch.setattr(controls, "dispatch", _forbidden)
    result = prepare_source_scope(str(auto_repo), _request(active_path))
    assert result["status"] == "unavailable"
    assert result["allowed_paths"] == {}
    assert result["fallback_reason"] is None


@pytest.mark.parametrize(
    "host_request",
    [
        {"text": "Read source", "host_context": "malformed"},
        {"text": "Read source", "host_context": {}},
        {"text": "Read source", "host_context": {"current_request": ""}},
        {"text": "Read source", "host_context": {"current_request": "x" * 12001}},
    ],
)
def test_invalid_raw_host_request_fails_closed_before_fallback(auto_repo, host_request):
    result = prepare_source_scope(str(auto_repo), host_request)
    assert result["status"] == "unavailable"
    assert result["allowed_paths"] == {}


def test_invalid_controls_fail_closed_even_without_an_anchor(auto_repo):
    (auto_repo / ".agents/shield_config.json").write_text(
        json.dumps({"repository_library_mode": "invented"})
    )
    result = prepare_source_scope(str(auto_repo), _request(None))
    assert result["status"] == "unavailable"
    assert result["allowed_paths"] == {}


def test_unbuilt_library_and_absent_graph_use_native_fallback(auto_repo, monkeypatch):
    assert library.inspect(str(auto_repo))["database_state"] == "absent"
    monkeypatch.setattr(controls, "dispatch", _forbidden)
    result = prepare_source_scope(str(auto_repo), _request())
    assert result["status"] == "lexical_fallback"
    assert result["fallback_reason"] == "source_graph_absent"
    assert result["allowed_paths"] is None
    assert not (auto_repo / ".agents/library/repository.sqlite3").exists()
    relation = prepare_relation_scope(
        str(auto_repo),
        [
            {
                "path": "active.py",
                "sha256": hashlib.sha256(
                    (auto_repo / "active.py").read_bytes()
                ).hexdigest(),
            }
        ],
    )
    assert relation["status"] == "unavailable"
    assert relation["lexical_fallback_eligible"] is True
    assert relation["source_plan"] is None
    assert not (auto_repo / ".agents/library/repository.sqlite3").exists()


def test_current_library_with_no_graph_can_fall_back(auto_repo, monkeypatch):
    preview = library.preview_build(str(auto_repo))
    library.apply_build(str(auto_repo), preview, preview["preview_id"])
    report = library.inspect(str(auto_repo))
    assert report["status"] == "partial"
    assert report["source_inventory_changed"] is False
    assert report["graph"]["state"] == "not_analyzed"
    monkeypatch.setattr(controls, "dispatch", _forbidden)
    result = prepare_source_scope(str(auto_repo), _request())
    assert result["status"] == "lexical_fallback"
    assert result["fallback_reason"] == "source_graph_absent"


@pytest.mark.parametrize("cache_kind", ["invalid_json", "foreign", "symlink"])
def test_existing_invalid_cache_is_not_graph_absence(
    auto_repo, monkeypatch, tmp_path, cache_kind
):
    source_graph.CACHE_DIR.mkdir(mode=0o700)
    cache = source_graph.CACHE_DIR / source_graph._cache_name(auto_repo, ".")
    if cache_kind == "symlink":
        target = tmp_path / "foreign-cache"
        target.write_text("{}")
        cache.symlink_to(target)
    else:
        cache.write_text(
            "not json"
            if cache_kind == "invalid_json"
            else json.dumps(
                {
                    "version": 1,
                    "repo_scope": str(tmp_path / "foreign"),
                    "selection": ".",
                    "graph": {},
                }
            )
        )
        os.chmod(cache, 0o600)
    assert source_graph.inspect_identity(str(auto_repo))["status"] == "not_analyzed"
    result = prepare_source_scope(str(auto_repo), _request())
    assert result["status"] == "unavailable"
    assert result["allowed_paths"] == {}
    assert result["fallback_reason"] is None


def test_stale_library_without_graph_does_not_gain_fallback_permission(auto_repo):
    preview = library.preview_build(str(auto_repo))
    library.apply_build(str(auto_repo), preview, preview["preview_id"])
    (auto_repo / "active.py").write_text("fallback_source_marker = 'changed'\n")
    assert library.inspect(str(auto_repo))["status"] == "stale"
    result = prepare_source_scope(str(auto_repo), _request())
    assert result["status"] == "unavailable"
    assert result["allowed_paths"] == {}
    assert result["fallback_reason"] is None


def test_foreign_or_invalid_scope_packet_never_triggers_lexical_fallback(
    auto_repo, monkeypatch
):
    source_graph.CACHE_DIR.mkdir(mode=0o700)
    cache = source_graph.CACHE_DIR / source_graph._cache_name(auto_repo, ".")
    cache.write_text("{}")
    os.chmod(cache, 0o600)
    monkeypatch.setattr(
        controls,
        "dispatch",
        lambda *_args, **_kwargs: {
            "repo_scope": "/foreign/repository",
            "status": "partial",
            "items": [],
        },
    )
    result = prepare_source_scope(str(auto_repo), _request())
    assert result["status"] == "unavailable"
    assert result["allowed_paths"] == {}
    assert result["fallback_reason"] is None
