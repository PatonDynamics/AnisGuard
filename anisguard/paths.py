"""Canonical repository/runtime root resolution for the AnisGuard Python package."""

from __future__ import annotations

from pathlib import Path

# Resolves cleanly from source checkout, extracted release archives, /usr/local/lib/anisguard,
# and sealed runtime/releases/<id>/ closures without assuming the caller's cwd.
REPO_ROOT = Path(__file__).resolve().parent.parent


def repo_path(*parts: str) -> Path:
    return REPO_ROOT.joinpath(*parts)
