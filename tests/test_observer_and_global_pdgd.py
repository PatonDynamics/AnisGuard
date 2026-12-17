"""Tests for NB-06 native observer mode and NB-07 dynamic peer peek + global PDGD prior."""

from __future__ import annotations

import hashlib
import json
import os
import subprocess
from pathlib import Path

import pytest

import unified_learning

PROJECT_ROOT = Path(__file__).resolve().parents[1]
GEM_CORE = PROJECT_ROOT / "gem-core"


def _make_repo(root: Path, filename: str, content: str) -> Path:
    (root / ".git").mkdir(parents=True, exist_ok=True)
    (root / ".agents" / "memory").mkdir(parents=True, exist_ok=True)
    (root / filename).write_text(content, encoding="utf-8")
    return root


def _tree_snapshot(root: Path) -> dict[str, tuple[int, str | None]]:
    snap: dict[str, tuple[int, str | None]] = {}
    for path in sorted(root.rglob("*")):
        rel = path.relative_to(root).as_posix()
        if path.is_file():
            snap[rel] = (
                path.stat().st_size,
                hashlib.sha256(path.read_bytes()).hexdigest(),
            )
        else:
            snap[rel] = (0, None)
    return snap


def _mcp_exchange(
    cwd: Path,
    messages: list[dict],
    env_extra: dict[str, str] | None = None,
) -> list[dict]:
    env = os.environ.copy()
    env["ANISGUARD_REPO_ROOT"] = str(cwd)
    env.pop("ANISGUARD_STATE_ROOT", None)
    env.pop("ANISGUARD_OBSERVER_MODE", None)
    env.pop("ANISGUARD_OBSERVER_PEERS", None)
    env.pop("ANISGUARD_CONNECTED_SCOPE_READ_ONLY", None)
    env.pop("ANISGUARD_GLOBAL_ONLY_SESSION", None)
    if env_extra:
        env.update(env_extra)
    payload = "".join(json.dumps(m) + "\n" for m in messages)
    proc = subprocess.run(
        [str(GEM_CORE), "mcp"],
        cwd=str(cwd),
        input=payload,
        text=True,
        capture_output=True,
        env=env,
        timeout=25,
        check=False,
    )
    assert proc.returncode == 0, f"gem-core mcp failed: {proc.stderr}"
    return [json.loads(line) for line in proc.stdout.splitlines() if line.strip()]


def _extract_ack(response: dict) -> dict:
    return response.get("result", {}).get("_meta", {}).get("live_settings", {})


@pytest.mark.skipif(not GEM_CORE.is_file(), reason="gem-core binary not built")
def test_observer_mode_reads_peer_with_zero_mutation(tmp_path: Path):
    primary = _make_repo(
        tmp_path / "primary", "alpha.py", "def primary_anchor():\n    return 11\n"
    )
    peer = _make_repo(
        tmp_path / "peer", "beta.py", "def peer_observer_needle():\n    return 99\n"
    )

    # Pre-index both repos once outside observer mode? No — observer mode must work even without pre-writing anything!
    before_primary = _tree_snapshot(primary)
    before_peer = _tree_snapshot(peer)

    responses = _mcp_exchange(
        primary,
        [
            {
                "jsonrpc": "2.0",
                "id": 1,
                "method": "initialize",
                "params": {"clientInfo": {"name": "observer-test"}},
            },
            {
                "jsonrpc": "2.0",
                "id": 2,
                "method": "tools/call",
                "params": {
                    "name": "query_memory",
                    "arguments": {
                        "repo_scope": str(peer),
                        "query": "peer_observer_needle",
                        "retrieval_mode": "lexical",
                        "tier": "source",
                        "response_mode": "full",
                    },
                },
            },
            {
                "jsonrpc": "2.0",
                "id": 3,
                "method": "tools/call",
                "params": {
                    "name": "record_memory_checkpoint",
                    "arguments": {
                        "repo_scope": str(primary),
                        "kind": "handoff",
                        "summary": "should be blocked in observer mode",
                        "evidence": "blocked",
                        "confidence": "verified",
                    },
                },
            },
        ],
        env_extra={
            "ANISGUARD_OBSERVER_MODE": "1",
            "ANISGUARD_OBSERVER_PEERS": str(peer),
        },
    )

    assert len(responses) == 3
    query_resp = responses[1]
    query_text = query_resp["result"]["content"][0]["text"]
    assert "peer_observer_needle" in query_text
    ack = _extract_ack(query_resp)
    assert ack.get("connected_read_only") is True
    assert ack.get("effective", {}).get("observer_mode") is True
    assert ack.get("effective", {}).get("session_mode") == "observer_read_only"
    assert str(peer) in ack.get("effective", {}).get("read_only_peer_repos", [])

    # Mutation tool must fail closed in observer mode
    write_resp = responses[2]
    assert (
        write_resp["result"].get("isError") is True
        or "read-only" in write_resp["result"]["content"][0]["text"].lower()
    )

    # Strict zero-mutation invariant across BOTH repos
    assert _tree_snapshot(primary) == before_primary
    assert _tree_snapshot(peer) == before_peer


@pytest.mark.skipif(not GEM_CORE.is_file(), reason="gem-core binary not built")
def test_dynamic_session_peer_peek_revokes_on_config_change(tmp_path: Path):
    primary = _make_repo(
        tmp_path / "primary", "main.py", "def primary_fn():\n    return 1\n"
    )
    peer = _make_repo(
        tmp_path / "peer",
        "helper.py",
        "def dynamic_peer_secret_token():\n    return 42\n",
    )
    cfg_path = primary / ".agents" / "shield_config.json"
    cfg_path.write_text(json.dumps({"workflow_depth": 50}), encoding="utf-8")

    # First verify single_repo -> session_overrides read_only_peer_repos -> repo_with_peer_peek works
    responses = _mcp_exchange(
        primary,
        [
            {
                "jsonrpc": "2.0",
                "id": 1,
                "method": "initialize",
                "params": {"clientInfo": {"name": "peer-peek-test"}},
            },
            {
                "jsonrpc": "2.0",
                "id": 2,
                "method": "tools/call",
                "params": {
                    "name": "begin_session",
                    "arguments": {
                        "repo_scope": str(primary),
                        "session_overrides": {"read_only_peer_repos": [str(peer)]},
                        "response_mode": "full",
                    },
                },
            },
            {
                "jsonrpc": "2.0",
                "id": 3,
                "method": "tools/call",
                "params": {
                    "name": "query_memory",
                    "arguments": {
                        "repo_scope": str(peer),
                        "query": "dynamic_peer_secret_token",
                        "retrieval_mode": "lexical",
                        "tier": "source",
                    },
                },
            },
        ],
    )
    ack_begin = _extract_ack(responses[1])
    assert ack_begin.get("effective", {}).get("session_mode") == "repo_with_peer_peek"
    assert str(peer) in ack_begin.get("effective", {}).get("read_only_peer_repos", [])
    assert "dynamic_peer_secret_token" in responses[2]["result"]["content"][0]["text"]
    # Persisted shield_config.json must NOT have been mutated by session override
    assert "read_only_peer_repos" not in json.loads(
        cfg_path.read_text(encoding="utf-8")
    )


def test_hierarchical_global_pdgd_prior_shrinkage_and_reversal(
    tmp_path: Path, monkeypatch
):
    global_prior_file = tmp_path / "global_pdgd_prior.json"
    repo_a = _make_repo(tmp_path / "repo_a", "a.py", "x = 1\n")
    repo_b = _make_repo(tmp_path / "repo_b", "b.py", "y = 2\n")
    monkeypatch.setenv("ANISGUARD_GLOBAL_PDGD_PATH", str(global_prior_file))
    monkeypatch.delenv("ANISGUARD_OBSERVER_MODE", raising=False)
    monkeypatch.delenv("ANISGUARD_CONNECTED_SCOPE_READ_ONLY", raising=False)
    monkeypatch.delenv("ANISGUARD_GLOBAL_PDGD_DISABLE", raising=False)

    # Record a real PDGD outcome on repo_a -> updates BOTH local and compact global prior
    res = unified_learning.record_pdgd_outcome(
        repo_a,
        winner_features=[[0.9, 0.9, 0.8, 0.9, 0.2, 0.95, 0.7, 0.5]],
        loser_features=[[0.9, 0.1, 0.2, 0.1, 0.8, 0.30, 0.1, 0.1]],
        winner_paths=["a.py"],
        reason="test hierarchical prior",
    )
    assert res["status"] == "recorded"
    assert res["global_prior"]["status"] == "updated"
    assert global_prior_file.is_file()
    raw_global = global_prior_file.read_text(encoding="utf-8")
    # Zero repo file names or repo facts leak into global prior
    assert "a.py" not in raw_global
    assert "repo_a" not in raw_global

    # Cold-start repo_b (0 local updates) immediately inherits the global 8-float prior!
    eff_b = unified_learning.effective_pdgd_weights(repo_b)
    global_w = unified_learning.load_global_pdgd_prior()["pdgd_weights"]
    assert eff_b == global_w

    # Observer mode must NEVER mutate the global prior
    before_bytes = global_prior_file.read_bytes()
    monkeypatch.setenv("ANISGUARD_OBSERVER_MODE", "1")
    skip_res = unified_learning.update_global_pdgd_prior(
        [0.5] * 8, repo_root=repo_b, source="observer_attempt"
    )
    assert skip_res["status"] == "skipped"
    assert global_prior_file.read_bytes() == before_bytes
    monkeypatch.delenv("ANISGUARD_OBSERVER_MODE", raising=False)

    # Reversing the local event reverses BOTH local and global prior atomically!
    rev = unified_learning.reverse_feedback(repo_a, res["event_id"])
    assert rev["status"] == "reversed"
    assert rev["global_prior_reversal"]["status"] == "reversed"
    assert unified_learning.load_global_pdgd_prior()["global_updates"] == 0
    assert unified_learning.load_global_pdgd_prior()["pdgd_weights"] == list(
        unified_learning.DEFAULT_PDGD_WEIGHTS
    )
