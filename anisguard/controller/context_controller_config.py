"""Scoped, versioned controls for the opt-in personal controller.

Handles identify application conversations, never MCP connections or owner
identity. Configuration acknowledgements are caller-visible evidence only.
"""

from __future__ import annotations

import copy

try:
    import fcntl
except ImportError:
    fcntl = None
try:
    import msvcrt
except ImportError:
    msvcrt = None
import hashlib
import json
import os
import re
import threading
import time
import uuid
from contextlib import contextmanager
from pathlib import Path
from typing import Any

from anisguard.core.storage_layout import StorageLayoutError, storage_layout
from anisguard.paths import REPO_ROOT
from context_controller_contract import ControllerError, digest, validate_packet_profile

MODULES = {
    "graph": ("typed_hypergraph",),
    "recall": ("vsa", "fly_sparse"),
    "categories": ("fuzzy_art", "utility_equivalence"),
    "policy": ("rules", "cart", "tsetlin"),
    "contrast": ("reviewed_conditions",),
    "temporal": ("temporal_dirichlet", "successor"),
    "compatibility": ("discrete", "hamiltonian", "port_hamiltonian"),
    "compiled": ("guarded_plan",),
    "feedback": ("record_only", "outcome_bandit"),
    # Disabled by default; active choices are restricted to source retrieval.
    "source_selection": ("bm25", "dense_spatial", "adaptive"),
    "grounding": ("supervised_token_context",),
    "uncertainty": ("probabilistic_circuit",),
    "joint": ("discrete", "hamiltonian", "port_hamiltonian"),
}

DEFAULT_MODULES = {
    name: {"mode": "disabled", "implementation": choices[0], "budget": {}}
    for name, choices in MODULES.items()
}
DEFAULT_MODULES["policy"]["mode"] = "active"

DEFAULT_PROFILE = {
    "schema_version": 2,
    "order": "interpret_first",
    "max_bytes": 32768,
    "max_candidates": 12,
    "max_revisions": 2,
    # The 2500 ms latency target is reported separately from this hard limit.
    # Valid multi-branch requests and durable capture need execution headroom.
    "deadline_ms": 10000,
    "task_guidance": "linear",
    "modules": DEFAULT_MODULES,
}

BUDGET_LIMITS = {
    "max_nodes": (1, 512),
    "max_edges": (1, 2048),
    "max_hops": (0, 8),
    "limit": (1, 32),
    "max_operations": (0, 2_000_000),
    "steps": (1, 4096),
    "step_size": (0.00001, 0.25),
    "damping": (0, 10),
    "max_items": (1, 24),
    "max_cost": (1, 65536),
}

# Every accepted control has an execution-layer consumer. Numeric solvers and
# graph traversal have their own hard bounds; learned/constant-call stages
# share one cumulative operation allowance across all replans of a request.
MODULE_BUDGETS = {
    "graph": {"max_nodes", "max_edges", "max_hops"},
    "recall": {"limit", "max_operations"},
    **{
        name: {"max_operations"}
        for name in (
            "categories",
            "policy",
            "contrast",
            "temporal",
            "compiled",
            "feedback",
            "grounding",
            "uncertainty",
        )
    },
    "compatibility": {"steps", "step_size", "damping", "max_items", "max_cost"},
    "joint": {"steps", "step_size", "damping", "max_items", "max_cost"},
    "source_selection": set(),
}


def merge(base: dict, patch: dict) -> dict:
    result = copy.deepcopy(base)
    for key, value in patch.items():
        if isinstance(value, dict) and isinstance(result.get(key), dict):
            result[key] = merge(result[key], value)
        else:
            result[key] = copy.deepcopy(value)
    return result


def _validate_module_switches(name, options):
    if not isinstance(options, dict) or set(options) - {
        "mode",
        "implementation",
        "budget",
        "replacement",
    }:
        raise ControllerError(f"Invalid module configuration: {name}")
    if options["mode"] not in {"disabled", "active", "shadow"}:
        raise ControllerError(f"Invalid module mode: {name}")
    if options["implementation"] not in MODULES[name]:
        raise ControllerError(f"Unknown implementation: {name}")
    if "replacement" in options and not (
        name == "policy" and options["replacement"] == "rules"
    ):
        raise ControllerError("Only the declared rules policy replacement exists")
    if name == "policy" and options["mode"] == "disabled":
        if options.get("replacement") != "rules":
            raise ControllerError("Disabled policy requires replacement: rules")


def _validate_module_budget(name, budget):
    if not isinstance(budget, dict) or set(budget) - MODULE_BUDGETS[name]:
        raise ControllerError(f"Unknown module budget: {name}")
    for key, number in budget.items():
        low, high = BUDGET_LIMITS[key]
        if name == "joint" and key == "max_items":
            high = 64  # Joint variables include meaning and obligations.
        if (
            isinstance(number, bool)
            or not isinstance(number, (int, float))
            or not low <= number <= high
        ):
            raise ControllerError(f"Invalid module budget: {name}.{key}")
        if key not in {"step_size", "damping"} and type(number) is not int:
            raise ControllerError(f"Integer module budget required: {key}")


def validate_profile(value: dict) -> dict:
    if not isinstance(value, dict) or set(value) - {*DEFAULT_PROFILE, "packet_profile"}:
        raise ControllerError("Unknown controller configuration field")
    cfg = merge(DEFAULT_PROFILE, value)
    if cfg["schema_version"] != 2:
        raise ControllerError("Unsupported controller configuration schema")
    validate_packet_profile(cfg.get("packet_profile", "standard"))
    if not isinstance(cfg["task_guidance"], str) or cfg["task_guidance"] not in {
        "off",
        "context",
        "linear",
    }:
        raise ControllerError("Invalid task guidance mode")
    if cfg["order"] not in {"interpret_first", "recall_first"}:
        raise ControllerError("Unsupported controller order")
    for key, low, high in (
        ("max_bytes", 2048, 49152),
        ("max_candidates", 1, 24),
        ("max_revisions", 0, 2),
        ("deadline_ms", 100, 30000),
    ):
        if type(cfg[key]) is not int or not low <= cfg[key] <= high:
            raise ControllerError(f"Invalid {key}")
    if not isinstance(cfg["modules"], dict) or set(cfg["modules"]) != set(MODULES):
        raise ControllerError("Unknown module or invalid module switchboard")
    for name, options in cfg["modules"].items():
        _validate_module_switches(name, options)
        _validate_module_budget(name, options["budget"])
    return cfg


def _atomic(path: Path, content: bytes) -> None:
    temporary = path.with_name(path.name + ".pending-" + uuid.uuid4().hex)
    with temporary.open("xb") as stream:
        stream.write(content)
        stream.flush()
        os.fsync(stream.fileno())
    temporary.chmod(0o600)
    os.replace(temporary, path)


def _bytes(value: Any) -> bytes:
    return (json.dumps(value, sort_keys=True, indent=2) + "\n").encode()


def _record_profile(record: dict) -> dict:
    """Read the new choice without making older profile readers reject it."""
    raw = record["configuration"]
    if not isinstance(raw, dict):
        raise ControllerError("Invalid controller configuration record")
    if "task_guidance" in record:
        if (
            isinstance(raw, dict)
            and "task_guidance" in raw
            and raw["task_guidance"] != record["task_guidance"]
        ):
            raise ControllerError("Conflicting task guidance fields in control record")
        raw = {**raw, "task_guidance": record["task_guidance"]}
    if "packet_profile" in record:
        if (
            "packet_profile" in raw
            and raw["packet_profile"] != record["packet_profile"]
        ):
            raise ControllerError("Conflicting packet profile fields in control record")
        raw = {**raw, "packet_profile": record["packet_profile"]}
    return validate_profile(raw)


def _profile_record(repo: Path, configuration: dict) -> dict:
    # Older running hosts strictly validate configuration keys but allow record
    # metadata. Preserve that reader while the updated host adopts this field.
    return {
        "owner": "anisguard-experimental-controller-controls-v2",
        "schema_version": 2,
        "repo_scope": str(repo),
        "task_guidance": configuration["task_guidance"],
        **(
            {"packet_profile": configuration["packet_profile"]}
            if "packet_profile" in configuration
            else {}
        ),
        "configuration": {
            k: v
            for k, v in configuration.items()
            if k not in {"task_guidance", "packet_profile"}
        },
    }


class ConfigurationScopes:
    """Own controls only; no source facts, transcripts or personal memory."""

    def _state_path(self, relative: str | Path, *, exists: bool = False) -> Path:
        try:
            return self.storage.path(relative, exists=exists)
        except StorageLayoutError as exc:
            raise ControllerError(str(exc)) from exc

    def __init__(
        self,
        repo_scope: str | Path,
        presets: str | Path | None = None,
        *,
        ttl_s: float = 86400,
        capacity: int = 256,
    ):
        root = Path(repo_scope)
        if not root.is_absolute() or root.is_symlink() or root.resolve() != root:
            raise ControllerError("Configuration requires exact canonical repository")
        if not root.is_dir() or ttl_s <= 0 or capacity < 1:
            raise ControllerError("Invalid scope or handle capacity")
        self.repo = root
        try:
            self.storage = storage_layout(root)
        except StorageLayoutError as exc:
            raise ControllerError(str(exc)) from exc
        info = root.lstat()
        self.root_identity = (info.st_dev, info.st_ino)
        self.ttl_s, self.capacity = ttl_s, capacity
        self.lock = threading.RLock()
        self.handles: dict[str, dict] = {}
        path = (
            Path(presets)
            if presets
            else (REPO_ROOT / "context_controller_presets.json")
        )
        source = json.loads(path.read_text())
        if source.get("schema_version") != 2:
            raise ControllerError("Invalid preset schema")
        self.presets = {
            name: validate_profile(cfg) for name, cfg in source["profiles"].items()
        }
        if source["repository_default"] not in self.presets:
            raise ControllerError("Unknown repository default preset")
        self.store = self._state_path(".agents/experimental-controller/controls")
        self.repository = self.presets[source["repository_default"]]
        self.initial_repository = copy.deepcopy(self.repository)
        self.repository_revision = digest(self.repository)
        self.repository_task_guidance_origin = "built_in_default"
        self._read_repository()

    def _read_repository(self) -> bytes | None:
        self._check_root()
        current = self._state_path(self.store / "current.json")
        if not current.exists():
            self.repository = copy.deepcopy(self.initial_repository)
            self.repository_revision = digest(self.initial_repository)
            self.repository_task_guidance_origin = "built_in_default"
            return None
        raw = self.storage.read_bytes(current, 1024 * 1024)
        record = json.loads(raw)
        if (
            not isinstance(record, dict)
            or record.get("owner") != "anisguard-experimental-controller-controls-v2"
        ):
            raise ControllerError("Refusing unknown repository control material")
        if record.get("repo_scope") != str(self.repo):
            raise ControllerError("Foreign repository configuration")
        self.repository = _record_profile(record)
        self.repository_task_guidance_origin = (
            "saved"
            if "task_guidance" in record or "task_guidance" in record["configuration"]
            else "built_in_default"
        )
        self.repository_revision = digest(record)
        return raw

    def _check_root(self) -> None:
        if self.repo.is_symlink() or self.repo.resolve() != self.repo:
            raise ControllerError("Repository root identity changed")
        info = self.repo.lstat()
        if not self.repo.is_dir() or (info.st_dev, info.st_ino) != self.root_identity:
            raise ControllerError("Repository root identity changed")

    @contextmanager
    def _store_lock(self):
        self._check_root()
        self._state_path(self.store)
        self.store.mkdir(parents=True, exist_ok=True)
        if not self.store.is_dir():
            raise ControllerError("Repository control store must be a directory")
        lock = self._state_path(self.store / "controls.lock")
        descriptor = os.open(
            lock, os.O_CREAT | os.O_RDWR | getattr(os, "O_NOFOLLOW", 0), 0o600
        )
        try:
            if fcntl is not None:
                fcntl.flock(descriptor, fcntl.LOCK_EX)
            elif msvcrt is not None:
                msvcrt.locking(descriptor, msvcrt.LK_LOCK, 1)
            yield
        finally:
            if fcntl is not None:
                fcntl.flock(descriptor, fcntl.LOCK_UN)
            elif msvcrt is not None:
                try:
                    os.lseek(descriptor, 0, os.SEEK_SET)
                    msvcrt.locking(descriptor, msvcrt.LK_UNLCK, 1)
                except OSError:
                    pass
            os.close(descriptor)

    def _get(self, handle: str, client_id: str) -> dict:
        self._check_root()
        row = self.handles.get(handle)
        if row is None or row["expires"] <= time.monotonic():
            raise ControllerError("Unknown or expired conversation handle")
        if row["client_id"] != client_id:
            raise ControllerError("Conversation handle belongs to another client")
        return row

    def open(
        self,
        client_id: str,
        *,
        profile: str | None = None,
        developer_profile_id: str | None = None,
    ) -> dict:
        if not isinstance(client_id, str) or not 1 <= len(client_id) <= 256:
            raise ControllerError("Explicit client identifier required")
        with self.lock:
            expired = [
                h for h, r in self.handles.items() if r["expires"] <= time.monotonic()
            ]
            for handle in expired:
                del self.handles[handle]
            if len(self.handles) >= self.capacity:
                raise ControllerError("Conversation capacity exhausted")
            if profile is not None and profile not in self.presets:
                raise ControllerError("Unknown configuration preset")
            resolved_dev_pid = None
            if developer_profile_id is not None:
                from anisguard.core import developer_profile

                try:
                    resolved_dev_pid = developer_profile.resolve_profile_id(
                        self.repo, developer_profile_id
                    )
                except developer_profile.DeveloperProfileError as err:
                    raise ControllerError(str(err)) from err
            handle = "conversation-" + uuid.uuid4().hex
            self.handles[handle] = {
                "client_id": client_id,
                "profile": profile,
                "developer_profile_id": resolved_dev_pid,
                "patch": {},
                "revision": 0,
                "expires": time.monotonic() + self.ttl_s,
            }
            return self.freeze(handle, client_id)

    def configure(self, handle: str, client_id: str, patch: dict) -> dict:
        with self.lock:
            row = self._get(handle, client_id)
            if not isinstance(patch, dict):
                raise ControllerError(
                    "Conversation configuration patch must be an object"
                )
            patch_copy = copy.deepcopy(patch)
            candidate_profile_id = row.get("developer_profile_id")
            if "developer_profile_id" in patch_copy:
                new_pid = patch_copy.pop("developer_profile_id")
                if new_pid is not None:
                    from anisguard.core import developer_profile

                    try:
                        new_pid = developer_profile.resolve_profile_id(
                            self.repo, new_pid
                        )
                    except developer_profile.DeveloperProfileError as err:
                        raise ControllerError(str(err)) from err
                candidate_profile_id = new_pid

            inherited = patch_copy.get("task_guidance") == "inherit"
            incoming = {
                k: v
                for k, v in patch_copy.items()
                if not (inherited and k == "task_guidance")
            }
            previous = copy.deepcopy(row["patch"])
            if inherited:
                previous.pop("task_guidance", None)
            proposed = merge(previous, incoming)
            self._read_repository()
            base = self.presets[row["profile"]] if row["profile"] else self.repository
            validate_profile(merge(base, proposed))
            if candidate_profile_id != row.get("developer_profile_id"):
                raise ControllerError(
                    "Conversation developer profile identity is frozen"
                )
            row["patch"] = proposed
            row["revision"] += 1
            return self.freeze(handle, client_id)

    def freeze(
        self, handle: str, client_id: str, turn_override: dict | None = None
    ) -> dict:
        with self.lock:
            self._read_repository()
            row = self._get(handle, client_id)
            base = self.presets[row["profile"]] if row["profile"] else self.repository
            if row["profile"]:
                base = {**base, "task_guidance": self.repository["task_guidance"]}
            turn_settings = copy.deepcopy(turn_override) if turn_override else {}
            turn_dev_pid = turn_settings.pop("developer_profile_id", None)
            bound_dev_pid = row.get("developer_profile_id")
            if turn_dev_pid is not None:
                from anisguard.core import developer_profile

                try:
                    turn_dev_pid = developer_profile.resolve_profile_id(
                        self.repo, turn_dev_pid
                    )
                except developer_profile.DeveloperProfileError as err:
                    raise ControllerError(str(err)) from err
                if bound_dev_pid is None:
                    raise ControllerError(
                        "Supplied developer profile is not permitted on an "
                        "unprofiled handle"
                    )
                if turn_dev_pid != bound_dev_pid:
                    raise ControllerError(
                        "Mismatched developer profile identity for bound handle"
                    )
            effective_dev_pid = bound_dev_pid
            effective = validate_profile(
                merge(merge(base, row["patch"]), turn_settings)
            )
            ack = {
                "schema_version": 2,
                "repo_scope": str(self.repo),
                "context_handle": handle,
                "client_id": client_id,
                "repository_revision": self.repository_revision,
                "conversation_revision": row["revision"],
                "profile": row["profile"] or "repository_default",
                "effective_configuration": effective,
                "configuration_id": digest(effective),
                "turn_override_expires_after_request": bool(turn_override),
                "task_guidance_source": (
                    "turn_override"
                    if turn_override and "task_guidance" in turn_override
                    else "conversation_override"
                    if "task_guidance" in row["patch"]
                    else "repository_default"
                ),
                "frozen": True,
                "authority": "caller-attested application controls; not owner identity",
            }
            if effective_dev_pid:
                ack["developer_profile_id"] = effective_dev_pid
            return ack

    def close(self, handle: str, client_id: str) -> dict:
        with self.lock:
            self._get(handle, client_id)
            del self.handles[handle]
            return {"closed": True, "context_handle": handle}

    def preview_repository(self, patch: dict) -> dict:
        with self.lock:
            before = self._read_repository()
            config = validate_profile(merge(self.repository, patch))
            record = _profile_record(self.repo, config)
            after = _bytes(record)
            return {
                "repo_scope": str(self.repo),
                "operation": "repository_configuration",
                "pre_sha256": hashlib.sha256(before).hexdigest() if before else None,
                "post_sha256": hashlib.sha256(after).hexdigest(),
                "preimage": before.decode() if before else None,
                "postimage": after.decode(),
                "preview_id": digest(
                    {"before": before.decode() if before else None, "after": record}
                ),
            }

    def resume_repository(self, receipt_id: str, patch: dict) -> dict:
        """Verify a prior apply when a client retries after losing the response."""
        if (
            not isinstance(receipt_id, str)
            or re.fullmatch(r"[a-f0-9]{64}", receipt_id) is None
        ):
            raise ControllerError("Invalid controller receipt ID")
        target = self.store / "receipts" / (receipt_id + ".json")
        receipt = json.loads(self.storage.read_bytes(target, 1024 * 1024))
        before = self._read_repository()
        if (
            not isinstance(receipt, dict)
            or receipt.get("status") not in ("pending", "applied")
            or before is None
            or hashlib.sha256(before).hexdigest() != receipt.get("post_sha256")
            or any(self.repository.get(key) != value for key, value in patch.items())
        ):
            raise ControllerError("The saved repository configuration has changed")
        return self.apply_repository(
            {key: value for key, value in receipt.items() if key != "status"},
            receipt_id,
            resume_only=True,
        )

    def _validate_repository_preview(self, preview, acknowledgement):
        """Verify the exact reviewed control bytes before creating a receipt."""
        if preview.get("repo_scope") != str(self.repo):
            raise ControllerError("Foreign repository control preview")
        after = preview.get("postimage", "").encode()
        record = json.loads(after)
        if (
            record.get("repo_scope") != str(self.repo)
            or record.get("owner") != "anisguard-experimental-controller-controls-v2"
            or record.get("schema_version") != 2
        ):
            raise ControllerError("Foreign or invalid configuration postimage")
        _record_profile(record)
        before = preview.get("preimage")
        if before is not None and not isinstance(before, str):
            raise ControllerError("Invalid configuration preimage")
        if (
            hashlib.sha256(before.encode()).hexdigest() if before is not None else None
        ) != preview.get("pre_sha256"):
            raise ControllerError("Configuration preimage hash mismatch")
        expected = digest({"before": before, "after": json.loads(after)})
        if acknowledgement != expected or preview.get("preview_id") != expected:
            raise ControllerError(
                "Exact configuration preview acknowledgement required"
            )
        if hashlib.sha256(after).hexdigest() != preview.get("post_sha256"):
            raise ControllerError("Configuration preview corruption")
        return after, expected

    def apply_repository(
        self, preview: dict, acknowledgement: str, *, resume_only: bool = False
    ) -> dict:
        with self.lock, self._store_lock():
            after, expected = self._validate_repository_preview(
                preview, acknowledgement
            )
            self._state_path(self.store)
            target = self._state_path(self.store / "current.json")
            receipt = {**copy.deepcopy(preview), "status": "pending"}
            receipts = self.store / "receipts"
            self._state_path(receipts)
            receipts.mkdir(exist_ok=True)
            if not receipts.is_dir():
                raise ControllerError("Configuration receipts must be a directory")
            path = receipts / (expected + ".json")
            self._state_path(path)
            live = target.read_bytes() if target.exists() else None
            live_hash = hashlib.sha256(live).hexdigest() if live else None
            if path.exists():
                existing = json.loads(path.read_text())
                if any(existing.get(k) != v for k, v in preview.items()):
                    raise ControllerError(
                        "Configuration receipt collision or corruption"
                    )
                if existing.get("status") not in {"pending", "applied"}:
                    raise ControllerError("Configuration receipt already reversed")
                if live_hash == preview["post_sha256"]:
                    existing["status"] = "applied"
                    _atomic(path, _bytes(existing))
                    self._read_repository()
                    return {
                        "status": "applied",
                        "receipt_id": expected,
                        "post_sha256": preview["post_sha256"],
                        "resumed": True,
                    }
            if resume_only or live_hash != preview["pre_sha256"]:
                raise ControllerError("Repository configuration drift")
            _atomic(path, _bytes(receipt))
            _atomic(target, after)
            if (
                hashlib.sha256(target.read_bytes()).hexdigest()
                != preview["post_sha256"]
            ):
                raise ControllerError("Configuration post-write verification failed")
            receipt["status"] = "applied"
            _atomic(path, _bytes(receipt))
            self._read_repository()
            return {
                "status": "applied",
                "receipt_id": expected,
                "post_sha256": receipt["post_sha256"],
            }

    def rollback_repository(self, receipt_id: str, post_ack: str) -> dict:
        with self.lock, self._store_lock():
            if (
                not isinstance(receipt_id, str)
                or len(receipt_id) != 64
                or any(c not in "0123456789abcdef" for c in receipt_id)
            ):
                raise ControllerError("Invalid configuration receipt")
            path = self._state_path(
                self.store / "receipts" / (receipt_id + ".json"),
                exists=True,
            )
            receipt = json.loads(path.read_text())
            if receipt.get("repo_scope") != str(self.repo) or receipt.get(
                "status"
            ) not in {"applied", "rolling_back", "rolled_back"}:
                raise ControllerError("Configuration receipt is not reversible")
            before = receipt["preimage"]
            record = json.loads(receipt["postimage"])
            if (
                digest({"before": before, "after": record}) != receipt_id
                or hashlib.sha256(receipt["postimage"].encode()).hexdigest()
                != receipt["post_sha256"]
                or (
                    hashlib.sha256(before.encode()).hexdigest()
                    if before is not None
                    else None
                )
                != receipt["pre_sha256"]
            ):
                raise ControllerError("Configuration receipt integrity failure")
            if before is not None:
                restored = json.loads(before)
                if (
                    restored.get("owner")
                    != "anisguard-experimental-controller-controls-v2"
                    or restored.get("repo_scope") != str(self.repo)
                    or restored.get("schema_version") != 2
                ):
                    raise ControllerError("Invalid configuration recovery preimage")
                _record_profile(restored)
            else:
                before = _bytes(
                    _profile_record(self.repo, self.initial_repository)
                ).decode()
            target = self._state_path(self.store / "current.json", exists=True)
            current = target.read_bytes()
            current_hash = hashlib.sha256(current).hexdigest()
            restored_hash = hashlib.sha256(before.encode()).hexdigest()
            if (
                post_ack == receipt["post_sha256"]
                and current_hash == restored_hash
                and receipt["status"] in {"rolling_back", "rolled_back"}
            ):
                receipt.update(status="rolled_back", rollback_sha256=restored_hash)
                _atomic(path, _bytes(receipt))
                self._read_repository()
                return {
                    "status": "rolled_back",
                    "receipt_id": receipt_id,
                    "current_sha256": restored_hash,
                    "resumed": True,
                }
            if (
                post_ack != receipt["post_sha256"]
                or hashlib.sha256(current).hexdigest() != post_ack
            ):
                raise ControllerError("Configuration rollback refused after drift")
            # Absence is represented by an explicit disabled override, not
            # deletion of user containers or receipt history.
            receipt["status"] = "rolling_back"
            _atomic(path, _bytes(receipt))
            _atomic(target, before.encode())
            receipt["status"] = "rolled_back"
            receipt["rollback_sha256"] = hashlib.sha256(target.read_bytes()).hexdigest()
            _atomic(path, _bytes(receipt))
            self._read_repository()
            return {
                "status": "rolled_back",
                "receipt_id": receipt_id,
                "current_sha256": receipt["rollback_sha256"],
            }
