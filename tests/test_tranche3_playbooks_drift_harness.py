"""Regression tests for Tranche 3: Verified SQLite Playbooks, 64-D Spatial Drift/Hidden Gems, Complexity Burn-Down, and Opt-In Verification Harness Kit."""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))
if str(REPO_ROOT / "scripts") not in sys.path:
    sys.path.append(str(REPO_ROOT / "scripts"))

import anisguard_doctor  # noqa: E402
import verification_harness_kit  # noqa: E402

from anisguard.core import (  # noqa: E402
    adaptive_lod,
    hela_graph,
    repository_library,
)


def test_verified_sqlite_playbooks_ast_hash_invalidation_and_adaptive_lod_hybrid(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo = tmp_path / "repo"
    (repo / ".agents" / "memory").mkdir(parents=True)
    (repo / "pyproject.toml").write_text(
        '[project]\nname = "demo-repo"\n', encoding="utf-8"
    )
    target = repo / "parser_engine.py"
    target.write_text(
        "def parse_tokens(text: str) -> list[str]:\n"
        "    return [t for t in text.split() if t]\n",
        encoding="utf-8",
    )
    # Build initial repository.sqlite3 cleanly
    preview = repository_library.preview_build(str(repo))
    build = repository_library.apply_build(str(repo), preview, preview["preview_id"])
    assert build["status"] == "applied"

    monkeypatch.delenv("ANISGUARD_OBSERVER_MODE", raising=False)
    monkeypatch.delenv("ANISGUARD_CONNECTED_SCOPE_READ_ONLY", raising=False)

    rec = repository_library.record_verified_playbook(
        str(repo),
        title="Parser Empty Token Guard",
        problem="Empty whitespace lines caused parser_engine indexing errors.",
        fix_summary="Filter empty strings inside parse_tokens() list comprehension.",
        verification_cmd="pytest tests/test_parser.py",
        anchor_paths=["parser_engine.py"],
        tags=["parser", "tokens"],
    )
    assert rec["status"] == "recorded"
    assert rec["success_count"] == 1

    # Comment/formatting-only change MUST NOT invalidate Python AST hash!
    target.write_text(
        "# Added explanatory comment only\n"
        "def parse_tokens(text: str) -> list[str]:\n\n"
        "    return [t for t in text.split() if t]\n",
        encoding="utf-8",
    )
    val_comment = repository_library.validate_verified_playbooks(str(repo))
    assert val_comment["active"] == 1
    assert val_comment["stale"] == 0

    # Adaptive LOD hybrid playbook recall surfaces verified playbook with [verified] badge.
    recalled = adaptive_lod.query_playbooks_for_prompt(
        repo, "fix parser_engine empty tokens bug", max_bytes=1200
    )
    assert "## Learned Fix Playbooks" in recalled
    assert "Parser Empty Token Guard [verified]" in recalled
    assert "verify: pytest tests/test_parser.py" in recalled

    # Transparency snapshot reports active verified playbook.
    snap = anisguard_doctor.collect_transparency_snapshot(repo)
    assert snap["verified_playbooks"] == {
        "present": True,
        "total": 1,
        "active": 1,
        "stale": 0,
    }

    # Real Python AST code change MUST auto-invalidate the playbook immediately!
    target.write_text(
        "def parse_tokens(text: str) -> list[str]:\n"
        "    return text.lower().split(',')\n",
        encoding="utf-8",
    )
    queried_after_drift = repository_library.query_verified_playbooks(
        str(repo), "fix parser_engine empty tokens bug"
    )
    assert queried_after_drift["playbooks"] == []

    val_drifted = repository_library.validate_verified_playbooks(str(repo))
    assert val_drifted["active"] == 0
    assert val_drifted["stale"] == 1
    assert rec["playbook_id"] in val_drifted["invalidated_ids"]

    # Observer Mode MUST strictly refuse recording new playbooks.
    monkeypatch.setenv("ANISGUARD_OBSERVER_MODE", "1")
    blocked = repository_library.record_verified_playbook(
        str(repo),
        title="Should Be Blocked",
        problem="Observer read-only test",
        fix_summary="No write",
        verification_cmd="pytest",
        anchor_paths=["parser_engine.py"],
    )
    assert blocked["status"] == "skipped_read_only"


def test_spatial_drift_and_hidden_gem_overlay_math_and_ui_wiring() -> None:
    # Build synthetic 64-D unit vectors:
    # - n1 & n2: distant directories, different clusters, HIGH cosine (0.95), NO Hebbian edge -> hidden_gem!
    # - n1 & n3: Hebbian-linked pair, LOW cosine (0.10), different clusters -> spatial_drift!
    v1 = [1.0] + [0.0] * 63
    v2 = [0.95, 0.3122] + [0.0] * 62
    v3 = [0.10, 0.995] + [0.0] * 62

    n1 = {
        "id": "n1",
        "path": "src/auth/login.py",
        "cluster_id": "cluster-0",
        "spatial_drift": 0.12,
        "hidden_gem_count": 0,
        "drift_edge_count": 0,
    }
    n2 = {
        "id": "n2",
        "path": "pkg/session/verify.py",
        "cluster_id": "cluster-1",
        "spatial_drift": 0.15,
        "hidden_gem_count": 0,
        "drift_edge_count": 0,
    }
    n3 = {
        "id": "n3",
        "path": "ui/theme.css",
        "cluster_id": "cluster-2",
        "spatial_drift": 0.68,
        "hidden_gem_count": 0,
        "drift_edge_count": 0,
    }
    existing_edges = [
        {
            "data": {
                "id": "hebb-1",
                "source": "n1",
                "target": "n3",
                "edge_kind": "hebbian",
                "weight": 0.8,
            }
        }
    ]
    overlay_edges, metrics = hela_graph._spatial_drift_and_hidden_gem_links(
        [(n1, v1), (n2, v2), (n3, v3)],
        existing_edges,
        {"n1", "n2", "n3", "hebb-1"},
    )
    kinds = {e["data"]["edge_kind"]: e["data"] for e in overlay_edges}
    assert "hidden_gem" in kinds
    assert {kinds["hidden_gem"]["source"], kinds["hidden_gem"]["target"]} == {
        "n1",
        "n2",
    }
    assert kinds["hidden_gem"]["similarity"] >= 0.9
    assert "spatial_drift" in kinds
    assert {kinds["spatial_drift"]["source"], kinds["spatial_drift"]["target"]} == {
        "n1",
        "n3",
    }
    assert kinds["spatial_drift"]["drift"] >= 0.85
    assert metrics == {
        "hidden_gem_count": 1,
        "drift_edge_count": 1,
        "drift_outlier_nodes": 1,
    }
    assert n1["hidden_gem_count"] == 1
    assert n3["drift_edge_count"] == 1

    # Verify Bubble Map frontend wires accessible toggle button & overlay renderer.
    js_text = (REPO_ROOT / "ui" / "memory-bubble-map.js").read_text(encoding="utf-8")
    assert "btn-bubble-drift-overlay" in js_text
    assert "drawDriftAndGemOverlay" in js_text
    assert 'setAttribute("aria-pressed"' in js_text


def test_opt_in_verification_harness_kit_lock_tamper_and_anti_amputation(
    tmp_path: Path,
) -> None:
    project = tmp_path / "sample_app"
    project.mkdir()
    (project / "app.py").write_text(
        "def add(a: int, b: int) -> int:\n    return a + b\n", encoding="utf-8"
    )

    init_res = verification_harness_kit.init_harness(project, project_name="SampleApp")
    assert init_res["status"] == "initialized"

    # Clean project passes locked judge & anti-amputation gate.
    ok_res = verification_harness_kit.verify_harness(project)
    assert ok_res["status"] == "pass"
    assert "[LOCK CHECK] PASS" in ok_res["stdout"]
    assert "[ANTI-AMPUTATION] PASS" in ok_res["stdout"]

    # Adding an unannotated silent broad except MUST fail anti-amputation!
    (project / "bad.py").write_text(
        "def risky():\n    try:\n        return 1 / 0\n    except Exception:\n        pass\n",
        encoding="utf-8",
    )
    bad_res = verification_harness_kit.verify_harness(project)
    assert bad_res["status"] == "fail"
    assert "[ANTI-AMPUTATION] FAIL" in bad_res["stdout"]
    (project / "bad.py").unlink()

    # Adding an unapproved @pytest.mark.skip MUST fail anti-amputation!
    (project / "test_skipped.py").write_text(
        "import pytest\n\n@pytest.mark.skip(reason='later')\ndef test_x():\n    assert True\n",
        encoding="utf-8",
    )
    skip_res = verification_harness_kit.verify_harness(project)
    assert skip_res["status"] == "fail"
    assert "unapproved test skip decorator" in skip_res["stdout"]
    (project / "test_skipped.py").unlink()

    # Tampering 1 byte of locked run_judge.py MUST fail SHA-256 lock check immediately!
    judge_script = project / ".anisguard-harness" / "eval-judge" / "run_judge.py"
    judge_script.write_text(
        judge_script.read_text(encoding="utf-8") + "\n# tampered\n", encoding="utf-8"
    )
    tamper_res = verification_harness_kit.verify_harness(project)
    assert tamper_res["status"] == "fail"
    assert tamper_res["returncode"] == 2
    assert "[LOCK CHECK] FAIL" in tamper_res["stdout"]

    # Explicit owner re-lock restores passing verification + flight log appends cleanly.
    lock_res = verification_harness_kit.lock_harness(project)
    assert lock_res["status"] == "locked"
    assert verification_harness_kit.verify_harness(project)["status"] == "pass"

    log_res = verification_harness_kit.append_flight_log(
        project,
        title="Tranche 3 harness check",
        summary="Verified lock tamper detection and AST guardrails.",
        commit_sha="deadbeef1234",
    )
    assert log_res["status"] == "appended"
    log_text = Path(log_res["flight_log"]).read_text(encoding="utf-8")
    assert "Tranche 3 harness check (`deadbeef1234`)" in log_text
    assert (
        json.loads(
            (
                project / ".anisguard-harness" / "eval-judge" / "judge_config.json"
            ).read_text(encoding="utf-8")
        )["project"]
        == "SampleApp"
    )
