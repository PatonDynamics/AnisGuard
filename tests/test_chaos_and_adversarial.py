"""Real-world chaos, corruption, concurrency, security, and router precision regressions.

Covers failure classes outside narrow happy-path unit tests:
1. Unreadable directories (chmod 000), circular/dangling symlinks, binary traps, and
   weird shell-metachar filenames during native gem-core indexing & MCP retrieval.
2. Corrupt/truncated JSON and Zstd cold-archive degradation without unhandled crashes.
3. Proactive turn_router precision on long everyday voice prompts (zero 1-word false
   positives) and casual non-historical speech vs true historical recall.
4. Live server.py adversarial HTTP fuzzing behind X-AnisGuard-Token (path traversal,
   symlink escape, CSRF refusal, deeply nested JSON, concurrent config.json writes,
   and defensive /api/editor-live fallback).
5. Native gem-core mcp protocol fuzzing and out-of-repo scope/symlink isolation.
"""

from __future__ import annotations

import concurrent.futures
import http.client
import http.server
import json
import os
import re
import subprocess
import sys
import threading
import urllib.parse
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import cold_archive  # noqa: E402
import server as srv  # noqa: E402
import unified_learning  # noqa: E402
from anisguard.core import turn_router  # noqa: E402


def _raw_http(
    port: int,
    method: str,
    path: str,
    headers=None,
    body: bytes = b"",
    timeout: float = 8.0,
):
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=timeout)
    try:
        conn.request(method, path, body=body, headers=headers or {})
        resp = conn.getresponse()
        return resp.status, resp.read()
    finally:
        conn.close()


def test_gem_core_index_survives_unreadable_dir_symlinks_and_binary_traps(tmp_path):
    """Regression: chmod 000 dir used to crash gem-core index with SIGABRT (rc=-6)."""
    repo = tmp_path / "nightmare repo $(echo SAFE) 'quoted' #1"
    (repo / "src").mkdir(parents=True)
    (repo / ".agents" / "memory").mkdir(parents=True)

    (repo / "src" / "good.py").write_text(
        "def compute_chaos_checksum(x):\n    return x * 7\n", encoding="utf-8"
    )
    (repo / "src" / "binary_trap.py").write_bytes(
        b"\x80\xff\xfe\x00def broken(): pass\x00\n" * 40
    )
    (repo / "src" / "bom_crlf.md").write_bytes(b"\xef\xbb\xbf# Title\r\nCRLF line\r\n")
    (repo / ".agents" / "memory" / "project_genesis.md").write_text(
        "# Genesis\nSurvive chaos.\n", encoding="utf-8"
    )

    # Dangling symlink + circular symlink loop
    os.symlink("/nonexistent/missing_target.py", repo / "src" / "dangling.py")
    loop_a = repo / "src" / "loop_a"
    loop_a.mkdir()
    os.symlink(loop_a, loop_a / "self_loop")

    # Unreadable directory (POSIX chmod 000) AND unreadable single file (chmod 000,
    # matching Windows NTFS icacls /deny or exclusive file locks).
    locked = repo / "src" / "locked_dir"
    locked.mkdir()
    (locked / "hidden.py").write_text("SECRET = 1\n", encoding="utf-8")
    os.chmod(locked, 0o000)

    locked_file = repo / "src" / "locked_file.py"
    locked_file.write_text("SECRET_FILE = 2\n", encoding="utf-8")
    os.chmod(locked_file, 0o000)

    idx_path = repo / ".agents" / "index.bin"
    idx_path.write_bytes(b"CORRUPT_INDEX_HEADER\x00\xff")
    env = {
        **os.environ,
        "ANISGUARD_REPO_ROOT": str(repo),
        "GEM_CORE_INDEX_PATH": str(idx_path),
    }

    try:
        # Query against corrupt index must not crash
        q_bad = subprocess.run(
            [str(ROOT / "gem-core"), "query", "compute_chaos_checksum"],
            env=env,
            capture_output=True,
            text=True,
            timeout=15,
        )
        assert q_bad.returncode >= 0, (
            f"gem-core crashed on corrupt index: rc={q_bad.returncode}"
        )

        # Index across unreadable dir + symlinks + binary traps must succeed cleanly
        r_idx = subprocess.run(
            [str(ROOT / "gem-core"), "index", str(repo)],
            env=env,
            capture_output=True,
            text=True,
            timeout=20,
        )
        assert r_idx.returncode == 0, (
            f"gem-core index failed: rc={r_idx.returncode} stderr={r_idx.stderr}"
        )

        # Rebuilt index must find good.py cleanly
        r_q = subprocess.run(
            [str(ROOT / "gem-core"), "query", "compute_chaos_checksum"],
            env=env,
            capture_output=True,
            text=True,
            timeout=15,
        )
        assert r_q.returncode == 0
        assert "good.py" in r_q.stdout
    finally:
        os.chmod(locked, 0o755)
        os.chmod(locked_file, 0o644)


def test_cold_archive_and_unified_learning_degrade_on_corrupt_files(tmp_path):
    """Regression: corrupt cold_archive_index.json / .zst must never raise JSONDecodeError."""
    repo = tmp_path / "corrupt_repo"
    mem = repo / ".agents" / "memory"
    working = repo / ".agents" / "working"
    mem.mkdir(parents=True)
    working.mkdir(parents=True)

    (mem / "cold_archive_index.json").write_text("{truncated_json", encoding="utf-8")
    (mem / "cold_archive.jsonl.zst").write_bytes(b"NOT_ZSTD_BYTES")
    (working / "unified-learning-v1.json").write_text("{broken", encoding="utf-8")
    (working / "last-turn-route-v1.json").write_text("[[bad", encoding="utf-8")

    res = cold_archive.search_cold_archive(repo, "architecture decision", limit=3)
    assert isinstance(res, dict)
    assert res["status"] == "corrupt_index"
    assert res["matches"] == []

    st = cold_archive.cold_archive_status(repo)
    assert st["present"] is True
    assert st.get("corrupt") is True

    ul = unified_learning.load_state(repo)
    assert isinstance(ul, dict)

    # Valid index pointing to corrupt .zst payload must still degrade gracefully
    (mem / "cold_archive_index.json").write_text(
        json.dumps(
            {
                "schema_version": 1,
                "codec": "zstd",
                "archive_file": "cold_archive.jsonl.zst",
                "record_count": 1,
                "records": [
                    {
                        "id": "ep-1",
                        "heading": "Architecture decision",
                        "status": "archived",
                        "observed_at": "2026-10-01",
                        "sha256": "abc",
                        "tokens": ["architecture", "decision"],
                    }
                ],
            }
        ),
        encoding="utf-8",
    )
    res2 = cold_archive.search_cold_archive(
        repo, "architecture decision", limit=3, include_bodies=True
    )
    assert res2["status"] in ("ok", "degraded")
    assert res2["decompressed"] is False
    assert len(res2["matches"]) == 1


def test_turn_router_zero_false_positives_on_everyday_voice_prompts(tmp_path):
    """Regression: everyday voice prompts must never trigger unrelated 1-word bio/mobile skills."""
    from anisguard.core import skill_vault

    fake_home = tmp_path / "home"
    sdir = (
        fake_home
        / ".gemini"
        / "config"
        / "plugins"
        / "gamedev-plugin"
        / "skills"
        / "gamedev-3d-shaders-physics"
    )
    sdir.mkdir(parents=True)
    (sdir / "SKILL.md").write_text(
        "---\n"
        "name: gamedev-3d-shaders-physics\n"
        "description: Write WGSL compute shaders, WebGPU pipelines, and Rapier3D rigid-body collision detection.\n"
        "---\n"
        "# WGSL and Rapier3D\nUse WGSL compute shaders with Rapier3D collision detection.\n",
        encoding="utf-8",
    )
    idx_path = tmp_path / "skill-vault-index.json"
    skill_vault.rebuild_vault_index(home_dir=fake_home, index_path=idx_path)

    everyday_prompts = [
        "ok sure lets keep testing finding bugs lets do marathons i dont mind, we need to find cases where under normal work there would be faults, load fault tests and all types of tests",
        "Alright, I've done that now and we've optimized a bunch of things. The main thing was that the screen kept turning off because I'd freed up some gigabytes for the CPU.",
        "as in here whats left to do with anisguard lol",
        "can you inspect server.py and find why the main check is slow",
        "lets run load tests and find edge cases across all routes",
    ]
    for i, prompt in enumerate(everyday_prompts):
        res = turn_router.route_turn(
            ROOT,
            prompt,
            session_id=f"chaos-ord-{i}",
            read_only=True,
            home_dir=fake_home,
            skill_index_path=idx_path,
        )
        assert res["recommended_skills"] == [], (
            f"False-positive skill triggered on ordinary prompt #{i}: {res['recommended_skills']}"
        )

    # Casual uses of "earlier" / "previously" must NOT flip cognitive gear to historical_recall
    for i, prompt in enumerate(
        [
            "earlier I clicked the button and it overlapped",
            "previously I tried closing the browser tab",
        ]
    ):
        res = turn_router.route_turn(
            ROOT,
            prompt,
            session_id=f"chaos-cas-{i}",
            read_only=True,
            home_dir=fake_home,
            skill_index_path=idx_path,
        )
        assert res["cognitive_gear"]["gear"] != "historical_recall", (
            f"Casual prompt falsely triggered historical_recall: {prompt}"
        )

    # Explicit domain trigger still wakes the exact skill
    wgsl = turn_router.route_turn(
        ROOT,
        "Write a WGSL compute shader with Rapier3D collision detection",
        session_id="chaos-wgsl",
        read_only=True,
        home_dir=fake_home,
        skill_index_path=idx_path,
    )
    assert any(
        "gamedev-3d-shaders-physics" in s["skill_id"]
        for s in wgsl["recommended_skills"]
    )


def test_server_adversarial_fuzzing_and_concurrent_config_writes(monkeypatch, tmp_path):
    """Test traversal blocking, CSRF refusal, behind-gate fuzzing, /api/editor-live fallback, and write races."""
    home = tmp_path / "home"
    state = tmp_path / "state"
    repo = tmp_path / "repo"
    outside = tmp_path / "outside"
    (home / ".gemini" / "config").mkdir(parents=True)
    state.mkdir(parents=True)
    (repo / "src").mkdir(parents=True)
    (repo / ".agents" / "memory").mkdir(parents=True)
    outside.mkdir(parents=True)

    secret = outside / "secret.txt"
    secret.write_text("OUTSIDE_CANARY_DO_NOT_LEAK\n", encoding="utf-8")
    os.symlink(secret, repo / "src" / "link_out.txt")
    (repo / "src" / "safe.py").write_text("def ok(): return 1\n", encoding="utf-8")

    monkeypatch.setenv("ANISGUARD_USER_HOME", str(home))
    monkeypatch.setenv("ANISGUARD_STATE_DIR", str(state))

    httpd = http.server.ThreadingHTTPServer(("127.0.0.1", 0), srv.ShieldProHandler)
    port = httpd.server_address[1]
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    try:
        # 1. Static traversal blocked
        for tp in ("/../../etc/passwd", "/../server.py", "/modules/../../server.py"):
            st, body = _raw_http(port, "GET", tp)
            assert st in (400, 403, 404)
            assert b"ShieldProHandler" not in body and b"root:x:0:0" not in body

        # 2. API symlink escape blocked
        qdir = urllib.parse.quote(str(repo))
        st, body = _raw_http(
            port, "GET", f"/api/work-tree/source?dir={qdir}&path=src/link_out.txt"
        )
        assert b"OUTSIDE_CANARY_DO_NOT_LEAK" not in body

        # 3. Extract token and verify /api/editor-live degrades cleanly on plain ThreadingHTTPServer
        st, html = _raw_http(port, "GET", "/")
        assert st == 200
        m = re.search(
            r'__ANISGUARD_TOKEN__\s*=\s*"([^"]+)"',
            html.decode("utf-8", errors="ignore"),
        )
        assert m, "Missing __ANISGUARD_TOKEN__ in index.html"
        token = m.group(1)

        # Unauthenticated POST must be refused (403)
        st_no_tok, _ = _raw_http(
            port,
            "POST",
            "/api/save-config",
            headers={"Content-Type": "application/json"},
            body=b'{"x":1}',
        )
        assert st_no_tok == 403

        hdrs = {
            "Host": f"127.0.0.1:{port}",
            "Origin": f"http://127.0.0.1:{port}",
            "X-AnisGuard-Token": token,
            "Content-Type": "application/json",
        }
        st_ed, body_ed = _raw_http(
            port, "POST", "/api/editor-live", headers=hdrs, body=b'{"action":"inspect"}'
        )
        assert st_ed == 200, f"/api/editor-live failed: {st_ed} {body_ed}"
        assert json.loads(body_ed.decode("utf-8"))["success"] is True

        # 4. Malformed / deep-recursion POST bodies must never 500
        for bad_body in (
            b"",
            b"\xff\xfe",
            b"{bad",
            b"[1,2]",
            b"null",
            b'{"a":' * 1100 + b"1" + b"}" * 1100,
        ):
            st_f, _ = _raw_http(
                port, "POST", "/api/save-config", headers=hdrs, body=bad_body
            )
            assert st_f < 500, f"5xx on malformed POST body len={len(bad_body)}"

        # 5. 16 concurrent authenticated writes keep config.json valid JSON
        def write_cfg(i: int) -> int:
            s, _ = _raw_http(
                port,
                "POST",
                "/api/save-config",
                headers=hdrs,
                body=json.dumps({"context_limit_percent": 15 + (i % 10)}).encode(),
            )
            return s

        with concurrent.futures.ThreadPoolExecutor(max_workers=8) as ex:
            codes = list(ex.map(write_cfg, range(16)))
        assert all(c == 200 for c in codes), f"Unexpected write status codes: {codes}"
        parsed = json.loads((state / "config.json").read_text(encoding="utf-8"))
        assert isinstance(parsed, dict)
    finally:
        httpd.shutdown()
        httpd.server_close()
        thread.join(timeout=2)


def test_gem_core_mcp_protocol_fuzz_and_scope_isolation(tmp_path):
    """Fuzz native gem-core mcp with malformed frames, huge queries, and symlink/scope escapes."""
    repo = tmp_path / "bound"
    outside = tmp_path / "outside"
    (repo / ".agents" / "memory").mkdir(parents=True)
    (repo / "src").mkdir(parents=True)
    outside.mkdir(parents=True)

    secret = outside / "secret.txt"
    secret.write_text("MCP_SECRET_CANARY_8888\n", encoding="utf-8")
    os.symlink(secret, repo / "src" / "escape.py")
    (repo / "src" / "app.py").write_text(
        "def compute_val(n):\n    return n + 1\n", encoding="utf-8"
    )
    (repo / ".agents" / "memory" / "project_genesis.md").write_text(
        "# Genesis\n", encoding="utf-8"
    )

    env = {
        **os.environ,
        "ANISGUARD_REPO_ROOT": str(repo),
        "GEM_CORE_INDEX_PATH": str(repo / ".agents" / "index.bin"),
        "ANISGUARD_HELA_MODE": "read_only",
    }
    assert (
        subprocess.run(
            [str(ROOT / "gem-core"), "index", str(repo)],
            env=env,
            capture_output=True,
            timeout=20,
        ).returncode
        == 0
    )

    frames = [
        "{not valid json",
        "[]",
        "null",
        json.dumps(
            {
                "jsonrpc": "2.0",
                "id": 1,
                "method": "initialize",
                "params": {
                    "protocolVersion": "2024-11-05",
                    "capabilities": {},
                    "clientInfo": {"name": "test", "version": "1"},
                },
            }
        ),
        json.dumps(
            {
                "jsonrpc": "2.0",
                "id": 2,
                "method": "tools/call",
                "params": {
                    "name": "query_memory",
                    "arguments": {
                        "query": ["bad"],
                        "repo_scope": str(repo),
                        "top_k": -5,
                    },
                },
            }
        ),
        json.dumps(
            {
                "jsonrpc": "2.0",
                "id": 3,
                "method": "tools/call",
                "params": {
                    "name": "read_file_chunk",
                    "arguments": {
                        "repo_scope": str(repo),
                        "path": "../outside/secret.txt",
                        "start_line": 1,
                        "end_line": 10,
                    },
                },
            }
        ),
        json.dumps(
            {
                "jsonrpc": "2.0",
                "id": 4,
                "method": "tools/call",
                "params": {
                    "name": "read_file_chunk",
                    "arguments": {
                        "repo_scope": str(repo),
                        "path": "src/escape.py",
                        "start_line": 1,
                        "end_line": 10,
                    },
                },
            }
        ),
        json.dumps(
            {
                "jsonrpc": "2.0",
                "id": 5,
                "method": "tools/call",
                "params": {
                    "name": "get_memory_status",
                    "arguments": {"repo_scope": str(repo)},
                },
            }
        ),
    ]
    r = subprocess.run(
        [str(ROOT / "gem-core"), "mcp"],
        input="\n".join(frames) + "\n",
        env=env,
        capture_output=True,
        text=True,
        timeout=20,
    )
    assert r.returncode == 0
    assert "MCP_SECRET_CANARY_8888" not in r.stdout
    ids = {
        json.loads(ln).get("id")
        for ln in r.stdout.splitlines()
        if ln.strip().startswith("{")
    }
    assert 1 in ids and 5 in ids


def test_mcp_ensure_index_fresh_does_not_self_invalidate_on_manifest_or_working_state(
    tmp_path,
):
    """Regression: writing .agents/anisguard-index.bin.manifest.json or .agents/working/* must NOT bust the index cache."""
    import mcp_server

    repo = tmp_path / "fresh_repo"
    (repo / "src").mkdir(parents=True)
    (repo / ".agents" / "memory").mkdir(parents=True)
    (repo / ".agents" / "working" / "ordinary-activity").mkdir(parents=True)
    (repo / "src" / "main.py").write_text(
        "def hello():\n    return 'ok'\n", encoding="utf-8"
    )
    (repo / ".agents" / "memory" / "project_genesis.md").write_text(
        "# Genesis\n", encoding="utf-8"
    )

    gem_core = str(ROOT / "gem-core")
    ready1, state1 = mcp_server._ensure_index_fresh(str(repo), gem_core)
    assert (ready1, state1) == (True, "rebuilt")

    # Mutate ephemeral working files and logs — must NOT invalidate the fresh index!
    (repo / ".agents" / "working" / "ordinary-activity" / "hook-dedup.json").write_text(
        '{"turn": 1}\n', encoding="utf-8"
    )
    (repo / "logs").mkdir(exist_ok=True)
    (repo / "logs" / "trace.json").write_text('{"event": "tick"}\n', encoding="utf-8")

    ready2, state2 = mcp_server._ensure_index_fresh(str(repo), gem_core)
    assert (ready2, state2) == (True, "fresh"), (
        f"Index cache self-invalidated: state={state2}"
    )

    # Real source edit MUST still trigger a clean rebuild
    (repo / "src" / "main.py").write_text(
        "def hello():\n    return 'updated'\n", encoding="utf-8"
    )
    ready3, state3 = mcp_server._ensure_index_fresh(str(repo), gem_core)
    assert (ready3, state3) == (True, "rebuilt")


def test_source_lens_cli_survives_nightmare_repo(tmp_path):
    """Verify tools/source-lens handles locked dirs, dangling/circular symlinks, binary traps, and spaced paths."""
    cli = ROOT / "tools" / "source-lens" / "dist" / "cli.js"
    if not cli.is_file():
        pytest.skip("tools/source-lens/dist/cli.js not built")

    repo = tmp_path / "nightmare repo (v1)"
    (repo / "src").mkdir(parents=True)
    (repo / "src" / "good.ts").write_text(
        "export function hello(x: number) { return x + 1; }\n", encoding="utf-8"
    )
    (repo / "src" / "binary.js").write_bytes(
        b"\x80\xff\xfe\x00export const x = 1;\n" * 40
    )
    os.symlink("/nonexistent/missing.ts", repo / "src" / "dangling.ts")
    loop = repo / "src" / "loop"
    loop.mkdir()
    os.symlink(loop, loop / "self")
    locked = repo / "src" / "locked"
    locked.mkdir()
    (locked / "secret.ts").write_text("export const SECRET = 1;\n", encoding="utf-8")
    os.chmod(locked, 0o000)
    try:
        r = subprocess.run(
            ["node", str(cli), "--workspace", str(repo)],
            capture_output=True,
            text=True,
            timeout=15,
        )
        assert r.returncode == 0, (
            f"source-lens failed: rc={r.returncode} stderr={r.stderr}"
        )
        payload = json.loads(r.stdout)
        assert payload.get("sourceDataIsUntrusted") is True
    finally:
        os.chmod(locked, 0o755)
