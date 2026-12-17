"""Compatibility entry points for the canonical detector in :mod:`server`.

Keep legacy imports working without maintaining a second scanner or target
validator. Loading this shim alone does not import or start the HTTP backend;
accessing an existing export resolves its canonical implementation lazily.
"""

from importlib import import_module as _import_module

_EXPORTS = frozenset(
    {
        "PROJECT_MANIFEST_FILES",
        "EXCLUDED_DIR_NAMES",
        "SYSTEM_SKIP_NAMES",
        "_UNIX_SYSTEM_ROOTS",
        "_MIN_PATH_DEPTH",
        "_validate_manual_target",
        "ProjectScan",
        "detect_projects",
        "os",
        "time",
    }
)
__all__ = sorted(name for name in _EXPORTS if not name.startswith("_"))


def __getattr__(name):
    if name not in _EXPORTS:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    return getattr(_import_module("server"), name)


def __dir__():
    return sorted(set(globals()) | _EXPORTS)
