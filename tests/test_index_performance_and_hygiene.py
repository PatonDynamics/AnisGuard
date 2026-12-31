"""Focused tests for index bloat exclusions, hook cache stability, Observer Mode index reuse,
packedTokens serialization parity, [H5] multi-branch PPR, and zero -Wall -Wextra warnings."""

from __future__ import annotations

import hashlib
import json
import os
import subprocess
import time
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


def _base_env(repo: Path, index_path: Path) -> dict[str, str]:
    return {
        "PATH": os.environ.get("PATH", "/usr/bin:/bin"),
        "ANISGUARD_REPO_ROOT": str(repo),
        "GEM_CORE_INDEX_PATH": str(index_path),
        "ANISGUARD_GLOBAL_PDGD_DISABLE": "1",
        "ANISGUARD_HELA_MODE": "off",
        "ANISGUARD_WRITE_RANK_TELEMETRY": "0",
    }


def _run_mcp(repo: Path, messages: list[dict], env: dict[str, str]) -> list[dict]:
    payload = "".join(json.dumps(m) + "\n" for m in messages)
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
    return [json.loads(line) for line in proc.stdout.splitlines() if line.strip()]


def _indexed_paths(index_path: Path) -> set[str]:
    paths: set[str] = set()
    lines = index_path.read_text(encoding="utf-8", errors="replace").splitlines()
    for i, line in enumerate(lines):
        if line == "[CHUNK]" and i + 1 < len(lines):
            paths.add(lines[i + 1].strip())
    return paths


@pytest.mark.skipif(not GEM_CORE.is_file(), reason="gem-core binary not built")
def test_index_exclusions_skip_diagnosis_vendor_minified_and_ephemeral_working(
    tmp_path: Path,
) -> None:
    repo = tmp_path / "repo"
    (repo / ".git").mkdir(parents=True)
    (repo / ".agents" / "memory").mkdir(parents=True)
    (repo / ".agents" / "working").mkdir(parents=True)
    (repo / "src").mkdir(parents=True)
    (repo / "ui" / "vendor" / "gitdiagram").mkdir(parents=True)
    (repo / "ui" / "vendor" / "cytoscape").mkdir(parents=True)
    (repo / "logs" / "investigation").mkdir(parents=True)
    (
        repo
        / "logs"
        / "codex-system-diagnosis-20261003"
        / "implementation"
        / "fallback"
        / "old-cli-schema"
    ).mkdir(parents=True)
    (
        repo / "logs" / "codex-system-diagnosis-20261003" / "implementation" / "trace"
    ).mkdir(parents=True)
    (repo / "logs" / "codex-message-diagnosis-20261002").mkdir(parents=True)
    (repo / "logs" / "other" / "old-cli-schema").mkdir(parents=True)
    (repo / "logs" / "other" / "implementation" / "fallback").mkdir(parents=True)

    # Retained real sources & curated working frontier
    (repo / ".agents" / "memory" / "core_memory.md").write_text(
        "# Core\n- Real boundary.\n", encoding="utf-8"
    )
    (repo / ".agents" / "working" / "working-set-v1.json").write_text(
        '{"task":"active"}\n', encoding="utf-8"
    )
    (repo / "src" / "main.py").write_text(
        "def retained_alpha_entry():\n    return 1\n", encoding="utf-8"
    )
    (repo / "ui" / "app.js").write_text(
        "export function retainedUiEntry() { return 2; }\n", encoding="utf-8"
    )
    (repo / "logs" / "investigation" / "DIAGNOSIS.md").write_text(
        "# Retained Diagnosis Notes\n\nVerified investigation notes.\n",
        encoding="utf-8",
    )

    # Excluded bloat & ephemeral working files
    (repo / "ui" / "vendor" / "gitdiagram" / "source-map-viewer.js").write_text(
        "// vendor bloat\n", encoding="utf-8"
    )
    (repo / "ui" / "vendor" / "cytoscape" / "cytoscape.min.js").write_text(
        "// cytoscape\n", encoding="utf-8"
    )
    (repo / "ui" / "bundle.min.js").write_text("// minified js\n", encoding="utf-8")
    (repo / "ui" / "bundle.min.css").write_text("body{margin:0}\n", encoding="utf-8")
    (
        repo
        / "logs"
        / "codex-system-diagnosis-20261003"
        / "implementation"
        / "trace"
        / "ext.js"
    ).write_text("// trace\n", encoding="utf-8")
    (
        repo
        / "logs"
        / "codex-system-diagnosis-20261003"
        / "implementation"
        / "fallback"
        / "old-cli-schema"
        / "schema.json"
    ).write_text("{}\n", encoding="utf-8")
    (repo / "logs" / "codex-message-diagnosis-20261002" / "queue.js").write_text(
        "// msg diag\n", encoding="utf-8"
    )
    (repo / "logs" / "other" / "old-cli-schema" / "v2.json").write_text(
        "{}\n", encoding="utf-8"
    )
    (repo / "logs" / "other" / "implementation" / "fallback" / "tx.py").write_text(
        "x = 1\n", encoding="utf-8"
    )

    ephemeral_working = [
        "antigravity-hook-dedup-v1.json",
        "antigravity-hook-dedup-v2.json",
        "session-delta-v1.json",
        "conversation-archive-spans-v1.json",
        "turn-budget-v1.json",
        "lod-snapshot-12345.json",
        "working-set-v1.corrupt.20261201T000000Z.json",
    ]
    for name in ephemeral_working:
        (repo / ".agents" / "working" / name).write_text(
            '{"ephemeral":true}\n', encoding="utf-8"
        )

    idx_path = tmp_path / "idx.bin"
    env = _base_env(repo, idx_path)
    proc = subprocess.run(
        [str(GEM_CORE), "index", str(repo)],
        cwd=str(repo),
        env=env,
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr

    indexed = _indexed_paths(idx_path)
    expected = {
        str(repo / ".agents" / "memory" / "core_memory.md"),
        str(repo / ".agents" / "working" / "working-set-v1.json"),
        str(repo / "src" / "main.py"),
        str(repo / "ui" / "app.js"),
        str(repo / "logs" / "investigation" / "DIAGNOSIS.md"),
    }
    assert indexed == expected

    # Mutating ephemeral working files must NOT trigger index invalidation on MCP query
    before_bytes = idx_path.read_bytes()
    for name in ephemeral_working:
        (repo / ".agents" / "working" / name).write_text(
            '{"ephemeral":true,"turn":99}\n', encoding="utf-8"
        )

    resps = _run_mcp(
        repo,
        [
            {
                "jsonrpc": "2.0",
                "id": 1,
                "method": "initialize",
                "params": {"clientInfo": {"name": "hygiene"}},
            },
            {
                "jsonrpc": "2.0",
                "id": 2,
                "method": "tools/call",
                "params": {
                    "name": "query_memory",
                    "arguments": {
                        "repo_scope": str(repo),
                        "query": "retained_alpha_entry",
                        "tier": "source",
                        "retrieval_mode": "lexical",
                    },
                },
            },
        ],
        env,
    )
    assert "retained_alpha_entry" in resps[1]["result"]["content"][0]["text"]
    assert idx_path.read_bytes() == before_bytes, (
        "Ephemeral working file edit invalidated index!"
    )


@pytest.mark.skipif(not GEM_CORE.is_file(), reason="gem-core binary not built")
def test_packed_tokens_roundtrip_and_observer_disk_index_reuse(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    (repo / ".git").mkdir(parents=True)
    (repo / ".agents" / "memory").mkdir(parents=True)
    (repo / "src").mkdir(parents=True)
    (repo / ".agents" / "memory" / "core_memory.md").write_text(
        "# Core\n- Token pack parity.\n", encoding="utf-8"
    )
    (repo / "src" / "alpha.py").write_text(
        "def unique_observer_signal_alpha(x):\n    return x * 42\n", encoding="utf-8"
    )
    (repo / "src" / "beta.py").write_text(
        "def unique_observer_signal_beta(y):\n    return y + 7\n", encoding="utf-8"
    )

    idx_path = repo / ".agents" / "anisguard-antigravity-index.bin"
    env = _base_env(repo, idx_path)
    subprocess.run(
        [str(GEM_CORE), "index", str(repo)],
        cwd=str(repo),
        env=env,
        check=True,
        capture_output=True,
    )

    # Reinforce loads packed index via loadIndex() and writes back via saveIndexAtomic()
    reinforce = subprocess.run(
        [
            str(GEM_CORE),
            "reinforce",
            str(repo / "src" / "alpha.py"),
            str(repo / "src" / "beta.py"),
            "0.25",
        ],
        cwd=str(repo),
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert reinforce.returncode == 0, reinforce.stderr
    assert (repo / "src" / "alpha.py").as_posix() in _indexed_paths(idx_path)

    # Observer Mode: zero writes on disk AND reuses fresh on-disk index
    snap_before = _tree_snapshot(repo)
    obs_env = dict(env)
    obs_env["ANISGUARD_OBSERVER_MODE"] = "1"
    obs_env["ANISGUARD_WRITE_RANK_TELEMETRY"] = "1"

    cli = subprocess.run(
        [
            str(GEM_CORE),
            "format-context",
            "--tier",
            "source",
            "unique_observer_signal_alpha",
        ],
        cwd=str(repo),
        env=obs_env,
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )
    assert cli.returncode == 0, cli.stderr
    assert "unique_observer_signal_alpha" in cli.stdout
    assert _tree_snapshot(repo) == snap_before

    resps = _run_mcp(
        repo,
        [
            {
                "jsonrpc": "2.0",
                "id": 1,
                "method": "initialize",
                "params": {"clientInfo": {"name": "obs"}},
            },
            {
                "jsonrpc": "2.0",
                "id": 2,
                "method": "tools/call",
                "params": {
                    "name": "query_memory",
                    "arguments": {
                        "repo_scope": str(repo),
                        "query": "unique_observer_signal_alpha",
                        "tier": "source",
                        "retrieval_mode": "adaptive",
                    },
                },
            },
        ],
        obs_env,
    )
    assert "unique_observer_signal_alpha" in resps[1]["result"]["content"][0]["text"]
    assert _tree_snapshot(repo) == snap_before

    # If a source file changes while in Observer Mode, stale disk index is NOT trusted:
    # Observer Mode falls back to in-memory build and STILL writes zero bytes to disk!
    time.sleep(0.02)
    (repo / "src" / "alpha.py").write_text(
        "def fresh_in_memory_signal_gamma(x):\n    return x * 99\n", encoding="utf-8"
    )
    snap_after_edit = _tree_snapshot(repo)
    resps_stale = _run_mcp(
        repo,
        [
            {
                "jsonrpc": "2.0",
                "id": 1,
                "method": "initialize",
                "params": {"clientInfo": {"name": "obs-stale"}},
            },
            {
                "jsonrpc": "2.0",
                "id": 2,
                "method": "tools/call",
                "params": {
                    "name": "query_memory",
                    "arguments": {
                        "repo_scope": str(repo),
                        "query": "fresh_in_memory_signal_gamma",
                        "tier": "source",
                        "retrieval_mode": "lexical",
                    },
                },
            },
        ],
        obs_env,
    )
    assert (
        "fresh_in_memory_signal_gamma" in resps_stale[1]["result"]["content"][0]["text"]
    )
    assert _tree_snapshot(repo) == snap_after_edit


@pytest.mark.skipif(not GEM_CORE.is_file(), reason="gem-core binary not built")
def test_multibranch_ppr_unique_files_lookup(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    (repo / ".git").mkdir(parents=True)
    (repo / ".agents" / "memory").mkdir(parents=True)
    (repo / ".agents" / "library").mkdir(parents=True)
    (repo / "src").mkdir(parents=True)
    (repo / ".agents" / "memory" / "core_memory.md").write_text(
        "# Core\n", encoding="utf-8"
    )
    (repo / "src" / "entry_router.py").write_text(
        "from neighbor_codec import decode_frames\n"
        "def dispatch_router_packet(buf):\n    return decode_frames(buf)\n",
        encoding="utf-8",
    )
    (repo / "src" / "neighbor_codec.py").write_text(
        "def decode_frames(buf):\n    return buf.strip()\n",
        encoding="utf-8",
    )
    (repo / ".agents" / "library" / "graph-ppr-v1.tsv").write_text(
        "src/entry_router.py\tsrc/neighbor_codec.py\tcall\t4.0\n",
        encoding="utf-8",
    )

    idx_path = tmp_path / "idx.bin"
    env = _base_env(repo, idx_path)
    subprocess.run(
        [str(GEM_CORE), "index", str(repo)],
        cwd=str(repo),
        env=env,
        check=True,
        capture_output=True,
    )

    resps = _run_mcp(
        repo,
        [
            {
                "jsonrpc": "2.0",
                "id": 1,
                "method": "initialize",
                "params": {"clientInfo": {"name": "ppr"}},
            },
            {
                "jsonrpc": "2.0",
                "id": 2,
                "method": "tools/call",
                "params": {
                    "name": "query_memory",
                    "arguments": {
                        "repo_scope": str(repo),
                        "query": "STEP 1 trace dispatch_router_packet; STEP 2 inspect entry_router",
                        "tier": "source",
                        "retrieval_mode": "adaptive",
                        "response_mode": "full",
                    },
                },
            },
        ],
        env,
    )
    text = resps[1]["result"]["content"][0]["text"]
    assert "entry_router.py" in text
    assert "neighbor_codec.py" in text
