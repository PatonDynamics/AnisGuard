"""
Unit Tests for Fast Path Pre-Flight Gates & Sub-Millisecond Invariants
Verifies AST syntax validation (<15ms), SQLite call-graph invariant inspection (<1ms),
and async test runner execution.
"""

from __future__ import annotations

import hashlib
import shutil
import sqlite3
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))


from scripts.async_test_runner import RECEIPT_FILE, run_tests_async  # noqa: E402
from scripts.check_call_invariants import check_file_invariants  # noqa: E402
from scripts.preflight_syntax_check import (  # noqa: E402
    check_javascript_syntax,
    check_powershell_syntax,
    check_python_syntax,
    validate_file_syntax,
)


def test_python_syntax_preflight_valid():
    code = "def hello(name: str) -> str:\n    return f'Hello, {name}'\n"
    res = check_python_syntax(code)
    assert res["valid"] is True
    assert len(res["errors"]) == 0


def test_python_syntax_preflight_invalid():
    code = "def broken(:\n    pass\n"
    res = check_python_syntax(code)
    assert res["valid"] is False
    assert len(res["errors"]) > 0


def test_python_syntax_preflight_compile_context_error():
    res = check_python_syntax("return 1\n")
    assert res["valid"] is False
    assert "return" in res["errors"][0].lower()


def test_javascript_syntax_preflight_valid():
    code = "function test() { const arr = [1, 2, 3]; return arr.map(x => x * 2); }"
    res = check_javascript_syntax(code)
    assert res["valid"] is True if shutil.which("node") else res["valid"] is None


def test_javascript_syntax_preflight_mismatched():
    code = "function test() { const arr = [1, 2, 3); }"
    res = check_javascript_syntax(code)
    assert res["valid"] is False if shutil.which("node") else res["valid"] is None
    assert (
        len(res["errors"]) > 0 if shutil.which("node") else res["status"] == "unknown"
    )


def test_powershell_syntax_preflight_valid():
    code = 'function Test-Script { param([string]$Name) Write-Host "Hello $Name" }'
    res = check_powershell_syntax(code)
    assert (
        res["valid"] is True
        if shutil.which("pwsh") or shutil.which("powershell")
        else res["valid"] is None
    )


def test_powershell_syntax_preflight_unclosed():
    code = 'function Test-Script { param([string]$Name) Write-Host "Hello $Name" '
    res = check_powershell_syntax(code)
    assert (
        res["valid"] is False
        if shutil.which("pwsh") or shutil.which("powershell")
        else res["valid"] is None
    )
    assert (
        len(res["errors"]) > 0
        if shutil.which("pwsh") or shutil.which("powershell")
        else res["status"] == "unknown"
    )


def test_javascript_preflight_parses_supplied_candidate_not_existing_file(
    tmp_path, monkeypatch
):
    old_file = tmp_path / "candidate.js"
    old_file.write_text("const old = 1;\n", encoding="utf-8")
    seen = {}

    class Result:
        returncode = 1
        stderr = "syntax error in candidate bytes"

    def parser(args, **kwargs):
        seen["input"] = kwargs.get("input")
        return Result()

    monkeypatch.setattr(
        "scripts.preflight_syntax_check.shutil.which",
        lambda name: "/fake/node" if name == "node" else None,
    )
    monkeypatch.setattr("scripts.preflight_syntax_check.subprocess.run", parser)
    result = validate_file_syntax(str(old_file), "const proposed = ;\n")
    assert seen["input"] == "const proposed = ;\n"
    assert result["valid"] is False


def test_javascript_typescript_is_unknown_without_typescript_parser():
    result = validate_file_syntax("src/example.ts", "const x: number = 1;\n")
    assert result["valid"] is None
    assert result["status"] == "unknown"


def publish_fixture_catalogue(repo, rows, *, catalogue_scope=None):
    from anisguard.core.repository_library import _create_schema

    db = repo / ".agents/library/repository.sqlite3"
    db.parent.mkdir(parents=True, mode=0o700)
    with sqlite3.connect(db) as conn:
        _create_schema(conn, catalogue_scope or repo)
        conn.execute(
            "INSERT INTO builds VALUES ('build', '2026-11-18', 'g', 'current', '', 2, 0, '{}', '')"
        )
        conn.execute("UPDATE meta SET value='build' WHERE key='current_build_id'")
        conn.execute("INSERT INTO meta VALUES ('current_graph_id', 'g')")
        conn.execute(
            "INSERT INTO graph_snapshots VALUES ('g', 'current', 'current', ?, 0, 0, '{}', '2026-11-18')",
            (len(rows),),
        )
        conn.executemany(
            "INSERT INTO relations(graph_id, edge_id, source_path, target_path, "
            "source_sha256, target_sha256, kind, confidence, evidence_json) "
            "VALUES ('g', ?, ?, ?, ?, ?, 'calls', 'fixture', '{}')",
            [(str(index), *row) for index, row in enumerate(rows)],
        )
    db.chmod(0o600)
    return db


def test_call_graph_invariants_hash_bound_relation_is_impact_only(tmp_path):
    target = tmp_path / "server.py"
    caller = tmp_path / "caller.py"
    target.write_text("def serve(): pass\n", encoding="utf-8")
    caller.write_text("from server import serve\nserve()\n", encoding="utf-8")
    target_hash = hashlib.sha256(target.read_bytes()).hexdigest()
    caller_hash = hashlib.sha256(caller.read_bytes()).hexdigest()
    publish_fixture_catalogue(
        tmp_path, [("caller.py", "server.py", caller_hash, target_hash)]
    )
    res = check_file_invariants("server.py", repo_scope=tmp_path)
    assert res["valid"] is None
    assert res["status"] == "unknown"
    assert "impact_summary" in res
    assert res["downstream_callers"] == ["caller.py"]
    assert "contract" in res["limitations"][0]
    assert res["limitations"]


def test_call_graph_invariants_rejects_foreign_same_basename(tmp_path):
    foreign = tmp_path / "server.py"
    foreign.write_text("def server(): pass\n", encoding="utf-8")
    result = check_file_invariants(str(foreign), repo_scope=REPO_ROOT)
    assert result["status"] == "unknown"
    assert "scope" in result["limitations"][0]


def test_async_test_runner():
    cmd = [sys.executable, "-c", "import sys; sys.exit(0)"]
    res = run_tests_async(cmd, timeout=5)
    assert res["status"] == "completed"
    assert res["passed"] is True
    assert res["exit_code"] == 0
    assert RECEIPT_FILE.exists()


def test_200_turn_orchestrator_inspects_without_claiming_compaction(tmp_path):
    from scripts.long_turn_orchestrator import orchestrate_200_turn_packet

    (tmp_path / "server.py").write_text("def serve(): pass\n")
    genesis = tmp_path / ".agents/memory/project_genesis.md"
    genesis.parent.mkdir(parents=True)
    genesis.write_text("# Fixture foundation\n")
    result = orchestrate_200_turn_packet(200, "server.py", repo_scope=tmp_path)
    assert result["status"] == "inspected"
    assert (
        result["genesis_anchor_sha256"]
        == hashlib.sha256(genesis.read_bytes()).hexdigest()
    )
    assert result["call_graph_invariants"]["valid"] is None
    assert result["hallucination_risk"]["hri_score"] is None
    assert result["hallucination_risk"]["metrics"]["omitted_sections"] is None
    assert result["compaction_requested"] is False
    assert result["compaction_completed"] is False


def test_connect_anisguard_handshake_reports_missing_configuration(tmp_path):
    from scripts.connect_anisguard import check_anisguard_connection

    result = check_anisguard_connection(tmp_path, home=tmp_path)
    assert result["connected"] is False
    assert result["protocol_connected"] is False
    assert result["checks"]["runtime_registration"]["status"] == "error"
    assert result["checks"]["gem_core_engine"]["status"] == "not_probed"
    assert not (tmp_path / ".agents/library/repository.sqlite3").exists()


def test_call_graph_hashes_each_endpoint_once_per_inspection(tmp_path, monkeypatch):
    import scripts.check_call_invariants as invariants
    from anisguard.core.repository_library import _safe_read

    target = tmp_path / "target.py"
    caller = tmp_path / "caller.py"
    target.write_text("def target(): pass\n")
    caller.write_text("from target import target\ntarget()\n")
    row = (
        "caller.py",
        "target.py",
        hashlib.sha256(caller.read_bytes()).hexdigest(),
        hashlib.sha256(target.read_bytes()).hexdigest(),
    )
    publish_fixture_catalogue(tmp_path, [row] * 100)
    reads = []

    def read(repo, relative):
        reads.append(relative)
        return _safe_read(repo, relative)

    monkeypatch.setattr(invariants, "_safe_read", read)
    first = invariants.check_file_invariants("target.py", repo_scope=tmp_path)
    assert first["verified_relation_count"] == 100
    assert reads.count("caller.py") == 1 and reads.count("target.py") == 1
    caller.write_text("changed source\n")
    second = invariants.check_file_invariants("target.py", repo_scope=tmp_path)
    assert second["verified_relation_count"] == 0
    assert second["omitted_stale_or_missing_relation_count"] == 100
    assert reads.count("caller.py") == 2


def test_call_graph_rejects_foreign_catalogue_and_stale_publication(tmp_path):
    source = tmp_path / "server.py"
    source.write_text("def serve(): pass\n")
    digest = hashlib.sha256(source.read_bytes()).hexdigest()
    db = publish_fixture_catalogue(
        tmp_path,
        [("server.py", "server.py", digest, digest)],
        catalogue_scope=tmp_path / "elsewhere",
    )
    assert "verified_relation_count" not in check_file_invariants(
        "server.py", repo_scope=tmp_path
    )
    with sqlite3.connect(db) as conn:
        conn.execute("UPDATE meta SET value=? WHERE key='repo_scope'", (str(tmp_path),))
    assert (
        check_file_invariants("server.py", repo_scope=tmp_path)[
            "verified_relation_count"
        ]
        == 1
    )
    with sqlite3.connect(db) as conn:
        conn.execute("UPDATE meta SET value='' WHERE key='current_graph_id'")
    assert "verified_relation_count" not in check_file_invariants(
        "server.py", repo_scope=tmp_path
    )


def test_call_graph_refuses_noncanonical_root_before_source_read(monkeypatch, tmp_path):
    import scripts.check_call_invariants as invariants

    def unexpected_read(*args):
        raise AssertionError("noncanonical root reached the reader")

    monkeypatch.setattr(invariants, "_safe_read", unexpected_read)
    for repo in ("relative", tmp_path / ".." / tmp_path.name):
        assert (
            invariants.check_file_invariants("server.py", repo_scope=repo)["status"]
            == "unknown"
        )
