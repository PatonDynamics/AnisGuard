#!/usr/bin/env python3
"""
AnisGuard Shield 3: Non-Atomic Migration & Data Loss Shield
Protects against destructive SQL DDL operations (DROP TABLE, DROP COLUMN, TRUNCATE,
DELETE without WHERE) and unversioned database schema alterations.
Enforces the mandatory presence of a hash-bound preimage, backup, or rollback receipt
in .codex/recovery/ before destructive migrations can proceed.
Executes in <10ms.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
import time
from pathlib import Path, PurePosixPath
from typing import Any

REPO_ROOT = Path(__file__).resolve().parent.parent
RECOVERY_DIR = REPO_ROOT / ".codex" / "recovery"


def _scoped_relative_path(
    repo_root: Path, value: str, *, allow_absolute: bool, recovery_only: bool = False
) -> str:
    path = Path(value)
    was_absolute = path.is_absolute()
    if was_absolute:
        if not allow_absolute:
            raise ValueError("absolute receipt fields are not accepted")
        path = path.relative_to(repo_root)
    relative = path.as_posix()
    parsed = PurePosixPath(relative)
    if (
        not relative
        or parsed.is_absolute()
        or parsed.as_posix() != relative
        or any(part in {"", ".", ".."} for part in parsed.parts)
        or "\\" in relative
    ):
        raise ValueError("path is not a normalized repository-relative path")
    if not was_absolute and value != relative:
        raise ValueError("path spelling is not normalized")
    if recovery_only and parsed.parts[:2] != (".codex", "recovery"):
        raise ValueError("path is outside repository recovery storage")
    return relative


# Patterns for destructive or dangerous SQL statements
DESTRUCTIVE_PATTERNS = [
    {
        "id": "ddl_drop_table",
        "name": "Drop Table Operation",
        "pattern": re.compile(
            r"\bDROP\s+TABLE\s+(?:IF\s+EXISTS\s+)?([`\"'\[]?\w+[`\"'\]]?)",
            re.IGNORECASE,
        ),
        "severity": "critical",
        "requires_preimage": True,
        "description": "Dropping a table results in irreversible data loss without an active preimage backup.",
    },
    {
        "id": "ddl_drop_column",
        "name": "Drop Column Operation",
        "pattern": re.compile(
            r"\bALTER\s+TABLE\s+([`\"'\[]?\w+[`\"'\]]?)\s+DROP\s+(?:COLUMN\s+)?([`\"'\[]?\w+[`\"'\]]?)",
            re.IGNORECASE,
        ),
        "severity": "critical",
        "requires_preimage": True,
        "description": "Dropping a column destroys table schema and column data.",
    },
    {
        "id": "ddl_truncate",
        "name": "Truncate Table Operation",
        "pattern": re.compile(
            r"\bTRUNCATE\s+(?:TABLE\s+)?([`\"'\[]?\w+[`\"'\]]?)", re.IGNORECASE
        ),
        "severity": "critical",
        "requires_preimage": True,
        "description": "Truncating a table purges all rows without per-row recovery logs.",
    },
    {
        "id": "ddl_drop_database",
        "name": "Drop Database Operation",
        "pattern": re.compile(
            r"\bDROP\s+DATABASE\s+([`\"'\[]?\w+[`\"'\]]?)", re.IGNORECASE
        ),
        "severity": "fatal",
        "requires_preimage": True,
        "description": "Dropping an entire database is forbidden in automated scripts.",
    },
    {
        "id": "dml_unbounded_delete",
        "name": "Unbounded DELETE Operation",
        "pattern": re.compile(
            r"\bDELETE\s+FROM\s+([`\"'\[]?\w+[`\"'\]]?)(?:\s*;|\s*$|\s+(?!WHERE\b))",
            re.IGNORECASE,
        ),
        "severity": "high",
        "requires_preimage": True,
        "description": "DELETE without a WHERE clause empties the entire table.",
    },
]


def audit_sql_text(
    sql_text: str,
    source_label: str = "inline_sql",
    receipt_path: str | None = None,
    *,
    repo_scope: Path | str = REPO_ROOT,
) -> dict[str, Any]:
    """Audits SQL text for destructive operations and verifies recovery receipts."""
    t0 = time.perf_counter()
    violations: list[dict[str, Any]] = []
    repo_root = Path(repo_scope).resolve()

    # Clean comments to avoid false positives in comment blocks
    clean_sql = re.sub(r"--[^\n]*", "", sql_text)
    clean_sql = re.sub(r"/\*.*?\*/", "", clean_sql, flags=re.DOTALL)

    for rule in DESTRUCTIVE_PATTERNS:
        for match in rule["pattern"].finditer(clean_sql):
            matched_text = match.group(0).strip()
            # Capture target name if present
            target = (
                match.group(1)
                if match.lastindex and match.lastindex >= 1
                else "unknown"
            )
            violations.append(
                {
                    "rule_id": rule["id"],
                    "rule_name": rule["name"],
                    "severity": rule["severity"],
                    "matched_text": matched_text,
                    "target": target,
                    "description": rule["description"],
                    "requires_preimage": rule["requires_preimage"],
                }
            )

    # Check if a preimage or rollback receipt is present and valid
    preimage_verified = False
    receipt_info: dict[str, Any] = {}

    if receipt_path:
        try:
            from anisguard.core.managed_change_validation import _read_repo_bytes

            receipt_rel = _scoped_relative_path(
                repo_root, receipt_path, allow_absolute=True, recovery_only=True
            )
            raw_receipt = _read_repo_bytes(repo_root, receipt_rel, maximum_bytes=65536)
            receipt_data = json.loads(raw_receipt.decode("utf-8"))
            if not isinstance(receipt_data, dict):
                raise ValueError("receipt must be an object")
            backup_value = receipt_data.get("backup_path")
            target_value = receipt_data.get("target_path")
            backup_hash = receipt_data.get("backup_sha256")
            target_hash = receipt_data.get("target_sha256")
            if not isinstance(backup_value, str) or not isinstance(target_value, str):
                raise ValueError("receipt lacks scoped backup or target paths")
            backup_rel = _scoped_relative_path(
                repo_root, backup_value, allow_absolute=False, recovery_only=True
            )
            target_rel = _scoped_relative_path(
                repo_root, target_value, allow_absolute=False
            )
            backup_bytes = _read_repo_bytes(
                repo_root, backup_rel, maximum_bytes=8 * 1024 * 1024
            )
            target_bytes = _read_repo_bytes(
                repo_root, target_rel, maximum_bytes=8 * 1024 * 1024
            )
            backup_ok = (
                isinstance(backup_hash, str)
                and hashlib.sha256(backup_bytes).hexdigest() == backup_hash
            )
            target_ok = (
                isinstance(target_hash, str)
                and hashlib.sha256(target_bytes).hexdigest() == target_hash
            )
            preimage_verified = bool(
                receipt_data.get("receipt_id") and backup_ok and target_ok
            )
            receipt_info = {
                "path": receipt_rel,
                "valid_receipt": preimage_verified,
                "receipt_id": receipt_data.get("receipt_id"),
                "backup_hash_matches": backup_ok,
                "target_binding_matches": target_ok,
            }
        except (
            OSError,
            ValueError,
            TypeError,
            UnicodeDecodeError,
            NotImplementedError,
        ) as e:
            receipt_info = {
                "valid_receipt": False,
                "error": type(e).__name__,
            }

    # Text matching is only a warning inventory. SQL dialect semantics and
    # receipt ownership are not inferred from a matching field name.
    critical_violations = [
        v for v in violations if v["severity"] in ("critical", "fatal")
    ]

    elapsed_ms = (time.perf_counter() - t0) * 1000.0
    return {
        "valid": None,
        "status": "unknown",
        "source": source_label,
        "violations": violations,
        "total_violations": len(violations),
        "critical_violations": len(critical_violations),
        "preimage_verified": preimage_verified,
        "receipt_info": receipt_info,
        "latency_ms": round(elapsed_ms, 3),
        "limitations": [
            "regular-expression SQL inventory is not a parser and cannot establish execution semantics or owner authority for a receipt"
        ],
    }


def audit_migration_file(
    file_path: Path | str,
    receipt_path: str | None = None,
    *,
    repo_scope: Path | str = REPO_ROOT,
) -> dict[str, Any]:
    """Reads a file from disk and audits its SQL operations."""
    path = Path(file_path)
    repo_root = Path(repo_scope).resolve()
    try:
        relative = _scoped_relative_path(
            repo_root, str(path), allow_absolute=True, recovery_only=False
        )
        from anisguard.core.managed_change_validation import _read_repo_bytes

        content = _read_repo_bytes(
            repo_root, relative, maximum_bytes=8 * 1024 * 1024
        ).decode("utf-8")
    except (OSError, ValueError, UnicodeDecodeError, NotImplementedError) as exc:
        return {
            "valid": None,
            "status": "unknown",
            "error": type(exc).__name__,
            "source": str(file_path),
            "latency_ms": 0.0,
            "limitations": [
                "migration source unavailable or outside the bounded safe reader"
            ],
        }
    return audit_sql_text(
        content,
        source_label=relative,
        receipt_path=receipt_path,
        repo_scope=repo_scope,
    )


def main() -> int:
    parser = argparse.ArgumentParser(
        description="AnisGuard Shield 3: SQL Migration & Data Loss Guard"
    )
    parser.add_argument("--sql", help="Inline SQL text to audit")
    parser.add_argument("--file", help="Path to SQL/migration file to audit")
    parser.add_argument(
        "--receipt", help="Path to rollback receipt or backup preimage file"
    )
    args = parser.parse_args()

    if args.file:
        res = audit_migration_file(args.file, receipt_path=args.receipt)
    elif args.sql:
        res = audit_sql_text(args.sql, receipt_path=args.receipt)
    else:
        # Default self-audit: audit SQLite Repository Library schema setup
        repo_schema_sample = """
        CREATE TABLE IF NOT EXISTS file_records (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            path TEXT UNIQUE,
            hash TEXT
        );
        """
        res = audit_sql_text(repo_schema_sample, source_label="default_schema")

    print(json.dumps(res, indent=2))
    return 0 if res.get("valid", False) else 1


if __name__ == "__main__":
    sys.exit(main())
