from __future__ import annotations

import hashlib
import json
from datetime import datetime
from pathlib import Path

from anisguard.core.managed_change_validation import (
    collect_shield_report,
    validate_candidates,
)


def _record(repo: Path, rel: str, before: bytes, proposed: bytes) -> dict:
    (repo / rel).parent.mkdir(parents=True, exist_ok=True)
    (repo / rel).write_bytes(before)
    return {
        "path": rel,
        "before_bytes": before,
        "candidate_bytes": proposed,
        "before_sha256": hashlib.sha256(before).hexdigest(),
        "candidate_sha256": hashlib.sha256(proposed).hexdigest(),
    }


def test_candidate_validation_binds_exact_candidate_and_canonical_digest(tmp_path):
    before = b"import os\nvalue = 1\n"
    proposed = b"import os\nvalue = 2\n"
    record = _record(tmp_path, "src/example.py", before, proposed)

    report = validate_candidates(str(tmp_path), [record])

    assert report["overall_status"] == "unknown"
    assert report["checks"][0]["status"] == "pass"
    digest_input = dict(report)
    digest = digest_input.pop("report_sha256")
    canonical = json.dumps(digest_input, sort_keys=True, separators=(",", ":")).encode()
    assert digest == hashlib.sha256(canonical).hexdigest()
    assert (
        report["candidate_files"][0]["candidate_sha256"]
        == hashlib.sha256(proposed).hexdigest()
    )


def test_candidate_validation_fails_hash_drift_and_repo_disk_drift(tmp_path):
    before = b"value = 1\n"
    proposed = b"value = 2\n"
    record = _record(tmp_path, "src/example.py", before, proposed)
    record["candidate_sha256"] = "0" * 64
    report = validate_candidates(str(tmp_path), [record])
    assert report["overall_status"] == "fail"
    assert any(check["status"] == "fail" for check in report["checks"])

    record["candidate_sha256"] = hashlib.sha256(proposed).hexdigest()
    (tmp_path / "src/example.py").write_bytes(b"changed on disk\n")
    report = validate_candidates(str(tmp_path), [record])
    assert report["overall_status"] == "fail"
    assert any("disk" in str(check).lower() for check in report["checks"])


def test_candidate_python_compile_context_errors_are_deterministic_failures(tmp_path):
    before = b"x = 1\n"
    proposed = b"return 1\n"
    record = _record(tmp_path, "src/example.py", before, proposed)
    report = validate_candidates(str(tmp_path), [record])
    assert report["overall_status"] == "fail"
    assert any(
        check["id"].startswith("syntax.python:") and check["status"] == "fail"
        for check in report["checks"]
    )

    bad_encoding = b"# coding: made-up-codec\nx = 1\n"
    record = _record(tmp_path, "src/encoded.py", before, bad_encoding)
    report = validate_candidates(str(tmp_path), [record])
    assert report["overall_status"] == "fail"


def test_candidate_validation_refuses_path_escape_and_scope_mismatch(tmp_path):
    record = {
        "path": "../outside.py",
        "before_bytes": b"",
        "candidate_bytes": b"x",
        "before_sha256": hashlib.sha256(b"").hexdigest(),
        "candidate_sha256": hashlib.sha256(b"x").hexdigest(),
    }
    assert validate_candidates(str(tmp_path), [record])["overall_status"] == "fail"

    other = tmp_path / "other"
    other.mkdir()
    record = _record(tmp_path, "inside.py", b"x = 1\n", b"x = 2\n")
    assert validate_candidates(str(other), [record])["overall_status"] == "fail"


def test_candidate_validation_rejects_malformed_context_instead_of_defaulting(tmp_path):
    record = _record(tmp_path, "src/a.py", b"x = 1\n", b"x = 2\n")
    assert (
        validate_candidates(str(tmp_path), [record], context=[])["overall_status"]
        == "fail"
    )


def test_candidate_validation_never_calls_external_tools_and_unknown_is_explicit(
    tmp_path, monkeypatch
):
    before = b"const x = 1;\n"
    proposed = b"const x = ;\n"
    record = _record(tmp_path, "src/example.js", before, proposed)

    def forbidden(*args, **kwargs):
        raise AssertionError("candidate validation must not execute external tools")

    monkeypatch.setattr("subprocess.run", forbidden, raising=False)
    report = validate_candidates(str(tmp_path), [record])
    assert report["overall_status"] == "unknown"
    assert any(check["status"] == "unknown" for check in report["checks"])


def test_unchanged_dynamic_execution_and_research_comment_are_not_hard_failures(
    tmp_path,
):
    source = b'import os\nos.system("existing command")\n# Hamiltonian discrete-model research note\n'
    record = _record(tmp_path, "scripts/legacy.py", source, source)

    report = validate_candidates(str(tmp_path), [record])

    assert report["overall_status"] == "unknown"
    assert not any(check["status"] == "fail" for check in report["checks"])
    static = next(
        check for check in report["checks"] if check["id"].startswith("syntax.python:")
    )
    assert static["rules"]["shell.python"] == "unknown"


def test_candidate_validation_reports_omission_when_candidate_bound_exceeded(tmp_path):
    records = []
    for index in range(17):
        records.append(_record(tmp_path, f"src/{index:02}.py", b"x = 0\n", b"x = 1\n"))

    report = validate_candidates(str(tmp_path), records)

    assert report["overall_status"] == "unknown"
    bound = next(check for check in report["checks"] if check["id"] == "input.bound")
    assert bound["omitted_candidate_count"] == 1
    assert len(json.dumps(report, sort_keys=True).encode("utf-8")) < 12000


def test_shield_report_runs_the_six_static_checks_without_executing_inputs(
    tmp_path,
    monkeypatch,
):
    files = {
        "server.py": (
            "import unresolved_example_package\n"
            "import os\n"
            'os.system("never run")\n'
            'route = "/api/save"\n'
            "H = T(p) + V(q)\n"
        ),
        "server.ps1": 'if ($path -eq "/api/apply") { return }\n',
        "repository_library.py": (
            "def _create_schema(connection, root):\n"
            '    connection.executescript("DROP TABLE example;")\n'
        ),
    }
    for path, source in files.items():
        (tmp_path / path).write_text(source, encoding="utf-8")

    def no_process(*args, **kwargs):
        raise AssertionError("the shield report must not launch a process")

    monkeypatch.setattr("subprocess.Popen", no_process)
    monkeypatch.setattr("os.system", no_process)
    report = collect_shield_report(tmp_path.resolve())
    rows = {row["id"]: row for row in report["shields"]}

    assert report["repo_scope"] == str(tmp_path.resolve())
    assert report["read_only"] is True
    assert datetime.fromisoformat(report["checked_at"]).utcoffset() is not None
    assert report["source_sha256"] == {
        path: hashlib.sha256((tmp_path / path).read_bytes()).hexdigest()
        for path in files
    }
    assert [path.name for path in sorted(tmp_path.iterdir())] == sorted(files)
    assert {key: row["status"] for key, row in rows.items()} == {
        "dependency": "findings",
        "route_auth": "unavailable",
        "migration": "findings",
        "shell": "findings",
        "negative_invariants": "findings",
        "socket": "pass",
    }
    assert "2 route references" in rows["route_auth"]["summary"]
    assert rows["migration"]["scanned_paths"] == ["repository_library.py"]
    assert rows["migration"]["finding_count"] == 1
    assert rows["socket"]["finding_count"] == 0
    assert "never run" not in json.dumps(report)
    assert "unresolved_example_package" not in json.dumps(report)


def test_shield_report_refuses_linked_and_oversized_sources(tmp_path):
    repo = tmp_path / "repo"
    repo.mkdir()
    external_file = tmp_path / "external.py"
    external_file.write_text("print('outside')\n", encoding="utf-8")
    (repo / "server.py").symlink_to(external_file)
    (repo / "server.ps1").write_bytes(b"x" * (1024 * 1024 + 1))

    report = collect_shield_report(repo.resolve())

    assert not report["source_sha256"]
    assert report["unavailable_source_paths"] == ["server.ps1", "server.py"]
    assert len(report["shields"]) == 6
    assert {row["status"] for row in report["shields"]} == {"unavailable"}
    assert all(not row["scanned_paths"] for row in report["shields"])

    (repo / "mcp_server.py").write_bytes(b"import os\n")
    report = collect_shield_report(repo.resolve())
    rows = {row["id"]: row for row in report["shields"]}
    assert rows["shell"]["scanned_paths"] == ["mcp_server.py"]
    assert rows["shell"]["status"] == "unavailable"


def test_shield_report_distinguishes_parse_failure_from_clean_result(tmp_path):
    (tmp_path / "server.py").write_text("def bad syntax", encoding="utf-8")
    report = collect_shield_report(tmp_path.resolve())
    rows = {row["id"]: row for row in report["shields"]}
    assert rows["dependency"]["status"] == "unavailable"
    assert rows["shell"]["status"] == "unavailable"
    assert rows["socket"]["status"] == "unavailable"


def _panel_shield(repo, shield_id):
    report = collect_shield_report(repo.resolve())
    return next(row for row in report["shields"] if row["id"] == shield_id)


_PYTHON_ROUTE_FIXTURE = """\
from http.server import BaseHTTPRequestHandler, HTTPServer
from secrets import token_hex
API_TOKEN = token_hex(16)

class Handler(BaseHTTPRequestHandler):
    def do_POST(self):
        path = self.path
        if self.headers.get("X-AnisGuard-Token") != API_TOKEN:
            self.send_error(403)
            return
        self._dispatch_post(path, {})

    def _dispatch_post(self, path, params):
        routes = {"/api/demo": (self.handle_api_demo, ())}
        handler, args = routes[path]
        handler(*args)

HTTPServer(("127.0.0.1", 8080), Handler)
"""


_POWERSHELL_ROUTE_FIXTURE = """\
$listener = [System.Net.HttpListener]::new()
$listener.Prefixes.Add("http://localhost:$port/")
$listener.Start()
while ($listener.IsListening) {
    $context = $listener.GetContext()
    $request = $context.Request
    $path = $request.RawUrl.Split('?')[0]
    if ($null -eq $request.RemoteEndPoint -or
        -not [Net.IPAddress]::IsLoopback($request.RemoteEndPoint.Address) -or
        $request.Headers['Host'] -notin @("127.0.0.1:$port", "localhost:$port")) {
        Send-JsonResponse $response @{ error = "Local host required" } 403
        continue
    }
    $isPostMutator = $false
    if ($path -in @('/api/demo/write')) {
        $isPostMutator = $true
    }
    if ($isPostMutator -and $request.HttpMethod -cne 'POST') {
        Send-JsonResponse $response @{ error = "POST required" } 405
        continue
    }
    if ($request.HttpMethod -ceq 'POST') {
        if (-not [string]::Equals($request.Headers["X-AnisGuard-Token"], $apiToken, [StringComparison]::Ordinal)) {
            Send-JsonResponse $response @{ error = "Token required" } 403
            continue
        }
    }
    if ($path -eq '/api/demo/write') {
        Send-JsonResponse $response @{ success = $true } 200
    }
}
"""


def test_route_guard_checks_listener_and_token_before_python_dispatch(tmp_path):
    source = tmp_path / "server.py"
    source.write_text(_PYTHON_ROUTE_FIXTURE)
    assert _panel_shield(tmp_path, "route_auth")["status"] == "pass"

    source.write_text(
        _PYTHON_ROUTE_FIXTURE.replace(
            "            self.send_error(403)\n            return",
            "            self.send_error(403)",
        ).replace('"127.0.0.1"', '"0.0.0.0"')
    )
    row = _panel_shield(tmp_path, "route_auth")
    assert row["status"] == "findings"
    assert row["finding_count"] == 2
    assert "non-loopback" in row["summary"]
    assert "lacked a verified mutation guard" in row["summary"]


def test_route_guard_checks_powershell_classifier_case_semantics(tmp_path):
    source = tmp_path / "server.ps1"
    source.write_text(_POWERSHELL_ROUTE_FIXTURE)
    assert _panel_shield(tmp_path, "route_auth")["status"] == "pass"

    source.write_text(
        _POWERSHELL_ROUTE_FIXTURE.replace(
            "$path -in @('/api/demo/write')", "$path.StartsWith('/api/demo/')"
        )
    )
    row = _panel_shield(tmp_path, "route_auth")
    assert row["status"] == "findings"
    assert row["finding_count"] == 1
    assert "broader case matching" in row["summary"]

    source.write_text(
        _POWERSHELL_ROUTE_FIXTURE.replace(
            "$path -in @('/api/demo/write')",
            "$path.StartsWith('/api/demo/', [StringComparison]::OrdinalIgnoreCase)",
        )
    )
    assert _panel_shield(tmp_path, "route_auth")["status"] == "pass"


def test_route_guard_requires_ordinal_token_and_loopback_before_powershell_dispatch(
    tmp_path,
):
    source = tmp_path / "server.ps1"
    for original, replacement in (
        ("[StringComparison]::Ordinal)", "[StringComparison]::OrdinalIgnoreCase)"),
        (
            "::IsLoopback($request.RemoteEndPoint.Address)",
            "::IsLoopback($request.LocalEndPoint.Address)",
        ),
    ):
        source.write_text(_POWERSHELL_ROUTE_FIXTURE.replace(original, replacement))
        row = _panel_shield(tmp_path, "route_auth")
        assert row["status"] == "findings"
        assert row["finding_count"] == 1
        assert "lacked a verified mutation guard" in row["summary"]


def test_route_guard_recognizes_leading_powershell_get_post_guards(tmp_path):
    from scripts.shield_route_auth import audit_powershell_server_routes

    branch = """
    if ($path -ceq '/api/demo/peer') {
        if (-not [string]::Equals($request.Headers["X-AnisGuard-Token"], $apiToken, [StringComparison]::Ordinal)) {
            Send-JsonResponse $response @{ success = $false } 403
            continue
        }
        if ($request.HttpMethod -cnotin @('GET', 'POST')) {
            $response.Headers['Allow'] = 'GET, POST'
            Send-JsonResponse $response @{ success = $false } 405
            continue
        }
        Send-JsonResponse $response @{ success = $true } 200
    }
"""
    fixture = _POWERSHELL_ROUTE_FIXTURE.rstrip().removesuffix("}")

    def status(content):
        rows = audit_powershell_server_routes(content, repo_scope=tmp_path)
        peer = next(row for row in rows if row["endpoint"] == "/api/demo/peer")
        return peer["authorization_status"]

    assert status(fixture + branch + "}\n") == "verified"
    for original, replacement in (
        ("::Ordinal)", "::OrdinalIgnoreCase)"),
        ("@('GET', 'POST')", "@('get', 'POST')"),
        ("['Allow'] = 'GET, POST'", "['Allow'] = 'GET'"),
        ("403\n            continue", "403"),
        ("success = $false } 403", "message = Get-UnreviewedStatus } 403"),
        ("success = $false } 405", 'message = "Method $request is not allowed" } 405'),
        (
            "        if (-not [string]",
            "        Send-UnreviewedResponse\n        if (-not [string]",
        ),
    ):
        assert (
            status(fixture + branch.replace(original, replacement) + "}\n") == "unknown"
        )
    without_loopback = fixture.replace(
        "::IsLoopback($request.RemoteEndPoint.Address)",
        "::IsLoopback($request.LocalEndPoint.Address)",
    )
    assert status(without_loopback + branch + "}\n") == "missing"


def test_route_guard_recognizes_only_response_only_powershell_stubs(tmp_path):
    from scripts.shield_route_auth import audit_powershell_server_routes

    branch = """
    if ($path -ceq '/api/demo/unavailable') {
        Send-JsonResponse $response @{
            supported = $false
            message = 'Unavailable; this text is only diagnostic.'
            repo_scope = [IO.Path]::GetFullPath($PSScriptRoot)
        } 501
    }
"""
    source = _POWERSHELL_ROUTE_FIXTURE.rstrip().removesuffix("}") + branch + "}\n"
    with_extra_work = source.replace(
        "supported = $false",
        """message_from_backend = Get-ExampleStatus
            supported = $false""",
    )
    for content, expected in [(source, "not_applicable"), (with_extra_work, "unknown")]:
        rows = audit_powershell_server_routes(content, repo_scope=tmp_path)
        route = next(row for row in rows if row["endpoint"] == "/api/demo/unavailable")
        assert route["authorization_status"] == expected


def test_route_guard_does_not_treat_powershell_comments_as_guards(tmp_path):
    source = tmp_path / "server.ps1"
    source.write_text(
        _POWERSHELL_ROUTE_FIXTURE.replace(
            """        if (-not [string]::Equals($request.Headers["X-AnisGuard-Token"], $apiToken, [StringComparison]::Ordinal)) {
            Send-JsonResponse $response @{ error = "Token required" } 403
            continue
        }
""",
            """        <#
        if (-not [string]::Equals($request.Headers["X-AnisGuard-Token"], $apiToken, [StringComparison]::Ordinal)) {
            Send-JsonResponse $response @{ error = "Token required" } 403
            continue
        }
        #>
""",
            1,
        ).replace("http://localhost:", "http://*:")
    )
    row = _panel_shield(tmp_path, "route_auth")
    assert row["status"] == "findings"
    assert row["finding_count"] == 2


def test_migration_guard_verifies_only_latest_selected_project_receipt(
    tmp_path, monkeypatch
):
    from anisguard.core.backup_manager import BackupManager

    monkeypatch.setenv("ANISGUARD_STATE_DIR", str(tmp_path / "local_state"))
    repo = tmp_path / "repo"
    repo.mkdir()
    (repo / "migration.sql").write_text("CREATE TABLE users (id INTEGER);\n")
    absent = _panel_shield(repo, "migration")
    assert absent["status"] == "pass"
    assert "No eligible file-recovery receipt" in absent["summary"]
    assert not (tmp_path / "local_state").exists()

    manager = BackupManager()
    target = repo / "private-settings.json"
    target.write_bytes(b"original")
    backup_path = Path(manager.backup_file(str(target)))
    receipt = manager.record_change("MODIFY", str(target), str(backup_path))
    target.write_bytes(b"changed")
    assert manager.finalize_change(receipt["id"])
    outside = tmp_path / "foreign-secret.txt"
    outside.write_bytes(b"outside")
    manager.record_change("CREATE", str(outside))
    changelog = Path(manager.changelog_file)
    before = changelog.read_bytes()

    ready = _panel_shield(repo, "migration")
    assert ready["status"] == "pass"
    assert "Verified the latest eligible file-recovery receipt" in ready["summary"]
    assert str(target) not in json.dumps(ready)
    assert str(outside) not in json.dumps(ready)
    assert changelog.read_bytes() == before

    backup_path.write_bytes(b"corrupted preimage")
    drifted = _panel_shield(repo, "migration")
    assert drifted["status"] == "findings"
    assert drifted["finding_count"] == 1
    assert "incomplete or changed evidence" in drifted["summary"]
    assert changelog.read_bytes() == before
    assert target.read_bytes() == b"changed"


def _approve_core_source_record(repo, rule, ordinal=1):
    core = repo / ".agents" / "memory" / "core_memory.md"
    core.parent.mkdir(exist_ok=True, parents=True)
    before = core.read_bytes() if core.exists() else b"# Core Memory\n"
    record_id = f"hela-consolidation-{ordinal:06}"
    receipt_id = f"hela-consolidation-receipt-{ordinal:06}"
    after = (
        before
        + (
            f"\n### Reviewed HeLa semantic {record_id}\n"
            "- Status: approved\n"
            "- Summary: [NEGATIVE CONSTRAINT] " + json.dumps(rule) + "\n"
            "- Evidence: Explicit source-rule test.\n"
            "- Source: reviewed_hela_consolidation\n"
        ).encode()
    )
    core.write_bytes(after)
    receipt = core.parent / ".hela-consolidation-recovery" / receipt_id
    receipt.mkdir(parents=True)
    (receipt / "target.before").write_bytes(before)
    (receipt / "target.after").write_bytes(after)
    (receipt / "RECEIPT.txt").write_text(
        "ANISGUARD_HELA_CONSOLIDATION_RECEIPT_V1\n"
        "status=applied\n"
        f"receipt_id={receipt_id}\n"
        f"candidate_id={record_id}\n"
        "decision=approve\n"
        "promotion_target=core\n"
        f"candidate_sha256={'1' * 64}\n"
        f"target_pre_sha256={hashlib.sha256(before).hexdigest()}\n"
        f"target_post_sha256={hashlib.sha256(after).hexdigest()}\n"
        "source_receipt=-\n"
        "created_at=2026-11-18T00:00:00Z\n"
    )
    return core, receipt


def test_regression_guard_requires_approved_exact_source_rule(tmp_path):
    rule = {
        "text": "Avoid the retired fixture mode.",
        "source_check": {"contains": "retired_fixture_mode", "paths": ["server.py"]},
    }
    core, receipt = _approve_core_source_record(tmp_path, rule)
    (tmp_path / "server.py").write_text("retired_fixture_mode = True\n")
    (tmp_path / "mcp_server.py").write_text("retired_fixture_mode = True\n")
    row = _panel_shield(tmp_path, "negative_invariants")
    assert row["status"] == "findings"
    assert row["finding_count"] == 1
    assert "1 approved Core Memory source rules" in row["summary"]
    assert "retired_fixture_mode" not in json.dumps(row)

    saved = core.read_bytes()
    core.write_bytes(saved.replace(b"retired fixture mode", b"drifted fixture mode"))
    row = _panel_shield(tmp_path, "negative_invariants")
    assert row["finding_count"] == 0 and row["status"] == "unavailable"
    assert "approval evidence was unavailable or changed" in row["summary"]
    core.write_bytes(saved)
    (receipt / "target.before").write_bytes(b"unbound preimage")
    row = _panel_shield(tmp_path, "negative_invariants")
    assert row["finding_count"] == 0 and row["status"] == "unavailable"


def test_regression_guard_never_treats_approved_request_words_as_source_rules(tmp_path):
    _approve_core_source_record(
        tmp_path,
        {"text": "Avoid the deprecated mode.", "conditions": {"words_any": ["legacy"]}},
    )
    (tmp_path / "server.py").write_text("legacy = True\n")
    row = _panel_shield(tmp_path, "negative_invariants")
    assert row["status"] == "pass"
    assert row["finding_count"] == 0
    assert "0 approved Core Memory source rules" in row["summary"]
    assert "1 active approved Core Memory records" in row["summary"]


def test_route_guard_keeps_direct_handlers_and_ambiguous_guard_shapes(tmp_path):
    from scripts.shield_route_auth import audit_backend_routes

    source = tmp_path / "server.py"
    assertion = '        if self.headers.get("X-AnisGuard-Token") != API_TOKEN:'
    source.write_text(
        _PYTHON_ROUTE_FIXTURE.replace(
            assertion,
            '        if path == "/api/direct":\n'
            "            self.handle_api_direct()\n"
            "            return\n" + assertion,
        )
    )
    row = audit_backend_routes(repo_scope=tmp_path)
    assert row["status"] == "findings"
    assert row["unprotected_mutating_routes"] == ["/api/direct"]

    source.write_text(
        _PYTHON_ROUTE_FIXTURE.replace(
            assertion,
            assertion + "\n"
            "            if self.pending:\n"
            "                self._dispatch_post(path, {})",
        )
    )
    row = audit_backend_routes(repo_scope=tmp_path)
    assert row["status"] == "unknown"
    assert row["route_inventory_complete"] is False


def test_regression_guard_reads_only_bounded_approved_extra_source_paths(tmp_path):
    src = tmp_path / "src"
    src.mkdir()
    source = src / "example.py"
    source.write_text("retired_fixture_mode = 1\n")
    _approve_core_source_record(
        tmp_path,
        {
            "text": "Avoid the retired fixture mode.",
            "source_check": {
                "contains": "retired_fixture_mode",
                "paths": ["src/example.py", ".private/notes.md"],
            },
        },
    )
    report = collect_shield_report(tmp_path.resolve())
    row = next(row for row in report["shields"] if row["id"] == "negative_invariants")
    assert row["finding_count"] == 1
    assert row["scanned_paths"] == ["src/example.py"]
    assert report["source_sha256"] == {
        "src/example.py": hashlib.sha256(source.read_bytes()).hexdigest(),
    }
    assert "1 approved source paths could not be scanned" in row["summary"]
    assert ".private" not in json.dumps(report)

    source.write_bytes(b"x" * (256 * 1024 + 1))
    row = _panel_shield(tmp_path, "negative_invariants")
    assert row["status"] == "unavailable"
    assert "2 approved Core Memory source paths could not be scanned" in row["summary"]


def test_core_source_rules_use_external_state_only_for_its_bound_repository(
    tmp_path, monkeypatch
):
    from anisguard.core import storage_layout

    external = tmp_path / "external"
    core, _ = _approve_core_source_record(
        external,
        {
            "text": "Avoid the retired fixture mode.",
            "source_check": {
                "contains": "retired_fixture_mode",
                "paths": ["server.py"],
            },
        },
    )
    bound, other = tmp_path / "bound", tmp_path / "other"
    for root in (bound, other):
        root.mkdir()
        (root / "server.py").write_text("retired_fixture_mode = True\n")
    monkeypatch.setattr(storage_layout, "_PROCESS_STATE_ROOT", str(core.parent.parent))
    monkeypatch.setenv("ANISGUARD_REPO_ROOT", str(bound))

    assert _panel_shield(bound, "negative_invariants")["finding_count"] == 1
    assert _panel_shield(other, "negative_invariants")["finding_count"] == 0


def test_powershell_classifiers_do_not_widen_literal_like_to_a_prefix(tmp_path):
    source = tmp_path / "server.ps1"
    source.write_text(
        _POWERSHELL_ROUTE_FIXTURE.replace(
            "$path -in @('/api/demo/write')", "$path -like '/api/demo/'"
        )
    )
    row = _panel_shield(tmp_path, "route_auth")
    assert row["status"] == "unavailable"
    assert row["finding_count"] == 0


def test_scoped_delete_recovery_requires_an_existing_target_parent(
    tmp_path, monkeypatch
):
    from anisguard.core.backup_manager import BackupManager

    monkeypatch.setenv("ANISGUARD_STATE_DIR", str(tmp_path / "state"))
    repo = tmp_path / "project"
    repo.mkdir()
    parent = repo / "subfolder"
    parent.mkdir()
    target = parent / "settings.json"
    target.write_bytes(b"previous contents")
    manager = BackupManager()
    backup = manager.backup_file(str(target))
    receipt = manager.record_change("DELETE", str(target), backup)
    target.unlink()
    assert manager.finalize_change(receipt["id"])
    assert manager.preview_undo(repo_scope=repo)["available"] is True

    parent.rmdir()
    preview = manager.preview_undo(repo_scope=repo)
    assert preview["available"] is False
    assert preview["state"] == "receipt_invalid"
    assert not parent.exists()


def test_shield_report_discovers_generic_repo_sources_without_anisguard_filenames(
    tmp_path, monkeypatch
):
    repo = tmp_path / "external-app"
    repo.mkdir()
    (repo / "app.py").write_text(
        "import unresolved_third_party_pkg\n"
        "import os\n"
        "from http.server import HTTPServer\n"
        'os.system("never run")\n'
        'route = "/api/items"\n'
        'HTTPServer(("0.0.0.0", 9000), None)\n',
        encoding="utf-8",
    )
    (repo / "db").mkdir()
    (repo / "db" / "001_drop.sql").write_text(
        "DROP TABLE sessions;\n", encoding="utf-8"
    )
    (repo / "scripts").mkdir()
    (repo / "scripts" / "deploy.ps1").write_text(
        "Invoke-Expression $cmd\n", encoding="utf-8"
    )
    # Excluded directories and symlinks must never be scanned.
    (repo / "node_modules").mkdir()
    (repo / "node_modules" / "ignored.py").write_text(
        'import os\nos.system("ignored")\n', encoding="utf-8"
    )
    (repo / ".hidden").mkdir()
    (repo / ".hidden" / "secret.py").write_text(
        'import os\nos.system("hidden")\n', encoding="utf-8"
    )
    outside = tmp_path / "outside.py"
    outside.write_text('import os\nos.system("outside")\n', encoding="utf-8")
    (repo / "linked.py").symlink_to(outside)

    def no_process(*args, **kwargs):
        raise AssertionError("shield report must stay purely static")

    monkeypatch.setattr("subprocess.Popen", no_process)
    monkeypatch.setattr("os.system", no_process)
    report = collect_shield_report(repo.resolve())
    rows = {row["id"]: row for row in report["shields"]}

    assert sorted(report["source_sha256"]) == [
        "app.py",
        "db/001_drop.sql",
        "scripts/deploy.ps1",
    ]
    assert rows["dependency"]["scanned_paths"] == ["app.py"]
    assert rows["dependency"]["status"] == "findings"
    assert rows["route_auth"]["scanned_paths"] == ["app.py"]
    assert rows["route_auth"]["status"] == "findings"
    assert rows["migration"]["scanned_paths"] == ["db/001_drop.sql"]
    assert rows["migration"]["status"] == "findings"
    assert sorted(rows["shell"]["scanned_paths"]) == ["app.py", "scripts/deploy.ps1"]
    assert rows["shell"]["status"] == "findings"
    assert rows["socket"]["scanned_paths"] == ["app.py", "scripts/deploy.ps1"]
    assert rows["socket"]["status"] == "findings"
    assert "node_modules" not in json.dumps(report)
    assert ".hidden" not in json.dumps(report)
    assert "linked.py" not in json.dumps(report)
