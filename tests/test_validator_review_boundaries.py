"""Boundary regressions found by independent review of proposed-file checks."""

import hashlib
import json
import os

import pytest

from anisguard.core.managed_change_validation import (
    _read_repo_bytes,
    validate_candidates,
)


def candidate(repo, path, before, after):
    target = repo / path
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(before)
    return {
        "path": path,
        "before_bytes": before,
        "candidate_bytes": after,
        "before_sha256": hashlib.sha256(before).hexdigest(),
        "candidate_sha256": hashlib.sha256(after).hexdigest(),
    }


def test_valid_deep_ast_returns_unknown_instead_of_crashing(tmp_path):
    after = b"x=y" + b"+y" * 500 + b"\n"
    compile(after, "<candidate>", "exec")
    row = candidate(tmp_path, "deep.py", b"x=0\n", after)
    report = validate_candidates(str(tmp_path), [row])
    assert report["overall_status"] == "unknown"
    assert report["candidate_files"][0]["candidate_sha256"] == row["candidate_sha256"]
    assert any(
        c.get("rules", {}).get("analysis.depth") == "unknown" for c in report["checks"]
    )


@pytest.mark.parametrize("location", ["path", "scope"])
def test_surrogate_inputs_still_return_a_valid_utf8_failure_report(tmp_path, location):
    row = candidate(tmp_path, "safe.py", b"x=0\n", b"x=1\n")
    scope = str(tmp_path)
    if location == "path":
        row["path"] = "x\ud800.py"
    else:
        scope += "/\ud800"
    report = validate_candidates(scope, [row])
    assert report["overall_status"] == "fail"
    json.dumps(report, ensure_ascii=False).encode("utf-8")
    assert len(report["report_sha256"]) == 64


def test_finding_heavy_report_preserves_every_identity_and_status_within_envelope(
    tmp_path,
):
    after = b"import os\n" + b'os.system("echo review")\n' * 9
    rows = [
        candidate(tmp_path, f"src/guard_{i:02}.py", b"x=0\n", after) for i in range(16)
    ]
    report = validate_candidates(str(tmp_path), rows)
    encoded = json.dumps(
        report, sort_keys=True, separators=(",", ":"), ensure_ascii=False
    ).encode("utf-8")
    assert len(encoded) <= 16384
    assert report["overall_status"] == "unknown"
    assert report.get("report_omissions")
    assert report["candidate_files"] == [
        {key: row[key] for key in ["path", "before_sha256", "candidate_sha256"]}
        for row in rows
    ]
    assert all(c["status"] in {"pass", "unknown"} for c in report["checks"])
    assert (
        validate_candidates(str(tmp_path), rows)["report_sha256"]
        == report["report_sha256"]
    )


@pytest.mark.parametrize("kind", ["fifo", "symlink", "oversized"])
def test_shared_reader_refuses_unsafe_context_without_blocking(tmp_path, kind):
    path = tmp_path / "requirements.txt"
    if kind == "fifo":
        if not hasattr(os, "mkfifo"):
            pytest.skip("POSIX FIFO test")
        os.mkfifo(path)
    elif kind == "symlink":
        (tmp_path / "other.txt").write_bytes(b"foreign context")
        path.symlink_to(tmp_path / "other.txt")
    else:
        path.write_bytes(b"x" * 65537)
    with pytest.raises((OSError, ValueError)):
        _read_repo_bytes(tmp_path, "requirements.txt", 65536)


def test_shared_reader_refuses_rebound_intermediate_directory(tmp_path, monkeypatch):
    from contextlib import contextmanager

    from anisguard.core import managed_change_validation as validation

    (tmp_path / "src").mkdir()
    (tmp_path / "src/data.txt").write_bytes(b"original bytes")
    fdopen = validation.os.fdopen

    @contextmanager
    def swapping(descriptor, *args, **kwargs):
        with fdopen(descriptor, *args, **kwargs) as stream:

            class Reader:
                def read(self, limit):
                    result = stream.read(limit)
                    (tmp_path / "src").rename(tmp_path / "displaced")
                    (tmp_path / "src").mkdir()
                    (tmp_path / "src/data.txt").write_bytes(b"new named bytes")
                    return result

            yield Reader()

    monkeypatch.setattr(validation.os, "fdopen", swapping)
    with pytest.raises(ValueError, match="named path changed"):
        validation._read_repo_bytes(tmp_path, "src/data.txt")
    assert (tmp_path / "src/data.txt").read_bytes() == b"new named bytes"
    assert (tmp_path / "displaced/data.txt").read_bytes() == b"original bytes"


def test_compacted_check_indexes_match_full_colon_containing_paths():
    from anisguard.core.managed_change_validation import _fit_report

    candidates = [
        {"path": path, "before_sha256": "a" * 64, "candidate_sha256": "b" * 64}
        for path in ["a.py", "other:a.py"]
    ]
    payload = {
        "candidate_files": candidates,
        "overall_status": "unknown",
        "checks": [
            {
                "id": f"syntax.python:{row['path']}",
                "status": "unknown",
                "rules": {"syntax.python": "pass"},
                "evidence": "x" * 20000,
                "limitations": [],
                "extra_padding": "x" * 7000,
            }
            for row in candidates
        ],
    }
    compact = _fit_report(payload)
    assert [check["candidate_index"] for check in compact["checks"]] == [0, 1]


def test_deepest_report_compaction_preserves_dropped_finding_totals():
    from anisguard.core.managed_change_validation import _fit_report

    payload = {
        "candidate_files": [],
        "overall_status": "unknown",
        "checks": [
            {
                "id": "analysis.coverage",
                "status": "unknown",
                "rules": {"shell.python": "unknown"},
                "counts": {"shell_findings": 9},
                "omitted_finding_count": 6,
                "genesis_reference": {"status": "missing"},
                "extra_padding": "x" * 17000,
            }
        ],
    }
    compact = _fit_report(payload)
    assert compact["report_omissions"]["finding_totals"] == {"shell_findings": 9}
    assert compact["report_omissions"]["previously_omitted_findings"] == 6
    assert compact["report_omissions"]["reference_details"] == 1
    assert compact["overall_status"] == "unknown"


def test_sql_guard_preserves_supported_absolute_receipt_and_file_paths(tmp_path):
    from scripts.shield_migration_guard import audit_migration_file, audit_sql_text

    backup = tmp_path / ".codex/recovery/backup.bin"
    backup.parent.mkdir(parents=True)
    backup.write_bytes(b"original database bytes")
    target = tmp_path / "database.bin"
    target.write_bytes(b"current database bytes")
    receipt = backup.parent / "receipt.json"
    receipt.write_text(
        json.dumps(
            {
                "receipt_id": "fixture",
                "backup_path": ".codex/recovery/backup.bin",
                "backup_sha256": hashlib.sha256(backup.read_bytes()).hexdigest(),
                "target_path": "database.bin",
                "target_sha256": hashlib.sha256(target.read_bytes()).hexdigest(),
            }
        )
    )
    result = audit_sql_text(
        "DROP TABLE example;", receipt_path=str(receipt), repo_scope=tmp_path
    )
    assert result["preimage_verified"] is True
    assert result["status"] == "unknown"
    migration = tmp_path / "migration.sql"
    migration.write_text("SELECT 1;")
    assert audit_migration_file(migration, repo_scope=tmp_path)["status"] == "unknown"


@pytest.mark.parametrize("payload", [[], None])
def test_nonobject_sql_receipt_is_unknown_not_an_exception(tmp_path, payload):
    from scripts.shield_migration_guard import audit_sql_text

    receipt = tmp_path / ".codex/recovery/receipt.json"
    receipt.parent.mkdir(parents=True)
    receipt.write_text(json.dumps(payload))
    result = audit_sql_text(
        "DROP TABLE example;", receipt_path=str(receipt), repo_scope=tmp_path
    )
    assert result["status"] == "unknown"
    assert result["preimage_verified"] is False
    assert result["receipt_info"]["valid_receipt"] is False


@pytest.mark.parametrize(
    "toml", ['project = "value"\n', '[project]\ndependencies = "value"\n']
)
def test_malformed_dependency_tables_are_unknown_not_exceptions(tmp_path, toml):
    from scripts.shield_dependency_guard import check_code_dependencies

    (tmp_path / "pyproject.toml").write_text(toml)
    result = check_code_dependencies("import os\n", repo_scope=tmp_path)
    assert result["status"] == "unknown"
    assert result["limitations"]
