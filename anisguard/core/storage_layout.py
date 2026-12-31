"""Process-owned AnisGuard state layout, independent of repository source identity.

ANISGUARD_STATE_ROOT is trusted host configuration captured at module import.
Requests cannot select it. Missing namespaces are never migrated or merged.
"""

from __future__ import annotations

import hashlib
import json
import os
import stat
import struct
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Any

_PROCESS_STATE_ROOT = os.environ.get("ANISGUARD_STATE_ROOT")
_ROOT_IDENTITIES: dict[Path, tuple[int, int]] = {}
CURATED_MEMORY_FILES = frozenset(
    {
        "core_memory.md",
        "project_genesis.md",
        "episodic_memory.md",
        "archival_memory.md",
        "project_patterns.md",
        "pattern_archive.md",
    }
)


class StorageLayoutError(ValueError):
    pass


def _unlinked(path: Path, *, directory: bool = False) -> None:
    current = Path(path.anchor)
    for part in path.parts[1:]:
        current /= part
        try:
            info = current.lstat()
        except FileNotFoundError:
            continue
        if stat.S_ISLNK(info.st_mode):
            raise StorageLayoutError(f"symlink in AnisGuard state root/path: {current}")
        if current != path and not stat.S_ISDIR(info.st_mode):
            raise StorageLayoutError("AnisGuard state root parent is not a directory")
        if current == path and directory and not stat.S_ISDIR(info.st_mode):
            raise StorageLayoutError("AnisGuard state root is not a directory")


@dataclass(frozen=True)
class StorageLayout:
    repo_scope: Path
    state_root: Path
    explicit: bool

    def check(self) -> None:
        if (
            not self.repo_scope.is_absolute()
            or not self.repo_scope.is_dir()
            or self.repo_scope.resolve() != self.repo_scope
            or self.repo_scope.is_symlink()
        ):
            raise StorageLayoutError(
                "Repository must be its existing canonical absolute directory"
            )
        _unlinked(self.state_root, directory=True)
        try:
            info = self.state_root.stat()
        except FileNotFoundError:
            if self.state_root in _ROOT_IDENTITIES:
                raise StorageLayoutError(
                    "AnisGuard state root identity changed"
                ) from None
        else:
            identity = (info.st_dev, info.st_ino)
            if _ROOT_IDENTITIES.setdefault(self.state_root, identity) != identity:
                raise StorageLayoutError("AnisGuard state root identity changed")
        if self.explicit:
            parent = self.state_root
            while not parent.exists():
                parent = parent.parent
            if (
                hasattr(os, "getuid")
                and hasattr(os, "geteuid")
                and parent.stat().st_uid != os.geteuid()
            ):
                raise StorageLayoutError(
                    "AnisGuard state root must have a process-owned directory ancestor"
                )

    def path(
        self, relative: str | os.PathLike[str] = ".agents", *, exists: bool = False
    ) -> Path:
        """Map a legacy .agents path into this process's fixed state root."""
        value = Path(relative)
        if value.is_absolute():
            target = value
        else:
            if not value.parts or value.parts[0] != ".agents" or ".." in value.parts:
                raise StorageLayoutError("Expected an AnisGuard .agents state path")
            target = self.state_root.joinpath(*value.parts[1:])
        if not target.is_relative_to(self.state_root) or ".." in target.parts:
            raise StorageLayoutError("State path escapes the process state root")
        self.check()
        _unlinked(target)
        if exists and not target.is_file():
            raise StorageLayoutError(
                "AnisGuard state record must be an existing regular file"
            )
        if target.is_file() and target.stat().st_nlink != 1:
            raise StorageLayoutError("AnisGuard state record must not be hard-linked")
        return target

    def read_bytes(self, relative: str | os.PathLike[str], maximum_bytes: int) -> bytes:
        """Bounded descriptor read; refuse links, special files and replacement."""
        if type(maximum_bytes) is not int or not 0 < maximum_bytes <= 8 * 1024 * 1024:
            raise StorageLayoutError("Invalid state-record read limit")
        path = self.path(relative, exists=True)
        fd = os.open(
            path,
            os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0),
        )
        try:
            before = os.fstat(fd)
            if not stat.S_ISREG(before.st_mode) or before.st_nlink != 1:
                raise StorageLayoutError(
                    "State record must be an unlinked regular file"
                )
            with os.fdopen(fd, "rb", closefd=False) as stream:
                content = stream.read(maximum_bytes + 1)
            after = os.fstat(fd)
            current = self.path(relative, exists=True).stat()

            def identity(info: os.stat_result) -> tuple[int, int, int, int, int]:
                return (
                    info.st_dev,
                    info.st_ino,
                    info.st_size,
                    info.st_mtime_ns,
                    info.st_ctime_ns,
                )

            if identity(before) != identity(after) or identity(after) != identity(
                current
            ):
                raise StorageLayoutError("State record changed while reading")
            return content
        finally:
            os.close(fd)

    def memory_reference(self, reference: str | os.PathLike[str]) -> Path:
        """Resolve curated memory from this checked layout, still guarding the file."""
        path = Path(reference)
        if not path.is_absolute():
            path = self.repo_scope / path
        path = Path(os.path.normpath(path))
        if (
            path.parent != self.state_root / "memory"
            or path.name not in CURATED_MEMORY_FILES
        ):
            raise StorageLayoutError(
                "Reference is not curated memory in the selected state root"
            )
        return self.path(path, exists=True)

    def metadata(self) -> dict[str, Any]:
        return {
            "schema_version": 1,
            "repo_scope": str(self.repo_scope),
            "state_root": str(self.state_root),
            "memory_root": str(self.state_root / "memory"),
            "configuration_source": "process_environment"
            if self.explicit
            else "repository_default",
        }


def storage_layout(repo_scope: str | os.PathLike[str]) -> StorageLayout:
    repo = Path(repo_scope)
    configured = _PROCESS_STATE_ROOT
    state = Path(configured) if configured is not None else repo / ".agents"
    if (
        not state.is_absolute()
        or (configured is not None and configured != str(state))
        or str(state) != str(state.resolve(strict=False))
        or (configured is not None and not configured)
    ):
        raise StorageLayoutError(
            "AnisGuard state root must be canonical, absolute and non-symlink"
        )
    if configured is not None and (state == repo or repo.is_relative_to(state)):
        raise StorageLayoutError(
            "AnisGuard state root must not contain repository source"
        )
    result = StorageLayout(repo, state, configured is not None)
    result.check()
    return result


def state_path(
    repo_scope: str | os.PathLike[str],
    relative: str | os.PathLike[str] = ".agents",
) -> Path:
    return storage_layout(repo_scope).path(relative)


def process_state_root_configured() -> bool:
    return _PROCESS_STATE_ROOT is not None


def memory_reference(
    repo_scope: str | os.PathLike[str], reference: str | os.PathLike[str]
) -> Path:
    """Validate exactly one declared memory surface; never widen source scope."""
    return storage_layout(repo_scope).memory_reference(reference)


PROJECT_GENESIS_MAX_BYTES = 8192


def read_project_genesis(repo_scope: str | os.PathLike[str]) -> dict[str, Any]:
    """Read the stable repository foundation without rotating or rewriting it.

    Genesis is separate from the three temporal repository tiers. A missing,
    oversized, linked or changing record is reported explicitly, never trimmed.
    """
    relative_path = ".agents/memory/project_genesis.md"
    result: dict[str, Any] = {
        "schema_version": 1,
        "repo_scope": str(repo_scope),
        "relative_path": relative_path,
        "automatic_rotation": False,
        "authority": "repository_reference",
    }
    try:
        layout = storage_layout(repo_scope)
        path = layout.path(relative_path)
        if not path.exists():
            return {**result, "status": "missing"}
        content = layout.read_bytes(relative_path, PROJECT_GENESIS_MAX_BYTES)
        if len(content) > PROJECT_GENESIS_MAX_BYTES:
            return {
                **result,
                "status": "unavailable",
                "reason": "foundation_exceeds_content_limit",
            }
        try:
            text = content.decode("utf-8")
        except UnicodeDecodeError:
            return {
                **result,
                "status": "unavailable",
                "reason": "foundation_invalid_utf8",
            }
        return {
            **result,
            "status": "available",
            "text": text,
            "sha256": hashlib.sha256(content).hexdigest(),
            "utf8_bytes": len(content),
        }
    except (StorageLayoutError, OSError) as error:
        return {
            **result,
            "status": "unavailable",
            "reason": "foundation_path_unavailable",
            "error_type": type(error).__name__,
        }


def _parse_linked_peer_entries(cfg: dict[str, Any]) -> list[tuple[str, str]]:
    raw_peers: list[tuple[str, str]] = []
    for entry in cfg.get("linked_workspaces", []) or []:
        if isinstance(entry, str):
            raw_peers.append((entry, "linked_read"))
        elif isinstance(entry, dict) and isinstance(entry.get("path"), str):
            raw_peers.append((entry["path"], str(entry.get("access", "linked_read"))))
    for entry in cfg.get("read_only_peer_repos", []) or []:
        if isinstance(entry, str):
            raw_peers.append((entry, "read_only"))
    return raw_peers


_SENSITIVE_SYSTEM_ROOTS = frozenset(
    {
        "/etc",
        "/proc",
        "/sys",
        "/dev",
        "/var",
        "/boot",
        "/root",
        "/bin",
        "/sbin",
        "/usr",
        "/lib",
        "/lib64",
        "/run",
        "/snap",
    }
)
_SENSITIVE_DOT_SEGMENTS = frozenset(
    {
        ".ssh",
        ".aws",
        ".gnupg",
        ".kube",
        ".config",
        ".docker",
        ".npm",
        ".pki",
        ".local",
        ".gemini",
        ".codex",
        ".anisguard",
        ".git",
    }
)


_GIT_TRACKED_CACHE: dict[tuple[str, int, int, str], bool] = {}
_GIT_TRACKED_CACHE_MAX = 256


def _resolve_gitdir_pointer(repo: Path, dot_git: Path) -> Path | None:
    try:
        raw = dot_git.read_text(encoding="utf-8", errors="replace").strip()
    except OSError:
        return None
    if not raw.startswith("gitdir:"):
        return None
    target = raw[7:].strip()
    if not target:
        return None
    git_dir = Path(target)
    if not git_dir.is_absolute():
        git_dir = (repo / git_dir).resolve()
    try:
        if git_dir.is_symlink() or not git_dir.is_dir():
            return None
    except OSError:
        return None
    return git_dir / "index"


def _resolve_git_index_path(repo: Path) -> tuple[bool, Path | None]:
    """Return (is_git_repo, index_path_or_none). None with is_git_repo=True means unsafe/unresolvable."""
    dot_git = repo / ".git"
    try:
        st = dot_git.lstat()
    except FileNotFoundError:
        return False, None
    except OSError:
        return True, None
    if stat.S_ISLNK(st.st_mode):
        return True, None
    if stat.S_ISDIR(st.st_mode):
        return True, dot_git / "index"
    if not stat.S_ISREG(st.st_mode) or st.st_size > 4096:
        return True, None
    return True, _resolve_gitdir_pointer(repo, dot_git)


def _read_git_varint(raw: bytes, pos: int) -> tuple[int, int]:
    if pos >= len(raw):
        raise ValueError("truncated varint")
    byte = raw[pos]
    pos += 1
    val = byte & 0x7F
    while byte & 0x80:
        if pos >= len(raw):
            raise ValueError("truncated varint")
        byte = raw[pos]
        pos += 1
        val = ((val + 1) << 7) | (byte & 0x7F)
    return val, pos


def _parse_git_index_entry(
    raw: bytes, pos: int, version: int, prev_path: bytes
) -> tuple[bytes, int] | None:
    if pos + 62 > len(raw):
        return None
    entry_start = pos
    flags = struct.unpack(">H", raw[pos + 60 : pos + 62])[0]
    pos += 62
    if version >= 3 and (flags & 0x4000):
        pos += 2
        if pos > len(raw):
            return None
    if version == 4:
        try:
            strip_len, pos = _read_git_varint(raw, pos)
        except ValueError:
            return None
        nul = raw.find(b"\x00", pos)
        if nul < 0 or strip_len > len(prev_path):
            return None
        prefix = prev_path[: len(prev_path) - strip_len] if strip_len else prev_path
        return prefix + raw[pos:nul], nul + 1
    nul = raw.find(b"\x00", pos)
    if nul < 0:
        return None
    entry_len = (nul - entry_start) + 1
    pad = (8 - (entry_len % 8)) % 8
    return raw[pos:nul], nul + 1 + pad


def _git_index_contains_path(raw: bytes, target_bytes: bytes) -> bool | None:
    """Parse git index v2/v3/v4 entries exactly; return None if version/format unsupported."""
    if len(raw) < 12 or raw[:4] != b"DIRC":
        return None
    version, count = struct.unpack(">II", raw[4:12])
    if version not in (2, 3, 4):
        return None
    pos = 12
    prev_path = b""
    for _ in range(count):
        step = _parse_git_index_entry(raw, pos, version, prev_path)
        if step is None:
            return None
        path_bytes, pos = step
        prev_path = path_bytes
        if path_bytes == target_bytes:
            return True
    return False


def _git_ls_files_tracked(repo: Path, rel_posix: str) -> bool:
    """Fail-closed fallback via `git ls-files --error-unmatch` for oversized/unusual indexes."""
    try:
        proc = subprocess.run(
            ["git", "-C", str(repo), "ls-files", "--error-unmatch", "--", rel_posix],
            capture_output=True,
            text=True,
            timeout=2.0,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return True
    if proc.returncode == 0:
        return True
    if proc.returncode == 1:
        return False
    return True


def _eval_git_index_tracked(
    repo: Path, index_path: Path, size: int, norm_rel: str
) -> bool:
    if size <= 12:
        return True
    if size > 32 * 1024 * 1024:
        return _git_ls_files_tracked(repo, norm_rel)
    try:
        raw = index_path.read_bytes()
    except OSError:
        return True
    parsed = _git_index_contains_path(raw, norm_rel.encode("utf-8"))
    return _git_ls_files_tracked(repo, norm_rel) if parsed is None else bool(parsed)


def _normalize_git_rel_posix(rel_posix: str) -> str:
    norm = rel_posix.replace("\\", "/")
    while norm.startswith("./"):
        norm = norm[2:]
    return norm.lstrip("/")


def is_git_tracked_relpath(repo: Path, rel_posix: str) -> bool:
    """Return True if rel_posix is tracked in git (fails closed when git index cannot be proven safe)."""
    if os.environ.get("ANISGUARD_ALLOW_TRACKED_PEER_CONFIG", "").strip() in {
        "1",
        "true",
        "yes",
    }:
        return False
    norm_rel = _normalize_git_rel_posix(rel_posix)
    is_git_repo, index_path = _resolve_git_index_path(repo)
    if not is_git_repo:
        return False
    if index_path is None:
        return True
    try:
        idx_st = index_path.lstat()
    except FileNotFoundError:
        return False
    except OSError:
        return True
    if stat.S_ISLNK(idx_st.st_mode) or not stat.S_ISREG(idx_st.st_mode):
        return True
    cache_key = (str(index_path), idx_st.st_mtime_ns, idx_st.st_size, norm_rel)
    cached = _GIT_TRACKED_CACHE.get(cache_key)
    if cached is not None:
        return cached
    result = _eval_git_index_tracked(repo, index_path, idx_st.st_size, norm_rel)
    if len(_GIT_TRACKED_CACHE) >= _GIT_TRACKED_CACHE_MAX:
        _GIT_TRACKED_CACHE.clear()
    _GIT_TRACKED_CACHE[cache_key] = result
    return result


def _is_sensitive_or_ancestor_dir(resolved: Path, repo: Path) -> bool:
    if resolved == resolved.parent or resolved == repo:
        return True
    try:
        if repo.is_relative_to(resolved):
            return True
    except ValueError:
        pass
    try:
        if resolved == Path.home().resolve():
            return True
    except RuntimeError:
        pass
    posix_lower = resolved.as_posix().lower()
    if any(
        posix_lower == root or posix_lower.startswith(root + "/")
        for root in _SENSITIVE_SYSTEM_ROOTS
    ):
        return True
    return any(part.lower() in _SENSITIVE_DOT_SEGMENTS for part in resolved.parts)


def is_safe_peer_workspace_dir(cand: Path, repo: Path) -> bool:
    """Reject symlinks, relative traversal, OS/credential dirs, and non-workspace targets."""
    if not cand.is_absolute() or ".." in cand.parts or cand.is_symlink():
        return False
    try:
        resolved = cand.resolve()
    except OSError:
        return False
    if resolved != cand or not resolved.is_dir():
        return False
    return not _is_sensitive_or_ancestor_dir(resolved, repo)


def read_linked_workspaces(repo_scope: str | os.PathLike[str]) -> dict[str, Any]:
    """Return explicitly configured linked sibling workspaces / read-only peers.

    Default startup recall stays scoped to the active repository so unrelated
    projects never waste tokens; declared linked suites (for example
    workspace-shield <-> peer-workstation) may intentionally query sibling contracts.
    """
    repo = Path(repo_scope).resolve()
    cfg_path = repo / ".agents" / "shield_config.json"
    peers: list[dict[str, Any]] = []
    seen: set[str] = set()
    if (
        cfg_path.is_file()
        and not cfg_path.is_symlink()
        and not is_git_tracked_relpath(repo, ".agents/shield_config.json")
    ):
        try:
            cfg = json.loads(cfg_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            cfg = {}
        raw_peers = _parse_linked_peer_entries(cfg if isinstance(cfg, dict) else {})
        for candidate_raw, access in raw_peers:
            cand = Path(candidate_raw)
            if not is_safe_peer_workspace_dir(cand, repo):
                continue
            key = str(cand)
            if key in seen:
                continue
            seen.add(key)
            peers.append(
                {
                    "name": cand.name,
                    "path": key,
                    "access": access,
                    "exists": cand.is_dir(),
                    "has_memory": (cand / ".agents" / "memory").is_dir(),
                }
            )
    return {
        "repo_scope": str(repo),
        "default_isolation": "active_repo_only",
        "linked_count": len(peers),
        "linked_workspaces": peers,
    }
