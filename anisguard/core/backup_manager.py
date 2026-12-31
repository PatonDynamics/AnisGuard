"""Track managed file backups and review or restore changes within a project."""

import datetime
import hashlib
import json
import os
import re
import shutil
import sys
import uuid
from itertools import islice
from pathlib import Path

_UNSET = object()
_SHA256 = re.compile(r"[0-9a-f]{64}")
_CHANGELOG_LIMIT = 1024 * 1024
_RECEIPT_FILE_LIMIT = 8 * 1024 * 1024
_HISTORY_LIMIT = 8
_BASELINE_ANCESTOR_LIMIT = 16


def _read_scoped_file(root, path, maximum_bytes):
    """Use the same bounded, regular-file checks as other scoped state reads."""
    from anisguard.core.storage_layout import StorageLayout

    layout = StorageLayout(root, root, False)
    path = layout.path(path)
    try:
        path.lstat()
    except FileNotFoundError:
        return None
    content = layout.read_bytes(path, maximum_bytes)
    if len(content) > maximum_bytes:
        raise ValueError("Recovery evidence exceeds its read limit")
    return content


def _is_scoped_target(entry, repo):
    target = entry.get("target_path")
    if not isinstance(target, str):
        return False
    path = Path(target)
    return (
        path != repo
        and str(path) == target
        and ".." not in path.parts
        and path.is_relative_to(repo)
    )


def _next_undo_entry(log, repo):
    return next(
        (
            item
            for item in reversed(log)
            if isinstance(item, dict)
            and item.get("status") not in ("reversed", "cancelled")
            and (repo is None or _is_scoped_target(item, repo))
        ),
        None,
    )


def _scoped_receipt_metadata(entry, backup_root):
    operation = entry.get("operation")
    pre_hash, post_hash = entry.get("pre_hash"), entry.get("post_hash")
    if operation == "CREATE":
        return (
            "pre_hash" in entry
            and pre_hash is None
            and isinstance(post_hash, str)
            and bool(_SHA256.fullmatch(post_hash))
        )
    if operation not in ("MODIFY", "DELETE"):
        return False
    backup = entry.get("backup_path")
    return (
        isinstance(pre_hash, str)
        and bool(_SHA256.fullmatch(pre_hash))
        and (
            post_hash is None
            if operation == "DELETE"
            else isinstance(post_hash, str) and bool(_SHA256.fullmatch(post_hash))
        )
        and isinstance(backup, str)
        and Path(backup).is_absolute()
        and Path(backup).parent == backup_root
    )


def _scoped_file_hash(root, value):
    raw = _read_scoped_file(root, Path(value), _RECEIPT_FILE_LIMIT)
    return hashlib.sha256(raw).hexdigest() if raw is not None else None


def _canonical_scope(repo_scope):
    repo = Path(repo_scope)
    if (
        not repo.is_dir()
        or repo.resolve(strict=True) != repo
        or str(repo) != str(repo_scope)
    ):
        raise ValueError("Undo inspection requires an exact repository root")
    return repo


def _baseline_record(repo, candidate):
    target, anchor, digest = (
        candidate[key] for key in ("target_path", "receipt_id", "target_sha256")
    )
    binding = "\0".join((str(repo), target, anchor, digest)).encode("utf-8")
    return {
        "schema_version": 1,
        "kind": "current_baseline",
        "receipt_id": hashlib.sha256(binding).hexdigest(),
        "repo_scope": str(repo),
        "target_path": target,
        "historical_receipt_id": anchor,
        "pre_hash": digest,
        "post_hash": digest,
        "undo_available": False,
    }


def _baseline_scopes(target):
    if not isinstance(target, str):
        return ()
    path = Path(target)
    if not path.is_absolute() or str(path) != target or ".." in path.parts:
        return ()
    return tuple(
        parent
        for parent in islice(path.parents, _BASELINE_ANCESTOR_LIMIT)
        if parent != Path(path.anchor)
    )


class BackupManager:
    """Track reversible file changes made by the local AnisGuard UI."""

    def __init__(self, *, initialize=True):
        self.backup_dir = os.path.join(
            os.environ.get(
                "ANISGUARD_STATE_DIR",
                os.path.join(os.path.expanduser("~"), ".anisguard"),
            ),
            "backups",
        )
        self.changelog_file = os.path.join(self.backup_dir, "changelog.json")
        if initialize:
            os.makedirs(self.backup_dir, exist_ok=True)
            self._init_changelog()

    def _init_changelog(self):
        if not os.path.exists(self.changelog_file):
            with open(self.changelog_file, "w", encoding="utf-8") as f:
                json.dump([], f)

    def load_changelog(self):
        try:
            with open(self.changelog_file, "r", encoding="utf-8") as f:
                return json.load(f)
        except (OSError, json.JSONDecodeError) as exc:
            sys.stderr.write(
                f"[backup_manager] unreadable changelog {self.changelog_file}: {exc}\n"
            )
            return []

    def save_changelog(self, log):
        temporary = self.changelog_file + ".tmp"
        with open(temporary, "w", encoding="utf-8") as f:
            json.dump(log, f, indent=4)
            f.write("\n")
            f.flush()
            os.fsync(f.fileno())
        os.replace(temporary, self.changelog_file)

    def record_change(
        self, operation, target_path, backup_path=None, content_hash=None
    ):
        log = self.load_changelog()
        entry = {
            "id": str(uuid.uuid4()),
            "timestamp": datetime.datetime.now().isoformat(),
            "operation": operation,
            "target_path": target_path,
            "backup_path": backup_path,
            "pre_hash": (
                content_hash
                if content_hash is not None
                else self.hash_file(target_path)
            ),
            "status": "pending",
        }
        log.append(entry)
        self.save_changelog(log)
        return entry

    @staticmethod
    def hash_file(target_path):
        """Return a SHA-256 digest for a regular file, or None when absent."""
        if not os.path.isfile(target_path):
            return None
        digest = hashlib.sha256()
        with open(target_path, "rb") as handle:
            for chunk in iter(lambda: handle.read(1024 * 1024), b""):
                digest.update(chunk)
        return digest.hexdigest()

    def finalize_change(self, change_id):
        """Bind a pending receipt to the exact bytes written by AnisGuard."""
        log = self.load_changelog()
        for entry in reversed(log):
            if entry.get("id") == change_id:
                if entry.get("status") != "pending":
                    return False
                entry["post_hash"] = self.hash_file(entry["target_path"])
                entry["status"] = "ready"
                self.save_changelog(log)
                return True
        return False

    def cancel_change(self, change_id, reason):
        """Retain a failed receipt and backup without making it undoable."""
        log = self.load_changelog()
        for entry in reversed(log):
            if entry.get("id") == change_id:
                if entry.get("status") != "pending":
                    return False
                entry["status"] = "cancelled"
                entry["cancel_reason"] = str(reason)
                self.save_changelog(log)
                return True
        return False

    def backup_file(self, target_path):
        if not os.path.exists(target_path):
            return None
        backup_name = f"{os.path.basename(target_path)}_{uuid.uuid4().hex[:8]}.bak"
        backup_path = os.path.join(self.backup_dir, backup_name)
        shutil.copy2(target_path, backup_path)
        return backup_path

    def _read_undo_preview(self, repo=None):
        unavailable = {
            "success": True,
            "available": False,
            "state": "no_reversible_receipt",
            "message": "No eligible single-file recovery receipt is available.",
            "receipt_family": "backup_manager.single_file",
            "preview_id": None,
        }
        try:
            raw = self._read_undo_changelog(repo)
        except (OSError, ValueError):
            return {
                **unavailable,
                "state": "receipt_read_failed",
                "message": "Recovery receipt could not be read.",
            }, []
        if raw is None:
            return unavailable, []
        changelog_hash = hashlib.sha256(raw).hexdigest()
        try:
            log = json.loads(raw.decode("utf-8"))
        except (ValueError, RecursionError):
            log = None
        if not isinstance(log, list):
            return {
                **unavailable,
                "state": "receipt_invalid",
                "message": "Recovery receipt is not a valid change list; no restore was prepared.",
            }, []
        last_entry = _next_undo_entry(log, repo)
        if last_entry is None:
            return unavailable, log

        preview = self._preview_entry(last_entry, changelog_hash, repo)
        return self._decorate_undo_preview(repo, last_entry, preview, log), log

    def _decorate_undo_preview(self, repo, entry, preview, log):
        if repo is not None and preview["state"] == "ready":
            preview["receipt_history"] = self._same_target_history(log, entry)
        scopes = _baseline_scopes(entry.get("target_path"))
        if not scopes:
            return preview
        digest = preview["target_current_hash"] if repo is not None else None
        candidate = self._baseline_candidate(repo or scopes[0], entry, digest)
        if candidate is None:
            return preview
        if repo in scopes:
            preview["baseline_candidate"] = candidate
        # The same current preimage protects this target in the global and
        # project-scoped reviews. Derive at most 16 exact receipt filenames.
        for ancestor in scopes:
            baseline = self._verified_baseline(ancestor, candidate)
            if baseline is not None:
                return {
                    **preview,
                    "state": "baseline_verified",
                    "available": False,
                    "preview_id": None,
                    "message": "Saved current baseline verified. An undo would leave this file unchanged.",
                    "baseline": baseline,
                    "historical_receipt": {
                        "receipt_id": preview["receipt_id"],
                        "state": preview["state"],
                    },
                }
        return preview

    def _same_target_history(self, log, head):
        history, successor = [], head
        passed_head = False
        for entry in reversed(log):
            if entry is head:
                passed_head = True
            elif (
                passed_head
                and isinstance(entry, dict)
                and entry.get("target_path") == head["target_path"]
            ):
                if entry.get("status") in ("cancelled", "reversed"):
                    continue
                relation = self._historical_relation(entry, successor)
                history.append({"receipt_id": entry.get("id"), **relation})
                successor = (
                    entry if relation["state"] == "superseded_by_later_work" else None
                )
                if len(history) >= _HISTORY_LIMIT:
                    break
        return history

    def _historical_relation(self, entry, successor):
        if entry.get("status") != "ready" or "post_hash" not in entry:
            return {"state": "receipt_not_ready"}
        if (
            successor is None
            or entry["post_hash"] != successor.get("pre_hash")
            or successor.get("pre_hash") == successor["post_hash"]
        ):
            return {"state": "historical_evidence_unresolved"}
        backup_root = Path(self.backup_dir)
        if not entry.get("id") or not _scoped_receipt_metadata(entry, backup_root):
            return {"state": "historical_evidence_unresolved"}
        if entry["operation"] in ("MODIFY", "DELETE"):
            try:
                if (
                    _scoped_file_hash(backup_root, entry["backup_path"])
                    != entry["pre_hash"]
                ):
                    return {"state": "historical_evidence_unresolved"}
            except (OSError, ValueError):
                return {"state": "historical_evidence_unresolved"}
        return {
            "state": "superseded_by_later_work",
            "superseding_receipt_id": successor["id"],
        }

    def _baseline_candidate(self, repo, entry, digest):
        if not isinstance(entry.get("id"), str) or not entry["id"]:
            return None
        if entry.get("status") not in (None, "ready") or entry.get("operation") not in (
            "CREATE",
            "MODIFY",
            "DELETE",
        ):
            return None
        if digest is None:
            try:
                digest = _scoped_file_hash(repo, entry["target_path"])
            except (OSError, ValueError):
                return None
        if digest is not None:
            return {
                "receipt_id": entry["id"],
                "target_path": entry["target_path"],
                "target_sha256": digest,
            }
        return None

    def _baseline_paths(self, record):
        stem = Path(self.backup_dir) / ("baseline-" + record["receipt_id"])
        return stem.with_suffix(".json"), stem.with_suffix(".bak")

    def _verified_baseline(self, repo, candidate):
        record = _baseline_record(repo, candidate)
        receipt_path, preimage_path = self._baseline_paths(record)
        try:
            receipt_path.lstat()
            raw = _read_scoped_file(Path(self.backup_dir), receipt_path, 32768)
            if raw is None or json.loads(raw) != record:
                return None
            if (
                _scoped_file_hash(Path(self.backup_dir), preimage_path)
                != record["pre_hash"]
            ):
                return None
        except (OSError, ValueError, RecursionError):
            return None
        return {
            **record,
            "receipt_path": str(receipt_path),
            "preimage_path": str(preimage_path),
        }

    def snapshot_baseline(self, *, repo_scope, expected):
        """Save exact current bytes for one tracked target without mutating that file."""
        from anisguard.platform.preference_transaction import _locked

        repo = _canonical_scope(repo_scope)
        if repo == Path(repo.anchor):
            raise ValueError("Choose a project folder")
        preview = self.preview_undo(repo_scope=repo)
        candidate = preview.get("baseline_candidate")
        if candidate is None:
            raise ValueError(
                "No exact existing file is eligible for a baseline in this project."
            )
        if expected != candidate:
            raise ValueError(
                "The selected target or current bytes changed. Review the baseline again."
            )
        record = _baseline_record(repo, candidate)
        with _locked(self.changelog_file):

            def verify_current():
                current, _ = self._read_undo_preview(repo)
                if current.get("baseline_candidate") != candidate:
                    raise ValueError(
                        "The tracked target changed before the baseline was saved."
                    )

            verify_current()
            existing = self._verified_baseline(repo, candidate)
            if existing is not None:
                return existing
            self._write_baseline(repo, record, verify_current)
            confirmed = self._verified_baseline(repo, candidate)
            if confirmed is None:
                raise OSError(
                    "Baseline files were retained but their readback could not be verified."
                )
            verify_current()
            return confirmed

    def _write_baseline(self, repo, record, verify_current):
        from anisguard.platform.deployment_transaction import atomic

        receipt_path, preimage_path = self._baseline_paths(record)
        backup_root = Path(self.backup_dir)

        def require_new(path, limit):
            if _read_scoped_file(backup_root, path, limit) is not None:
                raise ValueError("Existing baseline evidence requires manual review.")

        require_new(receipt_path, 32768)
        raw = _read_scoped_file(repo, Path(record["target_path"]), _RECEIPT_FILE_LIMIT)
        if raw is None or hashlib.sha256(raw).hexdigest() != record["pre_hash"]:
            raise ValueError(
                "The tracked target changed before the baseline was saved."
            )
        preimage_hash = _scoped_file_hash(backup_root, preimage_path)
        if preimage_hash not in (None, record["pre_hash"]):
            raise ValueError("An existing baseline preimage requires manual review.")
        if preimage_hash is None:
            atomic(
                preimage_path,
                raw,
                pre_replace=lambda: require_new(preimage_path, _RECEIPT_FILE_LIMIT),
            )

        def verify_before_commit():
            verify_current()
            require_new(receipt_path, 32768)

        atomic(
            receipt_path,
            (json.dumps(record, indent=2) + "\n").encode(),
            pre_replace=verify_before_commit,
        )

    def _read_undo_changelog(self, repo):
        if repo is not None:
            root = Path(self.backup_dir)
            if not root.is_absolute() or root.resolve(strict=False) != root:
                raise ValueError("Backup directory is not canonical")
            if not root.exists():
                return None
            return _read_scoped_file(root, Path(self.changelog_file), _CHANGELOG_LIMIT)
        try:
            with open(self.changelog_file, "rb") as handle:
                return handle.read()
        except FileNotFoundError:
            return None

    def _preview_entry(self, last_entry, changelog_hash, repo):
        receipt_id = last_entry.get("id")
        operation = last_entry.get("operation")
        target_path = last_entry.get("target_path")
        backup_path = last_entry.get("backup_path")
        post_hash = last_entry.get("post_hash")
        pre_hash = last_entry.get("pre_hash")
        backup_root = Path(self.backup_dir)
        verified = repo is None or _scoped_receipt_metadata(last_entry, backup_root)
        try:
            target_hash, backup_hash = self._undo_hashes(
                target_path, backup_path, repo, verified, operation
            )
        except (OSError, ValueError):
            verified = False
            target_hash = backup_hash = None
        state, message = self._undo_state(
            last_entry, target_hash, backup_hash, verified
        )

        binding_fields = (
            str(repo) if repo is not None else "",
            receipt_id,
            operation,
            target_path,
            pre_hash,
            post_hash,
            backup_path,
            backup_hash,
            target_hash,
            changelog_hash,
        )
        preview_id = None
        if state == "ready":
            binding = "\0".join(
                value if isinstance(value, str) else "" for value in binding_fields
            )
            preview_id = hashlib.sha256(binding.encode("utf-8")).hexdigest()
        preview = {
            "success": True,
            "available": state == "ready",
            "state": state,
            "message": message,
            "receipt_family": "backup_manager.single_file",
            "receipt_id": receipt_id,
            "operation": operation,
            "target_path": target_path,
            "target_current_hash": target_hash,
            "recorded_post_hash": post_hash,
            "recorded_pre_hash": pre_hash,
            "restore_source_path": backup_path
            if operation in ("MODIFY", "DELETE")
            else None,
            "restore_source_hash": backup_hash
            if operation in ("MODIFY", "DELETE")
            else None,
            "preview_id": preview_id,
        }
        return preview

    def _undo_hashes(self, target_path, backup_path, repo, verified, operation):
        if repo is None:
            if isinstance(target_path, str) and os.path.islink(target_path):
                raise ValueError("Refused symlink target during undo inspection")
            if isinstance(backup_path, str) and os.path.islink(backup_path):
                raise ValueError("Refused symlink backup during undo inspection")
            return (
                self.hash_file(target_path) if isinstance(target_path, str) else None,
                self.hash_file(backup_path) if isinstance(backup_path, str) else None,
            )
        if not verified:
            return None, None
        if operation == "DELETE" and not Path(target_path).parent.is_dir():
            raise ValueError("Recovery target parent is missing")
        target = _scoped_file_hash(repo, target_path)
        backup = (
            _scoped_file_hash(Path(self.backup_dir), backup_path)
            if operation in ("MODIFY", "DELETE")
            else None
        )
        return target, backup

    @staticmethod
    def _undo_state(entry, target_hash, backup_hash, verified):
        operation = entry.get("operation")
        receipt_id, target_path = entry.get("id"), entry.get("target_path")
        pre_hash, post_hash = entry.get("pre_hash"), entry.get("post_hash")
        if entry.get("status") != "ready" or "post_hash" not in entry:
            return (
                "receipt_not_ready",
                "The newest receipt lacks a verified post-change hash and cannot be restored.",
            )
        if (
            not isinstance(receipt_id, str)
            or not receipt_id
            or not isinstance(target_path, str)
            or not target_path
        ):
            return (
                "receipt_invalid",
                "The newest receipt has no exact file target and cannot be restored.",
            )
        if operation not in ("MODIFY", "CREATE", "DELETE"):
            return (
                "unsupported_operation",
                f"The newest receipt operation {operation!r} is not a supported single-file restore.",
            )
        if not verified:
            return (
                "receipt_invalid",
                "The scoped receipt has incomplete or unreadable target or preimage evidence.",
            )
        if target_hash != post_hash:
            return (
                "target_changed",
                "The target changed after the recorded operation; review is refused and no file was changed.",
            )
        if operation in ("MODIFY", "DELETE") and (
            backup_hash is None or (pre_hash and backup_hash != pre_hash)
        ):
            return (
                "recovery_source_unavailable",
                "The receipt-bound recovery copy is missing or changed; review is refused.",
            )
        if operation == "CREATE" and target_hash is None:
            return (
                "target_missing",
                "The created file is no longer present; no restore is available.",
            )
        return "ready", "Ready to review one verified file change."

    def preview_undo(self, *, repo_scope=None):
        """Inspect one recovery receipt without creating or changing state."""
        repo = _canonical_scope(repo_scope) if repo_scope is not None else None
        preview, _ = self._read_undo_preview(repo)
        return preview

    def undo_last_operation(
        self,
        preview_id=None,
        receipt_id=None,
        expected_post_hash=_UNSET,
        *,
        repo_scope=None,
    ):
        from anisguard.platform.preference_transaction import _locked

        try:
            with _locked(self.changelog_file):
                return self._undo_last_operation(
                    preview_id, receipt_id, expected_post_hash, repo_scope
                )
        except (OSError, ValueError) as error:
            return False, f"Unable to safely complete the restore: {error}"

    def _resolve_undo_log(self, preview_id, receipt_id, expected_post_hash, repo):
        reviewed = (
            preview_id is not None
            or receipt_id is not None
            or expected_post_hash is not _UNSET
        )
        if not reviewed:
            return self.load_changelog(), None
        preview, log = self._read_undo_preview(repo)
        if not preview["available"]:
            return None, preview["message"]
        if (
            preview_id != preview["preview_id"]
            or receipt_id != preview["receipt_id"]
            or expected_post_hash != preview["recorded_post_hash"]
        ):
            return (
                None,
                "The reviewed receipt or file state changed; preview the restore again.",
            )
        return log, None

    def _verify_undo_target(self, last_entry):
        if last_entry.get("status") != "ready" or "post_hash" not in last_entry:
            return (
                "Preserved target: the latest receipt lacks a verified "
                "post-change hash and cannot be reversed automatically."
            )
        target_path = last_entry["target_path"]
        backup_path = last_entry.get("backup_path")
        operation = last_entry["operation"]
        if os.path.islink(target_path) or (backup_path and os.path.islink(backup_path)):
            return (
                "Preserved target: symlink targets or backups cannot be "
                "reversed automatically."
            )
        if self.hash_file(target_path) != last_entry.get("post_hash"):
            return (
                "Preserved target: it changed after AnisGuard's recorded "
                "operation, so automatic reversal was refused."
            )
        if operation in ("MODIFY", "DELETE"):
            expected_pre = last_entry.get("pre_hash")
            actual_backup = (
                self.hash_file(backup_path) if isinstance(backup_path, str) else None
            )
            if actual_backup is None or (
                expected_pre and actual_backup != expected_pre
            ):
                return (
                    "Preserved target: the receipt-bound backup copy is missing "
                    "or changed, so automatic reversal was refused."
                )
        return None

    def _undo_last_operation(
        self, preview_id, receipt_id, expected_post_hash, repo_scope
    ):
        repo = _canonical_scope(repo_scope) if repo_scope is not None else None
        log, error_message = self._resolve_undo_log(
            preview_id, receipt_id, expected_post_hash, repo
        )
        if error_message is not None:
            return False, error_message
        if not log:
            return False, "No operations to undo."

        last_entry = _next_undo_entry(log, repo)
        if last_entry is None:
            return False, "No reversible operations remain."

        refusal = self._verify_undo_target(last_entry)
        if refusal is not None:
            return False, refusal

        target_path = last_entry["target_path"]
        backup_path = last_entry.get("backup_path")
        operation = last_entry["operation"]

        try:
            if not self._restore_undo_target(
                last_entry, target_path, backup_path, operation
            ):
                return (
                    False,
                    f"Preserved target: receipt for {operation} is incomplete.",
                )

            last_entry["status"] = "reversed"
            last_entry["reversed_at"] = datetime.datetime.now().isoformat()
            self.save_changelog(log)
            return (
                True,
                f"Reversed {operation} on {target_path}; displaced content "
                "and recovery backups were preserved.",
            )
        except Exception as exc:
            return False, f"Failed to undo {operation} on {target_path}: {exc}"

    def _restore_undo_target(self, entry, target_path, backup_path, operation):
        if operation == "CREATE":
            if os.path.exists(target_path):
                preserved_name = (
                    f"{os.path.basename(target_path)}_"
                    f"{uuid.uuid4().hex[:8]}.undo-preserved"
                )
                preserved_path = os.path.join(self.backup_dir, preserved_name)
                shutil.move(target_path, preserved_path)
                entry["displaced_path"] = preserved_path
            return True
        if (
            operation not in {"MODIFY", "DELETE"}
            or not backup_path
            or not os.path.exists(backup_path)
        ):
            return False
        if operation == "MODIFY":
            entry["displaced_path"] = self.backup_file(target_path)
        shutil.copy2(backup_path, target_path)
        return True
