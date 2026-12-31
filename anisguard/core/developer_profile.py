"""Human developer profiles, multi-user identity routing, and isolated learning paths.

In accordance with owner direction (24 October 2026):
- Distinguishes controller settings profiles (e.g. repository_default, exploratory)
  from human developer identity (e.g. dev-lead, dev-alice).
- Supports up to 5 user profiles per repository registry (MAX_PROFILES_PER_REPO = 5),
  with explicit enterprise expansion.
- Provides isolated learning and circuit storage per profile to prevent cross-over
  between differing user styles and habits.
- Stores persistent profile registry at .agents/working/developer-profiles-v1.json with
  concurrency locking, atomic replacement, and hash-bound receipts.
"""

from __future__ import annotations

import base64
import contextlib
import copy
import hashlib
import importlib
import json
import os
import re
import stat
import uuid
from datetime import datetime, timezone
from pathlib import Path
from types import ModuleType
from typing import Any, Iterator, cast

from anisguard.core.storage_layout import StorageLayoutError, state_path

try:
    fcntl: ModuleType | None = importlib.import_module("fcntl")
except ImportError:
    fcntl = None

SCHEMA_VERSION = 1
MAX_PROFILES_PER_REPO = 5
MAX_LOCAL_PROFILES = MAX_PROFILES_PER_REPO
MAX_BYTES = 128 * 1024
ID_PATTERN = re.compile(r"^[a-z0-9][a-z0-9._-]{0,63}$")
STATE = ".agents/working/developer-profiles-v1.json"
PENDING = ".agents/working/developer-profiles-pending.json"
LEGACY_STATE = ".agents/working/developer-profiles.json"
OWNER = "anisguard-developer-profiles-v1"
JsonObject = dict[str, Any]


class DeveloperProfileError(Exception):
    """Exception for developer profile validation, persistence and routing errors."""


class _ProfileState(dict[str, Any]):
    """Bind an editable state to the exact bytes from which it was read."""

    preimage: bytes | None

    def __init__(self, value: JsonObject, preimage: bytes | None) -> None:
        super().__init__(value)
        self.preimage = preimage


def _utc_now(now: datetime | None = None) -> datetime:
    if now is not None:
        if now.tzinfo is None:
            return now.replace(tzinfo=timezone.utc)
        return now.astimezone(timezone.utc)
    return datetime.now(timezone.utc)


def _iso_now(now: datetime | None = None) -> str:
    return _utc_now(now).isoformat()


def _canonical_repo(repo: str | Path) -> Path:
    path = Path(repo)
    if (
        not path.is_absolute()
        or path.is_symlink()
        or path.resolve() != path
        or not path.is_dir()
    ):
        raise DeveloperProfileError(
            "Repository must be its existing canonical absolute directory"
        )
    return path


def _relative(value: str) -> Path:
    if not isinstance(value, str) or not value or "\\" in value or "\x00" in value:
        raise DeveloperProfileError("Invalid repository-relative profile path")
    path = Path(value)
    if path.is_absolute() or any(p in {".", ".."} for p in value.split("/")):
        raise DeveloperProfileError("Profile path escapes its repository")
    return path


@contextlib.contextmanager
def _directory(repo: Path, relative: str, *, create: bool = False) -> Iterator[int]:
    """Anchor each path component to a directory descriptor without links."""
    if not hasattr(os, "O_NOFOLLOW") or os.open not in os.supports_dir_fd:
        raise DeveloperProfileError(
            "Descriptor-scoped profile IO is unavailable on this platform"
        )
    try:
        target = state_path(repo, relative)
    except StorageLayoutError as exc:
        raise DeveloperProfileError(str(exc)) from exc
    parts = target.parts[1:]
    anchor = Path(target.anchor)
    flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
    try:
        fd = os.open(anchor, flags)
    except OSError as exc:
        raise DeveloperProfileError("Repository directory is unavailable") from exc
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
            raise DeveloperProfileError(
                f"Unsafe profile directory: {relative}"
            ) from exc
        yield fd
    finally:
        os.close(fd)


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
                    raise DeveloperProfileError(
                        "Profile file is linked, nonregular or oversized"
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
                        raise DeveloperProfileError(
                            "Profile file exceeds its byte bound"
                        )
                return b"".join(chunks)
            finally:
                os.close(fd)
    except FileNotFoundError:
        return None
    except OSError as exc:
        raise DeveloperProfileError(f"Unsafe profile file: {relative}") from exc


def _encoded(value: JsonObject) -> bytes:
    try:
        return (
            json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False) + "\n"
        ).encode()
    except (TypeError, ValueError, RecursionError) as exc:
        raise DeveloperProfileError("Invalid profile JSON") from exc


def _decoded(raw: bytes) -> JsonObject:
    try:
        value = json.loads(raw)
    except (ValueError, UnicodeError, RecursionError) as exc:
        raise DeveloperProfileError("Invalid profile JSON") from exc
    if not isinstance(value, dict):
        raise DeveloperProfileError("Profile JSON must be an object")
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
            raise DeveloperProfileError("Immutable profile receipt collision")
        return
    if previous != expected_preimage:
        raise DeveloperProfileError("Profile destination drifted before publication")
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
            if _read(repo, relative, maximum=MAX_BYTES * 4) != previous:
                raise DeveloperProfileError(
                    "Profile destination drifted during publication"
                )
            os.replace(name, path.name, src_dir_fd=directory, dst_dir_fd=directory)
            os.fsync(directory)
        finally:
            try:
                os.unlink(name, dir_fd=directory)
            except FileNotFoundError:
                pass


def _unlink_pending(repo: Path, expected: bytes) -> None:
    if _read(repo, PENDING, maximum=MAX_BYTES * 4) != expected:
        raise DeveloperProfileError("Pending profile receipt drifted")
    with _directory(repo, ".agents/working") as directory:
        os.unlink("developer-profiles-pending.json", dir_fd=directory)
        os.fsync(directory)


@contextlib.contextmanager
def _profile_lock(repo: Path) -> Iterator[None]:
    if fcntl is None:
        raise DeveloperProfileError("Profile writes require a supported process lock")
    with _directory(repo, ".agents/working", create=True) as directory:
        try:
            fd = os.open(
                "developer-profiles.lock",
                os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW,
                0o600,
                dir_fd=directory,
            )
        except OSError as exc:
            raise DeveloperProfileError("Unsafe profile lock") from exc
        try:
            info = os.fstat(fd)
            if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
                raise DeveloperProfileError(
                    "Profile lock must be an unlinked regular file"
                )
            fcntl.flock(fd, fcntl.LOCK_EX)
            try:
                yield
            finally:
                fcntl.flock(fd, fcntl.LOCK_UN)
        finally:
            os.close(fd)


def _default_style_preferences() -> dict[str, Any]:
    return {
        "coding_style": "idiomatic",
        "explanation_detail": "first_principles",
        "test_preference": "rigorous",
        "dependency_preference": "minimal_third_party",
    }


def _validate_profile_item(pid: str, profile: Any) -> dict[str, Any]:
    if not isinstance(profile, dict):
        raise DeveloperProfileError(f"Profile record '{pid}' must be an object")
    if profile.get("profile_id") != pid:
        raise DeveloperProfileError(f"Profile record ID mismatch for '{pid}'")
    display_name = profile.get("display_name")
    if (
        not isinstance(display_name, str)
        or not display_name.strip()
        or len(display_name.strip()) > 128
    ):
        raise DeveloperProfileError(f"Profile '{pid}' missing valid display_name")
    role = profile.get("role")
    if role is not None and (
        not isinstance(role, str) or not role.strip() or len(role.strip()) > 64
    ):
        raise DeveloperProfileError(f"Profile '{pid}' invalid role")
    styles = profile.get("style_preferences")
    if not isinstance(styles, dict):
        raise DeveloperProfileError(f"Profile '{pid}' missing style_preferences object")
    for k, v in styles.items():
        if (
            not isinstance(k, str)
            or not isinstance(v, (str, bool, int, float))
            or len(k) > 64
        ):
            raise DeveloperProfileError(f"Profile '{pid}' invalid style preference {k}")
        if isinstance(v, str) and len(v) > 256:
            raise DeveloperProfileError(f"Profile '{pid}' invalid style preference {k}")
    return profile


def _validate(state: JsonObject, repo: Path) -> None:
    required = {
        "schema_version",
        "owner",
        "repo_scope",
        "active_profile_id",
        "max_profiles",
        "enterprise_mode",
        "profiles",
        "revision",
        "updated_at",
    }
    if set(state) != required:
        raise DeveloperProfileError("Invalid developer profile schema keys")
    if (
        type(state["schema_version"]) is not int
        or state["schema_version"] != SCHEMA_VERSION
        or state["owner"] != OWNER
    ):
        raise DeveloperProfileError("Unsupported developer profile schema or owner")
    if not isinstance(state["repo_scope"], str) or state["repo_scope"] != str(repo):
        raise DeveloperProfileError("Developer profile repo_scope mismatch")
    revision = state["revision"]
    if type(revision) is not int or revision < 1:
        raise DeveloperProfileError("Profile revision must be a positive integer")
    max_p = state["max_profiles"]
    if type(max_p) is not int or isinstance(max_p, bool) or max_p < 1 or max_p > 1000:
        raise DeveloperProfileError(
            "max_profiles must be a positive integer between 1 and 1000"
        )
    if type(state["enterprise_mode"]) is not bool:
        raise DeveloperProfileError("enterprise_mode must be a boolean")
    _validate_profile_roster(state, max_p)


def _validate_profile_roster(state, max_p):
    profiles = state["profiles"]
    if not isinstance(profiles, dict) or not profiles:
        raise DeveloperProfileError(
            "Profiles registry must contain at least one profile"
        )
    for pid, prof in profiles.items():
        if not isinstance(pid, str) or not ID_PATTERN.fullmatch(pid):
            raise DeveloperProfileError(f"Invalid profile ID '{pid}' in registry")
        _validate_profile_item(pid, prof)
    active = state["active_profile_id"]
    if not isinstance(active, str) or active not in profiles:
        raise DeveloperProfileError(
            f"Active profile '{active}' not found in profiles registry"
        )
    if not state.get("enterprise_mode") and len(profiles) > max_p:
        raise DeveloperProfileError(
            f"Per-repository profile capacity exceeded ({len(profiles)} > {max_p})"
        )


def _default_profile_dict(iso: str) -> dict[str, Any]:
    return {
        "profile_id": "default",
        "display_name": "Default Developer",
        "role": "lead_developer",
        "style_preferences": _default_style_preferences(),
        "created_at": iso,
        "updated_at": iso,
    }


def _bootstrap_state(repo: Path, now: datetime | None = None) -> _ProfileState:
    iso = _iso_now(now)
    state = {
        "schema_version": SCHEMA_VERSION,
        "owner": OWNER,
        "repo_scope": str(repo),
        "active_profile_id": "default",
        "max_profiles": MAX_PROFILES_PER_REPO,
        "enterprise_mode": False,
        "profiles": {"default": _default_profile_dict(iso)},
        "revision": 0,
        "updated_at": iso,
    }
    return _ProfileState(state, preimage=None)


def _legacy_profile_state(raw: bytes, repo: Path, now: datetime | None) -> JsonObject:
    """Validate and translate the one supported pre-registry profile format."""
    legacy = _decoded(raw)
    expected = {
        "schema_version",
        "repo_scope",
        "active_profile_id",
        "profiles",
        "max_profiles",
        "enterprise_mode",
        "revision",
        "updated_at",
    }
    if set(legacy) != expected:
        raise DeveloperProfileError("Unsupported legacy developer profile schema")
    if type(legacy["schema_version"]) is not int or legacy["schema_version"] != 1:
        raise DeveloperProfileError("Unsupported legacy developer profile schema")
    if legacy["repo_scope"] != str(repo):
        raise DeveloperProfileError("Legacy developer profile repo_scope mismatch")
    if not isinstance(legacy["profiles"], dict) or not legacy["profiles"]:
        raise DeveloperProfileError("Legacy profiles registry must not be empty")
    if (
        type(legacy["max_profiles"]) is not int
        or not 1 <= legacy["max_profiles"] <= 1000
    ):
        raise DeveloperProfileError("Invalid legacy max_profiles")
    if type(legacy["enterprise_mode"]) is not bool:
        raise DeveloperProfileError("Invalid legacy enterprise_mode")
    if type(legacy["revision"]) is not int or legacy["revision"] < 1:
        raise DeveloperProfileError("Invalid legacy revision")
    if not isinstance(legacy["updated_at"], str) or not legacy["updated_at"]:
        raise DeveloperProfileError("Invalid legacy updated_at")
    active = _validate_legacy_profile_roster(legacy)
    migrated = {
        "schema_version": SCHEMA_VERSION,
        "owner": OWNER,
        "repo_scope": str(repo),
        "active_profile_id": active,
        "max_profiles": legacy["max_profiles"],
        "enterprise_mode": legacy["enterprise_mode"],
        "profiles": copy.deepcopy(legacy["profiles"]),
        "revision": legacy["revision"],
        "updated_at": _iso_now(now),
    }
    _validate(migrated, repo)
    return migrated


def _validate_legacy_profile_roster(legacy):
    for pid, profile in legacy["profiles"].items():
        if not isinstance(pid, str) or not ID_PATTERN.fullmatch(pid):
            raise DeveloperProfileError("Invalid legacy profile ID")
        if (
            not isinstance(profile, dict)
            or set(profile)
            - {
                "profile_id",
                "display_name",
                "role",
                "style_preferences",
                "created_at",
                "updated_at",
            }
            or not {"profile_id", "display_name", "style_preferences"}.issubset(profile)
        ):
            raise DeveloperProfileError(f"Invalid legacy profile record '{pid}'")
        _validate_profile_item(pid, profile)
        for key in ("created_at", "updated_at"):
            if key in profile and (
                not isinstance(profile[key], str) or not profile[key]
            ):
                raise DeveloperProfileError(f"Invalid legacy profile {key} for '{pid}'")
    active = legacy["active_profile_id"]
    if not isinstance(active, str) or active not in legacy["profiles"]:
        raise DeveloperProfileError("Invalid legacy active_profile_id")
    return active


def _get_profiles_state_locked(
    repo: Path, now: datetime | None = None
) -> _ProfileState:
    """Load or migrate profiles while the caller owns the profile lock."""
    raw = _read(repo, STATE)
    if raw is None:
        legacy_raw = _read(repo, LEGACY_STATE)
        if legacy_raw is not None:
            migrated = _ProfileState(
                _legacy_profile_state(legacy_raw, repo, now), preimage=None
            )
            _write_state_with_receipt(
                repo,
                migrated,
                "migrate_legacy_profiles",
                now,
                source_preimage=legacy_raw,
            )
            return _ProfileState(migrated, preimage=_encoded(migrated))
    if raw is None:
        return _bootstrap_state(repo, now)
    state = _decoded(raw)
    _validate(state, repo)
    return _ProfileState(state, preimage=raw)


def get_profiles_state(
    repo_scope: Path | str, now: datetime | None = None
) -> _ProfileState:
    """Read developer profile registry, migrating a validated legacy file if present."""
    repo = _canonical_repo(repo_scope)
    raw = _read(repo, STATE)
    if raw is None and _read(repo, LEGACY_STATE) is not None:
        with _profile_lock(repo):
            return _get_profiles_state_locked(repo, now)
    if raw is None:
        return _bootstrap_state(repo, now)
    state = _decoded(raw)
    _validate(state, repo)
    return _ProfileState(state, preimage=raw)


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
    source_fields = {"source_path", "source_hash", "source_preimage_base64"}
    allowed = required | source_fields | {"state"}
    if (
        set(receipt) - allowed
        or not required.issubset(set(receipt))
        or receipt["owner"] != OWNER
        or receipt["schema_version"] != 1
        or receipt["repo_scope"] != str(repo)
    ):
        raise DeveloperProfileError("Invalid profile recovery receipt schema or owner")
    if "state" in receipt and receipt["state"] not in {
        "pending",
        "applied",
        "cancelled",
    }:
        raise DeveloperProfileError("Invalid profile recovery receipt state")
    revision = receipt["revision"]
    if type(revision) is not int or revision < 1:
        raise DeveloperProfileError("Invalid recovery revision")
    post = receipt["post_hash"]
    if not isinstance(post, str) or re.fullmatch(r"[a-f0-9]{64}", post) is None:
        raise DeveloperProfileError("Invalid recovery postimage hash")
    receipt_id = receipt["receipt_id"]
    if (
        not isinstance(receipt_id, str)
        or re.fullmatch(
            rf"receipt-dev-profile-{revision:04d}-{post[:12]}(?:-[a-f0-9]{{12}})?",
            receipt_id,
        )
        is None
    ):
        raise DeveloperProfileError("Recovery receipt identity mismatch")
    _validate_profile_migration_source(receipt, source_fields, repo)
    _validate_profile_receipt_preimage(receipt, repo, revision)


def _validate_profile_migration_source(receipt, source_fields, repo):
    if receipt.get("operation") == "migrate_legacy_profiles":
        if not source_fields.issubset(receipt):
            raise DeveloperProfileError(
                "Legacy migration receipt is missing its source preimage"
            )
        if receipt["source_path"] != LEGACY_STATE:
            raise DeveloperProfileError("Invalid legacy migration source path")
        try:
            source = base64.b64decode(receipt["source_preimage_base64"], validate=True)
        except (TypeError, ValueError) as exc:
            raise DeveloperProfileError(
                "Invalid legacy source preimage encoding"
            ) from exc
        if (
            len(source) > MAX_BYTES
            or hashlib.sha256(source).hexdigest() != receipt["source_hash"]
        ):
            raise DeveloperProfileError("Legacy source preimage hash mismatch")
        _legacy_profile_state(source, repo, None)
    elif source_fields.intersection(receipt):
        raise DeveloperProfileError("Unexpected legacy source data in profile receipt")


def _validate_profile_receipt_preimage(receipt, repo, revision):
    if receipt["pre_hash"] is None:
        if receipt["preimage_base64"] is not None or (
            revision != 1 and receipt.get("operation") != "migrate_legacy_profiles"
        ):
            raise DeveloperProfileError("Invalid absent recovery preimage")
    else:
        try:
            previous = base64.b64decode(receipt["preimage_base64"], validate=True)
        except (TypeError, ValueError) as exc:
            raise DeveloperProfileError("Invalid recovery preimage encoding") from exc
        if (
            len(previous) > MAX_BYTES
            or hashlib.sha256(previous).hexdigest() != receipt["pre_hash"]
        ):
            raise DeveloperProfileError("Recovery preimage hash mismatch")
        parsed = _decoded(previous)
        _validate(parsed, repo)
        if parsed["revision"] != revision - 1:
            raise DeveloperProfileError("Recovery preimage revision mismatch")


def _write_state_with_receipt(
    repo: Path,
    state: JsonObject,
    operation: str,
    now: datetime | None = None,
    *,
    source_preimage: bytes | None = None,
) -> JsonObject:
    state["updated_at"] = _iso_now(now)
    _validate(state, repo)
    post_bytes = _encoded(state)
    if len(post_bytes) > MAX_BYTES:
        raise DeveloperProfileError(
            f"Serialized profile registry exceeds maximum size "
            f"({len(post_bytes)} > {MAX_BYTES} bytes)"
        )
    post_hash = hashlib.sha256(post_bytes).hexdigest()
    if not isinstance(state, _ProfileState):
        raise DeveloperProfileError("Profile publication requires an observed preimage")
    # None means the destination was observed absent; it must stay absent.
    raw_before = state.preimage
    pre_hash = (
        hashlib.sha256(raw_before).hexdigest() if raw_before is not None else None
    )
    preimage_b64 = (
        base64.b64encode(raw_before).decode("ascii") if raw_before is not None else None
    )
    nonce = uuid.uuid4().hex[:12]
    receipt_id = f"receipt-dev-profile-{state['revision']:04d}-{post_hash[:12]}-{nonce}"
    receipt_relative = f".agents/working/receipts/{receipt_id}.json"
    receipt = {
        "owner": OWNER,
        "schema_version": 1,
        "repo_scope": str(repo),
        "receipt_id": receipt_id,
        "operation": operation,
        "revision": state["revision"],
        "pre_hash": pre_hash,
        "post_hash": post_hash,
        "preimage_base64": preimage_b64,
    }
    if source_preimage is not None:
        receipt.update(
            {
                "source_path": LEGACY_STATE,
                "source_hash": hashlib.sha256(source_preimage).hexdigest(),
                "source_preimage_base64": base64.b64encode(source_preimage).decode(
                    "ascii"
                ),
            }
        )
    _validate_receipt(receipt, repo)
    pending_bytes = _encoded({**receipt, "state": "pending"})
    if source_preimage is not None and _read(repo, LEGACY_STATE) != source_preimage:
        raise DeveloperProfileError("Legacy profile source drifted before migration")
    _atomic(repo, PENDING, pending_bytes)
    _atomic(repo, STATE, post_bytes, expected_preimage=raw_before)
    if source_preimage is not None and _read(repo, LEGACY_STATE) != source_preimage:
        raise DeveloperProfileError("Legacy profile source drifted during migration")
    _atomic(
        repo,
        receipt_relative,
        _encoded({**receipt, "state": "applied"}),
        immutable=True,
    )
    _unlink_pending(repo, pending_bytes)
    return {
        "success": True,
        "changed": True,
        "operation": operation,
        "revision": state["revision"],
        "post_hash": post_hash,
        "receipt_path": receipt_relative,
        "receipt": receipt,
        "state": state,
    }


def recover_profiles(repo_scope: Path | str) -> JsonObject:
    """Finalize only a receipt-bound pre/post state; refuse intervening edits."""
    repo = _canonical_repo(repo_scope)
    with _profile_lock(repo):
        raw = _read(repo, PENDING, maximum=MAX_BYTES * 4)
        if raw is None:
            return {"success": True, "state": "not_required"}
        receipt = _decoded(raw)
        if receipt.get("state") != "pending":
            raise DeveloperProfileError(
                "Pending profile transaction must have pending state"
            )
        _validate_receipt(receipt, repo)
        if receipt.get("operation") == "migrate_legacy_profiles":
            expected_source = base64.b64decode(receipt["source_preimage_base64"])
            if _read(repo, LEGACY_STATE) != expected_source:
                raise DeveloperProfileError(
                    "Legacy profile source drifted during recovery"
                )
        current = _read(repo, STATE)
        actual = hashlib.sha256(current).hexdigest() if current is not None else None
        if actual == receipt.get("post_hash"):
            assert current is not None
            _validate(_decoded(current), repo)
            if _decoded(current)["revision"] != receipt["revision"]:
                raise DeveloperProfileError("Recovery postimage revision mismatch")
            outcome = "applied"
        elif actual == receipt.get("pre_hash"):
            outcome = "cancelled"
        else:
            raise DeveloperProfileError("Profile recovery refused after state drift")
        _atomic(
            repo,
            f".agents/working/receipts/{receipt['receipt_id']}.json",
            _encoded({**receipt, "state": outcome}),
            immutable=True,
        )
        _unlink_pending(repo, raw)
        return {"success": True, "state": outcome}


def reverse_profile(
    repo_scope: Path | str,
    receipt_id: str,
    *,
    expected_revision: int | None = None,
    now: datetime | None = None,
) -> JsonObject:
    """Restore only the receipt-bound preimage, retaining a new reversal receipt."""
    repo = _canonical_repo(repo_scope)
    if not isinstance(receipt_id, str) or not ID_PATTERN.fullmatch(receipt_id):
        raise DeveloperProfileError("Invalid reversal receipt id")
    with _profile_lock(repo):
        state = _get_profiles_state_locked(repo)
        if expected_revision is not None and state["revision"] != expected_revision:
            raise DeveloperProfileError(
                "Concurrency conflict: profile revision changed"
            )
        raw = _read(
            repo, f".agents/working/receipts/{receipt_id}.json", maximum=MAX_BYTES * 4
        )
        if raw is None:
            raise DeveloperProfileError("Missing reversal receipt")
        receipt = _decoded(raw)
        if receipt.pop("state", None) != "applied":
            raise DeveloperProfileError("Only an applied receipt can be reversed")
        _validate_receipt(receipt, repo)
        if receipt["receipt_id"] != receipt_id:
            raise DeveloperProfileError("Recovery receipt filename identity mismatch")
        if (
            state.preimage is None
            or hashlib.sha256(state.preimage).hexdigest() != receipt["post_hash"]
        ):
            raise DeveloperProfileError("Profile reversal refused after drift")
        if receipt["operation"] == "migrate_legacy_profiles":
            source_raw = base64.b64decode(receipt["source_preimage_base64"])
            if _read(repo, LEGACY_STATE) != source_raw:
                raise DeveloperProfileError(
                    "Legacy profile source drifted before reversal"
                )
            prior = _legacy_profile_state(source_raw, repo, now)
            operation = "reverse_migrate_legacy_profiles"
        else:
            prior = (
                _decoded(base64.b64decode(receipt["preimage_base64"]))
                if receipt["preimage_base64"] is not None
                else dict(_bootstrap_state(repo))
            )
            operation = "reverse_profile"
        revision = state["revision"] + 1
        prior["revision"] = revision
        _validate(prior, repo)
        # Publication must use the exact postimage checked above, not a later
        # same-revision edit accepted by rereading a plain dictionary's source.
        prior = _ProfileState(prior, preimage=state.preimage)
        return _write_state_with_receipt(repo, prior, operation, now)


def bootstrap_default_profile(
    repo_scope: str | Path, *, now: datetime | None = None
) -> dict[str, Any]:
    """Persist initial default profile and receipt to disk if missing."""
    repo = _canonical_repo(repo_scope)
    with _profile_lock(repo):
        state = _get_profiles_state_locked(repo, now)
        raw = _read(repo, STATE)
        if raw is not None:
            return state
        legacy_raw = _read(repo, LEGACY_STATE)
        if legacy_raw is not None:
            return {
                "success": True,
                "changed": True,
                "operation": "migrate_legacy_profiles",
                "revision": state["revision"],
                "state": state,
            }
        state = _bootstrap_state(repo, now)
        state["revision"] = 1
        return _write_state_with_receipt(repo, state, "bootstrap_default_profile", now)


def list_profiles(repo_scope: str | Path) -> list[dict[str, Any]]:
    """List all registered developer profiles for this repository."""
    state = get_profiles_state(repo_scope)
    active_id = state.get("active_profile_id", "default")
    result = []
    for pid, prof in state.get("profiles", {}).items():
        item = copy.deepcopy(prof)
        item["is_active"] = pid == active_id
        result.append(item)
    return sorted(result, key=lambda x: (not x["is_active"], x["profile_id"]))


def get_profile(repo_scope: str | Path, profile_id: str) -> dict[str, Any] | None:
    """Retrieve profile details by profile_id."""
    state = get_profiles_state(repo_scope)
    pid = profile_id.strip().lower()
    profile = state.get("profiles", {}).get(pid)
    if profile is None:
        return None
    item = copy.deepcopy(profile)
    item["is_active"] = pid == state.get("active_profile_id")
    return cast(dict[str, Any], item)


def get_active_profile(repo_scope: str | Path) -> dict[str, Any]:
    """Retrieve the currently active developer profile."""
    state = get_profiles_state(repo_scope)
    active_id = state.get("active_profile_id", "default")
    profile = state.get("profiles", {}).get(active_id)
    if profile is None:
        profiles = list(state.get("profiles", {}).values())
        if not profiles:
            raise DeveloperProfileError("No developer profiles available in registry")
        profile = profiles[0]
    item = copy.deepcopy(profile)
    item["is_active"] = True
    return cast(dict[str, Any], item)


def create_profile(
    repo_scope: str | Path,
    profile_id: str,
    display_name: str,
    *,
    role: str = "developer",
    style_preferences: dict[str, Any] | None = None,
    enterprise_mode: bool = False,
    now: datetime | None = None,
) -> dict[str, Any]:
    """Create a new developer profile with isolated learning storage.

    Identity reuse re-attaches to any preserved learning directory, recording
    a new creation receipt in the active registry.
    """
    repo = _canonical_repo(repo_scope)
    pid = profile_id.strip().lower()
    if not ID_PATTERN.fullmatch(pid):
        raise DeveloperProfileError(
            f"Invalid profile_id: '{profile_id}'; must match {ID_PATTERN.pattern}"
        )
    dname = display_name.strip()
    if not dname:
        raise DeveloperProfileError("display_name cannot be empty")
    if enterprise_mode is not None and not isinstance(enterprise_mode, bool):
        raise DeveloperProfileError("enterprise_mode must be a boolean")

    with _profile_lock(repo):
        state = _get_profiles_state_locked(repo, now)
        profiles = state["profiles"]
        if pid in profiles:
            raise DeveloperProfileError(f"Developer profile '{pid}' already exists")

        max_profiles = state.get("max_profiles", MAX_PROFILES_PER_REPO)
        if not enterprise_mode and not state.get("enterprise_mode", False):
            if len(profiles) >= max_profiles:
                msg = (
                    f"Profile capacity reached ({max_profiles} profiles). "
                    "Cannot add more profiles without enterprise licensing/mode."
                )
                raise DeveloperProfileError(msg)

        merged_styles = _default_style_preferences()
        if style_preferences:
            merged_styles.update(style_preferences)

        iso = _iso_now(now)
        new_profile = {
            "profile_id": pid,
            "display_name": dname,
            "role": role.strip() or "developer",
            "style_preferences": merged_styles,
            "created_at": iso,
            "updated_at": iso,
        }
        profiles[pid] = new_profile
        state["revision"] += 1
        if enterprise_mode:
            state["enterprise_mode"] = True

        # Initialize profile-specific isolated learning directory safely.
        profile_learning_dir(repo, pid)
        relative_dir = f".agents/experimental-controller/learning/profiles/{pid}"
        with _directory(repo, relative_dir, create=True):
            pass

        res = _write_state_with_receipt(repo, state, f"create_profile_{pid}", now)
        res["profile"] = new_profile
        return res


def set_active_profile(
    repo_scope: str | Path, profile_id: str, *, now: datetime | None = None
) -> dict[str, Any]:
    """Switch the repository's active developer profile."""
    repo = _canonical_repo(repo_scope)
    pid = profile_id.strip().lower()
    with _profile_lock(repo):
        state = _get_profiles_state_locked(repo, now)
        if pid not in state["profiles"]:
            raise DeveloperProfileError(
                f"Cannot activate unknown developer profile '{pid}'"
            )
        if state["active_profile_id"] == pid:
            return {"success": True, "changed": False, "active_profile_id": pid}

        state["active_profile_id"] = pid
        state["revision"] += 1
        res = _write_state_with_receipt(repo, state, f"set_active_profile_{pid}", now)
        res["active_profile_id"] = pid
        return res


def update_profile(
    repo_scope: str | Path,
    profile_id: str,
    *,
    display_name: str | None = None,
    role: str | None = None,
    style_preferences: dict[str, Any] | None = None,
    now: datetime | None = None,
) -> dict[str, Any]:
    """Update display name, role, or style preferences for a profile."""
    repo = _canonical_repo(repo_scope)
    pid = profile_id.strip().lower()
    with _profile_lock(repo):
        state = _get_profiles_state_locked(repo, now)
        profile = state["profiles"].get(pid)
        if profile is None:
            raise DeveloperProfileError(
                f"Cannot update unknown developer profile '{pid}'"
            )

        if display_name is not None:
            dname = display_name.strip()
            if not dname:
                raise DeveloperProfileError("display_name cannot be empty")
            profile["display_name"] = dname

        if role is not None:
            profile["role"] = role.strip() or profile["role"]

        if style_preferences is not None:
            profile["style_preferences"].update(style_preferences)

        profile["updated_at"] = _iso_now(now)
        state["revision"] += 1
        res = _write_state_with_receipt(repo, state, f"update_profile_{pid}", now)
        res["profile"] = profile
        return res


def delete_profile(
    repo_scope: str | Path, profile_id: str, *, now: datetime | None = None
) -> dict[str, Any]:
    """Delete a developer profile (refusing deletion of the last remaining profile).

    Preserves the isolated learning directory on deletion to avoid destructive
    loss of developer learning history.
    """
    repo = _canonical_repo(repo_scope)
    pid = profile_id.strip().lower()
    with _profile_lock(repo):
        state = _get_profiles_state_locked(repo, now)
        profiles = state["profiles"]
        if pid not in profiles:
            raise DeveloperProfileError(
                f"Cannot delete unknown developer profile '{pid}'"
            )
        if len(profiles) <= 1:
            raise DeveloperProfileError(
                "Cannot delete the only remaining developer profile"
            )

        del profiles[pid]
        if state["active_profile_id"] == pid:
            state["active_profile_id"] = next(iter(profiles))

        state["revision"] += 1
        res = _write_state_with_receipt(repo, state, f"delete_profile_{pid}", now)
        res["deleted_profile_id"] = pid
        return res


def profile_learning_dir(repo_scope: str | Path, profile_id: str) -> Path:
    """Return the dedicated, isolated learning and circuit directory for a profile."""
    repo = _canonical_repo(repo_scope)
    if not isinstance(profile_id, str):
        raise DeveloperProfileError("profile_id must be a string")
    pid = profile_id.strip().lower()
    if not ID_PATTERN.fullmatch(pid) or "/" in pid or "\\" in pid or pid in {".", ".."}:
        raise DeveloperProfileError(f"Invalid profile ID: '{profile_id}'")
    relative = f".agents/experimental-controller/learning/profiles/{pid}"
    try:
        return state_path(repo, relative)
    except StorageLayoutError as exc:
        raise DeveloperProfileError(str(exc)) from exc


def resolve_profile_id(
    repo_scope: str | Path, requested_profile_id: str | None = None
) -> str:
    """Resolve requested profile ID or return the active profile ID."""
    state = get_profiles_state(repo_scope)
    if requested_profile_id is not None:
        req = requested_profile_id.strip().lower()
        if not ID_PATTERN.fullmatch(req) or req not in state.get("profiles", {}):
            raise DeveloperProfileError(
                f"Unknown developer profile '{requested_profile_id}'"
            )
        return req
    return str(state.get("active_profile_id", "default"))
