"""Regression & unit tests for AnisGuard v3.0 retrieval, compaction, and PDGD OLTR."""

from __future__ import annotations

import json
import sqlite3
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import unified_learning as ul  # noqa: E402
from anisguard.core import repository_library as rl  # noqa: E402


@pytest.fixture(autouse=True)
def _isolate_v3_global_pdgd_prior(
    tmp_path_factory: pytest.TempPathFactory,
    monkeypatch: pytest.MonkeyPatch,
) -> Path:
    """Keep standalone runs of this module isolated from user HOME global PDGD prior."""
    isolated = tmp_path_factory.mktemp("v3-global-pdgd") / "global_pdgd_prior.json"
    monkeypatch.setenv("ANISGUARD_GLOBAL_PDGD_PATH", str(isolated))
    return isolated


def test_pdgd_online_update_adapts_weights_and_reverses_cleanly(tmp_path: Path):
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "good.py").write_text(
        "def handle_route(): pass\n", encoding="utf-8"
    )
    (tmp_path / "src" / "noise.md").write_text("old audit notes\n", encoding="utf-8")

    before_state = ul.load_state(tmp_path)
    assert before_state["pdgd_weights"] == list(ul.DEFAULT_PDGD_WEIGHTS)
    assert before_state["pdgd_updates"] == 0

    # Winner has strong AST PPR (idx 3) and path_symbol (idx 1); loser has only raw BM25 (idx 0)
    win = [0.60, 0.95, 0.80, 0.92, 0.10, 1.00, 0.55, 0.20]
    lose = [0.95, 0.10, 0.30, 0.05, 0.10, 0.28, 0.15, 0.00]
    res = ul.record_pdgd_outcome(
        tmp_path,
        winner_features=[win],
        loser_features=[lose],
        winner_paths=["src/good.py"],
        loser_paths=["src/noise.md"],
        reason="verified turn outcome",
    )
    assert res["status"] == "recorded"
    assert res["pdgd_updates"] == 1
    # Path/symbol & PPR weights should move up relative to default; pure BM25 down
    assert res["pdgd_after"][1] > res["pdgd_before"][1]
    assert res["pdgd_after"][3] > res["pdgd_before"][3]
    assert res["pdgd_after"][0] < res["pdgd_before"][0]

    st = ul.status(tmp_path)
    assert st["pdgd_updates"] == 1
    assert "ast_ppr_norm" in st["pdgd_weights"]
    assert st["active_path_boosts"] == 1

    # Exact rollback restores prior PDGD weights and path boosts
    rev = ul.reverse_feedback(tmp_path, res["event_id"])
    assert rev["status"] == "reversed"
    assert rev["pdgd_weights"] == list(ul.DEFAULT_PDGD_WEIGHTS)
    assert rev["pdgd_updates"] == 0
    assert rev["active_path_boosts"] == 0


def test_repository_library_compacts_graph_snapshots_and_exports_ppr_tsv(
    tmp_path: Path,
):
    lib_dir = tmp_path / ".agents" / "library"
    lib_dir.mkdir(parents=True)
    lib_dir.chmod(0o700)
    db_path = lib_dir / rl.DATABASE_NAME
    conn = sqlite3.connect(str(db_path))
    conn.row_factory = sqlite3.Row
    rl._initialize_database(conn, tmp_path)

    # Seed 4 historical graph snapshots with relations
    gids = [f"{i:064x}" for i in range(1, 5)]
    for idx, gid in enumerate(gids, start=1):
        conn.execute(
            "INSERT INTO graph_snapshots(graph_id, state, freshness, edge_count, derived_count, application_count, unknown_json, created_at) "
            "VALUES(?, 'current', 'current', 2, 0, 0, '{}', ?)",
            (gid, f"2026-11-0{idx}T00:00:00Z"),
        )
        conn.execute(
            "INSERT INTO relations(graph_id, edge_id, source_path, target_path, source_sha256, target_sha256, kind, confidence, evidence_json) "
            "VALUES(?, ?, 'src/a.py', 'src/b.py', 'aa', 'bb', 'imports', 'static', '{}')",
            (gid, f"edge-imp-{idx}"),
        )
        conn.execute(
            "INSERT INTO relations(graph_id, edge_id, source_path, target_path, source_sha256, target_sha256, kind, confidence, evidence_json) "
            "VALUES(?, ?, 'src/a.py', 'src/a.py', 'aa', 'aa', 'calls', 'static', '{}')",
            (gid, f"edge-self-{idx}"),
        )
    conn.execute(
        "INSERT OR REPLACE INTO meta(key, value) VALUES('current_graph_id', ?)",
        (gids[-1],),
    )
    conn.commit()

    import os

    lib_fd = os.open(str(lib_dir), os.O_RDONLY | os.O_DIRECTORY)
    try:
        compact = rl._compact_graph_snapshots(lib_fd, conn, gids[-1], keep_live=2)
        ppr = rl._export_ppr_graph_sidecar(lib_fd, conn, gids[-1])
    finally:
        os.close(lib_fd)
    conn.close()

    assert compact["pruned_snapshots"] == 2
    assert compact["kept_snapshots"] == 2
    assert len(compact["archived"]) == 2
    assert ppr["exported"] is True
    assert ppr["edge_pairs"] == 1  # self-edge excluded, cross-file import kept

    tsv = (lib_dir / rl.PPR_GRAPH_SIDECAR_NAME).read_text(encoding="utf-8")
    assert f"# anisguard-graph-ppr-v1\t{gids[-1]}" in tsv
    assert "src/a.py\tsrc/b.py\timports\t1.25" in tsv

    archive_dir = lib_dir / rl.GRAPH_ARCHIVE_DIR
    assert archive_dir.is_dir()
    assert len(list(archive_dir.iterdir())) == 2


def test_gem_core_v3_no_keyword_cliff_on_cold_archive_and_ppr_boost(tmp_path: Path):
    binary = ROOT / "gem-core"
    if not binary.is_file():
        pytest.skip("gem-core binary not built")

    # Build a tiny repo where an old handoff doc and real cold_archive.py both match "archive"
    (tmp_path / "cold_archive.py").write_text(
        "def compress_cold_archive(entries):\n"
        "    '''Zstd lossless cold archive compression and recall index.'''\n"
        "    return {'zstd': True, 'recall': len(entries)}\n",
        encoding="utf-8",
    )
    (tmp_path / "turn_router.py").write_text(
        "import cold_archive\n"
        "def route_turn(prompt):\n"
        "    return cold_archive.compress_cold_archive([prompt])\n",
        encoding="utf-8",
    )
    (tmp_path / "docs").mkdir()
    (tmp_path / "docs" / "OLD_HANDOFF_AUDIT_2025.md").write_text(
        "# Old Handoff Audit Archive\n"
        "archive archive archive zstd lossless compression recall index handoff audit.\n"
        * 6,
        encoding="utf-8",
    )
    lib_dir = tmp_path / ".agents" / "library"
    lib_dir.mkdir(parents=True)
    (lib_dir / "graph-ppr-v1.tsv").write_text(
        "# anisguard-graph-ppr-v1\ttest-graph\n"
        "turn_router.py\tcold_archive.py\timports\t1.25\n",
        encoding="utf-8",
    )
    idx_path = tmp_path / ".agents" / "index.bin"
    env = {
        "PATH": "/usr/bin:/bin",
        "GEM_CORE_INDEX_PATH": str(idx_path),
        "ANISGUARD_HELA_MODE": "off",
        "ANISGUARD_GLOBAL_PDGD_PATH": str(
            tmp_path / ".agents" / "global_pdgd_prior.json"
        ),
    }
    proc = subprocess.run(
        [
            str(binary),
            "format-context",
            "--tier",
            "all",
            "cold archive zstd lossless compression",
        ],
        cwd=str(tmp_path),
        env=env,
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr
    # cold_archive.py MUST rank ahead of OLD_HANDOFF_AUDIT_2025.md despite "archive" in the query!
    pos_code = proc.stdout.find("cold_archive.py")
    pos_handoff = proc.stdout.find("OLD_HANDOFF_AUDIT_2025.md")
    assert pos_code != -1, proc.stdout
    assert pos_handoff == -1 or pos_code < pos_handoff, proc.stdout[:1200]


def test_cold_archive_flyhash_1024_autopack_and_recall(tmp_path: Path):
    import cold_archive

    mem = tmp_path / ".agents" / "memory"
    mem.mkdir(parents=True)
    # Build > 48 KB archival_memory.md with 35 entries
    blocks = ["# Archival Memory\n\n"]
    for i in range(1, 36):
        blocks.append(
            f"### Milestone {i}: 2026-09-{(i % 28) + 1:02d} scrollbar_resize_overflow_{i}\n"
            f"- Observed-at: 2026-09-{(i % 28) + 1:02d}T00:00:00Z\n"
            f"- Summary: Fixed horizontal scrolling border clipping in market research pane iteration {i}. "
            + ("diagnostic detail payload " * 65)
            + "\n\n"
        )
    arch = mem / "archival_memory.md"
    arch.write_text("".join(blocks), encoding="utf-8")
    assert arch.stat().st_size > 48 * 1024

    packed = cold_archive.auto_pack_archival_if_needed(
        tmp_path, max_hot_bytes=48 * 1024, keep_recent_hot=10
    )
    assert packed["packed"] is True
    assert packed["cold_records_total"] == 25
    assert arch.stat().st_size < packed["archival_bytes_before"]

    idx = json.loads((mem / cold_archive.COLD_INDEX_NAME).read_text(encoding="utf-8"))
    assert idx["schema_version"] == 2
    assert idx["flyhash_bits"] == 1024
    assert all(rec.get("fly1024") for rec in idx["records"])

    # Unrelated probe must NOT decompress cold archive
    miss = cold_archive.search_cold_archive(tmp_path, "qwertyuiop_nonexistent_zxqv")
    assert miss["decompressed"] is False
    assert miss["matches"] == []

    # Exact + FlyHash morphological recall must decompress only matched records
    hit = cold_archive.search_cold_archive(
        tmp_path, "scrollbar_resize_overflow_2 horizontal scrolling border", limit=2
    )
    assert hit["decompressed"] is True
    assert hit["matches"]
    assert any("scrollbar_resize_overflow_2" in m["heading"] for m in hit["matches"])


def test_implicit_skip_above_pdgd_feedback_is_bounded_and_reversible(tmp_path: Path):
    import unified_learning

    for rel in (
        "docs/noise_note.md",
        "src/core/continuous_ranker.hpp",
        "tests/test_other.py",
    ):
        fp = tmp_path / rel
        fp.parent.mkdir(parents=True, exist_ok=True)
        fp.write_text("// fixture\n", encoding="utf-8")

    before = unified_learning.load_state(tmp_path)["pdgd_weights"]
    # Verify absolute paths (as emitted by gem-core) + bare basename prompt mentions work cleanly
    res = unified_learning.record_implicit_retrieval_feedback(
        tmp_path,
        retrieved_paths=[
            str(tmp_path / "docs/noise_note.md"),
            str(tmp_path / "src/core/continuous_ranker.hpp"),
            str(tmp_path / "tests/test_other.py"),
        ],
        used_paths=["continuous_ranker.hpp"],
    )
    assert res["status"] == "recorded", res
    assert res["pairs"] >= 1
    after = unified_learning.load_state(tmp_path)["pdgd_weights"]
    assert all(0.01 <= w <= 1.25 for w in after)

    rev = unified_learning.reverse_feedback(tmp_path, res["event_id"])
    assert rev["status"] == "reversed"
    assert unified_learning.load_state(tmp_path)["pdgd_weights"] == before


def test_controller_learning_compacts_rotated_episodes_and_resolves_by_id(
    tmp_path: Path,
):
    from anisguard.controller.context_controller_learning import ControllerLearning

    learning = ControllerLearning(tmp_path)
    ep_dir = learning._path("episodes")
    ep_dir.mkdir(parents=True, exist_ok=True)
    # Seed 140 valid episode JSON files (> keep_hot_files=128)
    ids = []
    for i in range(140):
        eid = f"episode-{i:032x}"
        ids.append(eid)
        (ep_dir / f"{eid}.json").write_text(
            json.dumps(
                {"id": eid, "repo_scope": str(tmp_path.resolve()), "marker": f"val-{i}"}
            ),
            encoding="utf-8",
        )
    res = learning.compact_rotated_episodes(keep_hot_files=128)
    assert res["archived"] == 12
    assert res["kept_hot"] == 128
    # Even an archived episode remains transparently readable by exact ID!
    oldest_archived = next(eid for eid in ids if not (ep_dir / f"{eid}.json").exists())
    loaded = learning.episode(oldest_archived)
    assert loaded["id"] == oldest_archived


def test_gem_core_v32_flyhash_v1_persistence_and_exact_cpp_pdgd_telemetry(
    tmp_path: Path,
):
    """Verify [FLYHASH_V1] persists in index.bin and exact 8-float telemetry feeds PDGD."""
    import unified_learning
    from anisguard.core import turn_router

    binary = ROOT / "gem-core"
    if not binary.is_file():
        pytest.skip("gem-core binary not built")

    (tmp_path / ".agents" / "working").mkdir(parents=True)
    (tmp_path / "src" / "core").mkdir(parents=True)
    (tmp_path / "docs").mkdir(parents=True)
    (tmp_path / "src" / "core" / "fuzzy_fallback.hpp").write_text(
        "// Repo-scoped typo and dictation fuzzy fallback via bounded edit distance.\n"
        "inline int boundedDamerauLevenshtein(const char* a, const char* b) { return 0; }\n",
        encoding="utf-8",
    )
    (tmp_path / "docs" / "general_notes.md").write_text(
        "# General Notes\nThis document mentions keyword search and exact search behavior.\n",
        encoding="utf-8",
    )

    idx_path = tmp_path / ".agents" / "index.bin"
    env = {
        "PATH": "/usr/bin:/bin",
        "GEM_CORE_INDEX_PATH": str(idx_path),
        "ANISGUARD_HELA_MODE": "learn",
        "ANISGUARD_WRITE_RANK_TELEMETRY": "1",
        "ANISGUARD_GLOBAL_PDGD_PATH": str(
            tmp_path / ".agents" / "global_pdgd_prior.json"
        ),
    }
    # Build & save index, then query with a paraphrase mentioning "typos"
    p_build = subprocess.run(
        [str(binary), "index", str(tmp_path)],
        cwd=str(tmp_path),
        env=env,
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )
    assert p_build.returncode == 0, p_build.stderr
    assert idx_path.is_file()
    raw_idx = idx_path.read_text(encoding="utf-8", errors="ignore")
    assert "[FLYHASH_V1]" in raw_idx

    p_query = subprocess.run(
        [
            str(binary),
            "format-context",
            "--tier",
            "all",
            "handle typos with fuzzy edit distance",
        ],
        cwd=str(tmp_path),
        env=env,
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )
    assert p_query.returncode == 0, p_query.stderr
    assert "fuzzy_fallback.hpp" in p_query.stdout

    # Exact 8-float C++ rank feature telemetry must be written atomically
    telemetry_path = tmp_path / ".agents" / "working" / "last-rank-features-v1.json"
    assert telemetry_path.is_file()
    telemetry = json.loads(telemetry_path.read_text(encoding="utf-8"))
    assert telemetry["schema_version"] == 1
    assert len(telemetry["feature_names"]) == 8
    assert telemetry["items"]
    fmap = {item["path"]: item["features"] for item in telemetry["items"]}
    assert any("fuzzy_fallback.hpp" in k for k in fmap)
    assert all(len(v) == 8 for v in fmap.values())

    # Simulate two turns in turn_router: Turn 1 captures exact C++ features; Turn 2 cites rank-#2 file
    fake_packet = (
        f"### Evidence: `{tmp_path / 'docs/general_notes.md'}`\nbody\n"
        f"### Evidence: `{tmp_path / 'src/core/fuzzy_fallback.hpp'}`\nbody\n"
    )
    turn_router.route_turn(
        tmp_path, "first query", session_id="s-v32", packet=fake_packet
    )
    t2 = turn_router.route_turn(
        tmp_path, "let us edit fuzzy_fallback.hpp now", session_id="s-v32", packet=""
    )
    imp = (t2.get("delta") or {}).get("implicit_pdgd")
    assert imp is not None, t2
    assert imp["feature_source"] in {"exact_cpp", "mixed"}
    assert unified_learning.load_state(tmp_path)["pdgd_updates"] >= 1
