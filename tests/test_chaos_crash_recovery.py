#!/usr/bin/env python3
"""Phase 4 chaos & crash-recovery tests: SIGKILL mid-index, symlink traps,
corrupt mmap sidecar fallback, concurrent SQLite WAL writers, and read-only degrade."""

from __future__ import annotations

import json
import os
import signal
import sqlite3
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

import unified_learning  # noqa: E402
from anisguard.core import token_budget  # noqa: E402

GEM_CORE = REPO_ROOT / "gem-core"


def _make_repo(tmp_path: Path, n_files: int = 12) -> tuple[Path, Path]:
    repo = tmp_path / "chaos_repo"
    (repo / ".agents" / "memory").mkdir(parents=True)
    (repo / ".agents" / "working").mkdir(parents=True)
    for i in range(n_files):
        (repo / f"mod_{i:02d}.py").write_text(
            f"def handler_{i}(x):\n    # chaos_token_{i} resilient indexing payload\n    return x + {i}\n"
            * 6,
            encoding="utf-8",
        )
    idx = repo / ".agents" / "anisguard-antigravity-index.bin"
    env = dict(os.environ)
    env["ANISGUARD_REPO_ROOT"] = str(repo)
    env["GEM_CORE_INDEX_PATH"] = str(idx)
    env["ANISGUARD_FORCE_MMAP_SIDECAR"] = "1"
    subprocess.run(
        [str(GEM_CORE), "index", str(repo)],
        env=env,
        capture_output=True,
        text=True,
        check=True,
    )
    return repo, idx


def test_sigkill_mid_reindex_preserves_prior_atomic_index(tmp_path: Path) -> None:
    if not GEM_CORE.is_file():
        pytest.skip("gem-core binary not built")
    repo, idx = _make_repo(tmp_path, n_files=40)
    original_bytes = idx.read_bytes()
    assert len(original_bytes) > 100

    # Launch a re-index on a larger copy and send SIGKILL immediately to test atomic durability.
    env = dict(os.environ)
    env["ANISGUARD_REPO_ROOT"] = str(repo)
    env["GEM_CORE_INDEX_PATH"] = str(idx)
    proc = subprocess.Popen(
        [str(GEM_CORE), "index", str(repo)],
        env=env,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    time.sleep(0.005)
    try:
        proc.send_signal(signal.SIGKILL)
    except ProcessLookupError:
        pass
    proc.wait(timeout=10)

    # Index file must still exist, be non-empty, and be parseable by gem-core query!
    assert idx.is_file() and idx.stat().st_size > 100
    q = subprocess.run(
        [str(GEM_CORE), "query", "chaos_token_0"],
        env=env,
        capture_output=True,
        text=True,
        timeout=15,
    )
    assert q.returncode == 0
    assert "mod_00.py" in q.stdout


def test_corrupt_and_symlink_mmap_sidecar_falls_back_cleanly(tmp_path: Path) -> None:
    if not GEM_CORE.is_file():
        pytest.skip("gem-core binary not built")
    repo, idx = _make_repo(tmp_path, n_files=6)
    sidecar = Path(str(idx) + ".agbin")
    assert sidecar.is_file()

    # 1. Corrupt sidecar magic / bit-flip -> MCP query must cleanly fall back to ASCII index without crash.
    raw = bytearray(sidecar.read_bytes())
    raw[:8] = b"BADMAGIC"
    sidecar.write_bytes(bytes(raw))

    env = dict(os.environ)
    env["ANISGUARD_REPO_ROOT"] = str(repo)
    env["GEM_CORE_INDEX_PATH"] = str(idx)
    env["ANISGUARD_HELA_MODE"] = "off"
    reqs = (
        json.dumps({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}})
        + "\n"
        + json.dumps(
            {
                "jsonrpc": "2.0",
                "id": 2,
                "method": "tools/call",
                "params": {
                    "name": "query_memory",
                    "arguments": {
                        "repo_scope": str(repo),
                        "query": "chaos_token_3",
                        "tier": "all",
                    },
                },
            }
        )
        + "\n"
    )
    proc = subprocess.run(
        [str(GEM_CORE), "mcp"],
        input=reqs,
        env=env,
        cwd=str(repo),
        capture_output=True,
        text=True,
        timeout=20,
        check=True,
    )
    assert "mod_03.py" in proc.stdout

    # 2. Replace sidecar with symlink pointing outside repo -> refused safely, query still succeeds!
    outside = tmp_path / "outside_secret.txt"
    outside.write_text("DO_NOT_TOUCH", encoding="utf-8")
    sidecar.unlink()
    sidecar.symlink_to(outside)
    proc2 = subprocess.run(
        [str(GEM_CORE), "mcp"],
        input=reqs,
        env=env,
        cwd=str(repo),
        capture_output=True,
        text=True,
        timeout=20,
        check=True,
    )
    assert "mod_03.py" in proc2.stdout
    assert outside.read_text(encoding="utf-8") == "DO_NOT_TOUCH"


def test_symlink_traps_rejected_by_python_state_writers(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("ANISGUARD_GLOBAL_PDGD_DISABLE", "1")
    repo = tmp_path / "sym_repo"
    working = repo / ".agents" / "working"
    working.mkdir(parents=True)
    sentinel = tmp_path / "sentinel.txt"
    sentinel.write_text("SAFE", encoding="utf-8")

    # Symlink unified-learning-v1.json -> must refuse write without modifying sentinel!
    ul_path = working / "unified-learning-v1.json"
    ul_path.symlink_to(sentinel)
    with pytest.raises(OSError):
        unified_learning._atomic_write_json(ul_path, {"ok": True})
    assert sentinel.read_text(encoding="utf-8") == "SAFE"

    # Symlink token-budget-state-v1.json -> must refuse write without touching sentinel!
    tb_path = working / "token-budget-state-v1.json"
    tb_path.symlink_to(sentinel)
    token_budget._atomic_write_json(tb_path, {"ok": True})
    assert tb_path.is_symlink()
    assert sentinel.read_text(encoding="utf-8") == "SAFE"


def test_concurrent_sqlite_wal_writes_zero_corruption(tmp_path: Path) -> None:
    db = tmp_path / "wal_stress.sqlite3"
    conn = sqlite3.connect(str(db), timeout=30.0)
    conn.execute("PRAGMA journal_mode=WAL;")
    conn.execute("PRAGMA synchronous=NORMAL;")
    conn.execute(
        "CREATE TABLE events (id INTEGER PRIMARY KEY AUTOINCREMENT, worker INT, seq INT);"
    )
    conn.commit()
    conn.close()

    errors: list[Exception] = []

    def worker(wid: int) -> None:
        try:
            c = sqlite3.connect(str(db), timeout=30.0)
            c.execute("PRAGMA busy_timeout=10000;")
            for seq in range(25):
                c.execute("INSERT INTO events (worker, seq) VALUES (?, ?);", (wid, seq))
                c.commit()
            c.close()
        except Exception as exc:  # pragma: no cover
            errors.append(exc)

    threads = [threading.Thread(target=worker, args=(w,)) for w in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=30)

    assert not errors, f"WAL errors: {errors}"
    chk = sqlite3.connect(str(db))
    assert chk.execute("PRAGMA integrity_check;").fetchone()[0] == "ok"
    assert chk.execute("SELECT COUNT(*) FROM events;").fetchone()[0] == 200
    chk.close()


def test_read_only_connected_scope_prevents_state_mutation(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("ANISGUARD_CONNECTED_SCOPE_READ_ONLY", "1")
    monkeypatch.setenv("ANISGUARD_GLOBAL_PDGD_DISABLE", "1")
    repo = tmp_path / "ro_repo"
    (repo / ".agents" / "working").mkdir(parents=True)

    mf = unified_learning.save_memory_factors(repo, {"episodic_actr_decay": 1.2})
    assert mf["status"] == "skipped_read_only"
    assert not (repo / ".agents" / "working" / "unified-learning-v1.json").exists()

    if GEM_CORE.is_file():
        env = dict(os.environ)
        env["ANISGUARD_CONNECTED_SCOPE_READ_ONLY"] = "1"
        env["ANISGUARD_REPO_ROOT"] = str(repo)
        res = subprocess.run(
            [str(GEM_CORE), "index", str(repo)],
            env=env,
            capture_output=True,
            text=True,
            timeout=15,
        )
        assert res.returncode != 0
