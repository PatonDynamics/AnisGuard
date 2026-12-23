"""Tests for Seam 2 live behavioral capture, PreCompact flush, HeLa pruning, and PDGD."""

from __future__ import annotations

import json
import subprocess
import sys
import time
from pathlib import Path

import unified_learning
from anisguard.core import hela_graph

ROOT = Path(__file__).resolve().parents[1]


def test_hook_capture_post_tool_use_and_precompact_nonblocking_and_secret_scrubbed(
    tmp_path: Path,
) -> None:
    repo = tmp_path / "demo-repo"
    (repo / ".agents" / "memory").mkdir(parents=True)
    (repo / ".agents" / "working").mkdir(parents=True)
    src = repo / "app.py"
    src.write_text("def run():\n    return 1\n", encoding="utf-8")
    helper = repo / "helper.py"
    helper.write_text("def help_me():\n    return 2\n", encoding="utf-8")

    # Seed last-rank-features-v1.json so PostToolUse triggers real PDGD rank confirmation
    (repo / ".agents" / "working" / "last-rank-features-v1.json").write_text(
        json.dumps(
            {
                "items": [
                    {
                        "path": "app.py",
                        "features": [0.9, 0.2, 0.4, 0.5, 0.1, 0.8, 0.2, 0.0],
                    },
                    {
                        "path": "helper.py",
                        "features": [0.4, 0.1, 0.2, 0.1, 0.0, 0.5, 0.1, 0.0],
                    },
                ]
            }
        ),
        encoding="utf-8",
    )

    env = {
        k: v
        for k, v in __import__("os").environ.items()
        if k
        not in {
            "PYTEST_CURRENT_TEST",
            "ANISGUARD_OBSERVER_MODE",
            "ANISGUARD_CONNECTED_SCOPE_READ_ONLY",
        }
    }
    env["ANISGUARD_GLOBAL_PDGD_PATH"] = str(tmp_path / "isolated_global_prior.json")
    env["PYTHONPATH"] = str(ROOT)
    t0 = time.perf_counter()
    p1 = subprocess.run(
        [
            sys.executable,
            str(ROOT / "scripts" / "hook_capture.py"),
            "--event",
            "PostToolUse",
            "--host",
            "codex",
            "--repo",
            str(repo),
        ],
        input=json.dumps(
            {
                "session_id": "cap-test-1",
                "tool_name": "edit_file",
                "tool_input": {
                    "Path": str(src),
                    "command": "curl -H 'Authorization: Bearer sk-secret1234567890abcdef'",
                },
            }
        ),
        capture_output=True,
        text=True,
        env=env,
        check=False,
    )
    elapsed_ms = (time.perf_counter() - t0) * 1000.0
    assert p1.returncode == 0
    assert elapsed_ms < 2000.0
    out1 = json.loads(p1.stdout)
    assert out1.get("continue") is True

    obs_path = repo / ".agents" / "working" / "hook-observations-v1.jsonl"
    assert obs_path.is_file()
    raw_obs = obs_path.read_text(encoding="utf-8")
    assert "app.py" in raw_obs
    assert "sk-secret1234567890abcdef" not in raw_obs
    assert "[REDACTED]" in raw_obs

    # Verify PDGD updated on rank-0 confirmation
    ul = unified_learning.load_state(repo)
    assert ul["pdgd_updates"] >= 1

    # Verify compiled tier circuit updated
    assert (repo / ".agents" / "working" / "compiled-tier-circuit-v1.json").is_file()

    # Run PreCompact flush and verify non-blocking snapshot + work_journal.md
    p2 = subprocess.run(
        [
            sys.executable,
            str(ROOT / "scripts" / "hook_capture.py"),
            "--event",
            "PreCompact",
            "--host",
            "codex",
            "--repo",
            str(repo),
        ],
        input=json.dumps({"session_id": "cap-test-1"}),
        capture_output=True,
        text=True,
        env=env,
        check=False,
    )
    assert p2.returncode == 0
    out2 = json.loads(p2.stdout)
    assert out2.get("continue") is True
    assert "PreCompact snapshot saved" in out2.get("systemMessage", "")
    assert (repo / ".agents" / "working" / "precompact-snapshot-v1.json").is_file()
    journal_text = (repo / ".agents" / "memory" / "work_journal.md").read_text(
        encoding="utf-8"
    )
    assert "PreCompact/codex" in journal_text
    assert "app.py" in journal_text


def test_hela_prune_ghosts_and_reinforce_coedits(tmp_path: Path) -> None:
    repo = tmp_path / "hela-repo"
    (repo / ".agents" / "memory").mkdir(parents=True)
    live_a = repo / "alpha.py"
    live_b = repo / "beta.py"
    live_a.write_text("x = 1\n" * 10, encoding="utf-8")
    live_b.write_text("y = 2\n" * 10, encoding="utf-8")
    ghost = repo / "deleted_ghost.py"

    state_file = repo / ".agents" / "anisguard-hela-state-v2.txt"
    state_file.write_text(
        "\n".join(
            [
                "ANISGUARD_HELA_STATE_V2",
                "retrievals 5",
                "nodes 2",
                f"node node-1111111111111111 {live_a.resolve().as_posix().encode().hex()} 1 repository_evidence 100 100 1 1 0",
                f"node node-2222222222222222 {ghost.resolve().as_posix().encode().hex()} 1 repository_evidence 100 100 1 1 0",
                "edges 1",
                "edge node-1111111111111111 node-2222222222222222 0.5 1 1 1",
                "accesses 2",
                "access node-1111111111111111 1",
                "access node-2222222222222222 1",
                "events 0",
            ]
        )
        + "\n",
        encoding="utf-8",
    )

    res = hela_graph.prune_and_backfill_hela_state(repo, backfill_git_commits=0)
    assert res["status"] == "ok"
    assert res["pruned_missing"] == 1
    assert res["after_nodes"] == 1
    assert res["after_edges"] == 0

    re_res = hela_graph.reinforce_coedit_files(repo, ["alpha.py", "beta.py"])
    assert re_res["status"] == "ok"
    assert re_res["updated_edges"] == 1
    raw = state_file.read_text(encoding="utf-8")
    assert "edges 1" in raw
    assert "deleted_ghost" not in raw


def test_claude_code_precompact_prints_plain_summary_instructions(tmp_path: Path):
    """Claude Code treats PreCompact stdout as summary instructions, not JSON."""
    memory = tmp_path / ".agents" / "memory"
    memory.mkdir(parents=True)
    (memory / "episodic_memory.md").write_text(
        "### Episode 2026-12-23T00:00:00Z\n- Open-micro-threads: seal the runtime\n",
        encoding="utf-8",
    )
    script = Path(__file__).resolve().parents[1] / "scripts" / "hook_capture.py"

    def run(host: str, event: str) -> str:
        return subprocess.run(
            [sys.executable, str(script), "--event", event]
            + ["--host", host, "--repo", str(tmp_path)],
            input=json.dumps({"session_id": "s1", "hook_event_name": event}),
            capture_output=True,
            text=True,
            check=True,
            timeout=30,
        ).stdout

    text = run("claude_code", "PreCompact")
    assert not text.lstrip().startswith("{")
    assert "snapshot saved" in text
    assert "Open threads: seal the runtime" in text
    assert len(text) < 10_000
    assert json.loads(run("claude_code", "Stop"))["continue"] is True
    assert "systemMessage" in json.loads(run("codex", "PreCompact"))
