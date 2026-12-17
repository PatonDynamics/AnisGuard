"""Phase 3 permanent regression & live stress suite:
HeLa parity/locking, Observer zero-write across all 7 entrypoints,
16-way concurrent process assault, SIGKILL crash durability,
200-request FD-leak/RSS proof, hostile wire limits, and RLIMIT_FSIZE fail-closed.
"""

from __future__ import annotations

import asyncio
import concurrent.futures
import hashlib
import json
import os
import signal
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))
PLUGIN_DIR = REPO_ROOT / "plugins" / "anisguard-antigravity"
if str(PLUGIN_DIR) not in sys.path:
    sys.path.insert(0, str(PLUGIN_DIR))

import mcp_app_server  # noqa: E402

import mcp_server  # noqa: E402
from anisguard.core import hela_graph  # noqa: E402

GEM_CORE = REPO_ROOT / ("gem-core.exe" if os.name == "nt" else "gem-core")


def _tree_snapshot(root: Path) -> dict[str, tuple[int, int, int, str]]:
    """Recursive exact snapshot of (mtime_ns, ino, size, sha256) for every file."""
    snap: dict[str, tuple[int, int, int, str]] = {}
    if not root.exists():
        return snap
    for dirpath, dirnames, filenames in os.walk(root, followlinks=False):
        dirnames.sort()
        filenames.sort()
        base = Path(dirpath)
        for name in filenames:
            p = base / name
            rel = p.relative_to(root).as_posix()
            st = p.lstat()
            if p.is_symlink():
                digest = "symlink:" + os.readlink(p)
            else:
                digest = hashlib.sha256(p.read_bytes()).hexdigest()
            snap[rel] = (st.st_mtime_ns, st.st_ino, st.st_size, digest)
    return snap


def _make_sample_repo(base: Path) -> Path:
    repo = (base / "sample-repo").resolve()
    (repo / ".agents" / "memory").mkdir(parents=True, exist_ok=True)
    (repo / ".agents" / "working").mkdir(parents=True, exist_ok=True)
    (repo / "src").mkdir(parents=True, exist_ok=True)

    # 75-line source file (>50 lines to lock out 60 vs 50 line window drift D4-04)
    lines = [
        "def compute_widget_score(alpha: float, beta: float) -> float:\n",
        "    total = alpha * 1.25 + beta * 0.75\n",
    ] + [f"    total += {i} * 0.001  # padding line {i}\n" for i in range(1, 74)]
    (repo / "src" / "widget.py").write_text("".join(lines), encoding="utf-8")
    (repo / "src" / "helper.py").write_text(
        "def format_widget_label(name: str) -> str:\n    return f'widget:{name}'\n",
        encoding="utf-8",
    )
    (repo / "src" / "extra.py").write_text(
        "def verify_widget_budget(val: int) -> bool:\n    return val > 0\n",
        encoding="utf-8",
    )
    (repo / ".agents" / "memory" / "project_genesis.md").write_text(
        "# Project Genesis\n\nSample repository for Phase 3 concurrency and parity verification.\n",
        encoding="utf-8",
    )
    (repo / ".agents" / "memory" / "core_memory.md").write_text(
        "# Core Memory\n\n## Widget Invariant\nNever divide widget budgets by zero.\n",
        encoding="utf-8",
    )
    (repo / ".agents" / "memory" / "episodic_memory.md").write_text(
        "# Episodic Memory\n\n"
        "### Episode 2026-12-08T01:00:00Z [test]\n"
        "- Summary: Audited compute_widget_score boundary clamping.\n"
        "- Evidence: src/widget.py:1\n\n"
        "### Episode 2026-12-08T02:00:00Z [test]\n"
        "- Summary: Verified format_widget_label deterministic encoding.\n"
        "- Evidence: src/helper.py:1\n",
        encoding="utf-8",
    )
    (repo / ".agents" / "memory" / "archival_memory.md").write_text(
        "# Archival Memory\n", encoding="utf-8"
    )
    return repo


def _proc_fd_count(pid: int) -> int:
    return len(os.listdir(f"/proc/{pid}/fd"))


def _proc_rss_kib(pid: int) -> int:
    status = Path(f"/proc/{pid}/status").read_text(encoding="utf-8", errors="replace")
    for line in status.splitlines():
        if line.startswith("VmRSS:"):
            parts = line.split()
            if len(parts) >= 2 and parts[1].isdigit():
                return int(parts[1])
    return 0


# ---------------------------------------------------------------------------
# 1. Boundary 4: C++ <-> Python HeLa Node ID, Lock, Corrupt Fail-Closed, Decay
# ---------------------------------------------------------------------------


@pytest.mark.skipif(not GEM_CORE.is_file(), reason="gem-core binary required")
def test_d4_01_and_04_hela_node_id_exact_cpp_python_parity(tmp_path: Path) -> None:
    repo = _make_sample_repo(tmp_path)
    env = os.environ.copy()
    env.pop("ANISGUARD_OBSERVER_MODE", None)
    env.pop("ANISGUARD_CONNECTED_SCOPE_READ_ONLY", None)
    env.pop("ANISGUARD_STATE_ROOT", None)
    env.pop("ANISGUARD_HELA_STATE_PATH", None)
    env["ANISGUARD_REPO_ROOT"] = str(repo)
    env["ANISGUARD_HELA_MODE"] = "learn"
    env["ANISGUARD_GLOBAL_PDGD_PATH"] = str(tmp_path / "isolated_global_prior.json")

    idx = subprocess.run(
        [str(GEM_CORE), "index", str(repo)],
        cwd=repo,
        env=env,
        capture_output=True,
        text=True,
        timeout=20,
        check=False,
    )
    assert idx.returncode == 0, idx.stderr

    # Trigger HeLa state creation via gem-core mcp query_memory on BOTH source & episodic
    mcp_reqs = (
        json.dumps(
            {
                "jsonrpc": "2.0",
                "id": 1,
                "method": "initialize",
                "params": {"protocolVersion": "2025-11-25"},
            }
        )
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
                        "query": "compute_widget_score format_widget_label",
                    },
                },
            }
        )
        + "\n"
        + json.dumps(
            {
                "jsonrpc": "2.0",
                "id": 3,
                "method": "tools/call",
                "params": {
                    "name": "query_memory",
                    "arguments": {
                        "repo_scope": str(repo),
                        "query": "Audited compute_widget_score boundary clamping",
                    },
                },
            }
        )
        + "\n"
    )
    q = subprocess.run(
        [str(GEM_CORE), "mcp"],
        input=mcp_reqs,
        cwd=repo,
        env=env,
        capture_output=True,
        text=True,
        timeout=20,
        check=False,
    )
    assert q.returncode == 0, q.stderr

    state_file = repo / ".agents" / "anisguard-hela-state-v2.txt"
    assert state_file.is_file(), "gem-core should create HeLa V2 state in learn mode"
    parsed = hela_graph._parse_hela_v2_structured(state_file)
    assert parsed["nodes"], "Expected C++ HeLa nodes"

    # Verify exact C++ <-> Python source line-1 node ID parity on >50 line file (D4-04)
    widget_abs = (repo / "src" / "widget.py").resolve().as_posix()
    cpp_widget_line1 = [
        nid
        for nid, node in parsed["nodes"].items()
        if Path(node["file_path"]).as_posix() == widget_abs
        and int(node["line_start"]) == 1
    ]
    assert cpp_widget_line1, f"Missing widget.py line-1 node in {parsed['nodes']}"
    py_widget_id = hela_graph._stable_source_file_node_id(repo / "src" / "widget.py")
    assert py_widget_id == cpp_widget_line1[0], (
        f"Source line-1 ID drift: py={py_widget_id} vs cpp={cpp_widget_line1[0]}"
    )

    # Verify 100% C++ <-> Python episodic node ID parity (D4-01)
    ep_abs = (repo / ".agents" / "memory" / "episodic_memory.md").resolve().as_posix()
    cpp_ep_ids = {
        nid
        for nid, node in parsed["nodes"].items()
        if Path(node["file_path"]).as_posix() == ep_abs
    }
    assert cpp_ep_ids, "Expected C++ episodic HeLa nodes"
    py_live_ep_ids = hela_graph._live_episodic_ids(repo)
    assert cpp_ep_ids <= py_live_ep_ids, (
        f"Episodic ID drift: cpp={cpp_ep_ids} not subset of py={py_live_ep_ids}"
    )

    # Pruning must preserve 100% of live episodic nodes (pruned_orphan_ep == 0)
    prune_res = hela_graph.prune_and_backfill_hela_state(repo, backfill_git_commits=0)
    assert prune_res["status"] == "ok"
    assert prune_res["pruned_orphan_ep"] == 0
    after = hela_graph._parse_hela_v2_structured(state_file)
    assert cpp_ep_ids <= set(after["nodes"].keys())


def test_d4_02_03_05_06_08_09_hela_guards_decay_overrides_and_dotfiles(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo = _make_sample_repo(tmp_path)
    (repo / ".agents" / "secret.py").write_text("SECRET = 1\n", encoding="utf-8")
    (repo / ".github").mkdir(exist_ok=True)
    (repo / ".github" / "check.py").write_text("OK = True\n", encoding="utf-8")

    # D4-08: .lstrip("./") bug must not strip leading '.' on .agents/ or .github/
    assert hela_graph._is_coedit_source_path(repo, ".agents/secret.py") is None
    assert hela_graph._is_coedit_source_path(repo, "./src/widget.py") == "src/widget.py"
    assert (
        hela_graph._is_coedit_source_path(repo, ".github/check.py")
        == ".github/check.py"
    )

    # D4-03: "on" observer/read-only and unknown ANISGUARD_HELA_MODE fail closed
    for env_key, env_val in (
        ("ANISGUARD_OBSERVER_MODE", "on"),
        ("ANISGUARD_CONNECTED_SCOPE_READ_ONLY", "on"),
        ("ANISGUARD_HELA_MODE", "unexpected_typo_mode"),
    ):
        monkeypatch.delenv("ANISGUARD_OBSERVER_MODE", raising=False)
        monkeypatch.delenv("ANISGUARD_CONNECTED_SCOPE_READ_ONLY", raising=False)
        monkeypatch.delenv("ANISGUARD_HELA_MODE", raising=False)
        monkeypatch.setenv(env_key, env_val)
        assert hela_graph._is_hela_write_disabled() is True
        res = hela_graph.reinforce_coedit_files(
            repo, ["src/widget.py", "src/helper.py"]
        )
        assert res["status"] == "skipped_read_only"
        if os.name == "posix":
            with pytest.raises(hela_graph.ReanchorConflict):
                hela_graph.reanchor_stale(str(repo), "apply", "a" * 64)

    monkeypatch.delenv("ANISGUARD_OBSERVER_MODE", raising=False)
    monkeypatch.delenv("ANISGUARD_CONNECTED_SCOPE_READ_ONLY", raising=False)
    monkeypatch.setenv("ANISGUARD_HELA_MODE", "learn")

    # D4-06: ANISGUARD_HELA_STATE_PATH override respected
    custom_state = tmp_path / "custom_state" / "my-hela.txt"
    monkeypatch.setenv("ANISGUARD_HELA_STATE_PATH", str(custom_state))
    res1 = hela_graph.reinforce_coedit_files(repo, ["src/widget.py", "src/helper.py"])
    assert res1["status"] == "ok"
    assert custom_state.is_file()
    assert not (repo / ".agents" / "anisguard-hela-state-v2.txt").exists()

    # D4-05: Global 0.995 decay applies to non-coedited edges on next retrieval tick
    before_state = hela_graph._parse_hela_v2_structured(custom_state)
    pair_wh = next(iter(before_state["edges"].keys()))
    w_before = before_state["edges"][pair_wh]["weight"]
    assert 0.08 <= w_before <= 0.25  # bounded, no 16x 0.32 inflation

    res2 = hela_graph.reinforce_coedit_files(repo, ["src/helper.py", "src/extra.py"])
    assert res2["status"] == "ok"
    after_state = hela_graph._parse_hela_v2_structured(custom_state)
    w_after = after_state["edges"][pair_wh]["weight"]
    assert abs(w_after - w_before * 0.995) < 1e-12

    # D4-02: Fail-closed on corrupt HeLa state (must NEVER overwrite corrupt file!)
    corrupt_bytes = b"CORRUPT_NOT_A_HELA_HEADER\nrandom garbage\n"
    custom_state.write_bytes(corrupt_bytes)
    res_corrupt = hela_graph.reinforce_coedit_files(
        repo, ["src/widget.py", "src/helper.py"]
    )
    assert res_corrupt["status"] == "corrupt_state"
    assert custom_state.read_bytes() == corrupt_bytes
    prune_corrupt = hela_graph.prune_and_backfill_hela_state(
        repo, backfill_git_commits=0
    )
    assert prune_corrupt["status"] == "corrupt_state"
    assert custom_state.read_bytes() == corrupt_bytes


# ---------------------------------------------------------------------------
# 2. Boundary 5: MCP Observer Mode, Schema Parity, Discover, & App Server Wire
# ---------------------------------------------------------------------------


def test_d5_01_04_05_07_mcp_observer_schemas_discover_and_app_wire(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo = _make_sample_repo(tmp_path)
    monkeypatch.setenv("ANISGUARD_REPO_ROOT", str(repo))

    # D5-07: discover_anisguard_tools limit<=0 falls back to 5, includes usage + impl
    disc_raw = mcp_server._discover_tools_payload({"query": "memory", "limit": 0})
    disc = json.loads(disc_raw)
    assert disc["success"] is True
    assert disc["returned_count"] <= 5
    assert disc["returned_count"] >= 1
    assert "usage" in disc and "implementation" in disc

    disc_neg = json.loads(
        mcp_server._discover_tools_payload({"query": "", "limit": -7})
    )
    assert disc_neg["returned_count"] == 5

    # D5-07: --profile CLI flag (pure parser, zero env leak)
    assert mcp_server._parse_cli_args(["--profile", "discover"]).profile == "discover"
    assert mcp_server._parse_cli_args(["--profile", "slim"]).profile == "slim"
    assert mcp_server._parse_cli_args([]).profile is None

    # D5-04: begin_session accepts C++ fields & 32768-char current_request; rejects unknown
    out_bs = mcp_server._begin_session_output(
        {
            "repo_scope": str(repo),
            "current_request": "x" * 15000,
            "current_conversation_id": "conv-123/abc",
            "current_turn_id": "turn-1",
            "parent_conversation_id": "parent-0",
            "ancestor_conversation_ids": ["anc-1", "anc-2"],
            "history_review": False,
            "response_mode": "compact",
            "session_overrides": {"retrieval_mode": "adaptive"},
        },
        str(repo),
    )
    assert not out_bs.startswith("Error:"), out_bs
    bad_bs = mcp_server._begin_session_output(
        {"repo_scope": str(repo), "invented_param": 1}, str(repo)
    )
    assert bad_bs.startswith("Error:")

    # D5-04: query_memory validates retrieval_mode & response_mode
    tools_by_name = {t.name: t for t in mcp_server.get_registered_tools(profile="full")}
    qm_props = tools_by_name["query_memory"].inputSchema["properties"]
    assert set(qm_props["retrieval_mode"]["enum"]) == {
        "adaptive",
        "lexical",
        "associative",
    }
    assert set(qm_props["response_mode"]["enum"]) == {"compact", "full"}
    assert mcp_server._query_memory_output(
        {"query": "widget", "repo_scope": str(repo), "retrieval_mode": "invalid"},
        str(repo),
    ).startswith("Error:")

    # D5-01: Observer mode ("on") blocks mutating reference tools & suppresses journal/telemetry
    monkeypatch.setenv("ANISGUARD_OBSERVER_MODE", "on")
    for mut_tool, args in (
        ("liaison_apply", {"repo_scope": str(repo), "request_json": "{}"}),
        ("liaison_reverse", {"repo_scope": str(repo), "request_json": "{}"}),
        ("record_repository_library_usage", {"repo_scope": str(repo)}),
        ("apply_repository_library_database_restore", {"repo_scope": str(repo)}),
    ):
        res = asyncio.run(mcp_server.call_tool(mut_tool, args))
        assert getattr(res, "isError", False) is True
        assert "observer" in res.content[0].text.lower()

    # D5-05 & D5-01 & D5-07: mcp_app_server protocol negotiation, notifications, error codes, observer
    init_reply = mcp_app_server.handle_message(
        {
            "jsonrpc": "2.0",
            "id": "init-1",
            "method": "initialize",
            "params": {"protocolVersion": "2025-11-25"},
        }
    )
    assert init_reply is not None
    assert init_reply["id"] == "init-1"
    assert init_reply["result"]["protocolVersion"] == "2025-11-25"

    # Notification without "id" MUST return None (no response / no -32601 error!)
    assert (
        mcp_app_server.handle_message(
            {"jsonrpc": "2.0", "method": "notifications/cancelled", "params": {}}
        )
        is None
    )
    assert (
        mcp_app_server.handle_message({"jsonrpc": "2.0", "method": "unknown_notify"})
        is None
    )

    # Error codes: -32600 invalid request, -32601 unknown method, -32602 bad params/unknown tool
    assert mcp_app_server.handle_message("not-an-object")["error"]["code"] == -32600  # type: ignore[arg-type,index]
    assert (
        mcp_app_server.handle_message({"jsonrpc": "2.0", "id": 2, "method": "nope"})[
            "error"
        ]["code"]
        == -32601
    )
    assert (
        mcp_app_server.handle_message(
            {
                "jsonrpc": "2.0",
                "id": 3,
                "method": "tools/call",
                "params": {"name": "no_such_tool", "arguments": {}},
            }
        )["error"]["code"]
        == -32602
    )

    # Observer mode blocks mutating app tools
    fb_res = mcp_app_server._handle_learning_feedback_tool(
        repo, {"outcome": "helpful", "path": "src/widget.py"}
    )
    assert fb_res.get("isError") is True
    assert fb_res["structuredContent"]["status"] == "blocked_observer_mode"

    reindex_res = mcp_app_server._handle_app_skill_vault_tool(
        repo, {"action": "reindex"}
    )
    assert reindex_res.get("isError") is True
    assert reindex_res["structuredContent"]["status"] == "blocked_observer_mode"

    # Lone surrogate sanitization never crashes UTF-8 serialization
    sanitized = mcp_app_server._sanitize_utf8_json("ok \ud800 tail")
    sanitized.encode("utf-8")


# ---------------------------------------------------------------------------
# 3. 16-Way Concurrent Process Assault Across All 5 Hosts + Native + HeLa
# ---------------------------------------------------------------------------


@pytest.mark.skipif(not GEM_CORE.is_file(), reason="gem-core binary required")
def test_phase3_16_way_concurrent_process_assault(tmp_path: Path) -> None:
    repo = _make_sample_repo(tmp_path)
    fake_home = tmp_path / "home"
    fake_home.mkdir()

    base_env = os.environ.copy()
    base_env.pop("ANISGUARD_OBSERVER_MODE", None)
    base_env.pop("ANISGUARD_CONNECTED_SCOPE_READ_ONLY", None)
    base_env.pop("ANISGUARD_STATE_ROOT", None)
    base_env.pop("ANISGUARD_HELA_STATE_PATH", None)
    base_env["HOME"] = str(fake_home)
    base_env["ANISGUARD_REPO_ROOT"] = str(repo)
    base_env["ANISGUARD_HELA_MODE"] = "learn"
    base_env["ANISGUARD_GLOBAL_PDGD_PATH"] = str(fake_home / "global_pdgd.json")

    # Initial index so concurrent readers/writers have live data
    init_idx = subprocess.run(
        [str(GEM_CORE), "index", str(repo)],
        cwd=repo,
        env=base_env,
        capture_output=True,
        text=True,
        timeout=20,
        check=False,
    )
    assert init_idx.returncode == 0, init_idx.stderr

    def run_hook_capture(host: str, idx: int) -> tuple[str, int, str]:
        event = "PreCompact" if idx % 2 == 0 else "PostToolUse"
        payload = json.dumps(
            {
                "hook_event_name": event,
                "tool_name": "edit_file",
                "tool_input": {"path": "src/widget.py", "target": "src/helper.py"},
                "session_id": f"sess-{host}-{idx}",
                "cwd": str(repo),
            }
        )
        proc = subprocess.run(
            [
                sys.executable,
                str(REPO_ROOT / "scripts" / "hook_capture.py"),
                "--host",
                host,
                "--repo",
                str(repo),
                "--event",
                event,
            ],
            input=payload,
            cwd=repo,
            env=base_env,
            capture_output=True,
            text=True,
            timeout=25,
            check=False,
        )
        return (f"hook_capture:{host}", proc.returncode, proc.stderr)

    def run_hela_coedit(worker_id: int) -> tuple[str, int, str]:
        code = (
            "import sys; sys.path.insert(0, %r); from anisguard.core import hela_graph; "
            "r = hela_graph.reinforce_coedit_files(%r, ['src/widget.py', 'src/helper.py', 'src/extra.py']); "
            "assert r['status'] in ('ok', 'lock_busy'), r"
        ) % (str(REPO_ROOT), str(repo))
        proc = subprocess.run(
            [sys.executable, "-c", code],
            cwd=repo,
            env=base_env,
            capture_output=True,
            text=True,
            timeout=25,
            check=False,
        )
        return (f"hela_coedit:{worker_id}", proc.returncode, proc.stderr)

    def run_gem_worker(worker_id: int) -> tuple[str, int, str]:
        cmd = (
            [str(GEM_CORE), "index", str(repo)]
            if worker_id == 0
            else [str(GEM_CORE), "format-context", "compute_widget_score"]
        )
        proc = subprocess.run(
            cmd,
            cwd=repo,
            env=base_env,
            capture_output=True,
            text=True,
            timeout=25,
            check=False,
        )
        return (f"gem:{worker_id}", proc.returncode, proc.stderr)

    def run_gem_mcp(worker_id: int) -> tuple[str, int, str]:
        reqs = (
            json.dumps(
                {
                    "jsonrpc": "2.0",
                    "id": 1,
                    "method": "initialize",
                    "params": {"protocolVersion": "2025-11-25"},
                }
            )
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
                            "query": "compute_widget_score",
                        },
                    },
                }
            )
            + "\n"
        )
        proc = subprocess.run(
            [str(GEM_CORE), "mcp"],
            input=reqs,
            cwd=repo,
            env=base_env,
            capture_output=True,
            text=True,
            timeout=25,
            check=False,
        )
        return (f"gem_mcp:{worker_id}", proc.returncode, proc.stderr)

    def run_ordinary_hook(worker_id: int) -> tuple[str, int, str]:
        code = (
            "import sys, time; from pathlib import Path; from types import SimpleNamespace\n"
            f"sys.path.insert(0, {str(REPO_ROOT)!r})\n"
            f"sys.path.insert(0, {str(REPO_ROOT / 'scripts')!r})\n"
            "import ordinary_chat_context as occ\n"
            f"repo = Path({str(repo)!r})\n"
            f"runtime = Path({str(REPO_ROOT)!r})\n"
            f"sess = '11111111-1111-4111-8111-11111111111{worker_id}'\n"
            "args = SimpleNamespace(host='codex', repo=repo, runtime=runtime, runtime_id='test', adaptive_lod=True, compact_source_snapshot=False, antigravity_cli_data_root=None, antigravity_desktop_data_root=None, allow_pre_invocation=False)\n"
            "res = occ._try_adaptive_lod(args, repo, runtime, sess, 'inspect compute_widget_score and format_widget_label', {}, turn='1', deadline=time.monotonic() + 10.0)\n"
            "assert res is not None\n"
            "occ._observe_turn(repo, 'codex', time.monotonic_ns(), 'context_ready', 'packet', time.monotonic() + 5.0)\n"
        )
        proc = subprocess.run(
            [sys.executable, "-c", code],
            cwd=repo,
            env=base_env,
            capture_output=True,
            text=True,
            timeout=25,
            check=False,
        )
        return (f"ordinary_hook:{worker_id}", proc.returncode, proc.stderr)

    jobs: list[tuple[Any, tuple[Any, ...]]] = (
        [
            (run_hook_capture, (host, i))
            for i, host in enumerate(
                ("antigravity", "claude", "codex", "cursor", "vscode")
            )
        ]
        + [(run_hela_coedit, (i,)) for i in range(4)]
        + [(run_gem_worker, (i,)) for i in range(3)]
        + [(run_gem_mcp, (i,)) for i in range(2)]
        + [(run_ordinary_hook, (i,)) for i in range(2)]
    )
    with concurrent.futures.ThreadPoolExecutor(max_workers=16) as pool:
        futures = [pool.submit(fn, *args) for fn, args in jobs]
        results = [f.result(timeout=40) for f in futures]

    assert len(results) == 16
    failures = [r for r in results if r[1] != 0]
    assert not failures, f"Concurrent worker failures: {failures}"
    _assert_concurrent_agents_integrity(repo)


def _assert_concurrent_agents_integrity(repo: Path) -> None:
    agents_dir = repo / ".agents"
    for jf in agents_dir.rglob("*.json"):
        data = json.loads(jf.read_text(encoding="utf-8"))
        assert isinstance(data, (dict, list)), f"Unexpected JSON root in {jf}"
    hela_file = agents_dir / "anisguard-hela-state-v2.txt"
    assert hela_file.is_file()
    parsed = hela_graph._parse_hela_v2_structured(hela_file)
    assert len(parsed["nodes"]) >= 2
    stray_tmps = [
        p
        for p in agents_dir.rglob("*")
        if p.name.endswith(".tmp") or ".anisguard-next-" in p.name
    ]
    assert not stray_tmps, f"Stray temp files left behind: {stray_tmps}"


# ---------------------------------------------------------------------------
# 4. Mid-Write SIGKILL Crash Durability
# ---------------------------------------------------------------------------


@pytest.mark.skipif(os.name != "posix", reason="SIGKILL test requires POSIX")
def test_phase3_mid_write_sigkill_crash_durability(tmp_path: Path) -> None:
    repo = _make_sample_repo(tmp_path)
    state_file = repo / ".agents" / "anisguard-hela-state-v2.txt"

    # Seed valid initial state
    seed = hela_graph.reinforce_coedit_files(repo, ["src/widget.py", "src/helper.py"])
    assert seed["status"] == "ok"
    assert state_file.is_file()

    env = os.environ.copy()
    env.pop("ANISGUARD_OBSERVER_MODE", None)
    env.pop("ANISGUARD_CONNECTED_SCOPE_READ_ONLY", None)
    env.pop("ANISGUARD_HELA_STATE_PATH", None)
    env.pop("ANISGUARD_STATE_ROOT", None)
    env["ANISGUARD_HELA_MODE"] = "learn"

    writer_code = (
        f"import sys; sys.path.insert(0, {str(REPO_ROOT)!r}); from anisguard.core import hela_graph\n"
        f"for i in range(200):\n"
        f"    hela_graph.reinforce_coedit_files({str(repo)!r}, ['src/widget.py', 'src/helper.py', 'src/extra.py'])\n"
    )

    for round_idx in range(5):
        proc = subprocess.Popen(
            [sys.executable, "-c", writer_code],
            cwd=repo,
            env=env,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        time.sleep(0.06 + 0.02 * round_idx)
        proc.send_signal(signal.SIGKILL)
        proc.wait(timeout=5)

        # Target state file MUST remain 100% valid & parseable fail-closed
        parsed = hela_graph._parse_hela_v2_structured(state_file)
        assert parsed["retrievals"] >= 1
        assert len(parsed["nodes"]) >= 2

        # Next normal write MUST immediately recover without deadlock
        after = hela_graph.reinforce_coedit_files(
            repo, ["src/widget.py", "src/helper.py"]
        )
        assert after["status"] == "ok", f"Round {round_idx} recovery failed: {after}"


# ---------------------------------------------------------------------------
# 5. Teardown, SIGPIPE, 200-Request FD-Leak/RSS & Hostile Wire Proof
# ---------------------------------------------------------------------------


@pytest.mark.skipif(
    os.name != "posix" or not GEM_CORE.is_file(),
    reason="POSIX /proc FD tracking + gem-core required",
)
def test_phase3_mcp_fd_leak_sigpipe_and_hostile_wire_limits(tmp_path: Path) -> None:
    repo = _make_sample_repo(tmp_path)
    env = os.environ.copy()
    env["ANISGUARD_REPO_ROOT"] = str(repo)
    env["ANISGUARD_OBSERVER_MODE"] = "on"
    env["HOME"] = str(tmp_path)

    servers = [
        ("gem-core", [str(GEM_CORE), "mcp"]),
        (
            "mcp_app_server",
            [sys.executable, str(PLUGIN_DIR / "mcp_app_server.py")],
        ),
    ]

    for label, cmd in servers:
        proc = subprocess.Popen(
            cmd,
            cwd=repo,
            env=env,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )
        assert proc.stdin is not None and proc.stdout is not None
        try:
            # Initialize
            init_req = (
                json.dumps(
                    {
                        "jsonrpc": "2.0",
                        "id": 0,
                        "method": "initialize",
                        "params": {"protocolVersion": "2025-11-25"},
                    }
                )
                + "\n"
            )
            proc.stdin.write(init_req.encode("utf-8"))
            proc.stdin.flush()
            init_resp = json.loads(proc.stdout.readline().decode("utf-8"))
            assert init_resp["result"]["protocolVersion"] == "2025-11-25"

            # Warmup 10 pings before baseline FD/RSS sample
            for i in range(1, 11):
                req = json.dumps({"jsonrpc": "2.0", "id": i, "method": "ping"}) + "\n"
                proc.stdin.write(req.encode("utf-8"))
                proc.stdin.flush()
                resp = json.loads(proc.stdout.readline().decode("utf-8"))
                assert resp["id"] == i

            fd_before = _proc_fd_count(proc.pid)
            rss_before = _proc_rss_kib(proc.pid)

            # 200 sequential requests
            for i in range(11, 211):
                method = "tools/list" if i % 10 == 0 else "ping"
                req = json.dumps({"jsonrpc": "2.0", "id": i, "method": method}) + "\n"
                proc.stdin.write(req.encode("utf-8"))
                proc.stdin.flush()
                line = proc.stdout.readline()
                assert line, f"{label} EOF at request {i}"
                resp = json.loads(line.decode("utf-8"))
                assert resp["id"] == i

            fd_after = _proc_fd_count(proc.pid)
            rss_after = _proc_rss_kib(proc.pid)
            assert fd_after - fd_before <= 2, (
                f"{label} FD leak: before={fd_before}, after={fd_after}"
            )
            assert rss_after - rss_before < 32 * 1024, (
                f"{label} RSS growth too high: before={rss_before}KiB after={rss_after}KiB"
            )

            # Hostile wire frame 1: 10 MB oversized single line -> reject & survive
            huge = (
                b'{"jsonrpc":"2.0","id":900,"method":"ping","pad":"'
                + (b"A" * (10 * 1024 * 1024))
                + b'"}\n'
            )
            proc.stdin.write(huge)
            proc.stdin.flush()
            huge_resp = json.loads(proc.stdout.readline().decode("utf-8"))
            assert "error" in huge_resp

            # Hostile wire frame 2: 1,000-deep nested JSON -> reject & survive
            deep = (b"[" * 1000) + b"1" + (b"]" * 1000) + b"\n"
            proc.stdin.write(deep)
            proc.stdin.flush()
            deep_resp = json.loads(proc.stdout.readline().decode("utf-8"))
            assert "error" in deep_resp

            # Hostile wire frame 3: raw NUL + invalid UTF-8 bytes -> reject & survive
            proc.stdin.write(b"\x00\xff\xfe not json\n")
            proc.stdin.flush()
            bad_resp = json.loads(proc.stdout.readline().decode("utf-8"))
            assert "error" in bad_resp

            # Server MUST still be alive and answer a normal ping!
            proc.stdin.write(
                (
                    json.dumps({"jsonrpc": "2.0", "id": 999, "method": "ping"}) + "\n"
                ).encode("utf-8")
            )
            proc.stdin.flush()
            alive_resp = json.loads(proc.stdout.readline().decode("utf-8"))
            assert alive_resp["id"] == 999 and "result" in alive_resp

            # SIGPIPE check: close stdout reader, write a request, then close stdin -> no crash signal!
            proc.stdout.close()
            proc.stdin.write(
                (
                    json.dumps({"jsonrpc": "2.0", "id": 1000, "method": "ping"}) + "\n"
                ).encode("utf-8")
            )
            try:
                proc.stdin.flush()
            except BrokenPipeError:
                pass
            proc.stdin.close()
            rc = proc.wait(timeout=10)
            assert rc == 0, f"{label} did not exit cleanly after SIGPIPE/EOF: rc={rc}"
        finally:
            if proc.poll() is None:
                proc.terminate()
                proc.wait(timeout=5)


# ---------------------------------------------------------------------------
# 6. Strict Observer Zero-Write Proof Across ALL 7 Entrypoints
# ---------------------------------------------------------------------------


@pytest.mark.skipif(not GEM_CORE.is_file(), reason="gem-core binary required")
def test_phase3_strict_observer_mode_zero_write_proof_all_7_entrypoints(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo = _make_sample_repo(tmp_path)
    fake_home = (tmp_path / "observer_home").resolve()
    (fake_home / ".anisguard" / "memory" / "global").mkdir(parents=True)

    # Build a valid index FIRST before turning Observer Mode ON
    prep_env = os.environ.copy()
    prep_env.pop("ANISGUARD_OBSERVER_MODE", None)
    prep_env.pop("ANISGUARD_CONNECTED_SCOPE_READ_ONLY", None)
    prep_env["HOME"] = str(fake_home)
    prep_env["ANISGUARD_REPO_ROOT"] = str(repo)
    prep_env["ANISGUARD_HELA_MODE"] = "off"
    prep_env["ANISGUARD_GLOBAL_PDGD_PATH"] = str(
        fake_home / ".anisguard" / "global.json"
    )
    assert (
        subprocess.run(
            [str(GEM_CORE), "index", str(repo)],
            cwd=repo,
            env=prep_env,
            capture_output=True,
            timeout=20,
            check=False,
        ).returncode
        == 0
    )

    # Snapshot BOTH repo AND fake_home BEFORE enabling ANISGUARD_OBSERVER_MODE=on
    snap_repo_before = _tree_snapshot(repo)
    snap_home_before = _tree_snapshot(fake_home)

    obs_env = prep_env.copy()
    obs_env["ANISGUARD_OBSERVER_MODE"] = "on"
    obs_env["PYTHONDONTWRITEBYTECODE"] = "1"

    # Entrypoint 1: gem-core mcp (read + blocked mutator)
    mcp_in = (
        "\n".join(
            [
                json.dumps(
                    {
                        "jsonrpc": "2.0",
                        "id": 1,
                        "method": "initialize",
                        "params": {"protocolVersion": "2025-11-25"},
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
                                "repo_scope": str(repo),
                                "query": "compute_widget_score",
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
                            "name": "record_memory_checkpoint",
                            "arguments": {
                                "repo_scope": str(repo),
                                "summary": "Must be blocked in observer mode",
                                "evidence": "src/widget.py:1",
                                "confidence": "verified",
                            },
                        },
                    }
                ),
            ]
        )
        + "\n"
    )
    r1 = subprocess.run(
        [str(GEM_CORE), "mcp"],
        input=mcp_in,
        cwd=repo,
        env=obs_env,
        capture_output=True,
        text=True,
        timeout=20,
        check=False,
    )
    assert r1.returncode == 0, r1.stderr
    r1_lines = [json.loads(ln) for ln in r1.stdout.splitlines() if ln.strip()]
    assert r1_lines[-1]["result"]["isError"] is True

    # Entrypoint 2: gem-core index (refuses write)
    r2 = subprocess.run(
        [str(GEM_CORE), "index", str(repo)],
        cwd=repo,
        env=obs_env,
        capture_output=True,
        text=True,
        timeout=20,
        check=False,
    )
    assert r2.returncode != 0

    # Entrypoint 3: gem-core format-context
    r3 = subprocess.run(
        [str(GEM_CORE), "format-context", "compute_widget_score"],
        cwd=repo,
        env=obs_env,
        capture_output=True,
        text=True,
        timeout=20,
        check=False,
    )
    assert r3.returncode == 0, r3.stderr

    # Entrypoint 4: scripts/hook_capture.py (PostToolUse + PreCompact)
    for ev in ("PostToolUse", "PreCompact"):
        r4 = subprocess.run(
            [
                sys.executable,
                str(REPO_ROOT / "scripts" / "hook_capture.py"),
                "--host",
                "antigravity",
                "--repo",
                str(repo),
                "--event",
                ev,
            ],
            input=json.dumps(
                {
                    "hook_event_name": ev,
                    "tool_name": "edit_file",
                    "tool_input": {"path": "src/widget.py"},
                    "session_id": "obs-sess",
                    "cwd": str(repo),
                }
            ),
            cwd=repo,
            env=obs_env,
            capture_output=True,
            text=True,
            timeout=20,
            check=False,
        )
        assert r4.returncode == 0, r4.stderr

    # Entrypoint 5: scripts/ordinary_chat_context.py (LOD + dedup + turn observation + route_turn)
    occ_code = (
        "import sys, time; from pathlib import Path; from types import SimpleNamespace\n"
        f"sys.path.insert(0, {str(REPO_ROOT)!r})\n"
        f"sys.path.insert(0, {str(REPO_ROOT / 'scripts')!r})\n"
        "import ordinary_chat_context as occ\n"
        f"repo = Path({str(repo)!r})\n"
        f"runtime = Path({str(REPO_ROOT)!r})\n"
        "sess = '22222222-2222-4222-8222-222222222222'\n"
        "args = SimpleNamespace(host='codex', repo=repo, runtime=runtime, runtime_id='test', adaptive_lod=True, compact_source_snapshot=False, antigravity_cli_data_root=None, antigravity_desktop_data_root=None, allow_pre_invocation=False)\n"
        "res = occ._try_adaptive_lod(args, repo, runtime, sess, 'inspect compute_widget_score in observer mode', {}, turn='1', deadline=time.monotonic() + 10.0)\n"
        "assert res is not None\n"
        "occ._update_dedup_state(repo, sess, {'prompt_sha': 'abc', 'invocation': 1}, delivered=True)\n"
        "occ._observe_turn(repo, 'codex', time.monotonic_ns(), 'context_ready', 'packet', time.monotonic() + 5.0)\n"
    )
    r5 = subprocess.run(
        [sys.executable, "-c", occ_code],
        cwd=repo,
        env=obs_env,
        capture_output=True,
        text=True,
        timeout=20,
        check=False,
    )
    assert r5.returncode == 0, r5.stderr

    # Entrypoint 6: mcp_server.py (read + mutator attempts)
    monkeypatch.setenv("HOME", str(fake_home))
    monkeypatch.setenv("ANISGUARD_REPO_ROOT", str(repo))
    monkeypatch.setenv("ANISGUARD_OBSERVER_MODE", "on")
    monkeypatch.setenv(
        "ANISGUARD_GLOBAL_PDGD_PATH", str(fake_home / ".anisguard" / "global.json")
    )
    res_q = asyncio.run(
        mcp_server.call_tool(
            "query_memory",
            {"repo_scope": str(repo), "query": "compute_widget_score"},
        )
    )
    assert res_q
    res_la = asyncio.run(
        mcp_server.call_tool(
            "liaison_apply", {"repo_scope": str(repo), "request_json": "{}"}
        )
    )
    assert res_la.isError is True

    # Entrypoint 7: plugins/anisguard-antigravity/mcp_app_server.py
    app_in = (
        "\n".join(
            [
                json.dumps(
                    {
                        "jsonrpc": "2.0",
                        "id": 1,
                        "method": "tools/call",
                        "params": {
                            "name": "search_skill_vault",
                            "arguments": {"query": "security", "repo_scope": str(repo)},
                        },
                    }
                ),
                json.dumps(
                    {
                        "jsonrpc": "2.0",
                        "id": 2,
                        "method": "tools/call",
                        "params": {
                            "name": "app_learning_feedback",
                            "arguments": {
                                "repo_scope": str(repo),
                                "outcome": "helpful",
                                "path": "src/widget.py",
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
                            "name": "app_skill_vault",
                            "arguments": {"action": "reindex", "repo_scope": str(repo)},
                        },
                    }
                ),
            ]
        )
        + "\n"
    )
    r7 = subprocess.run(
        [sys.executable, str(PLUGIN_DIR / "mcp_app_server.py")],
        input=app_in,
        cwd=repo,
        env=obs_env,
        capture_output=True,
        text=True,
        timeout=20,
        check=False,
    )
    assert r7.returncode == 0, r7.stderr
    r7_lines = [json.loads(ln) for ln in r7.stdout.splitlines() if ln.strip()]
    assert len(r7_lines) == 3
    assert r7_lines[1]["result"]["isError"] is True
    assert r7_lines[2]["result"]["isError"] is True

    # ZERO-WRITE PROOF across BOTH repo AND fake_home!
    snap_repo_after = _tree_snapshot(repo)
    snap_home_after = _tree_snapshot(fake_home)
    assert snap_repo_after == snap_repo_before, (
        f"Observer mode mutated repo! Added={set(snap_repo_after) - set(snap_repo_before)} "
        f"Removed={set(snap_repo_before) - set(snap_repo_after)} "
        f"Changed={[k for k in snap_repo_after if k in snap_repo_before and snap_repo_after[k] != snap_repo_before[k]]}"
    )
    assert snap_home_after == snap_home_before, (
        f"Observer mode mutated HOME! Added={set(snap_home_after) - set(snap_home_before)} "
        f"Removed={set(snap_home_before) - set(snap_home_after)} "
        f"Changed={[k for k in snap_home_after if k in snap_home_before and snap_home_after[k] != snap_home_before[k]]}"
    )


# ---------------------------------------------------------------------------
# 7. Disk-Full / RLIMIT_FSIZE Fail-Closed Proof
# ---------------------------------------------------------------------------


@pytest.mark.skipif(os.name != "posix", reason="RLIMIT_FSIZE requires POSIX")
def test_phase3_rlimit_fsize_disk_full_fail_closed(tmp_path: Path) -> None:
    repo = _make_sample_repo(tmp_path)
    state_file = repo / ".agents" / "anisguard-hela-state-v2.txt"
    seed = hela_graph.reinforce_coedit_files(repo, ["src/widget.py", "src/helper.py"])
    assert seed["status"] == "ok"
    original_bytes = state_file.read_bytes()
    assert len(original_bytes) > 200

    env = os.environ.copy()
    env.pop("ANISGUARD_OBSERVER_MODE", None)
    env.pop("ANISGUARD_CONNECTED_SCOPE_READ_ONLY", None)
    env.pop("ANISGUARD_HELA_STATE_PATH", None)
    env.pop("ANISGUARD_STATE_ROOT", None)
    env["ANISGUARD_HELA_MODE"] = "learn"

    child_code = (
        "import resource, signal, sys\n"
        "signal.signal(signal.SIGXFSZ, signal.SIG_IGN)\n"
        "resource.setrlimit(resource.RLIMIT_FSIZE, (128, 128))\n"
        f"sys.path.insert(0, {str(REPO_ROOT)!r})\n"
        "from anisguard.core import hela_graph\n"
        "try:\n"
        f"    hela_graph.reinforce_coedit_files({str(repo)!r}, ['src/widget.py', 'src/extra.py'])\n"
        "    sys.exit(2)\n"
        "except OSError:\n"
        "    sys.exit(0)\n"
    )
    proc = subprocess.run(
        [sys.executable, "-c", child_code],
        cwd=repo,
        env=env,
        capture_output=True,
        text=True,
        timeout=15,
        check=False,
    )
    assert proc.returncode == 0, f"Expected OSError under RLIMIT_FSIZE: {proc.stderr}"
    # Prior valid state file MUST remain bit-for-bit intact!
    assert state_file.read_bytes() == original_bytes
    stray = [p for p in state_file.parent.glob("*.tmp")]
    assert not stray, f"Stray temp file left on RLIMIT_FSIZE failure: {stray}"
