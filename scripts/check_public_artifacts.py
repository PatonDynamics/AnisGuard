#!/usr/bin/env python3
"""Verify release archives contain no private paths, state, or source forks."""

from __future__ import annotations

import argparse
import json
import os
import re
import stat
import sys
import tarfile
import zipfile
from collections.abc import Sequence
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_ARCHIVES = (ROOT / "AnisGuard-Windows.zip", ROOT / "AnisGuard-Linux.tar.gz")
ENV_PRIVATE_MARKERS_FILE = "ANISGUARD_PRIVATE_MARKERS_FILE"
MAX_MARKERS_FILE_BYTES = 1024 * 1024
FORBIDDEN_PATH_PARTS = {
    ".agents",
    ".codex",
    ".git",
    ".github",
    ".gitlab-ci.yml",
    ".vscode",
    "community",
    "lite",
    "node_modules",
    "test-results",
    "tests",
}
# Only these reviewed public skill files may cross the private .agents boundary.
PUBLIC_AGENT_FILES = frozenset(
    {
        "AnisGuard-Release/.agents/skills/clear-context/SKILL.md",
        "AnisGuard-Release/.agents/skills/clear-context/references/finite-context.md",
        "AnisGuard-Release/.agents/skills/clear-context/references/save-before-compaction.md",
        "AnisGuard-Release/.agents/skills/clear-context/references/UPSTREAM_LICENSE.txt",
        "AnisGuard-Release/.agents/skills/clear-context/agents/openai.yaml",
    }
)
# Keep tracked source free of personal strings; pass external markers via
# --markers-file or ANISGUARD_PRIVATE_MARKERS_FILE.
FORBIDDEN_TEXT: tuple[str, ...] = ()

ALLOWED_POSIX_HOME_USERS = frozenset({"user", "runner"})
ALLOWED_WINDOWS_HOME_USERS = frozenset(
    {"user", "username", "runner", "public", "default"}
)

_HOME_USERNAME = r"([A-Za-z0-9](?:[A-Za-z0-9._-]*[A-Za-z0-9_-])?)"
POSIX_HOME_RE = re.compile(rf"(?<![A-Za-z0-9_.-])/home/{_HOME_USERNAME}")
MACOS_HOME_RE = re.compile(rf"(?<![A-Za-z0-9_.-])/Users/{_HOME_USERNAME}")
WINDOWS_HOME_RE = re.compile(
    rf"(?<![A-Za-z0-9_.-])[A-Za-z]:(?:\\{{1,2}}|/)[Uu]sers(?:\\{{1,2}}|/){_HOME_USERNAME}"
)
WSL_WINDOWS_HOME_RE = re.compile(
    rf"(?<![A-Za-z0-9_.-])/mnt/[A-Za-z]/[Uu]sers/{_HOME_USERNAME}"
)
PRIVATE_KEY_RE = re.compile(r"-----BEGIN (?:[A-Z0-9 ]+ )?PRIVATE KEY-----")

TEXT_SUFFIXES = {
    ".bat",
    ".c",
    ".cjs",
    ".cpp",
    ".css",
    ".h",
    ".hpp",
    ".html",
    ".java",
    ".js",
    ".json",
    ".jsx",
    ".md",
    ".mjs",
    ".ps1",
    ".py",
    ".sh",
    ".svg",
    ".toml",
    ".ts",
    ".tsx",
    ".txt",
    ".vbs",
    ".xml",
    ".yaml",
    ".yml",
}


def _read_marker_file_text(path: Path) -> str:
    """Read a regular UTF-8 marker file without following symlinks."""
    resolved = path.expanduser()
    if resolved.is_symlink() or not resolved.exists() or not resolved.is_file():
        raise ValueError(
            f"Private markers file must be an existing regular file: {path}"
        )
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)
    try:
        fd = os.open(resolved, flags)
    except OSError as exc:
        raise ValueError(f"Cannot open private markers file {path}: {exc}") from exc
    with os.fdopen(fd, "rb") as handle:
        info = os.fstat(handle.fileno())
        if not stat.S_ISREG(info.st_mode):
            raise ValueError(f"Private markers file is not a regular file: {path}")
        raw = handle.read(MAX_MARKERS_FILE_BYTES + 1)
    if len(raw) > MAX_MARKERS_FILE_BYTES:
        raise ValueError(f"Private markers file exceeds 1 MiB limit: {path}")
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise ValueError(f"Private markers file is not valid UTF-8: {path}") from exc


def _extract_json_markers(data: object, source: Path) -> list[str]:
    if isinstance(data, list):
        items: object = data
    elif isinstance(data, dict) and "forbidden_markers" in data:
        items = data["forbidden_markers"]
    else:
        raise ValueError(
            f"Private markers JSON must be a list or contain 'forbidden_markers': {source}"
        )
    if not isinstance(items, list) or any(
        not isinstance(item, str) or not item.strip() for item in items
    ):
        raise ValueError(
            f"Private markers JSON entries must be non-empty strings: {source}"
        )
    return list(items)


def _parse_marker_text(raw: str, source: Path) -> tuple[str, ...]:
    stripped = raw.strip()
    is_json = source.suffix.lower() == ".json" or (
        stripped.startswith(("[", "{")) and stripped.endswith(("]", "}"))
    )
    if is_json:
        try:
            parsed: object = json.loads(stripped)
        except json.JSONDecodeError as exc:
            raise ValueError(
                f"Invalid private markers JSON in {source}: {exc}"
            ) from exc
        entries = _extract_json_markers(parsed, source)
    else:
        entries = [
            line.strip()
            for line in raw.splitlines()
            if line.strip() and not line.lstrip().startswith("#")
        ]
    seen: set[str] = set()
    unique: list[str] = []
    for entry in entries:
        key = entry.casefold()
        if key not in seen:
            seen.add(key)
            unique.append(entry)
    return tuple(unique)


def load_private_markers(
    markers_file: Path | str | None = None,
) -> tuple[str, ...]:
    """Load optional external private markers from CLI path or environment."""
    if markers_file is not None:
        raw_path = str(markers_file).strip()
        if not raw_path:
            raise ValueError("Private markers file path must not be empty.")
        target = Path(raw_path)
    else:
        env_value = os.environ.get(ENV_PRIVATE_MARKERS_FILE, "").strip()
        if not env_value:
            return ()
        target = Path(env_value)
    return _parse_marker_text(_read_marker_file_text(target), target)


def _find_personal_leaks(text: str) -> list[str]:
    """Detect generic personal home paths and private key headers."""
    leaks: list[str] = []
    seen: set[str] = set()
    checks: tuple[tuple[re.Pattern[str], frozenset[str], bool], ...] = (
        (POSIX_HOME_RE, ALLOWED_POSIX_HOME_USERS, False),
        (MACOS_HOME_RE, ALLOWED_POSIX_HOME_USERS, True),
        (WINDOWS_HOME_RE, ALLOWED_WINDOWS_HOME_USERS, True),
        (WSL_WINDOWS_HOME_RE, ALLOWED_WINDOWS_HOME_USERS, True),
    )
    for pattern, allowed, case_insensitive in checks:
        for match in pattern.finditer(text):
            username = match.group(1)
            normalized = username.lower() if case_insensitive else username
            if normalized in allowed:
                continue
            matched = match.group(0)
            if matched not in seen:
                seen.add(matched)
                leaks.append(matched)
    for match in PRIVATE_KEY_RE.finditer(text):
        matched = match.group(0)
        if matched not in seen:
            seen.add(matched)
            leaks.append(matched)
    return leaks


def _combined_markers(extra_markers: Sequence[str] | None) -> tuple[str, ...]:
    loaded = load_private_markers() if extra_markers is None else tuple(extra_markers)
    if not FORBIDDEN_TEXT:
        return loaded
    if not loaded:
        return FORBIDDEN_TEXT
    return tuple(dict.fromkeys((*FORBIDDEN_TEXT, *loaded)))


def _check_text_leaks(
    name: str,
    text: str,
    markers: Sequence[str],
    *,
    label: str = "contains private marker",
) -> list[str]:
    problems: list[str] = []
    lowered = text.lower()
    reported: set[str] = set()
    for marker in markers:
        needle = marker.lower()
        if needle and needle in lowered and needle not in reported:
            reported.add(needle)
            problems.append(f"{name}: {label} {marker!r}")
    for leak in _find_personal_leaks(text):
        leak_key = leak.lower()
        if leak_key not in reported:
            reported.add(leak_key)
            problems.append(f"{name}: {label} {leak!r}")
    return problems


def _is_unsafe_member_path(normalized_name: str, parts: set[str]) -> bool:
    drive_qualified = (
        len(normalized_name) >= 2
        and normalized_name[0].isascii()
        and normalized_name[0].isalpha()
        and normalized_name[1] == ":"
    )
    return normalized_name.startswith("/") or drive_qualified or ".." in parts


def check_member(
    name: str,
    payload: bytes,
    extra_markers: Sequence[str] | None = None,
) -> list[str]:
    problems: list[str] = []
    normalized_name = name.replace("\\", "/")
    parts = set(Path(normalized_name).parts)
    if _is_unsafe_member_path(normalized_name, parts):
        problems.append(f"{name}: unsafe archive member path")

    # Hidden folders hold local tool state, so none may ship unless reviewed.
    folders = normalized_name.split("/")[:-1]
    hidden = {part for part in folders if part.startswith(".") and part.strip(".")}
    forbidden = (parts & FORBIDDEN_PATH_PARTS) | hidden
    if name in PUBLIC_AGENT_FILES:
        forbidden.discard(".agents")
    if forbidden:
        problems.append(
            f"{name}: forbidden path component(s): {', '.join(sorted(forbidden))}"
        )

    markers = _combined_markers(extra_markers)
    problems.extend(
        _check_text_leaks(
            name,
            normalized_name,
            markers,
            label="archive path contains private marker",
        )
    )
    if Path(normalized_name).suffix.lower() in TEXT_SUFFIXES:
        text = payload.decode("utf-8", errors="replace")
        problems.extend(_check_text_leaks(name, text, markers))
    return problems


def inspect_zip(path: Path, extra_markers: Sequence[str] | None = None) -> list[str]:
    markers = load_private_markers() if extra_markers is None else tuple(extra_markers)
    problems: list[str] = []
    with zipfile.ZipFile(path) as archive:
        for info in archive.infolist():
            if not info.is_dir():
                problems.extend(
                    check_member(info.filename, archive.read(info), markers)
                )
    return problems


def inspect_tar(path: Path, extra_markers: Sequence[str] | None = None) -> list[str]:
    markers = load_private_markers() if extra_markers is None else tuple(extra_markers)
    problems: list[str] = []
    with tarfile.open(path, "r:gz") as archive:
        for info in archive.getmembers():
            if info.isfile():
                extracted = archive.extractfile(info)
                payload = extracted.read() if extracted is not None else b""
                problems.extend(check_member(info.name, payload, markers))
    return problems


def inspect_archives(
    paths: tuple[Path, ...],
    markers_file: Path | str | None = None,
    extra_markers: Sequence[str] | None = None,
) -> list[str]:
    if extra_markers is None:
        markers = load_private_markers(markers_file)
    else:
        markers = tuple(extra_markers)
    problems: list[str] = []
    for path in paths:
        if not path.is_file():
            problems.append(f"missing public artifact: {path.name}")
        elif path.suffix == ".zip":
            problems.extend(inspect_zip(path, markers))
        else:
            problems.extend(inspect_tar(path, markers))

    return problems


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archives", nargs="*", type=Path)
    parser.add_argument(
        "--markers-file",
        type=Path,
        default=None,
        help=(
            "optional external private markers file (one marker per line, JSON "
            f"list, or export redaction JSON; overrides {ENV_PRIVATE_MARKERS_FILE})"
        ),
    )
    args = parser.parse_args(argv)
    archives = tuple(path.resolve() for path in args.archives) or DEFAULT_ARCHIVES
    try:
        markers = load_private_markers(args.markers_file)
    except ValueError as exc:
        print(f"Public artifact privacy check failed: {exc}", file=sys.stderr)
        return 1
    problems = inspect_archives(archives, extra_markers=markers)
    if problems:
        print("Public artifact privacy check failed:")
        for problem in problems:
            print(f"  {problem}")
        return 1

    print(f"Public artifact privacy check passed for {len(archives)} archive(s).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
