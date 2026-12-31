"""Shared repository-library mode enforcement for HTTP and MCP callers.

The library implementation is imported only when a library action is invoked;
this module stays independent of the HTTP server and native sidecar.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import importlib
import json
import os
import uuid
from pathlib import Path

from anisguard.core.storage_layout import process_state_root_configured, state_path
from anisguard.platform import deployment_transaction as files
from anisguard.platform import preference_transaction

MODES = ("off", "manual", "auto")
_RANK = {mode: index for index, mode in enumerate(MODES)}
_GLOBAL_KEY = "repository-library-mode"
_REPO_KEY = "repository_library_mode"


class LibraryControlsError(ValueError):
    def __init__(self, message: str, http_status: int = 400):
        super().__init__(message)
        self.http_status = http_status


def _require_supported_platform() -> None:
    if os.name != "posix":
        raise LibraryControlsError(
            "Repository library actions are unavailable on this platform.", 501
        )


def _unavailable_status(repo_scope) -> dict:
    reason = "The repository library requires POSIX file-descriptor APIs."
    return {
        "schema_version": 1,
        "repo_scope": str(repo_scope),
        "status": "unavailable",
        "supported": False,
        "reason": reason,
        "freshness": "unknown",
        "database_state": "unavailable",
        "library_path": None,
        "core_available": False,
        "global_mode": "unknown",
        "repo_mode": "unknown",
        "effective_mode": "unknown",
        "mode_source": "unavailable",
        "graph": {
            "state": "unavailable",
            "freshness": "unknown",
            "unknown_reason": reason,
        },
        "actions": {
            "can_query": False,
            "can_dossier": False,
            "can_preview_build": False,
            "can_apply_build": False,
            "can_list_database_backups": False,
            "can_restore_database": False,
            "can_configure": False,
        },
    }


def _now() -> str:
    return dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")


def _digest(raw: bytes | None) -> str | None:
    return hashlib.sha256(raw).hexdigest() if raw is not None else None


def _canonical_repo(repo_scope: str | os.PathLike[str]) -> Path:
    if not isinstance(repo_scope, (str, os.PathLike)) or not str(repo_scope).strip():
        raise LibraryControlsError("An exact repository directory is required.")
    requested = Path(repo_scope)
    if not requested.is_absolute():
        raise LibraryControlsError("repo_scope must be an absolute canonical path.")
    try:
        resolved = requested.resolve(strict=True)
    except OSError as exc:
        raise LibraryControlsError("repo_scope must be an existing directory.") from exc
    if not resolved.is_dir() or str(requested) != str(resolved):
        raise LibraryControlsError("repo_scope must be an exact canonical directory.")
    try:
        files.safe(resolved)
    except (ValueError, OSError) as exc:
        raise LibraryControlsError(str(exc), 409) from exc
    return resolved


def app_config_path() -> Path:
    if process_state_root_configured():
        return state_path(
            Path(os.environ.get("ANISGUARD_REPO_ROOT", Path.cwd())),
            ".agents/config.json",
        )
    user_root = os.path.abspath(
        os.environ.get("ANISGUARD_USER_HOME", os.path.expanduser("~"))
    )
    state_root = os.path.abspath(
        os.environ.get("ANISGUARD_STATE_DIR", os.path.join(user_root, ".anisguard"))
    )
    return Path(state_root) / "config.json"


def _repo_config_path(repo: Path) -> Path:
    return state_path(repo, ".agents/shield_config.json")


def _read_object(path: Path) -> tuple[dict, bytes | None, dict]:
    try:
        state, raw = files.snapshot(path)
        value = {} if raw is None else preference_transaction.parse(raw)
    except (ValueError, OSError) as exc:
        raise LibraryControlsError(f"Cannot safely read settings: {exc}", 409) from exc
    return value, raw, state


def _mode(value, key: str) -> str:
    mode = value.get(key, "off")
    if mode not in MODES:
        raise LibraryControlsError(f"{key} must be one of off, manual, or auto.", 409)
    return mode


def _mode_state(repo: Path) -> dict:
    global_config, global_raw, global_state = _read_object(app_config_path())
    repo_config, repo_raw, repo_state = _read_object(_repo_config_path(repo))
    global_mode = _mode(global_config, _GLOBAL_KEY)
    repo_mode = _mode(repo_config, _REPO_KEY)
    effective = min((global_mode, repo_mode), key=_RANK.__getitem__)
    source = "global_and_repository"
    if _RANK[global_mode] < _RANK[repo_mode]:
        source = "global"
    elif _RANK[repo_mode] < _RANK[global_mode]:
        source = "repository"
    return {
        "global_mode": global_mode,
        "repo_mode": repo_mode,
        "effective_mode": effective,
        "mode_source": source,
        "_global_sha256": global_state["sha256"],
        "_repo_sha256": repo_state["sha256"],
        "_global_bytes": global_raw,
        "_repo_bytes": repo_raw,
    }


def _core():
    try:
        return importlib.import_module("anisguard.core.repository_library")
    except ModuleNotFoundError as exc:
        if exc.name == "repository_library":
            return None
        raise


def inspect(repo_scope: str | os.PathLike[str]) -> dict:
    if os.name != "posix":
        return _unavailable_status(repo_scope)
    repo = _canonical_repo(repo_scope)
    modes = _mode_state(repo)
    core = _core()
    if core is None:
        result = {
            "schema_version": 1,
            "repo_scope": str(repo),
            "status": "unknown",
            "freshness": "unknown",
            "database_state": "unavailable",
            "library_path": str(state_path(repo, ".agents/library/repository.sqlite3")),
            "core_available": False,
        }
    else:
        result = core.inspect(str(repo))
        result["core_available"] = True
    result.update(
        {
            key: modes[key]
            for key in ("global_mode", "repo_mode", "effective_mode", "mode_source")
        }
    )
    result["supported"] = True
    enabled = _RANK[modes["effective_mode"]] >= _RANK["manual"]
    can_build = bool(result.get("can_build", False)) and enabled
    result["actions"] = {
        "can_query": enabled and core is not None,
        "can_dossier": enabled and core is not None,
        "can_preview_build": can_build,
        "can_apply_build": can_build,
        "can_list_database_backups": core is not None,
        "can_restore_database": (
            enabled
            and result.get("database_state") == "recognized"
            and not _is_read_only_scope_env()
        ),
        "can_configure": True,
    }
    return result


def _is_read_only_scope_env() -> bool:
    return any(
        os.environ.get(key, "").strip().lower() in {"1", "true", "yes", "on"}
        for key in ("ANISGUARD_OBSERVER_MODE", "ANISGUARD_CONNECTED_SCOPE_READ_ONLY")
    )


def _require_mode(repo: Path, minimum: str, action: str) -> dict:
    state = _mode_state(repo)
    if _RANK[state["effective_mode"]] < _RANK[minimum]:
        raise LibraryControlsError(
            f"Repository library {action} is disabled by effective mode "
            f"'{state['effective_mode']}'.",
            403,
        )
    return state


def source_scope_mode(repo_scope: str | os.PathLike[str]) -> dict:
    """Read settings on every platform without opening the POSIX-only library.

    Off must preserve legacy retrieval even where library actions are
    unsupported. Dispatch still enforces the platform boundary for Auto.
    """
    repo = _canonical_repo(repo_scope)
    modes = _mode_state(repo)
    return {
        "repo_scope": str(repo),
        "global_mode": modes["global_mode"],
        "repo_mode": modes["repo_mode"],
        "effective_mode": modes["effective_mode"],
        "mode_source": modes["mode_source"],
    }


def _preview_id(payload: dict) -> str:
    raw = json.dumps(
        payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False
    ).encode()
    return hashlib.sha256(raw).hexdigest()


def _encode_settings(value: dict) -> bytes:
    try:
        raw = (json.dumps(value, indent=4, allow_nan=False) + "\n").encode()
        preference_transaction.parse(raw)
        return raw
    except (ValueError, TypeError, RecursionError) as exc:
        raise LibraryControlsError(
            f"Updated settings are not valid bounded JSON: {exc}"
        ) from exc


def _receipt_dir(kind: str, repo: Path | None = None) -> Path:
    if kind == "global":
        return app_config_path().parent / "repository-library-control" / "receipts"
    if repo is None:
        raise LibraryControlsError("Repository is required for its mode receipt.")
    return state_path(repo, ".agents/repository-library-control/receipts")


def _receipt_path(kind: str, receipt_id: str, repo: Path | None = None) -> Path:
    if not isinstance(receipt_id, str) or not _is_uuid(receipt_id):
        raise LibraryControlsError("receipt_id must identify a recorded mode receipt.")
    return _receipt_dir(kind, repo) / f"{receipt_id}.json"


def _is_uuid(value: str) -> bool:
    try:
        return str(uuid.UUID(value)) == value
    except (ValueError, AttributeError):
        return False


def _target(kind: str, repo: Path | None) -> tuple[Path, str]:
    if kind == "global":
        return app_config_path(), _GLOBAL_KEY
    if repo is None:
        raise LibraryControlsError("Repository is required for its mode setting.")
    return _repo_config_path(repo), _REPO_KEY


def mode_preview(kind: str, mode: str, expected_mode: str, repo_scope=None) -> dict:
    _require_supported_platform()
    repo = _canonical_repo(repo_scope) if kind == "repository" else None
    if kind not in {"global", "repository"}:
        raise LibraryControlsError("Mode target must be global or repository.")
    if mode not in MODES or expected_mode not in MODES:
        raise LibraryControlsError("Mode must be one of off, manual, or auto.")
    path, key = _target(kind, repo)
    value, raw, state = _read_object(path)
    current = _mode(value, key)
    if current != expected_mode:
        raise LibraryControlsError(
            "Mode changed since it was reviewed; inspect and preview again.", 409
        )
    payload = {
        "schema_version": 1,
        "target": kind,
        "repo_scope": str(repo) if repo else None,
        "path": str(path),
        "key": key,
        "before_mode": current,
        "after_mode": mode,
        "before_sha256": state["sha256"],
        "after_sha256": state["sha256"] if mode == current else None,
        "action": "no_change" if mode == current else "set_mode",
    }
    if mode == current:
        pass
    elif raw is not None:
        updated = dict(value)
        updated[key] = mode
        after = _encode_settings(updated)
        payload["after_sha256"] = _digest(after)
    else:
        after = _encode_settings({key: mode})
        payload["after_sha256"] = _digest(after)
    payload["preview_id"] = _preview_id(payload)
    payload["requires_ack"] = True
    return payload


def _save_receipt(path: Path, receipt: dict) -> None:
    try:
        files.atomic(
            path, (json.dumps(receipt, indent=2, allow_nan=False) + "\n").encode()
        )
    except (ValueError, OSError) as exc:
        raise LibraryControlsError(
            f"Could not write mode recovery receipt: {exc}", 500
        ) from exc


def _read_receipt(path: Path) -> dict:
    try:
        _state, raw = files.snapshot(path)
        if raw is None:
            raise FileNotFoundError(path)
        return preference_transaction.parse(raw)
    except (OSError, ValueError) as exc:
        raise LibraryControlsError(
            f"Cannot safely read mode receipt: {exc}", 404
        ) from exc


def mode_apply(kind: str, preview: dict, preview_ack: str, repo_scope=None) -> dict:
    _require_supported_platform()
    repo = _canonical_repo(repo_scope) if kind == "repository" else None
    if not isinstance(preview, dict) or preview_ack != preview.get("preview_id"):
        raise LibraryControlsError(
            "Apply requires the exact reviewed preview acknowledgement."
        )
    fresh = mode_preview(
        kind, preview.get("after_mode"), preview.get("before_mode"), repo
    )
    if fresh["preview_id"] != preview.get("preview_id"):
        raise LibraryControlsError(
            "Mode settings changed since preview; nothing was applied.", 409
        )
    path, key = _target(kind, repo)
    if preview.get("action") == "no_change":
        return _unchanged_library_mode(kind, path, key, preview)
    if preview.get("action") != "set_mode":
        raise LibraryControlsError("Mode preview action is invalid.")
    with preference_transaction._locked(path):
        raw, state, after, after_hash = _library_mode_postimage(path, key, preview)
        receipt_id, receipt_path, receipt = _prepare_mode_receipt(
            kind, repo, path, key, raw, state, after_hash, preview
        )
        _publish_mode_postimage(
            path, state["mode"], preview, after, after_hash, receipt_path, receipt
        )
    return {
        "success": True,
        "mode": preview["after_mode"] if kind == "global" else None,
        "repo_mode": preview["after_mode"] if kind == "repository" else None,
        "receipt_id": receipt_id,
        "receipt_path": str(receipt_path),
        "config_sha256": after_hash,
    }


def _unchanged_library_mode(kind, path, key, preview):
    value, _raw, state = _read_object(path)
    if (
        state["sha256"] != preview["before_sha256"]
        or _mode(value, key) != preview["before_mode"]
    ):
        raise LibraryControlsError(
            "Mode settings changed since preview; nothing was applied.", 409
        )
    return {
        "success": True,
        "state": "no_change",
        "mode": preview["after_mode"] if kind == "global" else None,
        "repo_mode": preview["after_mode"] if kind == "repository" else None,
        "receipt_id": None,
        "receipt_path": None,
        "config_sha256": state["sha256"],
    }


def _library_mode_postimage(path, key, preview):
    value, raw, state = _read_object(path)
    if state["sha256"] != preview["before_sha256"]:
        raise LibraryControlsError(
            "Mode settings changed since preview; nothing was applied.", 409
        )
    if _mode(value, key) != preview["before_mode"]:
        raise LibraryControlsError(
            "Mode changed since preview; nothing was applied.", 409
        )
    updated = dict(value)
    updated[key] = preview["after_mode"]
    after = _encode_settings(updated)
    after_hash = _digest(after)
    if after_hash != preview["after_sha256"]:
        raise LibraryControlsError(
            "Mode preview bytes no longer match; nothing was applied.", 409
        )
    return raw, state, after, after_hash


def _prepare_mode_receipt(kind, repo, path, key, raw, state, after_hash, preview):
    receipt_id = str(uuid.uuid4())
    receipt_path = _receipt_path(kind, receipt_id, repo)
    preimage_path = receipt_path.with_suffix(".preimage") if raw is not None else None
    if preimage_path is not None:
        files.atomic(preimage_path, raw, state["mode"] or 0o600)
    receipt = {
        "schema_version": 1,
        "receipt_id": receipt_id,
        "target": kind,
        "repo_scope": str(repo) if repo else None,
        "path": str(path),
        "key": key,
        "before_exists": raw is not None,
        "before_preimage_path": str(preimage_path)
        if preimage_path is not None
        else None,
        "before_sha256": _digest(raw),
        "after_sha256": after_hash,
        "before_mode": preview["before_mode"],
        "after_mode": preview["after_mode"],
        "state": "prepared",
        "created_at": _now(),
    }
    try:
        _save_receipt(receipt_path, receipt)
    except Exception:
        if preimage_path is not None:
            _pre_state, _pre_raw = files.snapshot(preimage_path)
            if _digest(_pre_raw) == _digest(raw):
                preimage_path.unlink()
        raise
    return receipt_id, receipt_path, receipt


def _publish_mode_postimage(
    path, previous_mode, preview, after, after_hash, receipt_path, receipt
):
    def guard():
        _live_state, live_raw = files.snapshot(path)
        if _digest(live_raw) != preview["before_sha256"]:
            raise LibraryControlsError(
                "Mode settings changed before replacement; nothing was applied.",
                409,
            )

    try:
        files.atomic(path, after, previous_mode or 0o600, pre_replace=guard)
        _saved, saved_raw = files.snapshot(path)
        if _digest(saved_raw) != after_hash:
            raise LibraryControlsError(
                "Mode readback differs; recovery receipt retained.", 500
            )
        receipt["state"] = "applied"
        receipt["applied_at"] = _now()
        _save_receipt(receipt_path, receipt)
    except Exception as exc:
        # The prepared receipt contains the exact preimage and expected
        # post-hash, so a partial write remains recoverable.
        if isinstance(exc, LibraryControlsError):
            raise
        raise LibraryControlsError(
            f"Mode apply stopped; prepared recovery receipt "
            f"remains at {receipt_path}: {exc}",
            500,
        ) from exc


def mode_reverse_preview(kind: str, receipt_id: str, repo_scope=None) -> dict:
    _require_supported_platform()
    repo = _canonical_repo(repo_scope) if kind == "repository" else None
    receipt_path = _receipt_path(kind, receipt_id, repo)
    receipt = _read_receipt(receipt_path)
    if (
        receipt.get("state") not in {"applied", "prepared"}
        or receipt.get("target") != kind
    ):
        raise LibraryControlsError(
            "Only an applied or recoverable prepared mode receipt can be reversed.", 409
        )
    path = Path(receipt.get("path", ""))
    expected_path, key = _target(kind, repo)
    if path != expected_path or receipt.get("key") != key:
        raise LibraryControlsError(
            "Mode receipt target does not match this scope.", 409
        )
    _value, raw, state = _read_object(path)
    if state["sha256"] != receipt.get("after_sha256"):
        raise LibraryControlsError(
            "Settings changed after mode apply; reverse refused.", 409
        )
    payload = {
        "schema_version": 1,
        "target": kind,
        "repo_scope": str(repo) if repo else None,
        "receipt_id": receipt_id,
        "before_sha256": state["sha256"],
        "restore_sha256": receipt.get("before_sha256"),
        "restore_exists": bool(receipt.get("before_exists")),
    }
    payload["preview_id"] = _preview_id(payload)
    payload["requires_ack"] = True
    return payload


def mode_reverse(kind: str, preview: dict, preview_ack: str, repo_scope=None) -> dict:
    _require_supported_platform()
    repo = _canonical_repo(repo_scope) if kind == "repository" else None
    if not isinstance(preview, dict) or preview_ack != preview.get("preview_id"):
        raise LibraryControlsError(
            "Reverse requires the exact reviewed preview acknowledgement."
        )
    fresh = mode_reverse_preview(kind, preview.get("receipt_id"), repo)
    if fresh["preview_id"] != preview.get("preview_id"):
        raise LibraryControlsError("Mode target changed since reverse preview.", 409)
    receipt_path = _receipt_path(kind, preview["receipt_id"], repo)
    receipt = _read_receipt(receipt_path)
    path = Path(receipt["path"])
    with preference_transaction._locked(path):
        _value, raw, state = _read_object(path)
        if state["sha256"] != receipt["after_sha256"]:
            raise LibraryControlsError(
                "Settings changed after mode apply; reverse refused.", 409
            )
        _restore_mode_preimage(path, state["mode"], receipt, receipt_path)
        _restored, restored_raw = files.snapshot(path)
        if _digest(restored_raw) != receipt["before_sha256"]:
            raise LibraryControlsError(
                "Reverse readback differs; receipt retained.", 500
            )
        receipt["state"] = "reversed"
        receipt["reversed_at"] = _now()
        _save_receipt(receipt_path, receipt)
    return {
        "success": True,
        "receipt_id": receipt["receipt_id"],
        "restored_sha256": receipt["before_sha256"],
    }


def _restore_mode_preimage(path, previous_mode, receipt, receipt_path):
    if receipt["before_exists"]:
        preimage_path = Path(receipt.get("before_preimage_path", ""))
        if preimage_path != receipt_path.with_suffix(".preimage"):
            raise LibraryControlsError("Mode receipt preimage path is invalid.", 409)
        try:
            files.safe(preimage_path)
            before_raw = preimage_path.read_bytes()
        except (OSError, ValueError) as exc:
            raise LibraryControlsError(
                f"Cannot read mode preimage: {exc}", 409
            ) from exc
        if _digest(before_raw) != receipt.get("before_sha256"):
            raise LibraryControlsError(
                "Mode preimage hash does not match its receipt.", 409
            )

        def guard():
            _state, live_raw = files.snapshot(path)
            if _digest(live_raw) != receipt["after_sha256"]:
                raise LibraryControlsError(
                    "Settings changed before reverse; nothing was restored.", 409
                )

        files.atomic(path, before_raw, previous_mode or 0o600, pre_replace=guard)
    else:
        files.safe(path)
        _state, live_raw = files.snapshot(path)
        if _digest(live_raw) != receipt["after_sha256"]:
            raise LibraryControlsError(
                "Settings changed before reverse; nothing was removed.", 409
            )
        path.unlink()


def dispatch(
    repo_scope: str | os.PathLike[str], action: str, params: dict | None = None
) -> dict:
    """Enforce mode then invoke one concrete repository-library operation."""
    params = params or {}
    if action == "record_usage":
        action = "usage"
    if action == "inspect":
        return inspect(repo_scope)
    recovery_actions = {
        "database_backups",
        "database_restore_preview",
        "database_restore_apply",
    }
    if action not in {
        "preview_build",
        "build",
        "dossier",
        "query",
        "usage",
        *recovery_actions,
    }:
        raise LibraryControlsError(f"Unknown repository-library action: {action}", 404)
    _require_supported_platform()
    repo = _canonical_repo(repo_scope)
    if action in recovery_actions and os.fspath(repo_scope) != str(repo):
        raise LibraryControlsError("repo_scope must be an exact canonical directory.")
    if action != "database_backups":
        modes = _require_mode(repo, "manual", action.replace("_", " "))
    if (
        action == "query"
        and params.get("packet_format") == "scope"
        and modes["effective_mode"] != "auto"
    ):
        raise LibraryControlsError(
            "Automatic source-scope queries require effective Auto mode.", 403
        )
    core = _core()
    if core is None:
        raise LibraryControlsError(
            "Repository library implementation is unavailable in this package.", 503
        )
    if action in recovery_actions:
        return _dispatch_database_recovery(core, repo, action, params)
    return _dispatch_library_content(core, repo, modes, action, params)


def _dispatch_library_content(core, repo, modes, action, params):
    if action == "preview_build":
        return _checked(core.preview_build(str(repo)))
    if action == "build":
        if _is_read_only_scope_env():
            raise LibraryControlsError(
                "Repository scope is read-only or observer mode.", 403
            )
        preview = params.get("preview")
        ack = params.get("preview_ack")
        if not isinstance(preview, dict):
            raise LibraryControlsError("Build requires its reviewed preview object.")
        return _checked(core.apply_build(str(repo), preview, ack))
    if action == "dossier":
        path = params.get("path")
        if not isinstance(path, str) or not path:
            raise LibraryControlsError("An exact dossier path is required.")
        return _checked(core.dossier(str(repo), path))
    if action == "query":
        return _query_library_content(core, repo, modes, params)
    if action == "usage":
        if _is_read_only_scope_env():
            raise LibraryControlsError(
                "Repository scope is read-only or observer mode.", 403
            )
        return _checked(
            core.record_usage(
                str(repo),
                params.get("packet_id"),
                params.get("used_paths"),
                params.get("evidence"),
            )
        )


def _dispatch_database_recovery(core, repo, action, params):
    if action == "database_backups":
        return _checked(core.list_database_backups(str(repo)))
    if action == "database_restore_preview":
        try:
            return _checked(
                core.preview_database_restore(str(repo), params.get("receipt_id"))
            )
        except FileNotFoundError:
            raise LibraryControlsError(
                "A live Library database and its backup are required.", 409
            ) from None
    if action == "database_restore_apply":
        if _is_read_only_scope_env():
            raise LibraryControlsError(
                "Repository scope is read-only or observer mode.", 403
            )
        try:
            return _checked(
                core.apply_database_restore(
                    str(repo), params.get("preview"), params.get("preview_ack")
                )
            )
        except FileNotFoundError:
            raise LibraryControlsError(
                "A live Library database and its backup are required.", 409
            ) from None


def _query_library_content(core, repo, modes, params):
    auto_build = None
    if modes["effective_mode"] == "auto" and not _is_read_only_scope_env():
        report = core.inspect(str(repo))
        if report.get("status") in {"not_built", "stale"} and report.get("can_build"):
            auto_build = _automatic_refresh(core, str(repo))
    query_options = {
        "active_path": params.get("active_path"),
        "limit": params.get("limit", 5),
        "max_bytes": params.get("max_bytes", 16384),
        "offset": params.get("offset", 0),
    }
    if "packet_format" in params:
        query_options["packet_format"] = params["packet_format"]
    if auto_build is not None and auto_build.get("reason") in {
        "database_restore_pending",
        "database_restore_cooldown",
    }:
        query_options["record_delivery"] = False
    result = _checked(core.query(str(repo), params.get("query"), **query_options))
    if auto_build is not None:
        result["auto_build"] = auto_build
    return result


def _automatic_refresh(core, repo_scope: str) -> dict:
    reason = core.automatic_build_hold(repo_scope)
    if not reason:
        try:
            preview = core.preview_build(repo_scope)
            return _checked(
                core.apply_build(
                    repo_scope, preview, preview.get("preview_id"), automatic=True
                )
            )
        except core.LibraryError as exc:
            # A restore or competing build can land between preflight and apply.
            if exc.http_status != 409 or not (
                reason := core.automatic_build_hold(repo_scope)
            ):
                raise
    return {"status": "deferred", "reason": reason, "repo_scope": repo_scope}


def _checked(result):
    if isinstance(result, dict) and result.get("success") is False:
        raise LibraryControlsError(
            str(
                result.get("error")
                or result.get("reason")
                or "Repository-library action was refused."
            ),
            409,
        )
    return result
