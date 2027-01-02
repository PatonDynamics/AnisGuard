"""Canonical repository/runtime root resolution for the AnisGuard Python package."""

from __future__ import annotations

from pathlib import Path

# Resolves cleanly from source checkout, extracted release archives, /usr/local/lib/anisguard,
# and sealed runtime/releases/<id>/ closures without assuming the caller's cwd.
REPO_ROOT = Path(__file__).resolve().parent.parent

_SCRIPT_SUBDIRS: dict[str, tuple[str, str]] = {
    ".sh": ("scripts", "linux"),
    ".ps1": ("scripts", "windows"),
    ".bat": ("scripts", "windows"),
}


def repo_path(*parts: str) -> Path:
    return REPO_ROOT.joinpath(*parts)


def resolve_runtime_script(root: Path, name: str) -> Path:
    """Resolve a platform script in either a packaged/installed root or source scripts/{linux,windows}/."""
    direct = root / name
    if direct.exists() or "/" in name or "\\" in name:
        return direct
    sub = _SCRIPT_SUBDIRS.get(Path(name).suffix.lower())
    if sub is not None:
        nested = root.joinpath(*sub, name)
        if nested.exists():
            return nested
    return direct
