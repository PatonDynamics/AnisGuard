"""AnisGuard modular Python package.

Exports from ``anisguard.presence`` and ``anisguard.work_tree`` are resolved lazily
via ``__getattr__`` so importing submodules (such as ``anisguard.core`` or
``anisguard.controller``) inside sealed runtime closures never pulls in server-only
UI/work-tree dependencies or triggers circular imports.
"""

from __future__ import annotations

import importlib
from typing import Any

_PRESENCE_EXPORTS = frozenset(
    {
        "MAX_TRACKED_SESSIONS",
        "PRESENCE_LEASE_SECONDS",
        "get_presence",
        "update_presence",
    }
)
_WORK_TREE_EXPORTS = frozenset(
    {
        "_WORK_TREE_CONFIG_EXTENSIONS",
        "_WORK_TREE_FILE_BYTES",
        "_WORK_TREE_LINE_BYTES",
        "_WORK_TREE_RESPONSE_BYTES",
        "_bounded_display_read",
        "_build_work_tree",
        "_frontier_manifest_paths",
        "_work_tree_children",
        "_work_tree_entry",
        "_work_tree_file",
        "_work_tree_frontier",
        "_work_tree_graph",
        "_work_tree_links",
        "_work_tree_role",
        "_work_tree_slice",
        "_work_tree_source_allowed",
    }
)

__all__ = sorted(_PRESENCE_EXPORTS | _WORK_TREE_EXPORTS)


def __getattr__(name: str) -> Any:
    if name in _PRESENCE_EXPORTS:
        module = importlib.import_module("anisguard.presence")
        return getattr(module, name)
    if name in _WORK_TREE_EXPORTS:
        module = importlib.import_module("anisguard.work_tree")
        return getattr(module, name)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


def __dir__() -> list[str]:
    return sorted(set(globals()) | _PRESENCE_EXPORTS | _WORK_TREE_EXPORTS)
