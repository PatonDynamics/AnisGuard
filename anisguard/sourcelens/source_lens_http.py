"""Scope the native console and component review operations for the local app."""

from __future__ import annotations

import atexit
import hashlib
import threading
from functools import partial
from pathlib import Path

import liaison
from anisguard.sourcelens import source_lens_reuse as reuse
from anisguard.sourcelens.source_lens_workbench import (
    SourceLensWorkbench,
    WorkbenchError,
    verify_export,
)

_WORKBENCHES: dict[Path, SourceLensWorkbench] = {}
_LOCK = threading.Lock()
_SESSION = ("session_id", "generation")
_OPERATIONS = {
    "availability": ((), ()),
    "preflight": (("path",), ()),
    "run_provider": (("path", "provider"), ("selector", "expected_sha256")),
    "current": ((), ()),
    "open": (("path",), ("expected_sha256", "symbol")),
    "status": (_SESSION, ()),
    "procedures": (_SESSION, ("offset", "limit", "query")),
    "strings": (_SESSION, ("offset", "limit", "query")),
    "segments": (_SESSION, ("offset", "limit", "query")),
    "function": (_SESSION + ("address",), ()),
    "xrefs": (_SESSION + ("address",), ()),
    "close": (_SESSION, ()),
    "preview_reuse": (("review",), ("analysis",)),
    "export_reuse": (("review", "preview_id"), ("analysis",)),
    "verify_export": (("review", "preview_id"), ("analysis", "bundle_sha256")),
}


def _request(params, eligible):
    if not isinstance(params, dict):
        raise ValueError("Expected a Source Lens JSON object")
    operation = params.get("operation")
    if not isinstance(operation, str) or operation not in _OPERATIONS:
        raise ValueError("Unsupported Source Lens operation")
    required, optional = _OPERATIONS[operation]
    fields = set(params) - {"operation", "repo_scope"}
    if not set(required) <= fields <= set(required + optional):
        raise ValueError("Invalid Source Lens request fields")
    requested = params.get("repo_scope")
    repo = None
    if operation in {"status", "close"}:
        # A valid session can still be stopped after its workspace is moved.
        with _LOCK:
            repo = next((root for root in _WORKBENCHES if str(root) == requested), None)
    if repo is None:
        repo = liaison._repo(requested)
        if requested != str(repo) or not eligible(str(repo)):
            raise ValueError("Choose an exact project workspace in AnisGuard.")
    if (
        operation == "open"
        and "symbol" in fields
        and not isinstance(params["symbol"], str)
    ):
        raise WorkbenchError("invalid_symbol", "Provide an exact ELF symbol string.")
    return operation, repo, {key: params[key] for key in fields}


def _open(repo, arguments, eligible):
    with _LOCK:
        for root, previous in tuple(_WORKBENCHES.items()):
            scope_current = previous.scope_current() and eligible(str(root))
            if not scope_current and previous.has_active_sessions():
                active = previous.active_session()
                if active is not None:
                    previous.close(active["session_id"], active["generation"])
                if previous.has_active_sessions():
                    raise WorkbenchError(
                        "engine_cleaning",
                        "Source Lens is cleaning up the workspace. Retry shortly.",
                        409,
                    )
            if not previous.has_active_sessions() and (
                root != repo or not scope_current
            ):
                previous.shutdown()
                del _WORKBENCHES[root]
        current = _WORKBENCHES.get(repo)
        if current is not None:
            return current.open(**arguments)
        if _WORKBENCHES:
            raise WorkbenchError(
                "engine_busy",
                "Close the artifact in the other Source Lens workspace first.",
                409,
            )
        current = SourceLensWorkbench(repo)
        result = current.open(**arguments)
        _WORKBENCHES[repo] = current
        return result


def _session(operation, repo, arguments):
    with _LOCK:
        current = _WORKBENCHES.get(repo)
    if current is None:
        raise WorkbenchError(
            "stale_session",
            "That Source Lens session has expired. Reopen the artifact.",
            404,
        )
    return getattr(current, operation)(**arguments)


def _current(repo):
    with _LOCK:
        workbench = _WORKBENCHES.get(repo)
    return {"session": workbench.active_session() if workbench is not None else None}


def _recovered(repo, selector):
    dossier = _session("function", repo, selector)
    if dossier.get("analysis_scope") == "selected_function":
        raise WorkbenchError(
            "analysis_scope",
            "Recovered pseudocode export requires a whole-artifact analysis session.",
            422,
        )
    coverage = dossier.get("coverage", {}).get("pseudocode", {})
    code = dossier.get("pseudocode")
    if not code or not coverage.get("available") or coverage.get("truncated"):
        raise ValueError(
            "Export requires the complete recovered pseudocode for this function."
        )
    if not dossier.get("evidence_id") or not dossier.get("artifact", {}).get("sha256"):
        raise ValueError(
            "This function has no verified artifact and evidence identity."
        )
    data = code.encode("utf-8")
    quality = dossier.get("pseudocode_quality")
    if (
        not isinstance(quality, dict)
        or quality.get("pseudocode_sha256") != hashlib.sha256(data).hexdigest()
    ):
        raise ValueError(
            "The pseudocode confidence report does not match the recovered bytes."
        )
    analysis = {
        key: dossier[key]
        for key in (
            "address",
            "name",
            "artifact",
            "engine",
            "evidence_id",
            "limitations",
            "pseudocode_quality",
        )
    }
    return analysis, data


def dispatch(params, *, eligible):
    try:
        operation, repo, arguments = _request(params, eligible)
        if operation in {"availability", "preflight", "run_provider"}:
            result = getattr(SourceLensWorkbench(repo), operation)(**arguments)
        elif operation == "current":
            result = _current(repo)
        elif operation == "open":
            result = _open(repo, arguments, eligible)
        elif operation in {"preview_reuse", "export_reuse", "verify_export"}:
            recovered = None
            if "analysis" in arguments:
                selector = arguments.pop("analysis")
                if not isinstance(selector, dict) or set(selector) != {
                    *_SESSION,
                    "address",
                }:
                    raise ValueError(
                        "Select an exact function from the current artifact."
                    )
                recovered = partial(_recovered, repo, selector)
            method = {
                "preview_reuse": reuse.preview_reuse,
                "export_reuse": reuse.apply_reuse,
                "verify_export": verify_export,
            }[operation]
            result = method(repo, **arguments, recovered=recovered)
        else:
            result = _session(operation, repo, arguments)
    except WorkbenchError as error:
        return {"success": False, "code": error.code, "error": str(error)}, error.status
    except (ValueError, OSError) as error:
        return {"success": False, "error": str(error)}, 400
    return {"success": True, "repo_scope": str(repo), "result": result}, 200


@atexit.register
def shutdown():
    with _LOCK:
        for current in _WORKBENCHES.values():
            current.shutdown()
        _WORKBENCHES.clear()
