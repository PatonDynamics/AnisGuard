"""HTTP-facing saved task-guidance controls for the canonical repository.

This module only adapts the guarded repository configuration API. It does not
start the controller or claim that a running client has loaded a saved value.
"""

from __future__ import annotations

import hashlib
from pathlib import Path

MODES = (
    {"id": "off", "label": "Off"},
    {"id": "context", "label": "Reference only"},
    {"id": "linear", "label": "Linear"},
)
MODE_IDS = frozenset(item["id"] for item in MODES)


def _load_scopes():
    try:
        from anisguard.controller.context_controller_config import ConfigurationScopes
    except (ImportError, OSError) as exc:
        raise RuntimeError(
            "Saved task guidance is unavailable on this platform or package: "
            "the receipt-bound configuration module could not be loaded."
        ) from exc
    return ConfigurationScopes


def _scope(bound_repo: str | Path, requested_repo: str | None = None) -> Path:
    root = Path(bound_repo)
    if not root.is_absolute() or root.is_symlink() or root.resolve() != root:
        raise ValueError("The application repository binding is not canonical.")
    if not root.is_dir():
        raise ValueError("The application repository is unavailable.")
    if requested_repo is not None and requested_repo != str(root):
        raise ValueError("Task guidance is limited to the application repository.")
    return root


def _scopes(root: Path):
    return _load_scopes()(root)


def _current_hash(scopes) -> str | None:
    path = scopes.store / "current.json"
    try:
        if path.is_symlink() or not path.is_file():
            return None
        return hashlib.sha256(path.read_bytes()).hexdigest()
    except OSError:
        return None


def _report(scopes, root: Path, *, supported: bool = True) -> dict:
    mode = scopes.repository.get("task_guidance", "linear")
    if mode not in MODE_IDS:
        raise ValueError("Saved task-guidance value is invalid.")
    return {
        "supported": supported,
        "repo_scope": str(root),
        "scope": "repository_default",
        "mode": mode,
        "mode_origin": scopes.repository_task_guidance_origin,
        "modes": [dict(item) for item in MODES],
        "revision": scopes.repository_revision,
        "hash": _current_hash(scopes),
        "active_client_loaded": "unverified",
    }


def inspect(bound_repo: str | Path) -> dict:
    """Read only the control profile bound to the running application's root."""
    root = _scope(bound_repo)
    return _report(_scopes(root), root)


def dispatch(bound_repo: str | Path, request: dict) -> dict:
    """Inspect, preview, apply, or reverse one task-guidance value."""
    if not isinstance(request, dict):
        raise ValueError("Task-guidance request must be an object.")
    operation = request.get("op")
    allowed = {
        "repo_scope",
        "op",
        "mode",
        "preview_id",
        "acknowledgement",
        "receipt",
    }
    if set(request) - allowed:
        raise ValueError("Unknown task-guidance request field.")
    requested_scope = request.get("repo_scope")
    if not isinstance(requested_scope, str):
        raise ValueError("Exact application repository scope is required.")
    root = _scope(bound_repo, requested_scope)
    if not isinstance(operation, str) or operation not in {
        "preview",
        "apply",
        "rollback",
    }:
        raise ValueError("Choose preview, apply, or rollback.")

    handler = {
        "preview": _preview_guidance,
        "apply": _apply_guidance,
        "rollback": _rollback_guidance,
    }[operation]
    return handler(_scopes(root), root, request)


def _preview_guidance(scopes, root, request):
    mode = request.get("mode")
    if not isinstance(mode, str) or mode not in MODE_IDS:
        raise ValueError("Task guidance must be off, context, or linear.")
    if set(request) != {"repo_scope", "op", "mode"}:
        raise ValueError("Preview accepts only the repository and one mode.")
    before = scopes.repository.get("task_guidance", "linear")
    preview = scopes.preview_repository({"task_guidance": mode})
    return {
        "supported": True,
        "repo_scope": str(root),
        "scope": "repository_default",
        "mode": mode,
        "changes": [{"key": "task_guidance", "before": before, "after": mode}],
        "preview_id": preview["preview_id"],
        "acknowledgement": preview["preview_id"],
        "revision": scopes.repository_revision,
        "hash": _current_hash(scopes),
        "active_client_loaded": "unverified",
    }


def _apply_guidance(scopes, root, request):
    if set(request) != {
        "repo_scope",
        "op",
        "mode",
        "preview_id",
        "acknowledgement",
    }:
        raise ValueError(
            "Apply requires a mode and the exact preview id and acknowledgement."
        )
    mode = request.get("mode")
    if not isinstance(mode, str) or mode not in MODE_IDS:
        raise ValueError("Task guidance must be off, context, or linear.")
    preview_id = request.get("preview_id")
    acknowledgement = request.get("acknowledgement")
    if not isinstance(acknowledgement, str) or acknowledgement != preview_id:
        raise ValueError("Exact task-guidance preview acknowledgement required.")
    # Rebuild the exact preview from current disk state so it remains
    # verifiable across separate HTTP workers and application restarts.
    preview = scopes.preview_repository({"task_guidance": mode})
    if preview["preview_id"] != preview_id:
        raise ValueError(
            "Task-guidance preview changed; review the current state again."
        )
    result = scopes.apply_repository(preview, acknowledgement)
    fresh = _scopes(root)
    state = _report(fresh, root)
    return {
        **state,
        "status": result["status"],
        "receipt_id": result["receipt_id"],
        "receipt": {
            "receipt_id": result["receipt_id"],
            "post_sha256": result["post_sha256"],
        },
    }


def _rollback_guidance(scopes, root, request):
    if set(request) != {"repo_scope", "op", "receipt"}:
        raise ValueError("Rollback requires the receipt returned by apply.")
    receipt = request.get("receipt")
    if not isinstance(receipt, dict) or set(receipt) != {
        "receipt_id",
        "post_sha256",
    }:
        raise ValueError("Rollback receipt must contain receipt_id and post_sha256.")
    result = scopes.rollback_repository(receipt["receipt_id"], receipt["post_sha256"])
    fresh = _scopes(root)
    state = _report(fresh, root)
    return {**state, "status": result["status"], "receipt_id": result["receipt_id"]}


def unavailable(bound_repo: str | Path, reason: str) -> dict:
    """Return an explicit unsupported status without implying success."""
    root = Path(bound_repo)
    return {
        "supported": False,
        "repo_scope": str(root),
        "scope": "repository_default",
        "mode": None,
        "modes": [dict(item) for item in MODES],
        "revision": None,
        "hash": None,
        "active_client_loaded": "unverified",
        "reason": reason,
    }
