"""Preservation-first Antigravity workspace-hook management.

Only the named AnisGuard hook entry in a selected repository's
`.agents/hooks.json` is managed. Existing hook names are preserved. Every apply
and reverse is bound to exact SHA-256 hashes and recovery payloads.
"""

from __future__ import annotations

import copy
import datetime as dt
import hashlib
import json
import os
import re
import shlex
import tempfile
import uuid
from pathlib import Path

MANAGED_HOOK = "anisguard-owner-control-v1"
MUTATING_MATCHER = (
    "write_to_file|replace_file_content|multi_replace_file_content|"
    "run_command|manage_task|schedule|invoke_subagent|define_subagent|send_message"
)
RECEIPT_ID = re.compile(r"^hook-[0-9]{8}T[0-9]{6}Z-[0-9a-f]{8}$")


def _sha256_bytes(content: bytes) -> str:
    return hashlib.sha256(content).hexdigest()


def _sha256_file(path: Path) -> str | None:
    if not path.is_file():
        return None
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _atomic_write(path: Path, content: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    descriptor, temporary = tempfile.mkstemp(
        prefix=".anisguard-hooks-", suffix=".tmp", dir=path.parent
    )
    try:
        with os.fdopen(descriptor, "wb") as handle:
            handle.write(content)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, path)
    except Exception:
        try:
            os.unlink(temporary)
        except OSError:
            pass
        raise


def _json_bytes(value: object) -> bytes:
    return (json.dumps(value, indent=2, sort_keys=True) + "\n").encode("utf-8")


def _atomic_json(path: Path, value: object) -> None:
    _atomic_write(path, _json_bytes(value))


def _canonical_repo(repo: str | Path) -> Path:
    root = Path(repo).resolve()
    if not root.is_dir():
        raise ValueError("repository must be an existing directory")
    return root


def _target_for(root: Path) -> Path:
    agents = root / ".agents"
    target = agents / "hooks.json"
    if agents.is_symlink() or target.is_symlink():
        raise ValueError(
            "symlinked .agents or hooks.json targets require manual review"
        )
    return target


def _read_document(target: Path) -> tuple[dict, bytes | None]:
    if not target.exists():
        return {}, None
    if not target.is_file():
        raise ValueError("hooks.json must be a regular file")
    raw = target.read_bytes()
    try:
        data = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ValueError("existing hooks.json is invalid JSON") from exc
    if not isinstance(data, dict):
        raise ValueError("hooks.json must contain an object")
    return data, raw


def _handler_paths(
    runtime_root: str | Path, platform: str | None = None
) -> tuple[str, Path, tuple[Path, ...]]:
    root = Path(runtime_root).resolve()
    platform = platform or ("windows" if os.name == "nt" else "posix")
    if platform == "windows":
        handler = root / "scripts" / "antigravity_workflow_guard_v2.ps1"
        preserved_guard = root / "scripts" / "antigravity_hook_guard.ps1"
        kind = "windows"
    else:
        handler = root / "scripts" / "antigravity_workflow_guard_v2.py"
        preserved_guard = root / "scripts" / "antigravity_hook_guard.py"
        kind = "posix"
    missing = [path for path in (handler, preserved_guard) if not path.is_file()]
    if missing:
        raise ValueError(f"Antigravity hook handler missing: {missing[0]}")
    return kind, handler, (handler, preserved_guard)


def _windows_quote(value: str) -> str:
    if '"' in value:
        raise ValueError("hook command paths cannot contain a double quote")
    return f'"{value}"'


def _handler_command(
    runtime_root: str | Path,
    repo: Path,
    event: str,
    checkpoint_interval: int,
    platform: str | None = None,
) -> tuple[str, tuple[Path, ...]]:
    kind, handler, dependencies = _handler_paths(runtime_root, platform)
    if kind == "windows":
        command = (
            "powershell.exe -NoProfile -ExecutionPolicy Bypass -File "
            f"{_windows_quote(str(handler))} -Event {event} "
            f"-Repo {_windows_quote(str(repo))}"
        )
        if event == "PostInvocation":
            command += f" -CheckpointInterval {checkpoint_interval}"
    else:
        command = (
            f"python3 {shlex.quote(str(handler))} -Event {event} "
            f"-Repo {shlex.quote(str(repo))}"
        )
        if event == "PostInvocation":
            command += f" -CheckpointInterval {checkpoint_interval}"
    return command, dependencies


def _effective_checkpoint_interval(
    loop_cap: int,
    checkpoint_interval: int | None,
    legacy_soft_budget: int | None = None,
) -> int:
    """Translate legacy caps into a non-terminating PostInvocation cadence."""
    supplied = [
        value
        for value in (checkpoint_interval, legacy_soft_budget)
        if value is not None
    ]
    if len(set(supplied)) > 1:
        raise ValueError("checkpoint interval and legacy soft budget disagree")
    value = supplied[0] if supplied else loop_cap
    if isinstance(value, bool) or not isinstance(value, int) or not 0 <= value <= 128:
        raise ValueError("checkpoint interval must be an integer from 0 to 128")
    if supplied and loop_cap not in (0, value):
        raise ValueError("legacy loop cap and checkpoint interval disagree")
    return value


def managed_definition(
    repo: str | Path,
    runtime_root: str | Path,
    loop_cap: int = 0,
    platform: str | None = None,
    *,
    checkpoint_interval: int | None = None,
    soft_budget: int | None = None,
) -> tuple[dict, list[Path]]:
    root = _canonical_repo(repo)
    interval = _effective_checkpoint_interval(
        loop_cap, checkpoint_interval, soft_budget
    )
    pre_command, pre_handlers = _handler_command(
        runtime_root, root, "PreToolUse", interval, platform
    )
    definition: dict[str, object] = {
        "enabled": True,
        "PreToolUse": [
            {
                "matcher": MUTATING_MATCHER,
                "hooks": [{"type": "command", "command": pre_command, "timeout": 5}],
            }
        ],
    }
    handlers = list(pre_handlers)
    if interval:
        post_command, post_handlers = _handler_command(
            runtime_root, root, "PostInvocation", interval, platform
        )
        definition["PostInvocation"] = [
            {"type": "command", "command": post_command, "timeout": 5}
        ]
        handlers.extend(post_handlers)
    return definition, sorted(set(handlers))


def _receipt_root(path: str | Path) -> Path:
    return Path(path).resolve()


def _receipt_payload(path: Path) -> dict | None:
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    return value if isinstance(value, dict) else None


def _latest_applied(
    receipt_root: Path, root: Path, target: Path
) -> tuple[Path, dict] | None:
    if not receipt_root.is_dir():
        return None
    candidates: list[tuple[Path, dict]] = []
    for receipt_path in receipt_root.glob("hook-*/receipt.json"):
        value = _receipt_payload(receipt_path)
        if (
            value
            and value.get("state") == "applied"
            and value.get("repo") == str(root)
            and value.get("target") == str(target)
            and not value.get("operation")
        ):
            candidates.append((receipt_path.parent, value))
    return (
        max(candidates, key=lambda item: item[1].get("created_at", ""))
        if candidates
        else None
    )


def _recover_pending(receipt_root: Path, root: Path, target: Path) -> str | None:
    """Finalize or cancel interrupted transactions from observable hashes."""
    if not receipt_root.is_dir():
        return None
    pending: list[tuple[Path, dict]] = []
    for receipt_path in receipt_root.glob("hook-*/receipt.json"):
        value = _receipt_payload(receipt_path)
        if (
            value
            and value.get("state") == "pending"
            and value.get("repo") == str(root)
            and value.get("target") == str(target)
        ):
            pending.append((receipt_path, value))
    for receipt_path, receipt in sorted(
        pending, key=lambda item: item[1].get("created_at", "")
    ):
        current_hash = _sha256_file(target)
        if current_hash == receipt.get("post_hash"):
            receipt["state"] = "applied"
            receipt["recovered_at"] = dt.datetime.now(dt.timezone.utc).isoformat()
            _atomic_json(receipt_path, receipt)
            if receipt.get("operation") == "reverse":
                original_id = receipt.get("original_receipt_id")
                if isinstance(original_id, str) and RECEIPT_ID.fullmatch(original_id):
                    original_path = receipt_root / original_id / "receipt.json"
                    original = _receipt_payload(original_path)
                    if original and original.get("state") == "applied":
                        original["state"] = "reversed"
                        original["recovered_reverse_receipt_id"] = receipt.get(
                            "receipt_id"
                        )
                        _atomic_json(original_path, original)
        elif current_hash == receipt.get("pre_hash"):
            receipt["state"] = "cancelled"
            receipt["cancel_reason"] = "recovered with no target change observed"
            _atomic_json(receipt_path, receipt)
        else:
            return (
                f"pending hook receipt {receipt.get('receipt_id', 'unknown')} "
                "does not match its pre-state or post-state"
            )
    return None


def preview(
    repo: str | Path,
    runtime_root: str | Path,
    receipt_root: str | Path,
    loop_cap: int = 0,
    platform: str | None = None,
    *,
    checkpoint_interval: int | None = None,
    soft_budget: int | None = None,
) -> dict:
    try:
        root = _canonical_repo(repo)
        target = _target_for(root)
        recovery_error = _recover_pending(_receipt_root(receipt_root), root, target)
        if recovery_error:
            raise ValueError(recovery_error)
        document, before = _read_document(target)
        interval = _effective_checkpoint_interval(
            loop_cap, checkpoint_interval, soft_budget
        )
        definition, handlers = managed_definition(
            root, runtime_root, platform=platform, checkpoint_interval=interval
        )
    except (OSError, ValueError) as exc:
        return {"available": False, "repo": str(repo), "reason": str(exc)}

    existing = document.get(MANAGED_HOOK)
    pre_hash = _sha256_bytes(before) if before is not None else None
    active = _latest_applied(_receipt_root(receipt_root), root, target)
    current_handler_hashes = {str(path): _sha256_file(path) for path in handlers}
    if existing == definition:
        if not active or active[1].get("post_hash") != pre_hash:
            return {
                "available": False,
                "repo": str(root),
                "target": str(target),
                "reason": (
                    f"existing {MANAGED_HOOK} entry is not bound to an "
                    "AnisGuard receipt"
                ),
                "collision": True,
            }
        if active[1].get("handler_sha256") != current_handler_hashes:
            return {
                "available": False,
                "repo": str(root),
                "target": str(target),
                "reason": (
                    "versioned hook handler bytes drifted from the active receipt"
                ),
                "handler_drift": True,
            }
        return {
            "available": True,
            "repo": str(root),
            "target": str(target),
            "action": "already_configured",
            "change_required": False,
            "pre_hash": pre_hash,
            "post_hash": pre_hash,
            "managed_hook": MANAGED_HOOK,
            "checkpoint_interval": interval,
            "legacy_loop_cap_migrated": loop_cap
            if checkpoint_interval is None and soft_budget is None
            else None,
            "reversible": True,
        }
    if existing is not None:
        if not active or active[1].get("post_hash") != pre_hash:
            return {
                "available": False,
                "repo": str(root),
                "target": str(target),
                "reason": (
                    f"existing {MANAGED_HOOK} entry is not bound to an "
                    "AnisGuard receipt"
                ),
                "collision": True,
            }
        action = "replace_receipted_entry"
    else:
        action = "add_managed_entry"

    after_document = copy.deepcopy(document)
    after_document[MANAGED_HOOK] = definition
    after = _json_bytes(after_document)
    return {
        "available": True,
        "repo": str(root),
        "target": str(target),
        "action": action,
        "change_required": True,
        "pre_hash": pre_hash,
        "post_hash": _sha256_bytes(after),
        "managed_hook": MANAGED_HOOK,
        "preserved_hook_names": sorted(key for key in document if key != MANAGED_HOOK),
        "managed_definition": definition,
        "handler_sha256": current_handler_hashes,
        "checkpoint_interval": interval,
        "legacy_loop_cap_migrated": loop_cap
        if checkpoint_interval is None and soft_budget is None
        else None,
        "reversible": True,
    }


def inspect_status(
    repo: str | Path,
    runtime_root: str | Path,
    receipt_root: str | Path,
    *,
    checkpoint_interval: int,
    platform: str | None = None,
) -> dict:
    """Inspect the managed hook and its receipt without recovering or writing."""
    try:
        root = _canonical_repo(repo)
        target = _target_for(root)
        document, before = _read_document(target)
        definition, handlers = managed_definition(
            root,
            runtime_root,
            platform=platform,
            checkpoint_interval=checkpoint_interval,
        )
    except (OSError, ValueError) as exc:
        return {
            "state": "unavailable",
            "matches_saved_preference": None,
            "receipt_bound": None,
            "read_only_probe": True,
            "reason": str(exc),
        }

    current_hash = _sha256_bytes(before) if before is not None else None
    existing = document.get(MANAGED_HOOK)
    matches = existing == definition
    active = _latest_applied(_receipt_root(receipt_root), root, target)
    receipt_bound = bool(active and active[1].get("post_hash") == current_hash)
    handler_hashes = {str(path): _sha256_file(path) for path in handlers}
    handlers_match = bool(
        receipt_bound and active[1].get("handler_sha256") == handler_hashes
    )
    if existing is None:
        state = "missing_managed_hook"
    elif not matches:
        state = "differs_from_saved_preference"
    elif not receipt_bound:
        state = "matching_definition_without_active_receipt"
    elif not handlers_match:
        state = "handler_drift"
    else:
        state = "current_receipted_definition"
    return {
        "state": state,
        "path": str(target),
        "managed_hook": MANAGED_HOOK,
        "checkpoint_interval": checkpoint_interval,
        "matches_saved_preference": matches,
        "receipt_bound": receipt_bound,
        "handlers_match_receipt": handlers_match,
        "receipt_id": active[1].get("receipt_id") if active else None,
        "read_only_probe": True,
    }


def apply(
    repo: str | Path,
    runtime_root: str | Path,
    receipt_root: str | Path,
    expected_pre_hash: str | None,
    expected_post_hash: str,
    loop_cap: int = 0,
    platform: str | None = None,
    *,
    checkpoint_interval: int | None = None,
    soft_budget: int | None = None,
) -> dict:
    change = preview(
        repo,
        runtime_root,
        receipt_root,
        loop_cap,
        platform,
        checkpoint_interval=checkpoint_interval,
        soft_budget=soft_budget,
    )
    if not change.get("available") or not change.get("change_required"):
        return change
    if (
        change.get("pre_hash") != expected_pre_hash
        or change.get("post_hash") != expected_post_hash
    ):
        return {
            **change,
            "available": False,
            "reason": "preview hashes no longer match; preview again",
        }

    root = Path(change["repo"])
    target = Path(change["target"])
    document, before = _read_document(target)
    interval = _effective_checkpoint_interval(
        loop_cap, checkpoint_interval, soft_budget
    )
    definition, handlers = managed_definition(
        root, runtime_root, platform=platform, checkpoint_interval=interval
    )
    document[MANAGED_HOOK] = definition
    after = _json_bytes(document)
    if _sha256_bytes(after) != expected_post_hash:
        return {
            **change,
            "available": False,
            "reason": "planned hook bytes changed; preview again",
        }

    created = dt.datetime.now(dt.timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    receipt_id = f"hook-{created}-{uuid.uuid4().hex[:8]}"
    receipt_dir = _receipt_root(receipt_root) / receipt_id
    receipt_dir.mkdir(parents=True, exist_ok=False)
    if before is not None:
        _atomic_write(receipt_dir / "before.json", before)
    _atomic_write(receipt_dir / "after.json", after)
    receipt = {
        "receipt_id": receipt_id,
        "state": "pending",
        "created_at": dt.datetime.now(dt.timezone.utc).isoformat(),
        "repo": str(root),
        "target": str(target),
        "before_present": before is not None,
        "pre_hash": expected_pre_hash,
        "post_hash": expected_post_hash,
        "managed_hook": MANAGED_HOOK,
        "checkpoint_interval": interval,
        "legacy_loop_cap_migrated": loop_cap
        if checkpoint_interval is None and soft_budget is None
        else None,
        "handler_sha256": {str(path): _sha256_file(path) for path in handlers},
    }
    _atomic_json(receipt_dir / "receipt.json", receipt)
    try:
        _atomic_write(target, after)
        if _sha256_file(target) != expected_post_hash:
            raise RuntimeError("post-write hash verification failed")
        receipt["state"] = "applied"
        receipt["applied_at"] = dt.datetime.now(dt.timezone.utc).isoformat()
        _atomic_json(receipt_dir / "receipt.json", receipt)
    except Exception as exc:
        if _sha256_file(target) == expected_post_hash:
            receipt["recovery_error"] = str(exc)
        else:
            receipt["state"] = "cancelled"
            receipt["cancel_reason"] = str(exc)
        _atomic_json(receipt_dir / "receipt.json", receipt)
        raise
    return {**change, "applied": True, "receipt_id": receipt_id}


def preview_reverse(repo: str | Path, receipt_root: str | Path) -> dict:
    try:
        root = _canonical_repo(repo)
        target = _target_for(root)
        recovery_error = _recover_pending(_receipt_root(receipt_root), root, target)
        if recovery_error:
            raise ValueError(recovery_error)
    except (OSError, ValueError) as exc:
        return {"available": False, "repo": str(repo), "reason": str(exc)}
    active = _latest_applied(_receipt_root(receipt_root), root, target)
    if not active:
        return {
            "available": True,
            "repo": str(root),
            "target": str(target),
            "action": "nothing_receipted",
            "change_required": False,
        }
    receipt_dir, receipt = active
    current_hash = _sha256_file(target)
    if current_hash != receipt.get("post_hash"):
        return {
            "available": False,
            "repo": str(root),
            "target": str(target),
            "receipt_id": receipt.get("receipt_id"),
            "reason": "hooks.json changed after apply; automatic reverse refused",
            "drift": True,
        }
    return {
        "available": True,
        "repo": str(root),
        "target": str(target),
        "receipt_id": receipt["receipt_id"],
        "action": "restore_exact_pre_state",
        "change_required": True,
        "current_hash": current_hash,
        "restore_hash": receipt.get("pre_hash"),
        "before_present": receipt.get("before_present", False),
        "receipt_path": str(receipt_dir / "receipt.json"),
    }


def reverse(repo: str | Path, receipt_root: str | Path, receipt_id: str) -> dict:
    plan = preview_reverse(repo, receipt_root)
    if not plan.get("available") or not plan.get("change_required"):
        return plan
    if not RECEIPT_ID.fullmatch(receipt_id) or plan.get("receipt_id") != receipt_id:
        return {
            **plan,
            "available": False,
            "reason": "reverse receipt does not match the preview",
        }

    root_receipts = _receipt_root(receipt_root)
    original_dir = root_receipts / receipt_id
    original_path = original_dir / "receipt.json"
    receipt = _receipt_payload(original_path)
    if not receipt or receipt.get("state") != "applied":
        return {
            **plan,
            "available": False,
            "reason": "receipt is not in an applied state",
        }
    target = Path(receipt["target"])
    current = target.read_bytes()
    if _sha256_bytes(current) != receipt.get("post_hash"):
        return {
            **plan,
            "available": False,
            "reason": "hooks.json drifted before reverse",
        }

    created = dt.datetime.now(dt.timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    reverse_id = f"hook-{created}-{uuid.uuid4().hex[:8]}"
    reverse_dir = root_receipts / reverse_id
    reverse_dir.mkdir(parents=True, exist_ok=False)
    _atomic_write(reverse_dir / "displaced-current.json", current)
    reverse_receipt = {
        "receipt_id": reverse_id,
        "state": "pending",
        "operation": "reverse",
        "created_at": dt.datetime.now(dt.timezone.utc).isoformat(),
        "original_receipt_id": receipt_id,
        "repo": receipt["repo"],
        "target": receipt["target"],
        "pre_hash": receipt["post_hash"],
        "post_hash": receipt.get("pre_hash"),
    }
    _atomic_json(reverse_dir / "receipt.json", reverse_receipt)

    if receipt.get("before_present"):
        before = (original_dir / "before.json").read_bytes()
        if _sha256_bytes(before) != receipt.get("pre_hash"):
            return {
                **plan,
                "available": False,
                "reason": "recovery payload hash mismatch",
            }
        _atomic_write(target, before)
    else:
        os.replace(target, reverse_dir / "removed-target.json")

    if _sha256_file(target) != receipt.get("pre_hash"):
        raise RuntimeError("reverse post-state hash verification failed")
    reverse_receipt["state"] = "applied"
    reverse_receipt["applied_at"] = dt.datetime.now(dt.timezone.utc).isoformat()
    _atomic_json(reverse_dir / "receipt.json", reverse_receipt)
    receipt["state"] = "reversed"
    receipt["reversed_at"] = dt.datetime.now(dt.timezone.utc).isoformat()
    receipt["reverse_receipt_id"] = reverse_id
    _atomic_json(original_path, receipt)
    return {**plan, "reversed": True, "reverse_receipt_id": reverse_id}
