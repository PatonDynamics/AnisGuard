#!/usr/bin/env python3
"""Phase 5 tests: anisguard_doctor CLI, Full-Transparency telemetry, redacted Support Bundle,
and live server.py API + CSRF enforcement."""

from __future__ import annotations

import json
import socket
import sys
import urllib.error
import urllib.request
import zipfile
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))
if str(REPO_ROOT / "scripts") not in sys.path:
    sys.path.insert(0, str(REPO_ROOT / "scripts"))

import anisguard_doctor  # noqa: E402

import unified_learning  # noqa: E402


def test_doctor_transparency_and_redacted_support_bundle(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("ANISGUARD_GLOBAL_PDGD_DISABLE", "1")
    repo = tmp_path / "doc_repo"
    (repo / ".agents" / "memory").mkdir(parents=True)
    (repo / ".agents" / "working").mkdir(parents=True)
    (repo / ".agents" / "memory" / "project_genesis.md").write_text(
        "# Genesis\nMission.\n", encoding="utf-8"
    )
    (repo / ".agents" / "memory" / "core_memory.md").write_text(
        "# Core\nRule.\n", encoding="utf-8"
    )
    (repo / ".agents" / "memory" / "episodic_memory.md").write_text(
        "# Episodic\n", encoding="utf-8"
    )
    (repo / ".agents" / "memory" / "project_patterns.md").write_text(
        "# Patterns\n\n### Playbook Alpha\n- Fix: test\n\n### Playbook Beta\n- Fix: test2\n",
        encoding="utf-8",
    )
    (repo / ".agents" / "memory" / "hela_consolidation_candidates.md").write_text(
        "# HeLa\n\n### HeLa consolidation hela-001\n- Target: core\n- Summary: Pending item 1\n",
        encoding="utf-8",
    )
    (repo / ".agents" / "anisguard-hela-state-v2.txt").write_text(
        "ANISGUARD_HELA_STATE_V2\nretrievals 5\nnodes 1\n"
        "node node-abc 2f746d70 1 repository_evidence 1 1 1 1 0\n"
        "edges 1\nedge node-abc node-def 0.5 1 1\n",
        encoding="utf-8",
    )
    # Plant synthetic secret inside shield_config.json to verify strict redaction in support bundle!
    (repo / ".agents" / "shield_config.json").write_text(
        json.dumps(
            {
                "note": "Authorization: Bearer superSecretTokenValue9999 and sk-liveTestKey9999999999"
            }
        ),
        encoding="utf-8",
    )

    tr = anisguard_doctor.collect_transparency_snapshot(repo)
    assert tr["playbooks"]["count"] == 2
    assert tr["hela"]["active_nodes"] == 1
    assert tr["hela"]["active_edges"] == 1
    assert tr["hela"]["pending_consolidations"] == 1

    rep = anisguard_doctor.run_doctor(repo, repair=True)
    assert rep["summary"]["total"] == 10
    assert any("compiled-tier-circuit-v1.json" in r for r in rep["repairs"])

    zip_out = tmp_path / "bundle.zip"
    bundle = anisguard_doctor.build_redacted_support_bundle(repo, out_path=zip_out)
    serialized = json.dumps(bundle)
    assert "superSecretTokenValue9999" not in serialized
    assert "sk-liveTestKey9999999999" not in serialized
    assert "[REDACTED" in serialized
    assert zip_out.is_file()
    with zipfile.ZipFile(zip_out, "r") as zf:
        raw = zf.read("support_bundle.json").decode("utf-8")
        assert "superSecretTokenValue9999" not in raw


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def test_live_server_transparency_doctor_and_csrf_guards(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import threading

    import server as srv_mod

    monkeypatch.setenv("ANISGUARD_GLOBAL_PDGD_DISABLE", "1")
    repo = tmp_path / "srv_repo"
    (repo / ".agents" / "memory").mkdir(parents=True)
    (repo / ".agents" / "working").mkdir(parents=True)
    (repo / "sample.py").write_text("x = 1\n", encoding="utf-8")
    unified_learning.record_feedback(
        repo, paths=["sample.py"], outcome="helpful", reason="seed"
    )

    httpd = srv_mod.ForkingHTTPServer(("127.0.0.1", 0), srv_mod.ShieldProHandler)
    port = int(httpd.server_address[1])
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    try:
        base = f"http://127.0.0.1:{port}"
        live_token = srv_mod.API_TOKEN

        # GET /api/doctor
        with urllib.request.urlopen(f"{base}/api/doctor?dir={repo}", timeout=5) as resp:
            doc = json.loads(resp.read().decode("utf-8"))
        assert doc["success"] is True and doc["summary"]["total"] == 10

        # GET /api/transparency
        with urllib.request.urlopen(
            f"{base}/api/transparency?dir={repo}", timeout=5
        ) as resp:
            tr = json.loads(resp.read().decode("utf-8"))
        assert tr["success"] is True
        assert tr["pdgd"]["active_path_boosts"] == 1

        # GET /api/support-bundle requires X-AnisGuard-Token
        with pytest.raises(urllib.error.HTTPError) as sb_unauth:
            urllib.request.urlopen(f"{base}/api/support-bundle?dir={repo}", timeout=5)
        assert sb_unauth.value.code == 403
        req_sb = urllib.request.Request(
            f"{base}/api/support-bundle?dir={repo}",
            headers={"X-AnisGuard-Token": live_token},
        )
        with urllib.request.urlopen(req_sb, timeout=5) as resp:
            sb = json.loads(resp.read().decode("utf-8"))
        assert sb["success"] is True and sb["redacted"] is True

        # POST /api/memory-factors WITHOUT token -> MUST return 403 CSRF block!
        req_no_tok = urllib.request.Request(
            f"{base}/api/memory-factors",
            data=json.dumps(
                {"dir": str(repo), "memory_factors": {"episodic_actr_decay": 0.75}}
            ).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with pytest.raises(urllib.error.HTTPError) as exc_info:
            urllib.request.urlopen(req_no_tok, timeout=5)
        assert exc_info.value.code == 403

        # POST /api/memory-factors WITH valid token -> 200 updated!
        req_ok = urllib.request.Request(
            f"{base}/api/memory-factors",
            data=json.dumps(
                {"dir": str(repo), "memory_factors": {"episodic_actr_decay": 0.75}}
            ).encode("utf-8"),
            headers={
                "Content-Type": "application/json",
                "X-AnisGuard-Token": live_token,
            },
            method="POST",
        )
        with urllib.request.urlopen(req_ok, timeout=5) as resp:
            saved = json.loads(resp.read().decode("utf-8"))
        assert (
            saved["success"] is True
            and saved["memory_factors"]["episodic_actr_decay"] == 0.75
        )

        # POST /api/learning/undo WITH valid token -> 200 reversed!
        req_undo = urllib.request.Request(
            f"{base}/api/learning/undo",
            data=json.dumps({"dir": str(repo)}).encode("utf-8"),
            headers={
                "Content-Type": "application/json",
                "X-AnisGuard-Token": live_token,
            },
            method="POST",
        )
        with urllib.request.urlopen(req_undo, timeout=5) as resp:
            undone = json.loads(resp.read().decode("utf-8"))
        assert undone["success"] is True and undone["status"] == "reversed"
    finally:
        httpd.shutdown()
        httpd.server_close()
