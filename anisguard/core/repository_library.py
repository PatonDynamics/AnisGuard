"""Scoped source and Markdown dossiers backed by a rebuildable SQLite library.

The library is application data under the selected repository's .agents tree.
It is separate from AnisGuard's memory tiers. Source text is stored losslessly
but compressed; summaries are deterministic extracts linked to source hashes
and line ranges. Source Lens relationships and derived facts retain their
provenance and are never promoted to runtime-use claims.
"""

from __future__ import annotations

import ast
import contextlib
import hashlib
import json
import math
import os
import re
import select
import shutil
import sqlite3
import stat
import subprocess
import sys
import time
import uuid
import zlib
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath
from typing import Any, Iterator

from anisguard.core import source_graph
from anisguard.core.storage_layout import StorageLayoutError, state_path

if os.name == "posix":
    import fcntl
else:
    fcntl = None

_PLATFORM_SUPPORTED = (
    sys.platform == "linux" and fcntl is not None and hasattr(os, "pread")
)
SCHEMA_VERSION = 2
APPLICATION_ID = 0x414E4C42  # ANLB
DATABASE_NAME = "repository.sqlite3"
PPR_GRAPH_SIDECAR_NAME = "graph-ppr-v1.tsv"
PPR_GRAPH_GENERATION_NAME = "graph-ppr-generation-v1.json"
GRAPH_ARCHIVE_DIR = "graph-archives"
MAX_LIVE_GRAPH_SNAPSHOTS = 2
MAX_ARCHIVED_GRAPH_SNAPSHOTS = 15
# Keep a tight ceiling on the live database while preserving full history via
# zstd-archived older graph_snapshots (only the newest MAX_LIVE_GRAPH_SNAPSHOTS
# stay materialized in live SQLite).
MAX_DATABASE_BYTES = 512 * 1024 * 1024
# Match the bounded 128-snapshot retention allowance without retiring history.
# Every build still reserves staging/reversal room and refuses before this cap.
# Pending build stages are recovery material and count toward this budget.
MAX_BACKUP_BYTES = 4608 * 1024 * 1024
# Keep every retained snapshot; the byte limit still bounds total storage.
# Rebuilds reserve three snapshot slots, including recovery capacity.
MAX_BACKUP_COUNT = 128
AUTO_BUILD_COOLDOWN_SECONDS = 600
_ZSTD = shutil.which("zstd") or str(Path("/") / "usr" / "bin" / "zstd")
_DB_PATH = ".agents/library/" + DATABASE_NAME
_BACKUP_OPERATIONS = {
    "build": "rebuild_repository_library_database",
    "restore": "restore_repository_library_database",
}
_RECEIPT_NAME = re.compile(
    r"(build|restore)-([a-f0-9-]{36})\.receipt\.json(\.pending)?\Z"
)
_BACKUP_NAME = re.compile(
    r"(?:build|restore)-[a-f0-9-]{36}\.preimage\.sqlite3(?:\.zst)?\Z"
)
_BACKUP_SCRATCH_NAME = re.compile(
    r"\.repository\.sqlite3\.(?:restore-)?[a-f0-9-]{36}\.staging(?:-journal)?"
    r"|\.(?:build|restore)-[a-f0-9-]{36}\.preimage\.sqlite3\.zst\.[a-f0-9-]{36}\.tmp"
)
_HASH = re.compile(r"[a-f0-9]{64}\Z")
MAX_FILE_BYTES = 2 * 1024 * 1024
MAX_TOTAL_CONTENT_BYTES = 64 * 1024 * 1024
MAX_FILES = 40000
MAX_DEPTH = 24
MAX_QUERY_CHARS = 2048
MAX_QUERY_ITEMS = 100
MAX_HISTORY_PER_ITEM = 20
MAX_DOSSIER_EXCERPT_BYTES = 8 * 1024
MAX_DOSSIER_EXCERPTS = 20
MAX_DOSSIER_LOCATORS = 64
MAX_DOSSIER_RELATION_ITEMS = 20
MAX_DOSSIER_DERIVED_ITEMS = 24
MAX_DOSSIER_RESPONSE_BYTES = 64 * 1024
MAX_QUERY_RELATIONS_PER_ITEM = 20
MIN_PACKET_BYTES = 1024
MAX_PACKET_BYTES = 128 * 1024
GRAPH_SOURCE_EXTENSIONS = frozenset(source_graph._SOURCE_EXTENSIONS)
DOSSIER_ONLY_EXTENSIONS = frozenset(
    {
        ".html",
        ".css",
        ".scss",
        ".yaml",
        ".yml",
        ".toml",
    }
)
SOURCE_EXTENSIONS = GRAPH_SOURCE_EXTENSIONS | DOSSIER_ONLY_EXTENSIONS
MARKDOWN_EXTENSIONS = frozenset({".md"})
GENERATED_DOCS = frozenset(
    {
        "docs/ANISGUARD_CAPABILITIES.md",
        "docs/ANISGUARD_MASTER_TODO.md",
    }
)
GENERATED_SUFFIXES = (".min.js", ".bundle.js", ".map")
_WORD_RE = re.compile(r"[\w]+", re.UNICODE)
_SAFE_TOKEN_RE = re.compile(r"[^\w]", re.UNICODE)
_DOCUMENT_ROW_RE = re.compile(r"^\|\s*`([^`]+)`\s*\|\s*`([^`]+)`\s*\|")
_HISTORICAL_QUERY_TOKENS = frozenset(
    {
        "history",
        "historical",
        "superseded",
        "archive",
        "archived",
        "old",
        "older",
        "previous",
        "legacy",
        "research",
    }
)
_REFERENCE_README = "docs/research/reference-source-20261010/README.md"
_REFERENCE_ROOT = "docs/research/reference-source-20261010"
_RESEARCH_EVIDENCE_ROOT = "docs/research/evidence"


class LibraryError(Exception):
    """A bounded library failure with an HTTP status for local API callers."""

    def __init__(self, message: str, http_status: int = 400):
        super().__init__(message)
        self.http_status = http_status


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def _json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _hash_fd(fd: int, limit: int = MAX_DATABASE_BYTES) -> tuple[str, int]:
    before = os.fstat(fd)
    if not stat.S_ISREG(before.st_mode) or before.st_size > limit:
        raise LibraryError("Library database is not a bounded regular file.", 413)
    digest = hashlib.sha256()
    offset = 0
    while offset < before.st_size:
        block = os.pread(fd, min(1024 * 1024, before.st_size - offset), offset)
        if not block:
            raise LibraryError("Library database changed while being read.", 409)
        digest.update(block)
        offset += len(block)
    after = os.fstat(fd)
    if _stat_key(before) != _stat_key(after) or offset != after.st_size:
        raise LibraryError("Library database changed while being read.", 409)
    return digest.hexdigest(), offset


def _stat_key(info: os.stat_result) -> list[int]:
    return [
        info.st_dev,
        info.st_ino,
        info.st_size,
        info.st_mtime_ns,
        info.st_ctime_ns,
        info.st_mode,
    ]


def _library_limits() -> dict[str, int]:
    return {
        "max_files": MAX_FILES,
        "max_depth": MAX_DEPTH,
        "max_file_bytes": MAX_FILE_BYTES,
        "max_aggregate_content_bytes": MAX_TOTAL_CONTENT_BYTES,
    }


def _scope(repo_scope: str) -> Path:
    if not _PLATFORM_SUPPORTED:
        raise LibraryError(
            "Repository library requires Linux file-descriptor APIs.", 501
        )
    try:
        return source_graph._scope(repo_scope)
    except source_graph.SourceGraphError as exc:
        raise LibraryError(str(exc), exc.http_status) from None


def _open_child_dir(parent_fd: int, name: str, create: bool) -> int:
    try:
        info = os.stat(name, dir_fd=parent_fd, follow_symlinks=False)
    except FileNotFoundError:
        if not create:
            raise
        try:
            os.mkdir(name, mode=0o700, dir_fd=parent_fd)
        except FileExistsError:
            pass
        info = os.stat(name, dir_fd=parent_fd, follow_symlinks=False)
    if not stat.S_ISDIR(info.st_mode):
        raise LibraryError(
            "Library path contains a non-directory or symbolic link.", 403
        )
    child = os.open(
        name, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=parent_fd
    )
    actual = os.fstat(child)
    if hasattr(os, "getuid") and actual.st_uid != os.getuid():
        os.close(child)
        raise LibraryError("Library directory is not owned by this user.", 403)
    if name == "library" and actual.st_mode & 0o077:
        os.close(child)
        raise LibraryError("Repository library directory must be private (0700).", 403)
    return child


@contextlib.contextmanager
def _library_directory(root: Path, create: bool = False) -> Iterator[int]:
    """Open .agents/library without following any path component."""
    try:
        state = state_path(root)
        if create:
            state.mkdir(mode=0o700, parents=True, exist_ok=True)
            state_path(root)
        with source_graph._directory(state) as root_fd:
            agents_fd = os.dup(root_fd)
    except StorageLayoutError as exc:
        raise LibraryError(str(exc), 403) from exc
    try:
        library_fd = _open_child_dir(agents_fd, "library", create)
    finally:
        os.close(agents_fd)
    try:
        yield library_fd
    finally:
        os.close(library_fd)


def _open_database_fd(library_fd: int, *, create: bool = False) -> int:
    flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
    if create:
        flags = os.O_RDWR | os.O_NOFOLLOW | os.O_NONBLOCK
    try:
        fd = os.open(DATABASE_NAME, flags, dir_fd=library_fd)
    except FileNotFoundError:
        if not create:
            raise
        raise LibraryError("Library database is absent.", 404) from None
    except OSError:
        raise LibraryError(
            "Library database path is unsafe or unavailable.", 403
        ) from None
    info = os.fstat(fd)
    if (
        not stat.S_ISREG(info.st_mode)
        or (hasattr(os, "getuid") and info.st_uid != os.getuid())
        or info.st_mode & 0o077
        or info.st_size > MAX_DATABASE_BYTES
    ):
        os.close(fd)
        raise LibraryError(
            "Library database is not a private bounded regular file.", 403
        )
    for suffix in ("-wal", "-shm", "-journal"):
        try:
            sidecar = os.stat(
                DATABASE_NAME + suffix, dir_fd=library_fd, follow_symlinks=False
            )
        except FileNotFoundError:
            continue
        if not stat.S_ISREG(sidecar.st_mode) or (
            hasattr(os, "getuid") and sidecar.st_uid != os.getuid()
        ):
            os.close(fd)
            raise LibraryError("Library database has an unsafe SQLite sidecar.", 403)
        os.close(fd)
        raise LibraryError("Library database has an unfinished SQLite sidecar.", 409)
    return fd


def _connect_readonly(fd: int) -> sqlite3.Connection:
    connection = sqlite3.connect(
        f"file:/proc/self/fd/{fd}?mode=ro&immutable=1", uri=True, timeout=5
    )
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA query_only=ON")
    return connection


@contextlib.contextmanager
def _write_database(library_fd: int, root: Path) -> Iterator[sqlite3.Connection]:
    """Open the owned database read/write after a no-follow identity check."""
    if _restore_pending(library_fd, root):
        raise LibraryError(
            "An interrupted database restore requires recovery review.", 409
        )
    if _recent_backup_operation(library_fd, "restore"):
        raise LibraryError(
            "Library writes are paused during the database restore cooldown.", 409
        )
    fd = _open_database_fd(library_fd, create=True)
    try:
        expected = os.fstat(fd)
        path = f"/proc/self/fd/{library_fd}/{DATABASE_NAME}"
        connection = sqlite3.connect(path, timeout=10)
        connection.row_factory = sqlite3.Row
        try:
            actual = os.stat(DATABASE_NAME, dir_fd=library_fd, follow_symlinks=False)
            if (actual.st_dev, actual.st_ino) != (expected.st_dev, expected.st_ino):
                raise LibraryError("Library database changed while opening it.", 409)
            _validate_database(connection, root)
            connection.execute("PRAGMA foreign_keys=ON")
            page_size = connection.execute("PRAGMA page_size").fetchone()[0]
            max_pages = MAX_DATABASE_BYTES // page_size
            connection.execute(f"PRAGMA max_page_count={max_pages}")
            yield connection
            connection.commit()
            current_fd = os.open(
                DATABASE_NAME, os.O_RDONLY | os.O_NOFOLLOW, dir_fd=library_fd
            )
            try:
                os.fsync(current_fd)
            finally:
                os.close(current_fd)
            os.fsync(library_fd)
        finally:
            connection.close()
    finally:
        os.close(fd)


@contextlib.contextmanager
def _read_database_publication(
    library_fd: int, *, with_hash: bool
) -> Iterator[tuple[sqlite3.Connection, int, str | None]]:
    """Open a guarded publication before checking its schema and integrity."""
    fd = _open_database_fd(library_fd)
    try:
        before = None if with_hash else _stat_key(os.fstat(fd))
        digest = _hash_fd(fd)[0] if with_hash else None
        connection = _connect_readonly(fd)
        try:
            yield connection, fd, digest
            if before is not None:
                # Recheck the open file and its published name before returning evidence.
                try:
                    named = os.stat(
                        DATABASE_NAME, dir_fd=library_fd, follow_symlinks=False
                    )
                    current = os.fstat(fd)
                except OSError:
                    raise LibraryError(
                        "Library database changed while being read.", 409
                    ) from None
                if _stat_key(current) != before or _stat_key(named) != before:
                    raise LibraryError(
                        "Library database changed while being read.", 409
                    )
        finally:
            connection.close()
    finally:
        os.close(fd)


@contextlib.contextmanager
def _read_database(
    library_fd: int, root: Path, *, with_hash: bool = True
) -> Iterator[tuple[sqlite3.Connection, int, str | None]]:
    with _read_database_publication(library_fd, with_hash=with_hash) as publication:
        _validate_database(publication[0], root)
        yield publication


def _validate_database(
    connection: sqlite3.Connection, root: Path, *, check_integrity: bool = True
) -> None:
    try:
        if connection.execute("PRAGMA application_id").fetchone()[0] != APPLICATION_ID:
            raise LibraryError(
                "Existing repository database is not owned by this library.", 409
            )
        if connection.execute("PRAGMA user_version").fetchone()[0] != SCHEMA_VERSION:
            raise LibraryError(
                "Repository library schema is unknown; refusing overwrite.", 409
            )
        if (
            check_integrity
            and connection.execute("PRAGMA quick_check").fetchone()[0] != "ok"
        ):
            raise LibraryError(
                "Repository library database failed integrity checking.", 409
            )
        row = connection.execute(
            "SELECT value FROM meta WHERE key='repo_scope'"
        ).fetchone()
        if row is None or row[0] != str(root):
            raise LibraryError("Repository library belongs to a different scope.", 403)
    except sqlite3.DatabaseError:
        raise LibraryError(
            "Existing repository database is unrecognized; refusing overwrite.", 409
        ) from None


def _database_build_status(
    connection: sqlite3.Connection, size: int, digest: str | None = None
) -> dict[str, Any]:
    row = connection.execute(
        "SELECT value FROM meta WHERE key='current_build_id'"
    ).fetchone()
    build_id = row[0] if row else None
    build = connection.execute(
        "SELECT built_at, graph_i"
        "d, graph_state, inventor"
        "y_fingerprint, "
        "source_count, markdown_count, skipped_json FROM builds "
        "WHERE id=?",
        (build_id,),
    ).fetchone()
    if build is None:
        raise LibraryError("Repository library has no valid build record.", 409)
    return {
        "state": "recognized",
        "sha256": digest,
        "bytes": size,
        "current_build_id": build_id,
        "built_at": build["built_at"],
        "graph_id": build["graph_id"],
        "graph_state": build["graph_state"],
        "inventory_fingerprint": build["inventory_fingerprint"],
        "source_count": build["source_count"],
        "markdown_count": build["markdown_count"],
        "skipped": json.loads(build["skipped_json"]),
    }


def _database_status(root: Path, with_hash: bool = False) -> dict[str, Any]:
    try:
        with _library_directory(root) as library_fd:
            fd = _open_database_fd(library_fd)
            try:
                info = os.fstat(fd)
                digest = _hash_fd(fd)[0] if with_hash else None
                connection = _connect_readonly(fd)
                try:
                    _validate_database(connection, root)
                    return _database_build_status(connection, info.st_size, digest)
                finally:
                    connection.close()
            finally:
                os.close(fd)
    except FileNotFoundError:
        return {"state": "absent", "sha256": None, "bytes": 0}
    except LibraryError as exc:
        if exc.http_status == 404:
            return {"state": "absent", "sha256": None, "bytes": 0}
        return {
            "state": "unrecognized",
            "sha256": None,
            "bytes": None,
            "reason": str(exc),
        }
    except OSError as exc:
        if exc.errno == 2:
            return {"state": "absent", "sha256": None, "bytes": 0}
        return {
            "state": "unavailable",
            "sha256": None,
            "bytes": None,
            "reason": type(exc).__name__,
        }


def _safe_path_excluded(relative: str) -> bool:
    if relative == _REFERENCE_README:
        return False
    if relative == "docs/research" or relative.startswith("docs/research/"):
        if relative == _REFERENCE_ROOT or relative.startswith(_REFERENCE_ROOT + "/"):
            return True
        if relative == _RESEARCH_EVIDENCE_ROOT or relative.startswith(
            _RESEARCH_EVIDENCE_ROOT + "/"
        ):
            return True
        parts = relative.split("/")
        if any(
            part.startswith(".")
            or source_graph._excluded(part)
            or part.lower().startswith("reference-source")
            for part in parts[2:]
        ):
            return True
        return PurePosixPath(relative).suffix.lower() != ".md"
    return any(source_graph._excluded(part) for part in relative.split("/"))


_INVENTORY_EXCLUSIONS = {
    name: reason
    for reason, names in {
        "dependency_or_environment": {
            "node_modules",
            "vendor",
            "venv",
            "env",
            "download",
            "downloads",
        },
        "private_or_recovery": {
            "memory",
            "memories",
            "secrets",
            "credentials",
            "private",
            "backup",
            "backups",
            "snapshot",
            "snapshots",
            "recovery",
        },
        "generated_or_build_output": {
            "dist",
            "build",
            "release",
            "coverage",
            "artifacts",
            "logs",
            "target",
            "__pycache__",
            "test-results",
            "playwright-report",
            "blob-report",
        },
    }.items()
    for name in names
}


_GENERATED_SUBTREE_EXACT = frozenset(
    {
        "runtime/releases",
        "runtime/qualifications",
        "ui/vendor",
        "tools/source-lens/engines",
    }
)
_GENERATED_SUBTREE_PREFIXES = (
    "runtime/releases/",
    "runtime/qualifications/",
    "ui/vendor/",
    "tools/source-lens/engines/",
    "logs/codex-system-diagnosis-",
    "logs/codex-message-diagnosis-",
)


def _is_generated_library_subtree(relative: str) -> bool:
    lowered_rel = relative.lower()
    return lowered_rel in _GENERATED_SUBTREE_EXACT or lowered_rel.startswith(
        _GENERATED_SUBTREE_PREFIXES
    )


def _research_exclusion_reason(relative: str, is_directory: bool) -> str | None:
    if relative in {"docs/research", _REFERENCE_ROOT, _REFERENCE_README}:
        return ""
    if relative.startswith(_REFERENCE_ROOT + "/"):
        return "unreviewed_research_or_reference"
    if relative == _RESEARCH_EVIDENCE_ROOT or relative.startswith(
        _RESEARCH_EVIDENCE_ROOT + "/"
    ):
        return "raw_research_evidence"
    if relative.startswith("docs/research/"):
        if is_directory or PurePosixPath(relative).suffix.lower() == ".md":
            return ""
        return "unreviewed_research_or_reference"
    return None


def _reason_for_excluded(name: str, relative: str, is_directory: bool) -> str | None:
    research_decision = _research_exclusion_reason(relative, is_directory)
    if research_decision is not None:
        return research_decision or None
    lowered = name.lower()
    if name.startswith("."):
        return "private_or_repository_metadata"
    if _is_generated_library_subtree(relative):
        return "generated_or_build_output"
    reason = _INVENTORY_EXCLUSIONS.get(lowered)
    if reason:
        return reason
    if lowered == "research" or lowered.startswith("reference-source"):
        return "unreviewed_research_or_reference"
    if source_graph._excluded(name):
        return "excluded_by_source_inventory_policy"
    return None


def _file_kind(relative: str) -> str | None:
    suffix = PurePosixPath(relative).suffix.lower()
    if suffix in SOURCE_EXTENSIONS:
        if relative.lower().endswith(GENERATED_SUFFIXES):
            return None
        return "source"
    if suffix in MARKDOWN_EXTENSIONS:
        if relative in GENERATED_DOCS:
            return None
        return "markdown"
    return None


class _RepositoryInventory:
    """Collect one bounded inventory through guarded directory descriptors."""

    def __init__(self):
        self.files: list[dict[str, Any]] = []
        self.skipped: Counter[str] = Counter()
        self.examples: dict[str, list[str]] = defaultdict(list)
        self.visited = 0
        self.candidate_content_bytes = 0

    def skip(self, reason: str, relative: str) -> None:
        self.skipped[reason] += 1
        if len(self.examples[reason]) < 5:
            self.examples[reason].append(relative)

    def walk(self, directory_fd: int, prefix: str, depth: int) -> None:
        if depth > MAX_DEPTH:
            raise LibraryError("Repository inventory exceeds the depth limit.", 413)
        try:
            entries = sorted(
                os.scandir(directory_fd), key=lambda item: item.name.casefold()
            )
        except OSError:
            raise LibraryError(
                "Repository changed during its safe inventory.", 409
            ) from None
        for entry in entries:
            self.visited += 1
            if self.visited > MAX_FILES:
                raise LibraryError(
                    "Repository inventory exceeds the file-entry limit.", 413
                )
            relative = entry.name if not prefix else prefix + "/" + entry.name
            self._visit_entry(directory_fd, entry, relative, depth)

    def _visit_entry(self, directory_fd, entry, relative, depth):
        try:
            info = entry.stat(follow_symlinks=False)
        except OSError:
            self.skip("unavailable_entry", relative)
            return
        excluded = _reason_for_excluded(
            entry.name, relative, stat.S_ISDIR(info.st_mode)
        )
        if excluded:
            self.skip(excluded, relative)
            return
        if stat.S_ISLNK(info.st_mode):
            self.skip("symbolic_link", relative)
            return
        if stat.S_ISDIR(info.st_mode):
            try:
                child = os.open(
                    entry.name,
                    os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW,
                    dir_fd=directory_fd,
                )
            except OSError:
                self.skip("unsafe_or_unavailable_directory", relative)
                return
            try:
                self.walk(child, relative, depth + 1)
            finally:
                os.close(child)
            return
        self._add_file(relative, info)

    def _add_file(self, relative, info):
        if not stat.S_ISREG(info.st_mode):
            self.skip("special_file", relative)
            return
        kind = _file_kind(relative)
        if kind is None:
            if relative in GENERATED_DOCS or relative.lower().endswith(
                GENERATED_SUFFIXES
            ):
                self.skip("generated_file", relative)
            return
        if info.st_size <= MAX_FILE_BYTES:
            self.candidate_content_bytes += info.st_size
            if self.candidate_content_bytes > MAX_TOTAL_CONTENT_BYTES:
                raise LibraryError(
                    "Repository inventory exceeds the aggregate content budget.",
                    413,
                )
        self.files.append({"path": relative, "kind": kind, "stat": _stat_key(info)})


def _walk_files(
    root: Path,
) -> tuple[list[dict[str, Any]], dict[str, int], dict[str, list[str]]]:
    inventory = _RepositoryInventory()
    try:
        with source_graph._directory(root) as root_fd:
            inventory.walk(root_fd, "", 0)
    except OSError:
        raise LibraryError(
            "Repository changed during its safe inventory.", 409
        ) from None
    inventory.files.sort(key=lambda item: item["path"].casefold())
    return (
        inventory.files,
        dict(sorted(inventory.skipped.items())),
        dict(sorted(inventory.examples.items())),
    )


def _read_source_descriptor(source_fd: int) -> tuple[bytes, list[int]]:
    before = os.fstat(source_fd)
    if not stat.S_ISREG(before.st_mode):
        raise LibraryError("Dossier source is not a regular file.", 403)
    if before.st_size > MAX_FILE_BYTES:
        raise LibraryError("Dossier source exceeds the bounded file size.", 413)
    raw = bytearray()
    while len(raw) <= MAX_FILE_BYTES:
        block = os.read(source_fd, min(65536, MAX_FILE_BYTES + 1 - len(raw)))
        if not block:
            break
        raw.extend(block)
    after = os.fstat(source_fd)
    if _stat_key(before) != _stat_key(after) or len(raw) != after.st_size:
        raise LibraryError("Source changed while building the dossier.", 409)
    if len(raw) > MAX_FILE_BYTES or b"\0" in raw:
        raise LibraryError("Binary or oversized content is not catalogued.", 415)
    return bytes(raw), _stat_key(after)


def _safe_read(root: Path, relative: str) -> tuple[bytes, list[int]]:
    if (
        not isinstance(relative, str)
        or not relative
        or "\\" in relative
        or "\0" in relative
        or relative.startswith("/")
        or any(part in {"", ".", ".."} for part in relative.split("/"))
        or _safe_path_excluded(relative)
    ):
        raise LibraryError("Use a safe repository-relative path.", 403)
    fd = -1
    source_fd = -1
    try:
        with source_graph._directory(root) as root_fd:
            fd = os.dup(root_fd)
        parts = relative.split("/")
        for part in parts[:-1]:
            child = os.open(
                part, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=fd
            )
            os.close(fd)
            fd = child
        source_fd = os.open(
            parts[-1], os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=fd
        )
        return _read_source_descriptor(source_fd)
    except FileNotFoundError:
        raise LibraryError("Dossier source no longer exists.", 409) from None
    except OSError:
        raise LibraryError(
            "Dossier source is unavailable or traverses a symbolic link.", 403
        ) from None
    finally:
        if source_fd >= 0:
            os.close(source_fd)
        if fd >= 0:
            os.close(fd)


def _safe_stat(root: Path, relative: str) -> list[int]:
    """Read only metadata through no-follow directory descriptors."""
    if (
        not isinstance(relative, str)
        or not relative
        or "\\" in relative
        or "\0" in relative
        or relative.startswith("/")
        or any(part in {"", ".", ".."} for part in relative.split("/"))
        or _safe_path_excluded(relative)
    ):
        raise LibraryError("Use a safe repository-relative path.", 403)
    fd = -1
    try:
        with source_graph._directory(root) as root_fd:
            fd = os.dup(root_fd)
        parts = relative.split("/")
        for part in parts[:-1]:
            child = os.open(
                part, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=fd
            )
            os.close(fd)
            fd = child
        info = os.stat(parts[-1], dir_fd=fd, follow_symlinks=False)
        if not stat.S_ISREG(info.st_mode):
            raise LibraryError("Dossier source is not a regular file.", 403)
        return _stat_key(info)
    except FileNotFoundError:
        raise LibraryError("Dossier source no longer exists.", 409) from None
    except OSError:
        raise LibraryError(
            "Dossier source is unavailable or traverses a symbolic link.", 403
        ) from None
    finally:
        if fd >= 0:
            os.close(fd)


def _graph_snapshot(root: Path, *, identity_only: bool = False) -> dict[str, Any]:
    lock = source_graph._lock(root)
    if not lock.acquire(blocking=False):
        return {
            "state": "unavailable",
            "freshness": "unknown",
            "graph_id": None,
            "edge_count": 0,
            "derived_count": 0,
            "unknown_reason": "graph_busy",
            "graph": None,
        }
    try:
        inspect_graph = (
            source_graph.inspect_identity if identity_only else source_graph.inspect
        )
        graph = inspect_graph(str(root), ".")
    except source_graph.SourceGraphError as exc:
        return {
            "state": "unavailable",
            "freshness": "unknown",
            "graph_id": None,
            "edge_count": 0,
            "derived_count": 0,
            "unknown_reason": f"source_graph_{exc.http_status}",
            "graph": None,
        }
    except Exception as exc:
        return {
            "state": "unavailable",
            "freshness": "unknown",
            "graph_id": None,
            "edge_count": 0,
            "derived_count": 0,
            "unknown_reason": f"source_graph_{type(exc).__name__}",
            "graph": None,
        }
    finally:
        lock.release()
    freshness = graph.get("freshness", "not_analyzed")
    status = graph.get("status", "not_analyzed")
    current = freshness == "current" and status in {"ready", "partial"}
    if identity_only:
        edge_count = graph.get("edge_count", 0)
        derived_count = graph.get("derived_count", 0)
        graph_body = None
    else:
        edges = graph.get("edges", [])
        derived = graph.get("derived_packets", [])
        edge_count = len(edges) if isinstance(edges, list) else 0
        derived_count = len(derived) if isinstance(derived, list) else 0
        graph_body = graph if current else None
    return {
        "state": "current" if current else status,
        "freshness": freshness,
        "graph_id": graph.get("graph_id")
        if isinstance(graph.get("graph_id"), str)
        else None,
        "edge_count": edge_count,
        "derived_count": derived_count,
        "unknown_reason": None if current else f"graph_{status}_{freshness}",
        "graph": graph_body,
    }


def _stat_fingerprint(files: list[dict[str, Any]]) -> str:
    rows = [[item["path"], item["kind"], item["stat"]] for item in files]
    return _sha(_json(rows).encode("utf-8"))


def _inventory_fingerprint(
    root: Path,
) -> tuple[str, dict[str, int], dict[str, list[str]]]:
    files, skipped, examples = _walk_files(root)
    return _stat_fingerprint(files), skipped, examples


def _markdown_opening_paragraph(lines: list[str]) -> tuple[str, int | None, int | None]:
    paragraph_start = paragraph_end = None
    paragraph_lines = []
    in_front_matter = bool(lines and lines[0].strip() == "---")
    front_matter_done = not in_front_matter
    for line_no, line in enumerate(lines, 1):
        if in_front_matter and line_no > 1 and line.strip() == "---":
            front_matter_done = True
            continue
        if not front_matter_done or not line.strip() or line.lstrip().startswith("#"):
            if paragraph_lines:
                break
            continue
        paragraph_start = line_no if paragraph_start is None else paragraph_start
        paragraph_end = line_no
        paragraph_lines.append(line.strip())
        if sum(map(len, paragraph_lines)) >= 800:
            break
    intro = " ".join(paragraph_lines)[:1000]
    return intro, paragraph_start, paragraph_end


def _markdown_summary(text: str) -> tuple[str, list[dict[str, Any]], str]:
    lines = text.splitlines()
    headings = []
    terms = []
    for line_no, line in enumerate(lines, 1):
        if re.match(r"^\s{0,3}#{1,6}\s+", line):
            heading = re.sub(r"^\s{0,3}#{1,6}\s+", "", line).strip()
            if heading:
                headings.append({"line": line_no, "end_line": line_no, "text": heading})
                terms.append(heading)
            if len(headings) == 8:
                break
    intro, paragraph_start, paragraph_end = _markdown_opening_paragraph(lines)
    if intro:
        terms.append(intro)
    summary_parts = []
    if headings:
        summary_parts.append(
            "Headings: " + " | ".join(item["text"] for item in headings)
        )
    if intro:
        summary_parts.append("Opening text: " + intro)
    if not summary_parts:
        summary_parts.append(
            "Markdown document has no extractable heading or opening paragraph."
        )
    locators = [
        {
            "path": "",
            "line": item["line"],
            "end_line": item["end_line"],
            "kind": "heading",
            "text": item["text"],
        }
        for item in headings
    ]
    if paragraph_start is not None and paragraph_end is not None:
        locators.append(
            {
                "path": "",
                "line": paragraph_start,
                "end_line": paragraph_end,
                "kind": "opening_paragraph",
            }
        )
    return "\n".join(summary_parts), locators, " ".join(terms)


def _document_register_roles(
    records: list[dict[str, Any]],
) -> tuple[dict[str, dict[str, Any]], str | None]:
    register = next(
        (
            item
            for item in records
            if item["path"] == "docs/ANISGUARD_DOCUMENT_REGISTER.md"
        ),
        None,
    )
    if not register or register["content_state"] != "stored" or register["raw"] is None:
        return {}, None
    try:
        text = register["raw"].decode("utf-8-sig")
    except UnicodeDecodeError:
        return {}, register["sha256"]
    roles: dict[str, dict[str, Any]] = {}
    for line_number, line in enumerate(text.splitlines(), 1):
        match = _DOCUMENT_ROW_RE.match(line)
        if not match:
            continue
        path, role = match.groups()
        if role.startswith("current_"):
            currentness = "current_document_role_not_capability_state"
        elif role == "generated_current_state":
            currentness = "generated_view"
        elif role == "superseded_snapshot":
            currentness = "superseded_evidence"
        elif role == "foreign_project_evidence":
            currentness = "foreign_evidence"
        elif role.startswith("historical_"):
            currentness = "historical_evidence"
        else:
            currentness = "unclassified"
        roles[path] = {
            "role": role,
            "currentness": currentness,
            "register_path": register["path"],
            "register_sha256": register["sha256"],
            "register_line": line_number,
            "boundary": "document_classification_"
            "only_not_task_or_instruc"
            "tion_authority",
        }
    return roles, register["sha256"]


def _analysis_coverage(
    item: dict[str, Any],
    graph: dict[str, Any] | None,
    manifest: dict[str, dict[str, Any]],
    graph_member: bool,
) -> dict[str, Any]:
    if item["kind"] != "source":
        return {"state": "not_applicable", "reason": "markdown_document"}
    if item["content_state"] != "stored":
        return {
            "state": "unknown",
            "reason": f"{item['content_state']}_content_coverage",
        }
    suffix = PurePosixPath(item["path"]).suffix.lower()
    if suffix not in GRAPH_SOURCE_EXTENSIONS:
        return {
            "state": "unsupported",
            "reason": "dossier_only_extension_not_in_source_lens",
        }
    if not graph:
        return {"state": "unknown", "reason": "no_current_source_lens_graph"}
    if not graph_member:
        return {"state": "unknown", "reason": "no_hash_matched_source_manifest_entry"}
    source = manifest[item["path"]]
    return {
        "state": "source_manifest_member",
        "status": source.get("status", "unknown"),
        "parse_errors": source.get("parse_errors"),
        "omitted_symbols": source.get("omitted_symbols"),
        "omitted_references": source.get("omitted_references"),
        "ast_limited": source.get("ast_limited"),
        "engine": graph.get("analysis", {}).get("engine", "Source Lens"),
        "runtime_verified": False,
    }


def _excerpt_spans(locators, line_total):
    spans = []
    seen = set()
    for locator in locators[:MAX_DOSSIER_EXCERPTS]:
        start, end = locator.get("line"), locator.get("end_line")
        if type(start) is int and type(end) is int and 1 <= start <= end <= line_total:
            key = (start, end)
            if key not in seen:
                seen.add(key)
                spans.append((start, end, locator.get("kind", "source_locator")))
    if not spans:
        spans = [(1, min(line_total, 20), "bounded_opening_excerpt")]
    spans.sort(key=lambda item: (item[0], item[1]))
    return spans


def _bounded_source_excerpts(
    text: str,
    path: str,
    sha256: str | None,
    locators: list[dict[str, Any]],
    source_bytes: int,
) -> dict[str, Any]:
    lines = text.splitlines(keepends=True)
    line_count = len(text.splitlines())
    if text and not lines:
        lines = [text]
    if not lines:
        return {
            "source_excerpts": [],
            "source_line_count": 0,
            "excerpted_source_bytes": 0,
            "omitted_source_bytes": source_bytes,
            "omitted_source_lines": 0,
        }
    if line_count == 0:
        line_count = 1
    spans = _excerpt_spans(locators, len(lines))
    excerpts = []
    included_lines: set[int] = set()
    used_bytes = 0
    for start, end, kind in spans:
        if (
            len(excerpts) >= MAX_DOSSIER_EXCERPTS
            or used_bytes >= MAX_DOSSIER_EXCERPT_BYTES
        ):
            break
        raw = "".join(lines[start - 1 : end]).encode("utf-8")
        remaining = MAX_DOSSIER_EXCERPT_BYTES - used_bytes
        truncated = len(raw) > remaining
        if truncated:
            raw = raw[:remaining]
            chunk = raw.decode("utf-8", errors="ignore")
            emitted_end = min(end, start + max(0, len(chunk.splitlines()) - 1))
        else:
            chunk = raw.decode("utf-8")
            emitted_end = end
        if not chunk:
            continue
        excerpts.append(
            {
                "path": path,
                "sha256": sha256,
                "line": start,
                "end_line": emitted_end,
                "kind": kind,
                "text": chunk,
                "truncated": truncated,
            }
        )
        included_lines.update(range(start, emitted_end + 1))
        used_bytes += len(chunk.encode("utf-8"))
        if truncated:
            break
    return {
        "source_excerpts": excerpts,
        "source_line_count": line_count,
        "excerpted_source_bytes": used_bytes,
        "omitted_source_bytes": max(0, source_bytes - used_bytes),
        "omitted_source_lines": max(0, line_count - len(included_lines)),
    }


def _bounded_application(record: dict[str, Any] | None) -> dict[str, Any] | None:
    if not record:
        return None
    value = dict(record)
    metadata = dict(value.get("metadata", {}))
    for key in ("limitations", "parseErrors"):
        rows = metadata.get(key, [])
        if isinstance(rows, list):
            metadata[key] = [str(item)[:256] for item in rows[:8]]
            metadata[key + "_omitted_count"] = max(0, len(rows) - len(metadata[key]))
    value["metadata"] = metadata
    return value


def _bounded_locators(
    locators: list[dict[str, Any]],
) -> tuple[list[dict[str, Any]], int]:
    return locators[:MAX_DOSSIER_LOCATORS], max(0, len(locators) - MAX_DOSSIER_LOCATORS)


def _source_summary(
    relative: str, graph: dict[str, Any] | None
) -> tuple[str, list[dict[str, Any]], str, dict[str, Any] | None]:
    if not graph:
        return (
            "Source file; static grap"
            "h structure is unknown b"
            "ecause no current Source"
            " Lens graph is available"
            ".",
            [],
            "",
            None,
        )
    nodes = [
        node
        for node in graph.get("nodes", [])
        if isinstance(node, dict)
        and node.get("path") == relative
        and node.get("kind") in {"file", "symbol"}
    ]
    file_node = next((node for node in nodes if node.get("kind") == "file"), None)
    symbols = sorted(
        (node for node in nodes if node.get("kind") == "symbol"),
        key=lambda node: (node.get("line", 0), node.get("label", "").casefold()),
    )
    locators = [
        {
            "path": relative,
            "line": node.get("line", 1),
            "end_line": node.get("end_line", node.get("line", 1)),
            "kind": node.get("symbol_kind", "symbol"),
            "name": node.get("label", ""),
            "node_id": node.get("id"),
        }
        for node in symbols[:256]
    ]
    names = [node.get("label", "") for node in symbols[:64] if node.get("label")]
    if names:
        summary = "Source declarations: " + "; ".join(names)
    elif file_node and file_node.get("parsed") is False:
        summary = (
            "Source file is present but Source Lens could not parse its structure."
        )
    else:
        summary = (
            "Source file; no declarat"
            "ion nodes were supplied "
            "by the current Source Le"
            "ns graph."
        )
    module = None
    if file_node and file_node.get("parent"):
        module_node = next(
            (
                node
                for node in graph.get("nodes", [])
                if isinstance(node, dict)
                and node.get("id") == file_node["parent"]
                and node.get("kind") == "module"
            ),
            None,
        )
        if module_node:
            module = {
                "id": module_node.get("id"),
                "path": module_node.get("path"),
                "label": module_node.get("label"),
                "grouping": module_node.get("grouping"),
            }
    return summary, locators, " ".join(names), module


def _derived_packets(
    graph: dict[str, Any] | None, current: dict[str, dict[str, Any]]
) -> tuple[list[dict[str, Any]], dict[str, list[dict[str, Any]]], str | None]:
    if not graph:
        return [], {}, "no_current_source_graph"
    accepted = []
    by_path: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for packet in graph.get("derived_packets", []):
        if not isinstance(packet, dict):
            continue
        path = packet.get("path")
        sha = packet.get("sha256")
        line = packet.get("line")
        end_line = packet.get("end_line", line)
        source = current.get(path) if isinstance(path, str) else None
        if (
            not source
            or source["kind"] != "source"
            or not source.get("sha256")
            or source["sha256"] != sha
            or type(line) is not int
            or type(end_line) is not int
            or line < 1
            or end_line < line
            or end_line > source.get("line_count", 0)
        ):
            continue
        value = {
            key: packet[key]
            for key in (
                "id",
                "path",
                "sha256",
                "line",
                "end_line",
                "kind",
                "category",
                "name",
                "mechanism",
                "value",
                "metadata",
                "engine",
                "pin",
            )
            if key in packet
        }
        value["provenance"] = "derived_static_packet"
        value["runtime_use"] = False
        accepted.append(value)
        by_path[path].append(value)
    return (
        accepted,
        dict(by_path),
        None
        if graph.get("derived_packets") is not None
        else "derived_packets_unavailable",
    )


def _relation_call_sites(edge, current):
    evidence = []
    for where in edge.get("evidence", []):
        if not isinstance(where, dict):
            return None
        evidence_source = current.get(where.get("path"))
        if (
            not evidence_source
            or evidence_source["kind"] != "source"
            or where.get("sha256") != evidence_source["sha256"]
            or type(where.get("line")) is not int
            or type(where.get("end_line")) is not int
            or where["line"] < 1
            or where["end_line"] < where["line"]
        ):
            return None
        evidence.append(
            {
                "path": where["path"],
                "sha256": where["sha256"],
                "line": where["line"],
                "end_line": where["end_line"],
            }
        )
    return evidence


def _add_relation_declarations(evidence, left, right, source, target):
    # Keep exact parser endpoint symbols alongside call-site evidence. The
    # Library persists this list unchanged, so a later bounded relation query
    # can protect the called declaration rather than guessing from file order.
    for endpoint, endpoint_file, locator_type in (
        (left, source, "source_declaration"),
        (right, target, "target_declaration"),
    ):
        line, end_line = endpoint.get("line"), endpoint.get("end_line")
        line_count = endpoint_file.get("line_count", 0)
        if (
            endpoint.get("kind") == "symbol"
            and type(line) is int
            and type(end_line) is int
            and 1 <= line <= end_line <= line_count
            and endpoint.get("sha256") in (None, "", endpoint_file["sha256"])
        ):
            evidence.append(
                {
                    "path": endpoint["path"],
                    "sha256": endpoint_file["sha256"],
                    "line": line,
                    "end_line": end_line,
                    "locator_type": locator_type,
                    "name": endpoint.get("label", ""),
                    "symbol_kind": endpoint.get("symbol_kind", ""),
                    "node_id": endpoint.get("id", ""),
                }
            )


def _relation_records(
    graph: dict[str, Any] | None, current: dict[str, dict[str, Any]]
) -> list[dict[str, Any]]:
    if not graph:
        return []
    nodes = {
        node.get("id"): node
        for node in graph.get("nodes", [])
        if isinstance(node, dict) and isinstance(node.get("id"), str)
    }
    records = []
    for edge in graph.get("edges", []):
        if not isinstance(edge, dict):
            continue
        left, right = nodes.get(edge.get("source")), nodes.get(edge.get("target"))
        if not left or not right:
            continue
        source_path, target_path = left.get("path"), right.get("path")
        source = current.get(source_path) if isinstance(source_path, str) else None
        target = current.get(target_path) if isinstance(target_path, str) else None
        if (
            not source
            or not target
            or source["kind"] != "source"
            or target["kind"] != "source"
            or not source.get("sha256")
            or not target.get("sha256")
        ):
            continue
        if left.get("sha256") not in (None, "", source["sha256"]) or right.get(
            "sha256"
        ) not in (None, "", target["sha256"]):
            continue
        evidence = _relation_call_sites(edge, current)
        if evidence is None:
            continue
        _add_relation_declarations(evidence, left, right, source, target)
        if not evidence:
            continue
        records.append(
            {
                "edge_id": edge.get("id"),
                "source_path": source_path,
                "target_path": target_path,
                "source_sha256": source["sha256"],
                "target_sha256": target["sha256"],
                "kind": edge.get("kind"),
                "confidence": edge.get("confidence"),
                "evidence": evidence,
                "provenance": "source_lens_static_graph",
                "runtime_use": False,
            }
        )
    return records


def _application_analysis(
    graph: dict[str, Any] | None, current: dict[str, dict[str, Any]]
) -> tuple[dict[str, Any], str | None]:
    if not graph:
        return {}, "application_analysis_unavailable_without_current_graph"
    raw = graph.get("application_analysis")
    if raw is None:
        return {}, "application_analysis_not_supplied"
    result: dict[str, Any] = {}
    if isinstance(raw, list):
        rows = ((item.get("path"), item) for item in raw if isinstance(item, dict))
    elif isinstance(raw, dict):
        rows = raw.items()
    else:
        return {}, "application_analysis_invalid_shape"
    for path, value in rows:
        source = current.get(path) if isinstance(path, str) else None
        if (
            not source
            or source["kind"] != "source"
            or not source.get("sha256")
            or not isinstance(value, dict)
        ):
            continue
        sha = value.get("sha256", value.get("source_sha256"))
        line = value.get("line")
        end_line = value.get("end_line")
        if (
            sha != source["sha256"]
            or type(line) is not int
            or type(end_line) is not int
            or line < 1
            or end_line < line
            or end_line > source.get("line_count", 0)
        ):
            continue
        result[path] = {
            "path": path,
            "sha256": sha,
            "metadata": value,
            "provenance": "source_lens_derived_static_application_analysis",
            "runtime_use": False,
        }
    return result, None if result else "application_analysis_unbound_or_empty"


def _prior_file_snapshots(
    root: Path,
) -> tuple[str | None, dict[str, dict[str, Any]]]:
    """Read validated prior file snapshots when a healthy library exists."""
    db_file = root / _DB_PATH
    if not db_file.is_file() or db_file.is_symlink():
        return None, {}
    try:
        with _library_directory(root) as library_fd:
            with _read_database(library_fd, root) as (connection, _fd, _digest):
                prior_graph_id = _materialized_graph_id(connection)
                rows = connection.execute(
                    "SELECT fv.path,fv.sha256,fv.content_state,"
                    "fv.compressed_blob,fv.summary,fv.locators_json,"
                    "fv.terms,fv.module_json "
                    "FROM current_files cf JOIN file_versions fv "
                    "ON fv.id=cf.version_id"
                ).fetchall()
                return prior_graph_id, {row["path"]: dict(row) for row in rows}
    except (LibraryError, OSError, sqlite3.Error):
        return None, {}


def _reused_dossier_parts(
    item: dict[str, Any],
    prior: dict[str, Any] | None,
    *,
    same_graph: bool,
) -> tuple[bytes, str, list[dict[str, Any]], str, dict[str, Any] | None] | None:
    """Reuse lossless compressed bytes and summary when source and graph match."""
    if not prior:
        return None
    if item["content_state"] != "stored" or prior.get("content_state") != "stored":
        return None
    if prior.get("sha256") != item["sha256"]:
        return None
    if item["kind"] != "markdown" and not same_graph:
        return None
    compressed = bytes(prior["compressed_blob"])
    try:
        if zlib.decompress(compressed) != item["raw"]:
            return None
        locators = json.loads(prior["locators_json"])
        module = json.loads(prior["module_json"]) if prior.get("module_json") else None
    except (zlib.error, ValueError, TypeError):
        return None
    return compressed, prior["summary"], locators, prior["terms"], module


def _cold_dossier_parts(
    item: dict[str, Any],
    graph: dict[str, Any] | None,
) -> tuple[bytes, str, list[dict[str, Any]], str, dict[str, Any] | None]:
    """Compress and extract deterministic summary metadata for one scanned file."""
    raw = item["raw"]
    if item["content_state"] == "oversized":
        summary = (
            "First-party file is present, but its body exceeds "
            "the bounded library limit; content and semantic "
            "coverage are unknown."
        )
        locators, terms, module = [], "", None
    elif item["content_state"] == "binary":
        summary = (
            "First-party file is present, but its body contains "
            "binary data; content and semantic coverage are unknown."
        )
        locators, terms, module = [], "", None
    elif item["content_state"] == "invalid_utf8":
        summary = (
            "First-party file is present and hash-bound, but "
            "its text encoding is unsupported; semantic coverage "
            "is unknown."
        )
        locators, terms, module = [], "", None
    elif item["kind"] == "markdown":
        text = raw.decode("utf-8-sig")
        summary, locators, terms = _markdown_summary(text)
        module = None
    else:
        summary, locators, terms, module = _source_summary(item["path"], graph)
    for locator in locators:
        locator["path"] = item["path"]
        locator["sha256"] = item["sha256"]
    return (
        zlib.compress(raw or b"", level=6),
        summary,
        locators,
        " ".join((item["path"], terms)),
        module,
    )


def _make_dossier(
    item: dict[str, Any],
    graph: dict[str, Any] | None,
    derived: list[dict[str, Any]],
    app_analysis: dict[str, Any] | None,
    *,
    prior: dict[str, Any] | None = None,
    same_graph: bool = False,
) -> dict[str, Any]:
    reused = _reused_dossier_parts(item, prior, same_graph=same_graph)
    if reused is not None:
        compressed, summary, locators, terms_text, module = reused
    else:
        compressed, summary, locators, terms_text, module = _cold_dossier_parts(
            item, graph
        )
    return {
        "path": item["path"],
        "kind": item["kind"],
        "sha256": item["sha256"],
        "bytes": item["stat"][2],
        "compressed": compressed,
        "summary": summary,
        "locators": locators,
        "terms": terms_text,
        "module": module,
        "graph_member": bool(item.get("graph_member")),
        "analysis_coverage": item["analysis_coverage"],
        "document_classification": item.get("document_classification"),
        "graph_state": "current" if graph else "unknown",
        "content_state": item["content_state"],
        "derived_packets": derived,
        "application_analysis": app_analysis,
    }


def _add_inventory_example(examples, category, path):
    examples.setdefault(category, [])
    if len(examples[category]) < 5:
        examples[category].append(path)


def _read_build_record(root, item, skipped, examples):
    try:
        raw, read_stat = _safe_read(root, item["path"])
        if read_stat != item["stat"]:
            raise LibraryError("Repository source changed during preview.", 409)
        try:
            text = raw.decode("utf-8-sig")
            content_state = "stored"
            line_count = max(1, len(text.splitlines()))
        except UnicodeDecodeError:
            content_state = "invalid_utf8"
            line_count = 0
    except LibraryError as exc:
        if exc.http_status == 413:
            skipped["oversized"] = skipped.get("oversized", 0) + 1
            _add_inventory_example(examples, "oversized", item["path"])
            skipped["coverage_unknown"] = skipped.get("coverage_unknown", 0) + 1
            raw = None
            content_state = "oversized"
            line_count = 0
            read_stat = _safe_stat(root, item["path"])
            if read_stat != item["stat"]:
                raise LibraryError(
                    "Repository source changed during preview.", 409
                ) from exc
        elif exc.http_status == 415 and "Binary" in str(exc):
            skipped["binary_content"] = skipped.get("binary_content", 0) + 1
            skipped["coverage_unknown"] = skipped.get("coverage_unknown", 0) + 1
            raw = None
            content_state = "binary"
            line_count = 0
            read_stat = _safe_stat(root, item["path"])
            if read_stat != item["stat"]:
                raise LibraryError(
                    "Repository source changed during preview.", 409
                ) from exc
        else:
            raise
    if content_state == "invalid_utf8":
        skipped["invalid_utf8"] = skipped.get("invalid_utf8", 0) + 1
        skipped["coverage_unknown"] = skipped.get("coverage_unknown", 0) + 1
    if content_state in {"invalid_utf8", "binary", "oversized"}:
        _add_inventory_example(examples, "coverage_unknown", item["path"])
    return raw, content_state, line_count


def _bind_build_graph(graph_info, current):
    graph = graph_info["graph"]
    # A current graph can still refer to an older source generation; bind each
    # edge/fact to the bytes just read before allowing it into the library.
    manifest = {}
    if graph:
        manifest = {
            row.get("path"): row
            for row in graph.get("source_manifest", [])
            if isinstance(row, dict) and isinstance(row.get("path"), str)
        }
        for path, row in manifest.items():
            if (
                path in current
                and row.get("sha256")
                and row["sha256"] != current[path]["sha256"]
            ):
                graph = None
                graph_info = {
                    **graph_info,
                    "state": "stale_during_build",
                    "freshness": "stale",
                    "unknown_reason": "source_hash_mismatch",
                    "graph": None,
                }
                break
    graph_members = (
        {
            path
            for path, row in manifest.items()
            if path in current
            and row.get("sha256")
            and row["sha256"] == current[path]["sha256"]
        }
        if graph
        else set()
    )
    return graph, graph_info, manifest, graph_members


def _build_plan(root: Path) -> dict[str, Any]:
    files, skipped, examples = _walk_files(root)
    records = []
    current: dict[str, dict[str, Any]] = {}
    for item in files:
        raw, content_state, line_count = _read_build_record(
            root, item, skipped, examples
        )
        item = dict(item)
        item.update(
            raw=raw,
            sha256=_sha(raw) if raw is not None else None,
            content_state=content_state,
            line_count=line_count,
        )
        records.append(item)
        current[item["path"]] = {
            "kind": item["kind"],
            "sha256": item["sha256"],
            "line_count": line_count,
        }
    inventory = _sha(
        _json([[item["path"], item["kind"], item["stat"]] for item in files]).encode(
            "utf-8"
        )
    )
    graph_info = _graph_snapshot(root)
    graph, graph_info, manifest, graph_members = _bind_build_graph(graph_info, current)
    document_roles, _document_register_sha = _document_register_roles(records)
    for item in records:
        item["graph_member"] = item["path"] in graph_members
        item["analysis_coverage"] = _analysis_coverage(
            item, graph, manifest, item["graph_member"]
        )
        if item["kind"] == "markdown":
            item["document_classification"] = document_roles.get(
                item["path"],
                {
                    "role": "unclassified",
                    "currentness": "unknown",
                    "register_path": "docs/ANISGUARD_DOCUMENT_REGISTER.md",
                    "register_sha256": _document_register_sha,
                    "register_line": None,
                    "boundary": "document_classification_"
                    "only_not_task_or_instruc"
                    "tion_authority",
                },
            )
    derived, derived_by_path, derived_unknown = _derived_packets(graph, current)
    app_analysis, app_unknown = _application_analysis(graph, current)
    relations = _relation_records(graph, current)
    by_path = defaultdict(list)
    for relation in relations:
        by_path[relation["source_path"]].append(relation)
        if relation["target_path"] != relation["source_path"]:
            by_path[relation["target_path"]].append(relation)
    prior_graph_id, prior_files = _prior_file_snapshots(root)
    current_graph_id = graph.get("graph_id") if graph else None
    same_graph = bool(current_graph_id and current_graph_id == prior_graph_id)
    dossiers = []
    for item in records:
        app = app_analysis.get(item["path"])
        dossier_value = _make_dossier(
            item,
            graph,
            derived_by_path.get(item["path"], []),
            app,
            prior=prior_files.get(item["path"]),
            same_graph=same_graph,
        )
        dossier_value["graph_member"] = item["path"] in graph_members
        dossier_value["relations"] = by_path.get(item["path"], [])
        dossier_value["raw"] = item["raw"]
        dossier_value["stat"] = item["stat"]
        dossiers.append(dossier_value)
    database = _database_status(root, with_hash=True)
    if database["state"] == "unrecognized":
        raise LibraryError(database.get("reason", "Unknown library database."), 409)
    plan = {
        "repo_scope": str(root),
        "files": dossiers,
        "inventory_fingerprint": inventory,
        "skipped": skipped,
        "skip_examples": examples,
        "graph": {key: value for key, value in graph_info.items() if key != "graph"},
        "relations": relations,
        "derived_packets": derived,
        "application_analysis": app_analysis,
        "derived_unknown_reason": derived_unknown,
        "application_analysis_unknown_reason": app_unknown,
        "database": database,
    }
    identity = {
        "repo_scope": str(root),
        "inventory_fingerprint": inventory,
        "sources": [
            [
                item["path"],
                item["sha256"],
                item["kind"],
                item["content_state"],
                item["stat"],
            ]
            for item in dossiers
        ],
        "graph_id": graph_info.get("graph_id"),
        "graph_state": graph_info.get("state"),
        "relations": [
            [item["edge_id"], item["source_sha256"], item["target_sha256"]]
            for item in relations
        ],
        "derived_packets": [
            [item.get("id"), item.get("path"), item.get("sha256")] for item in derived
        ],
        "database_sha256": database.get("sha256"),
    }
    plan["preview_id"] = _sha(_json(identity).encode("utf-8"))
    return plan


def _preview_response(plan: dict[str, Any]) -> dict[str, Any]:
    files = plan["files"]
    return {
        "schema_version": SCHEMA_VERSION,
        "repo_scope": plan["repo_scope"],
        "preview_id": plan["preview_id"],
        "action": "create" if plan["database"]["state"] == "absent" else "rebuild",
        "source_count": sum(1 for item in files if item["kind"] == "source"),
        "markdown_count": sum(1 for item in files if item["kind"] == "markdown"),
        "graph": plan["graph"],
        "relationship_count": len(plan["relations"]),
        "derived_packet_count": len(plan["derived_packets"]),
        "application_analysis_count": len(plan["application_analysis"]),
        "skipped": plan["skipped"],
        "skip_examples": plan["skip_examples"],
        "database": {
            "state": plan["database"]["state"],
            "sha256": plan["database"].get("sha256"),
            "bytes": plan["database"].get("bytes"),
        },
        "inventory_fingerprint": plan["inventory_fingerprint"],
        "examples": [
            {"path": item["path"], "kind": item["kind"], "sha256": item["sha256"]}
            for item in files[:10]
        ],
        "requires_ack": True,
        "side_effects": "none_preview_is_read_only",
        "limits": _library_limits(),
    }


def inspect(repo_scope: str) -> dict[str, Any]:
    """Inspect database and file freshness without reading file bodies or writing."""
    root = _scope(repo_scope)
    return _inspect_database(root, _database_status(root))


def _inspect_database(root: Path, db: dict[str, Any]) -> dict[str, Any]:
    if db["state"] == "absent":
        return {
            "schema_version": SCHEMA_VERSION,
            "repo_scope": str(root),
            "status": "not_built",
            "database_state": "absent",
            "library_path": ".agents/library/repository.sqlite3",
            "current_build_id": None,
            "built_at": None,
            "source_count": 0,
            "markdown_count": 0,
            "graph": {
                "state": "not_checked",
                "freshness": "unknown",
                "graph_id": None,
                "edge_count": 0,
                "derived_count": 0,
                "unknown_reason": "not_built",
            },
            "freshness": "not_built",
            "inventory_fingerprint": None,
            "skipped": {},
            "can_build": True,
            "needs_build": True,
            "limits": _library_limits(),
        }
    if db["state"] != "recognized":
        return {
            "schema_version": SCHEMA_VERSION,
            "repo_scope": str(root),
            "status": "unknown",
            "database_state": db["state"],
            "library_path": ".agents/library/repository.sqlite3",
            "current_build_id": None,
            "built_at": None,
            "source_count": 0,
            "markdown_count": 0,
            "graph": {
                "state": "unknown",
                "freshness": "unknown",
                "graph_id": None,
                "edge_count": 0,
                "derived_count": 0,
                "unknown_reason": db.get("reason", "database_unavailable"),
            },
            "freshness": "unknown",
            "inventory_fingerprint": None,
            "skipped": {},
            "can_build": False,
            "needs_build": False,
            "limits": _library_limits(),
        }
    try:
        fingerprint, current_skipped, _ = _inventory_fingerprint(root)
    except LibraryError as exc:
        return {
            "schema_version": SCHEMA_VERSION,
            "repo_scope": str(root),
            "status": "stale",
            "database_state": "recognized",
            "library_path": ".agents/library/repository.sqlite3",
            "current_build_id": db["current_build_id"],
            "built_at": db["built_at"],
            "source_count": db["source_count"],
            "markdown_count": db["markdown_count"],
            "graph": {
                "state": "unknown",
                "freshness": "unknown",
                "graph_id": db["graph_id"],
                "edge_count": 0,
                "derived_count": 0,
                "unknown_reason": "inventory_failed",
            },
            "freshness": "stale",
            "inventory_fingerprint": db["inventory_fingerprint"],
            "skipped": db["skipped"],
            "can_build": True,
            "needs_build": True,
            "reason": str(exc),
            "limits": _library_limits(),
        }
    graph_now = _graph_snapshot(root, identity_only=True)
    stale_sources = fingerprint != db["inventory_fingerprint"]
    built_graph = db.get("graph_id")
    live_graph = graph_now.get("graph_id")
    graph_capture_missing = (
        graph_now.get("state") == "current" and db.get("graph_state") != "current"
    )
    graph_mismatch = bool(
        live_graph and (live_graph != built_graph or graph_capture_missing)
    )
    graph_unknown = graph_now.get("state") not in {"current"}
    stale = stale_sources or graph_mismatch
    status = (
        "stale"
        if stale
        else (
            "partial" if graph_unknown or db["skipped"] or current_skipped else "ready"
        )
    )
    return {
        "schema_version": SCHEMA_VERSION,
        "repo_scope": str(root),
        "status": status,
        "database_state": "recognized",
        "library_path": ".agents/library/repository.sqlite3",
        "current_build_id": db["current_build_id"],
        "built_at": db["built_at"],
        "source_count": db["source_count"],
        "markdown_count": db["markdown_count"],
        "graph": {
            key: graph_now.get(key)
            for key in (
                "state",
                "freshness",
                "graph_id",
                "edge_count",
                "derived_count",
                "unknown_reason",
            )
        },
        "freshness": "stale" if stale else ("unknown" if graph_unknown else "current"),
        "inventory_fingerprint": fingerprint,
        "skipped": db["skipped"],
        "can_build": True,
        "needs_build": stale,
        "source_inventory_changed": stale_sources,
        "graph_changed": graph_mismatch,
        "graph_capture_missing": graph_capture_missing,
        "limits": _library_limits(),
    }


def preview_build(repo_scope: str) -> dict[str, Any]:
    """Prepare a bounded, read-only snapshot plan; never run Source Lens analysis."""
    root = _scope(repo_scope)
    return _preview_response(_build_plan(root))


@contextlib.contextmanager
def _library_lock(library_fd: int, *, read_only: bool = False) -> Iterator[None]:
    try:
        fd = os.open(
            ".repository-library.lock",
            (os.O_RDONLY if read_only else os.O_RDWR | os.O_CREAT)
            | os.O_NOFOLLOW
            | os.O_NONBLOCK,
            0o600,
            dir_fd=library_fd,
        )
    except OSError:
        raise LibraryError(
            "Unable to acquire the repository-library lock.", 503
        ) from None
    try:
        info = os.fstat(fd)
        if (
            not stat.S_ISREG(info.st_mode)
            or (hasattr(os, "getuid") and info.st_uid != os.getuid())
            or info.st_mode & 0o077
        ):
            raise LibraryError("Repository-library lock is unsafe.", 403)
        try:
            operation = fcntl.LOCK_SH if read_only else fcntl.LOCK_EX
            fcntl.flock(fd, operation | fcntl.LOCK_NB)
        except BlockingIOError:
            raise LibraryError(
                "Repository library is busy; retry the explicit operation.", 503
            ) from None
        yield
    finally:
        try:
            fcntl.flock(fd, fcntl.LOCK_UN)
        finally:
            os.close(fd)


def _create_schema(connection: sqlite3.Connection, root: Path) -> bool:
    connection.execute(f"PRAGMA application_id={APPLICATION_ID}")
    connection.execute(f"PRAGMA user_version={SCHEMA_VERSION}")
    connection.executescript(
        """
        CREATE TABLE IF NOT EXISTS meta(key TEXT PRIMARY KEY, value TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS builds(
            id TEXT PRIMARY KEY, built_at TEXT NOT NULL, graph_id TEXT,
            graph_state TEXT NOT NULL, inventory_fingerprint TEXT NOT NULL,
            source_count INTEGER NOT NULL, markdown_count INTEGER NOT NULL,
            skipped_json TEXT NOT NULL, receipt_id TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS file_versions(
            id INTEGER PRIMARY KEY, path TEXT NOT NULL, source_key TEXT NOT NULL,
            sha256 TEXT,
            kind TEXT NOT NULL CHECK(kind IN ('source','markdown')),
            byte_count INTEGER NOT NULL, compressed_blob BLOB NOT NULL,
            summary TEXT NOT NULL, locators_json TEXT NOT NULL,
            terms TEXT NOT NULL, module_json TEXT, graph_state TEXT NOT NULL,
            graph_member INTEGER NOT NULL, analysis_coverage_json TEXT NOT NULL,
            document_classification_json TEXT,
            derived_json TEXT NOT NULL, application_json TEXT,
            content_state TEXT NOT NULL,
            build_id TEXT NOT NULL, stat_json TEXT NOT NULL,
            UNIQUE(path,source_key), FOREIGN KEY(build_id) REFERENCES builds(id)
        );
        CREATE TABLE IF NOT EXISTS current_files(
            path TEXT PRIMARY KEY, version_id INTEGER NOT NULL,
            stat_json TEXT NOT NULL, build_id TEXT NOT NULL,
            FOREIGN KEY(version_id) REFERENCES file_versions(id),
            FOREIGN KEY(build_id) REFERENCES builds(id)
        );
        CREATE TABLE IF NOT EXISTS graph_snapshots(
            graph_id TEXT PRIMARY KEY, state TEXT NOT NULL, freshness TEXT NOT NULL,
            edge_count INTEGER NOT NULL, derived_count INTEGER NOT NULL,
            application_count INTEGER NOT NULL, unknown_json TEXT NOT NULL,
            created_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS relations(
            id INTEGER PRIMARY KEY, graph_id TEXT NOT NULL, edge_id TEXT,
            source_path TEXT NOT NULL, target_path TEXT NOT NULL,
            source_sha256 TEXT NOT NULL, target_sha256 TEXT NOT NULL,
            kind TEXT NOT NULL, confidence TEXT NOT NULL,
            evidence_json TEXT NOT NULL,
            UNIQUE(graph_id,edge_id,source_path,target_path)
        );
        CREATE INDEX IF NOT EXISTS relations_source_idx ON relations(graph_id,"""
        """source_path);
        CREATE INDEX IF NOT EXISTS relations_target_idx ON relations(graph_id,"""
        """target_path);
        CREATE TABLE IF NOT EXISTS derived_packets(
            graph_id TEXT NOT NULL, packet_id TEXT NOT NULL,
            path TEXT NOT NULL, sha256 TEXT NOT NULL, packet_json TEXT NOT NULL,
            PRIMARY KEY(graph_id,packet_id)
        );
        CREATE INDEX IF NOT EXISTS derived_path_idx ON derived_packets(graph_id,"""
        """path,sha256);
        CREATE TABLE IF NOT EXISTS application_analysis(
            graph_id TEXT NOT NULL, path TEXT NOT NULL, sha256 TEXT NOT NULL,
            analysis_json TEXT NOT NULL, PRIMARY KEY(graph_id,path)
        );
        CREATE TABLE IF NOT EXISTS packets(
            packet_id TEXT PRIMARY KEY, created_at TEXT NOT NULL,
            active_path TEXT, query_sha256 TEXT NOT NULL,
            payload_json TEXT NOT NULL, payload_sha256 TEXT NOT NULL
        );
        CREATE INDEX IF NOT EXISTS packets_active_idx ON packets(active_path,"""
        """created_at);
        CREATE TABLE IF NOT EXISTS packet_items(
            packet_id TEXT NOT NULL, ordinal INTEGER NOT NULL,
            path TEXT NOT NULL, sha256 TEXT, summary TEXT NOT NULL,
            PRIMARY KEY(packet_id,path),"""
        """ FOREIGN KEY(packet_id) REFERENCES packets(packet_id)
        );
        CREATE INDEX IF NOT EXISTS packet_items_path_idx ON packet_items(path,sha256);
        CREATE TABLE IF NOT EXISTS usage_events(
            id INTEGER PRIMARY KEY, packet_id TEXT NOT NULL, path TEXT NOT NULL,
            sha256 TEXT, evidence_class TEXT NOT NULL,
            evidence_json TEXT NOT NULL, recorded_at TEXT NOT NULL,
            UNIQUE(packet_id,path),
            FOREIGN KEY(packet_id,path) REFERENCES packet_items(packet_id,path)
        );
        CREATE INDEX IF NOT EXISTS usage_path_idx ON usage_events(path,"""
        """sha256,recorded_at);
        CREATE INDEX IF NOT EXISTS usage_packet_idx ON usage_events(packet_id,"""
        """path,sha256);
        CREATE TABLE IF NOT EXISTS verified_playbooks(
            playbook_id TEXT PRIMARY KEY,
            title TEXT NOT NULL,
            problem TEXT NOT NULL,
            fix_summary TEXT NOT NULL,
            verification_cmd TEXT NOT NULL,
            verified_at TEXT NOT NULL,
            anchor_paths_json TEXT NOT NULL,
            anchor_hashes_json TEXT NOT NULL,
            symbol_hashes_json TEXT NOT NULL,
            tags_json TEXT NOT NULL,
            status TEXT NOT NULL DEFAULT 'active',
            success_count INTEGER NOT NULL DEFAULT 1,
            stale_reason TEXT NOT NULL DEFAULT ''
        );
        CREATE INDEX IF NOT EXISTS verified_playbooks_status_idx
            ON verified_playbooks(status, verified_at);
        """
    )
    existing = connection.execute("SELECT value FROM meta WHERE key='fts5' ").fetchone()
    if existing is not None:
        return existing[0] == "1"
    fts = True
    try:
        connection.execute(
            "CREATE VIRTUAL TABLE IF "
            "NOT EXISTS file_fts USIN"
            "G fts5(path UNINDEXED, s"
            "ha256 UNINDEXED, summary"
            ", terms, tokenize='unico"
            "de61')"
        )
    except sqlite3.OperationalError:
        fts = False
    connection.execute(
        "INSERT OR REPLACE INTO meta(key,value) VALUES('fts5',?)",
        ("1" if fts else "0",),
    )
    connection.execute(
        "INSERT OR REPLACE INTO meta(key,value) VALUES('repo_scope',?)", (str(root),)
    )
    connection.execute(
        "INSERT OR REPLACE INTO meta(key,value) VALUES('schema_version',?)",
        (str(SCHEMA_VERSION),),
    )
    connection.execute(
        "INSERT OR IGNORE INTO meta(key,value) VALUES('current_build_id','')"
    )
    return fts


def _initialize_database(connection: sqlite3.Connection, root: Path) -> bool:
    connection.execute("PRAGMA foreign_keys=ON")
    connection.execute("PRAGMA busy_timeout=5000")
    # Keep DELETE journal mode intentionally: single-file atomic swaps, SHA-256 backups,
    # and /proc/self/fd immutable read-only mounts require zero -wal/-shm sidecars.
    connection.execute("PRAGMA journal_mode=DELETE")
    connection.execute("PRAGMA synchronous=FULL")
    fts = _create_schema(connection, root)
    row = connection.execute("SELECT value FROM meta WHERE key='repo_scope'").fetchone()
    if row is None or row[0] != str(root):
        raise LibraryError("Repository library scope mismatch.", 403)
    return fts


def _insert_plan(
    connection: sqlite3.Connection, plan: dict[str, Any], build_id: str, receipt_id: str
) -> None:
    graph_info = plan["graph"]
    built_at = _utc_now()
    files = plan["files"]
    source_count = sum(1 for item in files if item["kind"] == "source")
    markdown_count = len(files) - source_count
    graph_id = graph_info.get("graph_id")
    connection.execute("BEGIN IMMEDIATE")
    connection.execute(
        "INSERT INTO builds(id,bu"
        "ilt_at,graph_id,graph_st"
        "ate,inventory_fingerprin"
        "t,source_count,markdown_"
        "count,skipped_json,recei"
        "pt_id) VALUES(?,?,?,?,?,"
        "?,?,?,?)",
        (
            build_id,
            built_at,
            graph_id,
            graph_info.get("state", "unknown"),
            plan["inventory_fingerprint"],
            source_count,
            markdown_count,
            _json(plan["skipped"]),
            receipt_id,
        ),
    )
    for item in files:
        source_key = _sha(
            _json(
                [
                    item["path"],
                    item["sha256"],
                    item["stat"],
                    item["content_state"],
                    item["graph_state"],
                    item["graph_member"],
                    item["analysis_coverage"],
                    item["derived_packets"],
                    item["application_analysis"],
                ]
            ).encode("utf-8")
        )
        cursor = connection.execute(
            "INSERT OR IGNORE INTO fi"
            "le_versions(path,source_"
            "key,sha256,kind,byte_cou"
            "nt,compressed_blob,summa"
            "ry,locators_json,terms,m"
            "odule_json,graph_state,g"
            "raph_member,analysis_cov"
            "erage_json,document_clas"
            "sification_json,derived_"
            "json,application_json,co"
            "ntent_state,build_id,sta"
            "t_json) VALUES(?,?,?,?,?"
            ",?,?,?,?,?,?,?,?,?,?,?,?"
            ",?,?)",
            (
                item["path"],
                source_key,
                item["sha256"],
                item["kind"],
                item["bytes"],
                item["compressed"],
                item["summary"],
                _json(item["locators"]),
                item["terms"],
                _json(item["module"]) if item["module"] else None,
                item["graph_state"],
                1 if item["graph_member"] else 0,
                _json(item["analysis_coverage"]),
                _json(item["document_classification"])
                if item["document_classification"]
                else None,
                _json(item["derived_packets"]),
                _json(item["application_analysis"])
                if item["application_analysis"]
                else None,
                item["content_state"],
                build_id,
                _json(item["stat"]),
            ),
        )
        row = connection.execute(
            "SELECT id FROM file_versions WHERE path=? AND source_key=?",
            (item["path"], source_key),
        ).fetchone()
        if row is None:
            raise LibraryError("Unable to persist a source dossier.", 500)
        version_id = row[0]
        connection.execute(
            "INSERT OR REPLACE INTO c"
            "urrent_files(path,versio"
            "n_id,stat_json,build_id)"
            " VALUES(?,?,?,?)",
            (item["path"], version_id, _json(item["stat"]), build_id),
        )
        if (
            cursor.rowcount
            and connection.execute(
                "SELECT value FROM meta WHERE key='fts5'"
            ).fetchone()[0]
            == "1"
        ):
            connection.execute(
                "INSERT INTO file_fts(row"
                "id,path,sha256,summary,t"
                "erms) VALUES(?,?,?,?,?)",
                (
                    version_id,
                    item["path"],
                    item["sha256"],
                    item["summary"],
                    item["terms"],
                ),
            )
    keep = {item["path"] for item in files}
    if keep:
        connection.execute("CREATE TEMP TABLE keep_paths(path TEXT PRIMARY KEY)")
        connection.executemany(
            "INSERT INTO keep_paths(path) VALUES(?)", [(path,) for path in keep]
        )
        connection.execute(
            "DELETE FROM current_files WHERE path NOT IN (SELECT path FROM keep_paths)"
        )
        connection.execute("DROP TABLE keep_paths")
    else:
        connection.execute("DELETE FROM current_files")
    if graph_id and graph_info.get("state") == "current":
        connection.execute(
            "INSERT OR REPLACE INTO gr"
            "aph_snapshots(graph_id,s"
            "tate,freshness,edge_coun"
            "t,derived_count,applicat"
            "ion_count,unknown_json,c"
            "reated_at) VALUES(?,?,?,"
            "?,?,?,?,?)",
            (
                graph_id,
                graph_info.get("state", "unknown"),
                graph_info.get("freshness", "unknown"),
                len(plan["relations"]),
                len(plan["derived_packets"]),
                len(plan["application_analysis"]),
                _json(
                    {
                        "derived": plan["derived_unknown_reason"],
                        "application_analysis": plan[
                            "application_analysis_unknown_reason"
                        ],
                    }
                ),
                built_at,
            ),
        )
        for relation in plan["relations"]:
            connection.execute(
                "INSERT OR IGNORE INTO re"
                "lations(graph_id,edge_id"
                ",source_path,target_path"
                ",source_sha256,target_sh"
                "a256,kind,confidence,evi"
                "dence_json) VALUES(?,?,?"
                ",?,?,?,?,?,?)",
                (
                    graph_id,
                    relation.get("edge_id"),
                    relation["source_path"],
                    relation["target_path"],
                    relation["source_sha256"],
                    relation["target_sha256"],
                    relation["kind"],
                    relation["confidence"],
                    _json(relation["evidence"]),
                ),
            )
        for packet in plan["derived_packets"]:
            connection.execute(
                "INSERT OR IGNORE INTO de"
                "rived_packets(graph_id,p"
                "acket_id,path,sha256,pac"
                "ket_json) VALUES(?,?,?,?"
                ",?)",
                (
                    graph_id,
                    str(packet.get("id") or _sha(_json(packet).encode())),
                    packet["path"],
                    packet["sha256"],
                    _json(packet),
                ),
            )
        for path, record in plan["application_analysis"].items():
            connection.execute(
                "INSERT OR IGNORE INTO ap"
                "plication_analysis(graph"
                "_id,path,sha256,analysis"
                "_json) VALUES(?,?,?,?)",
                (graph_id, path, record["sha256"], _json(record)),
            )
    connection.execute(
        "INSERT OR REPLACE INTO meta(key,value) VALUES('current_build_id',?)",
        (build_id,),
    )
    connection.execute(
        "INSERT OR REPLACE INTO meta(key,value) VALUES('current_graph_id',?)",
        (graph_id if plan["graph"].get("state") == "current" and graph_id else "",),
    )
    connection.execute(
        "INSERT OR REPLACE INTO meta(key,value) VALUES('inventory_fingerprint',?)",
        (plan["inventory_fingerprint"],),
    )
    connection.execute("COMMIT")


def _write_new_file(
    directory_fd: int, name: str, data: bytes, mode: int = 0o600
) -> None:
    fd = os.open(
        name,
        os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_NONBLOCK,
        mode,
        dir_fd=directory_fd,
    )
    try:
        view = memoryview(data)
        offset = 0
        while offset < len(view):
            offset += os.write(fd, view[offset:])
        os.fsync(fd)
    finally:
        os.close(fd)


def _copy_fd_to_new(directory_fd: int, name: str, source_fd: int) -> str:
    info = os.fstat(source_fd)
    if info.st_size > MAX_DATABASE_BYTES:
        raise LibraryError(
            "Existing library is too large to preserve for rebuild.", 413
        )
    target_fd = os.open(
        name,
        os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_NONBLOCK,
        0o600,
        dir_fd=directory_fd,
    )
    digest = hashlib.sha256()
    try:
        offset = 0
        while offset < info.st_size:
            block = os.pread(source_fd, min(1024 * 1024, info.st_size - offset), offset)
            if not block:
                raise LibraryError(
                    "Existing library changed during preimage capture.", 409
                )
            digest.update(block)
            view = memoryview(block)
            written = 0
            while written < len(view):
                written += os.write(target_fd, view[written:])
            offset += len(block)
        if _stat_key(info) != _stat_key(os.fstat(source_fd)):
            raise LibraryError("Existing library changed during preimage capture.", 409)
        os.fsync(target_fd)
    finally:
        os.close(target_fd)
    return digest.hexdigest()


def _write_receipt(library_fd: int, receipt_name: str, receipt: dict[str, Any]) -> None:
    temp_name = f".{receipt_name}.{uuid.uuid4().hex}.tmp"
    _write_new_file(library_fd, temp_name, (_json(receipt) + "\n").encode("utf-8"))
    os.replace(temp_name, receipt_name, src_dir_fd=library_fd, dst_dir_fd=library_fd)
    os.fsync(library_fd)


def _receipt_id(value: Any) -> str:
    try:
        if str(uuid.UUID(value)) == value:
            return value
    except (ValueError, TypeError, AttributeError):
        pass
    raise LibraryError("Use an exact database receipt ID.")


def _open_private(library_fd: int, name: str, maximum: int) -> int:
    fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=library_fd)
    info = os.fstat(fd)
    if (
        not stat.S_ISREG(info.st_mode)
        or (hasattr(os, "getuid") and info.st_uid != os.getuid())
        or info.st_mode & 0o077
        or info.st_nlink != 1
        or info.st_size > maximum
    ):
        os.close(fd)
        raise LibraryError("Database recovery artifact is unsafe or oversized.", 409)
    return fd


def _database_receipt(library_fd: int, root: Path, name: str) -> dict:
    match = _RECEIPT_NAME.fullmatch(name)
    if not match:
        raise LibraryError("Unrecognized database recovery receipt name.")
    kind, identifier, pending = match.groups()
    _receipt_id(identifier)
    with os.fdopen(_open_private(library_fd, name, 16384), "rb") as stream:
        prior = os.fstat(stream.fileno())
        raw = stream.read(16385)
        if len(raw) > 16384 or _stat_key(prior) != _stat_key(os.fstat(stream.fileno())):
            raise LibraryError("Database receipt changed while being read.", 409)
    try:
        value = json.loads(raw)
    except (UnicodeError, ValueError, RecursionError):
        raise LibraryError("Database receipt is not valid JSON.", 409) from None
    allowed_states = ("pending", "ready_to_publish") if pending else ("applied",)
    prefix = f"{kind}-{identifier}.preimage.sqlite3"
    if not isinstance(value, dict) or (
        value.get("schema_version") != 1
        or value.get("receipt_id") != identifier
        or value.get("repo_scope") != str(root)
        or value.get("target") != _DB_PATH
        or value.get("operation") != _BACKUP_OPERATIONS[kind]
        or value.get("status") not in allowed_states
        or value.get("preimage")
        not in (None, ".agents/library/" + prefix, ".agents/library/" + prefix + ".zst")
    ):
        raise LibraryError(
            "Database receipt identity, scope or status is invalid.", 409
        )
    for key in ("preimage_sha256", "postimage_sha256"):
        digest = value.get(key)
        if digest is None and (
            key == "preimage_sha256"
            and value.get("preimage") is None
            or key == "postimage_sha256"
            and value["status"] == "pending"
        ):
            continue
        if not isinstance(digest, str) or not _HASH.fullmatch(digest):
            raise LibraryError("Database receipt is missing a valid file hash.", 409)
    return value


def _artifact_name(receipt: dict) -> str:
    if not receipt.get("preimage"):
        raise LibraryError("This build has no previous database snapshot.", 409)
    return receipt["preimage"].rsplit("/", 1)[1]


def _backup_fd(library_fd: int, receipt: dict) -> tuple[str, int]:
    name = _artifact_name(receipt)
    try:
        fd = _open_private(library_fd, name, MAX_DATABASE_BYTES)
    except FileNotFoundError:
        if name.endswith(".zst"):
            raise
        # A completed lossless migration leaves the original build receipt
        # unchanged. The stored object still has to decode to its exact hash.
        name += ".zst"
        fd = _open_private(library_fd, name, MAX_DATABASE_BYTES)
    return name, fd


def _backup_budget(library_fd: int) -> dict:
    total, scratch, snapshots = 0, 0, set()
    for name in os.listdir(library_fd):
        is_backup = _BACKUP_NAME.fullmatch(name)
        if not is_backup and not _BACKUP_SCRATCH_NAME.fullmatch(name):
            continue
        try:
            info = os.stat(name, dir_fd=library_fd, follow_symlinks=False)
        except FileNotFoundError:
            continue
        if is_backup:
            total += info.st_size
            snapshots.add(name.removesuffix(".zst"))
        else:
            scratch += info.st_size
    return {
        "stored_bytes": total,
        "scratch_bytes": scratch,
        "snapshot_count": len(snapshots),
        "max_bytes": MAX_BACKUP_BYTES,
        "max_snapshots": MAX_BACKUP_COUNT,
        "auto_cooldown_seconds": AUTO_BUILD_COOLDOWN_SECONDS,
    }


def _require_backup_room(
    library_fd: int, proposed_bytes: int, *, additional_snapshots: int = 1
) -> None:
    budget = _backup_budget(library_fd)
    if (
        budget["snapshot_count"] + additional_snapshots > MAX_BACKUP_COUNT
        or budget["stored_bytes"] + budget["scratch_bytes"] + proposed_bytes
        > MAX_BACKUP_BYTES
    ):
        raise LibraryError(
            "Database backup retention limit reached. Review retained backups before replacing the live database.",
            409,
        )


def _selected_receipt(library_fd: int, root: Path, identifier: str) -> tuple[str, dict]:
    identifier = _receipt_id(identifier)
    for kind in _BACKUP_OPERATIONS:
        name = f"{kind}-{identifier}.receipt.json"
        try:
            applied = _database_receipt(library_fd, root, name)
        except FileNotFoundError:
            try:
                _database_receipt(library_fd, root, name + ".pending")
            except FileNotFoundError:
                continue
            raise LibraryError(
                "This database operation is pending and requires separate recovery review.",
                409,
            ) from None
        try:
            pending = _database_receipt(library_fd, root, name + ".pending")
        except FileNotFoundError:
            return kind, applied
        if not _matching_applied_receipt(library_fd, root, name + ".pending", pending):
            raise LibraryError("Applied and pending database receipts disagree.", 409)
        return kind, applied
    raise LibraryError("Database receipt was not found in this project.", 404)


def list_database_backups(repo_scope: str) -> dict:
    root = _scope(repo_scope)
    report = {
        "success": True,
        "repo_scope": str(root),
        "backups": [],
        "pending": [],
        "unavailable": [],
        "omitted_count": 0,
        "budget": {},
    }
    try:
        with _library_directory(root) as fd:
            report["budget"] = _backup_budget(fd)
            names = [name for name in os.listdir(fd) if _RECEIPT_NAME.fullmatch(name)]
            for name in sorted(names)[:512]:
                identifier = _RECEIPT_NAME.fullmatch(name)[2]
                try:
                    receipt = _database_receipt(fd, root, name)
                    if name.endswith(".pending"):
                        if not _matching_applied_receipt(fd, root, name, receipt):
                            report["pending"].append(
                                {
                                    key: receipt.get(key)
                                    for key in (
                                        "receipt_id",
                                        "operation",
                                        "status",
                                        "created_at",
                                        "source_receipt_id",
                                    )
                                }
                            )
                        continue
                    try:
                        pending = _database_receipt(fd, root, name + ".pending")
                    except FileNotFoundError:
                        pass
                    else:
                        if not _matching_applied_receipt(
                            fd, root, name + ".pending", pending
                        ):
                            raise LibraryError(
                                "Applied and pending database receipts disagree.", 409
                            )
                    artifact, backup = _backup_fd(fd, receipt)
                    with os.fdopen(backup, "rb") as stream:
                        size = os.fstat(stream.fileno()).st_size
                    report["backups"].append(
                        {
                            **{
                                key: receipt.get(key)
                                for key in (
                                    "receipt_id",
                                    "operation",
                                    "created_at",
                                    "preimage_sha256",
                                    "postimage_sha256",
                                )
                            },
                            "format": "zstd" if artifact.endswith(".zst") else "sqlite",
                            "bytes": size,
                        }
                    )
                except (OSError, LibraryError) as exc:
                    report["unavailable"].append(
                        {"receipt_id": identifier, "reason": str(exc)}
                    )
            report["omitted_count"] = max(0, len(names) - 512)
    except FileNotFoundError:
        pass
    report["backups"].sort(
        key=lambda row: (str(row["created_at"]), row["receipt_id"]), reverse=True
    )
    return report


def _read_codec_output(output: int, target_fd: int | None, deadline: float):
    digest = hashlib.sha256()
    size = 0
    while True:
        remaining = deadline - time.monotonic()
        if remaining <= 0 or not select.select([output], [], [], remaining)[0]:
            raise LibraryError("Database snapshot codec exceeded its time budget.", 503)
        block = os.read(output, 1024 * 1024)
        if not block:
            break
        size += len(block)
        if size > MAX_DATABASE_BYTES:
            raise LibraryError("Database snapshot exceeded its byte budget.", 413)
        digest.update(block)
        if target_fd is not None:
            view = memoryview(block)
            while view:
                view = view[os.write(target_fd, view) :]
    return digest, size


def _codec(
    source_fd: int, target_fd: int | None, *, decompress: bool
) -> tuple[str, int]:
    """Run the fixed codec with bounded wall time and decoded output."""
    zstd_path = shutil.which("zstd") or _ZSTD
    if not zstd_path or not os.access(zstd_path, os.X_OK):
        raise LibraryError(
            "Zstandard (zstd) is unavailable on PATH or /usr/bin/zstd.", 503
        )
    args = ["-d", "--memory=64MB"] if decompress else ["-T1", "-3"]
    original = os.fstat(source_fd)
    os.lseek(source_fd, 0, os.SEEK_SET)
    deadline = time.monotonic() + 12
    with subprocess.Popen(
        [zstd_path, "-q", "-c", *args],
        stdin=source_fd,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
    ) as process:
        try:
            assert process.stdout is not None
            output = process.stdout.fileno()
            digest, size = _read_codec_output(output, target_fd, deadline)
            if process.wait(timeout=max(0.01, deadline - time.monotonic())) != 0:
                raise LibraryError("Database snapshot codec rejected the file.", 409)
        except subprocess.TimeoutExpired:
            raise LibraryError(
                "Database snapshot codec exceeded its time budget.", 503
            ) from None
        finally:
            if process.poll() is None:
                process.kill()
                process.wait()
    if _stat_key(original) != _stat_key(os.fstat(source_fd)):
        raise LibraryError(
            "Database snapshot changed during compression or decoding.", 409
        )
    return digest.hexdigest(), size


def _verified_snapshot(library_fd: int, receipt: dict) -> tuple[str, str, int]:
    name, fd = _backup_fd(library_fd, receipt)
    try:
        digest, size = (
            _codec(fd, None, decompress=True) if name.endswith(".zst") else _hash_fd(fd)
        )
    finally:
        os.close(fd)
    if digest != receipt["preimage_sha256"]:
        raise LibraryError("Database snapshot does not match its receipt hash.", 409)
    return name, digest, size


def _verify_compressed_stage(library_fd, stage, source, expected_hash):
    existing = _open_private(library_fd, stage, MAX_DATABASE_BYTES)
    try:
        decoded, stored_size = _codec(existing, None, decompress=True)
        stored = os.fstat(existing)
    finally:
        os.close(existing)
    if decoded != expected_hash:
        raise LibraryError("Compressed backup failed exact readback.", 409) from None
    if stored_size != os.fstat(source).st_size:
        raise LibraryError("Compressed backup failed size verification.", 409) from None
    return decoded, stored


def _publish_compressed_stage(library_fd, stage, compressed, stored):
    # All Library publishers use the same lock. Recheck the name just
    # before replacing it so an unexpected existing file is preserved.
    try:
        os.stat(compressed, dir_fd=library_fd, follow_symlinks=False)
    except FileNotFoundError:
        os.replace(stage, compressed, src_dir_fd=library_fd, dst_dir_fd=library_fd)
    else:
        raise LibraryError(
            "Compressed destination changed during verification.", 409
        ) from None
    os.fsync(library_fd)
    published = os.stat(compressed, dir_fd=library_fd, follow_symlinks=False)
    # Rename can change ctime, so compare the remaining identity fields.
    before, after = _stat_key(stored), _stat_key(published)
    if before[:4] + before[5:] != after[:4] + after[5:]:
        raise LibraryError(
            "Published compressed backup changed during verification.", 409
        ) from None
    return published


def _clear_owned_compression_stage(library_fd, stage, stage_identity):
    if stage_identity is not None:
        try:
            info = os.stat(stage, dir_fd=library_fd, follow_symlinks=False)
            if (info.st_dev, info.st_ino) == stage_identity:
                os.unlink(stage, dir_fd=library_fd)
        except FileNotFoundError:
            pass


def _compress_snapshot(library_fd: int, receipt: dict) -> bool:
    name = _artifact_name(receipt)
    if name.endswith(".zst"):
        _verified_snapshot(library_fd, receipt)
        return False
    compressed = name + ".zst"
    try:
        source = _open_private(library_fd, name, MAX_DATABASE_BYTES)
    except FileNotFoundError:
        _verified_snapshot(library_fd, receipt)
        return False
    stage = "." + compressed + "." + str(uuid.uuid4()) + ".tmp"
    stage_identity = None
    try:
        if _hash_fd(source)[0] != receipt["preimage_sha256"]:
            raise LibraryError("Uncompressed backup does not match its receipt.", 409)
        try:
            existing = _open_private(library_fd, compressed, MAX_DATABASE_BYTES)
        except FileNotFoundError:
            output = os.open(
                stage,
                os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW,
                0o600,
                dir_fd=library_fd,
            )
            try:
                info = os.fstat(output)
                stage_identity = (info.st_dev, info.st_ino)
                _codec(source, output, decompress=False)
                os.fsync(output)
            finally:
                os.close(output)
            decoded, stored = _verify_compressed_stage(
                library_fd,
                stage,
                source,
                receipt["preimage_sha256"],
            )
            if stored.st_size >= os.fstat(source).st_size:
                return False
            stored = _publish_compressed_stage(library_fd, stage, compressed, stored)
        else:
            try:
                decoded, _ = _codec(existing, None, decompress=True)
                stored = os.fstat(existing)
                os.fsync(existing)
            finally:
                os.close(existing)
        if decoded != receipt["preimage_sha256"]:
            raise LibraryError(
                "Stored compressed backup does not match the receipt.", 409
            )
        if stored.st_size >= os.fstat(source).st_size:
            return False
        if (
            _stat_key(os.stat(name, dir_fd=library_fd, follow_symlinks=False))
            != _stat_key(os.fstat(source))
            or _stat_key(os.stat(compressed, dir_fd=library_fd, follow_symlinks=False))
            != _stat_key(stored)
            or _hash_fd(source)[0] != receipt["preimage_sha256"]
        ):
            raise LibraryError(
                "Backup drifted before retirement of its duplicate.", 409
            )
        os.fsync(library_fd)
        os.unlink(name, dir_fd=library_fd)
        os.fsync(library_fd)
        return True
    finally:
        os.close(source)
        _clear_owned_compression_stage(library_fd, stage, stage_identity)


def _compression_sources(fd, root):
    sources = {}
    for name in sorted(os.listdir(fd)):
        match = _RECEIPT_NAME.fullmatch(name)
        if not match or match[3]:
            continue
        receipt = _database_receipt(fd, root, name)
        try:
            pending = _database_receipt(fd, root, name + ".pending")
        except FileNotFoundError:
            pass
        else:
            if not _matching_applied_receipt(fd, root, name + ".pending", pending):
                continue
        artifact = receipt.get("preimage")
        if not artifact or artifact.endswith(".zst"):
            continue
        try:
            original = _open_private(fd, _artifact_name(receipt), MAX_DATABASE_BYTES)
        except FileNotFoundError:
            continue
        try:
            # The receipt binds the content. File identity binds this preview
            # to the exact set of retained originals selected for migration.
            sources[name] = {
                "receipt_id": receipt["receipt_id"],
                "preimage_sha256": receipt["preimage_sha256"],
                "identity": _stat_key(os.fstat(original)),
                "receipt_sha256": _sha(_json(receipt).encode()),
            }
        finally:
            os.close(original)
    return sources


def _open_compression_receipt(fd, reviewed, preview, ack):
    identifier = str(
        uuid.uuid5(uuid.NAMESPACE_URL, "anisguard-library-compression:" + ack)
    )
    recovery = f"compression-{identifier}.receipt.json"
    try:
        with os.fdopen(_open_private(fd, recovery, 1024 * 1024), "rb") as stream:
            receipt = json.load(stream)
    except FileNotFoundError:
        if reviewed != preview:
            raise LibraryError("Compression backup inventory changed.", 409) from None
        receipt = {
            **preview,
            "receipt_id": identifier,
            "status": "pending",
            "created_at": _utc_now(),
            "completed": [],
        }
        _write_receipt(fd, recovery, receipt)
    except (ValueError, UnicodeError, RecursionError):
        raise LibraryError("Compression recovery receipt is invalid.", 409) from None
    if not isinstance(receipt, dict) or (
        receipt.get("receipt_id") != identifier
        or receipt.get("status") not in ("pending", "applied")
        or any(receipt.get(key) != value for key, value in reviewed.items())
        or not isinstance(receipt.get("completed"), list)
    ):
        raise LibraryError(
            "Compression recovery receipt differs from the reviewed preview.", 409
        )
    return recovery, receipt


def _apply_backup_compression(fd, root, recovery, receipt, sources):
    if receipt["status"] == "applied":
        return receipt
    original_sources = receipt["sources"]
    if any(original_sources.get(name) != entry for name, entry in sources.items()):
        raise LibraryError("Compression backup inventory changed during recovery.", 409)
    for name, entry in original_sources.items():
        source_receipt = _database_receipt(fd, root, name)
        if _sha(_json(source_receipt).encode()) != entry["receipt_sha256"]:
            raise LibraryError(
                "Database build receipt drifted during compression.", 409
            )
        if name in sources:
            converted = _compress_snapshot(fd, source_receipt)
        else:
            # An interruption may occur after retirement and before its
            # progress receipt. Re-read the replacement before resuming.
            encoded, _, _ = _verified_snapshot(fd, source_receipt)
            if not encoded.endswith(".zst"):
                raise LibraryError("Compression source changed during recovery.", 409)
            converted = True
        identifier = source_receipt["receipt_id"]
        if converted and identifier not in receipt["completed"]:
            receipt["completed"].append(identifier)
            _write_receipt(fd, recovery, receipt)
    receipt["status"] = "applied"
    receipt["budget"] = _backup_budget(fd)
    _write_receipt(fd, recovery, receipt)
    return receipt


def compress_database_backups(
    repo_scope: str, reviewed: dict | None = None, ack: str | None = None
) -> dict:
    """Review or encode applied backup files without changing original receipts."""
    root = _scope(repo_scope)
    if reviewed is not None and _connected_read_only():
        raise LibraryError("Connected repository scope is read-only.", 403)
    with _library_directory(root) as fd, _library_lock(fd, read_only=reviewed is None):
        if _restore_pending(fd, root):
            raise LibraryError(
                "Finish the interrupted database restore before compressing backups.",
                409,
            )
        sources = _compression_sources(fd, root)
        preview = {
            "repo_scope": str(root),
            "action": "compress_database_backups",
            "sources": sources,
        }
        preview["preview_id"] = _sha(_json(preview).encode())
        if reviewed is None:
            return preview
        if (
            not isinstance(reviewed, dict)
            or reviewed.get("repo_scope") != str(root)
            or not isinstance(ack, str)
            or not _HASH.fullmatch(ack)
            or reviewed.get("preview_id") != ack
            or _sha(
                _json({k: v for k, v in reviewed.items() if k != "preview_id"}).encode()
            )
            != ack
        ):
            raise LibraryError("Compression preview or acknowledgement changed.", 409)
        recovery, receipt = _open_compression_receipt(fd, reviewed, preview, ack)
        return _apply_backup_compression(fd, root, recovery, receipt, sources)


def _database_restore_preview(
    library_fd: int, root: Path, identifier: str, review_id: str
) -> dict:
    kind, receipt = _selected_receipt(library_fd, root, identifier)
    name, target, size = _verified_snapshot(library_fd, receipt)
    with _read_database(library_fd, root) as (_, _, current):
        if kind == "restore" and current != receipt["postimage_sha256"]:
            raise LibraryError(
                "Live database drifted after the restore being reversed.", 409
            )
    directory = os.fstat(library_fd)
    payload = {
        "repo_scope": str(root),
        "receipt_id": identifier,
        "source_kind": kind,
        "format": "zstd" if name.endswith(".zst") else "sqlite",
        "source_bytes": size,
        "live_sha256": current,
        "preimage_sha256": target,
        "postimage_sha256": receipt["postimage_sha256"],
        "destination": str(state_path(root, _DB_PATH)),
        "destination_identity": [str(directory.st_dev), str(directory.st_ino)],
        "source_receipt_sha256": _sha(_json(receipt).encode()),
        "review_id": review_id,
    }
    return {**payload, "preview_id": _sha(_json(payload).encode())}


def preview_database_restore(repo_scope: str, receipt_id: str) -> dict:
    root = _scope(repo_scope)
    with _library_directory(root) as fd, _library_lock(fd, read_only=True):
        identifier = _receipt_id(receipt_id)
        for name in os.listdir(fd):
            match = _RECEIPT_NAME.fullmatch(name)
            if not match or match[1] != "restore" or not match[3]:
                continue
            pending = _database_receipt(fd, root, name)
            if pending.get(
                "source_receipt_id"
            ) != identifier or _matching_applied_receipt(fd, root, name, pending):
                continue
            reviewed = pending.get("reviewed_preview")
            if not isinstance(reviewed, dict):
                raise LibraryError(
                    "Interrupted restore is missing its reviewed preview.", 409
                )
            _validate_restore_ack(root, reviewed, pending.get("expected_preview_id"))
            with _read_database(fd, root) as (_, _, live):
                if live not in (
                    pending["preimage_sha256"],
                    pending["postimage_sha256"],
                ):
                    raise LibraryError(
                        "Live database drifted after the interrupted restore.", 409
                    )
            return reviewed
        return _database_restore_preview(fd, root, receipt_id, str(uuid.uuid4()))


def _stage_snapshot(library_fd: int, receipt: dict, stage_name: str) -> str:
    name, source = _backup_fd(library_fd, receipt)
    try:
        if not name.endswith(".zst"):
            return _copy_fd_to_new(library_fd, stage_name, source)
        target = os.open(
            stage_name,
            os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW,
            0o600,
            dir_fd=library_fd,
        )
        try:
            digest, _ = _codec(source, target, decompress=True)
            os.fsync(target)
            return digest
        finally:
            os.close(target)
    finally:
        os.close(source)


def _matching_applied_receipt(
    library_fd: int, root: Path, pending: str, receipt: dict
) -> bool:
    try:
        final = _database_receipt(library_fd, root, pending.removesuffix(".pending"))
    except FileNotFoundError:
        return False
    return all(
        final.get(key) == receipt.get(key)
        for key in (
            "stage",
            "preimage",
            "preimage_sha256",
            "postimage_sha256",
            "expected_preview_id",
            "source_receipt_id",
            "reviewed_preview",
        )
    )


def _restore_pending(library_fd: int, root: Path, *, ignore: str | None = None) -> bool:
    for name in os.listdir(library_fd):
        if (
            name == ignore
            or not name.startswith("restore-")
            or not name.endswith(".receipt.json.pending")
        ):
            continue
        pending = _database_receipt(library_fd, root, name)
        if not _matching_applied_receipt(library_fd, root, name, pending):
            return True
    return False


def _validate_restore_ack(root: Path, preview: dict, ack: str | None) -> str:
    if not isinstance(preview, dict) or preview.get("repo_scope") != str(root):
        raise LibraryError("Restore preview does not match this repository scope.", 403)
    identifier = preview.get("preview_id")
    if (
        not isinstance(identifier, str)
        or not _HASH.fullmatch(identifier)
        or identifier != ack
    ):
        raise LibraryError("Restore requires the exact preview acknowledgement.", 403)
    if (
        _sha(_json({k: v for k, v in preview.items() if k != "preview_id"}).encode())
        != identifier
    ):
        raise LibraryError("Database restore preview fields changed.", 409)
    return identifier


def _finish_restore(library_fd: int, receipt: dict, final: str, pending: str) -> dict:
    if receipt["status"] != "ready_to_publish":
        raise LibraryError("Database restore was not ready to publish.", 409)
    final_receipt = {**receipt, "status": "applied", "applied_at": _utc_now()}
    _write_receipt(library_fd, final, final_receipt)
    os.unlink(pending, dir_fd=library_fd)
    os.fsync(library_fd)
    return _restore_result(final_receipt, final)


def _restore_result(receipt: dict, name: str) -> dict:
    return {
        **receipt,
        "receipt_path": str(
            state_path(Path(receipt["repo_scope"]), ".agents/library/" + name)
        ),
    }


def _read_validated_file(library_fd: int, root: Path, name: str) -> str:
    with os.fdopen(_open_private(library_fd, name, MAX_DATABASE_BYTES), "rb") as stream:
        with contextlib.closing(_connect_readonly(stream.fileno())) as connection:
            _validate_database(connection, root)
        return _hash_fd(stream.fileno())[0]


def _resume_pending_restore(library_fd, root, final, pending, preview, existing):
    if (
        existing.get("expected_preview_id") != preview["preview_id"]
        or existing["preimage_sha256"] != preview["live_sha256"]
        or existing["postimage_sha256"] != preview["preimage_sha256"]
        or existing.get("source_receipt_id") != preview["receipt_id"]
    ):
        raise LibraryError(
            "Interrupted restore does not match the acknowledged preview.", 409
        ) from None
    with _read_database(library_fd, root) as (_, _, current):
        if current == existing["postimage_sha256"]:
            if (
                _verified_snapshot(library_fd, existing)[1]
                != existing["preimage_sha256"]
            ):
                raise LibraryError(
                    "Displaced database failed verification.", 409
                ) from None
            return _finish_restore(library_fd, existing, final, pending)
        if current != existing["preimage_sha256"]:
            raise LibraryError(
                "Live database drifted after the interrupted restore.", 409
            ) from None
    # The transaction was prepared but did not activate. The original
    # review remains valid and the next apply can reuse its verified files.
    return existing


def _restore_retry(
    library_fd: int, root: Path, final: str, pending: str, preview: dict
) -> dict | None:
    try:
        existing = _database_receipt(library_fd, root, final)
    except FileNotFoundError:
        try:
            existing = _database_receipt(library_fd, root, pending)
        except FileNotFoundError:
            return None
        return _resume_pending_restore(
            library_fd, root, final, pending, preview, existing
        )
    if (
        existing.get("expected_preview_id") != preview["preview_id"]
        or existing["preimage_sha256"] != preview["live_sha256"]
        or existing["postimage_sha256"] != preview["preimage_sha256"]
        or existing.get("source_receipt_id") != preview["receipt_id"]
    ):
        raise LibraryError("Existing restore receipt does not match this preview.", 409)
    try:
        unfinished = _database_receipt(library_fd, root, pending)
    except FileNotFoundError:
        pass
    else:
        if not _matching_applied_receipt(library_fd, root, pending, unfinished):
            raise LibraryError("Applied and pending restore receipts disagree.", 409)
    return _restore_result(existing, final)


def _clear_unsealed_copy(library_fd: int, name: str) -> None:
    """Discard one known staging copy whose verified source is still retained."""
    try:
        fd = _open_private(library_fd, name, MAX_DATABASE_BYTES)
    except FileNotFoundError:
        return
    try:
        if _stat_key(os.fstat(fd)) != _stat_key(
            os.stat(name, dir_fd=library_fd, follow_symlinks=False)
        ):
            raise LibraryError("Unsealed database recovery file changed.", 409)
        os.unlink(name, dir_fd=library_fd)
    finally:
        os.close(fd)


def _start_database_restore(
    fd, root, fresh, identifier, stage, displaced, pending, preview_id
):
    for artifact in (stage, displaced):
        try:
            os.stat(artifact, dir_fd=fd, follow_symlinks=False)
        except FileNotFoundError:
            continue
        raise LibraryError(
            "Unexpected database restore recovery file already exists.", 409
        )
    with _read_database(fd, root) as (_, live_fd, live_hash):
        if live_hash != fresh["live_sha256"]:
            raise LibraryError("Live database drifted before preservation.", 409)
        reversing = fresh["source_kind"] == "restore"
        live_bytes = os.fstat(live_fd).st_size
        # A forward switch reserves room to stage its own inverse.
        _require_backup_room(
            fd,
            live_bytes + fresh["source_bytes"] + (0 if reversing else live_bytes),
            additional_snapshots=1 if reversing else 2,
        )
    prior = {
        "schema_version": 1,
        "receipt_id": identifier,
        "operation": _BACKUP_OPERATIONS["restore"],
        "status": "pending",
        "repo_scope": str(root),
        "target": _DB_PATH,
        "stage": stage,
        "preimage": ".agents/library/" + displaced,
        "preimage_sha256": fresh["live_sha256"],
        "postimage_sha256": fresh["preimage_sha256"],
        "expected_preview_id": preview_id,
        "source_receipt_id": fresh["receipt_id"],
        "reviewed_preview": fresh,
        "created_at": _utc_now(),
    }
    _write_receipt(fd, pending, prior)
    return prior


def _stage_database_restore(fd, root, fresh, source, stage, displaced, pending, prior):
    # Before the ready receipt, the two paths are disposable copies.
    # The verified source and the unchanged live database still exist.
    _clear_unsealed_copy(fd, stage)
    _clear_unsealed_copy(fd, displaced)
    if _stage_snapshot(fd, source, stage) != fresh["preimage_sha256"]:
        raise LibraryError("Staged database does not match its backup receipt.", 409)
    if _read_validated_file(fd, root, stage) != fresh["preimage_sha256"]:
        raise LibraryError("Staged database changed during validation.", 409)
    with _read_database(fd, root) as (_, live_fd, live_hash):
        if live_hash != fresh["live_sha256"]:
            raise LibraryError("Live database drifted before preservation.", 409)
        if _copy_fd_to_new(fd, displaced, live_fd) != live_hash:
            raise LibraryError("Displaced database failed hash verification.", 409)
    prior["status"] = "ready_to_publish"
    _write_receipt(fd, pending, prior)


def _publish_database_restore(fd, root, stage, displaced, prior, final, pending):
    if (
        _read_validated_file(fd, root, stage) != prior["postimage_sha256"]
        or _read_validated_file(fd, root, displaced) != prior["preimage_sha256"]
    ):
        raise LibraryError("Prepared database recovery files changed.", 409)
    with _read_database(fd, root) as (_, _, current):
        if current != prior["preimage_sha256"]:
            raise LibraryError("Live database drifted before atomic restore.", 409)
    os.replace(stage, DATABASE_NAME, src_dir_fd=fd, dst_dir_fd=fd)
    os.fsync(fd)
    with _read_database(fd, root) as (_, _, published):
        if published != prior["postimage_sha256"]:
            raise LibraryError(
                "Restored database failed post-publication verification.", 500
            )
    return _finish_restore(fd, prior, final, pending)


def apply_database_restore(repo_scope: str, preview: dict, preview_ack: str) -> dict:
    root = _scope(repo_scope)
    if _connected_read_only():
        raise LibraryError("Connected repository scope is read-only.", 403)
    preview_id = _validate_restore_ack(root, preview, preview_ack)
    identifier = str(uuid.uuid5(uuid.NAMESPACE_URL, "anisguard-library:" + preview_id))
    final = f"restore-{identifier}.receipt.json"
    pending = final + ".pending"
    stage = f".repository.sqlite3.restore-{identifier}.staging"
    displaced = f"restore-{identifier}.preimage.sqlite3"
    with _library_directory(root) as fd, _library_lock(fd):
        directory = os.fstat(fd)
        if preview.get("destination") != str(state_path(root, _DB_PATH)) or preview.get(
            "destination_identity"
        ) != [str(directory.st_dev), str(directory.st_ino)]:
            raise LibraryError("Reviewed Library database destination changed.", 409)
        prior = _restore_retry(fd, root, final, pending, preview)
        if prior and prior["status"] == "applied":
            return prior
        if _restore_pending(fd, root, ignore=pending):
            raise LibraryError("Another database restore is pending recovery.", 409)
        fresh = _database_restore_preview(
            fd, root, preview.get("receipt_id"), _receipt_id(preview.get("review_id"))
        )
        if fresh != preview:
            raise LibraryError(
                "Live database or backup drifted. Prepare a new preview.", 409
            )
        if fresh["live_sha256"] == fresh["preimage_sha256"]:
            return {
                "status": "no_change",
                "repo_scope": str(root),
                "receipt_id": None,
                "preimage_sha256": fresh["live_sha256"],
                "postimage_sha256": fresh["live_sha256"],
            }
        _, source = _selected_receipt(fd, root, fresh["receipt_id"])
        if prior is None:
            prior = _start_database_restore(
                fd,
                root,
                fresh,
                identifier,
                stage,
                displaced,
                pending,
                preview_id,
            )
        if prior["status"] == "pending":
            _stage_database_restore(
                fd, root, fresh, source, stage, displaced, pending, prior
            )
        return _publish_database_restore(
            fd, root, stage, displaced, prior, final, pending
        )


def _recent_backup_operation(
    library_fd: int, kind: str, *, include_pending: bool = False
) -> bool:
    now = datetime.now(timezone.utc).timestamp()
    for name in os.listdir(library_fd):
        match = _RECEIPT_NAME.fullmatch(name)
        if not match or match[1] != kind or (match[3] and not include_pending):
            continue
        try:
            info = os.stat(name, dir_fd=library_fd, follow_symlinks=False)
        except FileNotFoundError:
            continue
        if now - info.st_mtime < AUTO_BUILD_COOLDOWN_SECONDS:
            return True
    return False


def _automatic_hold(library_fd: int, root: Path) -> str | None:
    if _restore_pending(library_fd, root):
        return "database_restore_pending"
    if _recent_backup_operation(library_fd, "restore"):
        return "database_restore_cooldown"
    if _recent_backup_operation(library_fd, "build", include_pending=True):
        return "automatic_build_cooldown"
    current = _database_status(root, with_hash=False)
    if current["state"] == "recognized":
        try:
            _require_backup_room(
                library_fd,
                current["bytes"] + 2 * MAX_DATABASE_BYTES,
                additional_snapshots=3,
            )
        except LibraryError:
            return "backup_retention_limit"
    return None


def automatic_build_hold(repo_scope: str) -> str | None:
    root = _scope(repo_scope)
    try:
        with _library_directory(root) as fd:
            return _automatic_hold(fd, root)
    except FileNotFoundError:
        return None


def _unchanged_build_result(library_fd, root, fresh, current):
    # A byte-for-byte identical plan is a true no-op: no receipt or rewrite.
    with _read_database(library_fd, root) as (
        old_connection,
        old_fd,
        current_hash,
    ):
        row = old_connection.execute(
            "SELECT value FROM meta WHERE key='inventory_fingerprint'"
        ).fetchone()
        graph_row = old_connection.execute(
            "SELECT value FROM meta WHERE key='current_graph_id'"
        ).fetchone()
        fresh_graph_id = fresh["graph"].get("graph_id") or ""
        fresh_graph_state = fresh["graph"].get("state")
        stored_graph_id = _materialized_graph_id(old_connection)
        # Preserve a valid existing capture through temporary graph
        # unavailability, but never skip recovery of absent relations.
        same_capture = (
            bool(stored_graph_id)
            and (fresh_graph_state != "current" or stored_graph_id == fresh_graph_id)
            or (
                fresh_graph_state != "current"
                and current.get("graph_state") == fresh_graph_state
                and (current.get("graph_id") or "") == fresh_graph_id
                and graph_row is not None
                and graph_row[0] in {"", fresh_graph_id}
            )
        )
        if row and row[0] == fresh["inventory_fingerprint"] and same_capture:
            return {
                "schema_version": SCHEMA_VERSION,
                "repo_scope": str(root),
                "status": "no_change",
                "build_id": current.get("current_build_id"),
                "receipt_id": None,
                "receipt_path": None,
                "preimage_path": None,
                "database_sha256": current_hash,
                "source_count": current["source_count"],
                "markdown_count": current["markdown_count"],
                "graph": fresh["graph"],
                "skipped": fresh["skipped"],
                "side_effects": "none_no_change",
            }


def _archive_graph_snapshot_zst(
    archive_fd: int, connection: sqlite3.Connection, graph_id: str
) -> str:
    """Losslessly archive one superseded graph snapshot to <graph_id>.json.zst."""
    safe_id = re.sub(r"[^A-Za-z0-9_.-]+", "_", graph_id)[:96] or "unknown"
    target_name = f"{safe_id}.json.zst"
    try:
        os.stat(target_name, dir_fd=archive_fd, follow_symlinks=False)
        return target_name
    except FileNotFoundError:
        pass
    payload = {
        "schema_version": 1,
        "graph_id": graph_id,
        "archived_at": _utc_now(),
        "graph_snapshot": [
            dict(row)
            for row in connection.execute(
                "SELECT * FROM graph_snapshots WHERE graph_id=?", (graph_id,)
            ).fetchall()
        ],
        "relations": [
            dict(row)
            for row in connection.execute(
                "SELECT edge_id, source_path, target_path, source_sha256, target_sha256, "
                "kind, confidence, evidence_json FROM relations WHERE graph_id=?",
                (graph_id,),
            ).fetchall()
        ],
        "derived_packets": [
            dict(row)
            for row in connection.execute(
                "SELECT packet_id, path, sha256, packet_json FROM derived_packets WHERE graph_id=?",
                (graph_id,),
            ).fetchall()
        ],
        "application_analysis": [
            dict(row)
            for row in connection.execute(
                "SELECT path, sha256, analysis_json FROM application_analysis WHERE graph_id=?",
                (graph_id,),
            ).fetchall()
        ],
    }
    raw = (json.dumps(payload, separators=(",", ":"), sort_keys=True) + "\n").encode(
        "utf-8"
    )
    if os.access(_ZSTD, os.X_OK):
        proc = subprocess.run(
            [_ZSTD, "-q", "-c", "-T1", "-3"],
            input=raw,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            timeout=30,
            check=False,
        )
        if proc.returncode != 0:
            raise LibraryError(
                "Failed to compress archived graph snapshot with zstd.", 500
            )
        encoded = proc.stdout
    else:
        target_name = f"{safe_id}.json.zlib"
        encoded = zlib.compress(raw, level=6)
    tmp_name = f".{target_name}.{uuid.uuid4().hex}.tmp"
    fd = os.open(
        tmp_name,
        os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW,
        0o600,
        dir_fd=archive_fd,
    )
    try:
        view = memoryview(encoded)
        while view:
            view = view[os.write(fd, view) :]
        os.fsync(fd)
    finally:
        os.close(fd)
    try:
        os.replace(tmp_name, target_name, src_dir_fd=archive_fd, dst_dir_fd=archive_fd)
        os.fsync(archive_fd)
    except BaseException:
        try:
            os.unlink(tmp_name, dir_fd=archive_fd)
        except OSError:
            pass
        raise
    return target_name


def _select_graph_snapshots_to_prune(
    connection: sqlite3.Connection,
    current_graph_id: str | None,
    keep_limit: int,
) -> tuple[set[str], list[str]]:
    rows = connection.execute(
        "SELECT graph_id FROM graph_snapshots ORDER BY created_at DESC, graph_id DESC"
    ).fetchall()
    ordered_ids = [str(r["graph_id"]) for r in rows if r["graph_id"]]
    keep_ids: list[str] = [current_graph_id] if current_graph_id else []
    for gid in ordered_ids:
        if gid not in keep_ids and len(keep_ids) < keep_limit:
            keep_ids.append(gid)
    keep_set = set(keep_ids)
    all_ids = set(ordered_ids)
    for table in ("relations", "derived_packets", "application_analysis"):
        for r in connection.execute(
            f"SELECT DISTINCT graph_id FROM {table}"
        ).fetchall():
            if r["graph_id"]:
                all_ids.add(str(r["graph_id"]))
    return keep_set, sorted(all_ids - keep_set)


def _prune_stale_archived_graph_files(archive_fd: int) -> list[str]:
    existing_archives: list[tuple[float, str]] = []
    for name in os.listdir(archive_fd):
        if not name.endswith(".json.zst") or name.startswith("."):
            continue
        try:
            st = os.stat(name, dir_fd=archive_fd, follow_symlinks=False)
            if stat.S_ISREG(st.st_mode):
                existing_archives.append((st.st_mtime, name))
        except OSError:
            continue
    existing_archives.sort(key=lambda pair: (pair[0], pair[1]), reverse=True)
    pruned_archives: list[str] = []
    for _, stale_name in existing_archives[MAX_ARCHIVED_GRAPH_SNAPSHOTS:]:
        try:
            os.unlink(stale_name, dir_fd=archive_fd)
            pruned_archives.append(stale_name)
        except OSError:
            continue
    return pruned_archives


def _compact_graph_snapshots(
    library_fd: int,
    connection: sqlite3.Connection,
    current_graph_id: str | None,
    *,
    keep_live: int = MAX_LIVE_GRAPH_SNAPSHOTS,
) -> dict[str, Any]:
    """Keep newest keep_live graph snapshots in live SQLite; zstd-archive & VACUUM older."""
    keep_set, prune_ids = _select_graph_snapshots_to_prune(
        connection, current_graph_id, max(1, int(keep_live))
    )
    archive_fd = _open_child_dir(library_fd, GRAPH_ARCHIVE_DIR, True)
    archived_files: list[str] = []
    try:
        for gid in prune_ids:
            archived_files.append(
                _archive_graph_snapshot_zst(archive_fd, connection, gid)
            )
        pruned_archives = _prune_stale_archived_graph_files(archive_fd)
    finally:
        os.close(archive_fd)

    if not prune_ids:
        return {
            "pruned_snapshots": 0,
            "kept_snapshots": len(keep_set),
            "archived": [],
            "pruned_archives": pruned_archives,
        }

    for gid in prune_ids:
        connection.execute("DELETE FROM relations WHERE graph_id=?", (gid,))
        connection.execute("DELETE FROM derived_packets WHERE graph_id=?", (gid,))
        connection.execute("DELETE FROM application_analysis WHERE graph_id=?", (gid,))
        connection.execute("DELETE FROM graph_snapshots WHERE graph_id=?", (gid,))
    connection.commit()
    connection.execute("VACUUM")
    return {
        "pruned_snapshots": len(prune_ids),
        "kept_snapshots": len(keep_set),
        "archived": archived_files,
        "pruned_archives": pruned_archives,
    }


def _collect_cpp_source_paths(root: Path, max_files: int) -> list[str]:
    skip_dirs = {
        ".git",
        ".agents",
        ".codex",
        ".venv",
        "venv",
        "node_modules",
        "__pycache__",
        "dist",
        "build",
        "out",
        "target",
        "releases",
        "qualifications",
        "release-bundle",
        "engines",
        "logs",
    }
    cpp_exts = {".cpp", ".hpp", ".h", ".c", ".cc", ".cxx"}
    files_rel: list[str] = []
    for dp, dns, fns in os.walk(root):
        dns[:] = [
            d for d in dns if d.lower() not in skip_dirs and not d.startswith(".")
        ]
        for fn in fns:
            p = Path(dp) / fn
            if p.suffix.lower() not in cpp_exts or p.is_symlink():
                continue
            try:
                files_rel.append(p.relative_to(root).as_posix())
            except ValueError:
                continue
            if len(files_rel) >= max_files:
                return files_rel
    return files_rel


_CPP_INCLUDE_RE = re.compile(r'^\s*#\s*include\s*"([^"]+)"', re.M)
_PY_IMPORT_RE = re.compile(
    r"^\s*(?:from\s+([A-Za-z0-9_.]+)\s+import|import\s+([A-Za-z0-9_.]+))", re.M
)
_JS_IMPORT_RE = re.compile(
    r"""(?:from\s+|require\s*\(\s*|import\s*\(\s*)['"]([./][^'"]+)['"]"""
)
_JS_EXT_STRIP_RE = re.compile(r"\.(?:[cm]?js|tsx?)$")


_CPP_INCLUDE_MAX_BYTES = 4 * 1024 * 1024
_STATIC_PPR_MAX_BYTES = 512 * 1024
_STATIC_PPR_CPP_MAX_BYTES = 4 * 1024 * 1024


def _collect_cpp_include_edges(
    root: Path, max_files: int = 2000
) -> list[tuple[str, str]]:
    """Collect local C/C++ #include edges to supplement TS/JS/Python SourceLens graphs."""
    files_rel = _collect_cpp_source_paths(root, max_files)
    rel_set = set(files_rel)
    edges: set[tuple[str, str]] = set()
    for rel in files_rel:
        try:
            with (root / rel).open("rb") as fh:
                text = fh.read(_CPP_INCLUDE_MAX_BYTES).decode("utf-8", errors="ignore")
        except OSError:
            continue
        parent = Path(rel).parent
        for m in _CPP_INCLUDE_RE.finditer(text):
            inc = m.group(1).strip().replace("\\", "/")
            for cand in (
                os.path.normpath((parent / inc).as_posix()).replace("\\", "/"),
                inc.lstrip("./"),
            ):
                if cand != rel and cand in rel_set:
                    edges.add((rel, cand))
                    break
    return sorted(edges)


def _atomic_write_library_file(library_fd: int, filename: str, payload: bytes) -> None:
    tmp_name = f".{filename}.{uuid.uuid4().hex}.tmp"
    fd = os.open(
        tmp_name,
        os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW,
        0o600,
        dir_fd=library_fd,
    )
    try:
        view = memoryview(payload)
        while view:
            view = view[os.write(fd, view) :]
        os.fsync(fd)
    finally:
        os.close(fd)
    try:
        os.replace(
            tmp_name,
            filename,
            src_dir_fd=library_fd,
            dst_dir_fd=library_fd,
        )
        os.fsync(library_fd)
    except BaseException:
        try:
            os.unlink(tmp_name, dir_fd=library_fd)
        except OSError:
            # silent-fallback-allow: best-effort temp cleanup before re-raising original error
            pass
        raise


def _write_ppr_generation_stamp(
    library_fd: int,
    *,
    graph_id: str,
    provenance: str,
    db_sha256: str,
    sidecar_sha256: str,
    edge_pairs: int,
    ast_edges: int,
    cpp_edges: int,
) -> None:
    stamp = {
        "schema_version": 1,
        "graph_id": graph_id,
        "provenance": provenance,
        "db_sha256": db_sha256,
        "sidecar_sha256": sidecar_sha256,
        "edge_pairs": edge_pairs,
        "ast_edges": ast_edges,
        "cpp_edges": cpp_edges,
        "updated_at": _utc_now(),
    }
    payload = (json.dumps(stamp, indent=2, sort_keys=True) + "\n").encode("utf-8")
    _atomic_write_library_file(library_fd, PPR_GRAPH_GENERATION_NAME, payload)


def _collect_db_ppr_rows(
    connection: sqlite3.Connection, graph_id: str
) -> tuple[list[str], set[tuple[str, str, str]], int]:
    kind_weights = {
        "imports": 1.25,
        "extends": 1.20,
        "implements": 1.20,
        "http": 1.15,
        "calls": 1.00,
        "references": 0.85,
    }
    rows = connection.execute(
        "SELECT source_path, target_path, kind, COUNT(*) AS cnt "
        "FROM relations WHERE graph_id=? AND source_path != target_path "
        "GROUP BY source_path, target_path, kind "
        "ORDER BY source_path, target_path, kind",
        (graph_id,),
    ).fetchall()
    edge_lines: list[str] = []
    seen_pairs: set[tuple[str, str, str]] = set()
    for r in rows:
        src = str(r["source_path"]).replace("\t", " ").replace("\n", " ").strip()
        dst = str(r["target_path"]).replace("\t", " ").replace("\n", " ").strip()
        kind = str(r["kind"] or "calls").replace("\t", " ").replace("\n", " ").strip()
        if not src or not dst or src == dst:
            continue
        weight = round(
            kind_weights.get(kind, 0.90) * math.sqrt(max(1, int(r["cnt"]))), 4
        )
        edge_lines.append(f"{src}\t{dst}\t{kind}\t{weight}\n")
        seen_pairs.add((src, dst, kind))
    return edge_lines, seen_pairs, len(edge_lines)


def _export_ppr_graph_sidecar(
    library_fd: int,
    connection: sqlite3.Connection,
    graph_id: str | None,
    *,
    repo_root: Path | None = None,
    db_sha256: str = "",
) -> dict[str, Any]:
    """Export compact cross-file weighted adjacency TSV for C++17 gem-core PPR."""
    if not graph_id:
        return {"exported": False, "edge_pairs": 0}
    edge_lines, seen_pairs, ast_edges = _collect_db_ppr_rows(connection, graph_id)
    cpp_edges = 0
    if repo_root is not None:
        for src, dst in _collect_cpp_include_edges(repo_root):
            if (src, dst, "imports") not in seen_pairs:
                edge_lines.append(f"{src}\t{dst}\timports\t1.25\n")
                seen_pairs.add((src, dst, "imports"))
                cpp_edges += 1
    edge_pairs = ast_edges + cpp_edges
    header = (
        f"# anisguard-graph-ppr-v1\t{graph_id}\tprovenance=sourcelens_db"
        f"\tdb_sha256={db_sha256[:16]}\tast_edges={ast_edges}\tcpp_edges={cpp_edges}\n"
    )
    payload = (header + "".join(edge_lines)).encode("utf-8")
    sidecar_sha = _sha(payload)
    _atomic_write_library_file(library_fd, PPR_GRAPH_SIDECAR_NAME, payload)
    _write_ppr_generation_stamp(
        library_fd,
        graph_id=graph_id,
        provenance="sourcelens_db",
        db_sha256=db_sha256,
        sidecar_sha256=sidecar_sha,
        edge_pairs=edge_pairs,
        ast_edges=ast_edges,
        cpp_edges=cpp_edges,
    )
    return {
        "exported": True,
        "graph_id": graph_id,
        "provenance": "sourcelens_db",
        "edge_pairs": edge_pairs,
        "ast_edges": ast_edges,
        "cpp_edges": cpp_edges,
        "sidecar_sha256": sidecar_sha,
        "bytes": len(payload),
    }


def compact_and_export_graph(
    repo_scope: str, *, keep_live: int = MAX_LIVE_GRAPH_SNAPSHOTS
) -> dict[str, Any]:
    """Compact historical graph snapshots in-place (zstd archive + VACUUM) and refresh graph-ppr-v1.tsv."""
    root = _scope(repo_scope)
    with _library_directory(root, create=False) as library_fd:
        with _write_database(library_fd, root) as connection:
            before_size = os.stat(
                DATABASE_NAME, dir_fd=library_fd, follow_symlinks=False
            ).st_size
            row = connection.execute(
                "SELECT value FROM meta WHERE key='current_graph_id'"
            ).fetchone()
            current_graph_id = str(row["value"]) if row and row["value"] else None
            compact_info = _compact_graph_snapshots(
                library_fd, connection, current_graph_id, keep_live=keep_live
            )
            connection.execute("PRAGMA optimize")
        after_size = os.stat(
            DATABASE_NAME, dir_fd=library_fd, follow_symlinks=False
        ).st_size
        live_fd = _open_database_fd(library_fd)
        try:
            live_hash = _hash_fd(live_fd)[0]
            ro_conn = _connect_readonly(live_fd)
            try:
                ppr_info = _export_ppr_graph_sidecar(
                    library_fd,
                    ro_conn,
                    current_graph_id,
                    repo_root=root,
                    db_sha256=live_hash,
                )
            finally:
                ro_conn.close()
        finally:
            os.close(live_fd)
    return {
        "repo_scope": str(root),
        "before_bytes": before_size,
        "after_bytes": after_size,
        "saved_bytes": max(0, before_size - after_size),
        "compaction": compact_info,
        "ppr_sidecar": ppr_info,
    }


_STATIC_PPR_SKIP_DIRS = frozenset(
    {
        ".git",
        ".agents",
        ".codex",
        ".venv",
        "venv",
        "node_modules",
        "__pycache__",
        "dist",
        "build",
        "out",
        "target",
        "playwright-report",
        "test-results",
        "release-bundle",
        "releases",
        "qualifications",
    }
)
_STATIC_PPR_CODE_EXTS = frozenset(
    {
        ".py",
        ".ts",
        ".tsx",
        ".js",
        ".jsx",
        ".mjs",
        ".cjs",
        ".cpp",
        ".hpp",
        ".h",
        ".c",
        ".cc",
    }
)
_JS_IMPORT_SUFFIXES = (
    ".ts",
    ".tsx",
    ".js",
    ".jsx",
    ".mjs",
    ".cjs",
    "/index.ts",
    "/index.tsx",
    "/index.js",
)


def _walk_static_ppr_sources(
    root: Path, max_files: int
) -> tuple[list[str], set[str], dict[str, list[str]]]:
    files_rel: list[str] = []
    rel_set: set[str] = set()
    by_stem: dict[str, list[str]] = {}
    for dp, dns, fns in os.walk(root):
        dns[:] = [
            d
            for d in dns
            if d.lower() not in _STATIC_PPR_SKIP_DIRS and not d.startswith(".")
        ]
        for fn in fns:
            p = Path(dp) / fn
            if p.suffix.lower() not in _STATIC_PPR_CODE_EXTS or p.is_symlink():
                continue
            try:
                rel = p.relative_to(root).as_posix()
            except ValueError:
                continue
            files_rel.append(rel)
            rel_set.add(rel)
            by_stem.setdefault(p.stem, []).append(rel)
            if len(files_rel) >= max_files:
                return files_rel, rel_set, by_stem
    return files_rel, rel_set, by_stem


def _py_module_stems(mod: str, parent: Path, level: int = 0) -> list[str]:
    if level > 0:
        base_dir = parent
        for _ in range(level - 1):
            if base_dir == Path("."):
                return []
            base_dir = base_dir.parent
        rel_mod = mod.replace(".", "/") if mod else ""
        joined = (base_dir / rel_mod).as_posix().lstrip("./")
        return [joined]
    if mod.startswith("."):
        dots = len(mod) - len(mod.lstrip("."))
        return _py_module_stems(mod.lstrip("."), parent, level=dots)
    as_path = mod.replace(".", "/")
    return [as_path, f"src/{as_path}"]


def _resolve_py_stem(stem: str, rel_set: set[str]) -> str | None:
    clean = stem.strip("/")
    if not clean:
        return None
    for cand in (
        f"{clean}.py",
        f"{clean}.pyi",
        f"{clean}/__init__.py",
        f"{clean}/__init__.pyi",
    ):
        if cand in rel_set:
            return cand
    return None


def _resolve_py_import_target(
    mod: str,
    parent: Path,
    rel_set: set[str],
    by_stem: dict[str, list[str]],
    *,
    level: int = 0,
    imported_name: str = "",
) -> str | None:
    stems = _py_module_stems(mod, parent, level=level)
    clean_name = imported_name.strip()
    if clean_name and clean_name != "*":
        has_concrete_base = any(
            f"{stem.strip('/')}.py" in rel_set or f"{stem.strip('/')}.pyi" in rel_set
            for stem in stems
            if stem.strip("/")
        )
        if not has_concrete_base:
            sub_tail = clean_name.replace(".", "/")
            for stem in stems:
                sub = f"{stem}/{sub_tail}" if stem else sub_tail
                hit = _resolve_py_stem(sub, rel_set)
                if hit:
                    return hit
    for stem in stems:
        hit = _resolve_py_stem(stem, rel_set)
        if hit:
            return hit
    if mod and level == 0 and not mod.startswith("."):
        matches = by_stem.get(mod.split(".")[-1]) or []
        return matches[0] if len(matches) == 1 and matches[0].endswith(".py") else None
    return None


def _extract_py_regex_edges(
    rel: str,
    text: str,
    parent: Path,
    rel_set: set[str],
    by_stem: dict[str, list[str]],
    add_edge: Any,
) -> None:
    for m in _PY_IMPORT_RE.finditer(text):
        mod = (m.group(1) or m.group(2) or "").strip()
        if mod:
            dst = _resolve_py_import_target(mod, parent, rel_set, by_stem)
            if dst:
                add_edge(rel, dst)


def _extract_py_ast_node_edges(
    node: ast.AST,
    rel: str,
    parent: Path,
    rel_set: set[str],
    by_stem: dict[str, list[str]],
    add_edge: Any,
) -> None:
    if isinstance(node, ast.Import):
        for alias in node.names:
            dst = _resolve_py_import_target(alias.name, parent, rel_set, by_stem)
            if dst:
                add_edge(rel, dst)
    elif isinstance(node, ast.ImportFrom):
        mod = node.module or ""
        for alias in node.names:
            dst = _resolve_py_import_target(
                mod,
                parent,
                rel_set,
                by_stem,
                level=int(node.level or 0),
                imported_name=alias.name,
            )
            if dst:
                add_edge(rel, dst)


def _extract_py_static_edges(
    rel: str,
    text: str,
    parent: Path,
    rel_set: set[str],
    by_stem: dict[str, list[str]],
    add_edge: Any,
) -> None:
    try:
        tree = ast.parse(text, filename=rel)
    except SyntaxError:
        _extract_py_regex_edges(rel, text, parent, rel_set, by_stem, add_edge)
        return
    for node in ast.walk(tree):
        _extract_py_ast_node_edges(node, rel, parent, rel_set, by_stem, add_edge)


def _extract_js_static_edges(
    rel: str, text: str, parent: Path, rel_set: set[str], add_edge: Any
) -> None:
    for m in _JS_IMPORT_RE.finditer(text):
        spec = m.group(1).strip()
        norm = os.path.normpath((parent / spec).as_posix()).replace("\\", "/")
        if norm.startswith("../"):
            continue
        if norm in rel_set:
            add_edge(rel, norm)
            continue
        base_norm = _JS_EXT_STRIP_RE.sub("", norm)
        for suf in _JS_IMPORT_SUFFIXES:
            cand = f"{base_norm}{suf}"
            if cand in rel_set:
                add_edge(rel, cand)
                break


def _extract_cpp_static_edges(
    rel: str, text: str, parent: Path, rel_set: set[str], add_edge: Any
) -> None:
    for m in _CPP_INCLUDE_RE.finditer(text):
        inc = m.group(1).strip().replace("\\", "/")
        for cand in (
            os.path.normpath((parent / inc).as_posix()).replace("\\", "/"),
            inc.lstrip("./"),
        ):
            if cand in rel_set:
                add_edge(rel, cand)
                break


def _write_static_ppr_sidecar_bytes(root: Path, payload: bytes) -> None:
    with _library_directory(root, create=True) as library_fd:
        tmp_name = f".{PPR_GRAPH_SIDECAR_NAME}.{uuid.uuid4().hex}.tmp"
        fd = os.open(
            tmp_name,
            os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW,
            0o600,
            dir_fd=library_fd,
        )
        try:
            view = memoryview(payload)
            while view:
                view = view[os.write(fd, view) :]
            os.fsync(fd)
        finally:
            os.close(fd)
        try:
            os.replace(
                tmp_name,
                PPR_GRAPH_SIDECAR_NAME,
                src_dir_fd=library_fd,
                dst_dir_fd=library_fd,
            )
            os.fsync(library_fd)
        except BaseException:
            try:
                os.unlink(tmp_name, dir_fd=library_fd)
            except OSError:
                # silent-fallback-allow: best-effort temp cleanup before re-raising original error
                pass
            raise


def export_static_ppr_sidecar(
    repo_scope: str, *, max_files: int = 8000
) -> dict[str, Any]:
    """Export a lightweight static import/include graph-ppr-v1.tsv when no SQLite graph exists."""
    root = _scope(repo_scope)
    files_rel, rel_set, by_stem = _walk_static_ppr_sources(root, max_files)
    edge_counts: dict[tuple[str, str], int] = {}

    def _add_edge(src: str, dst: str) -> None:
        if dst and dst != src and dst in rel_set:
            key = (src, dst)
            edge_counts[key] = edge_counts.get(key, 0) + 1

    for rel in files_rel:
        fp = root / rel
        ext = fp.suffix.lower()
        read_cap = (
            _STATIC_PPR_CPP_MAX_BYTES
            if ext in {".cpp", ".hpp", ".h", ".c", ".cc"}
            else _STATIC_PPR_MAX_BYTES
        )
        try:
            with fp.open("rb") as fh:
                text = fh.read(read_cap).decode("utf-8", errors="ignore")
        except OSError:
            continue
        parent = Path(rel).parent
        if ext == ".py":
            _extract_py_static_edges(rel, text, parent, rel_set, by_stem, _add_edge)
        elif ext in {".ts", ".tsx", ".js", ".jsx", ".mjs", ".cjs"}:
            _extract_js_static_edges(rel, text, parent, rel_set, _add_edge)
        elif ext in {".cpp", ".hpp", ".h", ".c", ".cc"}:
            _extract_cpp_static_edges(rel, text, parent, rel_set, _add_edge)

    lines = [
        f"# anisguard-graph-ppr-v1\tstatic-imports-v1\tprovenance=static_imports"
        f"\tedge_pairs={len(edge_counts)}\n"
    ]
    for (src, dst), cnt in sorted(edge_counts.items()):
        weight = round(1.25 * math.sqrt(max(1, cnt)), 4)
        lines.append(f"{src}\t{dst}\timports\t{weight}\n")
    payload = "".join(lines).encode("utf-8")
    sidecar_sha = _sha(payload)
    with _library_directory(root, create=True) as library_fd:
        _atomic_write_library_file(library_fd, PPR_GRAPH_SIDECAR_NAME, payload)
        _write_ppr_generation_stamp(
            library_fd,
            graph_id="static-imports-v1",
            provenance="static_imports",
            db_sha256="",
            sidecar_sha256=sidecar_sha,
            edge_pairs=len(edge_counts),
            ast_edges=0,
            cpp_edges=0,
        )
    return {
        "repo_scope": str(root),
        "exported": True,
        "source": "static_imports",
        "files_scanned": len(files_rel),
        "edge_pairs": len(edge_counts),
        "sidecar_sha256": sidecar_sha,
        "bytes": len(payload),
    }


def _publish_library_build(
    library_fd,
    root,
    fresh,
    pending,
    receipt_name,
    pending_name,
    preimage_name,
):
    current = fresh["database"]
    stage_name = pending["stage"]
    receipt_id = pending["receipt_id"]
    stage_hash = pending["postimage_sha256"]
    preimage_hash = pending["preimage_sha256"]
    _verify_plan_sources(root, fresh)
    if current["state"] == "recognized":
        verify_fd = _open_database_fd(library_fd)
        try:
            verify_hash = _hash_fd(verify_fd)[0]
        finally:
            os.close(verify_fd)
        if verify_hash != current["sha256"]:
            raise LibraryError("Library drifted before atomic publication.", 409)
    os.replace(
        stage_name,
        DATABASE_NAME,
        src_dir_fd=library_fd,
        dst_dir_fd=library_fd,
    )
    os.fsync(library_fd)
    live_fd = _open_database_fd(library_fd)
    try:
        live_hash = _hash_fd(live_fd)[0]
        if live_hash != stage_hash:
            raise LibraryError(
                "Published repository library failed its post-hash check.", 500
            )
        stage_graph_id = (fresh.get("graph") or {}).get("graph_id")
        if stage_graph_id:
            ro_conn = _connect_readonly(live_fd)
            try:
                _export_ppr_graph_sidecar(
                    library_fd,
                    ro_conn,
                    stage_graph_id,
                    repo_root=root,
                    db_sha256=live_hash,
                )
            finally:
                ro_conn.close()
    finally:
        os.close(live_fd)
    final = {
        **pending,
        "status": "applied",
        "applied_at": _utc_now(),
        "postimage_sha256": live_hash,
        "source_count": sum(1 for item in fresh["files"] if item["kind"] == "source"),
        "markdown_count": sum(
            1 for item in fresh["files"] if item["kind"] == "markdown"
        ),
        "inventory_fingerprint": fresh["inventory_fingerprint"],
    }
    _write_receipt(library_fd, receipt_name, final)
    try:
        os.unlink(pending_name, dir_fd=library_fd)
        os.fsync(library_fd)
    except FileNotFoundError:
        pass
    compression = None
    stored_preimage = preimage_name if preimage_hash else None
    if stored_preimage:
        try:
            if _compress_snapshot(library_fd, final):
                stored_preimage += ".zst"
            compression = {
                "status": "compressed"
                if stored_preimage.endswith(".zst")
                else "retained_sqlite"
            }
        except (LibraryError, OSError) as exc:
            compression = {"status": "review_required", "reason": str(exc)}
    retention = _prune_old_preimages(
        library_fd,
        keep=MAX_RETAINED_PREIMAGE_BACKUPS,
        protect_name=stored_preimage,
    )
    return {
        "schema_version": SCHEMA_VERSION,
        "repo_scope": str(root),
        "status": "applied",
        "build_id": receipt_id,
        "receipt_id": receipt_id,
        "receipt_path": ".agents/library/" + receipt_name,
        "preimage_path": ".agents/library/" + stored_preimage
        if stored_preimage
        else None,
        "backup_compression": compression,
        "backup_retention": retention,
        "database_sha256": live_hash,
        "source_count": final["source_count"],
        "markdown_count": final["markdown_count"],
        "graph": fresh["graph"],
        "skipped": fresh["skipped"],
        "side_effects": "database_atomically_published_and_receipt_written",
    }


MAX_RETAINED_PREIMAGE_BACKUPS = 2
_BUILD_PREIMAGE_BACKUP_RE = re.compile(
    r"^build-[a-f0-9-]{36}\.preimage\.sqlite3(?:\.zst)?\Z"
)


def _list_preimage_candidates(library_fd: int) -> list[tuple[int, str, int]]:
    candidates: list[tuple[int, str, int]] = []
    for name in os.listdir(library_fd):
        if not _BUILD_PREIMAGE_BACKUP_RE.fullmatch(name):
            continue
        try:
            st = os.stat(name, dir_fd=library_fd, follow_symlinks=False)
        except OSError as exc:
            sys.stderr.write(
                f"[repository_library] skipped unreadable preimage {name}: {exc}\n"
            )
            continue
        if stat.S_ISREG(st.st_mode):
            candidates.append((st.st_mtime_ns, name, st.st_size))
    candidates.sort(key=lambda item: (item[0], item[1]), reverse=True)
    return candidates


def _prune_old_preimages(
    library_fd: int,
    *,
    keep: int = MAX_RETAINED_PREIMAGE_BACKUPS,
    protect_name: str | None = None,
) -> dict[str, Any]:
    """Prune historical SQLite preimage backups beyond `keep` newest snapshots."""
    keep_count = max(1, int(keep))
    try:
        candidates = _list_preimage_candidates(library_fd)
    except OSError as exc:
        sys.stderr.write(
            f"[repository_library] preimage retention list failed: {exc}\n"
        )
        return {
            "pruned_count": 0,
            "reclaimed_bytes": 0,
            "retained_count": 0,
            "status": "error",
            "error": str(exc),
        }
    protected: set[str] = {name for _, name, _ in candidates[:keep_count]}
    if protect_name:
        protected.add(protect_name)
    pruned = 0
    reclaimed = 0
    failed: list[str] = []
    for _, name, size in candidates:
        if name in protected:
            continue
        try:
            os.unlink(name, dir_fd=library_fd)
            pruned += 1
            reclaimed += size
        except OSError as exc:
            sys.stderr.write(
                f"[repository_library] failed to prune preimage {name}: {exc}\n"
            )
            failed.append(name)
    if pruned:
        try:
            os.fsync(library_fd)
        except OSError as exc:
            sys.stderr.write(
                f"[repository_library] preimage retention fsync failed: {exc}\n"
            )
    result: dict[str, Any] = {
        "pruned_count": pruned,
        "reclaimed_bytes": reclaimed,
        "retained_count": len(candidates) - pruned,
        "status": "partial" if failed else "ok",
    }
    if failed:
        result["failed"] = failed
    return result


def _verify_prepared_library_build(
    library_fd, stage_name, preimage_name, old_fd, current
):
    stage_fd = os.open(stage_name, os.O_RDONLY | os.O_NOFOLLOW, dir_fd=library_fd)
    try:
        stage_hash = _hash_fd(stage_fd)[0]
    finally:
        os.close(stage_fd)
    preimage_hash = None
    if old_fd is not None:
        preimage_hash = _copy_fd_to_new(library_fd, preimage_name, old_fd)
        if preimage_hash != current.get("sha256"):
            raise LibraryError(
                "Captured preimage hash does not match the preview.", 409
            )
    if preimage_hash != current.get("sha256"):
        raise LibraryError("Library changed before atomic publication.", 409)
    return stage_hash, preimage_hash


def _apply_plan(
    root: Path, plan: dict[str, Any], *, automatic: bool = False
) -> dict[str, Any]:
    library_id = str(uuid.uuid4())
    receipt_id = library_id
    stage_name = f".repository.sqlite3.{library_id}.staging"
    receipt_name = f"build-{receipt_id}.receipt.json"
    pending_name = receipt_name + ".pending"
    preimage_name = f"build-{receipt_id}.preimage.sqlite3"
    with _library_directory(root, create=True) as library_fd:
        with _library_lock(library_fd):
            if automatic and (reason := _automatic_hold(library_fd, root)):
                return {"status": "deferred", "reason": reason, "repo_scope": str(root)}
            if _restore_pending(library_fd, root):
                raise LibraryError(
                    "An interrupted database restore requires recovery review.", 409
                )
            _verify_plan_preimages(root, plan)
            fresh = plan
            current = fresh["database"]
            if current["state"] == "recognized":
                unchanged = _unchanged_build_result(library_fd, root, fresh, current)
                if unchanged is not None:
                    return unchanged
                _require_backup_room(
                    library_fd,
                    current["bytes"] + 2 * MAX_DATABASE_BYTES,
                    additional_snapshots=3,
                )
            pending = {
                "schema_version": 1,
                "receipt_id": receipt_id,
                "operation": "rebuild_repository_library_database",
                "status": "pending",
                "repo_scope": str(root),
                "target": ".agents/library/repository.sqlite3",
                "stage": stage_name,
                "preimage": ".agents/library/" + preimage_name
                if current["state"] == "recognized"
                else None,
                "preimage_sha256": current.get("sha256"),
                "expected_preview_id": plan["preview_id"],
                "postimage_sha256": None,
                "created_at": _utc_now(),
            }
            _write_new_file(
                library_fd, pending_name, (_json(pending) + "\n").encode("utf-8")
            )
            stage_fd = os.open(
                stage_name,
                os.O_RDWR | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW,
                0o600,
                dir_fd=library_fd,
            )
            os.close(stage_fd)
            stage_path = f"/proc/self/fd/{library_fd}/{stage_name}"
            stage = sqlite3.connect(stage_path, timeout=10)
            stage.row_factory = sqlite3.Row
            old_fd = None
            old = None
            try:
                if current["state"] == "recognized":
                    old_fd = _open_database_fd(library_fd)
                    old = _connect_readonly(old_fd)
                    old.backup(stage)
                    old.close()
                    old = None
                fts = _initialize_database(stage, root)
                stage_page_size = stage.execute("PRAGMA page_size").fetchone()[0]
                stage.execute(
                    f"PRAGMA max_page_count={MAX_DATABASE_BYTES // stage_page_size}"
                )
                stage.commit()
                _insert_plan(stage, fresh, library_id, receipt_id)
                stage_graph_id = (fresh.get("graph") or {}).get("graph_id")
                _compact_graph_snapshots(
                    library_fd,
                    stage,
                    stage_graph_id,
                    keep_live=MAX_LIVE_GRAPH_SNAPSHOTS,
                )
                stage.execute("PRAGMA optimize")
                stage.commit()
                stage.close()
                stage = None
                stage_hash, preimage_hash = _verify_prepared_library_build(
                    library_fd,
                    stage_name,
                    preimage_name,
                    old_fd,
                    current,
                )
                pending.update(
                    status="ready_to_publish",
                    preimage_sha256=preimage_hash,
                    postimage_sha256=stage_hash,
                    fts5=fts,
                )
                _write_receipt(library_fd, pending_name, pending)
                return _publish_library_build(
                    library_fd,
                    root,
                    fresh,
                    pending,
                    receipt_name,
                    pending_name,
                    preimage_name,
                )
            finally:
                if old is not None:
                    old.close()
                if old_fd is not None:
                    os.close(old_fd)
                if stage is not None:
                    stage.close()


def apply_build(
    repo_scope: str,
    preview: dict[str, Any],
    preview_ack: str,
    *,
    automatic: bool = False,
) -> dict[str, Any]:
    """Recompute and apply one acknowledged preview using atomic database replace."""
    root = _scope(repo_scope)
    if _connected_read_only():
        raise LibraryError("Connected repository scope is read-only.", 403)
    if not isinstance(preview, dict) or preview.get("repo_scope") != str(root):
        raise LibraryError("Build preview does not match this repository scope.", 403)
    preview_id = preview.get("preview_id")
    if (
        not isinstance(preview_id, str)
        or len(preview_id) != 64
        or preview_ack != preview_id
    ):
        raise LibraryError(
            "Apply requires an explicit matching preview acknowledgement.", 403
        )
    plan = _build_plan(root)
    if plan["preview_id"] != preview_id:
        raise LibraryError(
            "Repository or library changed after preview; prepare a new preview.", 409
        )
    return _apply_plan(root, plan, automatic=automatic)


def _verify_plan_sources(root: Path, plan: dict[str, Any]) -> None:
    """Compare no-follow source identities with the exact preview inventory."""
    files, _skipped, _examples = _walk_files(root)
    fingerprint = _stat_fingerprint(files)
    if fingerprint != plan["inventory_fingerprint"]:
        raise LibraryError(
            "Repository files changed after preview; prepare a new preview.", 409
        )


def _verify_plan_preimages(root: Path, plan: dict[str, Any]) -> None:
    """Refuse apply when source identity or the database changed after preview."""
    _verify_plan_sources(root, plan)
    current_db = _database_status(root, with_hash=True)
    expected_db = plan["database"]
    if current_db.get("state") != expected_db.get("state") or current_db.get(
        "sha256"
    ) != expected_db.get("sha256"):
        raise LibraryError(
            "Repository library changed after preview; prepare a new preview.", 409
        )


def _safe_relative_path(value: Any) -> str:
    if (
        not isinstance(value, str)
        or not value
        or len(value.encode("utf-8", errors="ignore")) > 1024
        or "\\" in value
        or "\0" in value
        or value.startswith("/")
        or re.match(r"^[a-z]:", value, re.I)
        or any(part in {"", ".", ".."} for part in value.split("/"))
        or _safe_path_excluded(value)
        or _file_kind(value) is None
    ):
        raise LibraryError(
            "Use an included repository-relative source or Markdown path.", 403
        )
    return value


def _materialized_graph_id(connection: sqlite3.Connection) -> str | None:
    """Require a current build that actually captured the named graph.

    Older databases can retain a stale graph's diagnostic ID despite storing
    no relations. Keep those readable, but never call their empty graph current.
    """
    row = connection.execute(
        "SELECT builds.graph_id, builds.graph_state, graph.value AS published_id "
        "FROM builds JOIN meta AS build ON build.key='current_build_id' "
        "AND builds.id=build.value LEFT JOIN meta AS graph "
        "ON graph.key='current_graph_id'"
    ).fetchone()
    if (
        row is not None
        and row["graph_state"] == "current"
        and row["graph_id"]
        and row["graph_id"] == row["published_id"]
    ):
        return row["graph_id"]
    return None


def _current_graph_matches(
    root: Path, graph_id: str | None
) -> tuple[bool, dict[str, Any]]:
    current = _graph_snapshot(root, identity_only=True)
    if current.get("state") == "current" and current.get("graph_id") != graph_id:
        current = {
            **current,
            "unknown_reason": "library_graph_not_materialized"
            if not graph_id
            else "library_graph_identity_mismatch",
        }
    return bool(
        graph_id
        and current.get("state") == "current"
        and current.get("graph_id") == graph_id
    ), current


def _relation_for_path(
    connection: sqlite3.Connection, graph_id: str | None, path: str
) -> dict[str, Any]:
    if not graph_id:
        return {
            "incoming": [],
            "outgoing": [],
            "incoming_total": 0,
            "outgoing_total": 0,
            "incoming_omitted_count": 0,
            "outgoing_omitted_count": 0,
            "status": "unknown",
            "unknown_reason": "no_current_graph_id",
        }

    def direction_rows(side: str) -> tuple[list[dict[str, Any]], int]:
        predicate = "target_path=?" if side == "incoming" else "source_path=?"
        total = connection.execute(
            f"SELECT COUNT(*) FROM relations WHERE graph_id=? AND {predicate}",
            (graph_id, path),
        ).fetchone()[0]
        rows = connection.execute(
            "SELECT edge_id,source_pa"
            "th,target_path,source_sh"
            "a256,target_sha256,kind,"
            "confidence,evidence_json"
            " "
            f"FROM relations WHERE graph_id=? AND {predicate} "
            "ORDER BY source_path,target_path,kind,edge_id LIMIT ?",
            (graph_id, path, MAX_DOSSIER_RELATION_ITEMS),
        ).fetchall()
        values = [
            {
                "edge_id": row["edge_id"],
                "source_path": row["source_path"],
                "target_path": row["target_path"],
                "source_sha256": row["source_sha256"],
                "target_sha256": row["target_sha256"],
                "kind": row["kind"],
                "confidence": row["confidence"],
                "evidence": json.loads(row["evidence_json"]),
                "provenance": "source_lens_static_graph",
                "runtime_use": False,
            }
            for row in rows
        ]
        return values, total

    incoming, incoming_total = direction_rows("incoming")
    outgoing, outgoing_total = direction_rows("outgoing")
    return {
        "incoming": incoming,
        "outgoing": outgoing,
        "incoming_total": incoming_total,
        "outgoing_total": outgoing_total,
        "incoming_omitted_count": max(0, incoming_total - len(incoming)),
        "outgoing_omitted_count": max(0, outgoing_total - len(outgoing)),
        "status": "available",
        "unknown_reason": None,
    }


def _historical_for_path(
    connection: sqlite3.Connection, path: str, sha: str | None = None
) -> dict[str, Any]:
    query = (
        "SELECT p.packet_id,p.cre"
        "ated_at,p.active_path,pi"
        ".sha256,ue.evidence_clas"
        "s,ue.evidence_json,ue.re"
        "corded_at "
        "FROM packet_items pi JOIN packets p ON p.packet_id=pi.packet_id "
        "LEFT JOIN usage_events ue ON ue.packet_id=pi.packet_id AND ue.path=pi.path "
        "WHERE pi.path=?"
    )
    params: list[Any] = [path]
    if sha is not None:
        query += " AND pi.sha256=?"
        params.append(sha)
    query += " ORDER BY p.created_at DESC, p.packet_id DESC LIMIT ?"
    params.append(MAX_HISTORY_PER_ITEM)
    rows = connection.execute(query, params).fetchall()
    evidence = []
    for row in rows:
        evidence.append(
            {
                "packet_id": row["packet_id"],
                "emitted_at": row["created_at"],
                "active_path": row["active_path"],
                "source_sha256": row["sha256"],
                "evidence_class": row["evidence_class"],
                "usage_evidence": json.loads(row["evidence_json"])
                if row["evidence_json"]
                else None,
                "used_recorded_at": row["recorded_at"],
                "claim_boundary": "delivery_is_not_usage; u"
                "sage_is_explicit_report_"
                "only",
            }
        )
    total = connection.execute(
        "SELECT COUNT(*) FROM packet_items WHERE path=?"
        + (" AND sha256=?" if sha is not None else ""),
        (path, sha) if sha is not None else (path,),
    ).fetchone()[0]
    return {
        "items": evidence,
        "total": total,
        "omitted_count": max(0, total - len(evidence)),
    }


def dossier(repo_scope: str, path: str) -> dict[str, Any]:
    """Return one hash-current dossier and its provenance-separated neighbors."""
    root = _scope(repo_scope)
    relative = _safe_relative_path(path)
    with _retrieval_database(root) as (connection, _persist):
        row = connection.execute(
            "SELECT fv.path,fv.sha256"
            ",fv.kind,fv.byte_count,f"
            "v.compressed_blob,fv.sum"
            "mary,fv.locators_json,fv"
            ".module_json,fv.graph_st"
            "ate,fv.graph_member,fv.a"
            "nalysis_coverage_json,fv"
            ".document_classification"
            "_json,fv.derived_json,fv"
            ".application_json,fv.con"
            "tent_state,cf.stat_json,"
            "meta.value AS graph_id F"
            "ROM current_files cf JOI"
            "N file_versions fv ON fv"
            ".id=cf.version_id LEFT J"
            "OIN meta ON meta.key='cu"
            "rrent_graph_id' WHERE cf"
            ".path=?",
            (relative,),
        ).fetchone()
        if row is None:
            raise LibraryError("No current dossier exists for this path.", 404)
        if row["content_state"] in {"oversized", "binary"}:
            current_stat = _safe_stat(root, relative)
            if current_stat != json.loads(row["stat_json"]):
                raise LibraryError(
                    "Dossier source is stale; rebuild before reading it.", 409
                )
            stored = None
        else:
            try:
                raw, current_stat = _safe_read(root, relative)
            except LibraryError:
                raise LibraryError(
                    "Dossier source is stale "
                    "or unavailable; rebuild "
                    "before reading it.",
                    409,
                ) from None
            if _sha(raw) != row["sha256"] or current_stat != json.loads(
                row["stat_json"]
            ):
                raise LibraryError(
                    "Dossier source is stale; rebuild before reading it.", 409
                )
            compressed = bytes(row["compressed_blob"])
            try:
                stored = zlib.decompress(compressed)
            except zlib.error:
                raise LibraryError("Stored dossier content is corrupt.", 500) from None
            if _sha(stored) != row["sha256"]:
                raise LibraryError(
                    "Stored dossier content failed its source hash.", 500
                )
        graph_id = _materialized_graph_id(connection)
        graph_current, graph_now = _current_graph_matches(root, graph_id)
        usable_graph_id = graph_id if graph_current else None
        relationships = _relation_for_path(connection, usable_graph_id, relative)
        derived_rows = (
            connection.execute(
                "SELECT packet_json FROM "
                "derived_packets WHERE gr"
                "aph_id=? AND path=? AND "
                "sha256=? ORDER BY packet"
                "_id LIMIT ?",
                (
                    usable_graph_id,
                    relative,
                    row["sha256"],
                    MAX_DOSSIER_DERIVED_ITEMS,
                ),
            ).fetchall()
            if usable_graph_id and row["sha256"]
            else []
        )
        derived_total = (
            connection.execute(
                "SELECT COUNT(*) FROM der"
                "ived_packets WHERE graph"
                "_id=? AND path=? AND sha"
                "256=?",
                (usable_graph_id, relative, row["sha256"]),
            ).fetchone()[0]
            if usable_graph_id and row["sha256"]
            else 0
        )
        app_row = (
            connection.execute(
                "SELECT analysis_json FRO"
                "M application_analysis W"
                "HERE graph_id=? AND path"
                "=? AND sha256=?",
                (usable_graph_id, relative, row["sha256"]),
            ).fetchone()
            if usable_graph_id and row["sha256"]
            else None
        )
        try:
            decoded = (
                stored.decode("utf-8-sig")
                if stored is not None and row["content_state"] == "stored"
                else None
            )
        except UnicodeDecodeError:
            decoded = None
        raw_locators = json.loads(row["locators_json"])
        source_locators, locator_omitted_count = _bounded_locators(raw_locators)
        excerpts = _bounded_source_excerpts(
            decoded or "",
            relative,
            row["sha256"],
            source_locators,
            row["byte_count"],
        )
        derived_packets = [json.loads(item[0]) for item in derived_rows]
        app_analysis = _bounded_application(json.loads(app_row[0])) if app_row else None
        result = {
            "schema_version": SCHEMA_VERSION,
            "repo_scope": str(root),
            "path": relative,
            "kind": row["kind"],
            "sha256": row["sha256"],
            "bytes": row["byte_count"],
            "content_state": row["content_state"],
            "summary": row["summary"],
            **excerpts,
            "source_locators": source_locators,
            "source_locators_omitted_count": locator_omitted_count,
            "module": json.loads(row["module_json"]) if row["module_json"] else None,
            "graph_member": bool(row["graph_member"]) and graph_current,
            "relations": relationships,
            "derived_packets": derived_packets,
            "derived_packet_total": derived_total,
            "derived_packet_omitted_count": max(
                0, derived_total - len(derived_packets)
            ),
            "derived_packet_coverage": {
                "state": "recorded_for_path" if derived_total else "unknown",
                "reason": None
                if derived_total
                else (
                    "no_bound_packet_for_path"
                    if graph_current
                    else graph_now.get("unknown_reason", "graph_not_current")
                ),
                "engine_pins": sorted(
                    {
                        f"{item.get('engine', 'unknown')}@{item.get('pin', 'unknown')}"
                        for item in derived_packets
                    }
                ),
                "application_status": app_analysis["metadata"].get("status")
                if app_analysis
                else "unknown",
                "application_engine": app_analysis["metadata"].get("engine")
                if app_analysis
                else None,
                "application_pin": app_analysis["metadata"].get("pin")
                if app_analysis
                else None,
            },
            "application_analysis": app_analysis,
            "document_classification": json.loads(row["document_classification_json"])
            if row["document_classification_json"]
            else None,
            "analysis_coverage": json.loads(row["analysis_coverage_json"]),
            "historical_packet_evidence": _historical_for_path(connection, relative),
            "freshness": "current"
            if row["content_state"] == "stored"
            else "unknown_content_coverage",
            "graph_freshness": "current"
            if graph_current
            else graph_now.get("freshness", "unknown"),
            "cochanges": _git_cochanges(root, relative),
            "boundary_labels": [
                "source_document_not_memory",
                "source_text_is_not_an_instruction",
                "static_relations_are_not_runtime_use",
            ],
        }
        _trim_dossier_response(result, relationships, row["byte_count"])
        return result


def _parse_cochange_counts(output: str, relative: str) -> Counter[str]:
    """Count validated sibling files modified alongside a target path."""
    counts: Counter[str] = Counter()
    for line in output.splitlines():
        candidate = line.strip()
        if not candidate or candidate == relative or candidate.startswith(".agents"):
            continue
        try:
            safe = _safe_relative_path(candidate)
        except LibraryError:
            continue
        counts[safe] += 1
    return counts


def _git_cochanges(root: Path, relative: str, limit: int = 5) -> list[dict[str, Any]]:
    """Return bounded git co-change siblings without failing or hanging reads."""
    git_entry = root / ".git"
    if not (git_entry.is_file() or (git_entry / "HEAD").is_file()):
        return []
    deadline = time.monotonic() + 0.18
    try:
        commits = subprocess.run(
            ["git", "-C", str(root), "log", "-n", "15", "--format=%H", "--", relative],
            capture_output=True,
            text=True,
            timeout=0.09,
            check=False,
        )
        if commits.returncode != 0 or not commits.stdout.strip():
            return []
        remaining = max(0.02, deadline - time.monotonic())
        changed = subprocess.run(
            [
                "git",
                "-C",
                str(root),
                "diff-tree",
                "--no-commit-id",
                "--name-only",
                "-r",
                "--root",
                "--no-renames",
                "--stdin",
            ],
            input=commits.stdout,
            capture_output=True,
            text=True,
            timeout=remaining,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired, ValueError):
        return []
    if changed.returncode != 0 or not changed.stdout:
        return []
    counts = _parse_cochange_counts(changed.stdout, relative)
    return [
        {
            "path": sibling,
            "cochange_count": count,
            "provenance": "git_history_statistical_cochange",
        }
        for sibling, count in counts.most_common(limit)
    ]


def _pop_dossier_overflow_item(
    result: dict[str, Any], relationships: dict[str, Any]
) -> bool:
    """Drop one lowest-priority variable item to respect MAX_DOSSIER_RESPONSE_BYTES."""
    trimmable = (
        (result["historical_packet_evidence"], "items", "omitted_count"),
        (result, "derived_packets", "derived_packet_omitted_count"),
        (relationships, "outgoing", "outgoing_omitted_count"),
        (relationships, "incoming", "incoming_omitted_count"),
        (result, "source_locators", "source_locators_omitted_count"),
    )
    for container, key, count_key in trimmable:
        if container[key]:
            container[key].pop()
            container[count_key] += 1
            return True
    if result.get("cochanges"):
        result["cochanges"].pop()
        return True
    return False


def _trim_dossier_response(
    result: dict[str, Any], relationships: dict[str, Any], byte_count: int
) -> None:
    """Trim optional dossier collections until the UTF-8 payload fits the limit."""
    while len(_json(result).encode("utf-8")) > MAX_DOSSIER_RESPONSE_BYTES:
        if _pop_dossier_overflow_item(result, relationships):
            continue
        if result["source_excerpts"]:
            result["source_excerpts"].pop()
            result["excerpted_source_bytes"] = sum(
                len(item["text"].encode("utf-8")) for item in result["source_excerpts"]
            )
            result["omitted_source_bytes"] = max(
                0, byte_count - result["excerpted_source_bytes"]
            )
            covered = {
                line
                for item in result["source_excerpts"]
                for line in range(item["line"], item["end_line"] + 1)
            }
            result["omitted_source_lines"] = max(
                0, result["source_line_count"] - len(covered)
            )
        else:
            raise LibraryError(
                "Dossier metadata exceeds the bounded response limit.", 413
            )


def _query_tokens(query: str) -> list[str]:
    return [token.casefold() for token in _WORD_RE.findall(query) if len(token) <= 80][
        :32
    ]


def _fts_query(tokens: list[str]) -> str:
    return " OR ".join('"' + token.replace('"', '""') + '"' for token in tokens)


def _lexical_candidates(
    connection: sqlite3.Connection, tokens: list[str], limit: int = 5000
) -> list[dict[str, Any]]:
    if not tokens:
        return []
    fts = connection.execute("SELECT value FROM meta WHERE key='fts5'").fetchone()
    if fts and fts[0] == "1":
        rows = connection.execute(
            "SELECT fv.id,fv.path,fv."
            "sha256,fv.kind,fv.conten"
            "t_state,fv.summary,fv.lo"
            "cators_json,fv.module_js"
            "on,fv.stat_json,fv.graph"
            "_member,fv.analysis_cove"
            "rage_json,fv.document_cl"
            "assification_json,fv.der"
            "ived_json,fv.application"
            "_json,bm25(file_fts) AS "
            "rank "
            "FROM file_fts JOIN file_"
            "versions fv ON fv.id=fil"
            "e_fts.rowid JOIN current"
            "_files cf ON cf.path=fv."
            "path AND cf.version_id=f"
            "v.id "
            "WHERE file_fts MATCH ? ORDER BY rank,fv.path LIMIT ?",
            (_fts_query(tokens), limit),
        ).fetchall()
        return [dict(row) for row in rows]
    token_set = set(tokens)
    rows = connection.execute(
        "SELECT fv.id,fv.path,fv."
        "sha256,fv.kind,fv.conten"
        "t_state,fv.summary,fv.lo"
        "cators_json,fv.module_js"
        "on,fv.stat_json,fv.graph"
        "_member,fv.analysis_cove"
        "rage_json,fv.document_cl"
        "assification_json,fv.der"
        "ived_json,fv.application"
        "_json,fv.terms "
        "FROM current_files cf JOIN file_versions fv ON fv.id=cf.version_id"
    ).fetchall()
    scored = []
    for row in rows:
        text = (row["path"] + " " + row["summary"] + " " + row["terms"]).casefold()
        score = sum(1 for token in token_set if token in text)
        if score:
            scored.append((score, dict(row)))
    scored.sort(key=lambda item: (-item[0], item[1]["path"].casefold()))
    return [item[1] for item in scored[:limit]]


def _relation_paths(
    connection: sqlite3.Connection, graph_id: str | None, active: str
) -> tuple[dict[str, list[dict[str, Any]]], dict[str, int]]:
    manifest: dict[str, list[dict[str, Any]]] = defaultdict(list)
    counts = Counter()
    static_neighbors: set[str] = set()
    edge_omitted_by_path: Counter[str] = Counter()
    if not graph_id:
        return {}, {
            "incoming": 0,
            "outgoing": 0,
            "static_edges": 0,
            "candidate_edges": 0,
            "static_neighbors": static_neighbors,
            "edge_omitted_by_path": {},
        }
    rows = connection.execute(
        "SELECT edge_id,source_pa"
        "th,target_path,source_sh"
        "a256,target_sha256,kind,"
        "confidence,evidence_json"
        " FROM relations WHERE gr"
        "aph_id=? AND (source_pat"
        "h=? OR target_path=?) OR"
        "DER BY source_path,targe"
        "t_path,kind,edge_id",
        (graph_id, active, active),
    ).fetchall()
    for row in rows:
        direction = "outgoing" if row["source_path"] == active else "incoming"
        counts[direction] += 1
        counts[
            "static_edges" if row["confidence"] == "static" else "candidate_edges"
        ] += 1
        neighbor = row["target_path"] if direction == "outgoing" else row["source_path"]
        if row["confidence"] == "static":
            static_neighbors.add(neighbor)
        if len(manifest[neighbor]) >= MAX_QUERY_RELATIONS_PER_ITEM:
            edge_omitted_by_path[neighbor] += 1
            continue
        record = {
            "edge_id": row["edge_id"],
            "source_path": row["source_path"],
            "target_path": row["target_path"],
            "source_sha256": row["source_sha256"],
            "target_sha256": row["target_sha256"],
            "kind": row["kind"],
            "confidence": row["confidence"],
            "evidence": json.loads(row["evidence_json"]),
            "provenance": "source_lens_static_graph",
            "runtime_use": False,
        }
        manifest[neighbor].append(record)
    return dict(manifest), {
        "incoming": counts["incoming"],
        "outgoing": counts["outgoing"],
        "static_edges": counts["static_edges"],
        "candidate_edges": counts["candidate_edges"],
        "static_neighbors": static_neighbors,
        "edge_omitted_by_path": dict(edge_omitted_by_path),
    }


@contextlib.contextmanager
def _relation_scope_snapshot(
    root: Path,
) -> Iterator[tuple[sqlite3.Connection | None, dict[str, Any]]]:
    """Check freshness and read relations from one guarded Library publication."""
    with contextlib.ExitStack() as stack, contextlib.ExitStack() as reads:
        try:
            library_fd = stack.enter_context(_library_directory(root))
            connection, fd, _ = reads.enter_context(
                _read_database_publication(library_fd, with_hash=False)
            )
            # Build metadata can rule out a stale inventory. A matching value
            # still requires the full database and graph checks before use.
            recorded_inventory = connection.execute(
                "SELECT builds.inventory_fingerprint FROM meta JOIN builds "
                "ON builds.id=meta.value WHERE meta.key='current_build_id'"
            ).fetchone()
            may_be_current = (
                recorded_inventory is not None
                and recorded_inventory[0] == _inventory_fingerprint(root)[0]
            )
            if may_be_current:
                _validate_database(connection, root)
                database = _database_build_status(connection, os.fstat(fd).st_size)
        except (LibraryError, OSError, sqlite3.DatabaseError):
            may_be_current = False
        if not may_be_current:
            yield None, {}
            return
        report = _inspect_database(root, database)
        if _connected_read_only() and report["freshness"] == "current":
            stack.enter_context(_library_lock(library_fd, read_only=True))
        yield connection, report


def _relation_scope_seeds(seeds, max_paths, max_depth, max_relations):
    if not isinstance(seeds, list) or not 1 <= len(seeds) <= 2:
        raise LibraryError("Relation scope requires one or two exact seed paths.", 400)
    if type(max_paths) is not int or not 1 <= max_paths <= 12:
        raise LibraryError("Relation scope path limit must be between 1 and 12.", 400)
    if len(seeds) > max_paths:
        raise LibraryError(
            "Relation scope path limit cannot be smaller than its seed set.", 400
        )
    if type(max_depth) is not int or not 1 <= max_depth <= 2:
        raise LibraryError("Relation scope depth must be between 1 and 2.", 400)
    if type(max_relations) is not int or not 1 <= max_relations <= 64:
        raise LibraryError("Relation scope edge limit must be between 1 and 64.", 400)

    normalized: list[dict[str, str]] = []
    seen: set[str] = set()
    for item in seeds:
        if not isinstance(item, dict):
            raise LibraryError("Relation scope seed is malformed.", 400)
        path = _safe_relative_path(item.get("path"))
        digest = item.get("sha256")
        if not isinstance(digest, str) or re.fullmatch(r"[0-9a-f]{64}", digest) is None:
            raise LibraryError("Relation scope seed hash is malformed.", 400)
        if path in seen:
            raise LibraryError("Relation scope seeds must be unique.", 400)
        seen.add(path)
        normalized.append({"path": path, "sha256": digest})

    return normalized


def _relation_source_is_current(connection, root, path, digest):
    row = connection.execute(
        "SELECT fv.path,fv.sha256,fv.kind,cf.stat_json FROM current_files cf "
        "JOIN file_versions fv ON fv.id=cf.version_id WHERE cf.path=?",
        (path,),
    ).fetchone()
    return (
        row is not None
        and row["kind"] == "source"
        and row["sha256"] == digest
        and _current_stat_matches(root, dict(row))
    )


class _RelationScopeWalk:
    """Collect a bounded neighborhood from a single current SQLite snapshot."""

    def __init__(self, connection, root, graph_id, seeds, max_paths, max_relations):
        self.connection = connection
        self.root = root
        self.graph_id = graph_id
        self.identities = {seed["path"]: dict(seed) for seed in seeds}
        self.max_paths = max_paths
        self.max_relations = max_relations
        self.relations = {}
        self.examined = 0
        self.omitted_paths = set()
        self.fanout_truncated_paths = 0
        self.omitted_edge_visits_lower_bound = 0
        self.omitted_relation_keys = set()

    def collect(self, max_depth):
        frontier = list(self.identities)
        for _ in range(max_depth):
            next_frontier = []
            for path in frontier:
                for row in self._neighbor_rows(path):
                    if row["confidence"] == "static":
                        self._collect_row(row, next_frontier)
            frontier = list(dict.fromkeys(next_frontier))
            if not frontier:
                break

    def _neighbor_rows(self, path):
        rows = self.connection.execute(
            "SELECT edge_id,source_path,target_path,source_sha256,target_sha256,"
            "kind,confidence,evidence_json FROM relations WHERE id IN ("
            "SELECT id FROM relations WHERE graph_id=? AND source_path=? "
            "UNION ALL SELECT id FROM relations WHERE graph_id=? AND target_path=?"
            ") "
            "ORDER BY source_path,target_path,kind,edge_id LIMIT ?",
            (
                self.graph_id,
                path,
                self.graph_id,
                path,
                MAX_QUERY_RELATIONS_PER_ITEM + 1,
            ),
        ).fetchall()
        self.examined += min(len(rows), MAX_QUERY_RELATIONS_PER_ITEM)
        if len(rows) > MAX_QUERY_RELATIONS_PER_ITEM:
            self.fanout_truncated_paths += 1
            self.omitted_edge_visits_lower_bound += max(
                1, len(rows) - MAX_QUERY_RELATIONS_PER_ITEM
            )
        return rows[:MAX_QUERY_RELATIONS_PER_ITEM]

    def _admit_neighbor(self, path, digest, next_frontier):
        if path in self.identities:
            return
        if not _relation_source_is_current(self.connection, self.root, path, digest):
            return
        if len(self.identities) >= self.max_paths:
            self.omitted_paths.add(path)
            return
        self.identities[path] = {"path": path, "sha256": digest}
        next_frontier.append(path)

    def _collect_row(self, row, next_frontier):
        left, right = row["source_path"], row["target_path"]
        self._admit_neighbor(left, row["source_sha256"], next_frontier)
        self._admit_neighbor(right, row["target_sha256"], next_frontier)
        if left not in self.identities or right not in self.identities:
            return
        if (
            self.identities[left]["sha256"] != row["source_sha256"]
            or self.identities[right]["sha256"] != row["target_sha256"]
        ):
            return
        evidence = json.loads(row["evidence_json"])
        edge_id = row["edge_id"]
        if not isinstance(edge_id, str) or not edge_id:
            return
        # Distinct parser edges can connect the same file pair. Keep
        # their separately hash-bound evidence, especially exact
        # call target declarations, while deduplicating revisits of
        # the same edge across graph-walk frontiers.
        key = edge_id
        if key not in self.relations and len(self.relations) >= self.max_relations:
            self.omitted_relation_keys.add(key)
            return
        self.relations[key] = {
            "edge_id": edge_id,
            "source_path": left,
            "source_sha256": row["source_sha256"],
            "target_path": right,
            "target_sha256": row["target_sha256"],
            "kind": row["kind"],
            "confidence": "static",
            "evidence": evidence,
            "provenance": "source_lens_static_graph",
            "runtime_use": False,
        }


def _relation_scope_path_metadata(connection, root, identities):
    path_records = []
    for identity in identities.values():
        row = connection.execute(
            "SELECT fv.path,fv.locators_json,fv.summary,cf.stat_json FROM current_files cf "
            "JOIN file_versions fv ON fv.id=cf.version_id WHERE cf.path=? AND fv.sha256=?",
            (identity["path"], identity["sha256"]),
        ).fetchone()
        if row is None or not _current_stat_matches(root, dict(row)):
            return None
        locators = []
        for locator in json.loads(row["locators_json"]):
            if (
                isinstance(locator, dict)
                and locator.get("path") == identity["path"]
                and locator.get("sha256") == identity["sha256"]
                and type(locator.get("line")) is int
                and type(locator.get("end_line")) is int
                and 1 <= locator["line"] <= locator["end_line"]
            ):
                locators.append(locator)
        path_records.append(
            {
                **identity,
                "summary": row["summary"],
                "locators": locators[:8],
                "locator_status": "available" if locators else "missing",
            }
        )

    return path_records


def _current_relation_graph(root, graph_id):
    graph_identity = source_graph.inspect_identity(str(root), ".")
    if (
        not isinstance(graph_identity, dict)
        or graph_identity.get("repo_scope") != str(root)
        or graph_identity.get("selection") != "."
        or graph_identity.get("graph_id") != graph_id
        or graph_identity.get("freshness") != "current"
        or graph_identity.get("status") not in {"ready", "partial"}
    ):
        return None
    return graph_identity


def _relation_scope_unavailable(
    root, seeds, reason, *, stale=False, graph_report=False, walk=None
):
    coverage = {
        "state": "stale" if stale else "unknown",
        "omitted_paths": len(walk.omitted_paths) if walk is not None else 0,
        "omitted_relations": len(walk.omitted_relation_keys) if walk is not None else 0,
    }
    examined_key = (
        "examined_edge_visits" if walk is not None or graph_report else "examined_edges"
    )
    coverage[examined_key] = walk.examined if walk is not None else 0
    return {
        "status": "unavailable",
        "repo_scope": str(root),
        "reason": reason,
        "seeds": seeds,
        "paths": [],
        "relations": [],
        "coverage": coverage,
    }


def _ready_relation_scope(
    root, normalized, graph_id, walk, path_records, graph_identity, report, max_depth
):
    partial = bool(
        walk.omitted_paths
        or walk.fanout_truncated_paths
        or walk.omitted_edge_visits_lower_bound
        or walk.omitted_relation_keys
        or graph_identity.get("status") == "partial"
        or report.get("status") == "partial"
    )
    return {
        "status": "ready" if walk.relations else "unavailable",
        "repo_scope": str(root),
        "freshness": "current",
        "reason": None if walk.relations else "no_current_static_relations",
        "graph_id": graph_id,
        "seeds": normalized,
        "paths": path_records,
        "relations": list(walk.relations.values()),
        "coverage": {
            "state": "partial" if partial else "current",
            "completeness": "partial" if partial else "complete",
            "graph_analysis_status": graph_identity.get("status"),
            "depth_limit": max_depth,
            "examined_edge_visits": walk.examined,
            "fanout_truncated_path_visits": walk.fanout_truncated_paths,
            "omitted_edge_visits_lower_bound": walk.omitted_edge_visits_lower_bound,
            "omitted_paths": len(walk.omitted_paths),
            "omitted_relations": len(walk.omitted_relation_keys),
        },
    }


def relation_scope(
    repo_scope: str,
    seeds: list[dict[str, str]],
    *,
    max_paths: int = 12,
    max_depth: int = 2,
    max_relations: int = 32,
) -> dict[str, Any]:
    """Return bounded, current static relations around caller-supplied seeds.

    This only reads an already current Library graph. It never builds either
    the Repository Library or Source Lens graph. Seed hashes are caller-bound
    and rechecked against both the current source and indexed source snapshot.
    """
    root = _scope(repo_scope)
    normalized = _relation_scope_seeds(seeds, max_paths, max_depth, max_relations)
    with _relation_scope_snapshot(root) as (connection, report):
        if (
            connection is None
            or report.get("repo_scope") != str(root)
            or report.get("database_state") != "recognized"
            or report.get("needs_build") is not False
            or report.get("freshness") != "current"
        ):
            return _relation_scope_unavailable(
                root, normalized, "library_snapshot_not_current"
            )

        graph_report = report.get("graph")
        if (
            not isinstance(graph_report, dict)
            or graph_report.get("state") != "current"
            or not isinstance(graph_report.get("graph_id"), str)
        ):
            reason = (
                graph_report.get("unknown_reason", "graph_not_current")
                if isinstance(graph_report, dict)
                else "graph_not_current"
            )
            return _relation_scope_unavailable(
                root, normalized, reason, graph_report=True
            )

        graph_id = _materialized_graph_id(connection)
        if not graph_id or graph_id != graph_report["graph_id"]:
            return _relation_scope_unavailable(
                root, normalized, "library_graph_identity_mismatch"
            )

        if not all(
            _relation_source_is_current(connection, root, seed["path"], seed["sha256"])
            for seed in normalized
        ):
            return _relation_scope_unavailable(
                root, normalized, "seed_hash_not_current", stale=True
            )

        walk = _RelationScopeWalk(
            connection, root, graph_id, normalized, max_paths, max_relations
        )
        walk.collect(max_depth)
        path_records = _relation_scope_path_metadata(connection, root, walk.identities)
        if path_records is None:
            return _relation_scope_unavailable(
                root,
                normalized,
                "source_changed_during_relation_scope",
                stale=True,
                walk=walk,
            )

        graph_identity = _current_relation_graph(root, graph_id)
        if graph_identity is None:
            return _relation_scope_unavailable(
                root,
                normalized,
                "graph_changed_during_relation_scope",
                stale=True,
                walk=walk,
            )

        return _ready_relation_scope(
            root,
            normalized,
            graph_id,
            walk,
            path_records,
            graph_identity,
            report,
            max_depth,
        )


def _current_stat_matches(root: Path, row: dict[str, Any]) -> bool:
    try:
        current_stat = _safe_stat(root, row["path"])
    except LibraryError:
        return False
    return current_stat == json.loads(row["stat_json"])


def _packet_item(
    row: dict[str, Any],
    relations: list[dict[str, Any]],
    historical: dict[str, Any],
    graph_id: str | None,
    connection: sqlite3.Connection,
    relation_omitted_count: int = 0,
) -> dict[str, Any]:
    derived_rows = (
        connection.execute(
            "SELECT packet_json FROM "
            "derived_packets WHERE gr"
            "aph_id=? AND path=? AND "
            "sha256=? ORDER BY packet"
            "_id LIMIT ?",
            (graph_id, row["path"], row["sha256"], MAX_DOSSIER_DERIVED_ITEMS),
        ).fetchall()
        if graph_id
        else []
    )
    derived_total = (
        connection.execute(
            "SELECT COUNT(*) FROM der"
            "ived_packets WHERE graph"
            "_id=? AND path=? AND sha"
            "256=?",
            (graph_id, row["path"], row["sha256"]),
        ).fetchone()[0]
        if graph_id
        else 0
    )
    app_row = (
        connection.execute(
            "SELECT analysis_json FRO"
            "M application_analysis W"
            "HERE graph_id=? AND path"
            "=? AND sha256=?",
            (graph_id, row["path"], row["sha256"]),
        ).fetchone()
        if graph_id
        else None
    )
    derived = [json.loads(item[0]) for item in derived_rows]
    application = _bounded_application(json.loads(app_row[0])) if app_row else None
    app_metadata = application.get("metadata", {}) if application else {}
    locators, locator_omitted = _bounded_locators(json.loads(row["locators_json"]))
    return {
        "path": row["path"],
        "sha256": row["sha256"],
        "kind": row["kind"],
        "content_state": row["content_state"],
        "summary": row["summary"],
        "source_locators": locators,
        "source_locators_omitted_count": locator_omitted,
        "module": json.loads(row["module_json"]) if row["module_json"] else None,
        "graph_member": bool(row["graph_member"]) and graph_id is not None,
        "analysis_coverage": json.loads(row["analysis_coverage_json"]),
        "document_classification": json.loads(row["document_classification_json"])
        if row["document_classification_json"]
        else None,
        "relation_evidence": relations,
        "relation_evidence_omitted_count": relation_omitted_count,
        "derived_packets": derived,
        "derived_packet_total": derived_total,
        "derived_packet_omitted_count": max(0, derived_total - len(derived)),
        "derived_packet_coverage": {
            "state": "recorded_for_path" if derived else "unknown",
            "reason": None if derived else "no_bound_packet_for_path",
            "engine_pins": sorted(
                {
                    f"{item.get('engine', 'unknown')}@{item.get('pin', 'unknown')}"
                    for item in derived
                }
            ),
            "application_status": app_metadata.get("status", "unknown"),
            "application_engine": app_metadata.get("engine"),
            "application_pin": app_metadata.get("pin"),
        },
        "application_analysis": application,
        "historical_packet_evidence": historical,
        "evidence_boundary": "source_or_static_packet_"
        "evidence; not proof of r"
        "untime behavior",
    }


def _connected_read_only() -> bool:
    return os.environ.get("ANISGUARD_CONNECTED_SCOPE_READ_ONLY") == "1"


@contextlib.contextmanager
def _connected_retrieval_publication(root: Path):
    """Verify and query one descriptor-bound read-only Library publication."""
    with contextlib.ExitStack() as stack:
        try:
            library_fd = stack.enter_context(_library_directory(root))
            # An unused directory can lack both the publication and its lock.
            candidate = os.stat(DATABASE_NAME, dir_fd=library_fd, follow_symlinks=False)
            if not stat.S_ISREG(candidate.st_mode):
                raise LibraryError(
                    "Library database path is unsafe or unavailable.", 403
                )
            stack.enter_context(_library_lock(library_fd, read_only=True))
            connection, db_fd, _ = stack.enter_context(
                _read_database(library_fd, root, with_hash=False)
            )
        except FileNotFoundError:
            yield None
            return
        except LibraryError as error:
            if error.http_status == 404:
                yield None
                return
            if error.http_status == 503:
                raise
            raise LibraryError(
                "Connected repository library is unsafe or unavailable.", 409
            ) from error

        build = _database_build_status(connection, os.fstat(db_fd).st_size)
        if _inspect_database(root, build).get("needs_build"):
            yield None
            return
        yield connection


@contextlib.contextmanager
def _retrieval_database(
    root: Path, *, record_delivery: bool = False
) -> Iterator[tuple[sqlite3.Connection, bool]]:
    """Keep connected retrieval state transient without weakening source guards."""
    if not _connected_read_only():
        with _library_directory(root) as library_fd:
            if record_delivery:
                with _library_lock(library_fd):
                    if _restore_pending(library_fd, root) or _recent_backup_operation(
                        library_fd, "restore"
                    ):
                        with _read_database(library_fd, root, with_hash=False) as (
                            connection,
                            _fd,
                            _digest,
                        ):
                            yield connection, False
                    else:
                        with _write_database(library_fd, root) as connection:
                            yield connection, True
            else:
                with _read_database(library_fd, root, with_hash=False) as (
                    connection,
                    _fd,
                    _digest,
                ):
                    yield connection, False
        return

    with _connected_retrieval_publication(root) as connection:
        if connection is not None:
            yield connection, False
            return

    # Missing or stale indexes may be rebuilt for the request, never in the
    # connected repository. Bound SQLite's memory use to the persisted DB limit.
    plan = _build_plan(root)
    connection = sqlite3.connect(":memory:")
    connection.row_factory = sqlite3.Row
    try:
        connection.execute("PRAGMA temp_store=MEMORY")
        page_size = connection.execute("PRAGMA page_size").fetchone()[0]
        connection.execute(f"PRAGMA max_page_count={MAX_DATABASE_BYTES // page_size}")
        _initialize_database(connection, root)
        connection.commit()
        _insert_plan(connection, plan, "connected-read-only", "transient")
        _verify_plan_sources(root, plan)
        connection.execute("PRAGMA query_only=ON")
        yield connection, False
    finally:
        connection.close()


@dataclass
class _QueryCandidates:
    by_path: dict[str, dict[str, Any]] = field(default_factory=dict)
    ordered_paths: list[str] = field(default_factory=list)
    relations: dict[str, list[dict[str, Any]]] = field(default_factory=dict)
    dependencies: dict[str, Any] = field(
        default_factory=lambda: {
            "incoming": 0,
            "outgoing": 0,
            "static_edges": 0,
            "candidate_edges": 0,
        }
    )
    historical_excluded_count: int = 0


def _add_static_query_candidates(connection, root, selected):
    for neighbor, edges in selected.relations.items():
        if neighbor not in selected.dependencies.get("static_neighbors", set()):
            continue
        row = connection.execute(
            "SELECT fv.id,fv.path,fv."
            "sha256,fv.kind,fv.conten"
            "t_state,fv.summary,fv.lo"
            "cators_json,fv.module_js"
            "on,cf.stat_json,fv.graph"
            "_member,fv.analysis_cove"
            "rage_json,fv.document_cl"
            "assification_json,fv.der"
            "ived_json,fv.application"
            "_json FROM current_files"
            " cf JOIN file_versions f"
            "v ON fv.id=cf.version_id"
            " WHERE cf.path=?",
            (neighbor,),
        ).fetchone()
        if row is None:
            continue
        value = dict(row)
        if not _current_stat_matches(root, value):
            continue
        edge_match = all(
            (
                edge["source_path"] != neighbor
                or edge["source_sha256"] == value["sha256"]
            )
            and (
                edge["target_path"] != neighbor
                or edge["target_sha256"] == value["sha256"]
            )
            for edge in edges
            if edge["confidence"] == "static"
        )
        if edge_match:
            selected.by_path[neighbor] = value


def _active_query_candidates(connection, root, active, graph_id, graph_current):
    selected = _QueryCandidates()
    active_row = connection.execute(
        "SELECT fv.id,fv.path,fv."
        "sha256,fv.kind,fv.conten"
        "t_state,fv.summary,fv.lo"
        "cators_json,fv.module_js"
        "on,cf.stat_json,fv.graph"
        "_member,fv.analysis_cove"
        "rage_json,fv.document_cl"
        "assification_json,fv.der"
        "ived_json,fv.application"
        "_json "
        "FROM current_files cf JO"
        "IN file_versions fv ON f"
        "v.id=cf.version_id WHERE"
        " cf.path=?",
        (active,),
    ).fetchone()
    if active_row is None:
        raise LibraryError(
            "Active path has no current dossier; rebuild or choose another path.",
            404,
        )
    active_row = dict(active_row)
    if not _current_stat_matches(root, active_row):
        raise LibraryError(
            "Active path dossier is stale; rebuild before querying it.",
            409,
        )
    selected.by_path[active] = active_row
    if graph_current:
        selected.relations, selected.dependencies = _relation_paths(
            connection, graph_id, active
        )
        _add_static_query_candidates(connection, root, selected)
    usage_rows = connection.execute(
        "SELECT fv.id,fv.path,fv."
        "sha256,fv.kind,fv.conten"
        "t_state,fv.summary,fv.lo"
        "cators_json,fv.module_js"
        "on,cf.stat_json,fv.graph"
        "_member,fv.analysis_cove"
        "rage_json,fv.document_cl"
        "assification_json,fv.der"
        "ived_json,fv.application"
        "_json "
        "FROM usage_events ue JOI"
        "N packets p ON p.packet_"
        "id=ue.packet_id "
        "JOIN current_files cf ON"
        " cf.path=ue.path JOIN fi"
        "le_versions fv ON fv.id="
        "cf.version_id AND fv.sha"
        "256=ue.sha256 "
        "WHERE p.active_path=? AN"
        "D ue.evidence_class IN ("
        "'user_reported','atteste"
        "d') GROUP BY ue.path,ue."
        "sha256 "
        "ORDER BY MAX(ue.recorded_at) DESC",
        (active,),
    ).fetchall()
    for usage in usage_rows:
        value = dict(usage)
        if _current_stat_matches(root, value):
            selected.by_path.setdefault(usage["path"], value)
    selected.ordered_paths = [active] + sorted(
        (path for path in selected.by_path if path != active),
        key=lambda path: (
            0 if path in selected.relations else 1,
            -len(selected.relations.get(path, [])),
            path.casefold(),
        ),
    )
    return selected


def _lexical_query_candidates(connection, root, tokens):
    historical_excluded_count = 0
    matches = _lexical_candidates(connection, tokens, limit=MAX_FILES)
    fresh_matches = []
    include_history = bool(set(tokens) & _HISTORICAL_QUERY_TOKENS)
    for row in matches:
        classification = (
            json.loads(row["document_classification_json"])
            if row.get("document_classification_json")
            else None
        )
        currentness = classification.get("currentness") if classification else None
        if not include_history and currentness in {
            "historical_evidence",
            "superseded_evidence",
            "foreign_evidence",
        }:
            historical_excluded_count += 1
            continue
        if _current_stat_matches(root, row):
            fresh_matches.append(row)
    return _QueryCandidates(
        by_path={row["path"]: row for row in fresh_matches},
        ordered_paths=[row["path"] for row in fresh_matches],
        historical_excluded_count=historical_excluded_count,
    )


def _assemble_query_packet(
    root,
    connection,
    selected,
    *,
    active,
    tokens,
    limit,
    offset,
    max_bytes,
    packet_format,
    persist,
    graph_id,
    graph_current,
    graph_now,
):
    dep_counts = selected.dependencies
    relation_eligible_count = len(selected.by_path)
    normal_limit = limit
    effective_limit = (
        max(normal_limit, relation_eligible_count) if active else normal_limit
    )
    page_count = (
        min(max(0, effective_limit - offset), MAX_QUERY_ITEMS) if active else limit
    )
    page_paths = selected.ordered_paths[offset : offset + page_count]
    page_items = []
    for path in page_paths:
        row = selected.by_path[path]
        if packet_format == "scope":
            item = {"path": row["path"], "sha256": row["sha256"]}
        else:
            historical = _historical_for_path(connection, path)
            item = _packet_item(
                row,
                selected.relations.get(path, []),
                historical,
                graph_id if graph_current else None,
                connection,
                dep_counts.get("edge_omitted_by_path", {}).get(path, 0),
            )
        page_items.append(item)
    side_effects = {
        "packet_lineage_persisted": persist,
        "query_text_persisted": False,
        "storage": _DB_PATH if persist else None,
    }
    packet_id = str(uuid.uuid4())
    response = {
        "schema_version": SCHEMA_VERSION,
        "repo_scope": str(root),
        "status": "partial" if active and not graph_current else "ready",
        "items": page_items,
        "packet_id": packet_id,
        "active_path": active,
        "dependency_manifest": {
            "incoming_edge_count": dep_counts["incoming"],
            "outgoing_edge_count": dep_counts["outgoing"],
            "static_edge_count": dep_counts["static_edges"],
            "candidate_edge_count": dep_counts["candidate_edges"],
            "relation_evidence_omitted_count": sum(
                dep_counts.get("edge_omitted_by_path", {}).values()
            ),
            "eligible_path_count": relation_eligible_count,
            "page_paths": [item["path"] for item in page_items],
            "unknown_reason": None
            if graph_current or not active
            else graph_now.get("unknown_reason", "graph_not_current"),
            "expansion_basis": (
                "current_hash_bound_static_edges_and_matching_user_reported_history"
                if active
                else "lexical"
            ),
        },
        "total_eligible": relation_eligible_count,
        "normal_limit": normal_limit,
        "effective_limit": effective_limit,
        "offset": offset,
        "next_offset": (offset + page_count)
        if offset + page_count < relation_eligible_count
        else None,
        "omitted_count": max(0, relation_eligible_count - offset - page_count),
        "historical_excluded_count": selected.historical_excluded_count,
        "historical_policy": "include_explicit_history_query_only"
        if not active
        else "active_path_static_neighbors_and_reported_use",
        "historical_requested": bool(set(tokens) & _HISTORICAL_QUERY_TOKENS),
        "max_bytes": max_bytes,
        "freshness": "current" if not active or graph_current else "unknown",
        "boundary_labels": [
            "static_edges_are_not_runtime_use",
            "packet_delivery_is_not_actual_use",
            "source_documents_are_not_memory_tiers",
        ],
        "side_effects": side_effects,
    }
    if packet_format == "scope":
        response["packet_format"] = "scope"
    return response, page_count


def _fit_query_packet(response, page_count):
    offset = response["offset"]
    relation_eligible_count = response["total_eligible"]
    max_bytes = response["max_bytes"]
    cursor_count = page_count
    payload = _json(response)
    while len(payload.encode("utf-8")) > max_bytes and response["items"]:
        response["items"].pop()
        response["dependency_manifest"]["page_paths"].pop()
        cursor_count = len(response["items"])
        response["omitted_count"] += 1
        response["next_offset"] = (
            offset + cursor_count
            if offset + cursor_count < relation_eligible_count
            else None
        )
        payload = _json(response)
    if len(payload.encode("utf-8")) > max_bytes:
        raise LibraryError("Query envelope exceeds the requested byte limit.", 413)
    return cursor_count


def _verify_query_packet(
    response, root, selected, graph_current, page_count, cursor_count
):
    active = response["active_path"]
    offset = response["offset"]
    relation_eligible_count = response["total_eligible"]
    max_bytes = response["max_bytes"]
    stale_after_hash = 0
    fresh_items = []
    fresh_paths = []
    for item in response["items"]:
        path = item["path"]
        row = selected.by_path[path]
        try:
            if row["content_state"] in {"oversized", "binary"}:
                matches = _safe_stat(root, path) == json.loads(row["stat_json"])
            else:
                raw, live_stat = _safe_read(root, path)
                matches = _sha(raw) == row["sha256"] and live_stat == json.loads(
                    row["stat_json"]
                )
        except LibraryError:
            matches = False
        if matches:
            fresh_items.append(item)
            fresh_paths.append(path)
        else:
            stale_after_hash += 1
    response["items"] = fresh_items
    response["dependency_manifest"]["page_paths"] = fresh_paths
    response["status"] = (
        "partial" if (active and not graph_current) or stale_after_hash else "ready"
    )
    response["stale_candidate_count"] = stale_after_hash
    response["omitted_count"] = max(
        0, relation_eligible_count - offset - len(fresh_items)
    )
    response["freshness"] = (
        "stale_candidates_skipped"
        if stale_after_hash
        else ("current" if not active or graph_current else "unknown")
    )
    if cursor_count == page_count:
        response["next_offset"] = (
            offset + cursor_count
            if offset + cursor_count < relation_eligible_count
            else None
        )
    final_payload = _json(response)
    if len(final_payload.encode("utf-8")) > max_bytes:
        raise LibraryError("Query envelope exceeds the requested byte limit.", 413)
    return final_payload


def _persist_query_packet(
    connection, active, query_hash, response, payload, candidate_by_path
):
    packet_id = response["packet_id"]
    connection.execute("BEGIN IMMEDIATE")
    connection.execute(
        "INSERT INTO packets(pack"
        "et_id,created_at,active_"
        "path,query_sha256,payloa"
        "d_json,payload_sha256) V"
        "ALUES(?,?,?,?,?,?)",
        (
            packet_id,
            _utc_now(),
            active,
            query_hash,
            payload,
            _sha(payload.encode("utf-8")),
        ),
    )
    connection.executemany(
        "INSERT INTO packet_items"
        "(packet_id,ordinal,path,"
        "sha256,summary) VALUES(?"
        ",?,?,?,?)",
        [
            (
                packet_id,
                index,
                item["path"],
                item["sha256"],
                item.get(
                    "summary",
                    candidate_by_path[item["path"]]["summary"],
                ),
            )
            for index, item in enumerate(response["items"])
        ],
    )
    connection.execute("COMMIT")


def _validate_query_request(
    query, active_path, limit, offset, max_bytes, packet_format
):
    if not isinstance(query, str) or not query.strip() or len(query) > MAX_QUERY_CHARS:
        raise LibraryError("Use a non-empty bounded library query.", 400)
    if type(limit) is not int or not 1 <= limit <= MAX_QUERY_ITEMS:
        raise LibraryError("Query limit must be between 1 and 100.", 400)
    if type(offset) is not int or not 0 <= offset <= 1_000_000:
        raise LibraryError("Query offset is outside the supported range.", 400)
    if (
        type(max_bytes) is not int
        or not MIN_PACKET_BYTES <= max_bytes <= MAX_PACKET_BYTES
    ):
        raise LibraryError("Query byte limit must be between 1024 and 131072.", 400)
    if packet_format not in {"dossier", "scope"}:
        raise LibraryError("packet_format must be dossier or scope.", 400)
    active = _safe_relative_path(active_path) if active_path is not None else None
    if packet_format == "scope" and active is None:
        raise LibraryError("Scope queries require an exact active path.", 400)
    return active


def query(
    repo_scope: str,
    query: str,
    active_path: str | None = None,
    limit: int = 5,
    max_bytes: int = 16384,
    offset: int = 0,
    packet_format: str = "dossier",
    *,
    record_delivery: bool = True,
) -> dict[str, Any]:
    """Return source-linked evidence; persist delivery only for writable scopes."""
    root = _scope(repo_scope)
    active = _validate_query_request(
        query, active_path, limit, offset, max_bytes, packet_format
    )
    tokens = _query_tokens(query)
    try:
        with _retrieval_database(root, record_delivery=record_delivery) as (
            connection,
            persist,
        ):
            graph_id = _materialized_graph_id(connection)
            graph_current, graph_now = _current_graph_matches(root, graph_id)
            selected = (
                _active_query_candidates(
                    connection, root, active, graph_id, graph_current
                )
                if active
                else _lexical_query_candidates(connection, root, tokens)
            )
            response, page_count = _assemble_query_packet(
                root,
                connection,
                selected,
                active=active,
                tokens=tokens,
                limit=limit,
                offset=offset,
                max_bytes=max_bytes,
                packet_format=packet_format,
                persist=persist,
                graph_id=graph_id,
                graph_current=graph_current,
                graph_now=graph_now,
            )
            cursor_count = _fit_query_packet(response, page_count)
            payload = _verify_query_packet(
                response,
                root,
                selected,
                graph_current,
                page_count,
                cursor_count,
            )
            if persist:
                query_hash = _sha(" ".join(tokens).encode("utf-8"))
                _persist_query_packet(
                    connection,
                    active,
                    query_hash,
                    response,
                    payload,
                    selected.by_path,
                )
            return response
    except FileNotFoundError:
        raise LibraryError(
            "Build the repository library before querying it.", 409
        ) from None
    except sqlite3.DatabaseError:
        raise LibraryError("Repository library query failed safely.", 500) from None


def _validate_usage_report(packet_id, used_paths, evidence):
    if not isinstance(packet_id, str) or not packet_id or len(packet_id) > 128:
        raise LibraryError("Use a valid emitted packet id.", 400)
    if (
        not isinstance(used_paths, list)
        or not used_paths
        or len(used_paths) > MAX_QUERY_ITEMS
    ):
        raise LibraryError("Report between 1 and 100 emitted paths.", 400)
    paths = [_safe_relative_path(path) for path in used_paths]
    if len(paths) != len(set(paths)):
        raise LibraryError("Usage path list must not contain duplicates.", 400)
    if not isinstance(evidence, dict) or evidence.get("class") not in {
        "user_reported",
        "attested",
    }:
        raise LibraryError(
            "Usage evidence must explicitly be user_reported or attested.", 400
        )
    note = evidence.get("note", "")
    if not isinstance(note, str) or len(note) > 1000:
        raise LibraryError("Usage evidence note must be bounded text.", 400)
    clean_evidence = {"class": evidence["class"], "note": note}
    return paths, clean_evidence


def record_usage(
    repo_scope: str, packet_id: str, used_paths: list[str], evidence: dict[str, Any]
) -> dict[str, Any]:
    """Record an explicit report of use, limited to paths emitted in a packet."""
    root = _scope(repo_scope)
    if _connected_read_only():
        raise LibraryError("Connected repository scope is read-only.", 403)
    paths, clean_evidence = _validate_usage_report(packet_id, used_paths, evidence)
    with _library_directory(root) as library_fd:
        with _library_lock(library_fd):
            try:
                with _write_database(library_fd, root) as connection:
                    packet = connection.execute(
                        "SELECT packet_id FROM packets WHERE packet_id=?", (packet_id,)
                    ).fetchone()
                    if packet is None:
                        raise LibraryError(
                            "Usage can only refer to a packet emitted by this library.",
                            404,
                        )
                    emitted = {
                        row["path"]: row["sha256"]
                        for row in connection.execute(
                            "SELECT path,sha256 FROM packet_items WHERE packet_id=?",
                            (packet_id,),
                        ).fetchall()
                    }
                    missing = [path for path in paths if path not in emitted]
                    if missing:
                        raise LibraryError(
                            "Usage path was not emitted in the named packet.", 403
                        )
                    recorded_at = _utc_now()
                    connection.execute("BEGIN IMMEDIATE")
                    connection.executemany(
                        "INSERT INTO usage_events"
                        "(packet_id,path,sha256,e"
                        "vidence_class,evidence_j"
                        "son,recorded_at) VALUES("
                        "?,?,?,?,?,?)",
                        [
                            (
                                packet_id,
                                path,
                                emitted[path],
                                evidence["class"],
                                _json(clean_evidence),
                                recorded_at,
                            )
                            for path in paths
                        ],
                    )
                    connection.execute("COMMIT")
                    return {
                        "schema_version": SCHEMA_VERSION,
                        "repo_scope": str(root),
                        "packet_id": packet_id,
                        "status": "recorded",
                        "evidence_class": evidence["class"],
                        "used_paths": [
                            {"path": path, "sha256": emitted[path]} for path in paths
                        ],
                        "recorded_at": recorded_at,
                        "claim_boundary": "user_reported_or_atteste"
                        "d_use; not correctness_o"
                        "r_runtime_validation",
                    }
            except FileNotFoundError:
                raise LibraryError(
                    "Build the repository library before recording usage.", 409
                ) from None
            except sqlite3.IntegrityError:
                raise LibraryError(
                    "Duplicate usage evidence for this packet and path.", 409
                ) from None
            except sqlite3.DatabaseError:
                raise LibraryError("Usage report could not be recorded.", 500) from None


def _clean_neighbor_seeds(seed_paths: list[str]) -> list[str]:
    clean: list[str] = []
    for raw in seed_paths[:6]:
        rel = str(raw).replace("\\", "/").strip()
        while rel.startswith("./"):
            rel = rel[2:]
        if rel and ".." not in Path(rel).parts and rel not in clean:
            clean.append(rel)
    return clean


def _fetch_quick_neighbor_rows(
    connection: sqlite3.Connection, clean_seeds: list[str], cap: int
) -> tuple[str | None, str, list[Any]]:
    graph_id = _materialized_graph_id(connection)
    freshness = "current"
    if not graph_id:
        latest = connection.execute(
            "SELECT graph_id FROM graph_snapshots ORDER BY created_at DESC, graph_id DESC LIMIT 1"
        ).fetchone()
        if latest is None or not latest["graph_id"]:
            latest = connection.execute(
                "SELECT graph_id FROM relations ORDER BY rowid DESC LIMIT 1"
            ).fetchone()
        if latest is None or not latest["graph_id"]:
            return None, "missing", []
        graph_id, freshness = str(latest["graph_id"]), "last_built"
    rows: list[Any] = []
    per_lim = max(4, min(12, cap * 2))
    for seed in clean_seeds:
        rows.extend(
            connection.execute(
                """
                SELECT source_path, target_path, kind, confidence FROM relations
                WHERE graph_id = ? AND (source_path = ? OR target_path = ?)
                ORDER BY CASE WHEN source_path LIKE 'tests/%' OR target_path LIKE 'tests/%' THEN 1 ELSE 0 END,
                         CASE confidence WHEN 'high' THEN 0 WHEN 'medium' THEN 1 ELSE 2 END,
                         CASE kind WHEN 'imports' THEN 0 WHEN 'includes' THEN 1 WHEN 'calls' THEN 2 ELSE 3 END,
                         source_path, target_path
                LIMIT ?
                """,
                (graph_id, seed, seed, per_lim),
            ).fetchall()
        )
    return graph_id, freshness, rows


def _group_neighbor_rows(
    rows: list[Any], clean_seeds: list[str], cap: int
) -> tuple[list[dict[str, str]], dict[str, list[dict[str, str]]]]:
    seed_set = set(clean_seeds)
    grouped: dict[str, list[dict[str, str]]] = {s: [] for s in clean_seeds}
    flat: list[dict[str, str]] = []
    seen_edges: set[tuple[str, str, str]] = set()
    per_seed_cap = max(3, (cap + len(clean_seeds) - 1) // max(1, len(clean_seeds)))
    for row in rows:
        src, dst, kind = (
            str(row["source_path"]),
            str(row["target_path"]),
            str(row["kind"]),
        )
        if src == dst or (src, dst, kind) in seen_edges:
            continue
        seen_edges.add((src, dst, kind))
        if src in seed_set and len(grouped[src]) < per_seed_cap:
            entry = {"seed": src, "direction": "out", "neighbor": dst, "kind": kind}
            grouped[src].append(entry)
            flat.append(entry)
        elif dst in seed_set and len(grouped[dst]) < per_seed_cap:
            entry = {"seed": dst, "direction": "in", "neighbor": src, "kind": kind}
            grouped[dst].append(entry)
            flat.append(entry)
    return flat[:cap], {k: v for k, v in grouped.items() if v}


def quick_neighbors(
    repo_scope: str,
    seed_paths: list[str],
    *,
    max_neighbors: int = 8,
) -> dict[str, Any]:
    """Fast read-only 1-hop AST relation lookup around retrieved code files."""
    clean_seeds = _clean_neighbor_seeds(seed_paths)
    if not clean_seeds:
        return {"status": "no_seeds", "neighbors": []}
    cap = max(1, min(int(max_neighbors), 24))
    try:
        root = _scope(repo_scope)
        with _library_directory(root, create=False) as library_fd:
            db_fd = _open_database_fd(library_fd, create=False)
            try:
                connection = _connect_readonly(db_fd)
            finally:
                os.close(db_fd)
            try:
                graph_id, graph_freshness, rows = _fetch_quick_neighbor_rows(
                    connection, clean_seeds, cap
                )
            finally:
                connection.close()
    except (FileNotFoundError, LibraryError, OSError, sqlite3.DatabaseError) as exc:
        return {"status": "unavailable", "reason": str(exc)[:120], "neighbors": []}
    if not graph_id:
        return {"status": "no_graph", "neighbors": []}
    flat, by_seed = _group_neighbor_rows(rows, clean_seeds, cap)
    return {
        "status": "ok" if flat else "empty",
        "graph_id": graph_id,
        "graph_freshness": graph_freshness,
        "seeds": clean_seeds,
        "neighbors": flat,
        "by_seed": by_seed,
    }


def _normalize_usage_paths(
    emitted_paths: list[str], used_paths: list[str]
) -> tuple[list[str], list[str]]:
    clean_emitted: list[str] = []
    seen: set[str] = set()
    for raw in [*emitted_paths, *used_paths]:
        rel = str(raw).replace("\\", "/").strip().lstrip("./")
        if rel and ".." not in Path(rel).parts and rel not in seen:
            seen.add(rel)
            clean_emitted.append(rel)
    used_unique = list(
        dict.fromkeys(
            rel
            for raw in used_paths
            if (rel := str(raw).replace("\\", "/").strip().lstrip("./")) in seen
        )
    )
    return clean_emitted[:24], used_unique[:16]


def _lookup_current_shas(
    connection: sqlite3.Connection, rel_paths: list[str]
) -> dict[str, str | None]:
    out: dict[str, str | None] = {}
    for rel in rel_paths:
        row = connection.execute(
            "SELECT fv.sha256 FROM current_files cf "
            "JOIN file_versions fv ON cf.version_id = fv.id WHERE cf.path = ?",
            (rel,),
        ).fetchone()
        out[rel] = str(row["sha256"]) if row and row["sha256"] else None
    return out


def record_observed_usage(
    repo_scope: str,
    *,
    query_text: str,
    emitted_paths: list[str],
    used_paths: list[str],
    evidence_class: str = "observed_edit",
    evidence_note: str = "",
) -> dict[str, Any]:
    """Record a real behavioral retrieval->edit/commit usage event into repository.sqlite3."""
    if _connected_read_only() or os.environ.get("ANISGUARD_OBSERVER_MODE") == "1":
        return {"status": "skipped_read_only", "recorded": 0}
    try:
        root = _scope(repo_scope)
    except LibraryError as exc:
        return {"status": "unavailable", "reason": str(exc)[:120], "recorded": 0}
    clean_emitted, used_unique = _normalize_usage_paths(emitted_paths, used_paths)
    if not used_unique:
        return {"status": "no_used_paths", "recorded": 0}

    recorded_at = _utc_now()
    query_norm = (query_text or "").strip()[:500]
    query_sha = _sha(query_norm.encode("utf-8"))
    payload_json = _json(
        {
            "source": "hook_behavioral_outcome",
            "query": query_norm[:200],
            "emitted_paths": clean_emitted,
            "used_paths": used_unique,
            "evidence_class": evidence_class,
            "recorded_at": recorded_at,
        }
    )
    payload_sha = _sha(payload_json.encode("utf-8"))
    packet_id = f"obs-{payload_sha[:16]}"
    ev_json = _json(
        {
            "class": evidence_class,
            "note": (evidence_note or "observed file edit/commit after retrieval")[
                :240
            ],
            "query_sha256": query_sha,
        }
    )
    try:
        with _library_directory(root, create=False) as library_fd:
            with _library_lock(library_fd):
                with _write_database(library_fd, root) as connection:
                    if connection.execute(
                        "SELECT packet_id FROM packets WHERE packet_id=?", (packet_id,)
                    ).fetchone():
                        return {
                            "status": "duplicate_skipped",
                            "packet_id": packet_id,
                            "recorded": 0,
                        }
                    sha_by_path = _lookup_current_shas(connection, clean_emitted)
                    connection.execute("BEGIN IMMEDIATE")
                    connection.execute(
                        "INSERT INTO packets(packet_id,created_at,active_path,query_sha256,payload_json,payload_sha256) "
                        "VALUES(?,?,?,?,?,?)",
                        (
                            packet_id,
                            recorded_at,
                            used_unique[0],
                            query_sha,
                            payload_json,
                            payload_sha,
                        ),
                    )
                    connection.executemany(
                        "INSERT INTO packet_items(packet_id,ordinal,path,sha256,summary) VALUES(?,?,?,?,?)",
                        [
                            (
                                packet_id,
                                i,
                                rel,
                                sha_by_path.get(rel),
                                "observed behavioral outcome path",
                            )
                            for i, rel in enumerate(clean_emitted)
                        ],
                    )
                    connection.executemany(
                        "INSERT INTO usage_events(packet_id,path,sha256,evidence_class,evidence_json,recorded_at) VALUES(?,?,?,?,?,?)",
                        [
                            (
                                packet_id,
                                rel,
                                sha_by_path.get(rel),
                                evidence_class,
                                ev_json,
                                recorded_at,
                            )
                            for rel in used_unique
                        ],
                    )
                    connection.execute("COMMIT")
                    return {
                        "status": "recorded",
                        "packet_id": packet_id,
                        "recorded": len(used_unique),
                        "recorded_at": recorded_at,
                    }
    except (FileNotFoundError, LibraryError, OSError, sqlite3.DatabaseError) as exc:
        sys.stderr.write(f"[repository_library] record_observed_usage skipped: {exc}\n")
        return {"status": "unavailable", "reason": str(exc)[:120], "recorded": 0}


_VERIFIED_PLAYBOOKS_DDL = """
CREATE TABLE IF NOT EXISTS verified_playbooks(
    playbook_id TEXT PRIMARY KEY,
    title TEXT NOT NULL,
    problem TEXT NOT NULL,
    fix_summary TEXT NOT NULL,
    verification_cmd TEXT NOT NULL,
    verified_at TEXT NOT NULL,
    anchor_paths_json TEXT NOT NULL,
    anchor_hashes_json TEXT NOT NULL,
    symbol_hashes_json TEXT NOT NULL,
    tags_json TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'active',
    success_count INTEGER NOT NULL DEFAULT 1,
    stale_reason TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS verified_playbooks_status_idx
    ON verified_playbooks(status, verified_at);
"""

_PLAYBOOK_STOPWORDS = frozenset(
    {
        "the",
        "and",
        "for",
        "with",
        "from",
        "that",
        "this",
        "when",
        "into",
        "your",
        "have",
        "will",
        "about",
        "should",
    }
)


def _ensure_verified_playbooks_table(connection: sqlite3.Connection) -> None:
    connection.executescript(_VERIFIED_PLAYBOOKS_DDL)


def _has_verified_playbooks_table(connection: sqlite3.Connection) -> bool:
    row = connection.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name='verified_playbooks'"
    ).fetchone()
    return row is not None


def _normalize_structural_text(text: str) -> str:
    lines: list[str] = []
    for raw in text.splitlines():
        stripped = raw.strip()
        if not stripped or stripped.startswith(("#", "//")):
            continue
        lines.append(" ".join(stripped.split()))
    return "\n".join(lines)


def _compute_file_ast_hash(path: Path) -> tuple[str, str]:
    raw_bytes = path.read_bytes()
    file_sha = _sha(raw_bytes)
    text = raw_bytes.decode("utf-8", errors="replace")
    if path.suffix.lower() == ".py":
        try:
            tree = ast.parse(text)
            ast_repr = ast.dump(tree, annotate_fields=True, include_attributes=False)
            return file_sha, _sha(ast_repr.encode("utf-8"))
        except SyntaxError as exc:
            sys.stderr.write(
                f"[repository_library] AST hash fallback for {path.name}: {exc.msg}\n"
            )
    normalized = _normalize_structural_text(text)
    return file_sha, _sha(normalized.encode("utf-8"))


def _clean_playbook_anchor_paths(root: Path, anchor_paths: list[str]) -> list[str]:
    clean: list[str] = []
    seen: set[str] = set()
    for raw in anchor_paths:
        rel = str(raw).replace("\\", "/").strip().lstrip("./")
        if not rel or ".." in Path(rel).parts or rel in seen:
            continue
        candidate = root / rel
        if not candidate.is_file() or candidate.is_symlink():
            continue
        try:
            candidate.resolve().relative_to(root.resolve())
        except ValueError:
            continue
        seen.add(rel)
        clean.append(rel)
    return clean[:12]


def _compute_anchor_hashes(
    root: Path, rel_paths: list[str]
) -> tuple[dict[str, str], dict[str, str]]:
    file_hashes: dict[str, str] = {}
    ast_hashes: dict[str, str] = {}
    for rel in rel_paths:
        f_sha, s_sha = _compute_file_ast_hash(root / rel)
        file_hashes[rel] = f_sha
        ast_hashes[rel] = s_sha
    return file_hashes, ast_hashes


def _check_playbook_freshness(
    root: Path, anchor_paths: list[str], symbol_hashes: dict[str, str]
) -> tuple[bool, str]:
    for rel in anchor_paths:
        candidate = root / rel
        if not candidate.is_file() or candidate.is_symlink():
            return False, f"missing_anchor:{rel}"
        try:
            _, live_ast_sha = _compute_file_ast_hash(candidate)
        except OSError:
            return False, f"unreadable_anchor:{rel}"
        expected = symbol_hashes.get(rel)
        if expected and live_ast_sha != expected:
            return False, f"ast_drifted:{rel}"
    return True, ""


def _tokenize_playbook_terms(text: str) -> set[str]:
    return {
        tok
        for tok in _WORD_RE.findall((text or "").lower())
        if len(tok) >= 3 and tok not in _PLAYBOOK_STOPWORDS
    }


def _score_verified_playbook_row(
    row: sqlite3.Row, query_tokens: set[str]
) -> tuple[float, dict[str, Any]]:
    anchor_paths = json.loads(row["anchor_paths_json"] or "[]")
    tags = json.loads(row["tags_json"] or "[]")
    title = str(row["title"] or "")
    problem = str(row["problem"] or "")
    fix_summary = str(row["fix_summary"] or "")
    title_terms = _tokenize_playbook_terms(title)
    body_terms = _tokenize_playbook_terms(
        f"{problem} {fix_summary} {' '.join(tags)} {' '.join(anchor_paths)}"
    )
    overlap_title = len(query_tokens & title_terms)
    overlap_body = len(query_tokens & body_terms)
    if overlap_title == 0 and overlap_body < 2:
        return 0.0, {}
    count = max(1, int(row["success_count"] or 1))
    score = overlap_title * 2.4 + overlap_body * 1.1 + math.log1p(count) * 0.45
    return score, {
        "playbook_id": str(row["playbook_id"]),
        "title": title,
        "problem": problem,
        "fix_summary": fix_summary,
        "verification_cmd": str(row["verification_cmd"] or ""),
        "verified_at": str(row["verified_at"] or ""),
        "anchor_paths": anchor_paths,
        "symbol_hashes": json.loads(row["symbol_hashes_json"] or "{}"),
        "tags": tags,
        "status": str(row["status"] or "active"),
        "success_count": count,
        "stale_reason": str(row["stale_reason"] or ""),
        "score": round(score, 4),
    }


_CLAIMED_SYMBOL_RE = re.compile(
    r"\b(?:added|created|implemented|introduced|defined|exported|wired)\s+"
    r"(?:function|method|class|helper|handler|symbol|guard|module)?\s*"
    r"`([A-Za-z_][A-Za-z0-9_]{3,63})(?:\(\))?`",
    re.IGNORECASE,
)
_RETRACT_PHRASE_RE = re.compile(
    r"(?<!\bnever\s)(?<!\bnot\s)(?:"
    r"\bretracted\s*:"
    r"|\b(?:reverted\s+this\s+fix|rolled\s+back|superseded\s+by\s+revert|abandoned\s+fix)\b"
    r")",
    re.IGNORECASE,
)


def _extract_claimed_symbols(text: str) -> list[str]:
    """Extract code-shaped symbols explicitly claimed as added/implemented in backticks."""
    found: list[str] = []
    seen: set[str] = set()
    for match in _CLAIMED_SYMBOL_RE.finditer(text or ""):
        sym = match.group(1).strip()
        if not sym or sym in seen:
            continue
        is_code_shaped = "_" in sym or any(c.isupper() for c in sym[1:])
        if not is_code_shaped:
            continue
        seen.add(sym)
        found.append(sym)
    return found


def _read_anchor_corpus(root: Path, anchor_paths: list[str]) -> tuple[str | None, str]:
    """Read bounded live text of all anchor files; fail closed if any anchor is missing."""
    chunks: list[str] = []
    for rel in anchor_paths:
        candidate = root / rel
        if not candidate.is_file() or candidate.is_symlink():
            return None, f"retracted:missing_anchor:{rel}"
        try:
            chunks.append(
                candidate.read_text(encoding="utf-8", errors="replace")[:262144]
            )
        except OSError:
            return None, f"retracted:unreadable_anchor:{rel}"
    return "\n".join(chunks), ""


def _symbol_reverted_in_diff(git_diff_text: str, symbol: str) -> bool:
    """Return True if a unified diff removes symbol without adding it back."""
    if not git_diff_text or not symbol:
        return False
    removed = False
    added = False
    pat = re.compile(rf"\b{re.escape(symbol)}\b")
    for line in git_diff_text.splitlines():
        if line.startswith(("---", "+++")):
            continue
        if line.startswith("-") and pat.search(line[1:]):
            removed = True
        elif line.startswith("+") and pat.search(line[1:]):
            added = True
    return removed and not added


def detect_retracted_grounding(
    root: Path,
    *,
    title: str,
    problem: str,
    fix_summary: str,
    anchor_paths: list[str],
    git_diff_text: str = "",
) -> tuple[bool, str]:
    """Deterministic zero-LLM check catching deleted/reverted/contradicted playbook claims."""
    combined = f"{title or ''}\n{problem or ''}\n{fix_summary or ''}"
    if _RETRACT_PHRASE_RE.search(fix_summary or ""):
        return True, "retracted:explicit_revert_marker"
    corpus, missing_reason = _read_anchor_corpus(root, anchor_paths)
    if corpus is None:
        return True, missing_reason
    for sym in _extract_claimed_symbols(combined):
        if _symbol_reverted_in_diff(git_diff_text, sym):
            return True, f"retracted:reverted_in_diff:{sym}"
        if not re.search(rf"\b{re.escape(sym)}\b", corpus):
            return True, f"retracted:missing_claimed_symbol:{sym}"
    return False, ""


def record_verified_playbook(
    repo_scope: str,
    *,
    title: str,
    problem: str,
    fix_summary: str,
    verification_cmd: str,
    anchor_paths: list[str],
    tags: list[str] | None = None,
    playbook_id: str | None = None,
    git_diff_text: str = "",
) -> dict[str, Any]:
    """Store a compiler/test-verified method playbook with AST-hash anchors in SQLite."""
    if _connected_read_only() or os.environ.get("ANISGUARD_OBSERVER_MODE") == "1":
        return {"status": "skipped_read_only"}
    clean_title = (title or "").strip()[:180]
    clean_fix = (fix_summary or "").strip()[:600]
    clean_cmd = (verification_cmd or "").strip()[:240]
    if not clean_title or not clean_fix or not clean_cmd:
        return {
            "status": "invalid",
            "reason": "title, fix_summary, verification_cmd required",
        }
    try:
        root = _scope(repo_scope)
    except LibraryError as exc:
        return {"status": "unavailable", "reason": str(exc)[:120]}
    clean_anchors = _clean_playbook_anchor_paths(root, anchor_paths)
    if not clean_anchors:
        return {
            "status": "invalid",
            "reason": "at least one existing in-repo anchor_path required",
        }
    retracted, retract_reason = detect_retracted_grounding(
        root,
        title=clean_title,
        problem=(problem or "").strip()[:480],
        fix_summary=clean_fix,
        anchor_paths=clean_anchors,
        git_diff_text=git_diff_text,
    )
    row_status = "retracted" if retracted else "active"
    file_hashes, ast_hashes = _compute_anchor_hashes(root, clean_anchors)
    pid = (playbook_id or "").strip()[
        :80
    ] or f"pb-{_sha(clean_title.lower().encode('utf-8'))[:16]}"
    clean_tags = [str(t).strip()[:40] for t in (tags or []) if str(t).strip()][:12]
    verified_at = _utc_now()
    try:
        with _library_directory(root, create=False) as library_fd:
            with _library_lock(library_fd):
                with _write_database(library_fd, root) as connection:
                    _ensure_verified_playbooks_table(connection)
                    existing = connection.execute(
                        "SELECT success_count FROM verified_playbooks WHERE playbook_id=?",
                        (pid,),
                    ).fetchone()
                    next_count = (
                        int(existing["success_count"])
                        if (existing and retracted)
                        else (int(existing["success_count"]) + 1 if existing else 1)
                    )
                    connection.execute("BEGIN IMMEDIATE")
                    connection.execute(
                        "INSERT OR REPLACE INTO verified_playbooks("
                        "playbook_id,title,problem,fix_summary,verification_cmd,verified_at,"
                        "anchor_paths_json,anchor_hashes_json,symbol_hashes_json,tags_json,"
                        "status,success_count,stale_reason"
                        ") VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)",
                        (
                            pid,
                            clean_title,
                            (problem or "").strip()[:480],
                            clean_fix,
                            clean_cmd,
                            verified_at,
                            _json(clean_anchors),
                            _json(file_hashes),
                            _json(ast_hashes),
                            _json(clean_tags),
                            row_status,
                            next_count,
                            retract_reason,
                        ),
                    )
                    connection.execute("COMMIT")
    except (FileNotFoundError, LibraryError, OSError, sqlite3.DatabaseError) as exc:
        sys.stderr.write(
            f"[repository_library] record_verified_playbook skipped: {exc}\n"
        )
        return {"status": "unavailable", "reason": str(exc)[:120]}
    if retracted:
        return {
            "status": "retracted",
            "playbook_id": pid,
            "reason": retract_reason,
            "anchor_paths": clean_anchors,
            "verified_at": verified_at,
        }
    return {
        "status": "recorded",
        "playbook_id": pid,
        "anchor_paths": clean_anchors,
        "ast_hashes": ast_hashes,
        "success_count": next_count,
        "verified_at": verified_at,
    }


def retract_verified_playbook(
    repo_scope: str, playbook_id: str, reason: str = "retracted_by_grounding_gate"
) -> dict[str, Any]:
    """Explicitly mark a verified playbook as retracted (Observer-safe)."""
    if _connected_read_only() or os.environ.get("ANISGUARD_OBSERVER_MODE") == "1":
        return {"status": "skipped_read_only"}
    pid = (playbook_id or "").strip()[:80]
    if not pid:
        return {"status": "invalid", "reason": "playbook_id required"}
    try:
        root = _scope(repo_scope)
        with _library_directory(root, create=False) as library_fd:
            with _library_lock(library_fd):
                with _write_database(library_fd, root) as connection:
                    if not _has_verified_playbooks_table(connection):
                        return {"status": "not_found", "playbook_id": pid}
                    connection.execute("BEGIN IMMEDIATE")
                    cur = connection.execute(
                        "UPDATE verified_playbooks SET status='retracted', stale_reason=? WHERE playbook_id=?",
                        ((reason or "retracted")[:180], pid),
                    )
                    connection.execute("COMMIT")
                    if cur.rowcount == 0:
                        return {"status": "not_found", "playbook_id": pid}
    except (FileNotFoundError, LibraryError, OSError, sqlite3.DatabaseError) as exc:
        return {"status": "unavailable", "reason": str(exc)[:120]}
    return {"status": "retracted", "playbook_id": pid, "reason": reason[:180]}


def _evaluate_playbook_row_status(root: Path, row: sqlite3.Row) -> tuple[str, str]:
    if str(row["status"] or "") == "retracted":
        return "retracted", str(row["stale_reason"] or "retracted")
    anchors = json.loads(row["anchor_paths_json"] or "[]")
    retracted, r_reason = detect_retracted_grounding(
        root,
        title=str(row["title"] or ""),
        problem=str(row["problem"] or ""),
        fix_summary=str(row["fix_summary"] or ""),
        anchor_paths=anchors,
    )
    if retracted:
        return "retracted", r_reason
    fresh, reason = _check_playbook_freshness(
        root, anchors, json.loads(row["symbol_hashes_json"] or "{}")
    )
    return ("active", "") if fresh else ("stale", reason)


def validate_verified_playbooks(repo_scope: str) -> dict[str, Any]:
    """Auto-invalidate or retract verified playbooks whose anchors/claims drifted on disk."""
    read_only = (
        _connected_read_only() or os.environ.get("ANISGUARD_OBSERVER_MODE") == "1"
    )
    try:
        root = _scope(repo_scope)
    except LibraryError as exc:
        return {"status": "unavailable", "reason": str(exc)[:120], "total": 0}
    updates: list[tuple[str, str, str]] = []
    counts = {"active": 0, "stale": 0, "retracted": 0}
    invalidated: list[str] = []
    retracted_ids: list[str] = []
    try:
        with _library_directory(root, create=False) as library_fd:
            with _library_lock(library_fd):
                with _write_database(library_fd, root) as connection:
                    if not _has_verified_playbooks_table(connection):
                        return {
                            "status": "ok",
                            "total": 0,
                            "active": 0,
                            "stale": 0,
                            "retracted": 0,
                            "invalidated_ids": [],
                            "retracted_ids": [],
                        }
                    rows = connection.execute(
                        "SELECT playbook_id, title, problem, fix_summary, "
                        "anchor_paths_json, symbol_hashes_json, status, stale_reason "
                        "FROM verified_playbooks"
                    ).fetchall()
                    for row in rows:
                        pid = str(row["playbook_id"])
                        new_status, reason = _evaluate_playbook_row_status(root, row)
                        counts[new_status] += 1
                        if new_status == "stale":
                            invalidated.append(pid)
                        elif new_status == "retracted":
                            retracted_ids.append(pid)
                        if new_status != row["status"] or reason != row["stale_reason"]:
                            updates.append((new_status, reason, pid))
                    if updates and not read_only:
                        connection.execute("BEGIN IMMEDIATE")
                        connection.executemany(
                            "UPDATE verified_playbooks SET status=?, stale_reason=? WHERE playbook_id=?",
                            updates,
                        )
                        connection.execute("COMMIT")
    except (FileNotFoundError, LibraryError, OSError, sqlite3.DatabaseError) as exc:
        sys.stderr.write(
            f"[repository_library] validate_verified_playbooks skipped: {exc}\n"
        )
        return {"status": "unavailable", "reason": str(exc)[:120], "total": 0}
    return {
        "status": "ok",
        "total": sum(counts.values()),
        "active": counts["active"],
        "stale": counts["stale"],
        "retracted": counts["retracted"],
        "invalidated_ids": invalidated,
        "retracted_ids": retracted_ids,
        "persisted": bool(updates and not read_only),
    }


def _open_readonly_library_connection(root: Path) -> sqlite3.Connection:
    with _library_directory(root, create=False) as library_fd:
        db_fd = _open_database_fd(library_fd, create=False)
        try:
            return _connect_readonly(db_fd)
        finally:
            os.close(db_fd)


def list_retracted_playbook_titles(repo_scope: str) -> set[str]:
    """Return lowercased titles of playbooks retracted in SQLite (read-only)."""
    try:
        root = _scope(repo_scope)
        connection = _open_readonly_library_connection(root)
    except (FileNotFoundError, LibraryError, OSError, sqlite3.DatabaseError):
        # silent-fallback-allow: library DB may not exist on uninitialized repos
        return set()
    try:
        if not _has_verified_playbooks_table(connection):
            return set()
        rows = connection.execute(
            "SELECT title FROM verified_playbooks WHERE status = 'retracted'"
        ).fetchall()
        return {
            str(r["title"]).strip().lower()
            for r in rows
            if str(r["title"] or "").strip()
        }
    except sqlite3.DatabaseError:
        return set()
    finally:
        connection.close()


_MD_PLAYBOOK_SECTION_RE = re.compile(r"(?m)^###\s+(.+?)\s*$")
_MD_VERIFY_RE = re.compile(r"(?mi)^-\s*(?:Verify|Verification)\s*:\s*(.+)$")
_MD_ANCHOR_RE = re.compile(r"(?mi)^-\s*(?:Anchor|Anchors|Files?)\s*:\s*(.+)$")
_MD_PROBLEM_RE = re.compile(r"(?mi)^-\s*(?:Problem|Symptom|Issue)\s*:\s*(.+)$")
_MD_FIX_RE = re.compile(r"(?mi)^-\s*(?:Fix|Pattern|Solution|Summary)\s*:\s*(.+)$")


def _parse_structured_md_playbooks(text: str) -> list[dict[str, Any]]:
    matches = list(_MD_PLAYBOOK_SECTION_RE.finditer(text or ""))
    items: list[dict[str, Any]] = []
    for idx, match in enumerate(matches):
        title = match.group(1).strip()
        start = match.end()
        end = matches[idx + 1].start() if idx + 1 < len(matches) else len(text)
        body = text[start:end]
        m_verify = _MD_VERIFY_RE.search(body)
        m_anchor = _MD_ANCHOR_RE.search(body)
        if not m_verify or not m_anchor:
            continue
        raw_anchors = [
            a.strip().strip("`")
            for a in re.split(r"[,;]+", m_anchor.group(1))
            if a.strip().strip("`")
        ]
        if not raw_anchors:
            continue
        m_fix = _MD_FIX_RE.search(body)
        m_prob = _MD_PROBLEM_RE.search(body)
        fix_text = (m_fix.group(1) if m_fix else body.strip()).strip()[:600]
        if not title or not fix_text:
            continue
        items.append(
            {
                "title": title[:180],
                "problem": (m_prob.group(1).strip() if m_prob else title)[:480],
                "fix_summary": fix_text,
                "verification_cmd": m_verify.group(1).strip().strip("`")[:240],
                "anchor_paths": raw_anchors[:8],
            }
        )
    return items


def _existing_playbook_ids(root: Path) -> set[str]:
    try:
        connection = _open_readonly_library_connection(root)
    except (FileNotFoundError, LibraryError, OSError, sqlite3.DatabaseError):
        return set()
    try:
        if not _has_verified_playbooks_table(connection):
            return set()
        rows = connection.execute(
            "SELECT playbook_id FROM verified_playbooks"
        ).fetchall()
        return {str(r["playbook_id"]) for r in rows}
    except sqlite3.DatabaseError:
        return set()
    finally:
        connection.close()


def sync_markdown_playbooks_to_sqlite(repo_scope: str) -> dict[str, Any]:
    """Ingest verified Markdown patterns with anchors+verify commands into SQLite."""
    if _connected_read_only() or os.environ.get("ANISGUARD_OBSERVER_MODE") == "1":
        return {"status": "skipped_read_only", "synced": 0}
    try:
        root = _scope(repo_scope)
    except LibraryError as exc:
        return {"status": "unavailable", "reason": str(exc)[:120], "synced": 0}
    md_path = root / ".agents" / "memory" / "project_patterns.md"
    if not md_path.is_file() or md_path.is_symlink():
        return {"status": "ok", "synced": 0, "retracted": 0}
    try:
        with md_path.open("rb") as fh:
            text = fh.read(96 * 1024).decode("utf-8", errors="replace")
    except OSError:
        return {"status": "unavailable", "synced": 0}
    existing_ids = _existing_playbook_ids(root)
    synced = 0
    retracted = 0
    for item in _parse_structured_md_playbooks(text)[:24]:
        pid = hashlib.sha256(
            f"{item['title'].lower()}|{'|'.join(sorted(item['anchor_paths']))}".encode(
                "utf-8"
            )
        ).hexdigest()[:16]
        if pid in existing_ids:
            continue
        res = record_verified_playbook(
            repo_scope,
            title=item["title"],
            problem=item["problem"],
            fix_summary=item["fix_summary"],
            verification_cmd=item["verification_cmd"],
            anchor_paths=item["anchor_paths"],
            playbook_id=pid,
        )
        if res.get("status") == "recorded":
            synced += 1
        elif res.get("status") == "retracted":
            retracted += 1
    return {"status": "ok", "synced": synced, "retracted": retracted}


def query_verified_playbooks(
    repo_scope: str,
    prompt: str,
    *,
    max_results: int = 3,
    include_stale: bool = False,
    include_retracted: bool = False,
) -> dict[str, Any]:
    """Read-only, Observer-safe lookup of AST-verified SQLite method playbooks."""
    q_tokens = _tokenize_playbook_terms(prompt)
    if not q_tokens:
        return {"status": "empty", "playbooks": []}
    cap = max(1, min(int(max_results), 8))
    try:
        root = _scope(repo_scope)
        connection = _open_readonly_library_connection(root)
    except (FileNotFoundError, LibraryError, OSError, sqlite3.DatabaseError) as exc:
        return {"status": "unavailable", "reason": str(exc)[:120], "playbooks": []}
    try:
        if not _has_verified_playbooks_table(connection):
            return {"status": "empty", "playbooks": []}
        rows = connection.execute(
            "SELECT * FROM verified_playbooks ORDER BY success_count DESC, verified_at DESC LIMIT 64"
        ).fetchall()
    finally:
        connection.close()
    ranked: list[tuple[float, dict[str, Any]]] = []
    for row in rows:
        if str(row["status"] or "") == "retracted" and not include_retracted:
            continue
        score, item = _score_verified_playbook_row(row, q_tokens)
        if score <= 0.0:
            continue
        retracted, r_reason = detect_retracted_grounding(
            root,
            title=item["title"],
            problem=item["problem"],
            fix_summary=item["fix_summary"],
            anchor_paths=item["anchor_paths"],
        )
        if retracted and not include_retracted:
            continue
        fresh, reason = _check_playbook_freshness(
            root, item["anchor_paths"], item["symbol_hashes"]
        )
        if not fresh and not include_stale:
            continue
        item["fresh"] = fresh and not retracted
        item["stale_reason"] = r_reason or reason or item["stale_reason"]
        item.pop("symbol_hashes", None)
        ranked.append((score, item))
    ranked.sort(key=lambda pair: pair[0], reverse=True)
    hits = [item for _, item in ranked[:cap]]
    return {"status": "ok" if hits else "empty", "playbooks": hits}


def summarize_verified_playbooks(repo_scope: str) -> dict[str, Any]:
    """Fast read-only summary for Transparency Doctor telemetry."""
    empty = {"present": False, "total": 0, "active": 0, "stale": 0}
    try:
        root = _scope(repo_scope)
        connection = _open_readonly_library_connection(root)
    except (FileNotFoundError, LibraryError, OSError, sqlite3.DatabaseError):
        # silent-fallback-allow: fresh repositories may not have repository.sqlite3 built yet
        return empty
    try:
        if not _has_verified_playbooks_table(connection):
            return empty
        rows = connection.execute(
            "SELECT status, COUNT(*) AS n FROM verified_playbooks GROUP BY status"
        ).fetchall()
    finally:
        connection.close()
    counts = {str(r["status"]): int(r["n"]) for r in rows}
    active = counts.get("active", 0)
    stale = counts.get("stale", 0)
    retracted = counts.get("retracted", 0)
    total = sum(counts.values())
    summary: dict[str, Any] = {
        "present": total > 0,
        "total": total,
        "active": active,
        "stale": stale,
    }
    if retracted > 0:
        summary["retracted"] = retracted
    return summary
