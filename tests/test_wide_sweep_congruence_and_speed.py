"""Regression tests for wide-sweep congruence, P0 bug fixes, and cold-archive speed."""

from __future__ import annotations

import json
import struct
from pathlib import Path
from typing import Any

import pytest

import cold_archive
import unified_learning
from anisguard.core import adaptive_lod, live_pulse, static_embeddings_py, turn_router
from scripts import hook_capture, package_release, prepare_context_runtime

ROOT = Path(__file__).resolve().parent.parent


def test_global_pdgd_disable_allows_local_learning_and_memory_factors(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo = tmp_path / "repo"
    (repo / ".agents" / "working").mkdir(parents=True)
    (repo / "src").mkdir()
    (repo / "src" / "a.py").write_text("x = 1\n", encoding="utf-8")
    (repo / "src" / "b.py").write_text("y = 2\n", encoding="utf-8")
    monkeypatch.setenv("ANISGUARD_GLOBAL_PDGD_DISABLE", "1")
    monkeypatch.delenv("ANISGUARD_OBSERVER_MODE", raising=False)
    monkeypatch.delenv("ANISGUARD_CONNECTED_SCOPE_READ_ONLY", raising=False)

    fb = unified_learning.record_feedback(
        repo, paths=["src/a.py"], outcome="helpful", reason="local-only test"
    )
    assert fb["status"] == "recorded"

    mf = unified_learning.save_memory_factors(repo, {"cold_archive_min_sim": 0.22})
    assert mf["status"] == "updated"
    assert mf["memory_factors"]["cold_archive_min_sim"] == pytest.approx(0.22)

    pdgd = unified_learning.record_pdgd_outcome(
        repo,
        winner_features=[[0.8, 0.7, 0.6, 0.2, 0.1, 1.0, 0.3, 0.0]],
        loser_features=[[0.2, 0.1, 0.1, 0.0, 0.0, 0.5, 0.0, 0.0]],
        winner_paths=["src/a.py"],
        loser_paths=["src/b.py"],
        query_sha256="a" * 64,
    )
    assert pdgd["status"] == "recorded"
    # Second call with same query_sha256 must deduplicate inside lock
    dup = unified_learning.record_pdgd_outcome(
        repo,
        winner_features=[[0.8, 0.7, 0.6, 0.2, 0.1, 1.0, 0.3, 0.0]],
        loser_features=[[0.2, 0.1, 0.1, 0.0, 0.0, 0.5, 0.0, 0.0]],
        winner_paths=["src/a.py"],
        loser_paths=["src/b.py"],
        query_sha256="a" * 64,
    )
    assert dup["status"] == "duplicate_query_skipped"


def test_adaptive_lod_reads_cpp_items_key_for_rank_scores(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    working = repo / ".agents" / "working"
    working.mkdir(parents=True)
    (working / "last-rank-features-v1.json").write_text(
        json.dumps(
            {
                "query_sha256": "b" * 64,
                "items": [
                    {"path": "src/alpha.py", "score": 12.5, "features": [0.1] * 8},
                    {"path": "src/beta.py", "score": 6.25, "features": [0.1] * 8},
                ],
            }
        ),
        encoding="utf-8",
    )
    scores = adaptive_lod._load_matching_rank_scores(
        repo, ["src/alpha.py", "src/beta.py"]
    )
    assert scores == [1.0, 0.5]


def test_live_pulse_reads_real_hook_health_and_route_timestamps(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    working = repo / ".agents" / "working"
    working.mkdir(parents=True)
    ts = "2099-01-01T00:00:00Z"
    (working / "hook-health-v1.json").write_text(
        json.dumps(
            {"total_events": 3, "schema_mismatch_count": 0, "last_event_at": ts}
        ),
        encoding="utf-8",
    )
    (working / "last-turn-route-v1.json").write_text(
        json.dumps(
            {
                "timestamp": ts,
                "cognitive_gear": {"gear": "code_edit"},
                "degraded_signals": [],
            }
        ),
        encoding="utf-8",
    )
    info = live_pulse.collect_statusline(repo)
    assert info["health"] == "OK"
    explained = live_pulse.explain_last_turn(repo)
    assert explained["route"]["updated_at"] == ts


def test_turn_router_redacts_secrets_in_prompt_preview(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    (repo / ".agents" / "working").mkdir(parents=True)
    fake_secret = "ghp_" + "A1b2C3d4E5f6G7h8I9j0K1l2M3n4O5p6Q7r8"
    turn_router.route_turn(
        repo,
        f"debug token {fake_secret} in auth flow",
        session_id="redaction-test",
        read_only=False,
    )
    saved = json.loads(
        (repo / ".agents" / "working" / "last-turn-route-v1.json").read_text(
            encoding="utf-8"
        )
    )
    assert fake_secret not in saved["prompt_preview"]


def test_hook_capture_excludes_dirty_git_files_from_behavioral_learning(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo = tmp_path / "repo"
    (repo / ".agents" / "working").mkdir(parents=True)
    recorded: list[list[str]] = []

    monkeypatch.setattr(
        hook_capture,
        "_git_quick_summary",
        lambda _r: {"head": "abc1234", "modified_files": ["dirty_unrelated.py"]},
    )
    monkeypatch.setattr(
        hook_capture,
        "_collect_recent_observations",
        lambda _r: ([], [], []),
    )
    monkeypatch.setattr(
        hook_capture,
        "_record_behavioral_learning",
        lambda _r, paths, **_kw: recorded.append(list(paths)),
    )
    hook_capture.handle_precompact_or_stop(
        repo, {"session_id": "s1"}, event_name="PreCompact", host="codex"
    )
    assert recorded == []
    snap = json.loads(
        (repo / ".agents" / "working" / "precompact-snapshot-v1.json").read_text(
            encoding="utf-8"
        )
    )
    assert "dirty_unrelated.py" in snap["changed_files"]


def test_static_embeddings_py_rejects_out_of_bounds_sections(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    bad = tmp_path / "bad_offsets.agm2v"
    total_size = 256
    hdr = struct.pack(
        static_embeddings_py.HEADER_FMT,
        static_embeddings_py.AGM2V_MAGIC,
        1,
        0,
        total_size,
        10,
        5,
        32,
        0,
        1,
        0,
        128,
        128,  # overlapping offsets!
        128,
        128,
        64,
        b"\x00" * 32,
        b"\x00" * 8,
    )
    bad.write_bytes(hdr + b"\x00" * (total_size - len(hdr)))
    monkeypatch.setenv("ANISGUARD_SEMANTIC_MODEL_PATH", str(bad))
    monkeypatch.delenv("ANISGUARD_SEMANTIC_EMBED", raising=False)
    monkeypatch.setattr(static_embeddings_py, "_CACHED_PATH", None)
    monkeypatch.setattr(static_embeddings_py, "_CACHED_TABLE", None)
    assert static_embeddings_py.load_static_embedding_table() is None


def test_cold_archive_already_compact_skips_decompress(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo = tmp_path / "repo"
    mem = repo / ".agents" / "memory"
    mem.mkdir(parents=True)
    (mem / "archival_memory.md").write_text(
        "# Archival\n\n## Episode 1\n- Status: active\n- Observed-at: 2026-12-01\n\nBody.\n",
        encoding="utf-8",
    )
    called: list[str] = []
    monkeypatch.setattr(
        cold_archive,
        "_inspect_existing_cold_store",
        lambda _m: called.append("inspected") or ("absent", [], {}),
    )
    res: dict[str, Any] = cold_archive.pack_archival_to_cold_store(
        repo, keep_recent_hot=5
    )
    assert res["status"] == "already_compact"
    assert called == []


def test_sealed_runtime_closure_and_release_import_closures() -> None:
    closure = prepare_context_runtime.code_closure(ROOT)
    for rel in prepare_context_runtime.DYNAMIC_RUNTIME_SCRIPTS:
        assert rel in closure, f"Missing dynamic runtime script in closure: {rel}"
    assert package_release.verify_python_import_closure("linux") == []
    assert package_release.verify_python_import_closure("windows") == []
