#!/usr/bin/env python3
"""Unified, transparent, owner-reversible retrieval learning state for AnisGuard.

Bridges real session outcomes (verified checkpoints, edited files, explicit owner
feedback, and tool traces) into ONE inspectable state file
(.agents/working/unified-learning-v1.json) consumed directly by gem-core's
Hybrid RRF ranking (loadUnifiedPathBoosts) and Capability Broker tool priors.
"""

from __future__ import annotations

import argparse
import contextlib
import copy
import datetime
import hashlib
import json
import math
import os
import re
import stat
import sys
import tempfile
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

try:
    import fcntl
except ImportError:
    fcntl = None  # type: ignore[assignment]
try:
    import msvcrt
except ImportError:
    msvcrt = None  # type: ignore[assignment]

VALID_LEARNING_ORIGINS = frozenset({"operational", "eval", "shadow"})

STATE_FILENAME = "unified-learning-v1.json"
MAX_BOOST = 0.35
STEP_HELPFUL = 0.06
STEP_NOISE = -0.05
LIAISON_STEP_COMPLETED = 0.025
LIAISON_STEP_REJECTED = -0.02
LIAISON_MAX_BOOST = 0.22
MAX_EVENTS = 250
ANCHOR_PATH_RE = re.compile(
    r"\b([A-Za-z0-9_./-]+\.(?:py|cpp|hpp|h|ts|tsx|js|jsx|ps1|sh|md|json|html|css))\b"
)

# Online Learning-to-Rank (PDGD — Oosterhuis & de Rijke, CIKM 2018) feature contract.
# Matches src/core/continuous_ranker.hpp kFeatureDim=8 slot-for-slot.
PDGD_FEATURE_NAMES: tuple[str, ...] = (
    "bm25_norm",
    "path_symbol_norm",
    "query_coverage_norm",
    "ast_ppr_norm",
    "hela_assoc_norm",
    "role_suitability",
    "flyhash_sim_norm",
    "outcome_path_prior",
)
DEFAULT_PDGD_WEIGHTS: tuple[float, ...] = (
    0.38,  # bm25_norm
    0.25,  # path_symbol_norm
    0.15,  # query_coverage_norm
    0.09,  # ast_ppr_norm
    0.08,  # hela_assoc_norm
    0.08,  # role_suitability
    0.07,  # flyhash_sim_norm
    0.18,  # outcome_path_prior
)
PDGD_MIN_WEIGHT = 0.01
PDGD_MAX_WEIGHT = 1.25
PDGD_BASE_LR = 0.04
PDGD_L2_ANCHOR = 0.015
GLOBAL_PDGD_EMA_ALPHA = 0.08
GLOBAL_PDGD_PRIOR_STRENGTH = 8.0
GLOBAL_PDGD_MAX_HISTORY = 64

# Unified Multi-Memory-Factor Retrieval & Decay Rate Controls (memory_factors_v1)
# Single reversible surface tuning all 7 AnisGuard memory/retrieval tiers.
DEFAULT_MEMORY_FACTORS: dict[str, float] = {
    "genesis_weight": 1.0,  # Permanent foundation tier (decay = 0.0)
    "core_weight": 0.95,  # Slow-decay core invariants
    "episodic_actr_decay": 0.50,  # ACT-R power-law decay (protected ceil(N/4) head)
    "playbook_weight": 1.05,  # Validated fix playbooks (project_patterns.md)
    "cold_archive_min_sim": 0.165,  # FlyHash relevance floor (T504 guard)
    "hela_coedit_fallback": 0.70,  # Hub-damped cross-file HeLa co-edit factor
    "pdgd_prior_strength": 8.0,  # Empirical-Bayes global prior shrinkage strength
}
MEMORY_FACTOR_BOUNDS: dict[str, tuple[float, float]] = {
    "genesis_weight": (0.50, 1.50),
    "core_weight": (0.50, 1.50),
    "episodic_actr_decay": (0.10, 1.50),
    "playbook_weight": (0.50, 1.50),
    "cold_archive_min_sim": (0.08, 0.40),
    "hela_coedit_fallback": (0.20, 1.00),
    "pdgd_prior_strength": (1.0, 32.0),
}
_TRANSIENT_RECOVERY_KEYS: tuple[str, ...] = (
    "corrupt_recovered",
    "corrupt_backup_path",
    "corrupt_reason",
    "corrupt_backup_error",
    "load_error",
)


def _env_flag_truthy(name: str) -> bool:
    raw = os.environ.get(name, "").strip().lower()
    return raw in {"1", "true", "yes", "on"}


def _env_flag_enabled(name: str, default: bool = True) -> bool:
    raw = os.environ.get(name)
    if raw is None or not raw.strip():
        return default
    cleaned = raw.strip().lower()
    if cleaned in {"0", "false", "no", "off"}:
        return False
    if cleaned in {"1", "true", "yes", "on"}:
        return True
    return default


def _is_observer_or_read_only() -> bool:
    return _env_flag_truthy("ANISGUARD_OBSERVER_MODE") or _env_flag_truthy(
        "ANISGUARD_CONNECTED_SCOPE_READ_ONLY"
    )


def _is_global_pdgd_disabled() -> bool:
    return not _env_flag_enabled(
        "ANISGUARD_GLOBAL_PDGD_ENABLE", default=True
    ) or _env_flag_truthy("ANISGUARD_GLOBAL_PDGD_DISABLE")


def _is_read_only_learning_env() -> bool:
    return _is_observer_or_read_only() or _is_global_pdgd_disabled()


def _is_ephemeral_or_test_repo(repo_root: str | Path) -> bool:
    try:
        resolved = Path(repo_root).resolve()
    except OSError:
        return True
    temp_roots = [Path(tempfile.gettempdir()).resolve()]
    if os.name == "posix":
        root_dir = Path(os.sep)
        temp_roots.extend(
            [
                root_dir / "tmp",
                root_dir / "var" / "tmp",
                root_dir / "dev" / "shm",
            ]
        )
    for troot in temp_roots:
        try:
            resolved.relative_to(troot)
            return True
        except ValueError:
            continue
    for part in resolved.parts:
        low = part.lower()
        if (
            low.startswith("pytest-")
            or low.startswith("ag_phase")
            or low.startswith("ag_p")
        ):
            return True
    return False


def _is_isolated_global_prior_override() -> bool:
    explicit = os.environ.get("ANISGUARD_GLOBAL_PDGD_PATH", "").strip()
    if not explicit:
        return False
    try:
        target = Path(explicit).expanduser().resolve()
        home_ag = (Path.home() / ".anisguard").resolve()
        try:
            target.relative_to(home_ag)
            return False
        except ValueError:
            return True
    except OSError:
        return False


def global_prior_path() -> Path:
    explicit = os.environ.get("ANISGUARD_GLOBAL_PDGD_PATH", "").strip()
    if explicit:
        candidate = Path(explicit).expanduser()
        return (
            (candidate.parent.resolve() / candidate.name)
            if candidate.name
            else candidate.resolve()
        )
    return Path.home() / ".anisguard" / "learning" / "global_pdgd_prior.json"


def _is_real_int(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _is_finite_number(value: Any) -> bool:
    return (
        isinstance(value, (int, float))
        and not isinstance(value, bool)
        and math.isfinite(float(value))
    )


def _reject_nonfinite_json(token: str) -> Any:
    raise ValueError(f"non-finite JSON constant: {token}")


def _parse_json_object(raw_bytes: bytes) -> dict[str, Any]:
    text = raw_bytes.decode("utf-8")
    data = json.loads(text, parse_constant=_reject_nonfinite_json)
    if not isinstance(data, dict):
        raise ValueError(f"expected JSON object, got {type(data).__name__}")
    sv = data.get("schema_version")
    if not (_is_real_int(sv) and sv == 1):
        raise ValueError(f"invalid schema_version: {sv!r}")
    return data


def _validate_pdgd_weights(raw_w: Any, *, clamp: bool = False) -> list[float]:
    if not isinstance(raw_w, list) or len(raw_w) != len(DEFAULT_PDGD_WEIGHTS):
        raise ValueError("pdgd_weights must be an 8-element numeric list")
    if not all(_is_finite_number(x) for x in raw_w):
        raise ValueError("pdgd_weights contains non-numeric or non-finite element")
    if clamp:
        return [
            round(max(PDGD_MIN_WEIGHT, min(PDGD_MAX_WEIGHT, float(x))), 5)
            for x in raw_w
        ]
    return [float(x) for x in raw_w]


def _validate_nonneg_int(data: dict[str, Any], key: str, default: int = 0) -> int:
    if key not in data:
        return default
    val = data[key]
    if not (_is_real_int(val) and val >= 0):
        raise ValueError(f"{key} must be a non-negative integer")
    return val


def _validate_str_list(data: dict[str, Any], key: str, default: list[str]) -> list[str]:
    if key not in data:
        return list(default)
    val = data[key]
    if not isinstance(val, list) or not all(isinstance(item, str) for item in val):
        raise ValueError(f"{key} must be a list of strings")
    return val


def _validate_dict_of_dicts(data: dict[str, Any], key: str) -> list[dict[str, Any]]:
    if key not in data:
        return []
    val = data[key]
    if not isinstance(val, list) or not all(isinstance(item, dict) for item in val):
        raise ValueError(f"{key} must be a list of objects")
    return val


def _validate_path_boosts(data: dict[str, Any]) -> dict[str, float]:
    if "path_boosts" not in data:
        return {}
    raw = data["path_boosts"]
    if not isinstance(raw, dict):
        raise ValueError("path_boosts must be an object")
    for k, v in raw.items():
        if not isinstance(k, str) or not _is_finite_number(v):
            raise ValueError("path_boosts entries must map str -> finite number")
    return raw


def _validate_tool_priors(data: dict[str, Any]) -> dict[str, int]:
    if "tool_priors" not in data:
        return {}
    raw = data["tool_priors"]
    if not isinstance(raw, dict):
        raise ValueError("tool_priors must be an object")
    for k, v in raw.items():
        if not isinstance(k, str) or not _is_real_int(v):
            raise ValueError("tool_priors entries must map str -> int")
    return raw


def _read_raw_bytes_nofollow(path: Path) -> tuple[bytes, os.stat_result]:
    if path.is_symlink():
        raise OSError(f"Refusing symlinked learning file: {path}")
    flags = (
        os.O_RDONLY
        | getattr(os, "O_NOFOLLOW", 0)
        | getattr(os, "O_NONBLOCK", 0)
        | getattr(os, "O_BINARY", 0)
    )
    fd = os.open(path, flags)
    try:
        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode):
            raise OSError(f"Refusing non-regular learning file: {path}")
        chunks: list[bytes] = []
        while True:
            chunk = os.read(fd, 65536)
            if not chunk:
                break
            chunks.append(chunk)
        return b"".join(chunks), st
    finally:
        os.close(fd)


def _candidate_corrupt_backup_path(path: Path, ts: str, attempt: int) -> Path:
    if attempt == 0:
        return path.parent / f"{path.stem}.corrupt.{ts}{path.suffix}"
    return path.parent / f"{path.stem}.corrupt.{ts}.{attempt}{path.suffix}"


def _try_place_backup(tmp_name: str, candidate: Path, raw_bytes: bytes) -> bool:
    if candidate.is_symlink() or os.path.lexists(candidate):
        return False
    try:
        os.link(tmp_name, candidate)
        return True
    except FileExistsError:
        return False
    except OSError:
        flags = (
            os.O_WRONLY
            | os.O_CREAT
            | os.O_EXCL
            | getattr(os, "O_NOFOLLOW", 0)
            | getattr(os, "O_BINARY", 0)
        )
        try:
            bfd = os.open(candidate, flags, 0o600)
        except FileExistsError:
            return False
        with os.fdopen(bfd, "wb") as handle:
            handle.write(raw_bytes)
            handle.flush()
            os.fsync(handle.fileno())
        return True


def _write_corrupt_backup_atomic(path: Path, raw_bytes: bytes) -> Path:
    if path.parent.is_symlink():
        raise OSError(f"Refusing symlinked backup directory: {path.parent}")
    ts = datetime.datetime.now(datetime.timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    fd, tmp_name = tempfile.mkstemp(
        prefix=f".{path.stem}.corrupt.", dir=str(path.parent)
    )
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(raw_bytes)
            handle.flush()
            os.fsync(handle.fileno())
        for attempt in range(1000):
            candidate = _candidate_corrupt_backup_path(path, ts, attempt)
            if _try_place_backup(tmp_name, candidate, raw_bytes):
                return candidate
        raise OSError(f"Exhausted corrupt backup names for {path}")
    finally:
        if os.path.lexists(tmp_name):
            try:
                os.unlink(tmp_name)
            except OSError as exc:
                sys.stderr.write(
                    f"[unified_learning] WARNING: failed to clean temp backup {tmp_name}: {exc}\n"
                )


def _unlink_if_unchanged(path: Path, source_stat: os.stat_result | None) -> None:
    try:
        cur_st = os.lstat(path)
    except FileNotFoundError:
        return
    except OSError as exc:
        sys.stderr.write(
            f"[unified_learning] WARNING: could not stat corrupt source {path}: {exc}\n"
        )
        return
    if stat.S_ISLNK(cur_st.st_mode):
        return
    if source_stat is not None and (
        cur_st.st_ino != source_stat.st_ino
        or cur_st.st_size != source_stat.st_size
        or cur_st.st_mtime_ns != source_stat.st_mtime_ns
    ):
        return
    try:
        os.unlink(path)
    except OSError as exc:
        sys.stderr.write(
            f"[unified_learning] WARNING: could not unlink quarantined corrupt file {path}: {exc}\n"
        )


def _quarantine_corrupt_file(
    path: Path,
    raw_bytes: bytes,
    source_stat: os.stat_result | None,
    reason: str,
    label: str,
) -> tuple[str | None, str | None]:
    if _is_observer_or_read_only():
        sys.stderr.write(
            f"[unified_learning] WARNING: corrupt {label} at {path} ({reason}); "
            "skipped backup/quarantine in read-only mode.\n"
        )
        return None, "skipped in read-only/observer mode"
    try:
        backup_path = _write_corrupt_backup_atomic(path, raw_bytes)
    except OSError as exc:
        sys.stderr.write(
            f"[unified_learning] WARNING: corrupt {label} at {path} ({reason}); "
            f"failed to preserve backup: {exc}\n"
        )
        return None, str(exc)
    _unlink_if_unchanged(path, source_stat)
    sys.stderr.write(
        f"[unified_learning] WARNING: corrupt {label} at {path} ({reason}); "
        f"preserved exact bytes at {backup_path}\n"
    )
    return str(backup_path), None


def _load_validated_json_or_recover(
    path: Path,
    default_factory: Callable[[], dict[str, Any]],
    validator: Callable[[bytes], dict[str, Any]],
    label: str,
) -> dict[str, Any]:
    try:
        raw_bytes, source_stat = _read_raw_bytes_nofollow(path)
    except FileNotFoundError:
        return default_factory()
    except OSError as exc:
        sys.stderr.write(
            f"[unified_learning] WARNING: unreadable {label} at {path}: {exc}; "
            "using default state without overwriting.\n"
        )
        fallback = default_factory()
        fallback["corrupt_recovered"] = False
        fallback["corrupt_backup_path"] = None
        fallback["load_error"] = str(exc)
        return fallback

    try:
        return validator(raw_bytes)
    except (json.JSONDecodeError, ValueError) as exc:
        backup_path, backup_err = _quarantine_corrupt_file(
            path, raw_bytes, source_stat, str(exc), label
        )
        recovered = default_factory()
        recovered["corrupt_recovered"] = True
        recovered["corrupt_backup_path"] = backup_path
        recovered["corrupt_reason"] = str(exc)
        if backup_err is not None:
            recovered["corrupt_backup_error"] = backup_err
        return recovered


def _attach_corruption_metadata(
    target: dict[str, Any], source: dict[str, Any]
) -> dict[str, Any]:
    if source.get("corrupt_recovered"):
        target["corrupt_recovered"] = True
        target["corrupt_backup_path"] = source.get("corrupt_backup_path")
        if source.get("corrupt_reason"):
            target["corrupt_reason"] = source["corrupt_reason"]
        if source.get("corrupt_backup_error"):
            target["corrupt_backup_error"] = source["corrupt_backup_error"]
    elif source.get("load_error"):
        target["corrupt_recovered"] = False
        target["corrupt_backup_path"] = None
        target["load_error"] = source["load_error"]
    return target


def _default_global_prior() -> dict[str, Any]:
    return {
        "schema_version": 1,
        "owner": "anisguard-global-pdgd-prior-v1",
        "updated_at": _utc_now(),
        "pdgd_feature_names": list(PDGD_FEATURE_NAMES),
        "pdgd_weights": list(DEFAULT_PDGD_WEIGHTS),
        "global_updates": 0,
        "history": [],
    }


def _parse_and_validate_global_prior(raw_bytes: bytes) -> dict[str, Any]:
    data = _parse_json_object(raw_bytes)
    if "pdgd_weights" not in data:
        raise ValueError("missing pdgd_weights")
    data["pdgd_weights"] = _validate_pdgd_weights(data["pdgd_weights"], clamp=True)
    data["pdgd_feature_names"] = _validate_str_list(
        data, "pdgd_feature_names", list(PDGD_FEATURE_NAMES)
    )
    data["global_updates"] = _validate_nonneg_int(data, "global_updates", 0)
    data["history"] = _validate_dict_of_dicts(data, "history")
    return data


def load_global_pdgd_prior() -> dict[str, Any]:
    """Load the compact 8-float hierarchical global PDGD prior (~250 B, zero repo facts)."""
    if _is_global_pdgd_disabled():
        return _default_global_prior()
    return _load_validated_json_or_recover(
        global_prior_path(),
        _default_global_prior,
        _parse_and_validate_global_prior,
        "global PDGD prior",
    )


@contextlib.contextmanager
def _learning_file_lock(target_path: Path) -> Iterator[None]:
    """Serialize read-modify-write learning mutations across processes."""
    target_path.parent.mkdir(parents=True, exist_ok=True)
    lock_path = target_path.with_name(f".{target_path.name}.lock")
    flags = os.O_RDWR | os.O_CREAT | getattr(os, "O_NOFOLLOW", 0)
    fd = os.open(lock_path, flags, 0o600)
    locked = False
    try:
        if fcntl is not None:
            fcntl.flock(fd, fcntl.LOCK_EX)
            locked = True
        elif msvcrt is not None:
            msvcrt.locking(fd, msvcrt.LK_LOCK, 1)
            locked = True
        yield
    finally:
        if locked:
            try:
                if fcntl is not None:
                    fcntl.flock(fd, fcntl.LOCK_UN)
                elif msvcrt is not None:
                    os.lseek(fd, 0, os.SEEK_SET)
                    msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)
            except OSError as exc:
                sys.stderr.write(f"[unified_learning] lock release warning: {exc}\n")
        os.close(fd)


def _resolve_learning_origin(origin: str | None, source: str) -> str:
    norm = str(origin or "").strip().lower()
    if norm in VALID_LEARNING_ORIGINS:
        return norm
    src_low = str(source or "").strip().lower()
    if src_low.startswith(("train_", "eval_", "replay_", "benchmark_")):
        return "eval"
    if "shadow" in src_low:
        return "shadow"
    return "operational"


def update_global_pdgd_prior(
    local_weights: list[float],
    *,
    repo_root: str | Path,
    source: str = "pdgd_outcome",
    origin: str | None = None,
    tx_id: str | None = None,
) -> dict[str, Any]:
    """Gently fold 8-float search instincts into the global prior without storing any repo facts."""
    if _is_read_only_learning_env():
        return {"status": "skipped", "reason": "read_only_or_disabled"}
    resolved_origin = _resolve_learning_origin(origin, source)
    if resolved_origin != "operational":
        return {
            "status": "skipped",
            "reason": f"non_operational_origin:{resolved_origin}",
        }
    if not _is_isolated_global_prior_override() and (
        os.environ.get("PYTEST_CURRENT_TEST") or _is_ephemeral_or_test_repo(repo_root)
    ):
        return {"status": "skipped", "reason": "ephemeral_or_test_repo_blocked"}
    try:
        from anisguard.core.storage_layout import is_git_tracked_relpath

        if is_git_tracked_relpath(
            Path(repo_root).resolve(), ".agents/working/unified-learning-v1.json"
        ):
            return {"status": "skipped", "reason": "git_tracked_learning_state_blocked"}
    except ImportError:
        pass
    dim = len(DEFAULT_PDGD_WEIGHTS)
    if len(local_weights) != dim or not all(
        _is_finite_number(x) for x in local_weights
    ):
        raise ValueError(f"local_weights must have {dim} finite numeric elements")
    path = global_prior_path()
    with _learning_file_lock(path):
        prior = load_global_pdgd_prior()
        before = [float(x) for x in prior["pdgd_weights"]]
        after: list[float] = []
        max_step_delta = 0.03
        for k in range(dim):
            clamped_local = max(
                PDGD_MIN_WEIGHT, min(PDGD_MAX_WEIGHT, float(local_weights[k]))
            )
            blended = (1.0 - GLOBAL_PDGD_EMA_ALPHA) * before[
                k
            ] + GLOBAL_PDGD_EMA_ALPHA * clamped_local
            anchored = blended - 0.005 * (blended - DEFAULT_PDGD_WEIGHTS[k])
            bounded_step = before[k] + max(
                -max_step_delta, min(max_step_delta, anchored - before[k])
            )
            after.append(
                round(max(PDGD_MIN_WEIGHT, min(PDGD_MAX_WEIGHT, bounded_step)), 5)
            )
        repo_hash = hashlib.sha256(
            str(Path(repo_root).resolve()).encode("utf-8")
        ).hexdigest()[:12]
        event_id = (
            "gp-"
            + hashlib.sha256(
                f"{_utc_now()}:{repo_hash}:{after}:{tx_id or ''}".encode("utf-8")
            ).hexdigest()[:12]
        )
        prior["pdgd_weights"] = after
        prior["global_updates"] = int(prior.get("global_updates", 0)) + 1
        prior["updated_at"] = _utc_now()
        history = list(prior.get("history", []))
        hist_entry: dict[str, Any] = {
            "event_id": event_id,
            "timestamp_utc": prior["updated_at"],
            "repo_hash": repo_hash,
            "source": source[:60],
            "origin": resolved_origin,
            "before": before,
            "after": after,
        }
        if tx_id:
            hist_entry["tx_id"] = str(tx_id)[:64]
        history.append(hist_entry)
        if len(history) > GLOBAL_PDGD_MAX_HISTORY:
            history = history[-GLOBAL_PDGD_MAX_HISTORY:]
        prior["history"] = history
        _atomic_write_json(path, prior)
        return _attach_corruption_metadata(
            {
                "status": "updated",
                "event_id": event_id,
                "global_updates": prior["global_updates"],
                "before": before,
                "after": after,
            },
            prior,
        )


def _replay_weight_suffix(
    base_weights: list[float],
    suffix: list[dict[str, Any]],
    before_key: str,
    after_key: str,
) -> list[float]:
    dim = len(DEFAULT_PDGD_WEIGHTS)
    cur = [float(x) for x in base_weights]
    for item in suffix:
        b_vec = item.get(before_key)
        a_vec = item.get(after_key)
        if (
            not isinstance(b_vec, list)
            or not isinstance(a_vec, list)
            or len(b_vec) != dim
            or len(a_vec) != dim
        ):
            continue
        item[before_key] = list(cur)
        cur = [
            round(
                max(
                    PDGD_MIN_WEIGHT,
                    min(PDGD_MAX_WEIGHT, cur[k] + (float(a_vec[k]) - float(b_vec[k]))),
                ),
                5,
            )
            for k in range(dim)
        ]
        item[after_key] = list(cur)
    return cur


def reverse_global_pdgd_prior(event_id: str | None = None) -> dict[str, Any]:
    """Reversibly undo the latest (or named) global PDGD prior update with suffix replay."""
    if _is_read_only_learning_env():
        return {"status": "skipped", "reason": "read_only_or_disabled"}
    path = global_prior_path()
    if not path.is_file() and not path.is_symlink():
        return {"status": "nothing_to_reverse"}
    with _learning_file_lock(path):
        prior = load_global_pdgd_prior()
        history = list(prior.get("history", []))
        if not history:
            return _attach_corruption_metadata({"status": "nothing_to_reverse"}, prior)
        idx = len(history) - 1
        if event_id is not None:
            matches = [
                i for i, item in enumerate(history) if item.get("event_id") == event_id
            ]
            if not matches:
                return {"status": "event_not_found", "event_id": event_id}
            idx = matches[-1]
        entry = history.pop(idx)
        before = entry.get("before")
        if isinstance(before, list) and len(before) == len(DEFAULT_PDGD_WEIGHTS):
            prior["pdgd_weights"] = _replay_weight_suffix(
                before, history[idx:], "before", "after"
            )
            prior["global_updates"] = max(0, int(prior.get("global_updates", 1)) - 1)
        prior["history"] = history
        prior["updated_at"] = _utc_now()
        _atomic_write_json(path, prior)
        return _attach_corruption_metadata(
            {
                "status": "reversed",
                "reversed_event_id": entry.get("event_id"),
                "replayed_suffix_events": len(history) - idx,
                "global_updates": prior["global_updates"],
                "pdgd_weights": prior["pdgd_weights"],
            },
            prior,
        )


def _validate_memory_factors(data: dict[str, Any]) -> dict[str, float]:
    raw = data.get("memory_factors")
    out = dict(DEFAULT_MEMORY_FACTORS)
    if not isinstance(raw, dict):
        return out
    for k, (lo, hi) in MEMORY_FACTOR_BOUNDS.items():
        val = raw.get(k)
        if _is_finite_number(val):
            out[k] = round(max(lo, min(hi, float(val))), 4)
    return out


def _effective_pdgd_weights_from(
    local_state: dict[str, Any], prior: dict[str, Any]
) -> list[float]:
    local_w = [
        float(x) for x in local_state.get("pdgd_weights", list(DEFAULT_PDGD_WEIGHTS))
    ]
    local_n = int(local_state.get("pdgd_updates", 0))
    global_n = int(prior.get("global_updates", 0))
    if global_n <= 0:
        return local_w
    global_w = [float(x) for x in prior["pdgd_weights"]]
    if local_n <= 0:
        return global_w
    factors = _validate_memory_factors(local_state)
    prior_strength = factors.get("pdgd_prior_strength", GLOBAL_PDGD_PRIOR_STRENGTH)
    alpha = local_n / (local_n + prior_strength)
    return [
        round((1.0 - alpha) * global_w[k] + alpha * local_w[k], 5)
        for k in range(len(DEFAULT_PDGD_WEIGHTS))
    ]


def effective_pdgd_weights(repo_root: str | Path) -> list[float]:
    """Return hierarchical empirical-Bayes shrunk weights matching C++ continuous_ranker.hpp."""
    return _effective_pdgd_weights_from(
        _load_state_readonly(repo_root), load_global_pdgd_prior()
    )


def _utc_now() -> str:
    return datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _state_path(repo_root: str | Path) -> Path:
    return Path(repo_root).resolve() / ".agents" / "working" / STATE_FILENAME


def _default_state(repo_root: str | Path) -> dict[str, Any]:
    return {
        "schema_version": 1,
        "owner": "anisguard-unified-learning-v1",
        "repo_scope": str(Path(repo_root).resolve()),
        "updated_at": _utc_now(),
        "path_boosts": {},
        "tool_priors": {},
        "pdgd_feature_names": list(PDGD_FEATURE_NAMES),
        "pdgd_weights": list(DEFAULT_PDGD_WEIGHTS),
        "pdgd_updates": 0,
        "memory_factors": dict(DEFAULT_MEMORY_FACTORS),
        "events": [],
    }


_STATE_CACHE: dict[str, tuple[tuple[int, int, int, int, int], dict[str, Any]]] = {}
_STATE_CACHE_MAX = 16


def _stat_key(path: Path) -> tuple[int, int, int, int, int] | None:
    try:
        st = path.stat()
    except OSError:
        return None
    return (st.st_dev, st.st_ino, st.st_mtime_ns, st.st_ctime_ns, st.st_size)


def _invalidate_state_cache(path: Path) -> None:
    _STATE_CACHE.pop(str(path), None)


def _atomic_write_json(
    path: Path, payload: dict[str, Any], *, fsync: bool = True
) -> None:
    if _is_observer_or_read_only():
        raise PermissionError(
            f"Refusing to mutate unified learning state in read-only/observer mode: {path}"
        )
    if path.is_symlink():
        raise OSError(f"Refusing to write through symlink: {path}")
    path.parent.mkdir(parents=True, exist_ok=True)
    clean_payload = {
        k: v for k, v in payload.items() if k not in _TRANSIENT_RECOVERY_KEYS
    }
    raw = (json.dumps(clean_payload, indent=2, sort_keys=True) + "\n").encode("utf-8")
    fd, tmp_name = tempfile.mkstemp(prefix=f".{path.name}.", dir=str(path.parent))
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(raw)
            handle.flush()
            if fsync:
                os.fsync(handle.fileno())
        os.replace(tmp_name, path)
        _invalidate_state_cache(path)
    except BaseException:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise


def _validate_optional_str(data: dict[str, Any], key: str, default: str) -> str:
    if key not in data:
        return default
    val = data[key]
    if not isinstance(val, str):
        raise ValueError(f"{key} must be a string")
    return val


def _parse_and_validate_state(
    raw_bytes: bytes, repo_root: str | Path
) -> dict[str, Any]:
    data = _parse_json_object(raw_bytes)
    canonical_repo = str(Path(repo_root).resolve())
    stored_scope = _validate_optional_str(data, "repo_scope", canonical_repo)
    foreign_scope = bool(stored_scope and stored_scope != canonical_repo)
    data["repo_scope"] = canonical_repo
    data["updated_at"] = _validate_optional_str(data, "updated_at", _utc_now())
    data["path_boosts"] = {} if foreign_scope else _validate_path_boosts(data)
    data["tool_priors"] = {} if foreign_scope else _validate_tool_priors(data)
    data["pdgd_feature_names"] = _validate_str_list(
        data, "pdgd_feature_names", list(PDGD_FEATURE_NAMES)
    )
    if "pdgd_weights" in data and not foreign_scope:
        data["pdgd_weights"] = _validate_pdgd_weights(data["pdgd_weights"], clamp=True)
    else:
        data["pdgd_weights"] = list(DEFAULT_PDGD_WEIGHTS)
    data["pdgd_updates"] = (
        0 if foreign_scope else _validate_nonneg_int(data, "pdgd_updates", 0)
    )
    data["memory_factors"] = _validate_memory_factors(data)
    data["events"] = [] if foreign_scope else _validate_dict_of_dicts(data, "events")
    return data


def _load_state_readonly(repo_root: str | Path) -> dict[str, Any]:
    """Return cached validated state without deep-copying for read-only accessors."""
    path = _state_path(repo_root)
    cache_key = str(path)
    skey = _stat_key(path)
    if skey is not None:
        cached = _STATE_CACHE.get(cache_key)
        if cached is not None and cached[0] == skey:
            return cached[1]
    loaded = _load_validated_json_or_recover(
        path,
        lambda: _default_state(repo_root),
        lambda raw: _parse_and_validate_state(raw, repo_root),
        "unified learning state",
    )
    if skey is not None and not loaded.get("corrupt_state_quarantined"):
        if len(_STATE_CACHE) >= _STATE_CACHE_MAX:
            _STATE_CACHE.clear()
        _STATE_CACHE[cache_key] = (skey, copy.deepcopy(loaded))
    return loaded


def load_state(repo_root: str | Path, *, use_cache: bool = True) -> dict[str, Any]:
    if use_cache:
        return copy.deepcopy(_load_state_readonly(repo_root))
    path = _state_path(repo_root)
    return _load_validated_json_or_recover(
        path,
        lambda: _default_state(repo_root),
        lambda raw: _parse_and_validate_state(raw, repo_root),
        "unified learning state",
    )


def _normalize_rel_path(repo_root: Path, raw_path: str) -> str | None:
    cleaned = raw_path.strip().replace("\\", "/")
    while cleaned.startswith("./"):
        cleaned = cleaned[2:]
    if not cleaned or ".." in cleaned.split("/") or cleaned.startswith("/"):
        return None
    candidate = (repo_root / cleaned).resolve()
    try:
        rel = candidate.relative_to(repo_root)
    except ValueError:
        return None
    return rel.as_posix() if candidate.is_file() else None


def _apply_feedback_path_and_tool_deltas(
    repo: Path,
    state: dict[str, Any],
    paths: list[str] | None,
    tools: list[str] | None,
    outcome: str,
) -> tuple[dict[str, dict[str, float]], dict[str, dict[str, int]]]:
    delta = STEP_HELPFUL if outcome == "helpful" else STEP_NOISE
    path_changes: dict[str, dict[str, float]] = {}
    for raw in paths or []:
        rel = _normalize_rel_path(repo, raw)
        if not rel:
            continue
        before = float(state["path_boosts"].get(rel, 0.0))
        after = round(max(0.0, min(MAX_BOOST, before + delta)), 4)
        if after > 0.0:
            state["path_boosts"][rel] = after
        else:
            state["path_boosts"].pop(rel, None)
        path_changes[rel] = {"before": before, "after": after}

    tool_changes: dict[str, dict[str, int]] = {}
    for tool in tools or []:
        tname = tool.strip()
        if not tname or len(tname) > 80:
            continue
        before_cnt = int(state["tool_priors"].get(tname, 0))
        after_cnt = max(0, before_cnt + (1 if outcome == "helpful" else -1))
        if after_cnt > 0:
            state["tool_priors"][tname] = after_cnt
        else:
            state["tool_priors"].pop(tname, None)
        tool_changes[tname] = {"before": before_cnt, "after": after_cnt}
    return path_changes, tool_changes


def _compute_liaison_boost_after(
    before: float, total_mass: float, outcome: str
) -> float:
    if outcome == "completed":
        if before >= LIAISON_MAX_BOOST:
            return before
        damp = _hub_entropy_damp(before, total_mass)
        return round(min(LIAISON_MAX_BOOST, before + LIAISON_STEP_COMPLETED * damp), 4)
    if before <= 0.0:
        return before
    return round(max(0.0, before + LIAISON_STEP_REJECTED), 4)


def _apply_liaison_boost_deltas(
    repo: Path,
    state: dict[str, Any],
    evidence_paths: list[str],
    outcome: str,
) -> dict[str, dict[str, float]]:
    total_mass = sum(max(0.0, float(v)) for v in state["path_boosts"].values())
    path_changes: dict[str, dict[str, float]] = {}
    for raw in (evidence_paths or [])[:8]:
        rel = _normalize_rel_path(repo, raw)
        if not rel or rel in path_changes:
            continue
        before = float(state["path_boosts"].get(rel, 0.0))
        after = _compute_liaison_boost_after(before, total_mass, outcome)
        if after == before:
            continue
        if after > 0.0:
            state["path_boosts"][rel] = after
        else:
            state["path_boosts"].pop(rel, None)
        path_changes[rel] = {"before": before, "after": after}
    return path_changes


def record_liaison_receipt_outcome(
    repo_root: str | Path,
    *,
    evidence_paths: list[str],
    outcome: str,
    receipt_id: str,
    from_client: str = "",
    to_client: str = "",
    handoff_id: str = "",
) -> dict[str, Any]:
    """Record a bounded, hub-entropy-damped, reversible Liaison receipt prior update."""
    if _is_observer_or_read_only():
        return {"status": "skipped", "reason": "read_only_or_disabled"}
    if outcome not in {"completed", "rejected"}:
        raise ValueError("outcome must be 'completed' or 'rejected'")
    repo = Path(repo_root).resolve()
    state_file = _state_path(repo)
    source = f"liaison_receipt:{outcome}"
    clean_rid = str(receipt_id or "").strip()[:80]
    with _learning_file_lock(state_file):
        state = load_state(repo)
        if clean_rid and any(
            isinstance(ev, dict) and ev.get("receipt_id") == clean_rid
            for ev in state.get("events", [])
        ):
            return {
                "status": "duplicate_receipt_skipped",
                "receipt_id": clean_rid,
            }
        path_changes = _apply_liaison_boost_deltas(repo, state, evidence_paths, outcome)
        if not path_changes:
            return {"status": "unchanged", "receipt_id": clean_rid, "path_changes": {}}
        event_id = (
            "ul-liaison-"
            + hashlib.sha256(
                f"{_utc_now()}:{clean_rid}:{outcome}:{sorted(path_changes)}".encode()
            ).hexdigest()[:12]
        )
        event = {
            "event_id": event_id,
            "timestamp_utc": _utc_now(),
            "source": source,
            "origin": "operational",
            "outcome": "helpful" if outcome == "completed" else "noise",
            "receipt_id": clean_rid,
            "handoff_id": str(handoff_id or "")[:96],
            "from_client": str(from_client or "")[:40],
            "to_client": str(to_client or "")[:40],
            "reason": f"Verified Liaison receipt ({outcome}) from {from_client or 'peer'} to {to_client or 'peer'}",
            "path_changes": path_changes,
            "tool_changes": {},
        }
        state["events"].append(event)
        if len(state["events"]) > MAX_EVENTS:
            state["events"] = state["events"][-MAX_EVENTS:]
        state["updated_at"] = _utc_now()
        _atomic_write_json(state_file, state)
        return _attach_corruption_metadata(
            {
                "status": "recorded",
                "event_id": event_id,
                "source": source,
                "receipt_id": clean_rid,
                "active_path_boosts": len(state["path_boosts"]),
                "path_changes": path_changes,
            },
            state,
        )


def record_feedback(
    repo_root: str | Path,
    *,
    paths: list[str] | None = None,
    tools: list[str] | None = None,
    outcome: str = "helpful",
    reason: str = "",
    source: str = "owner_feedback",
    origin: str | None = None,
    query_sha256: str | None = None,
    is_edit: bool = False,
) -> dict[str, Any]:
    """Record one reversible learning update into unified-learning-v1.json."""
    if _is_observer_or_read_only():
        return {"status": "skipped", "reason": "read_only_or_disabled"}
    if outcome not in {"helpful", "noise"}:
        raise ValueError("outcome must be 'helpful' or 'noise'")
    repo = Path(repo_root).resolve()
    state_file = _state_path(repo)
    clean_qsha = str(query_sha256 or "").strip()[:64]
    with _learning_file_lock(state_file):
        state = load_state(repo)
        if clean_qsha and _has_duplicate_implicit_pdgd(
            state, clean_qsha, is_edit=is_edit
        ):
            return {
                "status": "duplicate_query_skipped",
                "reason": "already_updated_for_query",
                "query_sha256": clean_qsha,
            }
        path_changes, tool_changes = _apply_feedback_path_and_tool_deltas(
            repo, state, paths, tools, outcome
        )

        event_id = (
            "ul-"
            + hashlib.sha256(
                f"{_utc_now()}:{source}:{outcome}:{sorted(path_changes)}:{sorted(tool_changes)}".encode()
            ).hexdigest()[:14]
        )
        event = {
            "event_id": event_id,
            "timestamp_utc": _utc_now(),
            "source": source,
            "origin": _resolve_learning_origin(origin, source),
            "outcome": outcome,
            "reason": reason[:200],
            "path_changes": path_changes,
            "tool_changes": tool_changes,
            **(
                {"query_sha256": clean_qsha, "is_edit": bool(is_edit)}
                if clean_qsha
                else {}
            ),
        }
        state["events"].append(event)
        if len(state["events"]) > MAX_EVENTS:
            state["events"] = state["events"][-MAX_EVENTS:]
        state["updated_at"] = _utc_now()
        _atomic_write_json(state_file, state)
        return _attach_corruption_metadata(
            {
                "status": "recorded",
                "event_id": event_id,
                "active_path_boosts": len(state["path_boosts"]),
                "active_tool_priors": len(state["tool_priors"]),
                "path_changes": path_changes,
                "tool_changes": tool_changes,
            },
            state,
        )


def _replay_path_changes_after_removal(
    state: dict[str, Any], ev: dict[str, Any], suffix: list[dict[str, Any]]
) -> None:
    for rel, diff in ev.get("path_changes", {}).items():
        cur = float(diff.get("before", 0.0))
        for later in suffix:
            l_changes = later.get("path_changes")
            if isinstance(l_changes, dict) and rel in l_changes:
                l_diff = l_changes[rel]
                step = float(l_diff.get("after", 0.0)) - float(
                    l_diff.get("before", 0.0)
                )
                l_diff["before"] = cur
                cur = round(max(0.0, min(MAX_BOOST, cur + step)), 4)
                l_diff["after"] = cur
        if cur > 0.0:
            state["path_boosts"][rel] = cur
        else:
            state["path_boosts"].pop(rel, None)


def _replay_tool_changes_after_removal(
    state: dict[str, Any], ev: dict[str, Any], suffix: list[dict[str, Any]]
) -> None:
    for tname, diff in ev.get("tool_changes", {}).items():
        cur = int(diff.get("before", 0))
        for later in suffix:
            l_changes = later.get("tool_changes")
            if isinstance(l_changes, dict) and tname in l_changes:
                l_diff = l_changes[tname]
                step = int(l_diff.get("after", 0)) - int(l_diff.get("before", 0))
                l_diff["before"] = cur
                cur = max(0, cur + step)
                l_diff["after"] = cur
        if cur > 0:
            state["tool_priors"][tname] = cur
        else:
            state["tool_priors"].pop(tname, None)


def _apply_fallback_path_reversal(
    state: dict[str, Any], fallback_path_changes: dict[str, Any]
) -> int:
    reverted = 0
    boosts = state.setdefault("path_boosts", {})
    for rel, diff in fallback_path_changes.items():
        if not isinstance(rel, str) or not isinstance(diff, dict):
            continue
        try:
            delta = float(diff.get("after", 0.0)) - float(diff.get("before", 0.0))
        except (TypeError, ValueError):
            continue
        if delta == 0.0 or not math.isfinite(delta):
            continue
        cur = float(boosts.get(rel, 0.0))
        nxt = round(max(0.0, min(MAX_BOOST, cur - delta)), 4)
        if nxt > 0.0:
            boosts[rel] = nxt
        else:
            boosts.pop(rel, None)
        reverted += 1
    return reverted


def _reverse_via_snapshot_response(
    state: dict[str, Any],
    state_file: Path,
    event_id: str | None,
    fallback_path_changes: dict[str, Any] | None,
) -> dict[str, Any]:
    if not fallback_path_changes:
        if event_id is not None:
            return {"status": "event_not_found", "event_id": event_id}
        return _attach_corruption_metadata({"status": "nothing_to_reverse"}, state)
    reverted = _apply_fallback_path_reversal(state, fallback_path_changes)
    if reverted <= 0:
        out: dict[str, Any] = {"status": "nothing_to_reverse"}
        if event_id is not None:
            out["event_id"] = event_id
        return _attach_corruption_metadata(out, state)
    state["updated_at"] = _utc_now()
    _atomic_write_json(state_file, state)
    payload: dict[str, Any] = {
        "status": "reversed_via_snapshot",
        "reverted_paths": reverted,
    }
    if event_id is not None:
        payload["event_id"] = event_id
    return _attach_corruption_metadata(payload, state)


def _find_reversal_event_index(
    events: list[dict[str, Any]], event_id: str | None
) -> int | None:
    if event_id is not None:
        matches = [i for i, e in enumerate(events) if e.get("event_id") == event_id]
        return matches[-1] if matches else None
    return (len(events) - 1) if events else None


def reverse_feedback(
    repo_root: str | Path,
    event_id: str | None = None,
    *,
    fallback_path_changes: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Deterministically undo the latest (or named) unified learning event with suffix replay."""
    if _is_observer_or_read_only():
        return {"status": "skipped", "reason": "read_only_or_disabled"}
    repo = Path(repo_root).resolve()
    state_file = _state_path(repo)
    with _learning_file_lock(state_file):
        state = load_state(repo)
        events = state.get("events", [])
        target_idx = _find_reversal_event_index(events, event_id)
        if target_idx is None:
            return _reverse_via_snapshot_response(
                state, state_file, event_id, fallback_path_changes
            )
        ev = events.pop(target_idx)
        suffix = events[target_idx:]
        _replay_path_changes_after_removal(state, ev, suffix)
        _replay_tool_changes_after_removal(state, ev, suffix)
        if (
            "pdgd_before" in ev
            and isinstance(ev["pdgd_before"], list)
            and len(ev["pdgd_before"]) == len(DEFAULT_PDGD_WEIGHTS)
        ):
            state["pdgd_weights"] = _replay_weight_suffix(
                ev["pdgd_before"], suffix, "pdgd_before", "pdgd_after"
            )
            state["pdgd_updates"] = max(0, int(state.get("pdgd_updates", 1)) - 1)
        state["updated_at"] = _utc_now()
        _atomic_write_json(state_file, state)
        global_reversal = (
            reverse_global_pdgd_prior(str(ev["global_prior_event_id"]))
            if ev.get("global_prior_event_id")
            else None
        )
        return _attach_corruption_metadata(
            {
                "status": "reversed",
                "reversed_event_id": ev.get("event_id"),
                "replayed_suffix_events": len(suffix),
                "active_path_boosts": len(state["path_boosts"]),
                "active_tool_priors": len(state["tool_priors"]),
                "pdgd_weights": state["pdgd_weights"],
                "pdgd_updates": state["pdgd_updates"],
                "global_prior_reversal": global_reversal,
            },
            state,
        )


def _ips_propensity_weight(rank: int) -> float:
    """Inverse Propensity Scoring (IPS) weight for rank-position debiasing.

    Deep tail clicks/edits (rank > 0) had lower examination probability than
    rank-0 hub hits, so upweighting them by log2(rank + 2) prevents dominant
    repo hubs from biasing PDGD gradients.
    """
    return min(2.8, math.log2(max(0, int(rank)) + 2.0))


def _hard_negative_margin_weight(score_pos: float, score_neg: float) -> float:
    """Hard-negative mining factor emphasizing distractors scoring near/above winners."""
    delta = max(-12.0, min(12.0, score_neg - score_pos))
    sig = 1.0 / (1.0 + math.exp(-delta))
    return 1.0 + 0.65 * sig


def _hub_entropy_damp(before_boost: float, total_boost_mass: float) -> float:
    """Hub-entropy regularization preventing high-frequency hubs from saturating boosts."""
    sat = max(0.0, before_boost / max(1e-6, MAX_BOOST))
    share = (
        (before_boost / max(MAX_BOOST, total_boost_mass))
        if total_boost_mass > 0
        else 0.0
    )
    return 1.0 / (1.0 + 0.75 * sat + 0.85 * share)


def load_memory_factors(repo_root: str | Path) -> dict[str, float]:
    """Return validated per-tier retrieval & decay rate controls (memory_factors_v1)."""
    state = _load_state_readonly(repo_root)
    raw = (
        state.get("memory_factors")
        if isinstance(state.get("memory_factors"), dict)
        else {}
    )
    out = dict(DEFAULT_MEMORY_FACTORS)
    for k, (lo, hi) in MEMORY_FACTOR_BOUNDS.items():
        if k in raw and _is_finite_number(raw[k]):
            out[k] = round(max(lo, min(hi, float(raw[k]))), 4)
    return out


def save_memory_factors(
    repo_root: str | Path,
    updates: dict[str, float],
    *,
    reason: str = "Owner/runtime memory factor adjustment",
) -> dict[str, Any]:
    """Persist validated multi-memory-factor rates atomically with reversal history."""
    if _is_observer_or_read_only():
        return {
            "status": "skipped_read_only",
            "memory_factors": load_memory_factors(repo_root),
        }
    repo = Path(repo_root).resolve()
    state_file = _state_path(repo)
    with _learning_file_lock(state_file):
        state = load_state(repo)
        raw_mf = (
            state.get("memory_factors")
            if isinstance(state.get("memory_factors"), dict)
            else {}
        )
        before = dict(DEFAULT_MEMORY_FACTORS)
        for k, (lo, hi) in MEMORY_FACTOR_BOUNDS.items():
            if k in raw_mf and _is_finite_number(raw_mf[k]):
                before[k] = round(max(lo, min(hi, float(raw_mf[k]))), 4)
        after = dict(before)
        changed: dict[str, dict[str, float]] = {}
        for k, v in (updates or {}).items():
            if k not in MEMORY_FACTOR_BOUNDS or not _is_finite_number(v):
                continue
            lo, hi = MEMORY_FACTOR_BOUNDS[k]
            clamped = round(max(lo, min(hi, float(v))), 4)
            if clamped != before[k]:
                after[k] = clamped
                changed[k] = {"before": before[k], "after": clamped}
        state["memory_factors"] = after
        state["updated_at"] = _utc_now()
        _atomic_write_json(state_file, state)
        return {
            "status": "updated" if changed else "unchanged",
            "changed": changed,
            "memory_factors": after,
        }


def _filter_finite_pdgd_vectors(
    vectors: list[list[float]], dim: int
) -> list[list[float]]:
    out: list[list[float]] = []
    for vec in vectors:
        if (
            isinstance(vec, (list, tuple))
            and len(vec) == dim
            and all(_is_finite_number(v) for v in vec)
        ):
            # Clamp normalized ranking features strictly to [0, 1] so crafted
            # last-rank-features-v1.json payloads cannot slam PDGD weights in one step.
            out.append([max(0.0, min(1.0, float(v))) for v in vec])
    return out


def _resolve_pdgd_learning_rate(learning_rate: float | None, updates: int) -> float:
    if learning_rate is None:
        return PDGD_BASE_LR / math.sqrt(1.0 + updates / 50.0)
    if not _is_finite_number(learning_rate) or float(learning_rate) <= 0.0:
        raise ValueError("learning_rate must be a positive finite number")
    return float(learning_rate)


def _attach_pdgd_query_meta(
    event: dict[str, Any], query_sha256: str | None, is_edit: bool
) -> None:
    clean = str(query_sha256 or "").strip()[:64]
    if clean:
        event["query_sha256"] = clean
        event["is_edit"] = bool(is_edit)


def _has_duplicate_implicit_pdgd(
    state: dict[str, Any], query_sha256: str, *, is_edit: bool
) -> bool:
    """Prevent repeated tool/PostInvocation callbacks from re-applying PDGD on one query."""
    clean_sha = str(query_sha256 or "").strip()[:64]
    if not clean_sha:
        return False
    for ev in reversed(state.get("events") or []):
        if not isinstance(ev, dict):
            continue
        if ev.get("outcome") != "pdgd_step":
            continue
        if str(ev.get("query_sha256") or "").strip()[:64] != clean_sha:
            continue
        if not is_edit:
            return True
        if bool(ev.get("is_edit")):
            return True
    return False


def _accumulate_pdgd_gradient(
    pos_vecs: list[list[float]],
    neg_vecs: list[list[float]],
    w_score: list[float],
    winner_ranks: list[int] | None,
) -> tuple[list[float], int]:
    dim = len(DEFAULT_PDGD_WEIGHTS)
    grad = [0.0] * dim
    pair_count = 0
    total_pair_w = 0.0
    for r_pos, xp in enumerate(pos_vecs):
        sp = sum(w_score[k] * xp[k] for k in range(dim))
        rank_pos = (
            winner_ranks[r_pos]
            if (winner_ranks is not None and r_pos < len(winner_ranks))
            else r_pos
        )
        ips_w = _ips_propensity_weight(rank_pos)
        for r_neg, xn in enumerate(neg_vecs):
            sn = sum(w_score[k] * xn[k] for k in range(dim))
            m = max(sp, sn)
            ep = math.exp(max(-20.0, min(0.0, sp - m)))
            en = math.exp(max(-20.0, min(0.0, sn - m)))
            denom = ep + en
            pair_w = (ep * en) / (denom * denom)
            unbias = 1.0 / math.log2(2.0 + abs(r_pos - r_neg))
            hard_neg_w = _hard_negative_margin_weight(sp, sn)
            step_w = pair_w * unbias * ips_w * hard_neg_w
            for k in range(dim):
                grad[k] += step_w * (xp[k] - xn[k])
            total_pair_w += ips_w
            pair_count += 1
    if pair_count > 0:
        inv_norm = 1.0 / max(float(pair_count), total_pair_w * 0.5)
        grad = [g * inv_norm for g in grad]
    return grad, pair_count


def _apply_pdgd_path_updates(
    repo: Path,
    state: dict[str, Any],
    winner_paths: list[str] | None,
    loser_paths: list[str] | None,
) -> dict[str, dict[str, float]]:
    path_changes: dict[str, dict[str, float]] = {}
    total_mass = sum(max(0.0, float(v)) for v in state["path_boosts"].values())
    for raw in winner_paths or []:
        rel = _normalize_rel_path(repo, raw)
        if not rel:
            continue
        before = float(state["path_boosts"].get(rel, 0.0))
        damp = _hub_entropy_damp(before, total_mass)
        after = round(min(MAX_BOOST, before + STEP_HELPFUL * 0.5 * damp), 4)
        state["path_boosts"][rel] = after
        path_changes[rel] = {"before": before, "after": after}
    for raw in loser_paths or []:
        rel = _normalize_rel_path(repo, raw)
        if not rel or rel in path_changes:
            continue
        before = float(state["path_boosts"].get(rel, 0.0))
        if before <= 0.0:
            continue
        after = round(max(0.0, before + STEP_NOISE * 0.5), 4)
        if after > 0.0:
            state["path_boosts"][rel] = after
        else:
            state["path_boosts"].pop(rel, None)
        path_changes[rel] = {"before": before, "after": after}
    return path_changes


def record_pdgd_outcome(
    repo_root: str | Path,
    *,
    winner_features: list[list[float]],
    loser_features: list[list[float]],
    winner_paths: list[str] | None = None,
    loser_paths: list[str] | None = None,
    winner_ranks: list[int] | None = None,
    learning_rate: float | None = None,
    reason: str = "",
    source: str = "pdgd_outcome",
    origin: str | None = None,
    query_sha256: str | None = None,
    is_edit: bool = False,
) -> dict[str, Any]:
    """Apply one reversible Debiased PDGD step (IPS + hard-negative mining + hub-entropy reg)."""
    if _is_observer_or_read_only():
        return {"status": "skipped", "reason": "read_only_or_disabled"}
    dim = len(DEFAULT_PDGD_WEIGHTS)
    pos_vecs = _filter_finite_pdgd_vectors(winner_features, dim)
    neg_vecs = _filter_finite_pdgd_vectors(loser_features, dim)
    if not pos_vecs or not neg_vecs:
        raise ValueError(
            f"winner_features and loser_features require >=1 finite vectors of length {dim}"
        )

    repo = Path(repo_root).resolve()
    state_file = _state_path(repo)
    resolved_origin = _resolve_learning_origin(origin, source)
    clean_qsha = str(query_sha256 or "").strip()[:64]
    with _learning_file_lock(state_file):
        state = load_state(repo)
        if clean_qsha and _has_duplicate_implicit_pdgd(
            state, clean_qsha, is_edit=is_edit
        ):
            return {
                "status": "duplicate_query_skipped",
                "reason": "already_updated_for_query",
                "query_sha256": clean_qsha,
            }
        w_before = [float(x) for x in state["pdgd_weights"]]
        w_score = _effective_pdgd_weights_from(state, load_global_pdgd_prior())
        updates = int(state.get("pdgd_updates", 0))
        lr = _resolve_pdgd_learning_rate(learning_rate, updates)
        grad, pair_count = _accumulate_pdgd_gradient(
            pos_vecs, neg_vecs, w_score, winner_ranks
        )
        w_after = [
            round(
                max(
                    PDGD_MIN_WEIGHT,
                    min(
                        PDGD_MAX_WEIGHT,
                        w_before[k]
                        + lr * grad[k]
                        - lr * PDGD_L2_ANCHOR * (w_before[k] - DEFAULT_PDGD_WEIGHTS[k]),
                    ),
                ),
                5,
            )
            for k in range(dim)
        ]
        path_changes = _apply_pdgd_path_updates(repo, state, winner_paths, loser_paths)
        state["pdgd_weights"] = w_after
        state["pdgd_updates"] = updates + 1
        event_id = (
            "ul-pdgd-"
            + hashlib.sha256(
                f"{_utc_now()}:{source}:{pair_count}:{w_after}".encode()
            ).hexdigest()[:12]
        )
        event = {
            "event_id": event_id,
            "tx_id": event_id,
            "timestamp_utc": _utc_now(),
            "source": source,
            "origin": resolved_origin,
            "outcome": "pdgd_step",
            "reason": reason[:200],
            "pairs": pair_count,
            "learning_rate": round(lr, 5),
            "pdgd_before": w_before,
            "pdgd_after": w_after,
            "global_prior_event_id": None,
            "path_changes": path_changes,
            "tool_changes": {},
        }
        _attach_pdgd_query_meta(event, query_sha256, is_edit)
        state["events"].append(event)
        if len(state["events"]) > MAX_EVENTS:
            state["events"] = state["events"][-MAX_EVENTS:]
        state["updated_at"] = _utc_now()
        # Commit local state BEFORE folding into global prior so a local write failure
        # can never orphan a global update.
        _atomic_write_json(state_file, state)
        global_update = update_global_pdgd_prior(
            w_after,
            repo_root=repo,
            source=source,
            origin=resolved_origin,
            tx_id=event_id,
        )
        if global_update.get("event_id"):
            event["global_prior_event_id"] = global_update["event_id"]
            # Primary state_file commit above is already fsync'd with tx_id == event_id;
            # linking global_prior_event_id does not require a second fsync barrier.
            _atomic_write_json(state_file, state, fsync=False)
        return _attach_corruption_metadata(
            {
                "status": "recorded",
                "event_id": event_id,
                "origin": resolved_origin,
                "pairs": pair_count,
                "learning_rate": round(lr, 5),
                "pdgd_before": w_before,
                "pdgd_after": w_after,
                "pdgd_updates": state["pdgd_updates"],
                "global_prior": global_update,
                "path_changes": path_changes,
            },
            state,
        )


def _implicit_feature_proxy(rel_path: str, rank: int, total: int) -> list[float]:
    """Deterministic 8-dim proxy feature vector for implicit turn-level PDGD updates."""
    low = rel_path.lower()
    norm_rank = max(0.05, 1.0 - (rank / max(1.0, float(total))))
    is_mem = 1.0 if low.startswith(".agents/memory/") else 0.0
    is_code = (
        1.0
        if any(
            low.endswith(ext)
            for ext in (
                ".py",
                ".ts",
                ".tsx",
                ".js",
                ".cpp",
                ".hpp",
                ".h",
                ".rs",
                ".go",
                ".css",
                ".sh",
            )
        )
        else 0.0
    )
    is_doc = 1.0 if low.endswith(".md") and not is_mem else 0.0
    is_test = (
        1.0
        if (
            "/tests/" in low
            or low.startswith("tests/")
            or ".test." in low
            or "test_" in low
        )
        else 0.0
    )
    role_suit = (
        0.95
        if (is_code and not is_test)
        else (0.90 if is_mem else (0.55 if is_test else (0.70 if is_doc else 0.40)))
    )
    # Slots: bm25, path_sym, q_cov, ast_ppr, hela_assoc, role_suit, flyhash, outcome_prior
    return [
        round(norm_rank, 4),
        round(0.75 if is_code else 0.45, 4),
        round(norm_rank * 0.85, 4),
        round(0.65 if is_code and rank > 0 else 0.20, 4),
        round(0.75 if is_mem else 0.15, 4),
        round(role_suit, 4),
        round(0.55 if (is_code or is_mem) else 0.25, 4),
        round(0.50 if rank < 3 else 0.20, 4),
    ]


def _normalize_feature_map(
    feature_map: dict[str, list[float]] | None,
    resolve_fn: Callable[[str], str | None],
    dim: int,
) -> dict[str, list[float]]:
    normalized: dict[str, list[float]] = {}
    if not isinstance(feature_map, dict):
        return normalized
    for raw_k, vec in feature_map.items():
        if not isinstance(vec, (list, tuple)) or len(vec) != dim:
            continue
        if not all(_is_finite_number(v) for v in vec):
            continue
        rel_k = resolve_fn(raw_k) or str(raw_k).strip().replace("\\", "/").lstrip("./")
        normalized[rel_k] = [float(v) for v in vec]
    return normalized


def _resolve_repo_relative_file(repo: Path, raw: str) -> str | None:
    cleaned = str(raw).strip().replace("\\", "/")
    if not cleaned or "\x00" in cleaned:
        return None
    p = Path(cleaned)
    candidate = (
        p.resolve() if p.is_absolute() else (repo / cleaned.lstrip("./")).resolve()
    )
    try:
        rel = candidate.relative_to(repo)
    except ValueError:
        return None
    return rel.as_posix() if candidate.is_file() else None


def _collect_implicit_used_set(repo: Path, used_paths: list[str]) -> set[str]:
    used_set: set[str] = set()
    for raw in used_paths[:20]:
        rel = _resolve_repo_relative_file(repo, raw)
        if rel:
            used_set.add(rel)
            used_set.add(Path(rel).name.lower())
        else:
            token = str(raw).strip().replace("\\", "/").split("/")[-1].lower()
            if re.fullmatch(r"[a-z0-9_.-]+\.[a-z0-9]{1,8}", token):
                used_set.add(token)
    return used_set


def record_implicit_retrieval_feedback(
    repo_root: str | Path,
    *,
    retrieved_paths: list[str],
    used_paths: list[str],
    feature_map: dict[str, list[float]] | None = None,
    source: str = "turn_router_implicit",
    origin: str | None = None,
    query_sha256: str | None = None,
    is_edit: bool = False,
) -> dict[str, Any]:
    """Apply one gentle, decaying, L2-anchored Joachims skip-above PDGD update."""
    if _is_observer_or_read_only():
        return {"status": "skipped", "reason": "read_only_or_disabled"}
    repo = Path(repo_root).resolve()
    clean_qsha = str(query_sha256 or "").strip()[:64]
    prior_state = load_state(repo)
    if clean_qsha and _has_duplicate_implicit_pdgd(
        prior_state, clean_qsha, is_edit=is_edit
    ):
        return {
            "status": "duplicate_query_skipped",
            "reason": "already_updated_for_query",
            "query_sha256": clean_qsha,
        }
    ordered = list(
        dict.fromkeys(
            rel
            for raw in retrieved_paths[:16]
            if (rel := _resolve_repo_relative_file(repo, raw))
        )
    )
    if len(ordered) < 2:
        return {"status": "skipped", "reason": "insufficient_retrieved"}

    used_set = _collect_implicit_used_set(repo, used_paths)
    winner_indices = [
        idx
        for idx, rel in enumerate(ordered)
        if rel in used_set or Path(rel).name.lower() in used_set
    ]
    if not winner_indices:
        return {"status": "skipped", "reason": "no_used_overlap"}

    max_win = max(winner_indices)
    loser_indices = [i for i in range(max_win) if i not in winner_indices]
    is_confirmatory = False
    if not loser_indices:
        loser_indices = [
            i
            for i in range(max_win + 1, min(len(ordered), max_win + 4))
            if i not in winner_indices
        ]
        is_confirmatory = True
        if not loser_indices:
            return record_feedback(
                repo,
                paths=[ordered[i] for i in winner_indices[:4]],
                outcome="helpful",
                reason="Implicit turn confirmation: top retrieved files were used.",
                source=source,
                origin=origin,
                query_sha256=clean_qsha or None,
                is_edit=is_edit,
            )

    dim = len(DEFAULT_PDGD_WEIGHTS)
    normalized_fmap = _normalize_feature_map(
        feature_map, lambda raw: _resolve_repo_relative_file(repo, raw), dim
    )
    total = len(ordered)
    exact_hits = 0

    def _features_for(idx: int) -> list[float]:
        nonlocal exact_hits
        rel = ordered[idx]
        if rel in normalized_fmap:
            exact_hits += 1
            return normalized_fmap[rel]
        return _implicit_feature_proxy(rel, idx, total)

    win_vecs = [_features_for(i) for i in winner_indices[:4]]
    lose_vecs = [_features_for(i) for i in loser_indices[:4]]
    feature_source = (
        "exact_cpp"
        if exact_hits == len(win_vecs) + len(lose_vecs)
        else ("mixed" if exact_hits > 0 else "proxy")
    )
    prior_updates = int(prior_state.get("pdgd_updates", 0))
    base_lr = 0.008 if is_confirmatory else 0.025
    decayed_lr = base_lr / math.sqrt(1.0 + prior_updates / 50.0)
    res = record_pdgd_outcome(
        repo,
        winner_features=win_vecs,
        loser_features=lose_vecs,
        winner_paths=[ordered[i] for i in winner_indices[:4]],
        loser_paths=[] if is_confirmatory else [ordered[i] for i in loser_indices[:4]],
        winner_ranks=winner_indices[:4],
        learning_rate=decayed_lr,
        reason=(
            f"Implicit rank-confirmation PDGD update ({feature_source}) from observed file usage."
            if is_confirmatory
            else f"Implicit skip-above PDGD update ({feature_source}) from follow-up turn file usage."
        ),
        source=source,
        origin=origin,
        query_sha256=clean_qsha or None,
        is_edit=is_edit,
    )
    res["feature_source"] = feature_source
    return res


def bootstrap_from_verified_memory(repo_root: str | Path) -> dict[str, Any]:
    """Seed initial transparent path & tool priors from verified core/episodic memory."""
    repo = Path(repo_root).resolve()
    mem_dir = repo / ".agents" / "memory"
    counts: dict[str, int] = {}
    for fname in ("core_memory.md", "episodic_memory.md"):
        p = mem_dir / fname
        if not p.is_file():
            continue
        text = p.read_text(encoding="utf-8", errors="replace")
        for m in ANCHOR_PATH_RE.findall(text):
            rel = _normalize_rel_path(repo, m)
            if rel and not rel.startswith(".agents/memory/"):
                counts[rel] = counts.get(rel, 0) + 1
    top_paths = [
        p for p, _ in sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))[:18]
    ]
    default_tools = [
        "begin_session",
        "query_memory",
        "query_repository_library",
        "record_memory_checkpoint",
        "product_record_checkpoint",
    ]
    return record_feedback(
        repo,
        paths=top_paths,
        tools=default_tools,
        outcome="helpful",
        reason="Seeded transparent baseline priors from verified core & episodic memory anchors.",
        source="verified_memory_bootstrap",
    )


def status(repo_root: str | Path) -> dict[str, Any]:
    state = load_state(repo_root)
    top_paths = sorted(state["path_boosts"].items(), key=lambda kv: (-kv[1], kv[0]))[
        :10
    ]
    top_tools = sorted(state["tool_priors"].items(), key=lambda kv: (-kv[1], kv[0]))[
        :10
    ]
    prior = load_global_pdgd_prior()
    eff_w = _effective_pdgd_weights_from(state, prior)
    global_summary = _attach_corruption_metadata(
        {
            "present": global_prior_path().is_file(),
            "global_updates": int(prior.get("global_updates", 0)),
            "pdgd_weights": dict(zip(PDGD_FEATURE_NAMES, prior["pdgd_weights"])),
        },
        prior,
    )
    return _attach_corruption_metadata(
        {
            "present": _state_path(repo_root).is_file(),
            "repo_scope": state["repo_scope"],
            "updated_at": state["updated_at"],
            "active_path_boosts": len(state["path_boosts"]),
            "active_tool_priors": len(state["tool_priors"]),
            "pdgd_updates": int(state.get("pdgd_updates", 0)),
            "pdgd_weights": dict(
                zip(
                    PDGD_FEATURE_NAMES,
                    state.get("pdgd_weights", list(DEFAULT_PDGD_WEIGHTS)),
                )
            ),
            "effective_pdgd_weights": dict(zip(PDGD_FEATURE_NAMES, eff_w)),
            "memory_factors": _validate_memory_factors(state),
            "global_pdgd_prior": global_summary,
            "event_count": len(state["events"]),
            "top_paths": [{"path": k, "boost": v} for k, v in top_paths],
            "top_tools": [{"tool": k, "weight": v} for k, v in top_tools],
        },
        state,
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="cmd", required=True)
    p_stat = sub.add_parser("status")
    p_stat.add_argument("--repo", default=str(Path.cwd()))
    p_boot = sub.add_parser("bootstrap")
    p_boot.add_argument("--repo", default=str(Path.cwd()))
    p_fb = sub.add_parser("feedback")
    p_fb.add_argument("--repo", default=str(Path.cwd()))
    p_fb.add_argument("--path", action="append", default=[])
    p_fb.add_argument("--tool", action="append", default=[])
    p_fb.add_argument("--outcome", choices=("helpful", "noise"), default="helpful")
    p_fb.add_argument("--reason", default="")
    p_rev = sub.add_parser("reverse")
    p_rev.add_argument("--repo", default=str(Path.cwd()))
    p_rev.add_argument("--event-id", default=None)
    args = parser.parse_args(argv)
    if args.cmd == "status":
        print(json.dumps(status(args.repo), indent=2))
    elif args.cmd == "bootstrap":
        print(json.dumps(bootstrap_from_verified_memory(args.repo), indent=2))
    elif args.cmd == "feedback":
        print(
            json.dumps(
                record_feedback(
                    args.repo,
                    paths=args.path,
                    tools=args.tool,
                    outcome=args.outcome,
                    reason=args.reason,
                ),
                indent=2,
            )
        )
    else:
        print(json.dumps(reverse_feedback(args.repo, args.event_id), indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
