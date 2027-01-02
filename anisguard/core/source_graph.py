"""Scoped, read-only Source Lens graphs and hash-bound source excerpts.

The cache is generated view data, never repository memory. Target code is parsed
by the bundled CLI and Python AST; it is never imported or executed.
"""

from __future__ import annotations

import ast
import asyncio
import contextlib
import contextvars
import copy
import hashlib
import json
import math
import os
import re
import selectors
import shutil
import stat
import subprocess
import threading
import time
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath
from urllib.parse import urlsplit

from anisguard.paths import REPO_ROOT as MODULE_ROOT


def _application_root(module_root: Path) -> Path:
    # prepare_context_runtime seals these code-only bundles below the owning
    # application's runtime/releases or .codex/recovery. Identify the producer
    # from that layout, independent of the repository selected by a tool request.
    manifest = module_root / "CONTEXT_RUNTIME.json"
    if not manifest.is_symlink() and manifest.is_file():
        for parent in module_root.parents:
            if (parent.name == "recovery" and parent.parent.name == ".codex") or (
                parent.name == "releases" and parent.parent.name == "runtime"
            ):
                return parent.parent.parent
    return module_root


APP_ROOT = _application_root(MODULE_ROOT)
_GRAPH_PRODUCER_MODULE = APP_ROOT / "anisguard/core/source_graph.py"
GRAPH_CLI = APP_ROOT / "tools/source-lens/dist/graph-cli.js"
CACHE_DIR = APP_ROOT / ".codex/cache/project-flow"
MAX_SOURCE_BYTES = 512 * 1024
MAX_LARGE_CPP_INCLUDE_BYTES = 4 * 1024 * 1024
_LARGE_CPP_INCLUDE_LANGUAGES = frozenset({"cpp", "c", "cuda", "objc"})
MAX_OUTPUT_BYTES = 26 * 1024 * 1024
MAX_CACHE_BYTES = 32 * 1024 * 1024
ANALYSIS_TIMEOUT = 55
_CPU_SLOTS = threading.BoundedSemaphore(2)
_SPATIAL_SLOTS = threading.BoundedSemaphore(2)
_SPATIAL_MAX_NODES = 48
_SPATIAL_MAX_READ_BYTES = 6 * 1024 * 1024
_SPATIAL_SAMPLE_BYTES = 1800
_SPATIAL_TIMEOUT = 3
_LOCK_GUARD = threading.Lock()
_SCOPE_LOCKS: dict[str, threading.RLock] = {}
_READ_OPERATION: contextvars.ContextVar[object | None] = contextvars.ContextVar(
    "source_graph_read_operation", default=None
)
_HASH = re.compile(r"[a-f0-9]{64}\Z")
_EXCLUDED = {
    "node_modules",
    "vendor",
    "dist",
    "build",
    "release",
    "coverage",
    "logs",
    "artifacts",
    "archive",
    "archives",
    "target",
    "__pycache__",
    "secrets",
    "credentials",
    "private",
    "download",
    "downloads",
    "backups",
    "backup",
    "snapshots",
    "recovery",
    "venv",
    "env",
    "research",
    "test-results",
    "playwright-report",
    "blob-report",
}
_DEFAULT_OMIT = {"tests", "test", "tools", "research", "drafts"}
_EXACT_SOURCE_BASENAMES = {
    "dockerfile",
    "makefile",
    "gnumakefile",
    "cmakelists.txt",
    "justfile",
}
_SOURCE_EXTENSIONS = {
    ".py",
    ".pyi",
    ".js",
    ".jsx",
    ".mjs",
    ".cjs",
    ".ts",
    ".tsx",
    ".mts",
    ".cts",
    ".rs",
    ".c",
    ".cc",
    ".cpp",
    ".cxx",
    ".h",
    ".hh",
    ".hpp",
    ".hxx",
    ".ixx",
    ".cppm",
    ".tpp",
    ".inl",
    ".sh",
    ".bash",
    ".zsh",
    ".ps1",
    ".psm1",
    ".psd1",
    ".go",
    ".java",
    ".cs",
    ".rb",
    ".rake",
    ".gemspec",
    ".php",
    ".phtml",
    ".swift",
    ".kt",
    ".kts",
    ".scala",
    ".sc",
    ".dart",
    ".groovy",
    ".gradle",
    ".pl",
    ".pm",
    ".m",
    ".mm",
    ".templ",
    ".lua",
    ".luau",
    ".zig",
    ".nim",
    ".nims",
    ".d",
    ".adb",
    ".ads",
    ".ada",
    ".f",
    ".for",
    ".f77",
    ".f90",
    ".f95",
    ".f03",
    ".f08",
    ".s",
    ".asm",
    ".nasm",
    ".masm",
    ".a51",
    ".cu",
    ".cuh",
    ".glsl",
    ".vert",
    ".frag",
    ".comp",
    ".geom",
    ".tesc",
    ".tese",
    ".gd",
    ".gdshader",
    ".gdshaderinc",
    ".hs",
    ".lhs",
    ".ml",
    ".mli",
    ".ex",
    ".exs",
    ".erl",
    ".hrl",
    ".gleam",
    ".elm",
    ".res",
    ".resi",
    ".lisp",
    ".lsp",
    ".cl",
    ".asd",
    ".scm",
    ".ss",
    ".sld",
    ".rkt",
    ".el",
    ".sol",
    ".jl",
    ".r",
    ".octave",
    ".matlab",
    ".sql",
    ".vue",
    ".svelte",
    ".astro",
    ".qml",
    ".proto",
    ".graphql",
    ".gql",
    ".prisma",
    ".nix",
    ".hcl",
    ".tf",
    ".tfvars",
    ".dockerfile",
    ".cmake",
    ".mk",
    ".mak",
    ".just",
    ".vim",
    ".tex",
    ".sty",
    ".cls",
    ".typ",
    ".ll",
    ".wat",
    ".wast",
    ".cob",
    ".cbl",
    ".cpy",
    ".v",
    ".sv",
    ".svh",
    ".vhd",
    ".vhdl",
    ".fth",
    ".4th",
    ".forth",
    ".pro",
    ".plg",
    ".pas",
    ".pp",
    ".dpr",
    ".move",
    ".cairo",
    ".vy",
    ".wgsl",
    ".odin",
    ".fs",
    ".fsi",
    ".fsx",
    ".clj",
    ".cljs",
    ".cljc",
    ".edn",
    ".bb",
    ".bf",
}
_PROJECT_MARKERS = (
    ".git",
    "package.json",
    "pyproject.toml",
    "Cargo.toml",
    "CMakeLists.txt",
    "setup.py",
    "Makefile",
    "go.mod",
)


class SourceGraphError(Exception):
    def __init__(self, message: str, http_status: int = 400):
        super().__init__(message)
        self.http_status = http_status


def _excluded(name: str) -> bool:
    return (
        name.startswith(".")
        or name.lower() in _EXCLUDED
        or name.lower().startswith("reference-source")
        or bool(
            re.match(
                r"^(?:release|build|package|review)[_-]bundle(?:[_-]|$)", name, re.I
            )
        )
        or bool(re.search(r"(?:^|[_.-])(?:secret|credentials)(?:[_.-]|$)", name, re.I))
    )


def _excluded_relative(parts: list[str]) -> bool:
    lower = [part.lower() for part in parts]
    if lower and lower[0] in ("memory", "memories"):
        return True
    if (
        len(lower) >= 2
        and lower[0] == "runtime"
        and lower[1] in ("releases", "qualifications")
    ):
        return True
    for index in range(len(lower) - 1):
        if lower[index] in (
            "_agents",
            "_agent",
            ".agents",
            ".agent",
            ".codex",
        ) and lower[index + 1] in ("memory", "memories"):
            return True
        if lower[index] == "anisguard-runtime" and lower[index + 1] == "versions":
            return True
    return False


def _path_text(value: object) -> bool:
    if not isinstance(value, str) or not value or "\\" in value or "\0" in value:
        return False
    try:
        return len(value.encode("utf-8")) <= 1024
    except UnicodeError:
        return False


def _relative(value: object) -> str:
    if not _path_text(value):
        raise SourceGraphError("Use a repository-relative source path.")
    parts = value.split("/")
    if (
        value.startswith("/")
        or re.match(r"^[a-z]:", value, re.I)
        or any(p in ("", ".", "..") or _excluded(p) for p in parts)
        or _excluded_relative(parts)
    ):
        raise SourceGraphError("Excluded or traversing source path.", 403)
    posix = PurePosixPath(value)
    if (
        posix.suffix.lower() not in _SOURCE_EXTENSIONS
        and posix.name.lower() not in _EXACT_SOURCE_BASENAMES
    ):
        raise SourceGraphError("Only analysed source files may be opened.", 403)
    return value


def _selection(value: object) -> str:
    if value == ".":
        return "."
    if not _path_text(value):
        raise SourceGraphError("Use a relative source selection or '.'.")
    parts = value.split("/")
    if (
        value.startswith("/")
        or re.match(r"^[a-z]:", value, re.I)
        or any(p in ("", ".", "..") or _excluded(p) for p in parts)
        or _excluded_relative(parts)
    ):
        raise SourceGraphError("Excluded or traversing source selection.", 403)
    return value


def _scope(value: object) -> Path:
    if (
        os.name != "posix"
        or not hasattr(os, "O_NOFOLLOW")
        or os.open not in os.supports_dir_fd
    ):
        raise SourceGraphError(
            "Safe source access is unavailable on this platform; "
            "Windows access is not qualified.",
            501,
        )
    if not isinstance(value, str) or not value or "\0" in value:
        raise SourceGraphError(
            "repo_scope must be an exact canonical absolute project directory."
        )
    root = Path(value)
    if not root.is_absolute() or str(root) != value or len(root.parts) < 3:
        raise SourceGraphError(
            "repo_scope must be an exact canonical absolute project directory."
        )
    try:
        if root.resolve(strict=True) != root:
            raise SourceGraphError(
                "Repository aliases and symbolic links are excluded.", 403
            )
        with _directory(root) as fd:
            if not any(_exists_at(fd, marker) for marker in _PROJECT_MARKERS):
                raise SourceGraphError(
                    "Select a project root with a repository or project manifest.", 403
                )
    except OSError:
        raise SourceGraphError("Repository directory is unavailable.", 404) from None
    return root


class _directory:
    """Open each absolute directory component without following links."""

    def __init__(self, path: Path):
        self.path, self.fd = path, None

    def __enter__(self):
        fd = os.open("/", os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        try:
            for part in self.path.parts[1:]:
                child = os.open(
                    part, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=fd
                )
                os.close(fd)
                fd = child
        except BaseException:
            os.close(fd)
            raise
        self.fd = fd
        return fd

    def __exit__(self, *_):
        os.close(self.fd)


def _exists_at(fd: int, name: str) -> bool:
    try:
        item = os.stat(name, dir_fd=fd, follow_symlinks=False)
        return stat.S_ISREG(item.st_mode) or stat.S_ISDIR(item.st_mode)
    except FileNotFoundError:
        return False


def _stat_key(item: os.stat_result) -> list[int]:
    return [
        item.st_dev,
        item.st_ino,
        item.st_size,
        item.st_mtime_ns,
        item.st_ctime_ns,
        item.st_mode,
    ]


def _is_large_cpp_include_source(source: dict) -> bool:
    return (
        source.get("status") == "byte-limit"
        and source.get("ast_limited") is True
        and source.get("language") in _LARGE_CPP_INCLUDE_LANGUAGES
        and type(source.get("bytes")) is int
        and MAX_SOURCE_BYTES < source["bytes"] <= MAX_LARGE_CPP_INCLUDE_BYTES
    )


def _source_byte_limit(source: dict) -> int:
    return (
        MAX_LARGE_CPP_INCLUDE_BYTES
        if _is_large_cpp_include_source(source)
        else MAX_SOURCE_BYTES
    )


def _read_source_fd(source_fd, expected, read, max_bytes: int = MAX_SOURCE_BYTES):
    before = os.fstat(source_fd)
    if not stat.S_ISREG(before.st_mode):
        raise SourceGraphError("Source is not a regular file.", 403)
    if not read:
        return None, _stat_key(before)
    if before.st_size > max_bytes:
        raise SourceGraphError("Source exceeds the excerpt size limit.", 413)
    chunks, size = [], 0
    while True:
        chunk = os.read(source_fd, min(65536, max_bytes + 1 - size))
        if not chunk:
            break
        chunks.append(chunk)
        size += len(chunk)
        if size > max_bytes:
            raise SourceGraphError("Source exceeds the excerpt size limit.", 413)
    data = b"".join(chunks)
    after = os.fstat(source_fd)
    if _stat_key(before) != _stat_key(after) or len(data) != after.st_size:
        raise SourceGraphError("Source changed while reading; analyse again.", 409)
    if b"\0" in data:
        raise SourceGraphError("Binary source is excluded.", 403)
    if expected is not None and hashlib.sha256(data).hexdigest() != expected:
        raise SourceGraphError("Source hash changed; analyse again.", 409)
    return data, _stat_key(after)


def _source(
    root: Path,
    relative: str,
    expected: str | None = None,
    read: bool = True,
    max_bytes: int = MAX_SOURCE_BYTES,
):
    relative = _relative(relative)
    try:
        with _directory(root) as root_fd:
            fd = os.dup(root_fd)
            try:
                for part in relative.split("/")[:-1]:
                    child = os.open(
                        part, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=fd
                    )
                    os.close(fd)
                    fd = child
                source_fd = os.open(
                    relative.split("/")[-1],
                    os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK,
                    dir_fd=fd,
                )
                try:
                    return _read_source_fd(source_fd, expected, read, max_bytes)
                finally:
                    os.close(source_fd)
            finally:
                os.close(fd)
    except OSError:
        raise SourceGraphError(
            "Source is unavailable or a path component is a symbolic link.", 409
        ) from None


def _lock(root: Path):
    with _LOCK_GUARD:
        return _SCOPE_LOCKS.setdefault(str(root), threading.RLock())


def _cache_name(root: Path, selection: str) -> str:
    return (
        hashlib.sha256(json.dumps([str(root), selection]).encode()).hexdigest()
        + ".json"
    )


def _cache_directory(create: bool = False):
    # This is application-owned generated data; the target repository is untouched.
    if create:
        fd = os.open("/", os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        try:
            for part in CACHE_DIR.parts[1:]:
                try:
                    child = os.open(
                        part, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=fd
                    )
                except FileNotFoundError:
                    try:
                        os.mkdir(part, mode=0o700, dir_fd=fd)
                    except FileExistsError:
                        pass
                    child = os.open(
                        part, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=fd
                    )
                os.close(fd)
                fd = child
            if os.fstat(fd).st_uid != os.getuid() or os.fstat(fd).st_mode & 0o077:
                raise SourceGraphError(
                    "Project graph cache must be private to its owner.", 503
                )
        finally:
            os.close(fd)
    return _directory(CACHE_DIR)


def _cache_stat_identity(item: os.stat_result) -> tuple[int, ...]:
    return (
        item.st_dev,
        item.st_ino,
        item.st_size,
        item.st_mtime_ns,
        item.st_ctime_ns,
        item.st_mode,
        item.st_uid,
        item.st_gid,
        item.st_nlink,
    )


def _cache_directory_identity(item: os.stat_result) -> tuple[int, ...]:
    return (item.st_dev, item.st_ino, item.st_mode, item.st_uid, item.st_gid)


def _cache_private_regular(item: os.stat_result) -> bool:
    return (
        stat.S_ISREG(item.st_mode)
        and item.st_size <= MAX_CACHE_BYTES
        and item.st_uid == os.getuid()
        and item.st_mode & 0o077 == 0
        and item.st_nlink == 1
    )


def _cache_directory_private(item: os.stat_result) -> bool:
    return (
        stat.S_ISDIR(item.st_mode)
        and item.st_uid == os.getuid()
        and item.st_mode & 0o077 == 0
    )


def _cache_file_token(root: Path, selection: str):
    """Reopen and identify the named cache without trusting a prior descriptor."""
    try:
        with _cache_directory() as directory:
            directory_stat = os.fstat(directory)
            if not _cache_directory_private(directory_stat):
                return None
            name = _cache_name(root, selection)
            fd = os.open(
                name,
                os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK,
                dir_fd=directory,
            )
            try:
                item = os.fstat(fd)
                named = os.stat(name, dir_fd=directory, follow_symlinks=False)
                if not _cache_private_regular(item) or _cache_stat_identity(
                    item
                ) != _cache_stat_identity(named):
                    return None
                return (
                    _cache_directory_identity(directory_stat),
                    _cache_stat_identity(item),
                )
            finally:
                os.close(fd)
    except (OSError, SourceGraphError):
        return None


class _CachePublicationChanged(Exception):
    """A named cache changed during a descriptor-bound observation."""


def _read_record_snapshot(directory, name, fd):
    before = os.fstat(fd)
    if before.st_nlink == 0:
        raise _CachePublicationChanged()
    if not _cache_private_regular(before):
        return None, None
    with os.fdopen(os.dup(fd), "rb") as stream:
        data = stream.read(MAX_CACHE_BYTES + 1)
    after = os.fstat(fd)
    try:
        named = os.stat(name, dir_fd=directory, follow_symlinks=False)
    except FileNotFoundError:
        raise _CachePublicationChanged() from None
    identity = _cache_stat_identity(after)
    if (
        _cache_stat_identity(before) != identity
        or identity != _cache_stat_identity(named)
        or len(data) != after.st_size
    ):
        raise _CachePublicationChanged()
    if not _cache_private_regular(after):
        return None, None
    return json.loads(data), identity


def _load_record(root: Path, selection: str):
    """Load only a stable, private cache name and return its descriptor token."""
    try:
        with _cache_directory() as directory:
            directory_stat = os.fstat(directory)
            if not _cache_directory_private(directory_stat):
                return None, None
            name = _cache_name(root, selection)
            fd = os.open(
                name,
                os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK,
                dir_fd=directory,
            )
            try:
                value, identity = _read_record_snapshot(directory, name, fd)
                token = (_cache_directory_identity(directory_stat), identity)
            finally:
                os.close(fd)
        if (
            not isinstance(value, dict)
            or value.get("version") != 1
            or value.get("repo_scope") != str(root)
            or value.get("selection") != selection
            or not isinstance(value.get("graph"), dict)
            or value["graph"].get("repo_scope") != str(root)
            or value["graph"].get("selection") != selection
        ):
            return None, None
        if not isinstance(value.get("source_stats"), dict) or not isinstance(
            value.get("directory_stats"), dict
        ):
            return None, None
        _validate_graph(value["graph"], root, grouped=True)
        if _cache_file_token(root, selection) != token:
            raise _CachePublicationChanged()
        return value, token
    except (OSError, ValueError, KeyError, TypeError, RecursionError, SourceGraphError):
        return None, None


@dataclass
class _ReadOperationState:
    repo_scope: str
    owner: tuple[int, object | None]
    snapshots: dict[tuple[str, str], tuple[dict, tuple]]
    active: bool = True


def _operation_owner() -> tuple[int, object | None]:
    try:
        task = asyncio.current_task()
    except RuntimeError:
        task = None
    return threading.get_ident(), task


@contextlib.contextmanager
def read_operation(repo_scope: str):
    """Reuse validated graph snapshots only within one exact-root operation."""
    if (
        not isinstance(repo_scope, str)
        or not repo_scope
        or "\0" in repo_scope
        or not Path(repo_scope).is_absolute()
        or str(Path(repo_scope)) != repo_scope
        or ".." in Path(repo_scope).parts
    ):
        raise SourceGraphError(
            "repo_scope must be an exact canonical absolute project directory."
        )
    state = _ReadOperationState(repo_scope, _operation_owner(), {})
    token = _READ_OPERATION.set(state)
    try:
        yield
    finally:
        state.active = False
        state.snapshots.clear()
        _READ_OPERATION.reset(token)


def _current_read_operation(root: Path):
    state = _READ_OPERATION.get()
    if (
        isinstance(state, _ReadOperationState)
        and state.active
        and state.repo_scope == str(root)
        and state.owner == _operation_owner()
    ):
        return state
    return None


def _load(root: Path, selection: str):
    state = _current_read_operation(root)
    key = (str(root), selection)
    if state is not None:
        retained = state.snapshots.get(key)
        if retained is not None:
            cache, token = retained
            if _cache_file_token(root, selection) == token:
                return cache
            state.snapshots.pop(key, None)
    for attempt in range(2):
        try:
            cache, token = _load_record(root, selection)
            if cache is None and attempt:
                raise SourceGraphError(
                    "Graph cache changed during inspection; retry.", 409
                )
            break
        except _CachePublicationChanged:
            if attempt:
                raise SourceGraphError(
                    "Graph cache changed during inspection; retry.", 409
                ) from None
    if cache is not None and state is not None:
        state.snapshots[key] = (cache, token)
    if cache is not None:
        cache["_read_operation_cache_token"] = token
    return cache


def _cache_token_matches(root: Path, selection: str, cache: dict) -> bool:
    return _cache_file_token(root, selection) == cache.get(
        "_read_operation_cache_token"
    )


def _save(root: Path, selection: str, value: dict):
    data = json.dumps(value, ensure_ascii=False, separators=(",", ":")).encode()
    if len(data) > MAX_CACHE_BYTES:
        raise SourceGraphError("Generated graph exceeds the cache size limit.", 413)
    temporary = f".{_cache_name(root, selection)}.{uuid.uuid4().hex}.tmp"
    try:
        with _cache_directory(create=True) as directory:
            fd = os.open(
                temporary,
                os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW,
                0o600,
                dir_fd=directory,
            )
            try:
                with os.fdopen(fd, "wb") as stream:
                    stream.write(data)
                    stream.flush()
                    os.fsync(stream.fileno())
                os.replace(
                    temporary,
                    _cache_name(root, selection),
                    src_dir_fd=directory,
                    dst_dir_fd=directory,
                )
                os.fsync(directory)
            finally:
                try:
                    os.unlink(temporary, dir_fd=directory)
                except FileNotFoundError:
                    pass
    except OSError:
        raise SourceGraphError(
            "Unable to publish the project graph cache; previous cache retained.", 503
        ) from None


def _engine_file_digest(path: Path) -> bytes:
    maximum = 4 * 1024 * 1024
    with _directory(path.parent) as directory:
        fd = os.open(
            path.name,
            os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK,
            dir_fd=directory,
        )
        with os.fdopen(fd, "rb") as stream:
            before = os.fstat(stream.fileno())
            if not stat.S_ISREG(before.st_mode) or before.st_size > maximum:
                raise OSError("invalid engine input")
            data = stream.read(maximum + 1)
            after = os.fstat(stream.fileno())
            named = os.stat(path.name, dir_fd=directory, follow_symlinks=False)
            if (
                len(data) > maximum
                or len(data) != before.st_size
                or _stat_key(before) != _stat_key(after)
                or _stat_key(after) != _stat_key(named)
            ):
                raise OSError("engine input changed while reading")
    return hashlib.sha256(data).digest()


# A running producer must not stamp old code with the hash of a replacement.
try:
    _GRAPH_MODULE_DIGEST = (
        _engine_file_digest(MODULE_ROOT / "anisguard/core/source_graph.py")
        if os.name == "posix"
        and hasattr(os, "O_NOFOLLOW")
        and os.open in os.supports_dir_fd
        else None
    )
except OSError:
    _GRAPH_MODULE_DIGEST = None


def _engine_identity() -> str:
    try:
        producer = _GRAPH_PRODUCER_MODULE
        producer_digest = _engine_file_digest(producer)
        if producer_digest != _GRAPH_MODULE_DIGEST:
            raise OSError("different graph producer code")
        files = sorted(GRAPH_CLI.parent.glob("*.js"))
        if GRAPH_CLI not in files:
            raise OSError("missing CLI")
        result = hashlib.sha256()
        result.update(producer.name.encode())
        result.update(producer_digest)
        package_files = [
            GRAPH_CLI.parent.parent / name
            for name in ("package.json", "package-lock.json")
        ]
        for path in [*files, *(path for path in package_files if path.exists())]:
            result.update(path.name.encode())
            result.update(_engine_file_digest(path))
        return result.hexdigest()
    except OSError:
        raise SourceGraphError(
            "The bundled Source Lens graph engine is unavailable.", 503
        ) from None


def _collect_process_output(process, deadline):
    output, errors = bytearray(), bytearray()
    with selectors.DefaultSelector() as selector:
        selector.register(process.stdout, selectors.EVENT_READ, output)
        selector.register(process.stderr, selectors.EVENT_READ, errors)
        while selector.get_map():
            if time.monotonic() >= deadline:
                raise SourceGraphError(
                    "Source Lens analysis timed out; previous cache retained.", 504
                )
            for key, _ in selector.select(
                min(0.2, max(0, deadline - time.monotonic()))
            ):
                chunk = os.read(key.fileobj.fileno(), 65536)
                if not chunk:
                    selector.unregister(key.fileobj)
                    continue
                key.data.extend(chunk)
                if len(output) > MAX_OUTPUT_BYTES or len(errors) > 256 * 1024:
                    raise SourceGraphError(
                        "Source Lens exceeded its output limit; "
                        "previous cache retained.",
                        502,
                    )
        process.wait(timeout=max(0.001, deadline - time.monotonic()))
    return output


def _run_cli(root: Path, selection: str) -> dict:
    node = shutil.which("node")
    if not node:
        raise SourceGraphError("Source Lens needs the local Node.js runtime.", 503)
    try:
        process = subprocess.Popen(
            [node, str(GRAPH_CLI), "--workspace", str(root), "--path", selection],
            cwd=str(APP_ROOT),
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            shell=False,
            close_fds=True,
        )
    except OSError:
        raise SourceGraphError(
            "Unable to start the bundled Source Lens engine.", 503
        ) from None
    deadline = time.monotonic() + ANALYSIS_TIMEOUT
    try:
        output = _collect_process_output(process, deadline)
        if process.returncode:
            raise SourceGraphError(
                "Source Lens analysis failed; previous cache retained.", 502
            )
        value = json.loads(output)
        if not isinstance(value, dict):
            raise ValueError("graph object required")
        return value
    except (ValueError, UnicodeError, RecursionError):
        raise SourceGraphError(
            "Source Lens returned an invalid graph; previous cache retained.", 502
        ) from None
    except subprocess.TimeoutExpired:
        raise SourceGraphError(
            "Source Lens analysis timed out; previous cache retained.", 504
        ) from None
    finally:
        if process.poll() is None:
            process.kill()
        process.wait()
        process.stdout.close()
        process.stderr.close()


def _integer(value, minimum=1):
    return type(value) is int and minimum <= value <= 100_000_000


def _validate_graph(graph: dict, root: Path, grouped=False):
    try:
        return _validate_graph_fields(graph, root, grouped)
    except (
        KeyError,
        TypeError,
        AttributeError,
        ValueError,
        UnicodeError,
        RecursionError,
        SourceGraphError,
    ):
        raise SourceGraphError(
            "Source Lens returned an invalid or foreign graph; "
            "previous cache retained.",
            502,
        ) from None


def _invalid_graph():
    raise SourceGraphError(
        "Source Lens returned an invalid or foreign graph; previous cache retained.",
        502,
    )


def _validate_envelope(graph, root):
    if (
        graph.get("schema_version") != 1
        or graph.get("repo_scope") != str(root)
        or graph.get("status") not in {"ready", "partial"}
    ):
        _invalid_graph()
    if (
        not isinstance(graph.get("analysis"), dict)
        or graph["analysis"].get("runtime_verified") is not False
    ):
        _invalid_graph()
    for key, maximum in (
        ("nodes", 90000),
        ("edges", 92000),
        ("unresolved", 62000),
        ("http_clients", 32000),
        ("source_manifest", 4096),
    ):
        if (
            not isinstance(graph.get(key), list)
            or len(graph[key]) > maximum
            or any(not isinstance(x, dict) for x in graph[key])
        ):
            _invalid_graph()


def _validated_manifest(graph):
    manifest = {}
    selection = _selection(graph.get("selection"))
    for source in graph["source_manifest"]:
        relative = _relative(source.get("path"))
        if (
            selection != "."
            and relative != selection
            and not relative.startswith(selection + "/")
        ):
            _invalid_graph()
        sha = source.get("sha256")
        if (
            relative in manifest
            or not isinstance(sha, str)
            or (sha and not _HASH.fullmatch(sha))
            or type(source.get("bytes")) is not int
            or not 0 <= source["bytes"] <= 2**53 - 1
        ):
            _invalid_graph()
        if sha and source["bytes"] > _source_byte_limit(source):
            _invalid_graph()
        manifest[relative] = source

    return manifest


def _validate_evidence(where, manifest):
    # Exact membership in the already-validated manifest proves path safety.
    path = where.get("path")
    source = manifest.get(path) if isinstance(path, str) else None
    if (
        not source
        or not source["sha256"]
        or where.get("sha256") != source["sha256"]
        or not _integer(where.get("line"))
        or not _integer(where.get("end_line"))
        or where["end_line"] < where["line"]
    ):
        _invalid_graph()


def _validated_nodes(graph, manifest, grouped):
    nodes = {}
    for node in graph["nodes"]:
        ident = node.get("id")
        if (
            not isinstance(ident, str)
            or not ident
            or len(ident) > 1100
            or ident in nodes
            or not isinstance(node.get("label"), str)
        ):
            _invalid_graph()
        if node.get("kind") == "module" and grouped:
            if not ident.startswith("module:"):
                _invalid_graph()
        elif node.get("kind") in {"file", "symbol"}:
            row = manifest.get(node.get("path"))
            if grouped and node["kind"] == "file" and row and not row["sha256"]:
                if (
                    node.get("sha256") != ""
                    or node.get("source_available") is not False
                    or node.get("parsed") is not False
                ):
                    _invalid_graph()
            else:
                _validate_evidence(node, manifest)
        else:
            _invalid_graph()
        nodes[ident] = node
    return nodes


def _validate_parent_links(nodes, grouped):
    for node in nodes.values():
        kind, parent = node["kind"], nodes.get(node.get("parent"))
        if kind == "file":
            if node.get("file_id") != node["id"] or (
                grouped and (not parent or parent["kind"] != "module")
            ):
                _invalid_graph()
        elif kind == "symbol":
            file = nodes.get(node.get("file_id"))
            if (
                not file
                or file["kind"] != "file"
                or file["path"] != node["path"]
                or not parent
                or parent["kind"] not in {"file", "symbol"}
                or parent["path"] != node["path"]
                or parent["line"] > node["line"]
                or parent["end_line"] < node["end_line"]
            ):
                _invalid_graph()
        elif (
            kind == "module"
            and node.get("parent")
            and (not parent or parent["kind"] != "module")
        ):
            _invalid_graph()
        _validate_ancestry(node, nodes)


def _validate_ancestry(node, nodes):
    seen, current = set(), node
    while current and current.get("parent"):
        if current["id"] in seen or len(seen) >= 256:
            _invalid_graph()
        seen.add(current["id"])
        current = nodes.get(current["parent"])
        if not current:
            _invalid_graph()


def _validate_edges(graph, nodes, manifest):
    edge_ids = set()
    for edge in graph["edges"]:
        if (
            not isinstance(edge.get("id"), str)
            or edge["id"] in edge_ids
            or edge.get("source") not in nodes
            or edge.get("target") not in nodes
            or edge.get("kind") not in {"imports", "calls", "http", "references"}
            or edge.get("confidence") not in {"static", "candidate"}
            or not isinstance(edge.get("evidence"), list)
            or not edge["evidence"]
        ):
            _invalid_graph()
        edge_ids.add(edge["id"])
        for item in edge["evidence"]:
            if not isinstance(item, dict):
                _invalid_graph()
            _validate_evidence(item, manifest)


def _validate_owned_records(graph, nodes, manifest):
    for item in graph["unresolved"] + graph["http_clients"]:
        _validate_evidence(item, manifest)
        if (
            item.get("owner") not in nodes
            or nodes[item["owner"]].get("path") != item["path"]
        ):
            _invalid_graph()
    for item in graph["http_clients"]:
        if not isinstance(item.get("route"), str) or not isinstance(
            item.get("method"), str
        ):
            _invalid_graph()


def _validate_graph_fields(graph: dict, root: Path, grouped=False):
    _validate_envelope(graph, root)
    manifest = _validated_manifest(graph)
    nodes = _validated_nodes(graph, manifest, grouped)
    _validate_parent_links(nodes, grouped)
    _validate_edges(graph, nodes, manifest)
    _validate_owned_records(graph, nodes, manifest)
    _validate_application_records(graph, manifest)
    return manifest


def _validate_application_summary(record):
    if record.get("status") not in {"complete", "partial", "limited", "failed"}:
        _invalid_graph()
    for key in ("inspectedSteps", "parseErrors", "omittedFindings"):
        if type(record.get(key)) is not int or record[key] < 0:
            _invalid_graph()
    limits = record.get("limitations")
    if (
        not isinstance(limits, list)
        or len(limits) > 32
        or any(not isinstance(text, str) or len(text) > 1024 for text in limits)
    ):
        _invalid_graph()
    return record["path"]


def _valid_application_metadata(key, value):
    return (
        isinstance(key, str)
        and len(key) <= 64
        and type(value) in (str, int, bool, type(None))
        and (not isinstance(value, str) or len(value) <= 160)
    )


def _validate_application_finding(record):
    identity = record.get("id")
    if not isinstance(identity, str) or not re.fullmatch(r"rea:[a-f0-9]{24}", identity):
        _invalid_graph()
    if record.get("kind") not in {"import", "export", "signal", "declaration", "call"}:
        _invalid_graph()
    for key in ("name", "category", "mechanism", "value"):
        value = record.get(key)
        if value is None and key != "name":
            continue
        if not isinstance(value, str) or len(value) > 160:
            _invalid_graph()
    metadata = record.get("metadata", {})
    if (
        not isinstance(metadata, dict)
        or len(metadata) > 16
        or not all(
            _valid_application_metadata(key, value) for key, value in metadata.items()
        )
    ):
        _invalid_graph()
    return identity


def _validate_application_records(graph, manifest):
    """Bind optional REA projections to the same current source manifest."""
    for section, maximum, validate in (
        ("derived_packets", 10000, _validate_application_finding),
        ("application_analysis", 4096, _validate_application_summary),
    ):
        records = graph.get(section, [])
        if not isinstance(records, list) or len(records) > maximum:
            _invalid_graph()
        identities = set()
        for record in records:
            if not isinstance(record, dict):
                _invalid_graph()
            _validate_evidence(record, manifest)
            if record.get("engine") != "rea-static" or not re.fullmatch(
                r"[a-f0-9]{40}", str(record.get("pin", ""))
            ):
                _invalid_graph()
            identity = validate(record)
            if identity in identities:
                _invalid_graph()
            identities.add(identity)


def _walk_directory_snapshot(fd, relative, depth, selection, result, budget):
    if depth > 24 or budget[0] > 40000:
        raise SourceGraphError(
            "Project inventory exceeds the bounded snapshot limit.", 413
        )
    result[relative] = _stat_key(os.fstat(fd))
    with os.scandir(fd) as iterator:
        for entry in iterator:
            budget[0] += 1
            if budget[0] > 40000:
                raise SourceGraphError(
                    "Project inventory exceeds the bounded snapshot limit.", 413
                )
            if _excluded(entry.name) or (
                selection == "." and entry.name.lower() in _DEFAULT_OMIT
            ):
                continue
            if entry.is_dir(follow_symlinks=False):
                child = os.open(
                    entry.name,
                    os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW,
                    dir_fd=fd,
                )
                try:
                    _walk_directory_snapshot(
                        child,
                        entry.name if relative == "." else relative + "/" + entry.name,
                        depth + 1,
                        selection,
                        result,
                        budget,
                    )
                finally:
                    os.close(child)


def _directory_snapshot(root: Path, selection: str) -> dict:
    result = {}
    budget = [0]
    relative = "." if selection == "." else str(PurePosixPath(selection).parent)
    # Include ancestors so a selected tree cannot be silently renamed/replaced.
    result["."] = _directory_stat(root, ".")
    if selection != ".":
        with _directory(root.joinpath(*selection.split("/")[:-1])) as parent_fd:
            item = os.stat(
                selection.split("/")[-1], dir_fd=parent_fd, follow_symlinks=False
            )
            if not stat.S_ISDIR(item.st_mode):
                if not stat.S_ISREG(item.st_mode):
                    raise SourceGraphError(
                        "Source selection must be a regular file or directory.", 403
                    )
                if relative != ".":
                    result[relative] = _directory_stat(root, relative)
                return result
        relative = selection
    with _directory(
        root if relative == "." else root.joinpath(*relative.split("/"))
    ) as root_fd:
        try:
            _walk_directory_snapshot(root_fd, relative, 0, selection, result, budget)
        except OSError:
            raise SourceGraphError(
                "Project directory changed during analysis; analyse again.", 409
            ) from None
    return result


def _directory_stat(root: Path, relative: str):
    if relative == ".":
        target = root
    else:
        if (
            not isinstance(relative, str)
            or any(p in ("", ".", "..") or _excluded(p) for p in relative.split("/"))
            or "\\" in relative
        ):
            raise SourceGraphError("Invalid cached directory.", 502)
        target = root.joinpath(*relative.split("/"))
    try:
        with _directory(target) as fd:
            return _stat_key(os.fstat(fd))
    except OSError:
        raise SourceGraphError("Project directory changed.", 409) from None


_ANISGUARD_AREA_PREFIXES = (
    ("context_controller", ("context-controller", "Context Controller / Lab")),
    ("repository_library", ("repository-library", "Repository Library / Dossier")),
    ("source_lens", ("source-lens", "Source Lens / Decompiler")),
    (
        (
            "liaison",
            "agent_launch",
            "client_capability",
            "client_binding",
            "workflow_profiles",
            "plugin_context",
            "launch_readiness",
            "antigravity",
        ),
        ("agent-workflow", "Agent workflow / liaison"),
    ),
)
_ANISGUARD_AREA_NAMES = {
    name: area
    for names, area in (
        (
            (
                "context_flow.py",
                "anisguard/core/task_focus.py",
                "anisguard/core/developer_profile.py",
                "src/core/experimental_controller_dynamics.hpp",
            ),
            ("context-controller", "Context Controller / Lab"),
        ),
        (
            ("anisguard/platform/repository_onboarding.py",),
            ("repository-library", "Repository Library / Dossier"),
        ),
        (
            ("anisguard/core/source_graph.py",),
            ("source-lens", "Source Lens / Decompiler"),
        ),
        (
            (
                "anisguard/core/hela_graph.py",
                "anisguard/platform/groundedness_eval.py",
                "src/core/dense_semantic_clustering.hpp",
            ),
            ("cognitive-eval", "Cognitive Graph / Groundedness"),
        ),
        (("server.py", "server.ps1"), ("http-api", "HTTP / API")),
        (
            (
                "mcp_server.py",
                "gem-core.cpp",
                "gem-core.exe",
                "anisguard/platform/context_estimator.py",
                "anisguard/platform/runtime_resolver.py",
                "anisguard/platform/runtime_registration.py",
                "anisguard/core/storage_layout.py",
            ),
            ("retrieval-mcp", "Retrieval / MCP"),
        ),
        (
            (
                "memory_lifecycle.py",
                "anisguard/core/global_context.py",
                "working_set.py",
                "conversation_insights.py",
                "anisguard/core/compaction_pipeline.py",
                "anisguard/platform/client_context.py",
                "librarian.py",
                "compress_memory.py",
                "save_before_compaction.py",
            ),
            ("memory-continuity", "Memory / continuity"),
        ),
        (
            (
                "anisguard/platform/guided_journey.py",
                "desktop_diagnostics.py",
                "anisguard/platform/behavior_pack.py",
                "anisguard/platform/capability_activation.py",
                "anisguard/platform/programme_verification.py",
            ),
            ("agent-workflow", "Agent workflow / liaison"),
        ),
        (
            ("Makefile",),
            ("scripts-tooling", "Scripts & Verification"),
        ),
        (
            (
                "launcher.py",
                "anisguard/platform/deployment_transaction.py",
                "anisguard/platform/preference_transaction.py",
                "anisguard/core/backup_manager.py",
                "anisguard/platform/settings_state.py",
                "anisguard/platform/settings_optimizer.py",
                "anisguard/core/live_settings.py",
                "anisguard/platform/scheduler_transaction.py",
            ),
            ("installation-recovery", "Installation / recovery"),
        ),
    )
    for name in names
}


_ANISGUARD_PATH_PREFIXES = (
    (
        "ui/vendor/",
        ("interface/vendor", "Vendored Renderers", "interface", "Interface"),
    ),
    ("ui/", ("interface", "Interface", None, None)),
    (
        "scripts/linux/",
        ("installation-recovery", "Installation / recovery", None, None),
    ),
    (
        "scripts/windows/",
        ("installation-recovery", "Installation / recovery", None, None),
    ),
    ("scripts/", ("scripts-tooling", "Scripts & Verification", None, None)),
)


def _anisguard_area(path):
    for prefix, result in _ANISGUARD_PATH_PREFIXES:
        if path.startswith(prefix):
            return result
    name = PurePosixPath(path).name
    for prefix, area in _ANISGUARD_AREA_PREFIXES:
        if name.startswith(prefix):
            return *area, None, None
    if path in _ANISGUARD_AREA_NAMES:
        return *_ANISGUARD_AREA_NAMES[path], None, None
    if name in _ANISGUARD_AREA_NAMES:
        return *_ANISGUARD_AREA_NAMES[name], None, None
    if name.endswith((".sh", ".ps1", ".bat")):
        return "installation-recovery", "Installation / recovery", None, None
    if name.endswith((".hpp", ".py", ".js", ".json", ".toml")):
        return "contracts-config", "Contracts & Configuration", None, None
    return "remaining-code", "Remaining code", None, None


def _ensure_manifest_file_nodes(graph):
    observed = {node["path"] for node in graph["nodes"] if node["kind"] == "file"}
    for source in graph["source_manifest"]:
        if source["path"] not in observed:
            ident = "file:" + source["path"]
            graph["nodes"].append(
                {
                    "id": ident,
                    "file_id": ident,
                    "kind": "file",
                    "path": source["path"],
                    "label": PurePosixPath(source["path"]).name,
                    "language": source["language"],
                    "sha256": "",
                    "parsed": False,
                    "source_available": False,
                    "analysis_status": source.get("status", "not-parsed"),
                    "line": 1,
                    "end_line": 1,
                }
            )


def _directory_module_parent(path, module):
    directories = PurePosixPath(path).parts[:-1]
    parent = None
    for index, part in enumerate(directories):
        parent = module("/".join(directories[: index + 1]), part, parent)
    return parent or module(".", "Root files", grouping="synthetic")


def _module_groups(graph: dict, root: Path):
    _ensure_manifest_file_nodes(graph)
    modules = {}

    def module(path, label, parent=None, grouping=None):
        ident = "module:" + path
        if ident not in modules:
            modules[ident] = {
                "id": ident,
                "kind": "module",
                "label": label,
                "path": path,
                "grouping": grouping
                or ("curated" if root == APP_ROOT else "directory"),
            }
            if parent:
                modules[ident]["parent"] = parent
        return ident

    for node in graph["nodes"]:
        if node["kind"] != "file":
            continue
        path = node["path"]
        if root == APP_ROOT:
            group, label, parent_group, parent_label = _anisguard_area(path)
            parent_id = None
            if parent_group and parent_label:
                parent_id = module(parent_group, parent_label)
            node["parent"] = module(group, label, parent=parent_id)
        else:
            node["parent"] = _directory_module_parent(path, module)
    graph["nodes"] = list(modules.values()) + graph["nodes"]
    graph["analysis"]["module_grouping"] = (
        "curated AnisGuard areas; labels do not imply dependencies"
        if root == APP_ROOT
        else "source directory hierarchy"
    )


def _framework_route_objects(tree):
    constructors = set()
    framework_objects = set()
    for node in tree.body:
        if isinstance(node, ast.ImportFrom) and node.module in {"flask", "fastapi"}:
            constructors.update(
                alias.asname or alias.name
                for alias in node.names
                if alias.name in {"Flask", "FastAPI"}
            )
        elif (
            isinstance(node, (ast.Assign, ast.AnnAssign))
            and isinstance(node.value, ast.Call)
            and isinstance(node.value.func, ast.Name)
            and node.value.func.id in constructors
        ):
            targets = node.targets if isinstance(node, ast.Assign) else [node.target]
            framework_objects.update(
                target.id for target in targets if isinstance(target, ast.Name)
            )
    return framework_objects


def _decorator_route_methods(action, decorator):
    if action in {"get", "post", "put", "patch", "delete", "head", "options"}:
        return [action.upper()]
    if action != "route":
        return []
    keyword = next(
        (keyword.value for keyword in decorator.keywords if keyword.arg == "methods"),
        None,
    )
    if keyword is None:
        return ["GET"]
    if isinstance(keyword, (ast.List, ast.Tuple)) and all(
        isinstance(item, ast.Constant) and isinstance(item.value, str)
        for item in keyword.elts
    ):
        return [item.value.upper() for item in keyword.elts]
    return []


def _add_decorated_routes(function, framework_objects, owner_symbol, add):
    target = owner_symbol(function)
    for decorator in function.decorator_list:
        if (
            not isinstance(decorator, ast.Call)
            or not isinstance(decorator.func, ast.Attribute)
            or not decorator.args
            or not isinstance(decorator.func.value, ast.Name)
            or decorator.func.value.id not in framework_objects
        ):
            continue
        route = decorator.args[0]
        if not isinstance(route, ast.Constant) or not isinstance(route.value, str):
            continue
        for method in _decorator_route_methods(decorator.func.attr.lower(), decorator):
            add(route.value, method, target, decorator)


def _enclosing_class(node, parents):
    while node in parents:
        node = parents[node]
        if isinstance(node, ast.ClassDef):
            return node
    return None


def _dispatch_methods(function, klass):
    # Only actual do_METHOD entries or helpers directly called by them qualify.
    pattern = r"do_(GET|POST|PUT|PATCH|DELETE|HEAD|OPTIONS)"
    if re.fullmatch(pattern, function.name):
        return [function.name[3:]]
    methods = []
    for entry in klass.body:
        if isinstance(entry, (ast.FunctionDef, ast.AsyncFunctionDef)) and re.fullmatch(
            pattern, entry.name
        ):
            if any(
                isinstance(call, ast.Call)
                and isinstance(call.func, ast.Attribute)
                and isinstance(call.func.value, ast.Name)
                and call.func.value.id == "self"
                and call.func.attr == function.name
                for call in ast.walk(entry)
            ):
                methods.append(entry.name[3:])
    return methods


def _route_dictionaries(function):
    for assignment in ast.walk(function):
        if not isinstance(assignment, ast.Assign) or not isinstance(
            assignment.value, ast.Dict
        ):
            continue
        names = {
            target.id for target in assignment.targets if isinstance(target, ast.Name)
        }
        # Require an actual table lookup in this dispatch method.
        if any(
            isinstance(call, ast.Call)
            and isinstance(call.func, ast.Attribute)
            and call.func.attr == "get"
            and isinstance(call.func.value, ast.Name)
            and call.func.value.id in names
            and call.args
            and isinstance(call.args[0], ast.Name)
            for call in ast.walk(function)
        ):
            yield assignment.value


def _add_dispatch_routes(function, klass, owner_symbol, add):
    methods = _dispatch_methods(function, klass)
    for dictionary in _route_dictionaries(function):
        for key, value in zip(dictionary.keys, dictionary.values):
            if not isinstance(key, ast.Constant) or not isinstance(key.value, str):
                continue
            handler = (
                value.elts[0]
                if isinstance(value, (ast.Tuple, ast.List)) and value.elts
                else value
            )
            if (
                not isinstance(handler, ast.Attribute)
                or not isinstance(handler.value, ast.Name)
                or handler.value.id != "self"
            ):
                continue
            definitions = [
                item
                for item in klass.body
                if isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef))
                and item.name == handler.attr
            ]
            candidate = owner_symbol(definitions[0]) if len(definitions) == 1 else None
            for method in methods:
                add(key.value, method, candidate, key)


def _add_route_fact(routes, route_facts, path, sha, route, method, target, where):
    if (
        not target
        or not isinstance(route, str)
        or not route.startswith("/")
        or route.startswith("//")
        or "?" in route
        or "#" in route
        or "<" in route
        or "{" in route
    ):
        return
    fact = {
        "route": route,
        "method": method,
        "handler": target["id"],
        "evidence": {
            "path": path,
            "sha256": sha,
            "line": where.lineno,
            "end_line": where.end_lineno,
        },
    }
    route_facts.append(fact)
    routes.setdefault((route, method), []).append(fact)


def _python_route_facts(source, data, file_symbols, routes, route_facts):
    path, sha = source["path"], source["sha256"]
    try:
        tree = ast.parse(data, filename=path)
    except (SyntaxError, ValueError, RecursionError):
        return
    functions = [
        node
        for node in ast.walk(tree)
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
    ]
    parents = {
        child: parent
        for parent in ast.walk(tree)
        for child in ast.iter_child_nodes(parent)
    }
    framework_objects = _framework_route_objects(tree)

    def owner_symbol(function):
        # Decorated parsers may report the decorator or def line.
        candidates = [
            node
            for node in file_symbols.get(function.name, [])
            if node["line"] <= function.lineno <= node["end_line"]
        ]
        return candidates[0] if len(candidates) == 1 else None

    def add(route, method, target, where):
        _add_route_fact(routes, route_facts, path, sha, route, method, target, where)

    for function in functions:
        _add_decorated_routes(function, framework_objects, owner_symbol, add)
        klass = _enclosing_class(function, parents)
        if klass:
            _add_dispatch_routes(function, klass, owner_symbol, add)


def _collect_python_routes(graph, contents):
    symbols_by_file = {}
    for node in graph["nodes"]:
        if node["kind"] == "symbol":
            symbols_by_file.setdefault(node["path"], {}).setdefault(
                node["label"], []
            ).append(node)
    routes, route_facts = {}, []
    for source in graph["source_manifest"]:
        path = source["path"]
        if path.endswith(".py") and path in contents:
            _python_route_facts(
                source,
                contents[path],
                symbols_by_file.get(path, {}),
                routes,
                route_facts,
            )
    return routes, route_facts


def _http_links(graph: dict, contents: dict[str, bytes]):
    """Match actual fetch AST records to unique, local Python route AST facts."""
    routes, route_facts = _collect_python_routes(graph, contents)
    added, unmatched = 0, 0
    for client_index, client in enumerate(graph["http_clients"]):
        route, method = client["route"], client["method"].upper()
        # The CLI marks computed paths separately. Never convert a dynamic path,
        # absolute URL, or unknown method into a local HTTP relationship.
        if (
            not route.startswith("/")
            or route.startswith("//")
            or any(char in route for char in ("{", "}", "`"))
        ):
            matches = []
        else:
            parsed = urlsplit(route)
            matches = (
                routes.get((parsed.path, method), [])
                if not parsed.scheme and not parsed.netloc
                else []
            )
        unique = {
            (match["handler"], json.dumps(match["evidence"], sort_keys=True)): match
            for match in matches
        }
        if len(unique) == 1:
            match = next(iter(unique.values()))
            where = {key: client[key] for key in ("path", "sha256", "line", "end_line")}
            ident = hashlib.sha256(
                f"{client['owner']}:{match['handler']}:{method}:{route}:{client['line']}:{client_index}".encode()
            ).hexdigest()[:24]
            graph["edges"].append(
                {
                    "id": "http:" + ident,
                    "source": client["owner"],
                    "target": match["handler"],
                    "kind": "http",
                    "confidence": "static",
                    "label": f"{method} {urlsplit(route).path}",
                    "evidence": [where, match["evidence"]],
                }
            )
            added += 1
        else:
            unmatched += 1
            if len(graph["unresolved"]) < 32000:
                graph["unresolved"].append(
                    {
                        **{
                            key: client[key]
                            for key in ("path", "sha256", "line", "end_line", "owner")
                        },
                        "kind": "http",
                        "name": f"{method} {route}"[:200],
                        "reason": "ambiguous-local-handler"
                        if len(unique) > 1
                        else "no-unique-static-local-handler",
                    }
                )
    graph["analysis"]["http_adapter"] = {
        "route_facts": len(route_facts),
        "linked": added,
        "unresolved": unmatched,
        "qualification": (
            "static Python route AST and fetch AST; runtime dispatch not verified"
        ),
    }


def _freshness(root: Path, cache: dict) -> str:
    try:
        if cache.get("engine_id") != _engine_identity():
            return "engine_changed"
        for path, expected in cache["directory_stats"].items():
            if _directory_stat(root, path) != expected:
                return "source_changed"
        for path, expected in cache["source_stats"].items():
            if _source(root, path, read=False)[1] != expected:
                return "source_changed"
    except SourceGraphError as exc:
        return "engine_unavailable" if exc.http_status == 503 else "source_changed"
    return "current"


def _check_ranges(graph: dict, contents: dict[str, bytes]):
    lengths = {path: data.count(b"\n") + 1 for path, data in contents.items()}
    records = [
        node
        for node in graph["nodes"]
        if node["kind"] != "module" and node.get("sha256")
    ]
    records.extend(graph["unresolved"])
    records.extend(graph["http_clients"])
    records.extend(graph.get("derived_packets", []))
    records.extend(graph.get("application_analysis", []))
    for edge in graph["edges"]:
        records.extend(edge["evidence"])
    if any(item["end_line"] > lengths.get(item["path"], 0) for item in records):
        raise SourceGraphError(
            "Source Lens returned a source range outside the observed bytes.", 502
        )


def inspect_identity(repo_scope: str, selection: str = ".") -> dict:
    """Validate current graph identity without copying its entire relation body.

    Dossier readers already store the source-linked relations in their owned
    database. They need fresh identity evidence, not another full graph packet.
    The same cache validation and live source/engine checks still apply.
    """
    root, selection = _scope(repo_scope), _selection(selection)
    with _lock(root):
        base = {"schema_version": 1, "repo_scope": str(root), "selection": selection}
        for attempt in range(2):
            cache = _load(root, selection)
            if cache is None:
                if attempt:
                    raise SourceGraphError(
                        "Graph cache changed during inspection; retry.", 409
                    )
                return {**base, "status": "not_analyzed", "freshness": "not_analyzed"}
            graph = cache["graph"]
            freshness = _freshness(root, cache)
            if _cache_token_matches(root, selection, cache):
                return {
                    **base,
                    "graph_id": graph["graph_id"],
                    "status": graph["status"] if freshness == "current" else "stale",
                    "freshness": freshness,
                    "edge_count": len(graph["edges"]),
                    "derived_count": len(graph.get("derived_packets", [])),
                }
        raise SourceGraphError("Graph cache changed during inspection; retry.", 409)


def inspect(repo_scope: str, selection: str = ".") -> dict:
    """Return the cached graph and cheap freshness checks; never run analysis."""
    root, selection = _scope(repo_scope), _selection(selection)
    with _lock(root):
        for attempt in range(2):
            cache = _load(root, selection)
            if cache is None:
                if attempt:
                    raise SourceGraphError(
                        "Graph cache changed during inspection; retry.", 409
                    )
                return {
                    "schema_version": 1,
                    "repo_scope": str(root),
                    "selection": selection,
                    "status": "not_analyzed",
                    "freshness": "not_analyzed",
                }
            freshness = _freshness(root, cache)
            if not _cache_token_matches(root, selection, cache):
                continue
            graph = copy.deepcopy(cache["graph"])
            graph["freshness"] = freshness
            if freshness != "current":
                graph["cached_status"] = graph["status"]
                graph["status"] = "stale"
            return graph
        raise SourceGraphError("Graph cache changed during inspection; retry.", 409)


def _verify_publication_sources(
    root: Path,
    source_stats: dict[str, list[int]],
    contents: dict[str, bytes],
    manifest: dict[str, dict] | None = None,
) -> None:
    for path, expected in source_stats.items():
        expected_bytes = contents.get(path)
        limit = (
            _source_byte_limit(manifest[path])
            if manifest and path in manifest
            else MAX_SOURCE_BYTES
        )
        data, snapshot = _source(
            root, path, read=expected_bytes is not None, max_bytes=limit
        )
        if snapshot != expected or (
            expected_bytes is not None and data != expected_bytes
        ):
            raise SourceGraphError(
                "Source changed before graph publication; analyse again.", 409
            )


def analyze(repo_scope: str, selection: str = ".") -> dict:
    """Build a verified source snapshot, retaining the prior cache on failure."""
    if MODULE_ROOT != _GRAPH_PRODUCER_MODULE.parents[2]:
        raise SourceGraphError(
            "Build the graph through the AnisGuard application.", 503
        )
    root, selection = _scope(repo_scope), _selection(selection)
    with _lock(root), _CPU_SLOTS:
        engine_id = _engine_identity()
        if root == APP_ROOT:
            # The first cache creation must precede the application-root
            # snapshot; otherwise creating .codex itself would mark it stale.
            with _cache_directory(create=True):
                pass
        try:
            directories = _directory_snapshot(root, selection)
        except OSError:
            raise SourceGraphError(
                "Source selection is unavailable or contains a symbolic link.", 403
            ) from None
        graph = _run_cli(root, selection)
        if graph.get("selection") != selection:
            raise SourceGraphError("Source Lens returned a foreign selection.", 502)
        manifest = _validate_graph(graph, root)
        contents, source_stats = {}, {}
        for path, source in manifest.items():
            data, snapshot = _source(
                root,
                path,
                source["sha256"] or None,
                read=bool(source["sha256"]),
                max_bytes=_source_byte_limit(source),
            )
            if data is not None:
                if len(data) != source["bytes"]:
                    raise SourceGraphError(
                        "Source size changed during analysis; analyse again.", 409
                    )
                contents[path] = data
            source_stats[path] = snapshot
        _module_groups(graph, root)
        _http_links(graph, contents)
        _validate_graph(graph, root, grouped=True)
        _check_ranges(graph, contents)
        if (
            _engine_identity() != engine_id
            or _directory_snapshot(root, selection) != directories
        ):
            raise SourceGraphError(
                "Source or graph engine changed during analysis; analyse again.", 409
            )
        _verify_publication_sources(root, source_stats, contents, manifest)
        graph["generated_at"] = (
            datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")
        )
        identity = {
            "repo_scope": str(root),
            "selection": selection,
            "engine": engine_id,
            "sources": [
                (path, row["sha256"], source_stats[path])
                for path, row in sorted(manifest.items())
            ],
        }
        graph["graph_id"] = hashlib.sha256(
            json.dumps(identity, sort_keys=True).encode()
        ).hexdigest()
        graph["freshness"] = "current"
        graph["analysis"]["source_access"] = (
            "POSIX component opens without following links; "
            "source SHA checked from the same descriptor; Windows not qualified"
        )
        _save(
            root,
            selection,
            {
                "version": 1,
                "repo_scope": str(root),
                "selection": selection,
                "engine_id": engine_id,
                "source_stats": source_stats,
                "directory_stats": directories,
                "graph": graph,
            },
        )
        return graph


def read_source(
    repo_scope: str,
    relative_path: str,
    sha256: str,
    line: int = 1,
    selection: str = ".",
) -> dict:
    """Read at most 61 lines only from a cached, hash-allowlisted source file."""
    root, relative, selection = (
        _scope(repo_scope),
        _relative(relative_path),
        _selection(selection),
    )
    if not isinstance(sha256, str) or not _HASH.fullmatch(sha256) or not _integer(line):
        raise SourceGraphError("Use the analysed SHA-256 and a positive source line.")
    with _lock(root):
        cache = _load(root, selection)
        if cache is None:
            raise SourceGraphError("Analyse this project before opening source.", 409)
        source = next(
            (
                row
                for row in cache["graph"]["source_manifest"]
                if row["path"] == relative and row["sha256"] == sha256
            ),
            None,
        )
        if not source:
            raise SourceGraphError(
                "Source is outside this graph's hash-bound source manifest.", 403
            )
        data, _ = _source(root, relative, sha256, max_bytes=_source_byte_limit(source))
        try:
            lines = data.decode("utf-8").splitlines()
        except UnicodeError:
            raise SourceGraphError("Source is not valid UTF-8.", 415) from None
        if line > max(1, len(lines)):
            raise SourceGraphError("Source line is outside the analysed file.", 400)
        start = max(1, line - 20)
        end = min(len(lines), start + 60)
        # A single huge line is still bounded by the source byte ceiling.
        return {
            "repo_scope": str(root),
            "selection": selection,
            "path": relative,
            "sha256": sha256,
            "start_line": start,
            "end_line": end,
            "text": "\n".join(lines[start - 1 : end]),
        }


def _spatial_module_samples(nodes, selected):
    """Find two stable, hash-approved file samples under each requested module."""
    samples = {item["id"]: [] for item in selected if item["kind"] == "module"}
    if not samples:
        return samples
    files = sorted(
        (
            item
            for item in nodes.values()
            if item["kind"] == "file"
            and item.get("sha256")
            and item.get("source_available") is not False
        ),
        key=lambda item: item["path"],
    )
    for item in files:
        parent = item.get("parent")
        while parent:
            if parent in samples and len(samples[parent]) < 2:
                samples[parent].append(item)
            parent = nodes[parent].get("parent")
    return samples


def _spatial_passages(root, graph, selected, nodes):
    modules = _spatial_module_samples(nodes, selected)
    manifest = {row["path"]: row for row in graph["source_manifest"]}
    contents = {}
    remaining = _SPATIAL_MAX_READ_BYTES
    passages = []
    for item in selected:
        samples = []
        paths = []
        for sample in modules.get(item["id"], [item]):
            path = sample["path"]
            sha256 = sample.get("sha256")
            if not sha256 or sample.get("source_available") is False:
                continue
            if path not in contents:
                source = manifest[path]
                if source["bytes"] > remaining:
                    continue
                data, _ = _source(
                    root, path, sha256, max_bytes=_source_byte_limit(source)
                )
                if len(data) != source["bytes"]:
                    raise SourceGraphError("Source changed; refresh analysis.", 409)
                remaining -= len(data)
                try:
                    contents[path] = data.decode("utf-8").split("\n")
                except UnicodeDecodeError:
                    contents[path] = []
            lines = contents[path]
            start = sample["line"] - 1
            end = min(sample["end_line"], start + 24)
            snippet = "\n".join(line[:512] for line in lines[start:end])
            snippet = snippet.encode("utf-8")[:_SPATIAL_SAMPLE_BYTES].decode(
                "utf-8", errors="ignore"
            )
            snippet = "".join(
                char if char >= " " or char in "\t\n" else " " for char in snippet
            ).strip()
            if snippet:
                samples.append(snippet)
                paths.append(PurePosixPath(path).parts)
        if samples:
            passages.append((item["id"], "\n".join(samples), paths))
    return passages


def _spatial_native_groups(native_binary, passages):
    """Read local 64-D memberships and keep vectors private to this process."""
    try:
        result = subprocess.run(
            [str(native_binary), "memory-spatial-clusters"],
            input=json.dumps(
                [text for _, text, _ in passages], ensure_ascii=False
            ).encode("utf-8"),
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            timeout=_SPATIAL_TIMEOUT,
            check=True,
        )
        if len(result.stdout) > 128 * 1024:
            return None
        packet = json.loads(result.stdout)
        raw_clusters = packet["clusters"]
        if (
            packet["dimensions"] != 64
            or not isinstance(raw_clusters, list)
            or len(raw_clusters) > 12
        ):
            return None
        vectors = {}
        seen = set()
        clusters = []
        for cluster in raw_clusters:
            members = []
            for row in cluster["members"]:
                index, similarity, vector = (
                    row["index"],
                    row["similarity"],
                    row["vector"],
                )
                if (
                    type(index) is not int
                    or not 0 <= index < len(passages)
                    or index in seen
                    or type(similarity) not in (int, float)
                    or not -1.000001 <= similarity <= 1.000001
                    or not math.isfinite(similarity)
                    or not isinstance(vector, list)
                    or len(vector) != 64
                    or any(
                        type(value) not in (int, float)
                        or not -1.000001 <= value <= 1.000001
                        for value in vector
                    )
                ):
                    return None
                seen.add(index)
                node_id, _, paths = passages[index]
                vectors[node_id] = vector
                members.append(
                    {
                        "node_id": node_id,
                        "similarity": round(max(-1.0, min(1.0, similarity)), 4),
                        "sample_count": len(paths),
                    }
                )
            if not members:
                return None
            clusters.append({"id": len(clusters) + 1, "members": members})
        return clusters, vectors
    except subprocess.TimeoutExpired:
        raise SourceGraphError("The local 64-D engine timed out.", 504) from None
    except (
        OSError,
        subprocess.SubprocessError,
        ValueError,
        TypeError,
        KeyError,
        RecursionError,
    ):
        return None


def _spatial_path_distance(left, right):
    shared = 0
    for a, b in zip(left, right):
        if a != b:
            break
        shared += 1
    return len(left) + len(right) - 2 * shared


def _place_source_clusters(clusters, nodes):
    """Keep group positions and ancestry on the same selected source items."""
    max_side = math.ceil(math.sqrt(max(len(group["members"]) for group in clusters)))
    group_columns = min(3, math.ceil(math.sqrt(len(clusters))))
    placed = []
    lineages = {}
    for group_index, group in enumerate(clusters):
        members = group["members"]
        lead = max(members, key=lambda member: member["similarity"])
        group["label"] = (
            nodes[lead["node_id"]]["label"][:80] or f"Cluster {group['id']}"
        )
        columns = math.ceil(math.sqrt(len(members)))
        for member_index, member in enumerate(members):
            node_id = member["node_id"]
            origin_x = group_index % group_columns * (max_side + 1)
            origin_y = group_index // group_columns * (max_side + 1)
            member["x"] = (origin_x + member_index % columns) * 104
            member["y"] = (origin_y + member_index // columns) * 84
            placed.append((node_id, group["id"]))
            ancestors = {}
            current = node_id
            while current:
                ancestors[current] = len(ancestors)
                current = nodes[current].get("parent")
            lineages[node_id] = ancestors

    return placed, lineages


def _spatial_layout(clusters, nodes, vectors, sample_paths):
    """Link close source-tree and vector neighbours after placement."""
    placed, lineages = _place_source_clusters(clusters, nodes)
    edges = []
    for index, (source, group) in enumerate(placed):
        cosine_neighbours, tree_neighbours = [], []
        for target, other_group in placed[index + 1 :]:
            left, right = lineages[source], lineages[target]
            distance = min(
                (left[parent] + right[parent] for parent in left.keys() & right.keys()),
                default=3,
            )
            if distance > 2:
                distance = min(
                    _spatial_path_distance(left_path, right_path)
                    for left_path in sample_paths[source]
                    for right_path in sample_paths[target]
                )
            if distance <= 2:
                tree_neighbours.append((distance, target))
            if group == other_group:
                cosine = sum(a * b for a, b in zip(vectors[source], vectors[target]))
                if cosine >= 0.55:
                    cosine_neighbours.append((-cosine, target))
        for score, target in sorted(cosine_neighbours)[:2]:
            edges.append(
                {
                    "source": source,
                    "target": target,
                    "kind": "spatial_cosine",
                    "similarity": round(min(1.0, -score), 4),
                }
            )
        for distance, target in sorted(tree_neighbours)[:2]:
            edges.append(
                {
                    "source": source,
                    "target": target,
                    "kind": "topological",
                    "tree_distance": distance,
                }
            )
    return edges


def _validate_spatial_request(graph_id, node_ids):
    if not isinstance(graph_id, str) or not _HASH.fullmatch(graph_id):
        raise SourceGraphError("Use the saved source graph identity.")
    if (
        not isinstance(node_ids, list)
        or not 1 <= len(node_ids) <= _SPATIAL_MAX_NODES
        or any(
            not isinstance(item, str) or not 1 <= len(item) <= 1100 for item in node_ids
        )
        or len(set(node_ids)) != len(node_ids)
    ):
        raise SourceGraphError(f"Select 1–{_SPATIAL_MAX_NODES} unique source items.")


def spatial_clusters(
    repo_scope: str,
    selection: str,
    graph_id: str,
    node_ids: list[str],
    native_binary: Path | None,
) -> dict:
    """Group only explicitly selected items in a current, hash-bound source graph."""
    root, selection = _scope(repo_scope), _selection(selection)
    _validate_spatial_request(graph_id, node_ids)
    base = {
        "schema_version": 1,
        "repo_scope": str(root),
        "selection": selection,
        "graph_id": graph_id,
        "dimensions": 64,
        "requested_nodes": len(node_ids),
        "status": "unavailable",
    }
    if not _SPATIAL_SLOTS.acquire(blocking=False):
        return {**base, "reason": "Spatial clustering is busy. Try this view again."}
    try:
        with _lock(root):
            cache = _load(root, selection)
            if cache is None or cache["graph"].get("graph_id") != graph_id:
                raise SourceGraphError("The saved source map changed; reload it.", 409)
            graph = cache["graph"]
            nodes = {item["id"]: item for item in graph["nodes"]}
            if any(item not in nodes for item in node_ids):
                raise SourceGraphError(
                    "A selected item is outside this saved map.", 403
                )
            if _freshness(root, cache) != "current":
                raise SourceGraphError("The source is stale; refresh analysis.", 409)
            if native_binary is None or native_binary.is_symlink():
                return {**base, "reason": "The local 64-D engine is unavailable."}
            passages = _spatial_passages(
                root, graph, [nodes[item] for item in node_ids], nodes
            )
        if not passages:
            return {
                **base,
                "reason": "These items have no approved source excerpts for clustering.",
            }
        native = _spatial_native_groups(native_binary, passages)
        clusters, vectors = native if native is not None else ([], {})
        sample_paths = {item: paths for item, _, paths in passages}
        edges = (
            _spatial_layout(clusters, nodes, vectors, sample_paths) if clusters else []
        )
        with _lock(root):
            if _freshness(root, cache) != "current" or not _cache_token_matches(
                root, selection, cache
            ):
                raise SourceGraphError(
                    "The source map changed while clustering; refresh analysis.", 409
                )
        if native is None:
            return {
                **base,
                "reason": "The local 64-D engine could not finish grouping these items.",
            }
        if not clusters:
            return {
                **base,
                "reason": "The approved excerpts did not yield usable 64-D vectors.",
            }
        grouped = sum(len(cluster["members"]) for cluster in clusters)
        return {
            **base,
            "status": "available",
            "grouped_nodes": grouped,
            "unplaced_nodes": len(node_ids) - grouped,
            "clusters": clusters,
            "edges": edges,
        }
    finally:
        _SPATIAL_SLOTS.release()


_GITHUB_SLUG_RE = re.compile(
    r"^(?:https://github\.com/)?"
    r"(?P<owner>[A-Za-z0-9](?:[A-Za-z0-9-]{0,37}[A-Za-z0-9])?)/"
    r"(?P<repo>[A-Za-z0-9_.-]{1,100})/?$"
)
GITHUB_SANDBOX_CLONE_TIMEOUT_SECONDS = 60


def parse_public_github_repo(url_or_slug: str) -> tuple[str, str]:
    """Validate and extract (owner, repo) from a public GitHub URL or owner/repo slug."""
    raw = str(url_or_slug or "").strip()
    match = _GITHUB_SLUG_RE.fullmatch(raw)
    if not match:
        raise SourceGraphError(
            "Enter a public GitHub URL like https://github.com/owner/repository.", 400
        )
    owner = match.group("owner")
    repo = match.group("repo")
    if repo.lower().endswith(".git"):
        repo = repo[:-4]
    if not repo or repo in {".", ".."} or ".." in repo:
        raise SourceGraphError("Invalid GitHub repository name.", 400)
    return owner, repo


def github_sandbox_root() -> Path:
    """Return the isolated user-owned sandbox directory for read-only public repo clones."""
    state_override = os.environ.get("ANISGUARD_STATE_DIR", "").strip()
    if state_override:
        base = Path(state_override).expanduser().resolve()
    else:
        home = (
            Path(os.environ.get("ANISGUARD_USER_HOME", str(Path.home())))
            .expanduser()
            .resolve()
        )
        base = home / ".anisguard"
    root = base / "sandboxes"
    if base.is_symlink() or root.is_symlink():
        raise SourceGraphError("Refusing symlink for sandbox directory.", 400)
    return root


def _sandbox_target(url_or_slug: str) -> tuple[str, Path, Path]:
    owner, repo = parse_public_github_repo(url_or_slug)
    slug = f"{owner}/{repo}"
    root = github_sandbox_root()
    target = root / f"{owner}__{repo}"
    if target.parent != root or target.is_symlink():
        raise SourceGraphError("Sandbox path escaped its isolated directory.", 400)
    return slug, root, target


def preview_github_sandbox(url_or_slug: str) -> dict:
    """Return an explicit, read-only preview of a public GitHub sandbox clone."""
    slug, _, target = _sandbox_target(url_or_slug)
    return {
        "success": True,
        "action": "sandbox_preview",
        "repo_slug": slug,
        "https_url": f"https://github.com/{slug}.git",
        "sandbox_dir": str(target),
        "exists": target.exists(),
        "safeguards": [
            "Shallow read-only clone (--depth=1 --single-branch --no-tags)",
            f"Git hooks disabled (core.hooksPath={os.devnull})",
            "Symlinks, fsmonitor, and submodules disabled",
            "No repository scripts, installers, or build commands are executed",
        ],
    }


def remove_github_sandbox(url_or_slug: str) -> dict:
    """Remove an isolated public GitHub sandbox directory safely."""
    slug, root, target = _sandbox_target(url_or_slug)
    if target.is_symlink():
        raise SourceGraphError("Refusing to remove symlinked sandbox target.", 400)
    removed = False
    if target.exists():
        if target.resolve().parent != root.resolve():
            raise SourceGraphError("Sandbox target escaped isolated root.", 400)
        shutil.rmtree(target)
        removed = True
    return {
        "success": True,
        "action": "sandbox_remove",
        "repo_slug": slug,
        "sandbox_dir": str(target),
        "removed": removed,
    }


def _github_sandbox_clone_env(root: Path) -> dict[str, str]:
    clone_env = {
        "PATH": os.environ.get("PATH", ""),
        "HOME": str(root),
        "USERPROFILE": str(root),
        "GIT_TERMINAL_PROMPT": "0",
        "GIT_CONFIG_NOSYSTEM": "1",
    }
    for env_key in (
        "SYSTEMROOT",
        "COMSPEC",
        "TEMP",
        "TMP",
        "SSL_CERT_FILE",
        "SSL_CERT_DIR",
    ):
        if env_key in os.environ:
            clone_env[env_key] = os.environ[env_key]
    return clone_env


def clone_and_analyze_github_sandbox(url_or_slug: str) -> dict:
    """Shallow-clone a public GitHub repo into an isolated sandbox and build its Source Map."""
    slug, root, target = _sandbox_target(url_or_slug)
    git_bin = shutil.which("git")
    if not git_bin:
        raise SourceGraphError("git is not installed on PATH.", 503)
    root.mkdir(parents=True, exist_ok=True)
    try:
        os.chmod(root, 0o700)
    except OSError:
        # silent-fallback-allow: POSIX chmod optional on Windows filesystems
        pass
    if target.exists():
        if target.is_symlink() or target.resolve().parent != root.resolve():
            raise SourceGraphError("Sandbox target escaped isolated root.", 400)
        shutil.rmtree(target)
    https_url = f"https://github.com/{slug}.git"
    clone_env = _github_sandbox_clone_env(root)
    try:
        proc = subprocess.run(
            [
                git_bin,
                "clone",
                "--depth=1",
                "--single-branch",
                "--no-tags",
                "-c",
                f"core.hooksPath={os.devnull}",
                "-c",
                "core.symlinks=false",
                "-c",
                "core.fsmonitor=false",
                "-c",
                "submodule.recurse=false",
                "--",
                https_url,
                str(target),
            ],
            capture_output=True,
            text=True,
            timeout=GITHUB_SANDBOX_CLONE_TIMEOUT_SECONDS,
            env=clone_env,
            check=False,
        )
    except subprocess.TimeoutExpired as exc:
        if target.exists() and not target.is_symlink():
            shutil.rmtree(target, ignore_errors=True)
        raise SourceGraphError(
            "Cloning timed out after 60s. Choose a smaller repository.", 504
        ) from exc
    if proc.returncode != 0:
        if target.exists() and not target.is_symlink():
            shutil.rmtree(target, ignore_errors=True)
        detail = (proc.stderr or proc.stdout or "").strip().splitlines()
        reason = (
            detail[-1][:180] if detail else f"git exited with code {proc.returncode}"
        )
        raise SourceGraphError(f"Sandbox clone failed: {reason}", 502)
    report = analyze(str(target), ".")
    return {
        **report,
        "sandbox_dir": str(target),
        "repo_slug": slug,
        "https_url": https_url,
    }
