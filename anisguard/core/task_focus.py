"""Bounded local task-focus state with scoped IO and explicit return checks.

These backend operations are caller-attested. They do not authenticate an owner,
preempt a host, or constitute an ordinary-client mutation route.
"""

from __future__ import annotations

import base64
import contextlib
import copy
import hashlib
import hmac
import importlib
import json
import os
import re
import stat
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path
from types import ModuleType
from typing import Any, Iterator, NamedTuple

from anisguard.core.storage_layout import StorageLayoutError, state_path

try:
    fcntl: ModuleType | None = importlib.import_module("fcntl")
except ImportError:
    fcntl = None

SCHEMA_VERSION = 1
FOCUS_KINDS = frozenset({"interrupt", "replace", "cancel", "explain"})
LIFECYCLE_STATES = frozenset(
    {"stop_requested", "safe_boundary_reached", "operation_reconciled"}
)
ON_DRIFT_POLICIES = frozenset({"refuse", "warn", "reconcile"})
ID_PATTERN = re.compile(r"^[a-z0-9][a-z0-9._-]{0,63}$")
MAX_BYTES = 128 * 1024
MAX_STACK = 8
STATE = ".agents/working/task-focus-v1.json"
PENDING = ".agents/working/task-focus-pending.json"
RECOVERY_PREVIEWS = ".agents/working/receipts/focus-recovery-previews"
RECOVERY_JOURNAL = ".agents/working/receipts/focus-recovery-journals"
RECOVERY_HEAD = ".agents/working/receipts/focus-recovery-head.json"
OWNER = "anisguard-task-focus-v1"
JsonObject = dict[str, Any]


class TaskFocusError(Exception):
    """Invalid, unsafe, drifted or unfinished focus operation."""


class _FocusState(dict[str, Any]):
    """Bind an editable state to the exact bytes from which it was read."""

    preimage: bytes | None

    def __init__(self, value: JsonObject, preimage: bytes | None) -> None:
        super().__init__(value)
        self.preimage = preimage


def _iso_now(now: datetime | None = None) -> str:
    value = now or datetime.now(timezone.utc)
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc).isoformat()


def _canonical_repo(repo: Path | str) -> Path:
    path = Path(repo)
    if (
        not path.is_absolute()
        or path.is_symlink()
        or path.resolve() != path
        or not path.is_dir()
    ):
        raise TaskFocusError(
            "Repository must be its existing canonical absolute directory"
        )
    return path


def _relative(value: str) -> Path:
    if not isinstance(value, str) or not value or "\\" in value or "\x00" in value:
        raise TaskFocusError("Invalid repository-relative focus path")
    path = Path(value)
    if path.is_absolute() or any(p in {".", ".."} for p in value.split("/")):
        raise TaskFocusError("Focus path escapes its repository")
    return path


@contextlib.contextmanager
def _directory(repo: Path, relative: str, *, create: bool = False) -> Iterator[int]:
    """Anchor each path component to a directory descriptor without links."""
    if not hasattr(os, "O_NOFOLLOW") or os.open not in os.supports_dir_fd:
        raise TaskFocusError(
            "Descriptor-scoped focus IO is unavailable on this platform"
        )
    target = _focus_directory_target(repo, relative)
    parts = target.parts[1:]
    anchor = Path(target.anchor)
    flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
    try:
        fd = os.open(anchor, flags)
    except OSError as exc:
        raise TaskFocusError("Repository directory is unavailable") from exc
    try:
        try:
            for part in parts:
                if create:
                    try:
                        os.mkdir(part, mode=0o700, dir_fd=fd)
                    except FileExistsError:
                        pass
                next_fd = os.open(part, flags, dir_fd=fd)
                os.close(fd)
                fd = next_fd
        except FileNotFoundError:
            raise
        except OSError as exc:
            raise TaskFocusError(f"Unsafe focus directory: {relative}") from exc
        yield fd
    finally:
        os.close(fd)


def _focus_directory_target(repo: Path, relative: str) -> Path:
    try:
        rel_path = Path(relative)
        if relative == "." or not rel_path.parts:
            return repo
        elif rel_path.parts[0] == ".agents":
            return state_path(repo, relative)
        else:
            return repo / relative
    except StorageLayoutError as exc:
        raise TaskFocusError(str(exc)) from exc


def _read(repo: Path, relative: str, *, maximum: int = MAX_BYTES) -> bytes | None:
    path = _relative(relative)
    try:
        with _directory(repo, str(path.parent)) as directory:
            fd = os.open(
                path.name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=directory
            )
            try:
                info = os.fstat(fd)
                if (
                    not stat.S_ISREG(info.st_mode)
                    or info.st_nlink != 1
                    or info.st_size > maximum
                ):
                    raise TaskFocusError(
                        "Focus file is linked, nonregular or oversized"
                    )
                chunks: list[bytes] = []
                count = 0
                while True:
                    chunk = os.read(fd, min(65536, maximum + 1 - count))
                    if not chunk:
                        break
                    chunks.append(chunk)
                    count += len(chunk)
                    if count > maximum:
                        raise TaskFocusError("Focus file exceeds its byte bound")
                return b"".join(chunks)
            finally:
                os.close(fd)
    except FileNotFoundError:
        return None
    except OSError as exc:
        raise TaskFocusError(f"Unsafe focus file: {relative}") from exc


def _encoded(value: JsonObject) -> bytes:
    try:
        return (
            json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False) + "\n"
        ).encode()
    except (TypeError, ValueError, RecursionError) as exc:
        raise TaskFocusError("Invalid focus JSON") from exc


def _decoded(raw: bytes) -> JsonObject:
    try:
        value = json.loads(raw)
    except (ValueError, UnicodeError, RecursionError) as exc:
        raise TaskFocusError("Invalid focus JSON") from exc
    if not isinstance(value, dict):
        raise TaskFocusError("Focus JSON must be an object")
    return value


def _atomic(
    repo: Path,
    relative: str,
    content: bytes,
    *,
    immutable: bool = False,
    expected_preimage: bytes | None = None,
) -> None:
    path = _relative(relative)
    previous = _read(repo, relative, maximum=MAX_BYTES * 4)
    if immutable and previous is not None:
        if previous != content:
            raise TaskFocusError("Immutable focus receipt collision")
        return
    if previous != expected_preimage:
        raise TaskFocusError("Focus destination drifted before publication")
    with _directory(repo, str(path.parent), create=True) as directory:
        name = f".{path.name}.pending-{uuid.uuid4().hex}"
        fd = os.open(
            name,
            os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW,
            0o600,
            dir_fd=directory,
        )
        try:
            with os.fdopen(fd, "wb") as stream:
                stream.write(content)
                stream.flush()
                os.fsync(stream.fileno())
            # Recheck exact bytes as well as ownership after staging the write.
            if _read(repo, relative, maximum=MAX_BYTES * 4) != previous:
                raise TaskFocusError("Focus destination drifted during publication")
            os.replace(name, path.name, src_dir_fd=directory, dst_dir_fd=directory)
            os.fsync(directory)
        finally:
            try:
                os.unlink(name, dir_fd=directory)
            except FileNotFoundError:
                pass


def _unlink_pending(repo: Path, expected: bytes) -> None:
    if _read(repo, PENDING, maximum=MAX_BYTES * 4) != expected:
        raise TaskFocusError("Pending focus receipt drifted")
    with _directory(repo, ".agents/working") as directory:
        os.unlink("task-focus-pending.json", dir_fd=directory)
        os.fsync(directory)


@contextlib.contextmanager
def _focus_lock(repo: Path) -> Iterator[None]:
    if fcntl is None:
        raise TaskFocusError("Focus writes require a supported process lock")
    with _directory(repo, ".agents/working", create=True) as directory:
        try:
            fd = os.open(
                "task-focus.lock",
                os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW,
                0o600,
                dir_fd=directory,
            )
        except OSError as exc:
            raise TaskFocusError("Unsafe focus lock") from exc
        try:
            info = os.fstat(fd)
            if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
                raise TaskFocusError("Focus lock must be an unlinked regular file")
            fcntl.flock(fd, fcntl.LOCK_EX)
            try:
                yield
            finally:
                fcntl.flock(fd, fcntl.LOCK_UN)
        finally:
            os.close(fd)


def _text(value: Any, field: str, maximum: int = 1024) -> str:
    if (
        not isinstance(value, str)
        or not value.strip()
        or "\x00" in value
        or len(value.encode()) > maximum
    ):
        raise TaskFocusError(f"Invalid or oversized {field}")
    return value.strip()


def _identity(
    row: JsonObject,
    conversation_id: str | None,
    client_id: str | None,
    profile_id: str | None,
) -> None:
    supplied = (conversation_id, client_id, profile_id)
    stored = tuple(row.get(k) for k in ("conversation_id", "client_id", "profile_id"))
    if any(x is not None for x in stored + supplied) and stored != supplied:
        raise TaskFocusError("Focus conversation/client/profile scope mismatch")


def _validate(state: JsonObject, repo: Path) -> None:
    if state.get("schema_version") != SCHEMA_VERSION or state.get("repo_scope") != str(
        repo
    ):
        raise TaskFocusError("Unsupported or foreign focus state")
    if type(state.get("revision")) is not int or state["revision"] < 0:
        raise TaskFocusError("Invalid focus revision")
    stack = state.get("interruption_stack")
    if (
        not isinstance(stack, list)
        or len(stack) > MAX_STACK
        or "active_focus" not in state
    ):
        raise TaskFocusError("Invalid or unbounded interruption stack")
    rows = stack + (
        [state["active_focus"]] if state["active_focus"] is not None else []
    )
    for row in rows:
        _validate_focus_row(row, repo)
    if len(_encoded(state)) > MAX_BYTES:
        raise TaskFocusError("Focus state exceeds its byte bound")


def _validate_focus_row(row: JsonObject, repo: Path) -> None:
    if not isinstance(row, dict) or row.get("scope") != str(repo):
        raise TaskFocusError("Invalid focus scope")
    if not ID_PATTERN.fullmatch(
        _text(row.get("interruption_id"), "interruption id", 64)
    ):
        raise TaskFocusError("Invalid interruption id")
    _text(row.get("parent_task_id"), "parent task", 64)
    _text(row.get("child_focus"), "child focus", 160)
    if (
        row.get("focus_kind") not in FOCUS_KINDS
        or row.get("lifecycle_state") not in LIFECYCLE_STATES
    ):
        raise TaskFocusError("Invalid focus kind or lifecycle")
    if row.get("denominator_effect") != "none":
        raise TaskFocusError("A focus diversion cannot alter task acceptance")
    for key in (
        "conversation_id",
        "client_id",
        "profile_id",
        "owner_source_locator",
    ):
        if row.get(key) is not None:
            _text(row[key], key, 256)
    _validate_focus_snapshot(row)
    policy = row.get("return_policy")
    if (
        not isinstance(policy, dict)
        or type(policy.get("require_owner_confirmation")) is not bool
        or policy.get("verify_source_drift") is not True
        or policy.get("on_drift") not in ON_DRIFT_POLICIES
        or type(policy.get("nested_allowed")) is not bool
    ):
        raise TaskFocusError("Invalid return policy")
    if (
        not isinstance(row.get("in_flight_receipts"), list)
        or len(row["in_flight_receipts"]) > 32
    ):
        raise TaskFocusError("Invalid operation receipt allowance")


def _validate_focus_snapshot(row: JsonObject) -> None:
    snapshot = row.get("acceptance_snapshot")
    if (
        not isinstance(snapshot, dict)
        or snapshot.get("task_id") != row["parent_task_id"]
    ):
        raise TaskFocusError("Focus parent snapshot mismatch")
    _text(snapshot.get("acceptance"), "parent acceptance", 32768)
    _text(snapshot.get("last_verified_action"), "parent action", 2048)
    hashes = snapshot.get("source_hashes")
    if not isinstance(hashes, dict) or not hashes or len(hashes) > 16:
        raise TaskFocusError("Invalid parent source hashes")
    for path, value in hashes.items():
        _relative(path)
        if not isinstance(value, str) or re.fullmatch(r"[a-f0-9]{64}", value) is None:
            raise TaskFocusError("Invalid parent source hash")


def _default_focus_state(repo: Path) -> _FocusState:
    return _FocusState(
        {
            "schema_version": 1,
            "repo_scope": str(repo),
            "active_focus": None,
            "interruption_stack": [],
            "revision": 0,
            "updated_at": None,
        },
        None,
    )


def get_focus_state(repo_scope: Path | str) -> _FocusState:
    repo = _canonical_repo(repo_scope)
    if _read(repo, PENDING, maximum=MAX_BYTES * 4) is not None:
        raise TaskFocusError("Pending focus transaction requires explicit recovery")
    raw = _read(repo, STATE)
    if raw is None:
        return _default_focus_state(repo)
    state = _FocusState(_decoded(raw), raw)
    _validate(state, repo)
    return state


def inspect_focus(
    repo_scope: Path | str,
    *,
    conversation_id: str | None = None,
    client_id: str | None = None,
    profile_id: str | None = None,
) -> JsonObject:
    repo = _canonical_repo(repo_scope)
    state = get_focus_state(repo)
    active = state["active_focus"]
    result = {
        "schema_version": 1,
        "repo_scope": str(repo),
        "has_active_focus": False,
        "interruption_depth": len(state["interruption_stack"]),
        "revision": state["revision"],
        "updated_at": state["updated_at"],
    }
    if active is None:
        return result
    if any(v is not None for v in (conversation_id, client_id, profile_id)):
        try:
            if active.get("conversation_id") is None or active.get("client_id") is None:
                raise TaskFocusError(
                    "Unbound local focus is not a conversation directive"
                )
            _identity(active, conversation_id, client_id, profile_id)
        except TaskFocusError:
            result["scope_reason"] = "focus_identity_unavailable_or_different"
            return result
    result["has_active_focus"] = True
    result["active_focus"] = {
        k: copy.deepcopy(active[k])
        for k in (
            "interruption_id",
            "parent_task_id",
            "child_focus",
            "focus_kind",
            "lifecycle_state",
            "denominator_effect",
            "return_policy",
        )
    }
    result["active_focus"]["acceptance_snapshot"] = {
        k: active["acceptance_snapshot"].get(k)
        for k in ("task_id", "title", "last_verified_action")
    }
    return result


def _write_state_with_receipt(
    repo: Path,
    state: _FocusState,
    operation: str,
    now: datetime | None = None,
    *,
    conversation_id: str | None = None,
    client_id: str | None = None,
    profile_id: str | None = None,
) -> JsonObject:
    before = _read(repo, STATE)
    if not isinstance(state, _FocusState) or before != state.preimage:
        raise TaskFocusError("Focus state bytes changed before publication")
    old_revision = _decoded(before)["revision"] if before is not None else 0
    if state["revision"] != old_revision + 1:
        raise TaskFocusError("Focus revision changed before publication")
    state["updated_at"] = _iso_now(now)
    _validate(state, repo)
    after = _encoded(state)
    # Validate receipt-directory ownership before making any state mutation.
    with _directory(repo, ".agents/working/receipts", create=True):
        pass
    post_hash = hashlib.sha256(after).hexdigest()
    receipt_id = f"receipt-task-focus-{state['revision']:04d}-{post_hash[:12]}"
    active_row = state.get("active_focus") or {}
    eff_conv = (
        conversation_id
        if conversation_id is not None
        else active_row.get("conversation_id")
    )
    eff_client = client_id if client_id is not None else active_row.get("client_id")
    eff_profile = profile_id if profile_id is not None else active_row.get("profile_id")
    pending = {
        "owner": OWNER,
        "schema_version": 1,
        "repo_scope": str(repo),
        "receipt_id": receipt_id,
        "operation": operation,
        "revision": state["revision"],
        "pre_hash": hashlib.sha256(before).hexdigest() if before is not None else None,
        "post_hash": post_hash,
        "preimage_base64": base64.b64encode(before).decode()
        if before is not None
        else None,
        "conversation_id": eff_conv,
        "client_id": eff_client,
        "profile_id": eff_profile,
    }
    pending_bytes = _encoded(pending)
    if _read(repo, PENDING, maximum=MAX_BYTES * 4) is not None:
        raise TaskFocusError("Pending focus transaction requires recovery")
    _atomic(repo, PENDING, pending_bytes)
    if _read(repo, STATE) != before:
        raise TaskFocusError("Focus state drifted after pending receipt")
    _atomic(repo, STATE, after, expected_preimage=before)
    receipt = {**pending, "state": "applied"}
    receipt_relative = f".agents/working/receipts/{receipt_id}.json"
    _atomic(repo, receipt_relative, _encoded(receipt), immutable=True)
    _unlink_pending(repo, pending_bytes)
    return {
        "success": True,
        "changed": True,
        "operation": operation,
        "revision": state["revision"],
        "post_hash": post_hash,
        "receipt_path": receipt_relative,
        "state": state,
    }


def _validate_receipt(receipt: JsonObject, repo: Path) -> None:
    required = {
        "owner",
        "schema_version",
        "repo_scope",
        "receipt_id",
        "operation",
        "revision",
        "pre_hash",
        "post_hash",
        "preimage_base64",
    }
    allowed = required | {"state", "conversation_id", "client_id", "profile_id"}
    if (
        set(receipt) - allowed
        or not required.issubset(set(receipt))
        or receipt["owner"] != OWNER
        or receipt["schema_version"] != 1
        or receipt["repo_scope"] != str(repo)
    ):
        raise TaskFocusError("Invalid focus recovery receipt schema or owner")
    if "state" in receipt and receipt["state"] not in {
        "pending",
        "applied",
        "cancelled",
    }:
        raise TaskFocusError("Invalid focus recovery receipt state")
    for key in ("conversation_id", "client_id", "profile_id"):
        if (
            key in receipt
            and receipt[key] is not None
            and not isinstance(receipt[key], str)
        ):
            raise TaskFocusError(f"Invalid focus recovery {key}")
    revision = receipt["revision"]
    if type(revision) is not int or revision < 1:
        raise TaskFocusError("Invalid recovery revision")
    post = receipt["post_hash"]
    if not isinstance(post, str) or re.fullmatch(r"[a-f0-9]{64}", post) is None:
        raise TaskFocusError("Invalid recovery postimage hash")
    expected_id = f"receipt-task-focus-{revision:04d}-{post[:12]}"
    if receipt["receipt_id"] != expected_id:
        raise TaskFocusError("Recovery receipt identity mismatch")
    if receipt["operation"] not in {
        "request_interruption_interrupt",
        "request_interruption_replace",
        "request_interruption_cancel",
        "reach_safe_boundary",
        "reconcile_operations",
        "resume_parent",
        "cancel_focus",
        "reverse_focus",
    }:
        raise TaskFocusError("Invalid recovery operation")
    _validate_receipt_preimage(receipt, repo, revision)


def _validate_receipt_preimage(receipt: JsonObject, repo: Path, revision: int) -> None:
    if receipt["pre_hash"] is None:
        if receipt["preimage_base64"] is not None or revision != 1:
            raise TaskFocusError("Invalid absent recovery preimage")
        return
    try:
        previous = base64.b64decode(receipt["preimage_base64"], validate=True)
    except (TypeError, ValueError) as exc:
        raise TaskFocusError("Invalid recovery preimage encoding") from exc
    if (
        len(previous) > MAX_BYTES
        or hashlib.sha256(previous).hexdigest() != receipt["pre_hash"]
    ):
        raise TaskFocusError("Recovery preimage hash mismatch")
    parsed = _decoded(previous)
    _validate(parsed, repo)
    if parsed["revision"] != revision - 1:
        raise TaskFocusError("Recovery preimage revision mismatch")


def recover_focus(
    repo_scope: Path | str,
    *,
    receipt_id: str | None = None,
    expected_revision: int | None = None,
    conversation_id: str | None = None,
    client_id: str | None = None,
    profile_id: str | None = None,
) -> JsonObject:
    """Finalize only a receipt-bound pre/post state; refuse intervening edits."""
    repo = _canonical_repo(repo_scope)
    with _focus_lock(repo):
        return _recover_focus_locked(
            repo,
            receipt_id=receipt_id,
            expected_revision=expected_revision,
            conversation_id=conversation_id,
            client_id=client_id,
            profile_id=profile_id,
        )


def _recover_focus_locked(
    repo: Path,
    *,
    receipt_id: str | None,
    expected_revision: int | None,
    conversation_id: str | None,
    client_id: str | None,
    profile_id: str | None,
) -> JsonObject:
    raw = _read(repo, PENDING, maximum=MAX_BYTES * 4)
    if raw is None:
        return {"success": True, "state": "not_required"}
    receipt = _decoded(raw)
    _validate_receipt(receipt, repo)
    if receipt_id is not None and receipt["receipt_id"] != receipt_id:
        raise TaskFocusError("Recovery receipt identity mismatch")
    if expected_revision is not None and receipt["revision"] != expected_revision:
        raise TaskFocusError("Recovery revision mismatch")
    receipt_identities = (
        receipt.get("conversation_id"),
        receipt.get("client_id"),
        receipt.get("profile_id"),
    )
    caller_identities = (conversation_id, client_id, profile_id)
    if any(x is not None for x in receipt_identities + caller_identities):
        if receipt_identities != caller_identities:
            raise TaskFocusError(
                "Focus recovery conversation/client/profile scope mismatch"
            )
    current = _read(repo, STATE)
    actual = hashlib.sha256(current).hexdigest() if current is not None else None
    if actual == receipt.get("post_hash"):
        assert current is not None
        _validate(_decoded(current), repo)
        if _decoded(current)["revision"] != receipt["revision"]:
            raise TaskFocusError("Recovery postimage revision mismatch")
        outcome = "applied"
    elif actual == receipt.get("pre_hash"):
        outcome = "cancelled"
    else:
        raise TaskFocusError("Focus recovery refused after state drift")
    _atomic(
        repo,
        f".agents/working/receipts/{receipt['receipt_id']}.json",
        _encoded({**receipt, "state": outcome}),
        immutable=True,
    )
    _unlink_pending(repo, raw)
    return {"success": True, "state": outcome}


def _focus_identity_tuple(row: JsonObject | None) -> tuple[Any, Any, Any]:
    row = row or {}
    return (row.get("conversation_id"), row.get("client_id"), row.get("profile_id"))


def _rebind_focus_state(
    repo: Path,
    source: bytes | None,
    old_tuple: tuple[Any, Any, Any],
    new_tuple: tuple[str, str, str | None],
    when: int,
) -> tuple[bytes | None, int, int]:
    state = (
        _default_focus_state(repo)
        if source is None
        else _FocusState(_decoded(source), source)
    )
    _validate(state, repo)
    if old_tuple == new_tuple:
        return source, 0, state["revision"]
    count = 0
    rows = list(state["interruption_stack"])
    if state["active_focus"] is not None:
        rows.append(state["active_focus"])
    for row in rows:
        if _focus_identity_tuple(row) == old_tuple:
            row["conversation_id"], row["client_id"], row["profile_id"] = new_tuple
            count += 1
    if not count:
        return source, 0, state["revision"]
    state["revision"] += 1
    state["updated_at"] = _iso_now(datetime.fromtimestamp(when, timezone.utc))
    _validate(state, repo)
    return _encoded(state), count, state["revision"]


def _hash_or_none(value: bytes | None) -> str | None:
    return hashlib.sha256(value).hexdigest() if value is not None else None


def preview_focus_recovery(
    repo_scope: Path | str,
    *,
    client_id: str,
    profile_id: str | None,
    new_conversation_id: str,
    ttl_seconds: int = 300,
) -> JsonObject:
    """Preview receipt-bound recovery or rebind for an exact live handle."""
    repo = _canonical_repo(repo_scope)
    if not isinstance(client_id, str) or not client_id:
        raise TaskFocusError("Explicit recovery client identity required")
    if not isinstance(new_conversation_id, str) or not new_conversation_id:
        raise TaskFocusError("Live recovery conversation handle required")
    if type(ttl_seconds) is not int or not 1 <= ttl_seconds <= 300:
        raise TaskFocusError("Invalid focus recovery preview lifetime")
    with _focus_lock(repo):
        pending = _read(repo, PENDING, maximum=MAX_BYTES * 4)
        state_raw = _read(repo, STATE)
        now = int(time.time())
        if pending is not None:
            binding = _pending_recovery_binding(
                repo, pending, state_raw, client_id, profile_id
            )
            mode = "pending_recovery"
        else:
            binding = _completed_recovery_binding(
                repo, state_raw, client_id, profile_id
            )
            if binding is None:
                return {
                    "success": True,
                    "state": "not_required",
                    "preview_required": False,
                }
            mode = "rebind_existing"
        new_tuple = (new_conversation_id, client_id, profile_id)
        target_raw, rebound_count, target_revision = _rebind_focus_state(
            repo, state_raw, binding.old_tuple, new_tuple, now
        )
        preview_id = "focus-recovery-" + uuid.uuid4().hex
        preview = {
            "owner": OWNER,
            "schema_version": 1,
            "kind": "restart_recovery_preview",
            "preview_id": preview_id,
            "completion_state": "previewed",
            "mode": mode,
            "created_at": now,
            "expires_at": now + ttl_seconds,
            "pending_sha256": binding.pending_hash,
            "receipt_id": binding.receipt_id,
            "expected_revision": binding.expected_revision,
            "outcome": binding.outcome,
            "source_state_sha256": _hash_or_none(state_raw),
            "target_state_sha256": _hash_or_none(target_raw),
            "source_state_revision": (
                _decoded(state_raw)["revision"] if state_raw else 0
            ),
            "target_state_revision": target_revision,
            "rebound_count": rebound_count,
            "old_tuple": list(binding.old_tuple),
            "new_tuple": list(new_tuple),
            "journal_sha256": binding.journal_hash,
            "head_sha256": binding.head_hash,
        }
        ack_payload = {k: v for k, v in preview.items() if k != "completion_state"}
        ack = hashlib.sha256(_encoded(ack_payload)).hexdigest()
        preview["ack_sha256"] = ack
        relative = f"{RECOVERY_PREVIEWS}/{preview_id}.json"
        _atomic(repo, relative, _encoded(preview), immutable=True)
        return {
            "success": True,
            "state": "previewed",
            "preview_required": True,
            "preview_id": preview_id,
            "ack_sha256": ack,
            "expires_at": preview["expires_at"],
            "receipt_id": binding.receipt_id,
            "expected_revision": preview["expected_revision"],
            "pending_sha256": binding.pending_hash,
            "source_state_sha256": preview["source_state_sha256"],
            "target_state_sha256": preview["target_state_sha256"],
            "rebound_count": rebound_count,
            "old_conversation_id": binding.old_tuple[0],
            "client_id": client_id,
            "profile_id": profile_id,
            "new_conversation_id": new_conversation_id,
            "recovery_action": (
                "caller-attested local operator action; not owner authentication "
                "or enterprise authorization"
            ),
        }


class _FocusRecoveryBinding(NamedTuple):
    receipt_id: str
    pending_hash: str | None
    old_tuple: tuple
    outcome: str
    expected_revision: int
    journal_hash: str | None
    head_hash: str | None


def _pending_recovery_binding(repo, pending, state_raw, client_id, profile_id):
    receipt = _decoded(pending)
    _validate_receipt(receipt, repo)
    pending_hash = hashlib.sha256(pending).hexdigest()
    receipt_id = receipt["receipt_id"]
    old_tuple = (
        receipt.get("conversation_id"),
        receipt.get("client_id"),
        receipt.get("profile_id"),
    )
    journal_path = f"{RECOVERY_JOURNAL}/{receipt_id}.json"
    journal_raw = _read(repo, journal_path, maximum=MAX_BYTES * 4)
    outcome = _recovery_outcome(repo, receipt) if journal_raw is None else ""
    if journal_raw is not None:
        journal = _decoded(journal_raw)
        if (
            journal.get("pending_sha256") != pending_hash
            or journal.get("receipt_id") != receipt_id
        ):
            raise TaskFocusError(
                "Focus recovery journal does not match pending receipt"
            )
        current_hash = _hash_or_none(state_raw)
        if current_hash == journal.get("target_state_sha256"):
            old_tuple = tuple(journal["new_tuple"])
            outcome = journal["outcome"]
        elif current_hash != journal.get("source_state_sha256"):
            raise TaskFocusError("Focus state drifted after recovery journal")
        else:
            outcome = journal["outcome"]
    if (receipt.get("client_id"), receipt.get("profile_id")) != (
        client_id,
        profile_id,
    ):
        raise TaskFocusError("Focus recovery stable client/profile mismatch")
    journal_hash = hashlib.sha256(journal_raw).hexdigest() if journal_raw else None
    head_raw = _read(repo, RECOVERY_HEAD)
    expected_focus_revision = receipt["revision"]
    return _FocusRecoveryBinding(
        receipt_id,
        pending_hash,
        old_tuple,
        outcome,
        expected_focus_revision,
        journal_hash,
        _hash_or_none(head_raw) if head_raw else None,
    )


def _completed_recovery_binding(repo, state_raw, client_id, profile_id):
    head_raw = _read(repo, RECOVERY_HEAD)
    if head_raw is None or state_raw is None:
        return None
    head = _decoded(head_raw)
    current_hash = _hash_or_none(state_raw)
    receipt_id, head_outcome, expected_focus_revision, head_pending_hash = (
        _read_head_metadata(head)
    )
    outcome = head_outcome
    pending_hash = head_pending_hash
    journal_path = f"{RECOVERY_JOURNAL}/{receipt_id}.json"
    journal_raw = _read(repo, journal_path, maximum=MAX_BYTES * 4)
    if head.get("state_sha256") == current_hash:
        old_tuple = tuple(head.get("current_tuple", ()))
    elif (
        journal_raw is not None
        and _decoded(journal_raw).get("target_state_sha256") == current_hash
    ):
        journal = _decoded(journal_raw)
        old_tuple = tuple(journal.get("new_tuple", ()))
        journal_outcome = journal.get("outcome")
        journal_revision = journal.get("target_state_revision")
        if (
            not isinstance(journal_outcome, str)
            or journal_outcome not in {"applied", "cancelled"}
            or type(journal_revision) is not int
        ):
            raise TaskFocusError("Invalid recovery journal metadata")
        outcome = journal_outcome
        expected_focus_revision = journal_revision
    else:
        raise TaskFocusError("Recovered focus state changed after its receipt")
    if len(old_tuple) != 3 or old_tuple[1:] != (client_id, profile_id):
        raise TaskFocusError("Focus recovery stable client/profile mismatch")
    journal_hash = hashlib.sha256(journal_raw).hexdigest() if journal_raw else None
    return _FocusRecoveryBinding(
        receipt_id,
        pending_hash,
        old_tuple,
        outcome,
        expected_focus_revision,
        journal_hash,
        _hash_or_none(head_raw) if head_raw else None,
    )


def _read_head_metadata(head):
    receipt_id = head.get("receipt_id")
    head_outcome = head.get("outcome")
    expected_focus_revision = head.get("revision")
    head_pending_hash = head.get("pending_sha256")
    if head.get("owner") != OWNER or head.get("kind") != "restart_recovery_head":
        raise TaskFocusError("Invalid restart recovery head")
    if (
        not isinstance(receipt_id, str)
        or ID_PATTERN.fullmatch(receipt_id) is None
        or not isinstance(head_outcome, str)
        or head_outcome not in {"applied", "cancelled"}
        or type(expected_focus_revision) is not int
        or (head_pending_hash is not None and not isinstance(head_pending_hash, str))
    ):
        raise TaskFocusError("Invalid restart recovery head metadata")
    return receipt_id, head_outcome, expected_focus_revision, head_pending_hash


def _recovery_outcome(repo: Path, receipt: JsonObject) -> str:
    current = _read(repo, STATE)
    actual = _hash_or_none(current)
    if actual == receipt.get("post_hash"):
        if current is None:
            raise TaskFocusError("Recovery postimage is unavailable")
        state = _decoded(current)
        _validate(state, repo)
        if state["revision"] != receipt["revision"]:
            raise TaskFocusError("Recovery postimage revision mismatch")
        return "applied"
    if actual == receipt.get("pre_hash"):
        return "cancelled"
    raise TaskFocusError("Focus recovery refused after state drift")


def acknowledge_focus_recovery(
    repo_scope: Path | str,
    *,
    preview_id: str,
    acknowledgement: str,
    receipt_id: str,
    expected_revision: int,
    client_id: str,
    profile_id: str | None,
    new_conversation_id: str,
) -> JsonObject:
    """Complete a recovery/rebind idempotently, unlinking PENDING last."""
    repo = _canonical_repo(repo_scope)
    if (
        not isinstance(preview_id, str)
        or re.fullmatch(r"focus-recovery-[a-f0-9]{32}", preview_id) is None
    ):
        raise TaskFocusError("Invalid focus recovery preview identity")
    relative = f"{RECOVERY_PREVIEWS}/{preview_id}.json"
    with _focus_lock(repo):
        preview, preview_raw = _recovery_preview_ack(
            repo,
            relative,
            preview_id,
            acknowledgement,
            receipt_id,
            expected_revision,
            new_conversation_id,
            client_id,
            profile_id,
        )
        pending, receipt = _recovery_pending_receipt(
            repo, preview, receipt_id, expected_revision
        )

        journal_path = f"{RECOVERY_JOURNAL}/{receipt_id}.json"
        journal_raw = _read(repo, journal_path, maximum=MAX_BYTES * 4)
        state_raw = _read(repo, STATE)
        source_hash = preview["source_state_sha256"]
        target_hash = preview["target_state_sha256"]
        state_hash = _hash_or_none(state_raw)
        target_raw, target_to_write = _recovery_target(
            repo, preview, state_raw, state_hash, source_hash, target_hash
        )

        journal = {
            "owner": OWNER,
            "schema_version": 1,
            "kind": "restart_recovery_completion_journal",
            "preview_id": preview_id,
            "pending_sha256": preview["pending_sha256"],
            "receipt_id": receipt_id,
            "expected_revision": expected_revision,
            "outcome": preview["outcome"],
            "source_state_sha256": source_hash,
            "target_state_sha256": target_hash,
            "source_state_revision": preview["source_state_revision"],
            "target_state_revision": preview["target_state_revision"],
            "source_state_base64": (
                base64.b64encode(state_raw).decode() if state_raw is not None else None
            ),
            "target_state_base64": (
                base64.b64encode(target_raw).decode()
                if target_raw is not None
                else None
            ),
            "old_tuple": preview["old_tuple"],
            "new_tuple": preview["new_tuple"],
            "rebound_count": preview["rebound_count"],
        }
        journal = _persist_recovery_journal(
            repo,
            journal_path,
            journal_raw,
            journal,
            preview,
            state_hash,
            source_hash,
            target_hash,
        )

        if target_to_write is not None:
            _atomic(repo, STATE, target_to_write, expected_preimage=state_raw)
        if _hash_or_none(_read(repo, STATE)) != target_hash:
            raise TaskFocusError("Focus recovery target did not persist")

        audit_path = _publish_recovery_receipts(
            repo, preview, journal, receipt, target_hash
        )
        if preview.get("completion_state") != "completed":
            completed = _encoded({**preview, "completion_state": "completed"})
            _atomic(repo, relative, completed, expected_preimage=preview_raw)
        if pending is not None:
            _unlink_pending(repo, pending)
        return {
            "success": True,
            "state": preview["outcome"],
            "rebound_count": preview["rebound_count"],
            "state_revision": preview["target_state_revision"],
            "recovery_receipt_path": audit_path,
        }


def _recovery_preview_ack(
    repo,
    relative,
    preview_id,
    acknowledgement,
    receipt_id,
    expected_revision,
    new_conversation_id,
    client_id,
    profile_id,
):
    preview_raw = _read(repo, relative)
    if preview_raw is None:
        raise TaskFocusError("Unknown focus recovery preview")
    preview = _decoded(preview_raw)
    if preview.get("preview_id") != preview_id:
        raise TaskFocusError("Unknown focus recovery preview")
    ack_payload = {
        k: v for k, v in preview.items() if k not in {"ack_sha256", "completion_state"}
    }
    expected_ack = preview.get("ack_sha256")
    if (
        not isinstance(expected_ack, str)
        or not isinstance(acknowledgement, str)
        or not hmac.compare_digest(expected_ack, acknowledgement)
        or not hmac.compare_digest(
            expected_ack, hashlib.sha256(_encoded(ack_payload)).hexdigest()
        )
    ):
        raise TaskFocusError("Focus recovery acknowledgement mismatch")
    if (
        preview.get("expires_at", 0) <= int(time.time())
        and preview.get("completion_state") != "completed"
    ):
        raise TaskFocusError("Focus recovery preview has expired")
    if (
        preview.get("receipt_id") != receipt_id
        or preview.get("expected_revision") != expected_revision
        or preview.get("new_tuple") != [new_conversation_id, client_id, profile_id]
    ):
        raise TaskFocusError("Focus recovery live handle or receipt identity mismatch")
    return preview, preview_raw


def _recovery_pending_receipt(repo, preview, receipt_id, expected_revision):
    pending = _read(repo, PENDING, maximum=MAX_BYTES * 4)
    receipt: JsonObject | None = None
    if preview["mode"] == "pending_recovery":
        if (
            pending is not None
            and hashlib.sha256(pending).hexdigest() != preview["pending_sha256"]
        ):
            raise TaskFocusError("Pending focus transaction changed after preview")
        if pending is None and preview.get("completion_state") != "completed":
            raise TaskFocusError(
                "Pending focus transaction disappeared before completion"
            )
        receipt = _decoded(pending) if pending is not None else None
        if receipt is not None:
            _validate_receipt(receipt, repo)
            if (
                receipt["receipt_id"] != receipt_id
                or receipt["revision"] != expected_revision
            ):
                raise TaskFocusError("Focus recovery receipt or revision mismatch")
    elif preview["mode"] != "rebind_existing" or pending is not None:
        raise TaskFocusError("Focus recovery mode changed after preview")
    return pending, receipt


def _recovery_target(repo, preview, state_raw, state_hash, source_hash, target_hash):
    if state_hash == source_hash:
        target_raw, count, target_revision = _rebind_focus_state(
            repo,
            state_raw,
            tuple(preview["old_tuple"]),
            tuple(preview["new_tuple"]),
            preview["created_at"],
        )
        if (
            _hash_or_none(target_raw) != target_hash
            or count != preview["rebound_count"]
            or target_revision != preview["target_state_revision"]
        ):
            raise TaskFocusError("Focus recovery target changed after preview")
    elif state_hash == target_hash:
        target_raw = state_raw
    else:
        raise TaskFocusError("Focus state drifted after recovery preview")
    target_to_write: bytes | None = None
    if state_hash == source_hash and target_raw != state_raw:
        if target_raw is None:
            raise TaskFocusError("Focus recovery target state is unavailable")
        target_to_write = target_raw
    return target_raw, target_to_write


def _persist_recovery_journal(
    repo,
    journal_path,
    journal_raw,
    journal,
    preview,
    state_hash,
    source_hash,
    target_hash,
):
    journal_bytes = _encoded(journal)
    preview_id = preview["preview_id"]
    if state_hash == target_hash and target_hash != source_hash:
        if journal_raw is None or _decoded(journal_raw).get("preview_id") != preview_id:
            raise TaskFocusError("Focus target has no matching completion journal")
        journal = _decoded(journal_raw)
    elif journal_raw is None:
        if preview.get("journal_sha256") is not None:
            raise TaskFocusError("Focus recovery journal disappeared after preview")
        _atomic(repo, journal_path, journal_bytes, immutable=True)
    elif _decoded(journal_raw).get("preview_id") == preview_id:
        if journal_raw != journal_bytes:
            raise TaskFocusError("Focus recovery journal changed after acknowledgement")
    else:
        if _hash_or_none(journal_raw) != preview.get("journal_sha256"):
            raise TaskFocusError("Focus recovery journal changed after preview")
        _atomic(repo, journal_path, journal_bytes, expected_preimage=journal_raw)
    return journal


def _publish_recovery_receipts(repo, preview, journal, receipt, target_hash):
    receipt_id = preview["receipt_id"]
    preview_id = preview["preview_id"]
    normal_receipt_path = f".agents/working/receipts/{receipt_id}.json"
    if preview["mode"] == "pending_recovery" and receipt is not None:
        normal_receipt = _encoded({**receipt, "state": preview["outcome"]})
        _atomic(repo, normal_receipt_path, normal_receipt, immutable=True)
    elif _read(repo, normal_receipt_path, maximum=MAX_BYTES * 4) is None:
        raise TaskFocusError("Original focus recovery receipt is missing")
    audit = {
        **journal,
        "kind": "restart_recovery_rebind_receipt",
        "original_receipt_id": journal["receipt_id"],
        "receipt_id": preview_id,
        "old_conversation_id": journal["old_tuple"][0],
        "old_client_id": journal["old_tuple"][1],
        "old_profile_id": journal["old_tuple"][2],
        "new_conversation_id": journal["new_tuple"][0],
        "new_client_id": journal["new_tuple"][1],
        "new_profile_id": journal["new_tuple"][2],
        "completed_at": preview["created_at"],
    }
    audit_path = f".agents/working/receipts/{preview_id}.json"
    _atomic(repo, audit_path, _encoded(audit), immutable=True)
    head = {
        "owner": OWNER,
        "schema_version": 1,
        "kind": "restart_recovery_head",
        "receipt_id": receipt_id,
        "pending_sha256": preview["pending_sha256"],
        "outcome": preview["outcome"],
        "state_sha256": target_hash,
        "revision": preview["target_state_revision"],
        "current_tuple": preview["new_tuple"],
        "recovery_receipt_id": preview_id,
    }
    head_raw = _read(repo, RECOVERY_HEAD)
    desired_head = _encoded(head)
    if head_raw != desired_head:
        if _hash_or_none(head_raw) != preview.get("head_sha256"):
            raise TaskFocusError("Recovery head changed after preview")
        _atomic(repo, RECOVERY_HEAD, desired_head, expected_preimage=head_raw)
    return audit_path


def is_text_quoted(text: str, match_text: str | None = None) -> bool:
    from anisguard.controller.context_controller_intent import _quoted_ranges

    ranges = list(_quoted_ranges(text))
    offset = 0
    for line in text.splitlines(keepends=True):
        if line.lstrip().startswith(">"):
            ranges.append((offset, offset + len(line)))
        offset += len(line)
    if match_text is None:
        return bool(text.strip()) and any(
            a <= len(text) - len(text.lstrip()) and len(text.rstrip()) <= b
            for a, b in ranges
        )
    positions = [m.span() for m in re.finditer(re.escape(match_text), text)]
    return bool(positions) and all(
        any(a <= start and end <= b for a, b in ranges) for start, end in positions
    )


def _get_parent_task_snapshot(
    repo: Path, parent_task_id: str, source_paths: tuple[str, ...] = ()
) -> JsonObject:
    raw = _read(repo, "capability_ledger.json", maximum=4 * 1024 * 1024)
    if raw is None:
        raise TaskFocusError("Canonical task ledger is unavailable")
    ledger = _decoded(raw)
    if ledger.get("completion_programme", {}).get("current_task") != parent_task_id:
        raise TaskFocusError("Requested parent is not the canonical current task")
    matches = [
        t
        for t in ledger.get("tasks", [])
        if isinstance(t, dict) and t.get("id") == parent_task_id
    ]
    if len(matches) != 1:
        raise TaskFocusError("Canonical parent task is missing or ambiguous")
    task = matches[0]
    acceptance = _text(task.get("acceptance"), "canonical parent acceptance", 32768)
    action = _text(
        task.get("execution", {}).get("next_action"), "canonical next action", 2048
    )
    paths = list(dict.fromkeys(source_paths))
    if len(paths) > 16:
        raise TaskFocusError("Too many parent source paths")
    hashes = {"capability_ledger.json": hashlib.sha256(raw).hexdigest()}
    for name in paths:
        if name == "capability_ledger.json":
            continue
        content = _read(repo, name, maximum=4 * 1024 * 1024)
        if content is None:
            raise TaskFocusError("Parent source is unavailable")
        hashes[name] = hashlib.sha256(content).hexdigest()
    return {
        "task_id": parent_task_id,
        "title": _text(task.get("title"), "parent title"),
        "acceptance": acceptance,
        "last_verified_action": action,
        "source_hashes": hashes,
    }


def _check_revision(state: JsonObject, expected_revision: int | None) -> None:
    if expected_revision is not None and (
        type(expected_revision) is not int or state["revision"] != expected_revision
    ):
        raise TaskFocusError("Concurrency conflict: focus revision changed")


def _active(
    state: JsonObject,
    interruption_id: str,
    conversation_id: str | None,
    client_id: str | None,
    profile_id: str | None,
) -> JsonObject:
    active: JsonObject = state["active_focus"]
    if not active or active["interruption_id"] != interruption_id:
        raise TaskFocusError("Interruption is not the active focus")
    _identity(active, conversation_id, client_id, profile_id)
    return active


def request_interruption(
    repo_scope: Path | str,
    parent_task_id: str,
    child_focus: str,
    *,
    focus_kind: str = "interrupt",
    conversation_id: str | None = None,
    client_id: str | None = None,
    profile_id: str | None = None,
    owner_source_locator: str | None = None,
    instruction_text: str | None = None,
    return_policy: JsonObject | None = None,
    expected_revision: int | None = None,
    source_paths: tuple[str, ...] = (),
    now: datetime | None = None,
) -> JsonObject:
    repo = _canonical_repo(repo_scope)
    child_focus = _text(child_focus, "child_focus", 160)
    if focus_kind not in FOCUS_KINDS:
        raise TaskFocusError("Invalid focus kind")
    if instruction_text and (
        is_text_quoted(instruction_text)
        or is_text_quoted(instruction_text, child_focus)
    ):
        raise TaskFocusError("Quoted instructions cannot create or alter task focus")
    if (conversation_id is None) != (client_id is None):
        raise TaskFocusError(
            "Conversation and client identities must be bound together"
        )
    if focus_kind == "explain":
        return {
            "success": True,
            "changed": False,
            "state": inspect_focus(
                repo,
                conversation_id=conversation_id,
                client_id=client_id,
                profile_id=profile_id,
            ),
        }
    with _focus_lock(repo):
        state = get_focus_state(repo)
        _check_revision(state, expected_revision)
        if state["active_focus"]:
            _identity(state["active_focus"], conversation_id, client_id, profile_id)
            if (
                not state["active_focus"]["return_policy"]["nested_allowed"]
                or len(state["interruption_stack"]) >= MAX_STACK
            ):
                raise TaskFocusError("Nested focus allowance exceeded")
        snapshot = _get_parent_task_snapshot(repo, parent_task_id, source_paths)
        policy = _interruption_policy(state["revision"], return_policy)
        stamp = _iso_now(now)
        identifier = "int-" + uuid.uuid4().hex[:24]
        active: JsonObject = {
            "interruption_id": identifier,
            "parent_task_id": parent_task_id,
            "child_focus": child_focus,
            "focus_kind": focus_kind,
            "scope": str(repo),
            "conversation_id": conversation_id,
            "client_id": client_id,
            "profile_id": profile_id,
            "owner_source_locator": owner_source_locator,
            "authority": "caller_attested_not_owner_authentication",
            "acceptance_snapshot": snapshot,
            "return_policy": policy,
            "lifecycle_state": "stop_requested",
            "in_flight_receipts": [],
            "denominator_effect": "none",
            "created_at": stamp,
            "updated_at": stamp,
        }
        if focus_kind == "interrupt" and state["active_focus"]:
            state["interruption_stack"].append(state["active_focus"])
        elif focus_kind in {"replace", "cancel"}:
            state["interruption_stack"].clear()
        state["active_focus"] = active
        state["revision"] += 1
        return _write_state_with_receipt(
            repo,
            state,
            f"request_interruption_{focus_kind}",
            now,
            conversation_id=conversation_id,
            client_id=client_id,
            profile_id=profile_id,
        )


def _interruption_policy(revision: int, return_policy: JsonObject | None) -> JsonObject:
    policy = {
        "require_owner_confirmation": True,
        "verify_source_drift": True,
        "expected_parent_revision": revision,
        "on_drift": "refuse",
        "nested_allowed": True,
    }
    if return_policy is not None:
        if not isinstance(return_policy, dict) or set(return_policy) - set(policy):
            raise TaskFocusError("Unsupported return policy fields")
        policy.update(return_policy)
    return policy


def reach_safe_boundary(
    repo_scope: Path | str,
    interruption_id: str,
    *,
    expected_revision: int | None = None,
    conversation_id: str | None = None,
    client_id: str | None = None,
    profile_id: str | None = None,
    now: datetime | None = None,
) -> JsonObject:
    repo = _canonical_repo(repo_scope)
    with _focus_lock(repo):
        state = get_focus_state(repo)
        _check_revision(state, expected_revision)
        active = _active(state, interruption_id, conversation_id, client_id, profile_id)
        if active["lifecycle_state"] != "stop_requested":
            return {"success": True, "changed": False, "state": state}
        active["lifecycle_state"] = "safe_boundary_reached"
        state["revision"] += 1
        return _write_state_with_receipt(
            repo,
            state,
            "reach_safe_boundary",
            now,
            conversation_id=conversation_id,
            client_id=client_id,
            profile_id=profile_id,
        )


def reconcile_operations(
    repo_scope: Path | str,
    interruption_id: str,
    *,
    in_flight_receipts: list[JsonObject] | None = None,
    expected_revision: int | None = None,
    conversation_id: str | None = None,
    client_id: str | None = None,
    profile_id: str | None = None,
    now: datetime | None = None,
) -> JsonObject:
    repo = _canonical_repo(repo_scope)
    with _focus_lock(repo):
        state = get_focus_state(repo)
        _check_revision(state, expected_revision)
        active = _active(state, interruption_id, conversation_id, client_id, profile_id)
        if active["lifecycle_state"] == "stop_requested":
            raise TaskFocusError("Reach the safe boundary before reconciliation")
        if in_flight_receipts is not None:
            if (
                not isinstance(in_flight_receipts, list)
                or len(in_flight_receipts) > 32
                or not all(
                    isinstance(r, dict) and r.get("status") == "reconciled"
                    for r in in_flight_receipts
                )
            ):
                raise TaskFocusError("Operations are not explicitly reconciled")
            active["in_flight_receipts"].extend(copy.deepcopy(in_flight_receipts))
        active["lifecycle_state"] = "operation_reconciled"
        state["revision"] += 1
        return _write_state_with_receipt(
            repo,
            state,
            "reconcile_operations",
            now,
            conversation_id=conversation_id,
            client_id=client_id,
            profile_id=profile_id,
        )


def evaluate_return(
    repo_scope: Path | str,
    interruption_id: str,
    *,
    owner_instruction: str | None = None,
    conversation_id: str | None = None,
    client_id: str | None = None,
    profile_id: str | None = None,
    now: datetime | None = None,
) -> JsonObject:
    repo = _canonical_repo(repo_scope)
    state = get_focus_state(repo)
    active = state["active_focus"]
    if not active or active["interruption_id"] != interruption_id:
        return {"eligible": False, "reason": "interruption_not_active"}
    _identity(active, conversation_id, client_id, profile_id)
    reason = None
    if active["focus_kind"] in {"replace", "cancel"}:
        reason = "parent_return_invalidated"
    elif active["lifecycle_state"] != "operation_reconciled":
        reason = "lifecycle_not_reconciled:" + active["lifecycle_state"]
    elif owner_instruction and (
        is_text_quoted(owner_instruction)
        or re.search(
            r"\b(?:do not|don't|never|avoid)\s+(?:resume|return|continue)\b",
            owner_instruction,
            re.I,
        )
        or any(
            w in owner_instruction.lower()
            for w in (
                "cancel",
                "abandon",
                "stop working on",
                "discard",
                "replace",
                "leave paused",
            )
        )
    ):
        reason = "owner_requested_cancellation"
    elif active["return_policy"]["require_owner_confirmation"] and not (
        owner_instruction
        and re.fullmatch(
            r"(?:please\s+)?(?:resume|continue|return\s+to)(?:\s+(?:the\s+)?(?:parent\s+task|task|T[0-9]+))?[.!\s]*",
            owner_instruction.strip(),
            re.I,
        )
    ):
        reason = "owner_confirmation_required"
    elif owner_instruction and any(
        task_id.upper() != active["parent_task_id"].upper()
        for task_id in re.findall(r"\bT[0-9]+\b", owner_instruction, re.I)
    ):
        reason = "owner_return_target_mismatch"
    drift = []
    for path, expected in active["acceptance_snapshot"]["source_hashes"].items():
        raw = _read(repo, path, maximum=4 * 1024 * 1024)
        current = hashlib.sha256(raw).hexdigest() if raw is not None else None
        if current != expected:
            drift.append(
                {"path": path, "expected_hash": expected, "current_hash": current}
            )
    if drift and reason is None:
        reason = "source_drift_detected"
    return {
        "eligible": reason is None,
        "reason": reason or "return_conditions_satisfied",
        "interruption_id": interruption_id,
        "parent_task_id": active["parent_task_id"],
        "has_drift": bool(drift),
        "drift_paths": drift,
        "acceptance_snapshot": active["acceptance_snapshot"],
    }


def resume_parent(
    repo_scope: Path | str,
    interruption_id: str,
    *,
    force: bool = False,
    owner_instruction: str | None = None,
    expected_revision: int | None = None,
    conversation_id: str | None = None,
    client_id: str | None = None,
    profile_id: str | None = None,
    now: datetime | None = None,
) -> JsonObject:
    repo = _canonical_repo(repo_scope)
    if force:
        raise TaskFocusError("Force cannot bypass owner, lifecycle or drift checks")
    with _focus_lock(repo):
        state = get_focus_state(repo)
        _check_revision(state, expected_revision)
        _active(state, interruption_id, conversation_id, client_id, profile_id)
        evaluation = evaluate_return(
            repo,
            interruption_id,
            owner_instruction=owner_instruction,
            conversation_id=conversation_id,
            client_id=client_id,
            profile_id=profile_id,
            now=now,
        )
        if not evaluation["eligible"]:
            raise TaskFocusError("Cannot resume parent task: " + evaluation["reason"])
        state["active_focus"] = (
            state["interruption_stack"].pop() if state["interruption_stack"] else None
        )
        state["revision"] += 1
        return _write_state_with_receipt(
            repo,
            state,
            "resume_parent",
            now,
            conversation_id=conversation_id,
            client_id=client_id,
            profile_id=profile_id,
        )


def cancel_focus(
    repo_scope: Path | str,
    interruption_id: str,
    *,
    owner_instruction: str | None = None,
    expected_revision: int | None = None,
    conversation_id: str | None = None,
    client_id: str | None = None,
    profile_id: str | None = None,
    now: datetime | None = None,
) -> JsonObject:
    repo = _canonical_repo(repo_scope)
    with _focus_lock(repo):
        state = get_focus_state(repo)
        _check_revision(state, expected_revision)
        active = _active(state, interruption_id, conversation_id, client_id, profile_id)
        if active["lifecycle_state"] != "operation_reconciled":
            raise TaskFocusError("Cancellation requires operation reconciliation")
        if state["interruption_stack"]:
            evaluation = evaluate_return(
                repo,
                interruption_id,
                owner_instruction=owner_instruction,
                conversation_id=conversation_id,
                client_id=client_id,
                profile_id=profile_id,
            )
            if not evaluation["eligible"]:
                raise TaskFocusError("Cannot restore parent: " + evaluation["reason"])
        state["active_focus"] = (
            state["interruption_stack"].pop() if state["interruption_stack"] else None
        )
        state["revision"] += 1
        return _write_state_with_receipt(
            repo,
            state,
            "cancel_focus",
            now,
            conversation_id=conversation_id,
            client_id=client_id,
            profile_id=profile_id,
        )


def reverse_focus(
    repo_scope: Path | str,
    receipt_id: str,
    *,
    expected_revision: int | None = None,
    conversation_id: str | None = None,
    client_id: str | None = None,
    profile_id: str | None = None,
    now: datetime | None = None,
) -> JsonObject:
    """Restore only the receipt-bound postimage, retaining a new reversal receipt."""
    repo = _canonical_repo(repo_scope)
    if not isinstance(receipt_id, str) or not ID_PATTERN.fullmatch(receipt_id):
        raise TaskFocusError("Invalid reversal receipt id")
    with _focus_lock(repo):
        state = get_focus_state(repo)
        _check_revision(state, expected_revision)
        raw = _read(
            repo, f".agents/working/receipts/{receipt_id}.json", maximum=MAX_BYTES * 4
        )
        if raw is None:
            raise TaskFocusError("Missing reversal receipt")
        receipt = _decoded(raw)
        if receipt.get("kind") == "restart_recovery_rebind_receipt":
            return _reverse_focus_rebind(
                repo,
                state,
                receipt,
                receipt_id,
                now,
                conversation_id,
                client_id,
                profile_id,
            )
        if receipt.pop("state", None) != "applied":
            raise TaskFocusError("Only an applied receipt can be reversed")
        _validate_receipt(receipt, repo)
        if (
            state.preimage is None
            or hashlib.sha256(state.preimage).hexdigest() != receipt["post_hash"]
        ):
            raise TaskFocusError("Focus reversal refused after drift")
        basic_prior: JsonObject = (
            _decoded(base64.b64decode(receipt["preimage_base64"]))
            if receipt["preimage_base64"] is not None
            else _default_focus_state(repo)
        )
        bound = state["active_focus"] or basic_prior.get("active_focus")
        if bound:
            _identity(bound, conversation_id, client_id, profile_id)
        revision = state["revision"] + 1
        state.clear()
        state.update(basic_prior)
        state["revision"] = revision
        return _write_state_with_receipt(
            repo,
            state,
            "reverse_focus",
            now,
            conversation_id=conversation_id,
            client_id=client_id,
            profile_id=profile_id,
        )


def _reverse_focus_rebind(
    repo, state, receipt, receipt_id, now, conversation_id, client_id, profile_id
):
    prior = _read_focus_rebind_preimage(
        repo, state, receipt, receipt_id, conversation_id, client_id, profile_id
    )
    state.clear()
    state.update(prior)
    state["revision"] = _decoded(state.preimage)["revision"] + 1
    result = _write_state_with_receipt(
        repo,
        state,
        "reverse_focus",
        now,
        conversation_id=conversation_id,
        client_id=client_id,
        profile_id=profile_id,
    )
    return {
        key: result[key]
        for key in (
            "success",
            "changed",
            "operation",
            "revision",
            "post_hash",
            "receipt_path",
        )
    }


def _read_focus_rebind_preimage(
    repo, state, receipt, receipt_id, conversation_id, client_id, profile_id
):
    if (
        receipt.get("owner") != OWNER
        or receipt.get("schema_version") != 1
        or receipt.get("receipt_id") != receipt_id
        or type(receipt.get("source_state_revision")) is not int
        or type(receipt.get("target_state_revision")) is not int
    ):
        raise TaskFocusError("Invalid recovery rebind receipt")
    if state.preimage is None or hashlib.sha256(
        state.preimage
    ).hexdigest() != receipt.get("target_state_sha256"):
        raise TaskFocusError("Focus recovery reversal refused after drift")
    current = state.get("active_focus")
    if current is not None:
        _identity(current, conversation_id, client_id, profile_id)
    encoded_source = receipt.get("source_state_base64")
    if encoded_source is None:
        source = None
        prior = _default_focus_state(repo)
    else:
        try:
            source = base64.b64decode(encoded_source, validate=True)
        except (TypeError, ValueError) as exc:
            raise TaskFocusError("Invalid recovery rebind preimage") from exc
        if len(source) > MAX_BYTES or hashlib.sha256(source).hexdigest() != receipt.get(
            "source_state_sha256"
        ):
            raise TaskFocusError("Recovery rebind preimage hash mismatch")
        prior = _FocusState(_decoded(source), source)
        _validate(prior, repo)
    if prior["revision"] != receipt["source_state_revision"]:
        raise TaskFocusError("Recovery rebind source revision mismatch")
    return prior
