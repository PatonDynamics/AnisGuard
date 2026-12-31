"""Native current-source evidence port for the ordinary controller and Lab.

The opt-in JSONL process builds its index from current source and retains it in
memory. It does not replace the installed MCP memory server, persist a prepared
source index, or update HeLa during retrieval. Scope and source hashes are
verified before candidate acquisition and rendering.
"""

from __future__ import annotations

import json
import math
import os
import re
import selectors
import subprocess
import threading
import time
from collections.abc import Mapping
from pathlib import Path, PurePosixPath, PureWindowsPath
from typing import Any, Literal


class NativeEvidenceError(RuntimeError):
    """The bounded native operation was refused or its transport failed."""


class NativeSourceDriftError(NativeEvidenceError):
    """A source changed after the in-memory index was built."""

    def __init__(self, message: str, paths=()):
        super().__init__(message)
        self.paths = _bounded_source_paths(paths)


_SOURCE_SHA256 = re.compile(r"[0-9a-f]{64}\Z")


def _validated_allowed_paths(value: Mapping[str, str]) -> dict[str, str]:
    if not isinstance(value, Mapping):
        raise ValueError("allowed_paths must be a path-to-SHA256 mapping")
    if len(value) > 100:
        raise ValueError("allowed_paths exceeds 100 source files")
    normalized: dict[str, str] = {}
    for path, digest in value.items():
        if not isinstance(path, str):
            raise ValueError("allowed_paths keys must be repository-relative strings")
        try:
            path_bytes = path.encode("utf-8")
        except UnicodeEncodeError as exc:
            raise ValueError("allowed_paths contains an invalid UTF-8 path") from exc
        parts = path.split("/")
        if (
            not path
            or len(path_bytes) > 512
            or "\\" in path
            or "\x00" in path
            or ":" in PureWindowsPath(path).drive
            or PurePosixPath(path).is_absolute()
            or PurePosixPath(path).as_posix() != path
            or any(part in {"", ".", ".."} for part in parts)
        ):
            raise ValueError("allowed_paths contains a non-canonical relative path")
        if not isinstance(digest, str) or not _SOURCE_SHA256.fullmatch(digest):
            raise ValueError("allowed_paths values must be lowercase SHA256 hex")
        if path in normalized:
            raise ValueError("allowed_paths contains a duplicate source path")
        normalized[path] = digest
    return dict(sorted(normalized.items()))


def _bounded_source_paths(value) -> tuple[str, ...]:
    if not isinstance(value, (list, tuple)):
        return ()
    paths = []
    for item in value:
        if not isinstance(item, str) or not item or len(item) > 512:
            continue
        if item.startswith("/") or "\\" in item or "\x00" in item:
            continue
        parts = item.split("/")
        if any(part in {"", ".", ".."} for part in parts):
            continue
        if item not in paths:
            paths.append(item)
        if len(paths) == 8:
            break
    return tuple(paths)


def _source_plan_path(
    path: Any, digest: Any, scope: Mapping[str, str] | None
) -> tuple[str, str]:
    if not isinstance(path, str) or not isinstance(digest, str):
        raise ValueError("source_plan paths and hashes must be strings")
    validated = _validated_allowed_paths({path: digest})
    if scope is not None and scope.get(path) != digest:
        raise ValueError("source_plan path is outside supplied allowed_paths")
    return next(iter(validated.items()))


def _source_plan_anchor(anchor: Any, scope: Mapping[str, str] | None) -> dict[str, Any]:
    if not isinstance(anchor, Mapping) or set(anchor) - {
        "path",
        "source_sha256",
        "line_start",
        "line_end",
        "role",
        "required",
    }:
        raise ValueError("source_plan anchor fields are invalid")
    if not {"path", "source_sha256", "line_start", "line_end", "role"} <= set(anchor):
        raise ValueError("source_plan anchor is incomplete")
    path, digest = _source_plan_path(anchor["path"], anchor["source_sha256"], scope)
    start, end = anchor["line_start"], anchor["line_end"]
    if (
        type(start) is not int
        or type(end) is not int
        or start < 1
        or end < start
        or end > 10_000_000
    ):
        raise ValueError("source_plan anchor line range is invalid")
    if not isinstance(anchor["role"], str) or anchor["role"] not in {
        "active",
        "caller",
        "callee",
        "consumer",
    }:
        raise ValueError("source_plan anchor role is invalid")
    required = anchor.get("required", False)
    if type(required) is not bool:
        raise ValueError("source_plan anchor required must be a boolean")
    return {
        "path": path,
        "source_sha256": digest,
        "line_start": start,
        "line_end": end,
        "role": anchor["role"],
        "required": required,
    }


def _source_plan_relation(
    relation: Any, scope: Mapping[str, str] | None
) -> dict[str, Any]:
    fields = {
        "source_path",
        "source_sha256",
        "target_path",
        "target_sha256",
        "kind",
    }
    if not isinstance(relation, Mapping) or set(relation) != fields:
        raise ValueError("source_plan relation fields are invalid")
    source_path, source_hash = _source_plan_path(
        relation["source_path"], relation["source_sha256"], scope
    )
    target_path, target_hash = _source_plan_path(
        relation["target_path"], relation["target_sha256"], scope
    )
    kind = relation["kind"]
    if not isinstance(kind, str) or not kind or len(kind) > 64:
        raise ValueError("source_plan relation kind is invalid")
    return {
        "source_path": source_path,
        "source_sha256": source_hash,
        "target_path": target_path,
        "target_sha256": target_hash,
        "kind": kind,
    }


def _validated_source_plan(
    value: Mapping[str, Any], allowed_paths: Mapping[str, str] | None
) -> dict[str, Any]:
    if not isinstance(value, Mapping):
        raise ValueError("source_plan must be an object")
    required_keys = {"schema_version", "strategy", "max_pool", "anchors", "relations"}
    allowed_keys = required_keys | {"shadow_strategy"}
    if required_keys - set(value) or set(value) - allowed_keys:
        raise ValueError("source_plan has missing or unknown fields")
    if type(value["schema_version"]) is not int or value["schema_version"] != 1:
        raise ValueError("source_plan schema_version must be 1")
    strategy = value["strategy"]
    if not isinstance(strategy, str) or strategy not in {"bm25", "dense_spatial"}:
        raise ValueError("source_plan strategy must be bm25 or dense_spatial")
    if "shadow_strategy" in value and (
        value["shadow_strategy"] != "dense_spatial" or strategy != "bm25"
    ):
        raise ValueError("source_plan shadow_strategy requires a BM25 baseline")
    max_pool = value["max_pool"]
    if type(max_pool) is not int or not 1 <= max_pool <= 100:
        raise ValueError("source_plan max_pool must be an integer from 1 to 100")
    anchors = value["anchors"]
    relations = value["relations"]
    if not isinstance(anchors, list) or len(anchors) > 100:
        raise ValueError("source_plan anchors must be a list with at most 100 entries")
    if not isinstance(relations, list) or len(relations) > 100:
        raise ValueError(
            "source_plan relations must be a list with at most 100 entries"
        )
    scope = (
        _validated_allowed_paths(allowed_paths) if allowed_paths is not None else None
    )

    return {
        "schema_version": 1,
        "strategy": strategy,
        **({"shadow_strategy": "dense_spatial"} if "shadow_strategy" in value else {}),
        "max_pool": max_pool,
        "anchors": [_source_plan_anchor(anchor, scope) for anchor in anchors],
        "relations": [_source_plan_relation(relation, scope) for relation in relations],
    }


def _validate_candidate_protection(value: dict, candidates: list[dict]) -> None:
    ids = [candidate.get("id") for candidate in candidates]
    if any(
        not isinstance(i, str) or re.fullmatch(r"candidate-[a-f0-9]{64}", i) is None
        for i in ids
    ) or len(set(ids)) != len(ids):
        raise NativeEvidenceError("native source candidate identities are invalid")
    if any(type(c.get("protected")) is not bool for c in candidates):
        raise NativeEvidenceError("native source candidate protection is missing")
    protected = value["protected_ids"]
    if (
        not isinstance(protected, list)
        or any(not isinstance(i, str) for i in protected)
        or len(set(protected)) != len(protected)
        or set(protected) != {c["id"] for c in candidates if c["protected"]}
        or type(value["protected_count"]) is not int
        or value["protected_count"] != len(protected)
    ):
        raise NativeEvidenceError(
            "native protected candidate accounting is inconsistent"
        )


def _validate_source_selection_work(
    value: dict, plan: Mapping[str, Any], pool: int
) -> None:
    dense = plan["strategy"] == "dense_spatial"
    shadow = plan.get("shadow_strategy") == "dense_spatial"
    for prefix, enabled in (("dense", dense), ("shadow_dense", shadow)):
        vectors = value[prefix + "_vectors_computed"]
        clusters = value[prefix + "_clusters_formed"]
        if type(vectors) is not int or vectors != (pool if enabled else 0):
            raise NativeEvidenceError(
                "native vector work differs from the bounded source pool"
            )
        if type(clusters) is not int or not (
            1 <= clusters <= min(16, pool) if enabled and pool else clusters == 0
        ):
            raise NativeEvidenceError("native source cluster work is invalid")
    if value["dense_execution"] != (dense and pool > 0) or value[
        "shadow_execution"
    ] != (shadow and pool > 0):
        raise NativeEvidenceError(
            "native source execution flags disagree with actual work"
        )
    shadow_ids = value["shadow_candidate_ids"]
    if (
        not isinstance(shadow_ids, list)
        or any(
            not isinstance(i, str) or re.fullmatch(r"candidate-[a-f0-9]{64}", i) is None
            for i in shadow_ids
        )
        or len(set(shadow_ids)) != len(shadow_ids)
        or len(shadow_ids) != (pool if shadow else 0)
    ):
        raise NativeEvidenceError("native shadow proposal accounting is invalid")


def _validate_source_selection_omissions(value: dict) -> None:
    omissions = value["omissions"]
    reasons = {
        "oversize_optional_window",
        "optional_endpoint_covered_by_required_window",
        "oversize_optional_endpoint",
        "max_pool",
        "required_pool_limit",
        "result_limit",
        "anchor_range_unindexed",
        "anchor_range_partially_unindexed",
    }
    if not isinstance(omissions, list) or len(omissions) > 500:
        raise NativeEvidenceError("native source omissions are invalid")
    for omission in omissions:
        if not isinstance(omission, dict) or set(omission) != {
            "path",
            "line_start",
            "line_end",
            "reason",
        }:
            raise NativeEvidenceError("native source omission fields are invalid")
        try:
            _validated_allowed_paths({omission["path"]: "0" * 64})
        except (TypeError, ValueError) as error:
            raise NativeEvidenceError(
                "native source omission path is invalid"
            ) from error
        start, end = omission["line_start"], omission["line_end"]
        if (
            type(start) is not int
            or type(end) is not int
            or not 1 <= start <= end <= 10_000_000
            or omission["reason"] not in reasons
        ):
            raise NativeEvidenceError("native source omission range/reason is invalid")
    if value["plan_union_complete"] != (len(omissions) == 0):
        raise NativeEvidenceError(
            "native source completeness contradicts its omissions"
        )


def _validated_source_selection(
    value: Any, plan: Mapping[str, Any], candidates: list[dict]
) -> dict:
    """Reject incomplete execution evidence before it can enter reviewed learning."""
    fields = {
        "strategy",
        "pool_count",
        "protected_count",
        "dense_execution",
        "dense_vectors_computed",
        "dense_clusters_formed",
        "shadow_execution",
        "shadow_dense_vectors_computed",
        "shadow_dense_clusters_formed",
        "shadow_candidate_ids",
        "protected_ids",
        "omissions",
        "plan_union_complete",
        "cache_hit",
        "computed_now",
    }
    if not isinstance(value, dict) or set(value) != fields:
        raise NativeEvidenceError(
            "native source-selection receipt fields are incomplete or unknown"
        )
    if value["strategy"] != plan["strategy"]:
        raise NativeEvidenceError("native source strategy differs from the frozen plan")
    for name in (
        "dense_execution",
        "shadow_execution",
        "plan_union_complete",
        "cache_hit",
        "computed_now",
    ):
        if type(value[name]) is not bool:
            raise NativeEvidenceError(
                f"native source-selection {name} must be explicit boolean"
            )
    if value["cache_hit"] == value["computed_now"]:
        raise NativeEvidenceError(
            "native source cache/computation flags are inconsistent"
        )
    pool = value["pool_count"]
    if type(pool) is not int or not len(candidates) <= pool <= plan["max_pool"]:
        raise NativeEvidenceError("native source pool exceeds its frozen allowance")
    _validate_candidate_protection(value, candidates)
    _validate_source_selection_work(value, plan, pool)
    _validate_source_selection_omissions(value)
    return dict(value)


def _is_generated_controller_source(value: Any) -> bool:
    if not isinstance(value, str):
        return False
    parts = value.split("/")
    return any(
        parts[index : index + 2] == [".agents", "experimental-controller"]
        for index in range(len(parts) - 1)
    )


def _validate_memory_only_scope(
    provider: Any, tier: str, allowed_paths: Mapping[str, str] | None
) -> None:
    if tier != "all":
        raise NativeEvidenceError("memory_only is supported only with the all tier")
    if allowed_paths is not None:
        raise NativeEvidenceError("memory_only cannot be combined with allowed_paths")
    if "source_scope_filter_v1" not in getattr(provider, "capabilities", frozenset()):
        raise NativeEvidenceError(
            "native binary lacks source_scope_filter_v1; memory-only retrieval refused"
        )


def _retrieved_candidates(result: dict) -> list[dict[str, Any]]:
    if result.get("source_drift") is True:
        raise NativeSourceDriftError(
            "native source index drifted; refresh before serving evidence",
            result.get("source_drift_paths"),
        )
    candidates = result.get("candidates")
    if not isinstance(candidates, list) or not all(
        isinstance(item, dict) for item in candidates
    ):
        raise NativeEvidenceError("native retrieval did not return candidate objects")
    if any(_is_generated_controller_source(item.get("path")) for item in candidates):
        raise NativeEvidenceError(
            "native retrieval returned generated experimental-controller state"
        )
    return candidates


class NativeEvidence:
    """Keep one identity-bound native index for an evidence run."""

    def __init__(
        self,
        binary: str | Path,
        repo: str | Path,
        timeout: float = 10,
        *,
        cleanup_deadline: float | None = None,
        defer_readiness: bool = False,
        use_source_snapshot: bool | Literal["compact"] = False,
    ):
        if timeout <= 0:
            raise ValueError("timeout must be positive")
        if cleanup_deadline is not None and (
            isinstance(cleanup_deadline, bool) or not math.isfinite(cleanup_deadline)
        ):
            raise ValueError("cleanup_deadline must be a finite monotonic time")
        self.binary = Path(binary).expanduser().resolve(strict=True)
        self.repo = Path(repo).expanduser().resolve(strict=True)
        if not self.binary.is_file() or not self.repo.is_dir():
            raise ValueError("binary must be a file and repo must be a directory")
        self.timeout = float(timeout)
        self.startup_ms = 0.0
        self.last_timings_ms: dict[str, float] = {}
        self.last_response: dict[str, Any] = {}
        self.last_source_selection: dict[str, Any] | None = None
        self.index_revision = ""
        self.experimental_protocol = 1
        self.capabilities: frozenset[str] = frozenset()
        self.prepared_index: dict[str, Any] = {}
        if type(use_source_snapshot) is not bool and use_source_snapshot != "compact":
            raise ValueError("Invalid native source snapshot mode")
        self._use_source_snapshot = use_source_snapshot
        self.storage_layout: dict[str, Any] = {}
        self.startup_timings_ms: dict[str, float] = {}
        self._buffer = bytearray()
        self._lock = threading.Lock()
        self._closed = False
        self._close_reason: str | None = None
        self._cleanup_thread: threading.Thread | None = None
        self._startup_started = time.perf_counter()
        startup_deadline = time.monotonic() + self.timeout
        if cleanup_deadline is not None:
            startup_deadline = min(startup_deadline, cleanup_deadline)
        self._startup_deadline: float | None = startup_deadline
        command = [str(self.binary), "experimental-controller", str(self.repo)]
        if use_source_snapshot == "compact":
            command.append("--compact-source-snapshot")
        elif use_source_snapshot:
            command.append("--source-snapshot")
        self._process = subprocess.Popen(
            command,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            cwd=self.repo,
            bufsize=0,
        )
        if not defer_readiness:
            self.wait_ready()

    @property
    def startup_pending(self) -> bool:
        return self._startup_deadline is not None and not self._closed

    def wait_ready(self) -> None:
        """Finish startup using the monotonic deadline set before the child launch."""
        startup_deadline = getattr(self, "_startup_deadline", None)
        if startup_deadline is None:
            return
        remaining = max(0.0, startup_deadline - time.monotonic())
        if not self._lock.acquire(timeout=remaining):
            raise TimeoutError(
                "native evidence startup timed out waiting for transport"
            )
        try:
            if self._closed:
                raise NativeEvidenceError("native evidence process is closed")
            if self._startup_deadline is not None:
                self._accept_readiness(startup_deadline)
        finally:
            self._lock.release()

    def _accept_readiness(self, startup_deadline: float) -> None:
        try:
            ready = self._read_response(startup_deadline)
            if ready.get("ready") is not True or not isinstance(
                ready.get("index_revision"), str
            ):
                raise NativeEvidenceError(
                    str(
                        ready.get(
                            "error", "native startup did not acknowledge readiness"
                        )
                    )
                )
            protocol = ready.get("experimental_protocol")
            if type(protocol) is not int or protocol != 2:
                raise NativeEvidenceError(
                    "native startup protocol does not match the source-authoritative contract"
                )
            raw_capabilities = ready.get("capabilities")
            if not isinstance(raw_capabilities, list) or not all(
                isinstance(value, str) for value in raw_capabilities
            ):
                raise NativeEvidenceError("native startup capabilities are invalid")
            self.index_revision = ready["index_revision"]
            self.storage_layout = dict(ready.get("storage_layout", {}))
            self.experimental_protocol = protocol
            self.capabilities = frozenset(raw_capabilities)
            removed_cache_capabilities = {
                "prepared_index_v2",
                "prepared_save_overlap_v1",
            }
            if removed_cache_capabilities.intersection(self.capabilities):
                raise NativeEvidenceError(
                    "native binary still uses the removed persistent prepared-index lifecycle; rebuild it"
                )
            if "source_built_index_v1" not in self.capabilities:
                raise NativeEvidenceError(
                    "native binary omitted the source-built index capability"
                )
            self.prepared_index = self._source_index_readiness(
                ready.get("prepared_index")
            )
            self.startup_timings_ms = dict(ready.get("startup_timings_ms", {}))
            self.startup_ms = (time.perf_counter() - self._startup_started) * 1000
            self.last_timings_ms = {
                "startup": self.startup_ms,
                "native_startup": float(ready.get("startup_ms", 0)),
            }
        except BaseException as error:
            self._close_reason = f"{type(error).__name__}: {str(error)[:160]}"
            self.close(cleanup_deadline=startup_deadline)
            raise
        self._startup_deadline = None

    def _source_index_readiness(self, prepared_index: Any) -> dict[str, Any]:
        if not isinstance(prepared_index, dict):
            raise NativeEvidenceError("native source-index readiness is invalid")
        if (
            prepared_index.get("status") != "source_authoritative"
            or prepared_index.get("complete") is not True
            or prepared_index.get("overlap_requested") is not False
        ):
            raise NativeEvidenceError(
                "native source-index readiness does not match the source-authoritative contract"
            )
        if self._use_source_snapshot:
            self._validate_snapshot_readiness(prepared_index)
        elif (
            prepared_index.get("reused") is not False
            or prepared_index.get("saved") is not False
        ):
            raise NativeEvidenceError("native reported an unrequested source snapshot")
        if prepared_index.get("ranking_prepared") is not True:
            raise NativeEvidenceError("native source ranking preparation is incomplete")
        return dict(prepared_index)

    def _validate_snapshot_readiness(self, prepared_index: dict[str, Any]) -> None:
        reused = prepared_index.get("snapshot_reused_sources")
        source_count = prepared_index.get("source_count")
        compact = self._use_source_snapshot == "compact"
        expected = (
            "source_posting_snapshot_v4" if compact else "source_chunk_snapshot_v3"
        )
        if (
            expected not in self.capabilities
            or (compact and prepared_index.get("snapshot_format") != 4)
            or type(reused) is not int
            or type(source_count) is not int
            or not 0 <= reused <= source_count
            or prepared_index.get("reused") is not (reused > 0)
            or type(prepared_index.get("saved")) is not bool
        ):
            raise NativeEvidenceError("native source snapshot readiness is invalid")

    @property
    def process_alive(self) -> bool:
        """Report both explicit closure and an unexpected child exit."""
        return not self._closed and self._process.poll() is None

    @property
    def process_health(self) -> dict[str, Any]:
        return {
            "state": "running" if self.process_alive else "closed",
            "pid": self._process.pid,
            "returncode": self._process.poll(),
            "failure": self._close_reason,
        }

    def _read_response(self, deadline: float | None = None) -> dict[str, Any]:
        assert self._process.stdout is not None
        if deadline is None:
            deadline = time.monotonic() + self.timeout
        with selectors.DefaultSelector() as selector:
            selector.register(self._process.stdout, selectors.EVENT_READ)
            while True:
                newline = self._buffer.find(b"\n")
                if newline >= 0:
                    raw = bytes(self._buffer[:newline])
                    del self._buffer[: newline + 1]
                    try:
                        value = json.loads(raw)
                    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
                        raise NativeEvidenceError(
                            "native response is not valid UTF-8 JSON"
                        ) from exc
                    if not isinstance(value, dict):
                        raise NativeEvidenceError("native response must be an object")
                    return value
                remaining = deadline - time.monotonic()
                if remaining <= 0 or not selector.select(remaining):
                    raise TimeoutError("native evidence operation timed out")
                chunk = os.read(self._process.stdout.fileno(), 65536)
                if not chunk:
                    raise NativeEvidenceError(
                        "native evidence process closed its response stream"
                    )
                self._buffer.extend(chunk)
                if len(self._buffer) > 8 * 1024 * 1024:
                    raise NativeEvidenceError(
                        "native response exceeds bounded transport allowance"
                    )

    def _request(
        self, payload: dict[str, Any], deadline_s: float | None = None
    ) -> dict[str, Any]:
        allowance = (
            self.timeout if deadline_s is None else min(self.timeout, deadline_s)
        )
        if (
            isinstance(allowance, bool)
            or not math.isfinite(allowance)
            or allowance <= 0
        ):
            raise TimeoutError("native operation has no remaining deadline")
        self.wait_ready()
        deadline = time.monotonic() + allowance
        if not self._lock.acquire(timeout=allowance):
            raise TimeoutError("native operation timed out waiting for transport")
        try:
            if self._closed:
                raise NativeEvidenceError("native evidence process is closed")
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise TimeoutError("native operation has no remaining deadline")
            payload = {
                **payload,
                "repo_scope": str(self.repo),
                **(
                    {
                        "deadline_ms": min(
                            float(payload.get("deadline_ms", 30000)), remaining * 1000
                        )
                    }
                    if self.experimental_protocol >= 2
                    else {}
                ),
            }
            encoded = json.dumps(
                payload, ensure_ascii=False, separators=(",", ":"), allow_nan=False
            ).encode("utf-8")
            if len(encoded) > 512 * 1024:
                raise ValueError("native request exceeds 524288 UTF-8 bytes")
            started = time.perf_counter()
            try:
                assert self._process.stdin is not None
                self._process.stdin.write(encoded + b"\n")
                self._process.stdin.flush()
                result = self._read_response(deadline)
            except (TimeoutError, OSError, NativeEvidenceError) as error:
                self._close_reason = f"{type(error).__name__}: {str(error)[:160]}"
                self.close(cleanup_deadline=deadline)
                raise
            self.last_response = result
            self.last_timings_ms = {
                "round_trip": (time.perf_counter() - started) * 1000
            }
            timings = result.get("timings_ms", {})
            if isinstance(timings, dict):
                self.last_timings_ms.update(
                    {str(key): float(value) for key, value in timings.items()}
                )
            if result.get("index_revision") != self.index_revision:
                self._close_reason = (
                    "NativeEvidenceError: native index identity changed "
                    "within the process"
                )
                self.close(cleanup_deadline=deadline)
                raise NativeEvidenceError(
                    "native index identity changed within the process"
                )
            if "error" in result:
                raise NativeEvidenceError(str(result["error"]))
            return result
        finally:
            self._lock.release()

    def _apply_adaptive_v3_flag(
        self,
        payload: dict[str, Any],
        adaptive_v3: bool,
        source_plan: Mapping[str, Any] | None,
    ) -> None:
        if type(adaptive_v3) is not bool:
            raise ValueError("adaptive_v3 must be a boolean")
        if (
            adaptive_v3
            and source_plan is None
            and "adaptive_v3_retrieve_v1" in getattr(self, "capabilities", frozenset())
        ):
            payload["adaptive_v3"] = True

    def retrieve(
        self,
        query: str,
        tier: str = "source",
        limit: int = 12,
        deadline_s: float | None = None,
        allowed_paths: Mapping[str, str] | None = None,
        memory_only: bool = False,
        source_plan: Mapping[str, Any] | None = None,
        adaptive_v3: bool = False,
    ) -> list[dict[str, Any]]:
        if type(memory_only) is not bool:
            raise ValueError("memory_only must be a boolean")
        self.wait_ready()
        payload: dict[str, Any] = {
            "op": "retrieve",
            "query": query,
            "tier": tier,
            "limit": limit,
        }
        self._apply_adaptive_v3_flag(payload, adaptive_v3, source_plan)
        if memory_only:
            _validate_memory_only_scope(self, tier, allowed_paths)
        if allowed_paths is not None:
            if tier != "source":
                raise NativeEvidenceError(
                    "allowed_paths is supported only for the source tier"
                )
            if "source_scope_filter_v1" not in getattr(
                self, "capabilities", frozenset()
            ):
                raise NativeEvidenceError(
                    "native binary lacks source_scope_filter_v1; "
                    "scoped retrieval refused"
                )
            validated_paths = _validated_allowed_paths(allowed_paths)
            payload["allowed_paths"] = validated_paths
            payload["limit"] = max(limit, len(validated_paths))
        if memory_only:
            payload["memory_only"] = True
        if source_plan is not None:
            self._set_source_plan(
                payload, tier, memory_only, source_plan, allowed_paths
            )
        result = self._request(payload, deadline_s=deadline_s)
        candidates = _retrieved_candidates(result)
        if source_plan is None:
            self.last_source_selection = None
        else:
            self.last_source_selection = _validated_source_selection(
                result.get("source_selection"), payload["source_plan"], candidates
            )
        return candidates

    def _set_source_plan(self, payload, tier, memory_only, source_plan, allowed_paths):
        if tier != "source" or memory_only:
            raise NativeEvidenceError(
                "source_plan is supported only for source tier retrieval"
            )
        if "source_plan_v1" not in getattr(self, "capabilities", frozenset()):
            raise NativeEvidenceError(
                "native binary lacks source_plan_v1; source-plan retrieval refused"
            )
        payload["source_plan"] = _validated_source_plan(source_plan, allowed_paths)

    def finish_preparation(self, deadline_s: float | None = None) -> dict[str, Any]:
        """Report the completed native startup and any synchronous snapshot save."""
        del deadline_s  # Kept in the method signature for caller compatibility.
        self.wait_ready()
        return {
            "complete": self.prepared_index.get("complete", True),
            "saved": self.prepared_index.get("saved", False),
            "status": self.prepared_index.get("status", "source_authoritative"),
            "timings_ms": dict(self.startup_timings_ms),
            "overlap_supported": False,
        }

    def render(
        self,
        query: str,
        selected_ids: list[str],
        max_bytes: int = 8192,
        max_lines: int = 40,
        deadline_s: float | None = None,
        focus_lines: dict[str, int] | None = None,
    ) -> dict[str, Any]:
        result = self._request(
            {
                "op": "render",
                "query": query,
                "selected_ids": list(selected_ids),
                "max_bytes": max_bytes,
                "max_lines": max_lines,
                **({"focus_lines": focus_lines} if focus_lines is not None else {}),
            },
            deadline_s=deadline_s,
        )
        if result.get("source_drift") is True:
            raise NativeSourceDriftError(
                "native source index drifted during rendering; refresh before delivery",
                result.get("source_drift_paths"),
            )
        packet = result.get("packet")
        if not isinstance(packet, str) or result.get("packet_bytes") != len(
            packet.encode("utf-8")
        ):
            raise NativeEvidenceError(
                "native renderer packet byte accounting is inconsistent"
            )
        if result["packet_bytes"] > max_bytes:
            raise NativeEvidenceError("native renderer exceeded its byte allowance")
        if not isinstance(result.get("emitted"), list) or not isinstance(
            result.get("omitted_ids"), list
        ):
            raise NativeEvidenceError("native renderer emission accounting is missing")
        return result

    def prepare_graph(
        self, graph: dict[str, Any], deadline_s: float | None = None
    ) -> dict[str, Any]:
        return self._request({"op": "prepare_graph", "graph": graph}, deadline_s)

    def activate_graph(
        self,
        seed_ids: list[str],
        max_hops: int = 2,
        max_nodes: int = 128,
        max_edges: int = 512,
        deadline_s: float | None = None,
    ) -> dict[str, Any]:
        return self._request(
            {
                "op": "activate_graph",
                "seed_ids": seed_ids,
                "max_hops": max_hops,
                "max_nodes": max_nodes,
                "max_edges": max_edges,
            },
            deadline_s,
        )

    def solve_bundle(
        self,
        problem: dict[str, Any],
        solver: str = "discrete",
        steps: int = 128,
        step_size: float = 0.08,
        damping: float = 0.15,
        deadline_s: float = 0.1,
        outer_deadline_s: float | None = None,
    ) -> dict[str, Any]:
        if (
            isinstance(deadline_s, bool)
            or not math.isfinite(deadline_s)
            or not 0 <= deadline_s <= 2
        ):
            raise ValueError(
                "numeric solver deadline must be between zero and two seconds"
            )
        # Keep transport allowance separate from the numeric work budget so an
        # exhausted solver can return its honest partial/baseline diagnostics.
        transport_allowance = min(self.timeout, deadline_s + 0.25)
        if outer_deadline_s is not None:
            transport_allowance = min(transport_allowance, outer_deadline_s)
        return self._request(
            {
                "op": "solve_bundle",
                "problem": problem,
                "solver": solver,
                "steps": steps,
                "step_size": step_size,
                "damping": damping,
                "deadline_ms": deadline_s * 1000,
            },
            transport_allowance,
        )

    def solve_joint(
        self,
        problem: dict[str, Any],
        solver: str = "discrete",
        steps: int = 128,
        step_size: float = 0.08,
        damping: float = 0.15,
        deadline_s: float = 0.1,
        outer_deadline_s: float | None = None,
    ) -> dict[str, Any]:
        """Integrate all supplied joint variables with hard checked projection."""
        if (
            isinstance(deadline_s, bool)
            or not math.isfinite(deadline_s)
            or not 0 <= deadline_s <= 2
        ):
            raise ValueError(
                "numeric solver deadline must be between zero and two seconds"
            )
        allowance = min(self.timeout, deadline_s + 0.25)
        if outer_deadline_s is not None:
            allowance = min(allowance, outer_deadline_s)
        return self._request(
            {
                "op": "solve_joint",
                "problem": problem,
                "solver": solver,
                "steps": steps,
                "step_size": step_size,
                "damping": damping,
                "deadline_ms": deadline_s * 1000,
            },
            allowance,
        )

    def close(self, *, cleanup_deadline: float | None = None) -> None:
        """Release ownership, bounding failure cleanup by monotonic absolute time.

        Once that time is exhausted, kill without waiting synchronously; one
        short-lived reaper owns the child and output stream until exit. Normal
        lifecycle close retains the preparation and termination waits.
        """
        if cleanup_deadline is not None and (
            isinstance(cleanup_deadline, bool) or not math.isfinite(cleanup_deadline)
        ):
            raise ValueError("cleanup_deadline must be a finite monotonic time")
        if self._closed:
            return
        if self._close_reason is None:
            self._close_reason = "Closed by owner or lifecycle shutdown"
        # The index is in memory only; no asynchronous save remains to join.
        self._closed = True
        process = getattr(self, "_process", None)
        if process is None:
            return
        if process.stdin is not None:
            process.stdin.close()
        if cleanup_deadline is None:
            self._wait_for_native_exit(process)
            return
        self._bounded_native_close(process, cleanup_deadline)

    @staticmethod
    def _wait_for_native_exit(process):
        try:
            process.wait(timeout=0.25)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait(timeout=1)
        if process.stdout is not None:
            process.stdout.close()

    def _bounded_native_close(self, process, cleanup_deadline):
        # Both grace and post-kill waits draw from the same request remainder.
        for allowance in (0.25, 1):
            remaining = cleanup_deadline - time.monotonic()
            if remaining > 0:
                try:
                    process.wait(timeout=min(allowance, remaining))
                except subprocess.TimeoutExpired:
                    pass
                else:
                    if process.stdout is not None:
                        process.stdout.close()
                    return
            if allowance == 0.25:
                process.kill()

        def reap():
            try:
                process.wait()
            finally:
                if process.stdout is not None:
                    process.stdout.close()

        self._cleanup_thread = threading.Thread(
            target=reap, name="anisguard-native-reap", daemon=True
        )
        self._cleanup_thread.start()

    def __enter__(self) -> NativeEvidence:
        return self

    def __exit__(self, *_: object) -> None:
        self.close()
