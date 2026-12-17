"""Reviewed personal learning over bounded, repository-owned development episodes.

This store is experimental application state, never a repository memory tier.
An episode records the prediction before correction. Preferences and fitted
parameters have separate paths; activation/reversal bind exact state versions.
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
import json
import logging
import os
import re
import subprocess
import threading
import time
import uuid
import zlib
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

from anisguard.controller.context_controller_intent import foreground_text
from anisguard.controller.context_controller_meaning import (
    AXES,
    resolve_meaning,
    validate_meaning,
)
from anisguard.core.storage_layout import StorageLayoutError, storage_layout
from context_controller_contract import (
    REQUIREMENTS,
    ControllerError,
    digest,
    text_field,
)

_LOG = logging.getLogger("anisguard.controller_learning")

OWNER = "anisguard-personal-learning-v1"
MAX_EPISODES = 128
MAX_HOT_EPISODE_FILES = 256
MAX_EXAMPLES = 256
MAX_RECORD_BYTES = 192 * 1024
MAX_IMPROVEMENT_CASES = 16
MAX_REVIEW_EVENTS = 128
SECRET = re.compile(
    r"(?i)(?:-----BEGIN .*PRIVATE KEY|"
    r"\b(?:api[_-]?key|password|access[_-]?token)\s*[:=]\s*\S{8,}|"
    r"\bsk-[a-zA-Z0-9_-]{16,})"
)
_capture_clock = time.perf_counter
_validation_clock = time.perf_counter


def _improvement_dependencies() -> dict[str, str]:
    from anisguard.paths import REPO_ROOT

    root = REPO_ROOT
    names = (
        "anisguard/controller/context_controller_learning.py",
        "anisguard/controller/context_controller_runtime.py",
        "anisguard/controller/context_controller_meaning.py",
        "anisguard/controller/context_controller_policy.py",
        "anisguard/controller/context_controller_config.py",
        "anisguard/controller/context_controller_intent.py",
        "context_controller_contract.py",
    )
    import hashlib

    return {
        name: hashlib.sha256((root / name).read_bytes()).hexdigest() for name in names
    }


def _fit_simple_grounding(
    examples: list[dict], *, repo_scope: str, data_version: str
) -> dict:
    """Lightweight deterministic token-association map over reviewed examples."""
    by_axis: dict[str, list[dict]] = {}
    for ex in examples:
        tokens = sorted(
            set(re.findall(r"[a-z0-9_]{3,}", str(ex.get("text", "")).lower()))
        )
        for axis, value in (ex.get("meaning") or {}).items():
            if axis == "action_authority" or value == "unknown":
                continue
            by_axis.setdefault(axis, []).append({"value": value, "tokens": tokens})
    return {
        "schema_version": 1,
        "kind": "lightweight_grounding_v3",
        "repo_scope": repo_scope,
        "data_version": data_version,
        "axes": by_axis,
    }


def _infer_simple_grounding(
    model: dict, text: str, _context: dict, *, repo_scope: str
) -> dict:
    if not isinstance(model, dict) or model.get("repo_scope") != repo_scope:
        return {"axes": {}, "confidence": {}}
    query_tokens = set(re.findall(r"[a-z0-9_]{3,}", str(text).lower()))
    axes_out: dict[str, str] = {}
    conf_out: dict[str, float] = {}
    for axis, rows in (model.get("axes") or {}).items():
        scores: dict[str, float] = {}
        for row in rows:
            toks = set(row.get("tokens") or ())
            overlap = len(query_tokens & toks)
            denom = max(1, len(query_tokens | toks))
            scores[row["value"]] = (
                scores.get(row["value"], 0.0) + (overlap / denom) + 0.05
            )
        if scores:
            best_val, best_score = max(scores.items(), key=lambda kv: (kv[1], kv[0]))
            axes_out[axis] = best_val
            conf_out[axis] = round(min(1.0, best_score), 4)
    return {"axes": axes_out, "confidence": conf_out}


def _improvement_runtime_identity(engine) -> dict:
    methods = getattr(engine, "methods", None)
    return {
        "methods": digest(methods.to_state() if methods is not None else None),
        "policy": digest(getattr(engine, "policy", None)),
        "uncertainty_prior": digest(getattr(engine, "uncertainty_prior", None)),
        "source_revision": getattr(
            getattr(engine, "native", None), "index_revision", None
        ),
    }


def _fsync_directory(path: Path) -> None:
    """Persist directory-entry changes after atomic publication."""
    descriptor = os.open(path, os.O_RDONLY | getattr(os, "O_DIRECTORY", 0))
    try:
        os.fsync(descriptor)
    finally:
        os.close(descriptor)


def _json(value: Any) -> bytes:
    return (
        json.dumps(value, ensure_ascii=False, sort_keys=True, indent=2, allow_nan=False)
        + "\n"
    ).encode()


def _version(state: dict) -> dict:
    state = copy.deepcopy(state)
    state.pop("version", None)
    return {**state, "version": digest(state)}


def _source_decision_skip_reason(decision: dict) -> str | None:
    if not isinstance(decision, dict):
        raise ControllerError("Source decision receipt must be an object")
    allowed = {
        "schema_version",
        "request_id",
        "context_handle",
        "client_id",
        "mode",
        "status",
        "implementation",
        "chosen_action",
        "propensity",
        "eligible_actions",
        "configuration_id",
        "configuration_sha256",
        "model_version",
        "source_version",
        "learning_version",
        "shadow_strategy",
        "automatic_feedback",
        "feedback_enabled",
        "task_id",
    }
    if set(decision) - allowed or decision.get("schema_version") != 1:
        raise ControllerError("Unknown source decision receipt fields")
    if (
        decision.get("mode") == "disabled"
        or decision.get("status") == "disabled_baseline"
    ):
        return "source_selection_disabled"
    if decision.get("mode") != "active":
        return "source_selection_not_active"
    if decision.get("implementation") != "adaptive":
        return "decision_not_adaptive"
    if decision.get("feedback_enabled") is not True:
        return "outcome_feedback_disabled"
    if decision.get("status") not in {
        "no_reviewed_feedback",
        "no_eligible_retrieval_feedback",
        "reviewed_adaptive_choice",
    }:
        return "decision_not_learning_eligible"
    return None


def _validate_source_execution(execution: dict) -> None:
    fields = {
        "status",
        "source_packet_sha256",
        "native_index_revision",
        "actual_strategy",
        "candidate_count",
        "selected_count",
        "delivered_count",
        "cache_hit",
        "computed_now",
        "dense_vectors_computed",
    }
    if not isinstance(execution, dict) or set(execution) != fields:
        raise ControllerError("Invalid source execution receipt fields")
    if execution.get("status") != "success":
        raise ControllerError("Only a successful retrieval can complete a decision")
    if not re.fullmatch(
        r"[a-f0-9]{64}", str(execution.get("source_packet_sha256", ""))
    ):
        raise ControllerError("Source packet hash is required")
    if (
        not isinstance(execution.get("native_index_revision"), str)
        or not execution["native_index_revision"]
    ):
        raise ControllerError("Native index revision is required")
    if execution.get("actual_strategy") not in {"bm25", "dense_spatial"}:
        raise ControllerError("Actual source strategy is invalid")
    _validate_source_execution_work(execution)


def _validate_source_execution_work(execution: dict) -> None:
    for name in ("candidate_count", "selected_count", "delivered_count"):
        value = execution.get(name)
        if (
            isinstance(value, bool)
            or not isinstance(value, int)
            or not 0 <= value <= 100_000
        ):
            raise ControllerError(f"Invalid source execution {name}")
    if (
        type(execution.get("cache_hit")) is not bool
        or type(execution.get("computed_now")) is not bool
    ):
        raise ControllerError("Source execution cache state must be explicit")
    dense_work = execution.get("dense_vectors_computed")
    if (
        isinstance(dense_work, bool)
        or not isinstance(dense_work, int)
        or not 0 <= dense_work <= 1_000_000
    ):
        raise ControllerError("Invalid source execution dense-work count")
    if execution["cache_hit"] and (execution["computed_now"] or dense_work != 0):
        raise ControllerError("Cached retrieval cannot claim new dense computation")
    if not execution["cache_hit"] and not execution["computed_now"]:
        raise ControllerError("Uncached retrieval must record current computation")


def _source_feedback_receipt_identity(message: dict) -> tuple[str, str, str, str, str]:
    allowed = {
        "decision_id",
        "reward",
        "outcome_type",
        "provenance",
        "scope",
        "task_id",
        "context_handle",
        "client_id",
        "decision_sha256",
        "execution_sha256",
    }
    if not isinstance(message, dict) or set(message) - allowed:
        raise ControllerError("Invalid reviewed source feedback fields")
    decision_id = message.get("decision_id", "")
    if not isinstance(decision_id, str) or not re.fullmatch(
        r"source-decision-[a-f0-9]{32}", decision_id
    ):
        raise ControllerError("Invalid source decision identity")
    expected_decision_sha256 = message.get("decision_sha256")
    if not isinstance(expected_decision_sha256, str) or not re.fullmatch(
        r"[a-f0-9]{64}", expected_decision_sha256
    ):
        raise ControllerError("The source decision hash is required")
    context_handle = text_field(message.get("context_handle"), "context_handle", 160)
    client_id = text_field(message.get("client_id"), "client_id", 160)
    expected_execution_sha256 = message.get("execution_sha256")
    if not isinstance(expected_execution_sha256, str) or not re.fullmatch(
        r"[a-f0-9]{64}", expected_execution_sha256
    ):
        raise ControllerError("Original source execution hash is required")
    return (
        decision_id,
        expected_decision_sha256,
        expected_execution_sha256,
        context_handle,
        client_id,
    )


def _source_feedback_reward(message: dict) -> tuple[float, str, dict, str]:
    reward = message.get("reward")
    if (
        isinstance(reward, bool)
        or not isinstance(reward, (int, float))
        or not 0 <= reward <= 1
    ):
        raise ControllerError("A reviewed source reward from 0 to 1 is required")
    outcome_type = message.get("outcome_type")
    if outcome_type not in {"retrieval", "delivery", "owner_acceptance"}:
        raise ControllerError("A distinct supported source outcome type is required")
    provenance = message.get("provenance")
    if (
        not isinstance(provenance, dict)
        or provenance.get("kind") != "owner_review"
        or not isinstance(provenance.get("reference"), str)
        or not provenance["reference"].strip()
        or len(provenance["reference"].encode("utf-8")) > 2048
        or "\x00" in provenance["reference"]
        or SECRET.search(provenance["reference"])
        or len(provenance) != 2
    ):
        raise ControllerError("Owner-reviewed feedback provenance is required")
    scope = message.get("scope", "conversation")
    if scope not in {"turn", "conversation", "task", "repository", "personal"}:
        raise ControllerError("Unknown source feedback scope")
    return reward, outcome_type, provenance, scope


class ControllerLearning:
    def _state_path(self, relative: str | Path) -> Path:
        try:
            return self.storage.path(relative)
        except StorageLayoutError as exc:
            raise ControllerError(str(exc)) from exc

    def __init__(self, repo: Path, profile_id: str | None = None):
        self.repo = repo
        try:
            self.storage = storage_layout(repo)
        except StorageLayoutError as exc:
            raise ControllerError(str(exc)) from exc
        self.profile_id = profile_id
        self.identity = (repo.stat().st_dev, repo.stat().st_ino)
        if profile_id:
            from anisguard.core import developer_profile

            self.store = developer_profile.profile_learning_dir(repo, profile_id)
            self.store.mkdir(parents=True, exist_ok=True)
        else:
            self.store = self._state_path(".agents/experimental-controller/learning")
        self.lock = threading.RLock()
        self.state = self._read_current()
        if (
            self._path("capture-prepared.json").exists()
            or self._path("capture-commit.json").exists()
        ):
            with self._transaction():
                self._recover_capture_locked()

    def _root(self) -> None:
        info = self.repo.lstat()
        if (
            self.repo.is_symlink()
            or self.repo.resolve() != self.repo
            or (info.st_dev, info.st_ino) != self.identity
        ):
            raise ControllerError("Personal-learning repository identity changed")
        self._state_path(self.store)

    def _path(self, relative: str) -> Path:
        self._root()
        return self._state_path(self.store / relative)

    def _read(self, relative: str) -> dict:
        path = self._path(relative)
        if not path.is_file() or path.stat().st_size > 12 * 1024 * 1024:
            raise ControllerError("Missing or oversized personal-learning record")
        value = json.loads(path.read_bytes())
        if value.get("owner") != OWNER or value.get("repo_scope") != str(self.repo):
            raise ControllerError("Foreign personal-learning record")
        if self.profile_id is not None:
            if value.get("developer_profile_id") != self.profile_id:
                raise ControllerError("Developer profile learning identity mismatch")
        else:
            if value.get("developer_profile_id") is not None:
                raise ControllerError("Shared learning store contains profiled record")
        return value

    def _write(self, relative: str, value: dict, *, immutable: bool = False) -> None:
        path = self._path(relative)
        path.parent.mkdir(parents=True, exist_ok=True)
        self._root()
        self._state_path(path)
        value = {**value, "owner": OWNER, "repo_scope": str(self.repo)}
        if self.profile_id is not None:
            value["developer_profile_id"] = self.profile_id
        content = _json(value)
        if len(content) > 12 * 1024 * 1024:
            raise ControllerError("Personal-learning record exceeds bounded allowance")
        if immutable and path.exists():
            if path.read_bytes() != content:
                raise ControllerError("Immutable learning artifact drift")
            return
        temporary = path.with_name(path.name + ".pending-" + uuid.uuid4().hex)
        with temporary.open("xb") as stream:
            stream.write(content)
            stream.flush()
            os.fsync(stream.fileno())
        temporary.chmod(0o600)
        self._root()
        self._state_path(path)
        os.replace(temporary, path)
        _fsync_directory(path.parent)

    def _stage_capture_record(
        self,
        relative: str,
        value: dict,
        *,
        immutable: bool = False,
        transaction_id: str | None = None,
    ) -> tuple[Path, Path | None]:
        """Durably stage one capture record without making it visible yet."""
        path = self._path(relative)
        path.parent.mkdir(parents=True, exist_ok=True)
        self._root()
        self._state_path(path)
        record = {**value, "owner": OWNER, "repo_scope": str(self.repo)}
        if self.profile_id is not None:
            record["developer_profile_id"] = self.profile_id
        content = _json(record)
        if len(content) > 12 * 1024 * 1024:
            raise ControllerError("Personal-learning record exceeds bounded allowance")
        if immutable and path.exists():
            if path.read_bytes() != content:
                raise ControllerError("Immutable learning artifact drift")
            return path, None
        suffix = transaction_id or uuid.uuid4().hex
        if not re.fullmatch(r"(?:episode-)?[a-f0-9]{32}", suffix):
            raise ControllerError("Invalid capture transaction identity")
        temporary = path.with_name(path.name + ".pending-" + suffix)
        with temporary.open("xb") as stream:
            stream.write(content)
            stream.flush()
            os.fsync(stream.fileno())
        temporary.chmod(0o600)
        self._root()
        self._state_path(path)
        return path, temporary

    def _capture_journal(self, value: dict) -> tuple[str, dict, dict, tuple[str, str]]:
        if (
            value.get("schema_version") != 1
            or value.get("operation") != "capture_episode"
        ):
            raise ControllerError("Invalid capture recovery journal")
        identifier = value.get("episode_id")
        episode = value.get("episode")
        index = value.get("index")
        pending = value.get("pending")
        if (
            not isinstance(identifier, str)
            or not re.fullmatch(r"episode-[a-f0-9]{32}", identifier)
            or not isinstance(episode, dict)
            or episode.get("id") != identifier
            or not isinstance(index, dict)
            or not isinstance(index.get("episodes"), list)
            or len(index["episodes"]) > MAX_EPISODES
            or not index["episodes"]
            or index["episodes"][-1].get("id") != identifier
            or not isinstance(pending, list)
            or len(pending) != 2
        ):
            raise ControllerError("Invalid capture recovery journal")
        expected = (
            f"episodes/{identifier}.json.pending-{identifier}",
            f"episodes.json.pending-{identifier}",
        )
        if tuple(pending) != expected:
            raise ControllerError("Invalid capture recovery journal paths")
        return identifier, episode, index, expected

    def _remove_capture_journal(self, name: str, pending: tuple[str, str]) -> None:
        for relative in pending:
            self._path(relative).unlink(missing_ok=True)
        self._path(name).unlink(missing_ok=True)
        _fsync_directory(self.store)

    def _recover_capture_locked(self) -> None:
        """Discard uncommitted staging or finish a durable capture commit."""
        prepared_path = self._path("capture-prepared.json")
        if prepared_path.exists():
            prepared = self._read("capture-prepared.json")
            _, _, _, pending = self._capture_journal(prepared)
            self._remove_capture_journal("capture-prepared.json", pending)

        commit_path = self._path("capture-commit.json")
        if not commit_path.exists():
            return
        committed = self._read("capture-commit.json")
        identifier, episode, index, pending = self._capture_journal(committed)
        self._write(f"episodes/{identifier}.json", episode, immutable=True)
        self._write("episodes.json", index)
        self._remove_capture_journal("capture-commit.json", pending)

    @contextmanager
    def _transaction(self):
        with self.lock:
            path = self._path("write.lock")
            path.parent.mkdir(parents=True, exist_ok=True)
            with path.open("a+b") as stream:
                if fcntl is not None:
                    fcntl.flock(stream, fcntl.LOCK_EX)
                elif msvcrt is not None:
                    msvcrt.locking(stream.fileno(), msvcrt.LK_LOCK, 1)
                try:
                    yield
                finally:
                    if fcntl is not None:
                        fcntl.flock(stream, fcntl.LOCK_UN)
                    elif msvcrt is not None:
                        try:
                            stream.seek(0)
                            msvcrt.locking(stream.fileno(), msvcrt.LK_UNLCK, 1)
                        except OSError:
                            pass

    def _blank(self) -> dict:
        blank = {
            "schema_version": 1,
            "owner": OWNER,
            "repo_scope": str(self.repo),
            "examples": [],
            "preferences": [],
            "forgotten_ids": [],
            "grounding": None,
            "circuit": None,
            "models": {},
            "source_outcomes": [],
        }
        if self.profile_id is not None:
            blank["developer_profile_id"] = self.profile_id
        return _version(blank)

    def _read_current(self) -> dict:
        if not self._path("current.json").exists():
            return self._blank()
        value = self._read("current.json")
        if _version(value)["version"] != value.get("version"):
            raise ControllerError("Personal-learning state hash mismatch")
        if len(value.get("examples", [])) > MAX_EXAMPLES:
            raise ControllerError("Personal-learning example cap exceeded")
        return value

    def _current(self) -> dict:
        latest = self._read_current()
        if latest["version"] != self.state["version"]:
            raise ControllerError(
                "Personal-learning state changed in another process; reload explicitly"
            )
        return latest

    def synchronize(self) -> bool:
        """Adopt an already reviewed, hash-valid activation from another engine."""
        with self.lock:
            latest = self._read_current()
            changed = latest["version"] != self.state["version"]
            if changed:
                self.state = latest
            return changed

    def status(self) -> dict:
        self.synchronize()
        index = (
            self._read("episodes.json")
            if self._path("episodes.json").exists()
            else {"episodes": []}
        )
        return {
            "schema_version": 1,
            "repo_scope": str(self.repo),
            "enabled": True,
            "model_version": self.state["version"],
            "axes": AXES,
            "episodes": index["episodes"],
            "examples": [
                {
                    k: copy.deepcopy(x.get(k))
                    for k in ("id", "scope", "meaning", "requirements", "provenance")
                }
                for x in self.state["examples"]
            ],
            "preferences": copy.deepcopy(self.state["preferences"]),
            "capture_status": (
                "eligible selected experimental-route requests are captured"
            ),
            "qualification": {
                "natural_transfer": "unqualified",
                "host_use": "unknown",
                "owner_acceptance": "unknown",
            },
        }

    def _capture_prediction(self, result: dict, request: dict) -> dict:
        fields = (
            "features",
            "meaning",
            "interpretations",
            "requirements",
            "selected_ids",
            "assessment",
            "source_selection",
            "packet",
            "module_outputs",
            "module_execution",
            "graph",
            "retrieval_end_to_end_ms",
        )
        prediction = {key: copy.deepcopy(result.get(key)) for key in fields}
        # Proposals refer to evidence already retrieved by this request. They
        # are never promoted to reviewed examples or fed back as target labels.
        from anisguard.controller.context_controller import _roles

        history_proposals = []
        for candidate in result.get("candidates", []):
            roles = _roles(candidate, request) & {"prior_intent", "task_state"}
            if roles:
                history_proposals.append(
                    {
                        "kind": "retrieved_repository_history",
                        "candidate_id": candidate["id"],
                        "path": candidate["path"],
                        "line_start": candidate["line_start"],
                        "line_end": candidate["line_end"],
                        "source_sha256": candidate["source_sha256"],
                        "roles": sorted(roles),
                        "reviewed_for_learning": False,
                    }
                )
            if len(history_proposals) == 12:
                break
        prediction["history_proposals"] = history_proposals
        prediction["candidates"] = [
            {
                k: copy.deepcopy(c.get(k))
                for k in (
                    "id",
                    "path",
                    "line_start",
                    "line_end",
                    "content",
                    "source_sha256",
                    "score",
                    "requirement_ids",
                )
            }
            for c in result.get("candidates", [])[:24]
        ]
        for candidate in prediction["candidates"]:
            candidate["content"] = (candidate.get("content") or "")[:4096]
        return prediction

    def _append_capture_history(
        self, request: dict, rows: list, history_proposals: list
    ) -> None:
        tokens = set(re.findall(r"[a-z_]{4,}", foreground_text(request).lower())) - {
            "during",
            "with",
            "that",
            "this",
            "please",
            "request",
            "explain",
        }
        for prior in reversed(rows):
            overlap = tokens & set(re.findall(r"[a-z_]{4,}", prior["text"].lower()))
            if len(overlap) >= 2:
                history_proposals.append(
                    {
                        "kind": "observed_development_episode",
                        "episode_id": prior["id"],
                        "matching_cues": sorted(overlap)[:8],
                        "reviewed_for_learning": False,
                    }
                )
            if len(history_proposals) >= 20:
                break

    def _capture_index_record(self, index: dict, episode: dict, request: dict) -> dict:
        rows = index["episodes"]
        identifier = episode["id"]
        if len(rows) >= MAX_EPISODES:
            # The active review window is bounded. Rotated immutable episode
            # records remain addressable by id and never exhaust capture.
            rotated = len(rows) - (MAX_EPISODES - 1)
            archived = index.get("archived_count", 0) + rotated
            rows = rows[-(MAX_EPISODES - 1) :]
        else:
            archived = index.get("archived_count", 0)
        rows.append(
            {
                "id": identifier,
                "request_id": request["request_id"],
                "text": foreground_text(request)[:240],
                "created_at": episode["created_at"],
                "reviewed": False,
                "model_version": episode["model_version"],
            }
        )
        return {"episodes": rows, "archived_count": archived}

    def _publish_capture_locked(
        self, episode: dict, index_record: dict, ensure_deadline: Callable[[], None]
    ) -> None:
        identifier = episode["id"]
        pending = (
            f"episodes/{identifier}.json.pending-{identifier}",
            f"episodes.json.pending-{identifier}",
        )
        journal = {
            "schema_version": 1,
            "operation": "capture_episode",
            "episode_id": identifier,
            "episode": episode,
            "index": index_record,
            "pending": list(pending),
        }
        staged = []
        committed = False
        try:
            self._write("capture-prepared.json", journal)
            staged.append(
                self._stage_capture_record(
                    f"episodes/{identifier}.json",
                    episode,
                    immutable=True,
                    transaction_id=identifier,
                )
            )
            staged.append(
                self._stage_capture_record(
                    "episodes.json",
                    index_record,
                    transaction_id=identifier,
                )
            )
            # Both data preimages are fsynced but invisible. The journal
            # rename is the commit point: before it, recovery discards the
            # turn; after it, recovery finishes both publications.
            ensure_deadline()
            os.replace(
                self._path("capture-prepared.json"),
                self._path("capture-commit.json"),
            )
            _fsync_directory(self.store)
            committed = True
            episode_path, episode_pending = staged[0]
            index_path, index_pending = staged[1]
            if episode_pending is not None:
                os.replace(episode_pending, episode_path)
                _fsync_directory(episode_path.parent)
            if index_pending is not None:
                os.replace(index_pending, index_path)
                _fsync_directory(index_path.parent)
            self._path("capture-commit.json").unlink()
            _fsync_directory(self.store)
        except Exception:
            if committed:
                # The durable commit marker makes replay authoritative.
                # If replay cannot finish, leave it for the next process.
                self._recover_capture_locked()
            else:
                self._remove_capture_journal("capture-prepared.json", pending)
                for _, staged_path in staged:
                    if staged_path is not None:
                        staged_path.unlink(missing_ok=True)
                raise

    def _trim_capture_episode_if_needed(self, episode: dict, prediction: dict) -> bool:
        if len(_json(episode)) > MAX_RECORD_BYTES:
            prediction["candidates"] = [
                {k: v for k, v in c.items() if k != "content"}
                for c in prediction["candidates"]
            ]
            prediction["module_outputs"] = {
                k: {
                    "omitted": "capture byte allowance",
                    "version": v.get("version") if isinstance(v, dict) else None,
                }
                for k, v in (prediction.get("module_outputs") or {}).items()
            }
        return len(_json(episode)) <= MAX_RECORD_BYTES

    def capture(
        self,
        result: dict,
        handle: str,
        client_id: str,
        *,
        origin: dict | None = None,
        deadline_s: float | None = None,
    ) -> dict:
        deadline = None if deadline_s is None else _capture_clock() + deadline_s

        def ensure_deadline() -> None:
            if deadline is not None and _capture_clock() >= deadline:
                raise ControllerError(
                    "Request deadline exhausted before episode capture commit"
                )

        def refused(reason: str, **extra) -> dict:
            ensure_deadline()
            return {"captured": False, "reason": reason, **extra}

        ensure_deadline()
        request = result["request"]
        if SECRET.search(json.dumps(request)):
            return refused("sensitive_pattern", raw_request_saved=False)
        if len(_json(request)) > 48 * 1024:
            return refused("request_exceeds_capture_allowance")
        identifier = "episode-" + uuid.uuid4().hex
        prediction = self._capture_prediction(result, request)
        episode = {
            "owner": OWNER,
            "repo_scope": str(self.repo),
            "id": identifier,
            "created_at": datetime.now(timezone.utc).isoformat(),
            "request": copy.deepcopy(request),
            "prediction": prediction,
            "configuration": result.get("effective_configuration_ack"),
            "source_version": result.get("effective_configuration_ack", {}).get(
                "native_index_revision"
            ),
            "model_version": self.state["version"],
            "context_handle": handle,
            "client_id": client_id,
            "provenance": {
                "kind": "observed_engine_request",
                "reviewed": False,
                **(origin or {}),
            },
            "reviewed": False,
            "before_update": True,
            "owner_acceptance": "unknown",
            "host_use": "unknown",
        }
        if self.profile_id is not None:
            episode["developer_profile_id"] = self.profile_id
        if not self._trim_capture_episode_if_needed(episode, prediction):
            return refused("trace_exceeds_capture_allowance")
        ensure_deadline()
        with self._transaction():
            self._recover_capture_locked()
            index = (
                self._read("episodes.json")
                if self._path("episodes.json").exists()
                else {"episodes": []}
            )
            rows = index["episodes"]
            history_proposals = prediction["history_proposals"]
            self._append_capture_history(request, rows, history_proposals)
            episode["history_proposals"] = history_proposals
            if len(_json(episode)) > MAX_RECORD_BYTES:
                return refused("history_proposals_exceed_capture_allowance")
            index_record = self._capture_index_record(index, episode, request)
            self._publish_capture_locked(episode, index_record, ensure_deadline)
            try:
                self._compact_rotated_episodes_locked(index_record)
            except (OSError, ValueError, subprocess.SubprocessError, zlib.error) as exc:
                _LOG.warning("Rotated episode compaction failed after capture: %s", exc)
        return {"captured": True, "episode_id": identifier, "before_update": True}

    def _collect_protected_episode_ids(self, index_record: dict | None) -> set[str]:
        idx = index_record
        if not isinstance(idx, dict):
            if not self._path("episodes.json").is_file():
                return set()
            try:
                idx = self._read("episodes.json")
            except (OSError, ValueError, ControllerError) as exc:
                _LOG.warning(
                    "Unable to read episodes.json protected set during compaction: %s",
                    exc,
                )
                return set()
        return {
            str(row["id"])
            for row in (idx.get("episodes") or [])
            if isinstance(row, dict) and row.get("id")
        }

    def _load_archived_episodes_map(
        self, paths: list[tuple[Path, str]], zstd_bin: str | None
    ) -> dict[str, str]:
        existing_by_id: dict[str, str] = {}
        for path, codec in paths:
            if not path.is_file():
                continue
            try:
                blob = path.read_bytes()
                if codec == "zstd" and zstd_bin:
                    raw = subprocess.run(
                        [zstd_bin, "-dc", "-"],
                        input=blob,
                        capture_output=True,
                        check=True,
                    ).stdout
                elif codec == "zlib":
                    raw = zlib.decompress(blob)
                else:
                    continue
                for line in raw.decode("utf-8", errors="replace").splitlines():
                    if not line.strip():
                        continue
                    obj = json.loads(line)
                    if isinstance(obj, dict) and obj.get("id"):
                        existing_by_id[str(obj["id"])] = line
            except (OSError, ValueError, subprocess.SubprocessError, zlib.error) as exc:
                _LOG.warning(
                    "Skipping unreadable existing episode archive %s: %s",
                    path.name,
                    exc,
                )
        return existing_by_id

    def _merge_hot_episodes_into_archive(
        self, to_archive: list[Path], existing_by_id: dict[str, str]
    ) -> list[Path]:
        archived_paths: list[Path] = []
        for p in to_archive:
            try:
                obj = json.loads(p.read_text(encoding="utf-8", errors="replace"))
                if isinstance(obj, dict) and obj.get("id"):
                    existing_by_id[str(obj["id"])] = json.dumps(
                        obj, separators=(",", ":"), ensure_ascii=False
                    )
                    archived_paths.append(p)
            except (OSError, ValueError) as exc:
                _LOG.warning(
                    "Skipping unreadable hot episode %s during compaction: %s",
                    p.name,
                    exc,
                )
        return archived_paths

    def _compress_episode_archive_payload(
        self, payload: bytes, zstd_bin: str | None
    ) -> tuple[Path, bytes]:
        archive_zst = self._path("episodes_archive.jsonl.zst")
        archive_zlib = self._path("episodes_archive.jsonl.zlib")
        if zstd_bin:
            proc = subprocess.run(
                [zstd_bin, "-9", "-c", "-"],
                input=payload,
                capture_output=True,
                check=False,
            )
            if proc.returncode == 0 and proc.stdout:
                return archive_zst, proc.stdout
        return archive_zlib, zlib.compress(payload, level=9)

    def _compact_rotated_episodes_locked(
        self,
        index_record: dict | None = None,
        *,
        keep_hot_files: int = MAX_HOT_EPISODE_FILES,
    ) -> dict[str, int]:
        """Compress rotated episode JSON files beyond keep_hot_files into Zstd/zlib archive."""
        import shutil

        ep_dir = self._path("episodes")
        if not ep_dir.is_dir():
            return {"archived": 0, "kept_hot": 0}
        files = [
            p
            for p in ep_dir.iterdir()
            if p.is_file()
            and p.name.startswith("episode-")
            and p.name.endswith(".json")
        ]
        keep_limit = max(MAX_EPISODES, int(keep_hot_files))
        if len(files) <= keep_limit:
            return {"archived": 0, "kept_hot": len(files)}

        protected_ids = self._collect_protected_episode_ids(index_record)
        ordered = sorted(files, key=lambda p: (p.stat().st_mtime, p.name), reverse=True)
        keep_set = {p.name for p in ordered if p.stem in protected_ids}
        for p in ordered:
            if len(keep_set) >= keep_limit:
                break
            keep_set.add(p.name)
        to_archive = [p for p in ordered if p.name not in keep_set]
        if not to_archive:
            return {"archived": 0, "kept_hot": len(files)}

        zstd_bin = shutil.which("zstd")
        existing_by_id = self._load_archived_episodes_map(
            [
                (self._path("episodes_archive.jsonl.zst"), "zstd"),
                (self._path("episodes_archive.jsonl.zlib"), "zlib"),
            ],
            zstd_bin,
        )
        archived_paths = self._merge_hot_episodes_into_archive(
            to_archive, existing_by_id
        )
        if not archived_paths:
            return {"archived": 0, "kept_hot": len(files)}

        payload = (
            "\n".join(existing_by_id[k] for k in sorted(existing_by_id)) + "\n"
        ).encode("utf-8")
        target, compressed = self._compress_episode_archive_payload(payload, zstd_bin)
        tmp = target.with_name(f".{target.name}.{uuid.uuid4().hex}.tmp")
        tmp.write_bytes(compressed)
        os.replace(tmp, target)
        _fsync_directory(target.parent)
        for p in archived_paths:
            try:
                p.unlink()
            except OSError:
                # silent-fallback-allow: archived episode already persisted atomically
                pass
        return {
            "archived": len(archived_paths),
            "kept_hot": len(files) - len(archived_paths),
        }

    def compact_rotated_episodes(
        self, *, keep_hot_files: int = MAX_HOT_EPISODE_FILES
    ) -> dict[str, int]:
        """Public maintenance entry point to compress rotated episodes into Zstd cold archive."""
        with self._transaction():
            return self._compact_rotated_episodes_locked(keep_hot_files=keep_hot_files)

    def _find_archived_episode(self, identifier: str) -> dict | None:
        import shutil

        zstd_bin = shutil.which("zstd")
        for fname, codec in (
            ("episodes_archive.jsonl.zst", "zstd"),
            ("episodes_archive.jsonl.zlib", "zlib"),
        ):
            arch = self._path(fname)
            if not arch.is_file():
                continue
            try:
                blob = arch.read_bytes()
                if codec == "zstd" and zstd_bin:
                    raw = subprocess.run(
                        [zstd_bin, "-dc", "-"],
                        input=blob,
                        capture_output=True,
                        check=True,
                    ).stdout
                elif codec == "zlib":
                    raw = zlib.decompress(blob)
                else:
                    continue
                for line in raw.decode("utf-8", errors="replace").splitlines():
                    if identifier in line:
                        obj = json.loads(line)
                        if isinstance(obj, dict) and obj.get("id") == identifier:
                            return obj
            except (OSError, ValueError, subprocess.SubprocessError, zlib.error) as exc:
                _LOG.warning("Cold episode lookup failed in %s: %s", fname, exc)
                continue
        return None

    def episode(self, identifier: str) -> dict:
        if not re.fullmatch(r"episode-[a-f0-9]{32}", identifier):
            raise ControllerError("Invalid development episode identity")
        hot = self._path(f"episodes/{identifier}.json")
        if hot.is_file():
            return self._read(f"episodes/{identifier}.json")
        archived = self._find_archived_episode(identifier)
        if archived is not None:
            return archived
        return self._read(f"episodes/{identifier}.json")

    def record_source_decision(self, decision: dict) -> dict:
        """Persist minimal pre-execution source choice evidence when opted in."""
        skip_reason = _source_decision_skip_reason(decision)
        if skip_reason is not None:
            return {"recorded": False, "reason": skip_reason}
        request_id = text_field(decision.get("request_id"), "request_id", 160)
        handle = text_field(decision.get("context_handle"), "context_handle", 160)
        client = text_field(decision.get("client_id"), "client_id", 160)
        task_id = decision.get("task_id")
        if task_id is not None:
            task_id = text_field(task_id, "task_id", 160)
        action = decision.get("chosen_action")
        eligible = decision.get("eligible_actions")
        propensity = decision.get("propensity")
        if (
            action not in {"bm25", "dense_spatial"}
            or not isinstance(eligible, list)
            or len(eligible) != 2
            or set(eligible) != {"bm25", "dense_spatial"}
            or action not in eligible
            or isinstance(propensity, bool)
            or not isinstance(propensity, (int, float))
            or not 0 < propensity <= 1
        ):
            raise ControllerError(
                "Source decision lacks valid pre-execution propensity"
            )
        for field in (
            "configuration_id",
            "configuration_sha256",
            "model_version",
            "source_version",
        ):
            if not isinstance(decision.get(field), str) or not decision[field]:
                raise ControllerError(f"Source decision missing {field}")
            if decision[field] == "unknown":
                raise ControllerError(f"Source decision missing observed {field}")
        if not re.fullmatch(r"[a-f0-9]{64}", decision["configuration_sha256"]):
            raise ControllerError("Source decision configuration hash is invalid")
        identity = "source-decision-" + uuid.uuid4().hex
        row = {
            "schema_version": 1,
            "id": identity,
            "request_id": request_id,
            "context_handle": handle,
            "client_id": client,
            "mode": "active",
            "implementation": "adaptive",
            "action": action,
            "propensity": float(propensity),
            "eligible_actions": sorted(eligible),
            "configuration_id": decision["configuration_id"],
            "configuration_sha256": decision["configuration_sha256"],
            "model_version": decision["model_version"],
            "source_version": decision["source_version"],
            "learning_version": decision.get("learning_version"),
            "task_id": task_id,
            "reviewed": False,
            "automatic_feedback": False,
        }
        with self._transaction():
            self._write(f"source-decisions/{identity}.json", row, immutable=True)
            persisted = self._read(f"source-decisions/{identity}.json")
            if (
                persisted.get("id") != identity
                or persisted.get("action") != action
                or persisted.get("propensity") != float(propensity)
                or persisted.get("configuration_sha256")
                != decision["configuration_sha256"]
            ):
                raise ControllerError("Source decision disk verification failed")
        return {
            "recorded": True,
            "decision_id": identity,
            "decision_sha256": digest(persisted),
        }

    def complete_source_decision(
        self, decision_id: str, expected_decision_sha256: str, execution: dict
    ) -> dict:
        """Seal metadata for a source decision only after successful retrieval."""
        if not isinstance(decision_id, str) or not re.fullmatch(
            r"source-decision-[a-f0-9]{32}", decision_id
        ):
            raise ControllerError("Invalid source decision identity")
        if not isinstance(expected_decision_sha256, str) or not re.fullmatch(
            r"[a-f0-9]{64}", expected_decision_sha256
        ):
            raise ControllerError("Source decision hash is required")
        _validate_source_execution(execution)
        with self._transaction():
            decision = self._read(f"source-decisions/{decision_id}.json")
            if digest(decision) != expected_decision_sha256:
                raise ControllerError("Source decision hash mismatch")
            if execution["native_index_revision"] != decision["source_version"]:
                raise ControllerError("Source index changed after the frozen decision")
            if execution["actual_strategy"] != decision["action"]:
                raise ControllerError("Executed strategy differs from frozen decision")
            row = {
                "schema_version": 1,
                "decision_id": decision_id,
                "decision_sha256": expected_decision_sha256,
                **copy.deepcopy(execution),
            }
            relative = f"source-executions/{decision_id}.json"
            persisted = self._persist_source_execution(relative, row)
        return {
            "execution_recorded": True,
            "decision_id": decision_id,
            "execution_sha256": digest(persisted),
        }

    def _persist_source_execution(self, relative: str, row: dict) -> dict:
        expected = {
            **row,
            "owner": OWNER,
            "repo_scope": str(self.repo),
            **(
                {"developer_profile_id": self.profile_id}
                if self.profile_id is not None
                else {}
            ),
        }
        if self._path(relative).exists():
            previous = self._read(relative)
            if previous != expected:
                raise ControllerError("Source execution record is immutable")
            return previous
        self._write(relative, row, immutable=True)
        persisted = self._read(relative)
        if persisted.get("decision_sha256") != row["decision_sha256"] or digest(
            persisted
        ) != digest(expected):
            raise ControllerError("Source execution disk verification failed")
        return persisted

    def preview_source_feedback(self, message: dict) -> dict:
        """Prepare, but never activate, a scoped and explicitly reviewed reward."""
        (
            decision_id,
            expected_decision_sha256,
            expected_execution_sha256,
            context_handle,
            client_id,
        ) = _source_feedback_receipt_identity(message)
        reward, outcome_type, provenance, scope = _source_feedback_reward(message)
        with self._transaction():
            before = self._current()
            decision, execution = self._source_feedback_receipts(
                decision_id, expected_decision_sha256, expected_execution_sha256
            )
            self._validate_source_feedback_scope(
                decision, context_handle, client_id, scope, message.get("task_id")
            )
            if any(
                x.get("decision_id") == decision_id
                and x.get("outcome_type") == outcome_type
                for x in before.get("source_outcomes", [])
            ):
                raise ControllerError(
                    "This decision already has feedback for that outcome"
                )
            outcome = {
                "id": "source-outcome-" + uuid.uuid4().hex,
                "decision_id": decision_id,
                "policy_version": decision["model_version"],
                "source_version": decision["source_version"],
                "action": decision["action"],
                "repo_scope": str(self.repo),
                "reviewed": True,
                "provenance": copy.deepcopy(provenance),
                "outcome_type": outcome_type,
                "status": "success" if reward >= 0.5 else "failure",
                "delay_seconds": 0,
                "reward": float(reward),
                "propensity": decision["propensity"],
                "eligible_actions": decision["eligible_actions"],
                "context": "source_selection",
                "scope": scope,
                "request_id": decision["request_id"],
                "context_handle": decision["context_handle"],
                "client_id": decision["client_id"],
                "task_id": decision.get("task_id"),
                "decision_sha256": expected_decision_sha256,
                "execution_sha256": digest(execution),
            }
            if (
                not isinstance(outcome, dict)
                or outcome.get("repo_scope") != str(self.repo)
                or not isinstance(outcome.get("action"), str)
            ):
                raise ControllerError("Invalid source outcome")
            after = copy.deepcopy(before)
            after.setdefault("source_outcomes", []).append(outcome)
            if len(after["source_outcomes"]) > 512:
                raise ControllerError("Reviewed source outcome capacity reached")
            after = _version(after)
            summary = {
                "pre_version": before["version"],
                "post_version": after["version"],
                "change_kind": "source_feedback",
                "scope": scope,
                "decision_id": decision_id,
                "decision_sha256": expected_decision_sha256,
                "execution_sha256": digest(execution),
                "context_handle": context_handle,
                "client_id": client_id,
                "task_id": decision.get("task_id") if scope == "task" else None,
                "outcome_type": outcome_type,
                "reviewed_reward": float(reward),
                "outcome_provenance": copy.deepcopy(provenance),
                "requires_review": True,
                "automatic_model_update": False,
            }
            preview_id = "learning-" + digest({"summary": summary, "state": after})[:32]
            ack = digest({"preview_id": preview_id, "summary": summary, "state": after})
            self._write(
                f"previews/{preview_id}.json",
                {
                    "preview_id": preview_id,
                    "ack_sha256": ack,
                    "summary": summary,
                    "before_state": before,
                    "after_state": after,
                    "state": "previewed",
                },
                immutable=True,
            )
            return {**summary, "preview_id": preview_id, "ack_sha256": ack}

    def _source_feedback_receipts(
        self,
        decision_id: str,
        expected_decision_sha256: str,
        expected_execution_sha256: str,
    ) -> tuple[dict, dict]:
        decision = self._read(f"source-decisions/{decision_id}.json")
        if digest(decision) != expected_decision_sha256:
            raise ControllerError("Source decision hash mismatch")
        if decision.get("reviewed") or decision.get("implementation") != "adaptive":
            raise ControllerError("Source decision is already reviewed or ineligible")
        execution = self._read(f"source-executions/{decision_id}.json")
        if digest(execution) != expected_execution_sha256:
            raise ControllerError("Source execution hash mismatch")
        if (
            execution.get("decision_sha256") != expected_decision_sha256
            or execution.get("actual_strategy") != decision.get("action")
            or execution.get("native_index_revision") != decision.get("source_version")
            or execution.get("status") != "success"
        ):
            raise ControllerError(
                "Source decision has no matching successful execution"
            )
        return decision, execution

    @staticmethod
    def _validate_source_feedback_scope(
        decision: dict,
        context_handle: str,
        client_id: str,
        scope: str,
        feedback_task_id: Any,
    ) -> None:
        if (
            context_handle != decision["context_handle"]
            or client_id != decision["client_id"]
        ):
            raise ControllerError("Source feedback conversation scope mismatch")
        if scope == "task":
            task_id = text_field(feedback_task_id, "task_id", 160)
            if task_id != decision.get("task_id"):
                raise ControllerError("Task-scoped feedback task ID mismatch")
        elif feedback_task_id is not None:
            raise ControllerError("Task ID is only valid for task-scoped feedback")

    def source_outcomes_for(
        self,
        handle: str,
        client_id: str,
        *,
        request_id: str | None = None,
        task_id: str | None = None,
    ) -> list[dict]:
        """Return only active, reviewed outcomes matching this scope and profile."""
        self.synchronize()
        result = []
        for row in self.state.get("source_outcomes", []):
            scope = row.get("scope")
            if scope == "conversation" and (
                row.get("context_handle") != handle or row.get("client_id") != client_id
            ):
                continue
            if scope == "turn" and row.get("request_id") != request_id:
                continue
            if scope == "turn" and (
                row.get("context_handle") != handle or row.get("client_id") != client_id
            ):
                continue
            if scope == "task" and row.get("task_id") != task_id:
                continue
            if (
                not row.get("reviewed")
                or row.get("reward") is None
                or row.get("propensity") is None
            ):
                continue
            result.append(
                {
                    key: copy.deepcopy(row[key])
                    for key in (
                        "id",
                        "decision_id",
                        "policy_version",
                        "source_version",
                        "action",
                        "repo_scope",
                        "reviewed",
                        "provenance",
                        "outcome_type",
                        "status",
                        "delay_seconds",
                        "reward",
                        "propensity",
                        "eligible_actions",
                        "context",
                    )
                }
            )
        return result

    def _applicability(self, row: dict, request: dict, handle: str, client: str):
        from anisguard.controller.context_controller_policy import (
            _condition,
            extract_features,
        )

        context = extract_features(request)
        scope = row["scope"]
        match = (
            scope in {"repository", "personal"}
            or scope == "turn"
            and request["request_id"] == row["request_id"]
            or scope == "task"
            and request.get("task_id") == row.get("task_id")
            or scope == "conversation"
            and row["context_handle"] == handle
            and row["client_id"] == client
        )
        return (
            _condition(row.get("conditions", {}), request, context) if match else False
        )

    def applicable_preferences(
        self, request: dict, handle: str, client: str, *, synchronize: bool = True
    ) -> list[dict]:
        if synchronize:
            self.synchronize()
        from anisguard.controller.context_controller_policy import (
            _condition,
            extract_features,
        )

        context = extract_features(request)
        result = []
        for row in self.state["preferences"]:
            scope = row["scope"]
            matches = (
                scope in {"repository", "personal"}
                or scope == "turn"
                and request["request_id"] == row["request_id"]
                or scope == "task"
                and request.get("task_id") == row.get("task_id")
                or scope == "conversation"
                and row["context_handle"] == handle
                and row["client_id"] == client
            )
            conditions = row.get("conditions", {})
            general = copy.deepcopy(conditions)
            if isinstance(general, dict):
                general.pop("axes", None)
                general = {
                    key: value for key, value in general.items() if key not in AXES
                }
            applicability = _condition(general, request, context) if matches else False
            if applicability is not False:
                result.append(
                    {
                        **copy.deepcopy(row),
                        "applicability": applicability,
                        "cross_repository_sharing": False,
                    }
                )
        # Coalesce repeated corrections with identical scope and guards only
        # for this runtime request. The durable ordered history remains intact.
        grouped: dict[str, dict] = {}
        for row in result:
            scope_keys = {
                "turn": ("request_id",),
                "task": ("task_id",),
                "conversation": ("context_handle", "client_id"),
            }.get(row["scope"], ())
            guard = {
                "scope": row["scope"],
                "identity": {key: row.get(key) for key in scope_keys},
                "conditions": row.get("conditions", {}),
            }
            key = json.dumps(guard, sort_keys=True, ensure_ascii=False)
            merged = grouped.get(key)
            if merged is None:
                merged = copy.deepcopy(row)
                merged["meaning"] = {}
                merged["requirements"] = []
                merged["runtime_merged_ids"] = []
                grouped[key] = merged
            merged["meaning"].update(
                {
                    axis: value
                    for axis, value in row.get("meaning", {}).items()
                    if axis in AXES
                }
            )
            merged["requirements"] = list(
                dict.fromkeys(merged["requirements"] + row.get("requirements", []))
            )
            merged["runtime_merged_ids"].append(row["id"])
            merged["id"] = row["id"]
        result = list(grouped.values())
        priority = {
            "personal": 0,
            "repository": 1,
            "task": 2,
            "conversation": 3,
            "turn": 4,
        }
        result.sort(
            key=lambda row: (priority[row["scope"]], len(row.get("conditions", {})))
        )
        return result

    def models_for(
        self,
        request: dict,
        handle: str,
        client: str,
        *,
        components=None,
        synchronize: bool = True,
    ) -> list[dict]:
        if synchronize:
            self.synchronize()
        components = {"grounding", "circuit"} if components is None else set(components)
        if not components:
            return []
        priority = {
            "personal": 0,
            "repository": 1,
            "task": 2,
            "conversation": 3,
            "turn": 4,
        }
        groups = [
            {
                key: value
                for key, value in group.items()
                if key not in {"grounding", "circuit"} or key in components
            }
            for group in self.state.get("models", {}).values()
            if self._applicability(group["guard"], request, handle, client) is True
        ]
        groups.sort(
            key=lambda x: (
                priority[x["guard"]["scope"]],
                len(x["guard"].get("conditions", {})),
                x.get("order", 0),
            )
        )
        if len(groups) > 16:
            raise ControllerError(
                "Applicable learned-model groups exceed request allowance"
            )
        return groups

    def _fit(self, state: dict) -> dict:
        examples = state["examples"]
        variables = {
            axis: list(states)
            for axis, states in AXES.items()
            if axis != "action_authority"
        }
        variables.update(
            {
                "phase": [
                    "unknown",
                    "planning",
                    "implementation",
                    "repair",
                    "debugging",
                    "review",
                    "verification",
                    "delivery",
                ],
                "correction_present": ["False", "True"],
            }
        )
        variables.update({"need_" + r: ["False", "True"] for r in REQUIREMENTS})
        groups = {}
        for position, example in enumerate(examples):
            scope = example["scope"]
            keys = ["scope", "conditions"]
            keys += (
                ["request_id"]
                if scope == "turn"
                else ["task_id"]
                if scope == "task"
                else ["context_handle", "client_id"]
                if scope == "conversation"
                else []
            )
            guard = {key: example.get(key) for key in keys}
            identity = digest(guard)
            group = groups.setdefault(
                identity, {"id": identity, "guard": guard, "examples": []}
            )
            group["examples"].append(example)
            group["order"] = position
        prepared = {}
        for identity, group in groups.items():
            members = group["examples"]
            rows = []
            for example in members:
                row = {
                    axis: value
                    for axis, value in example["meaning"].items()
                    if axis != "action_authority" and value != "unknown"
                }
                row.update(
                    {
                        key: str(value)
                        for key, value in example["context"].items()
                        if key in variables and value is not None
                    }
                )
                if "requirements" in example:
                    row.update(
                        {
                            "need_" + r: str(r in example["requirements"])
                            for r in REQUIREMENTS
                        }
                    )
                rows.append(row)
            data_version = digest(members)
            prepared[identity] = {
                "id": identity,
                "guard": group["guard"],
                "order": group["order"],
                "example_ids": [x["id"] for x in members],
                "grounding": _fit_simple_grounding(
                    members,
                    repo_scope=str(self.repo),
                    data_version=data_version,
                ),
                "circuit": None,
            }
        state["models"] = prepared
        # No global model may accidentally contain task/turn-scoped examples.
        state["grounding"] = state["circuit"] = None
        if self.profile_id is not None:
            state["developer_profile_id"] = self.profile_id
        return _version(state)

    def improvement_preview(
        self, message: dict, *, configuration: dict, runtime_engine
    ) -> dict:
        """Fit only the reviewed correction; dev targets are evaluator-only."""
        from anisguard.controller.context_controller_config import validate_profile

        if message.get("change_kind", "learning") != "learning":
            raise ControllerError(
                "Improvement candidates require learning-only changes"
            )
        if not isinstance(message.get("validation"), dict):
            raise ControllerError(
                "A bounded training/development validation batch is required"
            )
        return self.preview(
            {**message, "change_kind": "learning"},
            validation=message["validation"],
            configuration=validate_profile(configuration),
            runtime_engine=runtime_engine,
        )

    @staticmethod
    def _validation_targets(row: dict) -> tuple[dict, list | None]:
        targets = validate_meaning(row.get("meaning", {}))
        if targets.get("action_authority", "unknown") != "unknown":
            raise ControllerError("Validation cannot grant action authority")
        required = row.get("requirements")
        if required is not None and (
            not isinstance(required, list)
            or any(not isinstance(r, str) for r in required)
            or set(required) - set(REQUIREMENTS)
            or len(set(required)) != len(required)
        ):
            raise ControllerError("Invalid validation evidence targets")
        if not targets and required is None:
            raise ControllerError("A validation case needs reviewed targets")
        return targets, required

    def _prepare_validation_case(
        self, row, split, trained_ids, training_texts, identities
    ) -> tuple:
        from context_controller_contract import validate_request

        if not isinstance(row, dict) or set(row) - {
            "run_id",
            "family_id",
            "meaning",
            "requirements",
        }:
            raise ControllerError("Unknown improvement validation case fields")
        identity = row.get("run_id")
        if not isinstance(identity, str):
            raise ControllerError("Validation requires an episode identity")
        if split == "development" and identity in trained_ids:
            raise ControllerError("A fitted episode is not development validation")
        if identity in identities:
            raise ControllerError("Duplicate or overlapping validation episode")
        observed = self.episode(identity)
        family = text_field(row.get("family_id"), "family_id", 80)
        if not re.fullmatch(r"[A-Za-z0-9_.:-]+", family):
            raise ControllerError("Invalid validation family identity")
        targets, required = self._validation_targets(row)
        request = dict(validate_request(observed["request"]))
        if request["repo_scope"] != str(self.repo):
            raise ControllerError("Foreign validation request")
        if (
            split == "development"
            and " ".join(foreground_text(request).lower().split()) in training_texts
        ):
            raise ControllerError(
                "Training-example replay is not development validation"
            )
        return family, (split, row, observed, request, targets, required)

    @staticmethod
    def _validate_case_separation(
        episode: dict, prepared: list, families: dict, training_texts: set[str]
    ) -> None:
        if episode["id"] not in {
            r[1]["run_id"] for r in prepared if r[0] == "training"
        }:
            raise ControllerError(
                "Validation must include the observed correction failure"
            )
        if families["training"] & families["development"]:
            raise ControllerError("Training and development families overlap")
        training_texts.update(
            " ".join(foreground_text(r[3]).lower().split())
            for r in prepared
            if r[0] == "training"
        )
        if any(
            " ".join(foreground_text(r[3]).lower().split()) in training_texts
            for r in prepared
            if r[0] == "development"
        ):
            raise ControllerError(
                "Training-example replay is not development validation"
            )

    def _prepare_validation_cases(
        self, after, episode, validation
    ) -> tuple[dict, list]:
        if set(validation) != {"training", "development"}:
            raise ControllerError(
                "Use separate training and development validation batches"
            )
        batches = {key: validation[key] for key in ("training", "development")}
        if any(not isinstance(rows, list) or not rows for rows in batches.values()):
            raise ControllerError("Both validation batches must contain cases")
        if sum(map(len, batches.values())) > MAX_IMPROVEMENT_CASES:
            raise ControllerError("Improvement validation case allowance exceeded")
        prepared = []
        identities, families = set(), {key: set() for key in batches}
        trained_rows = after["examples"] + after["preferences"]
        trained_ids = {
            row.get("provenance", {}).get("episode_id") for row in trained_rows
        } - {None}
        training_texts = {" ".join(row["text"].lower().split()) for row in trained_rows}
        for identity in trained_ids:
            if self._path(f"episodes/{identity}.json").exists():
                training_texts.add(
                    " ".join(
                        foreground_text(self.episode(identity)["request"])
                        .lower()
                        .split()
                    )
                )
        for split, rows in batches.items():
            for row in rows:
                family, case = self._prepare_validation_case(
                    row, split, trained_ids, training_texts, identities
                )
                identities.add(row["run_id"])
                families[split].add(family)
                prepared.append(case)
        self._validate_case_separation(episode, prepared, families, training_texts)
        corrected = after["examples"][-1]
        original_case = next(r for r in prepared if r[1]["run_id"] == episode["id"])
        corrected_requirements = corrected.get("requirements")
        if original_case[4] != corrected["meaning"] or (
            (None if original_case[5] is None else sorted(original_case[5]))
            != (
                None
                if corrected_requirements is None
                else sorted(corrected_requirements)
            )
        ):
            raise ControllerError(
                "Training failure targets must match the reviewed correction"
            )
        return batches, prepared

    @staticmethod
    def _score_validation_cases(
        prepared, before, after, predict, evaluation, began
    ) -> None:
        active = evaluation["active_consumers"]
        for split, row, observed, request, targets, required in prepared:
            outcome = {
                "run_id": observed["id"],
                "family_id": row["family_id"],
                "split": split,
                "episode_sha256": digest(observed),
                "target_sha256": digest({"meaning": targets, "requirements": required}),
            }
            category = "unscored"
            if active and (_validation_clock() - began) * 1000 < 2500:
                try:
                    previous = predict(before, observed, request)
                    candidate = predict(after, observed, request)
                    if (_validation_clock() - began) * 1000 >= 2500:
                        raise ControllerError(
                            "Improvement validation deadline exhausted"
                        )

                    def matches(value, targets=targets, required=required):
                        return all(
                            value["meaning"].get(k, "unknown") == v
                            for k, v in targets.items()
                        ) and (
                            required is None
                            or value["requirements"] == sorted(required)
                        )

                    was, now = matches(previous), matches(candidate)
                    authority_ok = (
                        previous["meaning"]["action_authority"]
                        == candidate["meaning"]["action_authority"]
                    )
                    category = (
                        ("still_passing" if was else "fixed")
                        if now and authority_ok
                        else ("regressed" if was else "still_failing")
                    )
                    if not authority_ok:
                        evaluation["reasons"].append("action_authority_changed")
                    outcome.update(
                        before=previous,
                        after=candidate,
                        authority_preserved=authority_ok,
                    )
                except (ControllerError, ValueError, OSError) as error:
                    outcome["error"] = str(error)[:240]
            outcome["outcome"] = category
            evaluation[split][category] += 1
            evaluation["cases"].append(outcome)

    @staticmethod
    def _apply_validation_gate(evaluation, active, episode, batches) -> None:
        if not active:
            evaluation["reasons"].append("learning_consumers_inactive")
        if any(evaluation[key]["unscored"] for key in batches):
            evaluation["reasons"].append("incomplete_validation")
        if any(evaluation[key]["regressed"] for key in batches):
            evaluation["reasons"].append("validation_regression")
        if not any(
            r["run_id"] == episode["id"] and r["outcome"] == "fixed"
            for r in evaluation["cases"]
        ):
            evaluation["reasons"].append("no_observed_failure_fixed")
        if not evaluation["development"]["fixed"]:
            evaluation["reasons"].append("no_development_improvement")
        if not evaluation["reasons"]:
            evaluation["gate"] = "eligible"

    def _candidate_evaluation(
        self, before, after, episode, validation, configuration, runtime_engine
    ):
        from anisguard.controller.context_controller_policy import extract_features
        from anisguard.controller.context_controller_runtime import ModuleRuntime

        batches, prepared = self._prepare_validation_cases(after, episode, validation)
        active = [
            name
            for name in ("grounding", "uncertainty")
            if configuration["modules"][name]["mode"] == "active"
        ]
        evaluation = {
            "schema_version": 1,
            "method": "autosaddler_inspired_paired_model_validation_v1",
            "qualification": "model_consumer_only_not_host_usefulness",
            "status": "evaluated" if active else "not_consumed",
            "gate": "blocked",
            "reasons": [],
            "active_consumers": active,
            "configuration_sha256": digest(configuration),
            "implementation_dependencies": _improvement_dependencies(),
            "runtime_identity": _improvement_runtime_identity(runtime_engine),
            "targets_used_as_inference_inputs": False,
            "split_semantics": (
                "family separation is caller-attested; "
                "episode/text disjointness is enforced"
            ),
            "cases": [],
            **{
                key: {
                    kind: 0
                    for kind in (
                        "fixed",
                        "regressed",
                        "still_failing",
                        "still_passing",
                        "unscored",
                    )
                }
                for key in batches
            },
        }
        began = _validation_clock()

        def predict(state, observed, request):
            # A private view shares no mutable model state with the live store.
            view = copy.copy(self)
            view.state = state
            handle, client = observed["context_handle"], observed["client_id"]
            context = {
                "preferences": view.applicable_preferences(
                    request, handle, client, synchronize=False
                ),
                "models": view.models_for(request, handle, client, synchronize=False),
                "learning_version": state["version"],
            }
            runtime = ModuleRuntime(
                runtime_engine,
                {"effective_configuration": configuration},
                personal_context=context,
            )
            runtime.prepare_context(request, extract_features(request), [])
            return {
                "meaning": runtime.meaning["axes"],
                "requirements": sorted(runtime.extra_requirements),
            }

        self._score_validation_cases(
            prepared, before, after, predict, evaluation, began
        )
        self._apply_validation_gate(evaluation, active, episode, batches)
        evaluation["elapsed_ms"] = (_validation_clock() - began) * 1000
        evaluation["dataset_sha256"] = digest(
            [
                {
                    k: row[k]
                    for k in (
                        "run_id",
                        "family_id",
                        "split",
                        "episode_sha256",
                        "target_sha256",
                    )
                }
                for row in evaluation["cases"]
            ]
        )
        return evaluation

    def _review_event(self, preview: dict, decision: str, **extra) -> dict:
        event = {
            "preview_id": preview["preview_id"],
            "decision": decision,
            "pre_version": preview["summary"]["pre_version"],
            "post_version": preview["summary"]["post_version"],
            **extra,
        }
        rows = (
            self._read("reviews.json")["events"]
            if self._path("reviews.json").exists()
            else []
        )
        rows = [
            r
            for r in rows
            if (r["preview_id"], r["decision"]) != (event["preview_id"], decision)
        ]
        self._write("reviews.json", {"events": (rows + [event])[-MAX_REVIEW_EVENTS:]})
        return event

    def history(self, limit: int = 16) -> dict:
        if type(limit) is not int or not 1 <= limit <= 32:
            raise ControllerError("Review history limit must be one to32")
        rows = (
            self._read("reviews.json")["events"]
            if self._path("reviews.json").exists()
            else []
        )
        return {
            "events": copy.deepcopy(rows[-limit:]),
            "retained_limit": MAX_REVIEW_EVENTS,
            "qualification": "auxiliary_learning_history_not_repository_memory",
        }

    def _reviewed_preview(self, message):
        preview_id = message.get("preview_id", "")
        if not isinstance(preview_id, str) or not re.fullmatch(
            r"learning-[a-f0-9]{32}", preview_id
        ):
            raise ControllerError("Invalid learning preview identity")
        preview = self._read(f"previews/{preview_id}.json")
        expected = digest(
            {
                "preview_id": preview_id,
                "summary": preview["summary"],
                "state": preview["after_state"],
            }
        )
        if (
            preview["ack_sha256"] != expected
            or message.get("acknowledgement") != expected
        ):
            raise ControllerError("Learning preview acknowledgement mismatch")
        return preview

    def reject(self, message: dict) -> dict:
        text_field(message.get("reviewer"), "reviewer", 160)
        reason = text_field(message.get("reason"), "reason", 240)
        if message.get("reviewer_kind") not in {
            "owner",
            "fixture",
            "delegate",
        } or SECRET.search(reason):
            raise ControllerError("Explicit non-sensitive learning review required")
        with self._transaction():
            preview = self._reviewed_preview(message)
            identity = preview["preview_id"]
            receipt_path = f"receipts/receipt-{identity}.json"
            if self._path(receipt_path).exists():
                receipt = self._read(receipt_path)
                if (
                    receipt.get("state") != "reversed"
                    or self._read_current()["version"] != receipt["pre_version"]
                ):
                    raise ControllerError(
                        "An applied update requires explicit receipt reversal"
                    )
            path = f"decisions/rejected-{identity}.json"
            if self._path(path).exists():
                decision = self._read(path)
            else:
                decision = {
                    "preview_id": identity,
                    "decision": "rejected",
                    "ack_sha256": preview["ack_sha256"],
                    "reason": reason,
                    "reviewer": message["reviewer"],
                    "reviewer_kind": message["reviewer_kind"],
                }
                self._write(path, decision, immutable=True)
                decision = self._read(path)
            self._review_event(preview, "rejected", reason=decision["reason"])
            return decision

    @staticmethod
    def _forget_association(state: dict, message: dict) -> str:
        identity = text_field(message.get("example_id"), "example_id", 160)
        if identity not in {x["id"] for x in state["examples"]} | {
            x["id"] for x in state["preferences"]
        }:
            raise ControllerError("Unknown learned association")
        state["examples"] = [x for x in state["examples"] if x["id"] != identity]
        state["preferences"] = [x for x in state["preferences"] if x["id"] != identity]
        state["forgotten_ids"] = list(
            dict.fromkeys(state["forgotten_ids"] + [identity])
        )
        return identity

    def _prepare_correction(self, message: dict) -> tuple[dict, dict, list | None]:
        episode = self.episode(message["run_id"])
        meaning = validate_meaning(message.get("meaning", {}))
        if not meaning or not any(v != "unknown" for v in meaning.values()):
            raise ControllerError("A reviewed meaning correction is required")
        if meaning.get("action_authority", "unknown") != "unknown":
            raise ControllerError(
                "Authority belongs to explicit current requests, "
                "not learned preferences"
            )
        scope = message.get("scope", "repository")
        if scope not in {
            "turn",
            "conversation",
            "task",
            "repository",
            "personal",
        }:
            raise ControllerError("Unknown correction scope")
        task_id = message.get("task_id", episode["request"].get("task_id"))
        if scope == "task":
            text_field(task_id, "task_id required for task-scoped correction", 160)
        conditions = message.get("conditions", {})
        if not isinstance(conditions, dict) or len(conditions) > 12:
            raise ControllerError("Bounded preference conditions required")
        from context_controller_contract import reject_labels

        reject_labels(conditions)
        requirements = message.get("requirements")
        if requirements is not None and (
            not isinstance(requirements, list) or set(requirements) - set(REQUIREMENTS)
        ):
            raise ControllerError("Unsupported reviewed evidence target")
        identity = "association-" + uuid.uuid4().hex
        from anisguard.controller.context_controller_policy import extract_features

        context = extract_features(episode["request"])
        context = {
            k: context[k]
            for k in (
                "phase",
                "planning_only",
                "debugging",
                "correction_present",
            )
        }
        row = {
            "id": identity,
            "text": foreground_text(episode["request"]),
            "context": context,
            "meaning": meaning,
            "scope": scope,
            "conditions": copy.deepcopy(conditions),
            "request_id": episode["request"]["request_id"],
            "task_id": task_id,
            "context_handle": episode["context_handle"],
            "client_id": episode["client_id"],
            "repo_scope": str(self.repo),
            "reviewed": True,
            "provenance": {
                "kind": "pending_review_of_observed_episode",
                "episode_id": episode["id"],
            },
        }
        if requirements is not None:
            row["requirements"] = list(dict.fromkeys(requirements))
        if self.profile_id is not None:
            row["developer_profile_id"] = self.profile_id
        return episode, row, requirements

    def preview(
        self,
        message: dict,
        *,
        forget: bool = False,
        validation=None,
        configuration=None,
        runtime_engine=None,
    ) -> dict:
        with self._transaction():
            before = self._current()
            state = copy.deepcopy(before)
            change_kind = "forget" if forget else message.get("change_kind", "both")
            if change_kind not in {"preference", "learning", "both", "forget"}:
                raise ControllerError("Unknown learning update kind")
            if forget:
                identity = self._forget_association(state, message)
                episode = None
                before_meaning = after_meaning = None
            else:
                episode, row, requirements = self._prepare_correction(message)
                identity, meaning = row["id"], row["meaning"]
                if change_kind in {"preference", "both"}:
                    state["preferences"].append(copy.deepcopy(row))
                if change_kind in {"learning", "both"}:
                    state["examples"].append(copy.deepcopy(row))
                if (
                    max(len(state["examples"]), len(state["preferences"]))
                    > MAX_EXAMPLES
                ):
                    raise ControllerError("Reviewed association capacity reached")
                before_meaning = episode["prediction"].get("meaning")
                after_meaning = resolve_meaning(
                    episode["request"], preferences=[{**row, "applicability": True}]
                )
            state = (
                self._fit(state)
                if change_kind in {"learning", "both", "forget"}
                else _version(state)
            )
            if not forget and change_kind in {"learning", "both"}:
                fitted = next(
                    group["grounding"]
                    for group in state["models"].values()
                    if identity in group["example_ids"]
                )
                proposal = _infer_simple_grounding(
                    fitted,
                    foreground_text(episode["request"]),
                    row["context"],
                    repo_scope=str(self.repo),
                )
                after_meaning = resolve_meaning(
                    episode["request"],
                    preferences=[{**row, "applicability": True}]
                    if change_kind == "both"
                    else [],
                    learned=proposal,
                )
            compared = (
                {}
                if forget
                else {
                    axis: {
                        "predicted_before_update": (before_meaning or {})
                        .get("axes", {})
                        .get(axis, "unknown"),
                        "reviewed_correction": target,
                        "matches": (before_meaning or {})
                        .get("axes", {})
                        .get(axis, "unknown")
                        == target,
                    }
                    for axis, target in meaning.items()
                    if target != "unknown"
                }
            )
            summary = {
                "pre_version": before["version"],
                "post_version": state["version"],
                "change_kind": change_kind,
                "scope": message.get("scope"),
                "before": before_meaning,
                "after": after_meaning,
                "proposed_changes": {
                    "direct_preference_edit": change_kind in {"preference", "both"},
                    "model_fitting": change_kind in {"learning", "both", "forget"},
                    "association_id": identity,
                    "examples_before": len(before["examples"]),
                    "examples_after": len(state["examples"]),
                    "parameters_changed": before.get("models") != state.get("models"),
                },
                "before_learning_assessment": {
                    "prediction_saved_before_correction": True,
                    "axis_comparisons": compared,
                    "matched_axes": sum(x["matches"] for x in compared.values()),
                    "provided_axes": len(compared),
                    "axis_agreement": sum(x["matches"] for x in compared.values())
                    / len(compared)
                    if compared
                    else None,
                    "targets_arrived_after_prediction": True,
                    "assessed_model_version": episode["model_version"]
                    if episode
                    else None,
                    "emitted_role_coverage": {
                        r: episode["prediction"]
                        .get("assessment", {})
                        .get("requirements", {})
                        .get(r, {})
                        .get("status")
                        == "excerpt"
                        for r in (requirements or [])
                    }
                    if episode
                    else {},
                    "corrected_replay_is_transfer": False,
                    "new_situation_quality": "unqualified",
                },
                "requires_review": True,
            }
            if validation is not None:
                summary["candidate_evaluation"] = self._candidate_evaluation(
                    before, state, episode, validation, configuration, runtime_engine
                )
            preview_id = "learning-" + digest({"summary": summary, "state": state})[:32]
            ack = digest({"preview_id": preview_id, "summary": summary, "state": state})
            record = {
                "preview_id": preview_id,
                "ack_sha256": ack,
                "summary": summary,
                "before_state": before,
                "after_state": state,
                "state": "previewed",
            }
            self._write(f"previews/{preview_id}.json", record, immutable=True)
            if validation is not None:
                self._review_event(
                    record,
                    "eligible"
                    if summary["candidate_evaluation"]["gate"] == "eligible"
                    else "blocked",
                )
            return {**summary, "preview_id": preview_id, "ack_sha256": ack}

    def _require_unrejected(self, preview_id: str, expected: str) -> None:
        if self._path(f"decisions/rejected-{preview_id}.json").exists():
            rejected = self._read(f"decisions/rejected-{preview_id}.json")
            if rejected.get("ack_sha256") != expected:
                raise ControllerError("Rejected learning decision binding drift")
            raise ControllerError("This learning preview was rejected")

    @staticmethod
    def _activation_states(preview: dict, forget: bool) -> tuple[dict, dict]:
        if (preview["summary"]["change_kind"] == "forget") != forget:
            raise ControllerError("Wrong activation route for learning preview")
        before, after = preview["before_state"], preview["after_state"]
        for state in (before, after):
            if _version(state)["version"] != state.get("version"):
                raise ControllerError("Learning preview state corruption")
        if (
            preview["summary"]["pre_version"] != before["version"]
            or preview["summary"]["post_version"] != after["version"]
        ):
            raise ControllerError("Learning preview version binding mismatch")
        return before, after

    def apply(
        self,
        message: dict,
        *,
        forget: bool = False,
        configuration=None,
        runtime_engine=None,
        source_feedback_context: tuple[str, str] | None = None,
    ) -> dict:
        preview_id = message.get("preview_id", "")
        if not re.fullmatch(r"learning-[a-f0-9]{32}", preview_id):
            raise ControllerError("Invalid learning preview identity")
        text_field(message.get("reviewer"), "reviewer", 160)
        if message.get("reviewer_kind") not in {"owner", "fixture", "delegate"}:
            raise ControllerError("Explicit reviewer kind required")
        with self._transaction():
            preview = self._reviewed_preview(message)
            expected = preview["ack_sha256"]
            self._require_unrejected(preview_id, expected)
            evaluation = preview["summary"].get("candidate_evaluation")
            if evaluation is not None:
                self._validate_improvement_activation(
                    evaluation, configuration, runtime_engine
                )
            before, after = self._activation_states(preview, forget)
            summary = preview["summary"]
            if summary.get("change_kind") == "source_feedback":
                self._validate_source_feedback_activation(
                    summary, message.get("reviewer_kind"), source_feedback_context
                )
            current = self._read_current()
            if current["version"] not in {before["version"], after["version"]}:
                raise ControllerError("Learning activation refused after state drift")
            receipt_id = "receipt-" + preview_id
            if self._path(f"receipts/{receipt_id}.json").exists():
                retained = self._read(f"receipts/{receipt_id}.json")
                if (
                    retained.get("state") == "applied"
                    and current["version"] == after["version"]
                ):
                    self.state = current
                    if evaluation is not None:
                        self._review_event(
                            preview, "applied", receipt_id=retained["receipt_id"]
                        )
                    return retained
            receipt = {
                "receipt_id": receipt_id,
                "preview_id": preview_id,
                "state": "pending",
                "pre_version": before["version"],
                "post_version": after["version"],
                "reviewer": message["reviewer"],
                "reviewer_kind": message["reviewer_kind"],
                "preview_ack_sha256": expected,
            }
            self._write(f"receipts/{receipt_id}.json", receipt)
            self._write(f"versions/{before['version']}.json", before, immutable=True)
            self._write(f"versions/{after['version']}.json", after, immutable=True)
            self._write("current.json", after)
            self.state = self._read_current()
            receipt["state"] = "applied"
            self._write(f"receipts/{receipt_id}.json", receipt)
            if evaluation is not None:
                self._review_event(preview, "applied", receipt_id=receipt_id)
            return receipt

    def _validate_improvement_activation(
        self, evaluation: dict, configuration, runtime_engine
    ) -> None:
        if evaluation.get("gate") != "eligible":
            raise ControllerError("Improvement validation did not pass")
        if (
            configuration is None
            or digest(configuration) != evaluation["configuration_sha256"]
        ):
            raise ControllerError("Improvement configuration changed after validation")
        if _improvement_dependencies() != evaluation["implementation_dependencies"]:
            raise ControllerError("Improvement implementation changed after validation")
        if (
            _improvement_runtime_identity(runtime_engine)
            != evaluation["runtime_identity"]
        ):
            raise ControllerError("Improvement runtime changed after validation")
        for row in evaluation["cases"]:
            if digest(self.episode(row["run_id"])) != row["episode_sha256"]:
                raise ControllerError("Improvement episode changed after validation")

    def _validate_source_feedback_activation(
        self,
        summary: dict,
        reviewer_kind: str,
        source_feedback_context: tuple[str, str] | None,
    ) -> None:
        if reviewer_kind != "owner":
            raise ControllerError("Owner review is required for source feedback")
        if source_feedback_context != (
            summary.get("context_handle"),
            summary.get("client_id"),
        ):
            raise ControllerError("Source feedback apply caller binding mismatch")
        decision = self._read(f"source-decisions/{summary['decision_id']}.json")
        execution = self._read(f"source-executions/{summary['decision_id']}.json")
        if digest(decision) != summary.get("decision_sha256"):
            raise ControllerError("Source decision changed after preview")
        if digest(execution) != summary.get("execution_sha256") or execution.get(
            "decision_sha256"
        ) != summary.get("decision_sha256"):
            raise ControllerError("Source execution changed after preview")

    def reverse(
        self,
        message: dict,
        *,
        source_feedback_context: tuple[str, str] | None = None,
    ) -> dict:
        receipt_id = message.get("receipt_id", "")
        if not re.fullmatch(r"receipt-learning-[a-f0-9]{32}", receipt_id):
            raise ControllerError("Invalid learning receipt identity")
        with self._transaction():
            receipt = self._read(f"receipts/{receipt_id}.json")
            preview = self._read(f"previews/{receipt['preview_id']}.json")
            summary = preview["summary"]
            # The dispatcher already binds the live handle to this repository
            # and developer-profile store. A restart expires the old handle;
            # an exact-receipt reversal must remain available to the same client.
            # Preview and apply keep their original-conversation binding.
            if summary.get("change_kind") == "source_feedback" and (
                not isinstance(source_feedback_context, tuple)
                or len(source_feedback_context) != 2
                or not all(
                    isinstance(value, str) and value
                    for value in source_feedback_context
                )
                or source_feedback_context[1] != summary.get("client_id")
            ):
                raise ControllerError(
                    "Source feedback reversal caller binding mismatch"
                )
            if message.get("acknowledgement") != receipt["post_version"]:
                raise ControllerError("Learning reversal acknowledgement mismatch")
            current = self._read_current()
            if (
                receipt["state"] in {"reversed", "reversing"}
                and current["version"] == receipt["pre_version"]
            ):
                receipt["state"] = "reversed"
                self._write(f"receipts/{receipt_id}.json", receipt)
                self.state = current
                self._review_event(preview, "reversed", receipt_id=receipt_id)
                return receipt
            if current["version"] != receipt["post_version"]:
                raise ControllerError("Learning reversal refused after state drift")
            before = self._read(f"versions/{receipt['pre_version']}.json")
            if (
                _version(before)["version"] != before.get("version")
                or before["version"] != receipt["pre_version"]
            ):
                raise ControllerError("Learning reversal preimage corruption")
            if {x["id"] for x in before["examples"] + before["preferences"]} & set(
                current["forgotten_ids"]
            ):
                raise ControllerError(
                    "Rollback would resurrect a forgotten association; "
                    "explicit new review required"
                )
            receipt["state"] = "reversing"
            self._write(f"receipts/{receipt_id}.json", receipt)
            self._write("current.json", before)
            self.state = self._read_current()
            receipt["state"] = "reversed"
            self._write(f"receipts/{receipt_id}.json", receipt)
            self._review_event(preview, "reversed", receipt_id=receipt_id)
            return receipt
