"""Reproducible 5-Ability LongMemEval Verification against live C++ gem-core + Cold Archive.

Tests all 5 frontier memory abilities end-to-end:
  1. Single-session information extraction / recall
  2. Multi-session synthesis across separate episodes
  3. Bi-temporal expiration (Valid-until suppresses stale facts)
  4. Contradiction supersession (Superseded-by suppresses replaced facts)
  5. Honest abstention (0 false hits on ungrounded queries)
Plus cold-archive Zstd selective decompression on explicit historical recall.
"""

from __future__ import annotations

import json
import os
import subprocess
from pathlib import Path

import pytest

import cold_archive

REPO_ROOT = Path(__file__).resolve().parent.parent
GEM_CORE = REPO_ROOT / "gem-core"


def _query_live_gem(repo_root: Path, query: str, limit: int = 5) -> dict:
    assert GEM_CORE.is_file(), "Compiled gem-core binary required for live LongMemEval"
    env = os.environ.copy()
    env["ANISGUARD_REPO_ROOT"] = str(repo_root)
    env["ANISGUARD_HELA_MODE"] = "off"
    req = (
        json.dumps(
            {
                "jsonrpc": "2.0",
                "id": 1,
                "method": "initialize",
                "params": {
                    "protocolVersion": "2024-11-05",
                    "capabilities": {},
                    "clientInfo": {"name": "test-longmem", "version": "1"},
                },
            }
        )
        + "\n"
        + json.dumps(
            {"jsonrpc": "2.0", "method": "notifications/initialized", "params": {}}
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
                        "repo_scope": str(repo_root),
                        "query": query,
                        "limit": limit,
                    },
                },
            }
        )
        + "\n"
    )
    proc = subprocess.run(
        [str(GEM_CORE), "mcp"],
        input=req,
        text=True,
        capture_output=True,
        cwd=str(repo_root),
        env=env,
        timeout=10,
        check=True,
    )
    lines = [ln for ln in proc.stdout.splitlines() if ln.strip()]
    reply = json.loads(lines[-1])
    text = reply["result"]["content"][0]["text"]
    return json.loads(text)


@pytest.fixture
def longmem_repo(tmp_path: Path) -> Path:
    mem = tmp_path / ".agents" / "memory"
    mem.mkdir(parents=True)
    (mem / "core_memory.md").write_text(
        "# Core Memory\n\n"
        "### Decision: Primary Port\n"
        "- Observed-at: 2026-09-01T00:00:00Z\n"
        "- Valid-until: 2026-10-01T00:00:00Z\n"
        "- Summary: RetiredPort8111 was used during early alpha.\n\n"
        "### Decision: Primary Port Current\n"
        "- Observed-at: 2026-11-15T00:00:00Z\n"
        "- Valid-from: 2026-11-15T00:00:00Z\n"
        "- Summary: ActivePort9443 is the canonical production listen port.\n\n"
        "### Rule: Serialization Old\n"
        "- Observed-at: 2026-09-10T00:00:00Z\n"
        "- Superseded-by: ser-v2\n"
        "- Summary: Old serializer used LegacyXmlBlobFormat.\n\n"
        "### Rule: Serialization Active (ser-v2)\n"
        "- Observed-at: 2026-11-20T00:00:00Z\n"
        "- Summary: Active serializer uses CanonicalCompactJsonV2.\n",
        encoding="utf-8",
    )
    (mem / "episodic_memory.md").write_text(
        "# Episodic Memory\n\n"
        "### Episode 1: Token Signing\n"
        "- Observed-at: 2026-11-10T00:00:00Z\n"
        "- Summary: Gateway signs requests using AmberKeyring42.\n\n"
        "### Episode 2: Audit Verification\n"
        "- Observed-at: 2026-11-19T00:00:00Z\n"
        "- Summary: Gateway verifies AmberKeyring42 signatures against SapphireVerifier9.\n",
        encoding="utf-8",
    )
    (mem / "archival_memory.md").write_text(
        "# Archival Memory\n\n"
        "### Archived episode early-migration\n"
        "- Observed-at: 2026-08-12T00:00:00Z\n"
        "- Summary: Historical August milestone completed ColdVaultBootstrapAlpha.\n\n"
        "### Archived episode latest-hot-tail\n"
        "- Observed-at: 2026-11-22T00:00:00Z\n"
        "- Summary: Recent archival tail record retained in hot tier.\n",
        encoding="utf-8",
    )
    return tmp_path


@pytest.mark.skipif(not GEM_CORE.is_file(), reason="gem-core binary not built")
def test_longmem_1_single_session_recall(longmem_repo: Path) -> None:
    res = _query_live_gem(longmem_repo, "AmberKeyring42 signing")
    blob = json.dumps(res)
    assert "AmberKeyring42" in blob


@pytest.mark.skipif(not GEM_CORE.is_file(), reason="gem-core binary not built")
def test_longmem_2_multi_session_synthesis(longmem_repo: Path) -> None:
    res = _query_live_gem(longmem_repo, "Gateway AmberKeyring42 SapphireVerifier9")
    blob = json.dumps(res)
    assert "AmberKeyring42" in blob
    assert "SapphireVerifier9" in blob


@pytest.mark.skipif(not GEM_CORE.is_file(), reason="gem-core binary not built")
def test_longmem_3_bitemporal_expiration(longmem_repo: Path) -> None:
    res = _query_live_gem(longmem_repo, "Primary Port listen")
    blob = json.dumps(res)
    assert "ActivePort9443" in blob
    assert "RetiredPort8111" not in blob


@pytest.mark.skipif(not GEM_CORE.is_file(), reason="gem-core binary not built")
def test_longmem_4_contradiction_supersession(longmem_repo: Path) -> None:
    res = _query_live_gem(longmem_repo, "Serialization format")
    blob = json.dumps(res)
    assert "CanonicalCompactJsonV2" in blob
    assert "LegacyXmlBlobFormat" not in blob


@pytest.mark.skipif(not GEM_CORE.is_file(), reason="gem-core binary not built")
def test_longmem_5_honest_abstention(longmem_repo: Path) -> None:
    res = _query_live_gem(longmem_repo, "NonExistentHyperbolicBananaEngine777")
    matches = res.get("results") or res.get("matches") or []
    assert matches == []


def test_longmem_6_cold_archive_zstd_historical_recall(longmem_repo: Path) -> None:
    pack = cold_archive.pack_archival_to_cold_store(longmem_repo, keep_recent_hot=1)
    assert pack["cold_records_total"] >= 1
    found = cold_archive.search_cold_archive(
        longmem_repo, "August milestone ColdVaultBootstrapAlpha", limit=2
    )
    assert len(found["matches"]) >= 1
    assert "ColdVaultBootstrapAlpha" in found["matches"][0]["body"]
