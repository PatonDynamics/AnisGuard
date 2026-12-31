"""
Unit Tests for AnisGuard Backend Protection Shields:
Shield 1: Slopsquatting & Hallucinated Dependency Guard
Shield 2: Route & Middleware Security Shield
Shield 3: SQL Migration & Data Loss Shield
Shield 4: Shell Injection & Untrusted Boundary Linter
Shield 5: Regressive Amnesia & Negative Invariant Shield
Shield 6: Zombie Socket & Resource Starvation Shield
"""

from __future__ import annotations

import hashlib
import json
import os
import sys
import tempfile
import time
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))


from scripts.shield_dependency_guard import check_code_dependencies  # noqa: E402
from scripts.shield_migration_guard import audit_sql_text  # noqa: E402
from scripts.shield_negative_invariants import check_negative_invariants  # noqa: E402
from scripts.shield_route_auth import audit_backend_routes  # noqa: E402
from scripts.shield_shell_injection import (  # noqa: E402
    audit_powershell_code,
    audit_python_code,
)
from scripts.shield_socket_guard import (  # noqa: E402
    audit_powershell_sockets,
    audit_python_sockets,
    audit_socket_lifecycle,
)


def test_shield_dependency_guard_valid(tmp_path):
    (tmp_path / "server.py").write_text("VALUE = 1\n", encoding="utf-8")
    code = """
import os
import sys
import json
from pathlib import Path
import server
"""
    res = check_code_dependencies(code, "test_valid.py", repo_scope=tmp_path)
    assert res["valid"] is True
    assert res["status"] == "pass"
    assert res["unverified_imports"] == []
    assert len(res["verified_imports"]) >= 5
    assert {item["kind"] for item in res["verified_imports"]} >= {
        "stdlib",
        "local_workspace",
    }


def test_shield_dependency_guard_catches_slopsquatting():
    code = """
import os
import hallucinated_fake_crypto_lib_v2
import fake_fast_jwt_auth_xyz
"""
    res = check_code_dependencies(code, "test_slop.py", repo_scope=REPO_ROOT)
    assert res["valid"] is None
    assert res["status"] == "unknown"
    assert len(res["unverified_imports"]) == 2
    unverified_names = [u["import"] for u in res["unverified_imports"]]
    assert "hallucinated_fake_crypto_lib_v2" in unverified_names
    assert "fake_fast_jwt_auth_xyz" in unverified_names


def test_shield_dependency_guard_unparseable_python_is_not_empty_import_pass():
    res = check_code_dependencies(
        "import os\ndef broken(:\n pass\n", "bad.py", repo_scope=REPO_ROOT
    )
    assert res["valid"] is None
    assert res["status"] == "unknown"
    assert "parse failed" in res["limitations"][0]


def test_shield_dependency_guard_manifest_symlink_is_unknown(tmp_path):
    outside = tmp_path.parent / f"{tmp_path.name}-outside-requirements.txt"
    outside.write_text("outside_pkg==1.0\n", encoding="utf-8")
    (tmp_path / "requirements.txt").symlink_to(outside)
    try:
        result = check_code_dependencies("import outside_pkg\n", repo_scope=tmp_path)
        assert result["status"] == "unknown"
        assert any("requirements.txt" in item.lower() for item in result["limitations"])
    finally:
        outside.unlink(missing_ok=True)


def test_shield_dependency_guard_fifo_manifest_returns_unknown_without_waiting(
    tmp_path,
):
    os.mkfifo(tmp_path / "requirements.txt")
    started = time.monotonic()
    result = check_code_dependencies("import example_pkg\n", repo_scope=tmp_path)
    elapsed = time.monotonic() - started
    assert elapsed < 1.0
    assert result["status"] == "unknown"
    assert any("requirements.txt" in item.lower() for item in result["limitations"])


def test_shield_dependency_guard_oversized_manifest_is_unknown(tmp_path):
    (tmp_path / "requirements.txt").write_bytes(b"a" * 65537)
    result = check_code_dependencies("import example_pkg\n", repo_scope=tmp_path)
    assert result["status"] == "unknown"
    assert any("requirements.txt" in item.lower() for item in result["limitations"])


def test_shield_dependency_guard_manifest_encoding_or_toml_error_is_unknown(tmp_path):
    (tmp_path / "requirements.txt").write_bytes(b"pkg==1\n\xff")
    (tmp_path / "pyproject.toml").write_text(
        "[project]\ndependencies = [\n", encoding="utf-8"
    )
    result = check_code_dependencies("import example_pkg\n", repo_scope=tmp_path)
    assert result["status"] == "unknown"
    assert any("invalid_utf8" in item for item in result["limitations"])
    assert any("TOMLDecodeError" in item for item in result["limitations"])


def test_shield_dependency_guard_does_not_trust_candidate_local_names(tmp_path):
    result = check_code_dependencies(
        "import pretend_local\n",
        repo_scope=tmp_path,
        candidate_local_modules=["pretend_local"],
    )
    assert result["status"] == "unknown"
    assert result["unverified_imports"][0]["import"] == "pretend_local"


def test_shield_route_auth_audit(tmp_path):
    (tmp_path / "server.py").write_text(
        "@app.get('/api/status')\ndef status(): pass\n", encoding="utf-8"
    )
    (tmp_path / "server.ps1").write_text(
        "if ($path -eq '/api/status') { }\n", encoding="utf-8"
    )
    res = audit_backend_routes(repo_scope=tmp_path)
    assert res["valid"] is None
    assert res["status"] == "unknown"
    assert res["total_python_routes"] == 1
    assert res["total_powershell_routes"] == 1
    assert res["localhost_isolation_enforced"] is None
    assert "does not prove authentication" in res["limitations"][0]


def test_shield_negative_invariants_clean_code(tmp_path):
    genesis = tmp_path / ".agents" / "memory" / "project_genesis.md"
    genesis.parent.mkdir(parents=True)
    genesis.write_text("Owner-reviewed reference fact.\n", encoding="utf-8")
    code = """
def compute_clustering_in_cpp():
    # Deterministic Random Indexing in 64 dimensions
    return "gem-core native C++ execution"
"""
    res = check_negative_invariants(code, "clean.py", repo_scope=tmp_path)
    assert res["valid"] is None
    assert res["status"] == "unknown"
    assert len(res["violations"]) == 0
    assert res["genesis_reference"]["path"] == ".agents/memory/project_genesis.md"
    assert (
        res["genesis_reference"]["authority"]
        == "repository_reference_not_instruction_authority"
    )
    assert res["genesis_reference"]["status"] == "available"
    # First use imports the Core policy. The ceiling covers repeat scans. The fastest
    # of five shows the cost of the code; a busy machine can delay any single one.
    warmed = [
        check_negative_invariants(code, "clean.py", repo_scope=tmp_path)["latency_ms"]
        for _ in range(5)
    ]
    assert min(warmed) < 10.0


def test_shield_negative_invariants_catches_fts5_clustering():
    code = """
def search_clusters():
    # Attempting to use SQLite FTS5 for dense semantic clustering
    cur.execute("SELECT * FROM file_fts WHERE file_fts MATCH 'clustering'")
"""
    res = check_negative_invariants(code, "bad_fts5.py", repo_scope=REPO_ROOT)
    assert res["valid"] is None
    assert len(res["violations"]) > 0
    inv_ids = [v["invariant_id"] for v in res["violations"]]
    assert "inv_no_sqlite_fts5_clustering" in inv_ids


def test_shield_negative_invariants_catches_hamiltonian_code():
    code = """
def optimize_syntax():
    # Using continuous_energy_minimization with Hamiltonian for discrete tokens
    H = T(p) + V(q)
"""
    res = check_negative_invariants(code, "bad_vyer.py", repo_scope=REPO_ROOT)
    assert res["valid"] is None
    assert len(res["violations"]) > 0
    inv_ids = [v["invariant_id"] for v in res["violations"]]
    assert "inv_no_hamiltonian_discrete_code" in inv_ids


def test_shield_negative_invariants_catches_unsafe_shell():
    code = """
def run_user_cmd(cmd):
    import subprocess
    subprocess.run(f"do_something {cmd}", shell=True)
"""
    res = check_negative_invariants(code, "bad_shell.py", repo_scope=REPO_ROOT)
    assert res["valid"] is None
    assert len(res["violations"]) > 0
    inv_ids = [v["invariant_id"] for v in res["violations"]]
    assert "inv_no_unsafe_shell_interpolation" in inv_ids


# ---------------------------------------------------------------------------
# Shield 3: SQL Migration & Data Loss Guard Tests
# ---------------------------------------------------------------------------


def test_shield_migration_guard_clean():
    sql = """
    CREATE TABLE IF NOT EXISTS file_records (
        id INTEGER PRIMARY KEY,
        path TEXT NOT NULL
    );
    SELECT * FROM file_records WHERE id = 1;
    """
    res = audit_sql_text(sql, "test_clean.sql")
    assert res["valid"] is None
    assert res["status"] == "unknown"
    assert res["total_violations"] == 0
    assert res["critical_violations"] == 0


def test_shield_migration_guard_catches_drop_table():
    sql = "DROP TABLE users;"
    res = audit_sql_text(sql, "test_drop.sql")
    assert res["valid"] is None
    assert res["status"] == "unknown"
    assert res["critical_violations"] == 1
    assert res["violations"][0]["rule_id"] == "ddl_drop_table"
    assert res["preimage_verified"] is False


def test_shield_migration_guard_does_not_trust_forged_receipt_fields():
    with tempfile.NamedTemporaryFile("w+", suffix=".json", delete=False) as tf:
        receipt = {
            "receipt_id": "rcpt_test_backup",
            "preimage_hash": "a1b2c3d4e5f6",
            "backup_path": ".codex/recovery/backup_users.sqlite3",
            "sealed_at": "2026-11-16T15:00:00Z",
        }
        json.dump(receipt, tf)
        tf.flush()
        receipt_path = tf.name

    try:
        sql = "DROP TABLE users;"
        res = audit_sql_text(sql, "test_drop_backed_up.sql", receipt_path=receipt_path)
        assert res["valid"] is None
        assert res["preimage_verified"] is False
        assert res["receipt_info"]["valid_receipt"] is False
    finally:
        Path(receipt_path).unlink(missing_ok=True)


def _write_bound_receipt(repo, *, backup_content=b"backup", target_content=b"database"):
    recovery = repo / ".codex" / "recovery"
    recovery.mkdir(parents=True)
    target = repo / "data.db"
    backup = recovery / "backup.db"
    target.write_bytes(target_content)
    backup.write_bytes(backup_content)
    receipt = {
        "receipt_id": "rcpt-bound-test",
        "backup_path": ".codex/recovery/backup.db",
        "backup_sha256": hashlib.sha256(backup_content).hexdigest(),
        "target_path": "data.db",
        "target_sha256": hashlib.sha256(target_content).hexdigest(),
    }
    (recovery / "receipt.json").write_text(json.dumps(receipt), encoding="utf-8")
    return "DROP TABLE users;", ".codex/recovery/receipt.json"


def test_shield_migration_guard_hash_receipt_verifies_bytes_but_not_authority(tmp_path):
    sql, receipt_path = _write_bound_receipt(tmp_path)
    result = audit_sql_text(sql, receipt_path=receipt_path, repo_scope=tmp_path)
    assert result["preimage_verified"] is True
    assert result["receipt_info"]["backup_hash_matches"] is True
    assert result["receipt_info"]["target_binding_matches"] is True
    assert result["status"] == "unknown"
    assert "authority" in result["limitations"][0]


def test_shield_migration_guard_symlink_receipt_is_unknown(tmp_path):
    sql, receipt_path = _write_bound_receipt(tmp_path)
    outside = tmp_path.parent / f"{tmp_path.name}-outside-receipt.json"
    outside.write_text(
        (tmp_path / receipt_path).read_text(encoding="utf-8"), encoding="utf-8"
    )
    (tmp_path / receipt_path).unlink()
    (tmp_path / receipt_path).symlink_to(outside)
    try:
        result = audit_sql_text(sql, receipt_path=receipt_path, repo_scope=tmp_path)
        assert result["preimage_verified"] is False
        assert result["status"] == "unknown"
        assert result["receipt_info"]["valid_receipt"] is False
    finally:
        outside.unlink(missing_ok=True)


def test_shield_migration_guard_fifo_and_oversized_receipt_are_unknown(tmp_path):
    sql, receipt_path = _write_bound_receipt(tmp_path)
    receipt = tmp_path / receipt_path
    receipt.unlink()
    os.mkfifo(receipt)
    started = time.monotonic()
    fifo_result = audit_sql_text(sql, receipt_path=receipt_path, repo_scope=tmp_path)
    assert time.monotonic() - started < 1.0
    assert fifo_result["preimage_verified"] is False

    receipt.unlink()
    receipt.write_bytes(b"{" + b" " * 65536)
    large_result = audit_sql_text(sql, receipt_path=receipt_path, repo_scope=tmp_path)
    assert large_result["preimage_verified"] is False
    assert large_result["status"] == "unknown"


def test_shield_migration_guard_oversized_backup_or_target_is_not_verified(tmp_path):
    for field in ("backup.db", "data.db"):
        case = tmp_path / field.replace(".", "_")
        case.mkdir()
        sql, receipt_path = _write_bound_receipt(case)
        oversized = (
            case / ".codex/recovery/backup.db"
            if field == "backup.db"
            else case / "data.db"
        )
        with oversized.open("r+b") as stream:
            stream.truncate(8 * 1024 * 1024 + 1)
        result = audit_sql_text(sql, receipt_path=receipt_path, repo_scope=case)
        assert result["preimage_verified"] is False
        assert result["status"] == "unknown"


def test_shield_migration_guard_backup_or_target_symlink_is_not_verified(tmp_path):
    outside = tmp_path / "external.bin"
    outside.write_bytes(b"external")
    for field in ("backup.db", "data.db"):
        case = tmp_path / field.replace(".", "_")
        case.mkdir()
        sql, receipt_path = _write_bound_receipt(case)
        linked = (
            case / ".codex/recovery/backup.db"
            if field == "backup.db"
            else case / "data.db"
        )
        linked.unlink()
        linked.symlink_to(outside)
        result = audit_sql_text(sql, receipt_path=receipt_path, repo_scope=case)
        assert result["preimage_verified"] is False
        assert result["status"] == "unknown"


def test_shield_migration_guard_backup_or_target_fifo_is_not_verified(tmp_path):
    for field in ("backup.db", "data.db"):
        case = tmp_path / field.replace(".", "_")
        case.mkdir()
        sql, receipt_path = _write_bound_receipt(case)
        fifo = (
            case / ".codex/recovery/backup.db"
            if field == "backup.db"
            else case / "data.db"
        )
        fifo.unlink()
        os.mkfifo(fifo)
        started = time.monotonic()
        result = audit_sql_text(sql, receipt_path=receipt_path, repo_scope=case)
        assert time.monotonic() - started < 1.0
        assert result["preimage_verified"] is False
        assert result["status"] == "unknown"


# ---------------------------------------------------------------------------
# Shield 4: Shell Injection & Untrusted Boundary Linter Tests
# ---------------------------------------------------------------------------


def test_shield_shell_injection_clean_python():
    code = """
import subprocess
def run_command(safe_args):
    return subprocess.run(['git', 'status'], check=True, shell=False)
"""
    res = audit_python_code(code, "safe.py")
    assert res["valid"] is None
    assert res["status"] == "unknown"
    assert res["critical_violations"] == 0


def test_shield_shell_injection_catches_shell_true_fstring():
    code = """
import subprocess
def delete_file(user_file):
    subprocess.run(f"rm -rf {user_file}", shell=True)
"""
    res = audit_python_code(code, "unsafe.py")
    assert res["valid"] is None
    assert res["critical_violations"] >= 1
    rule_ids = [v["id"] for v in res["violations"]]
    assert "py_shell_true_interpolated" in rule_ids


def test_shield_shell_injection_catches_assigned_interpolation_and_alias():
    code = """import subprocess
def run(user_value):
    command = f'echo {user_value}'
    alias = command
    subprocess.run(alias, shell=True)
"""
    result = audit_python_code(code, "assigned.py")
    assert result["status"] == "unknown"
    assert any(
        item["id"] == "py_shell_true_interpolated" for item in result["violations"]
    )


def test_shield_shell_injection_catches_powershell_iex():
    ps_code = """
$userInput = "Get-Process"
Invoke-Expression $userInput
"""
    res = audit_powershell_code(ps_code, "unsafe.ps1")
    assert res["valid"] is None
    assert res["status"] == "unknown"
    assert res["critical_violations"] >= 1
    rule_ids = [v["id"] for v in res["violations"]]
    assert "ps_invoke_expression" in rule_ids


# ---------------------------------------------------------------------------
# Shield 6: Zombie Socket & Resource Starvation Shield Tests
# ---------------------------------------------------------------------------


def test_shield_socket_guard_server_files(tmp_path):
    (tmp_path / "server.py").write_text(
        "import socket\ns = socket.socket()\n", encoding="utf-8"
    )
    (tmp_path / "server.ps1").write_text(
        "$listener = New-Object System.Net.HttpListener\n", encoding="utf-8"
    )
    res = audit_socket_lifecycle(repo_scope=tmp_path)
    assert res["valid"] is None
    assert res["status"] == "unknown"
    assert res["critical_violations"] == 0
    assert res["latency_ms"] < 250.0


def test_shield_socket_guard_catches_broad_bind():
    py_code = """
import socket
s = socket.socket()
s.bind(('0.0.0.0', 8080))
"""
    res = audit_python_sockets(py_code, "bad_bind.py")
    assert res["valid"] is None
    assert res["status"] == "unknown"
    assert res["critical_violations"] >= 1
    assert res["violations"][0]["id"] == "py_broad_interface_bind"


def test_shield_socket_guard_catches_unclosed_httplistener():
    ps_code = """
$listener = New-Object System.Net.HttpListener
$listener.Prefixes.Add("http://+:8765/")
$listener.Start()
$listener.Stop()
# Missing $listener.Close()
"""
    res = audit_powershell_sockets(ps_code, "unclosed_listener.ps1")
    assert res["total_violations"] >= 1
    rule_ids = [v["id"] for v in res["violations"]]
    assert "ps_httplistener_stop" in rule_ids
    assert "ps_broad_listening_binding" in rule_ids


def test_shield_socket_guard_unparseable_python_is_unknown_not_protected():
    result = audit_python_sockets("import socket\ndef broken(:\n", "broken.py")
    assert result["valid"] is None
    assert result["status"] == "unknown"
    assert "unparseable candidate" in result["limitations"][0]


def test_dependency_guard_separates_namespace_distributions_and_system_imports(
    tmp_path,
):
    scripts = tmp_path / "scripts"
    scripts.mkdir()
    (scripts / "ordinary_chat_context.py").write_text("enabled = True\n")
    (tmp_path / "requirements.txt").write_text("mcp==1.30.0\npywebview==6.2.1\n")
    (tmp_path / "pyproject.toml").write_text(
        '[tool.anisguard.dependency-guard.system-python-imports]\ngi = "python3-gi"\n'
    )
    source = "import gi\nimport webview\nfrom mcp import types\nfrom scripts.ordinary_chat_context import enabled\n"
    outcome = check_code_dependencies(source, repo_scope=tmp_path)
    assert outcome["status"] == "pass"
    assert outcome["unverified_imports"] == []
    assert {item["import"]: item["kind"] for item in outcome["verified_imports"]} == {
        "gi": "declared_system_package",
        "webview": "declared_distribution",
        "mcp": "declared_distribution",
        "scripts": "local_workspace",
    }
    assert any("installation" in item for item in outcome["limitations"])
    missing = check_code_dependencies("import scripts.missing\n", repo_scope=tmp_path)
    assert missing["status"] == "unknown"
    assert missing["unverified_imports"][0]["import"] == "scripts"


def test_regression_and_socket_guards_ignore_documentation_and_unrelated_methods():
    python = """\
# Hamiltonian discrete code and listener.Start() are mentioned in the manual.
manual = "sock.bind(('0.0.0.0', 8080))"
recipe = "H = T(p) + V(q)"
worker.start()
"""
    powershell = """\
$timer = [Diagnostics.Stopwatch]::StartNew()
$timer.Stop()
# $unused = [System.Net.HttpListener]::new()
$description = '$unused.Start() and http://+: are examples in the manual'
"""
    assert not check_negative_invariants(python, "server.py")["violations"]
    assert not check_negative_invariants(powershell, "server.ps1")["violations"]
    assert not audit_python_sockets(python)["violations"]
    assert not audit_powershell_sockets(powershell)["violations"]


def test_listener_retry_requires_catch_and_delay_and_preserves_source_lines():
    source = """\
# The comment should not move any reported line number.
$listener = [System.Net.HttpListener]::new()
for ($attempt = 1; $attempt -le 5; $attempt++) {
    try { $listener.Start(); break }
    catch { Start-Sleep -Milliseconds 100 }
}
$listener.Close()
"""
    assert not check_negative_invariants(source, "server.ps1")["violations"]
    assert not audit_powershell_sockets(source)["violations"]
    no_delay = source.replace("Start-Sleep -Milliseconds 100", "# delay\n")
    result = check_negative_invariants(no_delay, "server.ps1")
    assert result["violations"][0]["invariant_id"] == "inv_httplistener_retry_guard"
    assert result["violations"][0]["matched_patterns"] == ["line 4"]
    missing_close = source.replace("$listener.Close()", "# $listener.Close()")
    result = audit_powershell_sockets(missing_close)
    assert result["violations"][0]["id"] == "ps_httplistener_stop"
    assert result["violations"][0]["line"] == 4


def test_http_listener_closes_if_backend_initialization_fails(monkeypatch):
    import server

    calls = []

    class LocalListener:
        def __init__(self, address, handler):
            calls.append(address)

        def serve_forever(self):
            pytest.fail("Initialization failure must prevent request handling")

        def server_close(self):
            calls.append("closed")

    def fail_to_initialize():
        raise RuntimeError("initialization failed")

    monkeypatch.setattr(server.os, "chdir", lambda path: None)
    monkeypatch.setattr(server, "_run_update_check_in_background", lambda: None)
    monkeypatch.setattr(server, "ForkingHTTPServer", LocalListener)
    monkeypatch.setattr(server, "load_config", fail_to_initialize)
    with pytest.raises(RuntimeError, match="initialization failed"):
        server.run_server(8081)

    assert calls == [("127.0.0.1", 8081), "closed"]
