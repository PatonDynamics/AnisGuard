"""Focused native binary safety tests for [C1] (observer/read-only telemetry leak) and [C5] (rotation blank-line leak)."""

from __future__ import annotations

import hashlib
import json
import os
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
GEM_CORE = ROOT / "gem-core"


def _tree_snapshot(root: Path) -> dict[str, tuple[str, int, str | None]]:
    snap: dict[str, tuple[str, int, str | None]] = {}
    for path in sorted(root.rglob("*")):
        rel = path.relative_to(root).as_posix()
        if path.is_symlink():
            snap[rel] = ("symlink", 0, os.readlink(path))
        elif path.is_file():
            snap[rel] = (
                "file",
                path.stat().st_size,
                hashlib.sha256(path.read_bytes()).hexdigest(),
            )
        elif path.is_dir():
            snap[rel] = ("dir", 0, None)
    return snap


def _make_repo(root: Path, with_working_dir: bool = False) -> Path:
    (root / ".git").mkdir(parents=True, exist_ok=True)
    (root / ".agents" / "memory").mkdir(parents=True, exist_ok=True)
    (root / ".agents" / "memory" / "core_memory.md").write_text(
        "# Core Memory\n\n- Verified local boundary.\n", encoding="utf-8"
    )
    (root / ".agents" / "memory" / "episodic_memory.md").write_text(
        "# Episodic Memory\n\n## Episodes\n", encoding="utf-8"
    )
    (root / ".agents" / "memory" / "archival_memory.md").write_text(
        "# Archival Memory\n", encoding="utf-8"
    )
    if with_working_dir:
        (root / ".agents" / "working").mkdir(parents=True, exist_ok=True)
    (root / "src").mkdir(parents=True, exist_ok=True)
    (root / "src" / "fuzzy_fallback.hpp").write_text(
        "// Handle typos with fuzzy edit distance calculation.\n"
        "inline int fuzzy_edit_distance(const char* left, const char* right) { return 0; }\n",
        encoding="utf-8",
    )
    (root / "docs").mkdir(parents=True, exist_ok=True)
    (root / "docs" / "notes.md").write_text(
        "# Notes\nKeyword notes mentioning fuzzy edit distance.\n", encoding="utf-8"
    )
    return root


def _base_env(repo: Path) -> dict[str, str]:
    env = {
        "PATH": os.environ.get("PATH", "/usr/bin:/bin"),
        "ANISGUARD_REPO_ROOT": str(repo),
        "ANISGUARD_GLOBAL_PDGD_DISABLE": "1",
        "ANISGUARD_WRITE_RANK_TELEMETRY": "1",
    }
    return env


def _run_mcp(
    repo: Path, messages: list[dict], env: dict[str, str]
) -> tuple[list[dict], str]:
    payload = "".join(json.dumps(msg) + "\n" for msg in messages)
    proc = subprocess.run(
        [str(GEM_CORE), "mcp"],
        cwd=str(repo),
        input=payload,
        capture_output=True,
        text=True,
        env=env,
        timeout=30,
        check=False,
    )
    assert proc.returncode == 0, f"gem-core mcp failed: {proc.stderr}"
    responses = [json.loads(line) for line in proc.stdout.splitlines() if line.strip()]
    return responses, proc.stderr


def _build_index(repo: Path) -> None:
    env = _base_env(repo)
    env["GEM_CORE_INDEX_PATH"] = str(repo / ".agents" / "index.bin")
    env["ANISGUARD_HELA_MODE"] = "off"
    proc = subprocess.run(
        [str(GEM_CORE), "index", str(repo)],
        cwd=str(repo),
        capture_output=True,
        text=True,
        env=env,
        timeout=30,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr


@pytest.mark.skipif(not GEM_CORE.is_file(), reason="gem-core binary not built")
@pytest.mark.parametrize(
    "env_overrides",
    [
        {"ANISGUARD_OBSERVER_MODE": "1"},
        {"ANISGUARD_OBSERVER_MODE": "true"},
        {"ANISGUARD_OBSERVER_MODE": "yes"},
        {"ANISGUARD_OBSERVER_MODE": "on"},
        {"ANISGUARD_OBSERVER_MODE": "TRUE"},
        {"ANISGUARD_HELA_MODE": "read_only"},
        {"ANISGUARD_HELA_MODE": "READ_ONLY"},
        {"ANISGUARD_HELA_MODE": "off"},
        {"ANISGUARD_CONNECTED_SCOPE_READ_ONLY": "1"},
    ],
)
@pytest.mark.parametrize("with_working_dir", [False, True])
def test_c1_observer_and_read_only_modes_create_zero_working_files(
    tmp_path: Path, env_overrides: dict[str, str], with_working_dir: bool
) -> None:
    repo = _make_repo(tmp_path / "repo", with_working_dir=with_working_dir)
    _build_index(repo)
    before = _tree_snapshot(repo)

    env = _base_env(repo)
    env["GEM_CORE_INDEX_PATH"] = str(repo / ".agents" / "index.bin")
    env.update(env_overrides)

    # 1. Direct CLI format-context path
    cli = subprocess.run(
        [
            str(GEM_CORE),
            "format-context",
            "--tier",
            "all",
            "handle typos with fuzzy edit distance",
        ],
        cwd=str(repo),
        capture_output=True,
        text=True,
        env=env,
        timeout=30,
        check=False,
    )
    assert cli.returncode == 0, cli.stderr
    assert "fuzzy_fallback.hpp" in cli.stdout
    assert not (repo / ".agents" / "working" / "last-rank-features-v1.json").exists()
    assert _tree_snapshot(repo) == before

    # 2. MCP query_memory path
    responses, _ = _run_mcp(
        repo,
        [
            {
                "jsonrpc": "2.0",
                "id": 1,
                "method": "initialize",
                "params": {"clientInfo": {"name": "c1-test"}},
            },
            {
                "jsonrpc": "2.0",
                "id": 2,
                "method": "tools/call",
                "params": {
                    "name": "query_memory",
                    "arguments": {
                        "repo_scope": str(repo),
                        "query": "handle typos with fuzzy edit distance",
                        "tier": "all",
                        "retrieval_mode": "adaptive",
                    },
                },
            },
        ],
        env,
    )
    assert len(responses) == 2
    assert "fuzzy_fallback.hpp" in responses[1]["result"]["content"][0]["text"]
    assert not (repo / ".agents" / "working" / "last-rank-features-v1.json").exists()
    is_full_ro = any(
        k in env_overrides
        for k in ("ANISGUARD_OBSERVER_MODE", "ANISGUARD_CONNECTED_SCOPE_READ_ONLY")
    )
    if is_full_ro:
        assert _tree_snapshot(repo) == before
    else:
        # Primary MCP (with ANISGUARD_HELA_MODE=read_only/off) may write only its
        # live-settings-consumers acknowledgement; rank telemetry & HeLa state must not exist.
        after_paths = set(_tree_snapshot(repo))
        added = after_paths - set(before)
        assert all(
            p == ".agents/working"
            or p.startswith(".agents/working/live-settings-consumers")
            for p in added
        ), added
        assert not (
            repo / ".agents" / "working" / "last-rank-features-v1.json"
        ).exists()
        assert not (repo / ".agents" / "anisguard-hela-state-v2.txt").exists()


@pytest.mark.skipif(not GEM_CORE.is_file(), reason="gem-core binary not built")
@pytest.mark.parametrize(
    "env_overrides",
    [
        {"ANISGUARD_OBSERVER_MODE": "1"},
        {"ANISGUARD_OBSERVER_MODE": "true"},
        {"ANISGUARD_HELA_MODE": "read_only"},
    ],
)
def test_c1_existing_telemetry_file_not_overwritten_in_observer_or_readonly(
    tmp_path: Path, env_overrides: dict[str, str]
) -> None:
    repo = _make_repo(tmp_path / "repo_existing", with_working_dir=True)
    _build_index(repo)
    telemetry = repo / ".agents" / "working" / "last-rank-features-v1.json"
    sentinel_bytes = b'{"sentinel":"keep-intact"}\n'
    telemetry.write_bytes(sentinel_bytes)

    env = _base_env(repo)
    env["GEM_CORE_INDEX_PATH"] = str(repo / ".agents" / "index.bin")
    env.update(env_overrides)
    proc = subprocess.run(
        [
            str(GEM_CORE),
            "format-context",
            "--tier",
            "all",
            "handle typos with fuzzy edit distance",
        ],
        cwd=str(repo),
        capture_output=True,
        text=True,
        env=env,
        timeout=30,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr
    assert telemetry.read_bytes() == sentinel_bytes


@pytest.mark.skipif(not GEM_CORE.is_file(), reason="gem-core binary not built")
def test_c1_learn_mode_writes_telemetry_and_refuses_symlinks_with_stderr(
    tmp_path: Path,
) -> None:
    # Baseline: learn mode with existing .agents/working writes telemetry atomically
    repo_ok = _make_repo(tmp_path / "repo_ok", with_working_dir=True)
    _build_index(repo_ok)
    env_ok = _base_env(repo_ok)
    env_ok["GEM_CORE_INDEX_PATH"] = str(repo_ok / ".agents" / "index.bin")
    env_ok["ANISGUARD_HELA_MODE"] = "learn"
    proc_ok = subprocess.run(
        [
            str(GEM_CORE),
            "format-context",
            "--tier",
            "all",
            "handle typos with fuzzy edit distance",
        ],
        cwd=str(repo_ok),
        capture_output=True,
        text=True,
        env=env_ok,
        timeout=30,
        check=False,
    )
    assert proc_ok.returncode == 0, proc_ok.stderr
    telemetry_ok = repo_ok / ".agents" / "working" / "last-rank-features-v1.json"
    assert telemetry_ok.is_file()
    parsed = json.loads(telemetry_ok.read_text(encoding="utf-8"))
    assert parsed["schema_version"] == 1
    assert parsed["items"]

    # Hardening: target symlink must be refused via O_NOFOLLOW/lstat with explicit stderr diagnostic
    repo_sym = _make_repo(tmp_path / "repo_sym", with_working_dir=True)
    _build_index(repo_sym)
    outside = tmp_path / "outside_secret.txt"
    outside.write_text("DO_NOT_OVERWRITE", encoding="utf-8")
    dest_sym = repo_sym / ".agents" / "working" / "last-rank-features-v1.json"
    dest_sym.symlink_to(outside)

    env_sym = _base_env(repo_sym)
    env_sym["GEM_CORE_INDEX_PATH"] = str(repo_sym / ".agents" / "index.bin")
    env_sym["ANISGUARD_HELA_MODE"] = "learn"
    proc_sym = subprocess.run(
        [
            str(GEM_CORE),
            "format-context",
            "--tier",
            "all",
            "handle typos with fuzzy edit distance",
        ],
        cwd=str(repo_sym),
        capture_output=True,
        text=True,
        env=env_sym,
        timeout=30,
        check=False,
    )
    assert proc_sym.returncode == 0
    assert outside.read_text(encoding="utf-8") == "DO_NOT_OVERWRITE"
    assert dest_sym.is_symlink()
    assert "rank telemetry refused" in proc_sym.stderr

    # Hardening: .agents/working directory symlink must be refused with explicit stderr diagnostic
    repo_dir_sym = _make_repo(tmp_path / "repo_dir_sym", with_working_dir=False)
    _build_index(repo_dir_sym)
    outside_dir = tmp_path / "outside_working"
    outside_dir.mkdir()
    (repo_dir_sym / ".agents" / "working").symlink_to(
        outside_dir, target_is_directory=True
    )
    env_dir_sym = _base_env(repo_dir_sym)
    env_dir_sym["GEM_CORE_INDEX_PATH"] = str(repo_dir_sym / ".agents" / "index.bin")
    env_dir_sym["ANISGUARD_HELA_MODE"] = "learn"
    proc_dir_sym = subprocess.run(
        [
            str(GEM_CORE),
            "format-context",
            "--tier",
            "all",
            "handle typos with fuzzy edit distance",
        ],
        cwd=str(repo_dir_sym),
        capture_output=True,
        text=True,
        env=env_dir_sym,
        timeout=30,
        check=False,
    )
    assert proc_dir_sym.returncode == 0
    assert list(outside_dir.iterdir()) == []
    assert "rank telemetry refused" in proc_dir_sym.stderr


@pytest.mark.skipif(not GEM_CORE.is_file(), reason="gem-core binary not built")
def test_c5_consecutive_rotations_leak_zero_blank_lines_and_preserve_chunk_zero(
    tmp_path: Path,
) -> None:
    repo = _make_repo(tmp_path / "repo_rot", with_working_dir=False)
    # Seed Chunk 0 preamble with legacy 71 leaked blank lines plus 12 episodes (next append triggers rotation 1)
    chunk_zero_header = (
        "### Compacted Episodes (auto-summarised by Librarian)\n\n"
        "- Episode 11:: COMPACTED_EPISODE_ANCHOR_TOKEN preserved summary alpha\n"
        "- Episode 12:: preserved summary beta\n"
    )
    leaked_blanks = "\n" * 72
    seed_episodes = []
    for i in range(1, 13):
        seed_episodes.append(
            f"### Episode 2026-10-01T00:00:{i:02d}Z\n"
            f"- Kind: fix\n"
            f"- Summary: Seed checkpoint episode {i:03d}\n"
            f"- Evidence: seed fixture\n"
            f"- Confidence: verified\n"
            f"- Temporal-status: active\n"
            f"- Source: mcp:record_memory_checkpoint\n"
            f"- Observed-at: 2026-10-01T00:00:{i:02d}Z"
        )
    episodic_path = repo / ".agents" / "memory" / "episodic_memory.md"
    episodic_path.write_text(
        chunk_zero_header + leaked_blanks + "\n\n".join(seed_episodes) + "\n",
        encoding="utf-8",
    )

    # Configure tight Saver packet cap (10% -> maxLines=28) so 72 blank lines would have dropped Chunk 0
    (repo / ".agents" / "shield_config.json").write_text(
        json.dumps({"context_limit_percent": 10}), encoding="utf-8"
    )

    env = _base_env(repo)
    env["ANISGUARD_HELA_MODE"] = "off"

    # First verify Chunk 0 is NOT silently dropped by protectedLines > maxLines even before rotation
    pre_query, _ = _run_mcp(
        repo,
        [
            {
                "jsonrpc": "2.0",
                "id": 1,
                "method": "initialize",
                "params": {"clientInfo": {"name": "c5-pre"}},
            },
            {
                "jsonrpc": "2.0",
                "id": 2,
                "method": "tools/call",
                "params": {
                    "name": "query_memory",
                    "arguments": {
                        "repo_scope": str(repo),
                        "query": "COMPACTED_EPISODE_ANCHOR_TOKEN",
                        "tier": "episodic",
                        "retrieval_mode": "lexical",
                    },
                },
            },
        ],
        env,
    )
    pre_text = pre_query[1]["result"]["content"][0]["text"]
    assert "COMPACTED_EPISODE_ANCHOR_TOKEN preserved summary alpha" in pre_text

    # Trigger 16 consecutive rotations: 12 seeded + 80 new checkpoints = 92 total (rotates at 13, 18, ..., 88)
    messages = [
        {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "initialize",
            "params": {"clientInfo": {"name": "c5-rot"}},
        }
    ]
    for idx in range(1, 81):
        messages.append(
            {
                "jsonrpc": "2.0",
                "id": idx + 1,
                "method": "tools/call",
                "params": {
                    "name": "record_memory_checkpoint",
                    "arguments": {
                        "repo_scope": str(repo),
                        "kind": "fix",
                        "summary": f"Sequential rotation checkpoint number {idx:03d}",
                        "evidence": f"verified rotation step {idx:03d}",
                        "confidence": "verified",
                        "next_step": f"proceed to step {idx + 1:03d}",
                    },
                },
            }
        )
    responses, _ = _run_mcp(repo, messages, env)
    assert len(responses) == 81
    for resp in responses[1:]:
        assert resp["result"].get("isError") is not True, resp

    episodic_after = episodic_path.read_text(encoding="utf-8")
    archival_after = (repo / ".agents" / "memory" / "archival_memory.md").read_text(
        encoding="utf-8"
    )

    # 1. Chunk 0 verbatim content preserved, and all 71 leaked blank lines removed
    assert chunk_zero_header.rstrip("\n") in episodic_after
    assert "COMPACTED_EPISODE_ANCHOR_TOKEN preserved summary alpha" in episodic_after
    assert "\n\n\n" not in episodic_after
    assert episodic_after.endswith("\n") and not episodic_after.endswith("\n\n")

    # 2. Exact episode & archive counts after 16 rotations (12 + 80 = 92 total -> 12 active, 80 archived)
    # Last rotation happened at checkpoint 88 (88 -> 8 kept, 80 archived) + 4 appended (89..92) = 12 active
    assert episodic_after.count("### Episode ") == 12
    assert archival_after.count("### Archived episode ") == 80
    assert "\n\n\n" not in archival_after
    assert archival_after.endswith("\n") and not archival_after.endswith("\n\n")

    # 3. Verify total blank line count in episodic_memory.md matches exact separator count (1 inside Chunk 0 + 12 between sections = 13)
    blank_lines = sum(1 for line in episodic_after.splitlines() if line == "")
    assert blank_lines == 13

    # 4. Run 5 more checkpoints to trigger a 17th rotation and verify blank-line count / format stays invariant
    more_msgs = [
        {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "initialize",
            "params": {"clientInfo": {"name": "c5-rot2"}},
        }
    ]
    for idx in range(81, 86):
        more_msgs.append(
            {
                "jsonrpc": "2.0",
                "id": idx + 1,
                "method": "tools/call",
                "params": {
                    "name": "record_memory_checkpoint",
                    "arguments": {
                        "repo_scope": str(repo),
                        "kind": "fix",
                        "summary": f"Sequential rotation checkpoint number {idx:03d}",
                        "evidence": f"verified rotation step {idx:03d}",
                        "confidence": "verified",
                    },
                },
            }
        )
    _run_mcp(repo, more_msgs, env)
    episodic_rot17 = episodic_path.read_text(encoding="utf-8")
    assert "\n\n\n" not in episodic_rot17
    assert episodic_rot17.endswith("\n") and not episodic_rot17.endswith("\n\n")
    assert episodic_rot17.count("### Episode ") == 12
    assert sum(1 for line in episodic_rot17.splitlines() if line == "") == 13

    # 5. Query Chunk 0 post-rotation under Saver cap to confirm it remains retrievable
    post_query, _ = _run_mcp(
        repo,
        [
            {
                "jsonrpc": "2.0",
                "id": 1,
                "method": "initialize",
                "params": {"clientInfo": {"name": "c5-post"}},
            },
            {
                "jsonrpc": "2.0",
                "id": 2,
                "method": "tools/call",
                "params": {
                    "name": "query_memory",
                    "arguments": {
                        "repo_scope": str(repo),
                        "query": "COMPACTED_EPISODE_ANCHOR_TOKEN",
                        "tier": "episodic",
                        "retrieval_mode": "lexical",
                    },
                },
            },
        ],
        env,
    )
    assert (
        "COMPACTED_EPISODE_ANCHOR_TOKEN preserved summary alpha"
        in post_query[1]["result"]["content"][0]["text"]
    )
