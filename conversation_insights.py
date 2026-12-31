#!/usr/bin/env python3
"""Reviewed conversation insights and bounded workspace turn context.

The reviewed-candidate transaction keeps its original no-parse behavior. The
T306 read-only sampler is a separate path in this same module: it discovers
Codex and Antigravity sources only when client metadata matches the exact
repository, then returns a bounded provenance-bearing set of user requests and
final assistant outcomes. It never mutates source conversations or writes
durable repository or global memory. Its derived catalogue persists metadata,
hashes and eligible-record offsets. Authenticated reuse stores bounded redacted
passages separately from the offsets. A growing cached transcript is checked
against its complete indexed prefix before passages are reused. Query text
remains transient.
"""

from __future__ import annotations

import argparse
import base64
import hashlib
import hmac
import json
import math
import os
import re
import selectors
import shutil
import sqlite3
import stat
import subprocess
import sys
import tempfile
import time
from array import array
from bisect import bisect_left
from collections import Counter
from collections.abc import Container, Mapping
from contextlib import contextmanager, nullcontext
from datetime import datetime, timezone
from functools import lru_cache
from heapq import nsmallest
from pathlib import Path
from typing import Any, Iterator, NamedTuple
from urllib.parse import unquote, urlparse

from anisguard.core.storage_layout import StorageLayoutError, state_path, storage_layout

ROOT = Path(__file__).resolve().parent
CONTRACT_PATH = ROOT / "working_set_contract.json"
ID_PATTERN = re.compile(r"^[a-z0-9][a-z0-9._-]{0,63}$")
RECEIPT_PATTERN = re.compile(r"^conversation-[0-9TZ]+-[0-9a-f]{12}$")
WORD_PATTERN = re.compile(r"[a-z0-9][a-z0-9_.-]+[a-z0-9_]")
WORD_PART_PATTERN = re.compile(r"[a-z0-9][a-z0-9_]{2,}")
RELATION_IDENTIFIER_PATTERN = re.compile(r"[trnsx]\d{2,4}")
FILE_URI_PATTERN = re.compile(rb"file:///[^\x00-\x20\x7f]+")
INJECTED_CONTEXT_PREFIXES = (
    "<codex_internal_context",
    "<environment_context>",
    "<recommended_plugins>",
    "# AGENTS.md instructions for ",
)
SENSITIVE_VALUE_PATTERN = re.compile(
    r"(?i)\b(api[_-]?key|access[_-]?token|refresh[_-]?token|auth[_-]?token|password|passwd|secret|private[_-]?key)\b"
    r'(\s*[:=]\s*)("[^"\r\n]+"|\'[^\'\r\n]+\'|[^\s,;]+)'
)
PRIVATE_KEY_BEGIN_PATTERN = re.compile(r"-----BEGIN [^-]*PRIVATE KEY-----")
PRIVATE_KEY_END_PATTERN = re.compile(r"-----END [^-]*PRIVATE KEY-----")
STOP_WORDS = {
    "and",
    "about",
    "after",
    "again",
    "all",
    "also",
    "another",
    "any",
    "are",
    "been",
    "before",
    "but",
    "can",
    "check",
    "completion",
    "continue",
    "could",
    "couldn",
    "did",
    "didn",
    "does",
    "doesn",
    "doing",
    "done",
    "english",
    "every",
    "everything",
    "finish",
    "finished",
    "for",
    "from",
    "get",
    "getting",
    "given",
    "going",
    "good",
    "got",
    "great",
    "hadn",
    "has",
    "hasn",
    "have",
    "haven",
    "here",
    "how",
    "into",
    "isn",
    "just",
    "left",
    "let",
    "lets",
    "look",
    "looking",
    "lot",
    "make",
    "making",
    "many",
    "mentioned",
    "more",
    "much",
    "need",
    "needs",
    "next",
    "now",
    "off",
    "ok",
    "okay",
    "one",
    "only",
    "other",
    "our",
    "out",
    "over",
    "plain",
    "please",
    "point",
    "proceed",
    "really",
    "reloaded",
    "restarted",
    "see",
    "should",
    "shouldn",
    "some",
    "sometimes",
    "soon",
    "steps",
    "still",
    "sure",
    "switch",
    "take",
    "the",
    "that",
    "their",
    "then",
    "there",
    "these",
    "they",
    "thing",
    "things",
    "think",
    "this",
    "those",
    "too",
    "very",
    "want",
    "way",
    "well",
    "what",
    "whatever",
    "when",
    "where",
    "which",
    "while",
    "was",
    "wasn",
    "were",
    "weren",
    "window",
    "with",
    "won",
    "would",
    "wouldn",
    "you",
    "your",
    "its",
    # Conversational fillers & contraction stems that drown out real domain terms
    "almost",
    "already",
    "always",
    "anyone",
    "anything",
    "anyway",
    "aren",
    "basically",
    "because",
    "btw",
    "come",
    "coming",
    "definitely",
    "don",
    "enough",
    "everyone",
    "feel",
    "feeling",
    "guess",
    "had",
    "honestly",
    "however",
    "kind",
    "know",
    "knowing",
    "like",
    "literally",
    "lol",
    "mate",
    "maybe",
    "mean",
    "mostly",
    "never",
    "nobody",
    "nothing",
    "obviously",
    "perhaps",
    "pretty",
    "probably",
    "quite",
    "rather",
    "said",
    "same",
    "saying",
    "seems",
    "simply",
    "someone",
    "something",
    "sort",
    "suppose",
    "supposed",
    "talking",
    "than",
    "them",
    "though",
    "trying",
    "usually",
    "wanting",
    "yeah",
    "yep",
    "yet",
}
RELATION_STOP_WORDS = STOP_WORDS | {
    "anisguard",
    "available",
    "capability",
    "client",
    "current",
    "evidence",
    "implemented",
    "implementation",
    "owner",
    "repository",
    "source",
    "state",
    "status",
    "task",
    "user",
}
# These describe the retrieval operation or its workspace, rather than the
# subject of a past decision. Paths alone are never evidence of task relevance.
RELEVANCE_STOP_WORDS = RELATION_STOP_WORDS | {
    "audit",
    "review",
    "check",
    "context",
    "current",
    "past",
    "history",
    "historical",
    "request",
    "requirements",
    "work",
    "working",
    "project",
    "code",
    "files",
    "file",
    "home",
    "desktop",
    "workspace",
    "shield",
    "workspace-shield",
    "goal",
    "decisions",
    "corrections",
    "constraints",
    "outcomes",
    "verified",
    "open",
    "loops",
    "not",
}
SEMANTIC_SOURCE_PATHS = (
    "capability_ledger.json",
    "AGENTS.md",
    ".agents/working/current.json",
    ".agents/memory/core_memory.md",
    ".agents/memory/episodic_memory.md",
)
MAXIMUM_SEMANTIC_SOURCE_BYTES = 2 * 1024 * 1024
MAXIMUM_SEMANTIC_FRAGMENTS = 2048
CATALOGUE_SCHEMA_VERSION = 1
CATALOGUE_PARSER_VERSION = "eligible-jsonl-offset-v2"
ARCHIVE_CHECKPOINT_PARSER_VERSION = "complete-zstd-jsonl-v1"
CATALOGUE_MAXIMUM_BYTES = 32 * 1024 * 1024
CATALOGUE_MAXIMUM_RECORDS = 100000
CATALOGUE_GUARD_BYTES = 4096
PER_TURN_SOURCE_READ_BUDGET_BYTES = 2 * 1024 * 1024
CATALOGUE_OWNERSHIP_HEADER = b'{"generated_by":"anisguard-conversation-catalogue-v1",\n'
DISCOVERY_INDEX_SCHEMA_VERSION = 1
DISCOVERY_INDEX_PARSER_VERSION = "workspace-discovery-v2"
DISCOVERY_INDEX_MAXIMUM_BYTES = 16 * 1024 * 1024
DISCOVERY_INDEX_MAXIMUM_ENTRIES = 16384
DISCOVERY_INDEX_OWNERSHIP_HEADER = (
    b'{"generated_by":"anisguard-conversation-discovery-v1",\n'
)
DISCOVERY_REUSE_SETTLE_NS = 5_000_000_000
DISCOVERY_HEAD_HASH_BYTES = 65536
DISCOVERY_DIRECTORY_MAXIMUM_ROWS = 4096
DISCOVERY_DIRECTORY_MAXIMUM_NAMES = 16384
DISCOVERY_DIRECTORY_MAXIMUM_BYTES = 1024 * 1024
CACHE_LOCK_WAIT_SECONDS = 2.0
GENERATED_LOCK_MARKER = "anisguard-lock-v1"
LEGACY_LOCK_TIMESTAMP_PATTERN = re.compile(
    r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d+)?Z\n?$"
)
BOOTSTRAP_QUERY = (
    "current repository goal decisions corrections constraints "
    "open loops failures verified outcomes"
)
BROAD_SUBJECT_TERMS = {
    "memory",
    "system",
    "software",
    "application",
    "maintenance",
    "backup",
    "settings",
    "configuration",
    "runtime",
}
ZSTD_READ_CHUNK_BYTES = 64 * 1024
ZSTD_REPLAY_PIPE_BYTES = 256 * 1024
ZSTD_METADATA_READ_CHUNK_BYTES = 4 * 1024
ZSTD_METADATA_TIMEOUT_SECONDS = 2.0
ZSTD_SOURCE_TIMEOUT_SECONDS = 5.0
ZSTD_MAXIMUM_LINES = 200_000
ZSTD_MAXIMUM_RETAINED_SECTIONS = 5_000
ZSTD_MAXIMUM_RETAINED_SECTION_BYTES = 8 * 1024 * 1024
ZSTD_METADATA_TOTAL_BYTES = 32 * 1024 * 1024
ZSTD_METADATA_TOTAL_SECONDS = 5.0
ZSTD_SAMPLING_TOTAL_SECONDS = 15.0
SAMPLE_OVERALL_ZSTD_BUDGET_SECONDS = 11.5


class ConversationInsightError(ValueError):
    """Raised when an insight candidate violates scope or recovery policy."""


class _ConversationCacheLockBusy(ConversationInsightError):
    """A verified live process still owns a generated conversation cache lock."""


class _UnstableConversationSource(ConversationInsightError):
    """One source changed or disappeared while a packet was being sampled."""


class _CatalogueRecordDrift(ConversationInsightError):
    """A pointer failed verification; rebuild once under an unchanged snapshot."""


class _ArchiveCheckpointDrift(ConversationInsightError):
    """A generated checkpoint failed archive stream verification."""


def load_conversation_insight_policy(
    contract_path: Path | None = None,
) -> dict[str, Any]:
    path = contract_path or CONTRACT_PATH
    try:
        contract = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ConversationInsightError(
            f"Generated working-set contract is unavailable: {path}"
        ) from exc
    policy = contract.get("conversation_insight_import")
    if not isinstance(policy, dict) or policy.get("is_memory_tier") is not False:
        raise ConversationInsightError(
            "Generated conversation-insight policy is unavailable or invalid"
        )
    return policy


def load_conversation_sampling_policy(
    contract_path: Path | None = None,
) -> dict[str, Any]:
    policy = load_conversation_insight_policy(contract_path)
    sampling = policy.get("sampling")
    if not isinstance(sampling, dict) or sampling.get("read_only") is not True:
        raise ConversationInsightError(
            "Generated conversation-sampling policy is unavailable or invalid"
        )
    return sampling


def _canonical_json(value: Any) -> bytes:
    return json.dumps(
        value, ensure_ascii=False, sort_keys=True, separators=(",", ":")
    ).encode("utf-8")


def _document_bytes(value: Mapping[str, Any]) -> bytes:
    return (
        json.dumps(value, ensure_ascii=False, sort_keys=True, indent=2) + "\n"
    ).encode("utf-8")


def _serialize_packet(packet: Mapping[str, Any], *, compact: bool = False) -> bytes:
    if compact:
        return (
            json.dumps(
                packet, ensure_ascii=False, sort_keys=True, separators=(",", ":")
            )
            + "\n"
        ).encode("utf-8")
    return (
        json.dumps(packet, ensure_ascii=False, sort_keys=True, indent=2) + "\n"
    ).encode("utf-8")


def _sha256(content: bytes) -> str:
    return hashlib.sha256(content).hexdigest()


def _timestamp(value: datetime | None = None) -> str:
    moment = value or datetime.now(timezone.utc)
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    return moment.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


def _parse_timestamp(value: Any, field: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ConversationInsightError(f"{field} must be an RFC3339 timestamp")
    try:
        parsed = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
    except ValueError as exc:
        raise ConversationInsightError(f"{field} must be an RFC3339 timestamp") from exc
    if parsed.tzinfo is None:
        raise ConversationInsightError(f"{field} must include a timezone")
    return _timestamp(parsed)


def _text(value: Any, field: str, maximum: int) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ConversationInsightError(f"{field} must be non-empty text")
    normalized = value.strip()
    if len(normalized) > maximum:
        raise ConversationInsightError(f"{field} exceeds the {maximum}-character limit")
    return normalized


def _canonical_repository(value: Any) -> Path:
    if not isinstance(value, (str, os.PathLike)) or not str(value).strip():
        raise ConversationInsightError("repo_scope must be an existing directory")
    try:
        path = Path(value).expanduser().resolve(strict=True)
    except OSError as exc:
        raise ConversationInsightError(
            "repo_scope must be an existing directory"
        ) from exc
    if not path.is_dir():
        raise ConversationInsightError("repo_scope must be an existing directory")
    return path


def _guard_repository_path(repo: Path, path: Path, label: str) -> Path:
    try:
        legacy = repo / ".agents"
        if path.is_relative_to(legacy):
            path = Path(".agents") / path.relative_to(legacy)
        return state_path(repo, path)
    except StorageLayoutError as exc:
        raise ConversationInsightError(f"{label}: {exc}") from exc


def _paths(repo: Path, policy: Mapping[str, Any]) -> dict[str, Path]:
    paths = {
        "candidates": repo / str(policy["candidate_relative_directory"]),
        "receipts": repo / str(policy["receipt_relative_directory"]),
        "lock": repo / str(policy["lock_relative_path"]),
    }
    return {
        name: _guard_repository_path(repo, path, f"conversation-insight {name}")
        for name, path in paths.items()
    }


def _hash_regular_file(path: Path, label: str) -> str | None:
    if not path.exists():
        return None
    if path.is_symlink() or not path.is_file():
        raise ConversationInsightError(f"{label} is not a regular file: {path}")
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _source_evidence(source_path: Any, policy: Mapping[str, Any]) -> dict[str, Any]:
    if not isinstance(source_path, (str, os.PathLike)) or not str(source_path).strip():
        raise ConversationInsightError("source.path must identify one explicit file")
    requested = Path(source_path).expanduser()
    if requested.is_symlink():
        raise ConversationInsightError("source.path symlinks are refused")
    try:
        path = requested.resolve(strict=True)
    except OSError as exc:
        raise ConversationInsightError(
            "source.path must identify one explicit file"
        ) from exc
    if not path.is_file() or path.is_symlink():
        raise ConversationInsightError("source.path must be a regular non-symlink file")
    size = path.stat().st_size
    maximum = int(policy["source_policy"]["maximum_source_bytes"])
    if size > maximum:
        raise ConversationInsightError(
            f"source.path exceeds the {maximum}-byte hashing limit"
        )
    digest = _hash_regular_file(path, "conversation source")
    if digest is None:  # pragma: no cover - guarded by the regular-file check
        raise ConversationInsightError("source.path disappeared during inspection")
    return {"path": str(path), "sha256": digest, "bytes": size}


def _reject_forbidden_fields(
    value: Any, forbidden: set[str], location: str = "request"
) -> None:
    if isinstance(value, Mapping):
        for key, child in value.items():
            normalized = str(key).strip().lower().replace("-", "_")
            if normalized in forbidden:
                raise ConversationInsightError(
                    f"{location}.{key} is forbidden; raw chat content is not accepted"
                )
            _reject_forbidden_fields(child, forbidden, f"{location}.{key}")
    elif isinstance(value, list):
        for index, child in enumerate(value):
            _reject_forbidden_fields(child, forbidden, f"{location}[{index}]")


def _validate_locators(value: Any, policy: Mapping[str, Any]) -> list[str]:
    limits = policy["limits"]
    if not isinstance(value, list) or not value:
        raise ConversationInsightError("source.locators must be a non-empty list")
    if len(value) > int(limits["maximum_source_locators"]):
        raise ConversationInsightError("source.locators exceeds its item limit")
    locators: list[str] = []
    for index, item in enumerate(value):
        locator = _text(
            item,
            f"source.locators[{index}]",
            int(limits["maximum_source_locator_characters"]),
        )
        if locator in locators:
            raise ConversationInsightError("source.locators contains duplicates")
        locators.append(locator)
    return locators


def _request_parts(
    request: Mapping[str, Any], policy: Mapping[str, Any]
) -> tuple[Mapping[str, Any], Mapping[str, Any], list[Any]]:
    if not isinstance(request, Mapping):
        raise ConversationInsightError("request must be an object")
    _reject_forbidden_fields(
        request,
        {str(value).lower() for value in policy["forbidden_field_names"]},
    )
    unexpected = set(request) - {"source", "review", "insights"}
    if unexpected:
        raise ConversationInsightError(
            f"request has unsupported fields: {sorted(unexpected)}"
        )
    source = request.get("source")
    review = request.get("review")
    insights = request.get("insights")
    if not isinstance(source, Mapping) or not isinstance(review, Mapping):
        raise ConversationInsightError("source and review must be objects")
    if not isinstance(insights, list) or not insights:
        raise ConversationInsightError("insights must be a non-empty list")
    if len(insights) > int(policy["limits"]["maximum_insights"]):
        raise ConversationInsightError("insights exceeds its item limit")
    return source, review, insights


def _normalize_source_record(
    source: Mapping[str, Any], policy: Mapping[str, Any]
) -> dict[str, Any]:
    source_unexpected = set(source) - {"path", "kind", "observed_at", "locators"}
    if source_unexpected:
        raise ConversationInsightError(
            f"source has unsupported fields: {sorted(source_unexpected)}"
        )
    evidence = _source_evidence(source.get("path"), policy)
    source_kind = source.get("kind")
    if source_kind not in policy["source_policy"]["source_kinds"]:
        raise ConversationInsightError("source.kind is unsupported")
    observed_at = _parse_timestamp(source.get("observed_at"), "source.observed_at")
    locators = _validate_locators(source.get("locators"), policy)
    return {
        "source_path": evidence["path"],
        "source_sha256": evidence["sha256"],
        "source_bytes": evidence["bytes"],
        "source_kind": source_kind,
        "source_observed_at": observed_at,
        "source_locators": locators,
    }


def _normalize_review(
    review: Mapping[str, Any], policy: Mapping[str, Any]
) -> dict[str, Any]:
    review_unexpected = set(review) - {
        "owner_reviewed",
        "reviewer",
        "reviewed_at",
        "global_scope_attested",
    }
    if review_unexpected:
        raise ConversationInsightError(
            f"review has unsupported fields: {sorted(review_unexpected)}"
        )
    if review.get("owner_reviewed") is not True:
        raise ConversationInsightError("review.owner_reviewed must be true")
    reviewer = _text(
        review.get("reviewer"),
        "review.reviewer",
        int(policy["limits"]["maximum_reviewer_characters"]),
    )
    reviewed_at = _parse_timestamp(review.get("reviewed_at"), "review.reviewed_at")
    return {
        "owner_reviewed": True,
        "reviewer": reviewer,
        "reviewed_at": reviewed_at,
        "global_scope_attested": review.get("global_scope_attested") is True,
        "semantic_scope_classification": policy["review"][
            "semantic_scope_classification"
        ],
    }


def _normalize_insight(
    item: Any, index: int, policy: Mapping[str, Any]
) -> dict[str, Any]:
    if not isinstance(item, Mapping):
        raise ConversationInsightError(f"insights[{index}] must be an object")
    allowed_types = set(policy["insight_types"])
    allowed_scopes = set(policy["scope_values"])
    global_types = set(policy["global_candidate_policy"]["allowed_context_types"])
    allowed_fields = set(policy["required_insight_fields"]) | set(
        policy["optional_insight_fields"]
    )
    unknown = set(item) - allowed_fields
    if unknown:
        raise ConversationInsightError(
            f"insights[{index}] has unsupported fields: {sorted(unknown)}"
        )
    insight_id = item.get("id")
    if not isinstance(insight_id, str) or not ID_PATTERN.fullmatch(insight_id):
        raise ConversationInsightError(f"insights[{index}].id is invalid")
    insight_type = item.get("type")
    scope = item.get("scope")
    if insight_type not in allowed_types:
        raise ConversationInsightError(f"insights[{index}].type is unsupported")
    if scope not in allowed_scopes:
        raise ConversationInsightError(f"insights[{index}].scope is unsupported")
    normalized: dict[str, Any] = {
        "id": insight_id,
        "type": insight_type,
        "scope": scope,
        "summary": _text(
            item.get("summary"),
            f"insights[{index}].summary",
            int(policy["limits"]["maximum_summary_characters"]),
        ),
        "status": "candidate",
    }
    if "details" in item:
        normalized["details"] = _text(
            item.get("details"),
            f"insights[{index}].details",
            int(policy["limits"]["maximum_details_characters"]),
        )
    context_type = item.get("global_context_type")
    if scope == "system_workflow":
        if context_type not in global_types:
            raise ConversationInsightError(
                f"insights[{index}].global_context_type is required and must "
                "be allowlisted"
            )
        normalized["global_context_type"] = context_type
    elif context_type is not None:
        raise ConversationInsightError(
            f"insights[{index}].global_context_type is only valid for "
            "system_workflow scope"
        )
    return normalized


def _normalize_insights(
    insights: list[Any], review: Mapping[str, Any], policy: Mapping[str, Any]
) -> list[dict[str, Any]]:
    normalized_insights: list[dict[str, Any]] = []
    ids: set[str] = set()
    has_global = False
    for index, item in enumerate(insights):
        normalized = _normalize_insight(item, index, policy)
        insight_id = normalized["id"]
        if insight_id in ids:
            raise ConversationInsightError("insight IDs must be unique")
        ids.add(insight_id)
        has_global = has_global or normalized["scope"] == "system_workflow"
        normalized_insights.append(normalized)
    if has_global and review.get("global_scope_attested") is not True:
        raise ConversationInsightError(
            "review.global_scope_attested must be true for system_workflow candidates"
        )
    return normalized_insights


def _build_candidate(
    repo: Path,
    source: Mapping[str, Any],
    review: Mapping[str, Any],
    normalized_insights: list[dict[str, Any]],
    policy: Mapping[str, Any],
) -> dict[str, Any]:
    identity_material = {
        "repo_scope": str(repo),
        "source": source,
        "review": review,
        "insights": normalized_insights,
    }
    candidate_id = "conversation-" + _sha256(_canonical_json(identity_material))[:16]
    candidate = {
        "schema_version": 1,
        "candidate_kind": "reviewed_conversation_insights",
        "candidate_id": candidate_id,
        "repo_scope": str(repo),
        "status": "candidate",
        "created_at": review["reviewed_at"],
        "source": source,
        "review": review,
        "insights": normalized_insights,
        "memory_boundary": {
            "is_memory_tier": False,
            "repository_memory_written": False,
            "global_memory_written": False,
            "automatic_promotion": False,
        },
    }
    candidate_bytes = _document_bytes(candidate)
    maximum_bytes = int(policy["limits"]["maximum_candidate_bytes"])
    if len(candidate_bytes) > maximum_bytes:
        raise ConversationInsightError(
            f"candidate exceeds the {maximum_bytes}-byte document limit"
        )
    return candidate


def _normalize_request(
    repo: Path, request: Mapping[str, Any], policy: Mapping[str, Any]
) -> dict[str, Any]:
    source, review, insight_items = _request_parts(request, policy)
    source_record = _normalize_source_record(source, policy)
    normalized_review = _normalize_review(review, policy)
    normalized_insights = _normalize_insights(insight_items, normalized_review, policy)
    return _build_candidate(
        repo, source_record, normalized_review, normalized_insights, policy
    )


def _preview_material(preview: Mapping[str, Any]) -> dict[str, Any]:
    return {
        "operation": preview.get("operation"),
        "repo_scope": preview.get("repo_scope"),
        "candidate_id": preview.get("candidate_id"),
        "target_relative_path": preview.get("target_relative_path"),
        "source_sha256": preview.get("source_sha256"),
        "target_before_sha256": preview.get("target_before_sha256"),
        "target_after_sha256": preview.get("target_after_sha256"),
        "candidate": preview.get("candidate"),
    }


def preview_import(
    repo_scope: str | os.PathLike[str],
    request: Mapping[str, Any],
    *,
    contract_path: Path | None = None,
) -> dict[str, Any]:
    repo = _canonical_repository(repo_scope)
    policy = load_conversation_insight_policy(contract_path)
    paths = _paths(repo, policy)
    candidate = _normalize_request(repo, request, policy)
    target = paths["candidates"] / f"{candidate['candidate_id']}.json"
    _guard_repository_path(repo, target, "conversation-insight candidate")
    before_hash = _hash_regular_file(target, "conversation-insight candidate")
    if before_hash is not None:
        raise ConversationInsightError(
            f"candidate already exists and will not be overwritten: {target}"
        )
    candidate_bytes = _document_bytes(candidate)
    preview: dict[str, Any] = {
        "operation": "import_conversation_insights",
        "repo_scope": str(repo),
        "candidate_id": candidate["candidate_id"],
        "target_relative_path": str(
            Path(".agents") / target.relative_to(storage_layout(repo).state_root)
        ),
        "source_sha256": candidate["source"]["source_sha256"],
        "target_before_sha256": None,
        "target_after_sha256": _sha256(candidate_bytes),
        "candidate": candidate,
        "writes_state": False,
        "writes_repository_memory": False,
        "writes_global_memory": False,
        "source_content_parsed": False,
        "source_content_copied": False,
        "requires_exact_ack": True,
    }
    preview["preview_id"] = _sha256(_canonical_json(_preview_material(preview)))
    return preview


def _atomic_write(path: Path, content: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temporary_name = tempfile.mkstemp(prefix=f".{path.name}.", dir=path.parent)
    temporary = Path(temporary_name)
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(content)
            handle.flush()
            os.fsync(handle.fileno())
        if os.name != "nt":
            temporary.chmod(0o600)
        os.replace(temporary, path)
    except Exception:
        temporary.unlink(missing_ok=True)
        raise


def _atomic_create(path: Path, content: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temporary_name = tempfile.mkstemp(prefix=f".{path.name}.", dir=path.parent)
    temporary = Path(temporary_name)
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(content)
            handle.flush()
            os.fsync(handle.fileno())
        if os.name != "nt":
            temporary.chmod(0o600)
        os.link(temporary, path)
        temporary.unlink()
    except FileExistsError as exc:
        temporary.unlink(missing_ok=True)
        raise ConversationInsightError(
            f"candidate target appeared after preview and was refused: {path}"
        ) from exc
    except Exception:
        temporary.unlink(missing_ok=True)
        raise


def _linux_boot_epoch_seconds() -> float | None:
    if os.name != "posix":
        return None
    try:
        stat_text = Path("/proc/stat").read_text(encoding="ascii")
    except OSError:
        return None
    for line in stat_text.splitlines():
        if line.startswith("btime "):
            value = line.split(None, 1)[1].strip()
            if value.isdigit():
                return float(int(value))
    return None


def _lock_owner_identity() -> dict[str, Any]:
    if os.name == "posix" and Path("/proc/sys/kernel/random/boot_id").is_file():
        identity = _promotion_process_identity(os.getpid())
        if identity is not None:
            return identity
    return {"pid": os.getpid()}


def _legacy_lock_is_preboot(raw: bytes) -> bool:
    try:
        text = raw.decode("ascii")
    except UnicodeDecodeError:
        return False
    if not LEGACY_LOCK_TIMESTAMP_PATTERN.fullmatch(text):
        return False
    boot_epoch = _linux_boot_epoch_seconds()
    if boot_epoch is None:
        return False
    try:
        parsed = datetime.fromisoformat(text.strip().replace("Z", "+00:00"))
    except ValueError:
        return False
    return parsed.timestamp() < boot_epoch - 1.0


def _lock_file_state(raw: bytes) -> str:
    if raw.lstrip().startswith(b"{"):
        try:
            payload = json.loads(raw)
        except (UnicodeDecodeError, json.JSONDecodeError):
            return "unowned"
        if not isinstance(payload, dict):
            return "unowned"
        if payload.get("generated_by") != GENERATED_LOCK_MARKER:
            return "unowned"
        pid = payload.get("pid")
        boot_id = payload.get("boot_id")
        start = payload.get("process_start")
        if (
            type(pid) is int
            and pid > 0
            and isinstance(boot_id, str)
            and isinstance(start, str)
            and start.isdigit()
            and os.name == "posix"
            and Path("/proc/sys/kernel/random/boot_id").is_file()
        ):
            current = _promotion_process_identity(pid)
            alive = (
                current is not None
                and current.get("boot_id") == boot_id
                and current.get("process_start") == start
            )
            return "verified_live" if alive else "reclaimable"
        return "live"
    return "reclaimable" if _legacy_lock_is_preboot(raw) else "unowned"


def _inspect_and_reclaim_cache_lock(path: Path) -> str:
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0)
    try:
        descriptor = os.open(path, flags)
    except FileNotFoundError:
        return "reclaimed"
    except OSError:
        return "unowned"
    try:
        observed = os.fstat(descriptor)
        if not stat.S_ISREG(observed.st_mode) or observed.st_size > 1024:
            return "unowned"
        raw = os.read(descriptor, 1025)
    finally:
        os.close(descriptor)
    if len(raw) > 1024:
        return "unowned"
    state = _lock_file_state(raw)
    if state != "reclaimable":
        return state
    try:
        current = os.lstat(path)
    except FileNotFoundError:
        return "reclaimed"
    if stat.S_ISLNK(current.st_mode) or (
        current.st_dev != observed.st_dev or current.st_ino != observed.st_ino
    ):
        return "unowned"
    path.unlink(missing_ok=True)
    return "reclaimed"


def _acquire_lock_descriptor(
    path: Path, wait_seconds: float, reclaim_dead_generated: bool
) -> tuple[int, dict[str, int]]:
    deadline = time.monotonic() + max(0.0, wait_seconds)
    while True:
        try:
            descriptor = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
        except FileExistsError as exc:
            if not reclaim_dead_generated:
                raise ConversationInsightError(
                    f"conversation-insight transaction lock already exists: {path}"
                ) from exc
            state = _inspect_and_reclaim_cache_lock(path)
            if state == "reclaimed":
                continue
            if state in {"live", "verified_live"} and time.monotonic() < deadline:
                time.sleep(0.05)
                continue
            if state == "verified_live":
                raise _ConversationCacheLockBusy(
                    f"conversation-insight transaction lock already exists: {path}"
                ) from exc
            raise ConversationInsightError(
                f"conversation-insight transaction lock already exists: {path}"
            ) from exc
        try:
            identity = _stat_identity(os.fstat(descriptor))
        except Exception:
            os.close(descriptor)
            raise
        return descriptor, identity


@contextmanager
def _transaction_lock(
    path: Path,
    *,
    wait_seconds: float = 0.0,
    reclaim_dead_generated: bool = False,
) -> Iterator[None]:
    path.parent.mkdir(parents=True, exist_ok=True)
    content = (
        _canonical_json(
            {
                "schema_version": 1,
                "generated_by": GENERATED_LOCK_MARKER,
                "created_at": _timestamp(),
                **_lock_owner_identity(),
            }
        )
        + b"\n"
    )
    descriptor, locked_identity = _acquire_lock_descriptor(
        path, wait_seconds, reclaim_dead_generated
    )
    try:
        with os.fdopen(descriptor, "wb") as handle:
            handle.write(content)
            handle.flush()
            os.fsync(handle.fileno())
        yield
    finally:
        try:
            current = os.lstat(path)
        except FileNotFoundError:
            current = None
        if current is not None and (
            current.st_dev == locked_identity["device"]
            and current.st_ino == locked_identity["inode"]
        ):
            path.unlink(missing_ok=True)


def _receipt_id(now: datetime | None, preview_id: str) -> str:
    moment = now or datetime.now(timezone.utc)
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    stamp = moment.astimezone(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
    return f"conversation-{stamp}-{preview_id[:12]}"


def _validate_preview_envelope(
    repo: Path, preview: Mapping[str, Any], preview_ack: str
) -> str:
    if not isinstance(preview, Mapping):
        raise ConversationInsightError("preview must be an object")
    calculated = _sha256(_canonical_json(_preview_material(preview)))
    if preview.get("preview_id") != calculated:
        raise ConversationInsightError("preview payload does not match preview_id")
    if preview_ack != calculated:
        raise ConversationInsightError("preview_ack must exactly match preview_id")
    if preview.get("repo_scope") != str(repo):
        raise ConversationInsightError("preview repository scope does not match")
    return calculated


def _validate_preview_candidate(
    repo: Path, preview: Mapping[str, Any], policy: Mapping[str, Any]
) -> tuple[Mapping[str, Any], str, Path, Path, bytes]:
    candidate = preview.get("candidate")
    if not isinstance(candidate, Mapping):
        raise ConversationInsightError("preview candidate is invalid")
    if candidate.get("repo_scope") != str(repo):
        raise ConversationInsightError("candidate repository scope does not match")
    candidate_id = candidate.get("candidate_id")
    if not isinstance(candidate_id, str) or not candidate_id.startswith(
        "conversation-"
    ):
        raise ConversationInsightError("candidate_id is invalid")
    relative = Path(str(policy["candidate_relative_directory"])) / (
        candidate_id + ".json"
    )
    if preview.get("target_relative_path") != str(relative):
        raise ConversationInsightError("preview target path does not match policy")
    target = _guard_repository_path(repo, repo / relative, "candidate target")
    candidate_bytes = _document_bytes(candidate)
    if preview.get("target_after_sha256") != _sha256(candidate_bytes):
        raise ConversationInsightError("candidate post-hash does not match preview")
    if len(candidate_bytes) > int(policy["limits"]["maximum_candidate_bytes"]):
        raise ConversationInsightError("candidate exceeds the document limit")
    return candidate, candidate_id, relative, target, candidate_bytes


def _validate_source_unchanged(
    candidate: Mapping[str, Any],
    preview: Mapping[str, Any],
    policy: Mapping[str, Any],
) -> dict[str, Any]:
    source = candidate.get("source")
    if not isinstance(source, Mapping):
        raise ConversationInsightError("candidate source provenance is invalid")
    fresh = _source_evidence(source.get("source_path"), policy)
    expected = (source.get("source_sha256"), source.get("source_bytes"))
    observed = (fresh["sha256"], fresh["bytes"])
    if observed != expected or fresh["sha256"] != preview.get("source_sha256"):
        raise ConversationInsightError("source conversation drifted after preview")
    return fresh


def _apply_candidate_transaction(
    repo: Path,
    paths: Mapping[str, Path],
    preview: Mapping[str, Any],
    preview_id: str,
    candidate_id: str,
    relative: Path,
    target: Path,
    candidate_bytes: bytes,
    source: Mapping[str, Any],
    now: datetime | None,
) -> tuple[str, str]:
    with _transaction_lock(paths["lock"]):
        if _hash_regular_file(target, "candidate target") is not None:
            raise ConversationInsightError("candidate target drifted after preview")
        receipt_id = _receipt_id(now, preview_id)
        receipt_path = paths["receipts"] / f"{receipt_id}.json"
        _guard_repository_path(repo, receipt_path, "conversation-insight receipt")
        if receipt_path.exists():
            raise ConversationInsightError("receipt identifier collision was refused")
        receipt: dict[str, Any] = {
            "schema_version": 1,
            "receipt_id": receipt_id,
            "operation": "import_conversation_insights",
            "state": "pending",
            "repo_scope": str(repo),
            "preview_id": preview_id,
            "candidate_id": candidate_id,
            "target_relative_path": str(relative),
            "source_path": source["path"],
            "source_sha256": source["sha256"],
            "target_before_sha256": None,
            "target_after_sha256": preview["target_after_sha256"],
            "candidate_bytes_base64": base64.b64encode(candidate_bytes).decode("ascii"),
            "created_at": _timestamp(now),
            "completed_at": None,
            "reversed_at": None,
        }
        _atomic_write(receipt_path, _document_bytes(receipt))
        _atomic_create(target, candidate_bytes)
        observed_hash = _hash_regular_file(target, "candidate target")
        if observed_hash != preview["target_after_sha256"]:
            raise ConversationInsightError(
                "candidate post-write hash verification failed"
            )
        receipt["state"] = "applied"
        receipt["completed_at"] = _timestamp(now)
        _atomic_write(receipt_path, _document_bytes(receipt))
    return receipt_id, str(observed_hash)


def apply_import(
    repo_scope: str | os.PathLike[str],
    preview: Mapping[str, Any],
    preview_ack: str,
    *,
    contract_path: Path | None = None,
    now: datetime | None = None,
) -> dict[str, Any]:
    repo = _canonical_repository(repo_scope)
    policy = load_conversation_insight_policy(contract_path)
    paths = _paths(repo, policy)
    preview_id = _validate_preview_envelope(repo, preview, preview_ack)
    candidate, candidate_id, relative, target, candidate_bytes = (
        _validate_preview_candidate(repo, preview, policy)
    )
    fresh_source = _validate_source_unchanged(candidate, preview, policy)
    receipt_id, observed_hash = _apply_candidate_transaction(
        repo,
        paths,
        preview,
        preview_id,
        candidate_id,
        relative,
        target,
        candidate_bytes,
        fresh_source,
        now,
    )
    return {
        "success": True,
        "changed": True,
        "receipt_id": receipt_id,
        "candidate_id": candidate_id,
        "target": str(target),
        "target_sha256": observed_hash,
        "source_sha256": fresh_source["sha256"],
        "repository_memory_written": False,
        "global_memory_written": False,
    }


def inspect_candidates(
    repo_scope: str | os.PathLike[str],
    *,
    contract_path: Path | None = None,
) -> dict[str, Any]:
    repo = _canonical_repository(repo_scope)
    policy = load_conversation_insight_policy(contract_path)
    paths = _paths(repo, policy)
    candidates: list[dict[str, Any]] = []
    if paths["candidates"].exists():
        if paths["candidates"].is_symlink() or not paths["candidates"].is_dir():
            raise ConversationInsightError(
                "candidate directory is not a regular directory"
            )
        for path in sorted(paths["candidates"].glob("*.json")):
            candidates.append(_candidate_inventory_row(path, repo, paths, policy))
    receipt_count = 0
    if paths["receipts"].exists():
        if paths["receipts"].is_symlink() or not paths["receipts"].is_dir():
            raise ConversationInsightError(
                "receipt directory is not a regular directory"
            )
        receipt_count = sum(
            1 for path in paths["receipts"].glob("*.json") if path.is_file()
        )
    return {
        "repo_scope": str(repo),
        "status": policy["status"],
        "is_memory_tier": False,
        "source_content_parsed": False,
        "source_content_copied": False,
        "repository_memory_written": False,
        "global_memory_written": False,
        "candidate_count": len(candidates),
        "receipt_count": receipt_count,
        "candidates": candidates,
        "conversation_sampling": {
            "status": policy["sampling"]["status"],
            "clients": policy["sampling"]["clients"],
            "calibration": policy["sampling"]["calibration"],
            "read_only": policy["sampling"]["read_only"],
        },
        "unavailable": [
            "automatic per-turn client invocation",
            "automatic durable memory promotion",
            "frontend reviewed-candidate mutation controls",
            "PowerShell transaction consumer",
            "native MCP tools",
        ],
    }


def _candidate_inventory_row(path, repo, paths, policy):
    if path.is_symlink() or not path.is_file():
        raise ConversationInsightError(f"candidate is not a regular file: {path}")
    content = path.read_bytes()
    if len(content) > int(policy["limits"]["maximum_candidate_bytes"]):
        return {"path": str(path), "status": "invalid", "error": "oversized"}
    try:
        document = json.loads(content)
    except json.JSONDecodeError:
        return {"path": str(path), "status": "invalid", "error": "invalid_json"}
    candidate_id = document.get("candidate_id")
    promotion = _promotion_summary(None)
    if isinstance(candidate_id, str) and ID_PATTERN.fullmatch(candidate_id):
        journal_path = _promotion_journal_path(repo, paths, candidate_id)
        if journal_path.exists():
            try:
                journal, _ = _promotion_json(journal_path, 524288)
                promotion = _promotion_summary(journal)
            except ConversationInsightError as exc:
                promotion = {
                    "state": "recovery_required",
                    "recovery_required": True,
                    "error": str(exc),
                }
    # Full reviewed text and native arguments are expanded only for a
    # selected candidate, rather than repeated on every inventory row.
    promotion.pop("items", None)
    return {
        "path": str(path),
        "sha256": _sha256(content),
        "candidate_id": document.get("candidate_id"),
        "status": document.get("status"),
        "created_at": document.get("created_at"),
        "source": document.get("source"),
        "review": document.get("review"),
        "detail_locator": {
            "candidate_id": candidate_id,
            "consumer": "inspect_candidate",
        },
        "promotion": promotion,
        "insight_count": len(document.get("insights", []))
        if isinstance(document.get("insights"), list)
        else None,
        "scopes": sorted(
            {
                item.get("scope")
                for item in document.get("insights", [])
                if isinstance(item, Mapping) and item.get("scope")
            }
        ),
    }


def reverse_import(
    repo_scope: str | os.PathLike[str],
    receipt_id: str,
    *,
    contract_path: Path | None = None,
    now: datetime | None = None,
) -> dict[str, Any]:
    repo = _canonical_repository(repo_scope)
    policy = load_conversation_insight_policy(contract_path)
    paths = _paths(repo, policy)
    if not isinstance(receipt_id, str) or not RECEIPT_PATTERN.fullmatch(receipt_id):
        raise ConversationInsightError("receipt_id is invalid")
    receipt_path = _guard_repository_path(
        repo,
        paths["receipts"] / f"{receipt_id}.json",
        "conversation-insight receipt",
    )
    if receipt_path.is_symlink() or not receipt_path.is_file():
        raise ConversationInsightError("receipt does not exist or is not regular")
    try:
        receipt = json.loads(receipt_path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise ConversationInsightError("receipt JSON is invalid") from exc
    if (
        receipt.get("repo_scope") != str(repo)
        or receipt.get("receipt_id") != receipt_id
    ):
        raise ConversationInsightError("receipt scope or identity does not match")
    if receipt.get("state") != "applied":
        raise ConversationInsightError("only an applied receipt can be reversed")
    relative = Path(str(receipt.get("target_relative_path", "")))
    candidate_root = Path(str(policy["candidate_relative_directory"]))
    if relative.parent != candidate_root or relative.is_absolute():
        raise ConversationInsightError(
            "receipt target is outside the candidate directory"
        )
    target = _guard_repository_path(repo, repo / relative, "candidate target")
    with _transaction_lock(paths["lock"]):
        current_hash = _hash_regular_file(target, "candidate target")
        if current_hash != receipt.get("target_after_sha256"):
            raise ConversationInsightError("candidate drifted; reverse was refused")
        current_bytes = target.read_bytes()
        expected_bytes = base64.b64decode(
            str(receipt.get("candidate_bytes_base64", "")), validate=True
        )
        if current_bytes != expected_bytes:
            raise ConversationInsightError("candidate bytes do not match receipt")
        receipt["state"] = "reverse_pending"
        receipt["reverse_candidate_bytes_base64"] = base64.b64encode(
            current_bytes
        ).decode("ascii")
        _atomic_write(receipt_path, _document_bytes(receipt))
        target.unlink()
        receipt["state"] = "reversed"
        receipt["reversed_at"] = _timestamp(now)
        _atomic_write(receipt_path, _document_bytes(receipt))
    return {
        "success": True,
        "changed": True,
        "receipt_id": receipt_id,
        "candidate_id": receipt.get("candidate_id"),
        "target": str(target),
        "target_exists": False,
        "preserved_candidate_sha256": current_hash,
    }


def _promotion_json(path: Path, maximum: int) -> tuple[dict[str, Any], bytes]:
    if path.is_symlink() or not path.is_file():
        raise ConversationInsightError(
            f"Promotion evidence is not a regular file: {path}"
        )
    with path.open("rb") as handle:
        content = handle.read(maximum + 1)
    if len(content) > maximum:
        raise ConversationInsightError("Promotion evidence exceeds its document limit")
    try:
        value = json.loads(content)
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ConversationInsightError("Promotion evidence JSON is invalid") from exc
    if not isinstance(value, dict):
        raise ConversationInsightError("Promotion evidence must be an object")
    return value, content


def _promotion_original(
    repo: Path,
    candidate: Mapping[str, Any],
    paths: Mapping[str, Path],
    policy: Mapping[str, Any],
    *,
    check_source: bool,
) -> tuple[dict[str, Any], dict[str, Any]]:
    """Recover the exact reviewed import; a mutable review flag is not approval."""
    candidate_id = candidate.get("candidate_id")
    maximum = int(policy["limits"]["maximum_candidate_bytes"])
    stable_fields = (
        "schema_version",
        "candidate_kind",
        "candidate_id",
        "repo_scope",
        "created_at",
        "source",
        "review",
        "insights",
    )
    for receipt_path in sorted(paths["receipts"].glob("*.json")):
        if receipt_path.name.startswith("conversation-promotion-"):
            continue
        receipt_path = _guard_repository_path(repo, receipt_path, "import receipt")
        receipt, _ = _promotion_json(receipt_path, maximum * 2 + 16384)
        if (
            receipt.get("operation") != "import_conversation_insights"
            or receipt.get("candidate_id") != candidate_id
        ):
            continue
        if receipt.get("state") != "applied" or receipt.get("repo_scope") != str(repo):
            continue
        original, source = _reviewed_import_payload(
            repo, candidate, receipt, stable_fields, policy
        )
        if check_source:
            _verify_reviewed_import_source(source, policy)
        return original, receipt
    raise ConversationInsightError(
        "Candidate has no authentic applied reviewed import receipt"
    )


def _reviewed_import_payload(repo, candidate, receipt, stable_fields, policy):
    try:
        imported_bytes = base64.b64decode(
            receipt["candidate_bytes_base64"], validate=True
        )
        original = json.loads(imported_bytes)
    except (KeyError, TypeError, ValueError, UnicodeDecodeError) as exc:
        raise ConversationInsightError(
            "Reviewed import recovery payload is invalid"
        ) from exc
    if not isinstance(original, dict) or _sha256(imported_bytes) != receipt.get(
        "target_after_sha256"
    ):
        raise ConversationInsightError(
            "Reviewed import recovery payload hash does not match"
        )
    if any(candidate.get(key) != original.get(key) for key in stable_fields):
        raise ConversationInsightError(
            "Candidate content changed after its reviewed import"
        )
    if (
        original.get("repo_scope") != str(repo)
        or original.get("candidate_kind") != "reviewed_conversation_insights"
    ):
        raise ConversationInsightError(
            "Reviewed import candidate scope or kind is invalid"
        )
    source, review, insights = (
        original.get("source"),
        original.get("review"),
        original.get("insights"),
    )
    if (
        not isinstance(source, Mapping)
        or not isinstance(review, Mapping)
        or not isinstance(insights, list)
    ):
        raise ConversationInsightError("Reviewed import provenance is incomplete")
    normalized_review = _normalize_review(
        {
            key: review[key]
            for key in (
                "owner_reviewed",
                "reviewer",
                "reviewed_at",
                "global_scope_attested",
            )
            if key in review
        },
        policy,
    )
    normalized_insights = _normalize_insights(
        [
            {key: value for key, value in item.items() if key != "status"}
            for item in insights
        ],
        normalized_review,
        policy,
    )
    rebuilt = _build_candidate(
        repo, source, normalized_review, normalized_insights, policy
    )
    if any(rebuilt.get(key) != original.get(key) for key in stable_fields):
        raise ConversationInsightError(
            "Reviewed candidate identity does not match its original content"
        )
    required_source = {
        "source_path",
        "source_sha256",
        "source_bytes",
        "source_kind",
        "source_observed_at",
        "source_locators",
    }
    if set(source) != required_source:
        raise ConversationInsightError(
            "Reviewed candidate source provenance is incomplete"
        )
    return original, source


def _verify_reviewed_import_source(source, policy):
    try:
        source_identity = _source_identity(Path(source["source_path"]))
    except OSError as exc:
        raise ConversationInsightError(
            "Conversation source is missing or unavailable"
        ) from exc
    fresh = _normalize_source_record(
        {
            "path": source["source_path"],
            "kind": source["source_kind"],
            "observed_at": source["source_observed_at"],
            "locators": source["source_locators"],
        },
        policy,
    )
    if (
        fresh != source
        or _source_identity(Path(source["source_path"])) != source_identity
    ):
        raise ConversationInsightError(
            "Conversation source has changed since reviewed import"
        )


def _promotion_item(
    insight: Mapping[str, Any], original: Mapping[str, Any], origin_hash: str
) -> dict[str, Any]:
    insight_id, raw_type = insight["id"], insight["type"]
    item: dict[str, Any] = {
        "id": insight_id,
        "type": raw_type,
        "scope": insight["scope"],
        "state": "pending",
        "attempts": 0,
    }
    if insight["scope"] != "repository":
        item.update(
            state="pending_scope",
            reason=(
                "Preserved for the separately reviewed system/workflow promotion path"
            ),
        )
        return item
    kinds = {
        "decision": ("decision", "verified"),
        "preference": ("decision", "verified"),
        "hypothesis": ("discovery", "uncertain"),
        "question": ("discovery", "uncertain"),
        "failure": ("blocker", "verified"),
        "open_loop": ("handoff", "likely"),
    }
    kind, confidence = kinds[raw_type]
    # The complete original source/review/locators remain in the immutable import
    # receipt. This exact hash is expanded by inspect_candidate, never guessed.
    evidence = (
        f"candidate:{original['candidate_id']}#{insight_id}; "
        f"type:{raw_type}; reviewed:{origin_hash}"
    )
    if insight.get("details"):
        evidence += "; " + insight["details"]
    arguments = {
        "repo_scope": original["repo_scope"],
        "kind": kind,
        "summary": insight["summary"],
        "evidence": evidence,
        "confidence": confidence,
        "next_step": f"provenance:{original['candidate_id']}#{insight_id}",
    }
    # Native limits are UTF-8 bytes. Preserve the full reviewed item when it
    # cannot be represented; never turn an omitted exception into a new fact.
    for field, maximum in (("summary", 500), ("evidence", 300), ("next_step", 200)):
        value = arguments[field]
        if len(value.encode("utf-8")) > maximum or any(
            ord(char) < 32 for char in value
        ):
            item.update(
                state="pending_capacity",
                reason=(
                    f"Full {field} exceeds the native {maximum}-byte/one-line "
                    "capacity; original preserved"
                ),
            )
            return item
    item["arguments"] = arguments
    return item


def _promotion_journal_path(
    repo: Path, paths: Mapping[str, Path], candidate_id: str
) -> Path:
    identity = _sha256(
        _canonical_json({"repo_scope": str(repo), "candidate_id": candidate_id})
    )[:20]
    return _guard_repository_path(
        repo,
        paths["receipts"] / f"conversation-promotion-{identity}.json",
        "promotion journal",
    )


def _promotion_process_identity(pid: int) -> dict[str, Any] | None:
    """Linux process incarnation, never a timestamp-age guess or PID alone."""
    if os.name != "posix" or not Path("/proc/sys/kernel/random/boot_id").is_file():
        raise ConversationInsightError(
            "Promotion owner identity is unavailable on this platform"
        )
    boot = Path("/proc/sys/kernel/random/boot_id").read_text().strip()
    try:
        stat_text = Path(f"/proc/{pid}/stat").read_text()
    except FileNotFoundError:
        return None
    # The comm field may contain spaces and parentheses. Fields after its last
    # closing parenthesis begin at state (field 3); starttime is field 22.
    fields = stat_text[stat_text.rfind(")") + 2 :].split()
    if len(fields) < 20 or not fields[19].isdigit():
        raise ConversationInsightError("Promotion process identity is unavailable")
    return {"pid": pid, "boot_id": boot, "process_start": fields[19]}


@contextmanager
def _promotion_transaction_lock(
    repo: Path, paths: Mapping[str, Path]
) -> Iterator[None]:
    """Keep old-runtime exclusion while recovering only our dead guard owners."""
    from working_set import _checkpoint_adapter_lock

    guard = paths["lock"]
    with _checkpoint_adapter_lock(paths["receipts"]):
        if guard.exists():
            _recover_promotion_guard(repo, paths, guard)

        identity = _promotion_process_identity(os.getpid())
        if identity is None:  # pragma: no cover - the current process exists
            raise ConversationInsightError("Current promotion owner is unavailable")
        content = (
            _canonical_json(
                {
                    "schema_version": 1,
                    "operation": "conversation_promotion_guard",
                    "repo_scope": str(repo),
                    **identity,
                }
            )
            + b"\n"
        )
        try:
            _atomic_create(guard, content)
        except ConversationInsightError as exc:
            raise ConversationInsightError(
                "conversation-insight transaction lock already exists; "
                "a legacy transaction won acquisition and was preserved"
            ) from exc
        try:
            yield
        finally:
            if _hash_regular_file(guard, "promotion guard") != _sha256(content):
                raise ConversationInsightError(
                    "Promotion guard changed during execution and was preserved"
                )
            guard.unlink()


def _recover_promotion_guard(repo, paths, guard):
    try:
        previous, raw = _promotion_json(guard, 4096)
    except ConversationInsightError as exc:
        raise ConversationInsightError(
            "conversation-insight transaction lock already exists; "
            "legacy owner is unknown and its guard is preserved"
        ) from exc
    if not _managed_promotion_guard(previous, repo):
        raise ConversationInsightError(
            "conversation-insight transaction lock already exists; "
            "legacy owner is unknown and its guard is preserved"
        )
    current = _promotion_process_identity(previous["pid"])
    if current is not None and all(
        current[key] == previous[key] for key in ("pid", "boot_id", "process_start")
    ):
        raise ConversationInsightError(
            "conversation-insight transaction lock already exists; "
            "its promotion owner is still alive"
        )
    preserved = paths["receipts"] / ("promotion-guard-" + _sha256(raw) + ".preimage")
    if preserved.exists():
        if _hash_regular_file(preserved, "preserved promotion guard") != _sha256(raw):
            raise ConversationInsightError("Preserved promotion guard drifted")
    else:
        _atomic_create(preserved, raw)
    if _hash_regular_file(guard, "promotion guard") != _sha256(raw):
        raise ConversationInsightError("Promotion guard changed during recovery")
    guard.unlink()


def _managed_promotion_guard(previous, repo):
    return not (
        previous.get("operation") != "conversation_promotion_guard"
        or previous.get("schema_version") != 1
        or previous.get("repo_scope") != str(repo)
        or type(previous.get("pid")) is not int
        or previous["pid"] <= 0
        or not isinstance(previous.get("process_start"), str)
        or not previous["process_start"].isdigit()
        or not isinstance(previous.get("boot_id"), str)
        or not re.fullmatch(
            r"[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}", previous["boot_id"]
        )
    )


def _promotion_summary(journal: Mapping[str, Any] | None) -> dict[str, Any]:
    if journal is None:
        return {
            "state": "not_started",
            "items": [],
            "promoted_insights": [],
            "pending_insights": [],
            "recovery_required": False,
        }
    items = journal.get("items", [])
    saved = [item["id"] for item in items if item.get("state") == "saved"]
    pending = [
        {
            "id": item["id"],
            "state": item.get("state"),
            "reason": item.get("reason", "Native save pending"),
        }
        for item in items
        if item.get("state") != "saved"
    ]
    return {
        "state": journal.get("state"),
        "receipt_id": journal.get("receipt_id"),
        "items": items,
        "promoted_insights": saved,
        "pending_insights": pending,
        "recovery_required": journal.get("state") in {"pending", "finalizing"}
        or any(item.get("state") == "saving" for item in items),
    }


def inspect_candidate(
    repo_scope: str | os.PathLike[str],
    candidate_id: str,
    *,
    contract_path: Path | None = None,
) -> dict[str, Any]:
    """Expand a native candidate locator to its complete hash-bound provenance."""
    repo = _canonical_repository(repo_scope)
    policy = load_conversation_insight_policy(contract_path)
    paths = _paths(repo, policy)
    if not isinstance(candidate_id, str) or not ID_PATTERN.fullmatch(candidate_id):
        raise ConversationInsightError("candidate_id is invalid")
    path = _guard_repository_path(
        repo, paths["candidates"] / f"{candidate_id}.json", "candidate"
    )
    candidate, content = _promotion_json(
        path, int(policy["limits"]["maximum_candidate_bytes"])
    )
    if candidate.get("candidate_id") != candidate_id or candidate.get(
        "repo_scope"
    ) != str(repo):
        raise ConversationInsightError(
            "Candidate identity or repository scope does not match"
        )
    original, imported = _promotion_original(
        repo, candidate, paths, policy, check_source=False
    )
    journal_path = _promotion_journal_path(repo, paths, candidate_id)
    journal = (
        _promotion_json(journal_path, 524288)[0] if journal_path.exists() else None
    )
    source = original["source"]
    observed = _hash_regular_file(Path(source["source_path"]), "conversation source")
    return {
        "repo_scope": str(repo),
        "candidate": candidate,
        "candidate_sha256": _sha256(content),
        "reviewed_candidate": original,
        "reviewed_candidate_sha256": imported["target_after_sha256"],
        "import_receipt_id": imported["receipt_id"],
        "source_current": observed == source["source_sha256"],
        "promotion": _promotion_summary(journal),
    }


def promote_candidate(
    repo_scope: str | os.PathLike[str],
    candidate_id: str,
    *,
    reviewer: str = "owner",
    contract_path: Path | None = None,
    now: datetime | None = None,
    native_binary: str | os.PathLike[str] | None = None,
) -> dict[str, Any]:
    """Apply an authentic reviewed import with resumable per-item native saves."""
    repo = _canonical_repository(repo_scope)
    policy = load_conversation_insight_policy(contract_path)
    paths = _paths(repo, policy)
    reviewer = _text(
        reviewer, "reviewer", int(policy["limits"]["maximum_reviewer_characters"])
    )
    if not isinstance(candidate_id, str) or not ID_PATTERN.fullmatch(candidate_id):
        raise ConversationInsightError("candidate_id is invalid")
    candidate_path = _guard_repository_path(
        repo, paths["candidates"] / f"{candidate_id}.json", "candidate"
    )
    with _promotion_transaction_lock(repo, paths):
        candidate, candidate_bytes = _promotion_json(
            candidate_path, int(policy["limits"]["maximum_candidate_bytes"])
        )
        if candidate.get("candidate_id") != candidate_id or candidate.get(
            "repo_scope"
        ) != str(repo):
            raise ConversationInsightError(
                "Candidate identity or repository scope does not match"
            )
        original, imported = _promotion_original(
            repo, candidate, paths, policy, check_source=True
        )
        source_path = Path(original["source"]["source_path"])
        source_identity = _source_identity(source_path)
        origin_hash = imported["target_after_sha256"]
        journal_path = _promotion_journal_path(repo, paths, candidate_id)
        expected_items = [
            _promotion_item(item, original, origin_hash)
            for item in original["insights"]
        ]
        journal = _resume_promotion_journal(
            repo,
            journal_path,
            candidate_id,
            imported,
            origin_hash,
            candidate,
            candidate_bytes,
            expected_items,
            reviewer,
            now,
        )
        newly_saved = _apply_reviewed_promotion_items(
            repo,
            journal_path,
            journal,
            source_path,
            source_identity,
            now,
            native_binary,
        )

        promoted = [item["id"] for item in journal["items"] if item["state"] == "saved"]
        all_promoted = len(promoted) == len(journal["items"])
        updated = json.loads(json.dumps(original))
        updated["status"] = (
            "promoted"
            if all_promoted
            else "partially_promoted"
            if promoted
            else "reviewed"
        )
        updated["promoted_at"] = journal["created_at"]
        updated["promoted_by"] = journal["reviewer"]
        updated["memory_boundary"].update(
            repository_memory_written=bool(promoted),
            partial_promotion=bool(promoted) and not all_promoted,
            promoted_receipt_id=journal["receipt_id"],
        )
        updated_bytes = _document_bytes(updated)
        current_hash = _hash_regular_file(candidate_path, "candidate")
        if current_hash not in {
            journal["candidate_before_sha256"],
            journal.get("candidate_after_sha256"),
        }:
            raise ConversationInsightError(
                "Candidate changed during promotion; preserved without overwrite"
            )
        journal.update(
            state="finalizing",
            candidate_after_sha256=_sha256(updated_bytes),
            promoted_insights=promoted,
            all_promoted=all_promoted,
        )
        _atomic_write(journal_path, _document_bytes(journal))
        if current_hash != journal["candidate_after_sha256"]:
            _atomic_write(candidate_path, updated_bytes)
        journal["state"] = (
            "applied" if all_promoted else "partial" if promoted else "pending_review"
        )
        _atomic_write(journal_path, _document_bytes(journal))
        summary = _promotion_summary(journal)
        acknowledgements = [
            item.get("native_acknowledgement", {})
            for item in journal["items"]
            if item["state"] == "saved"
        ]
        return {
            "success": all_promoted,
            "changed": bool(newly_saved),
            "operation": "promote_candidate",
            "receipt_id": journal["receipt_id"],
            "candidate_id": candidate_id,
            "all_promoted": all_promoted,
            "promoted_insights": promoted,
            "pending_insights": summary["pending_insights"],
            "items": journal["items"],
            "repository_memory_written": bool(newly_saved),
            "durable_items_present": bool(promoted),
            "recovery_required": summary["recovery_required"],
            "native_acknowledgement": acknowledgements[-1] if acknowledgements else {},
        }


def _resume_promotion_journal(
    repo,
    journal_path,
    candidate_id,
    imported,
    origin_hash,
    candidate,
    candidate_bytes,
    expected_items,
    reviewer,
    now,
):
    if journal_path.exists():
        journal, _ = _promotion_json(journal_path, 524288)
        if (
            journal.get("repo_scope") != str(repo)
            or journal.get("candidate_id") != candidate_id
            or journal.get("import_sha256") != origin_hash
        ):
            raise ConversationInsightError(
                "Promotion journal does not match reviewed import"
            )
        if len(journal.get("items", [])) != len(expected_items):
            raise ConversationInsightError(
                "Promotion journal item identities do not match"
            )
        for actual, expected in zip(journal["items"], expected_items):
            if any(
                actual.get(key) != expected.get(key)
                for key in ("id", "type", "scope", "arguments")
            ):
                raise ConversationInsightError(
                    "Promotion journal arguments do not match reviewed content"
                )
        allowed = {
            journal.get("candidate_before_sha256"),
            journal.get("candidate_after_sha256"),
        }
        if _sha256(candidate_bytes) not in allowed:
            raise ConversationInsightError(
                "Candidate drifted from its promotion journal; "
                "preserved without overwrite"
            )
    else:
        if _sha256(candidate_bytes) != origin_hash:
            raise ConversationInsightError(
                "Candidate bytes changed after its reviewed import"
            )
        if candidate.get("status") != "candidate" or candidate.get(
            "memory_boundary", {}
        ).get("repository_memory_written"):
            raise ConversationInsightError(
                "Existing promotion requires its original recovery journal"
            )
        journal = {
            "schema_version": 1,
            "operation": "promote_candidate",
            "receipt_id": journal_path.stem,
            "repo_scope": str(repo),
            "candidate_id": candidate_id,
            "import_receipt_id": imported["receipt_id"],
            "import_sha256": origin_hash,
            "candidate_before_sha256": _sha256(candidate_bytes),
            "created_at": _timestamp(now),
            "reviewer": reviewer,
            "state": "pending",
            "items": expected_items,
        }
        _atomic_create(journal_path, _document_bytes(journal))
    return journal


def _apply_reviewed_promotion_items(
    repo, journal_path, journal, source_path, source_identity, now, native_binary
):
    from working_set import checkpoint_record_matches, invoke_native_record_checkpoint

    newly_saved: list[str] = []
    for item in journal["items"]:
        if item["state"] == "saved" or "arguments" not in item:
            continue
        arguments = item["arguments"]
        try:
            current_source_identity = _source_identity(source_path)
        except OSError as exc:
            raise ConversationInsightError(
                "Conversation source disappeared during promotion"
            ) from exc
        if current_source_identity != source_identity:
            raise ConversationInsightError(
                "Conversation source changed during promotion"
            )
        # A save may have committed before a response or journal write was
        # lost. Reconcile one complete native record before repeating it.
        if item["state"] == "saving" and checkpoint_record_matches(repo, arguments):
            item.update(
                state="saved", outcome="recovered", recovered_at=_timestamp(now)
            )
            item.pop("reason", None)
            _atomic_write(journal_path, _document_bytes(journal))
            continue
        item["state"] = "saving"
        item["attempts"] += 1
        journal["state"] = "pending"
        _atomic_write(journal_path, _document_bytes(journal))
        try:
            result = invoke_native_record_checkpoint(
                repo, arguments, binary_path=native_binary
            )
        except Exception as exc:
            # Keep the durable 'saving' marker on transport failure. The next
            # invocation reconciles actual memory before any further write.
            raise ConversationInsightError(
                "Native save outcome is unresolved; retry this candidate "
                f"to reconcile journal {journal['receipt_id']}: {exc}"
            ) from exc
        acknowledgement = result.get("native_ack", {})
        accepted = (
            result.get("success") is True
            and acknowledgement.get("operation_success") is True
            and acknowledgement.get("repo_scope") == str(repo)
        )
        if accepted and checkpoint_record_matches(repo, arguments):
            item.update(
                state="saved",
                outcome=result.get("status", "saved"),
                native_acknowledgement=acknowledgement,
            )
            item.pop("reason", None)
            if result.get("status") == "saved":
                newly_saved.append(item["id"])
        else:
            item.update(
                state="pending_refused",
                reason=(
                    "Native save refused or durable content differs "
                    "from the reviewed item"
                ),
            )
        _atomic_write(journal_path, _document_bytes(journal))
    return newly_saved


def _optional_directory(value: Any, default: Path, label: str) -> Path:
    requested = default if value is None else Path(value).expanduser()
    if any(path.is_symlink() for path in (requested, *requested.parents)):
        raise ConversationInsightError(f"{label} symlinks are refused")
    return requested.resolve(strict=False)


def _source_stat(path: Path) -> os.stat_result:
    if any(part.is_symlink() for part in (path, *path.parents)):
        raise ConversationInsightError("conversation source symlinks are refused")
    observed = path.stat()
    if not stat.S_ISREG(observed.st_mode):
        raise ConversationInsightError("conversation source must be a regular file")
    return observed


def _source_identity(path: Path) -> dict[str, int]:
    return _stat_identity(_source_stat(path))


def _stat_identity(observed: os.stat_result) -> dict[str, int]:
    return {
        "device": observed.st_dev,
        "inode": observed.st_ino,
        "size": observed.st_size,
        "mtime_ns": observed.st_mtime_ns,
        "ctime_ns": observed.st_ctime_ns,
    }


def _exact_repository(value: Any, repo: Path) -> bool:
    if not isinstance(value, str) or not value.strip():
        return False
    try:
        supplied = Path(value)
        if not supplied.is_absolute():
            return False
        candidate = supplied.resolve(strict=False)
    except (OSError, ValueError):
        return False
    return candidate == repo


def _codex_workspace_record(
    record: Any,
    path: Path,
    repo: Path,
    line_number: int,
    raw_line: bytes,
    identity: Mapping[str, int],
) -> tuple[bool, dict[str, Any] | None]:
    if not isinstance(record, Mapping) or record.get("type") != "session_meta":
        return False, None
    payload = record.get("payload")
    if not isinstance(payload, Mapping):
        return False, None
    if not _exact_repository(payload.get("cwd"), repo):
        return True, None
    conversation_id = payload.get("id")
    if not isinstance(conversation_id, str) or not conversation_id:
        conversation_id = path.stem.rsplit("-", 1)[-1]
    if _source_identity(path) != identity:
        raise _UnstableConversationSource("Codex metadata changed during read")
    return True, {
        "client": "codex",
        "conversation_id": conversation_id,
        "format": (
            "codex_jsonl_zstd_v1"
            if path.name.endswith(".jsonl.zst")
            else "codex_jsonl_v1"
        ),
        "source_path": str(path),
        "metadata_path": str(path),
        "source_bytes": identity["size"],
        "modified_at": _timestamp(
            datetime.fromtimestamp(identity["mtime_ns"] / 1e9, timezone.utc)
        ),
        "workspace_evidence": f"session_meta.cwd@line:{line_number}",
        "content_available": True,
        "metadata_identity": dict(identity),
        "workspace_proof_sha256": _sha256(raw_line),
        **_codex_source_origin(payload),
    }


def _identity_value(value: Any, field: str) -> str:
    if not isinstance(value, str) or not re.fullmatch(
        r"[A-Za-z0-9_./:-]{1,256}", value
    ):
        raise ConversationInsightError(f"{field} must be a bounded identity")
    return value


def _codex_source_origin(payload: Mapping[str, Any]) -> dict[str, Any]:
    """Use client session metadata, never nicknames or message wording."""
    source = payload.get("source")
    subagent = source.get("subagent") if isinstance(source, Mapping) else None
    spawn = subagent.get("thread_spawn") if isinstance(subagent, Mapping) else None
    parent = spawn.get("parent_thread_id") if isinstance(spawn, Mapping) else None
    if isinstance(parent, str) and re.fullmatch(r"[A-Za-z0-9_./:-]{1,256}", parent):
        return {"source_origin": "delegated", "parent_conversation_id": parent}
    if isinstance(source, Mapping) and "subagent" in source:
        return {"source_origin": "delegated", "parent_conversation_id": None}
    return {"source_origin": "direct" if isinstance(source, str) else "unknown"}


def _codex_metadata_line(
    handle: Any,
    maximum_line_bytes: int,
    remaining_scan_bytes: int,
    snapshot_size: int,
) -> tuple[bytes | None, int, bool]:
    """Read one physical line; never treat a size/budget fragment as metadata."""
    raw = handle.readline(min(maximum_line_bytes + 1, remaining_scan_bytes))
    used = len(raw)
    last = raw
    oversized = used > maximum_line_bytes
    while (
        last
        and not last.endswith(b"\n")
        and handle.tell() < snapshot_size
        and used < remaining_scan_bytes
    ):
        last = handle.readline(min(maximum_line_bytes + 1, remaining_scan_bytes - used))
        used += len(last)
        oversized = True
    if not raw or (not last.endswith(b"\n") and handle.tell() < snapshot_size):
        return None, used, oversized
    return raw, used, oversized


def _codex_metadata(
    path: Path,
    repo: Path,
    maximum_scan_bytes: int,
    maximum_line_bytes: int,
    read_stats: dict[str, int] | None = None,
) -> dict[str, Any] | None:
    scanned = 0
    try:
        identity = _source_identity(path)
        with path.open("rb") as handle:
            line_number = 0
            while scanned < maximum_scan_bytes:
                raw_line, used, oversized = _codex_metadata_line(
                    handle,
                    maximum_line_bytes,
                    maximum_scan_bytes - scanned,
                    identity["size"],
                )
                scanned += used
                if read_stats is not None:
                    read_stats["metadata_bytes_read"] += used
                if raw_line is None:
                    break
                line_number += 1
                if oversized:
                    continue
                try:
                    record = json.loads(raw_line)
                except (UnicodeDecodeError, json.JSONDecodeError):
                    continue
                observed, metadata = _codex_workspace_record(
                    record, path, repo, line_number, raw_line, identity
                )
                if observed:
                    return metadata
    except OSError:
        return None
    return None


def _launch_zstd_reader(executable: str, source_handle: Any, selective: bool):
    args = [executable, "-q", "-d", "-c"]
    options = {
        "stdout": subprocess.PIPE,
        "stderr": subprocess.DEVNULL,
        "stdin": source_handle,
        "close_fds": True,
    }
    if selective and sys.platform.startswith("linux"):
        try:
            return subprocess.Popen(args, pipesize=ZSTD_REPLAY_PIPE_BYTES, **options)
        except PermissionError:
            # The local pipe quota may allow only the default size.
            pass
    return subprocess.Popen(args, **options)


def _zstd_scan_lines(
    path: Path,
    *,
    expected_identity: Mapping[str, int],
    maximum_bytes: int,
    maximum_line_bytes: int,
    maximum_lines: int,
    timeout_seconds: float,
    on_line: Any,
    read_chunk_bytes: int = ZSTD_READ_CHUNK_BYTES,
    wanted_lines: Container[int] | None = None,
    hash_stream: bool = True,
    on_span: Any = None,
    indexed: _IndexedArchiveReader | None = None,
) -> dict[str, Any]:
    """Read zstd JSONL through a bounded, shell-free subprocess pipe."""
    executable = shutil.which("zstd")
    if executable is None:
        return {"status": "unavailable", "bytes_read": 0, "lines_read": 0}
    deadline = time.monotonic() + timeout_seconds
    status, handles = _start_zstd_scan(path, expected_identity, executable, indexed)
    if handles is None:
        return {"status": status, "bytes_read": 0, "lines_read": 0}
    source_handle, process, selector = handles
    serial = _ZstdSequentialReader(
        maximum_line_bytes, maximum_lines, wanted_lines, on_line, on_span
    )
    status = "complete"
    stream_hash = hashlib.sha256()
    update_digest = stream_hash.update if hash_stream else lambda chunk: None
    try:
        status, bytes_read = _drain_zstd(
            selector,
            process.stdout,
            deadline,
            maximum_bytes,
            read_chunk_bytes,
            serial,
            indexed,
            on_line,
            update_digest,
        )
    finally:
        selector.close()
        return_code = _finish_zstd_reader(process, status)
        process.stdout.close()
        if _stat_identity(os.fstat(source_handle.fileno())) != expected_identity:
            status = "source_changed"
        source_handle.close()
    if status == "complete" and return_code != 0:
        status = "invalid_compressed_stream"
    lines_read, oversized_lines = (
        indexed.account()
        if indexed is not None
        else (serial.lines_read, serial.oversized_lines)
    )
    return {
        "status": status,
        "bytes_read": bytes_read,
        "lines_read": lines_read,
        "oversized_lines": oversized_lines,
        "first_oversized_line": serial.first_oversized_line,
        "stream_sha256": stream_hash.hexdigest() if hash_stream else None,
    }


def _start_zstd_scan(path, expected_identity, executable, indexed):
    try:
        flags = (
            os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)
        )
        source_handle = os.fdopen(os.open(path, flags), "rb")
        observed = os.fstat(source_handle.fileno())
        if (
            not stat.S_ISREG(observed.st_mode)
            or _stat_identity(observed) != expected_identity
        ):
            source_handle.close()
            return "source_changed", None
    except (OSError, ConversationInsightError):
        return "source_changed", None
    try:
        process = _launch_zstd_reader(
            executable,
            source_handle,
            indexed is not None and indexed.stop_after_last,
        )
    except OSError:
        source_handle.close()
        return "unavailable", None
    assert process.stdout is not None
    selector = selectors.DefaultSelector()
    try:
        selector.register(process.stdout, selectors.EVENT_READ)
    except (OSError, ValueError):
        selector.close()
        process.terminate()
        try:
            process.wait(timeout=0.25)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait()
        process.stdout.close()
        source_handle.close()
        return "reader_unavailable", None
    return "complete", (source_handle, process, selector)


def _drain_zstd(
    selector,
    output,
    deadline,
    maximum_bytes,
    read_chunk_bytes,
    serial,
    indexed,
    on_line,
    update_digest,
):
    bytes_read = 0
    status = "complete"
    try:
        while True:
            remaining_time = deadline - time.monotonic()
            if remaining_time <= 0:
                status = "time_limit"
                break
            events = selector.select(remaining_time)
            if not events:
                status = "time_limit"
                break
            allowance = maximum_bytes - bytes_read
            if allowance <= 0:
                status = "byte_limit"
                break
            chunk = os.read(output.fileno(), min(read_chunk_bytes, allowance))
            if not chunk:
                break
            bytes_read += len(chunk)
            update_digest(chunk)
            status = _consume_zstd_chunk(
                indexed, serial, chunk, bytes_read - len(chunk), on_line
            )
            if status != "complete":
                break
        if status == "complete" and serial.line_bytes:
            status = "incomplete_line"
    except OSError:
        status = "read_error"
    return status, bytes_read


def _consume_zstd_chunk(indexed, serial, chunk, offset, on_line):
    if indexed is None:
        return serial.consume(chunk, offset)
    return "matched" if indexed.consume(chunk, offset, on_line) else "complete"


def _finish_zstd_reader(process, status):
    if process.poll() is None and status != "complete":
        process.terminate()
    try:
        return_code = process.wait(timeout=0.25)
    except subprocess.TimeoutExpired:
        if process.poll() is None:
            process.terminate()
        try:
            return_code = process.wait(timeout=0.25)
        except subprocess.TimeoutExpired:
            process.kill()
            return_code = process.wait()
    return return_code


class _ZstdSequentialReader:
    def __init__(
        self, maximum_line_bytes, maximum_lines, wanted_lines, on_line, on_span
    ):
        self.maximum_line_bytes = maximum_line_bytes
        self.maximum_lines = maximum_lines
        self.wanted_lines = wanted_lines
        self.on_line = on_line
        self.on_span = on_span
        self.buffer = bytearray()
        self.line_bytes = 0
        self.lines_read = 0
        self.oversized_lines = 0
        self.first_oversized_line: int | None = None
        self.oversized = False
        self.keep_line = wanted_lines is None or 1 in wanted_lines

    def consume(self, chunk: bytes, stream_offset: int) -> str:
        start = 0
        while start < len(chunk):
            newline = chunk.find(b"\n", start)
            end = len(chunk) if newline < 0 else newline + 1
            if not self.oversized:
                self.line_bytes += end - start
                self.oversized = self.line_bytes > self.maximum_line_bytes
                if self.keep_line and not self.oversized:
                    self.buffer.extend(chunk[start:end])
            if newline >= 0:
                status = self.finish_line(stream_offset + end)
                if status != "complete":
                    return status
            start = end
        return "complete"

    def finish_line(self, end: int) -> str:
        self.lines_read += 1
        self.oversized_lines += int(self.oversized)
        if self.oversized and self.first_oversized_line is None:
            self.first_oversized_line = self.lines_read
        if self.keep_line and not self.oversized:
            if self.on_span is not None:
                self.on_span(end - self.line_bytes, self.line_bytes)
            if self.on_line(bytes(self.buffer), self.lines_read):
                return "matched"
        self.buffer.clear()
        self.line_bytes = 0
        self.oversized = False
        if self.lines_read >= self.maximum_lines:
            return "line_limit"
        self.keep_line = (
            self.wanted_lines is None or self.lines_read + 1 in self.wanted_lines
        )
        return "complete"


class _IndexedArchiveReader:
    """Assemble only verified record spans from the decoded stream."""

    def __init__(
        self, rows: Any, stats: Mapping[str, int], *, stop_after_last: bool = False
    ):
        self.stop_after_last = stop_after_last
        self.rows = iter(rows)
        self.current = next(self.rows, None)
        self.stats = stats
        self.partial = bytearray()

    def consume(self, chunk: bytes, start: int, on_line: Any) -> bool:
        end = start + len(chunk)
        while self.current is not None:
            line, offset, length = self.current
            if offset >= end:
                break
            stop = offset + length
            self.partial.extend(chunk[max(0, offset - start) : stop - start])
            if stop > end:
                break
            raw = bytes(self.partial)
            self.partial.clear()
            self.current = next(self.rows, None)
            if on_line(raw, line):
                return True
        return self.stop_after_last and self.current is None

    def account(self) -> tuple[int, int]:
        return self.stats["line_count"], self.stats["oversized_lines"]


@lru_cache(maxsize=1)
def _native_zstd_stream():
    """Use the platform's existing Linux libzstd for authenticated prefixes."""
    if not sys.platform.startswith("linux"):
        return None
    import ctypes

    class Buffer(ctypes.Structure):
        _fields_ = [
            ("address", ctypes.c_void_p),
            ("size", ctypes.c_size_t),
            ("position", ctypes.c_size_t),
        ]

    try:
        lib = ctypes.CDLL("libzstd.so.1")
        lib.ZSTD_createDStream.restype = ctypes.c_void_p
        lib.ZSTD_createDStream.argtypes = []
        for name in ("ZSTD_freeDStream", "ZSTD_initDStream"):
            operation = getattr(lib, name)
            operation.argtypes = [ctypes.c_void_p]
            operation.restype = ctypes.c_size_t
        lib.ZSTD_decompressStream.argtypes = [
            ctypes.c_void_p,
            ctypes.POINTER(Buffer),
            ctypes.POINTER(Buffer),
        ]
        lib.ZSTD_decompressStream.restype = ctypes.c_size_t
        lib.ZSTD_DCtx_setParameter.argtypes = [
            ctypes.c_void_p,
            ctypes.c_int,
            ctypes.c_int,
        ]
        lib.ZSTD_DCtx_setParameter.restype = ctypes.c_size_t
        lib.ZSTD_isError.argtypes = [ctypes.c_size_t]
        lib.ZSTD_isError.restype = ctypes.c_uint
    except (OSError, AttributeError):
        return None
    return lib, Buffer, ctypes


def _decompress_archive_prefix(
    handle,
    stream,
    native,
    maximum_bytes: int,
    deadline: float,
    indexed: _IndexedArchiveReader,
    on_line,
) -> tuple[str, int]:
    lib, buffer_type, ctypes = native
    block_size = 1024 * 1024
    compressed = bytearray(256 * 1024)
    decoded = bytearray(block_size)
    in_buffer = buffer_type(
        ctypes.addressof(ctypes.c_char.from_buffer(compressed)), 0, 0
    )
    out_buffer = buffer_type(ctypes.addressof(ctypes.c_char.from_buffer(decoded)), 0, 0)
    view = memoryview(decoded)
    count = 0
    while count < maximum_bytes:
        if time.monotonic() >= deadline:
            return "time_limit", count
        if in_buffer.position == in_buffer.size:
            try:
                in_buffer.size = handle.readinto(compressed)
            except OSError:
                return "read_error", count
            in_buffer.position = 0
        before = in_buffer.position
        out_buffer.size = min(block_size, maximum_bytes - count)
        out_buffer.position = 0
        result = lib.ZSTD_decompressStream(
            stream, ctypes.byref(out_buffer), ctypes.byref(in_buffer)
        )
        written = out_buffer.position
        count_before = count
        count += written
        if lib.ZSTD_isError(result):
            return "invalid_compressed_stream", count
        if not written and before == in_buffer.position:
            return "incomplete_stream", count
        if indexed.consume(view[:written], count_before, on_line):
            return ("matched" if time.monotonic() < deadline else "time_limit"), count
    return "byte_limit", count


def _native_archive_prefix(
    path: Path,
    identity: Mapping[str, int],
    maximum_bytes: int,
    deadline: float,
    indexed: _IndexedArchiveReader,
    on_line,
) -> tuple[str, int] | None:
    """Decode an HMAC-bound prefix, falling back to the CLI if unavailable."""
    native = _native_zstd_stream()
    if native is None:
        return None
    lib, _, _ = native
    stream = lib.ZSTD_createDStream()
    if stream is None:
        return None
    decoded = 0
    try:
        if lib.ZSTD_isError(lib.ZSTD_initDStream(stream)):
            return None
        # ZSTD_d_windowLogMax is parameter 100. Cap a reader's decoded
        # window at 32 MiB and retain the CLI for larger legacy frames.
        if lib.ZSTD_isError(lib.ZSTD_DCtx_setParameter(stream, 100, 25)):
            return None
        flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
        with os.fdopen(os.open(path, flags), "rb", buffering=0) as handle:
            observed = os.fstat(handle.fileno())
            if (
                not stat.S_ISREG(observed.st_mode)
                or _stat_identity(observed) != identity
            ):
                return "source_changed", 0
            status, decoded = _decompress_archive_prefix(
                handle,
                stream,
                native,
                maximum_bytes,
                deadline,
                indexed,
                on_line,
            )
            if _stat_identity(os.fstat(handle.fileno())) != identity:
                status = "source_changed"
            if status == "invalid_compressed_stream" and decoded == 0:
                return None
            return status, decoded
    except OSError:
        return "read_error", decoded
    finally:
        lib.ZSTD_freeDStream(stream)


def _codex_zstd_metadata(
    path: Path,
    repo: Path,
    maximum_scan_bytes: int,
    maximum_line_bytes: int,
    read_stats: dict[str, int] | None = None,
    timeout_seconds: float = ZSTD_METADATA_TIMEOUT_SECONDS,
) -> tuple[dict[str, Any] | None, str]:
    try:
        identity = _source_identity(path)
    except (OSError, ConversationInsightError):
        return None, "unavailable"
    match: dict[str, Any] | None = None
    match_line: int | None = None
    foreign_seen = False
    malformed_seen = False

    def inspect_line(raw_line: bytes, line_number: int) -> bool:
        nonlocal match, match_line, foreign_seen, malformed_seen
        try:
            record = json.loads(raw_line)
        except (UnicodeDecodeError, ValueError, RecursionError):
            return False
        observed, metadata = _codex_workspace_record(
            record, path, repo, line_number, raw_line, identity
        )
        if observed:
            foreign_seen |= metadata is None
            if metadata is not None:
                try:
                    metadata["conversation_id"] = _identity_value(
                        metadata["conversation_id"], "conversation_id"
                    )
                except (ConversationInsightError, UnicodeEncodeError):
                    malformed_seen = True
                    return True
                match = metadata
                match_line = line_number
            return True
        return False

    result = _zstd_scan_lines(
        path,
        expected_identity=identity,
        maximum_bytes=maximum_scan_bytes,
        maximum_line_bytes=maximum_line_bytes,
        maximum_lines=4096,
        timeout_seconds=min(ZSTD_METADATA_TIMEOUT_SECONDS, timeout_seconds),
        on_line=inspect_line,
        read_chunk_bytes=ZSTD_METADATA_READ_CHUNK_BYTES,
    )
    if read_stats is not None:
        read_stats["metadata_bytes_read"] += int(result["bytes_read"])
        read_stats["compressed_metadata_bytes_read"] += int(result["bytes_read"])
    try:
        current_identity = _source_identity(path)
    except (OSError, ConversationInsightError) as exc:
        raise _UnstableConversationSource(
            "Codex compressed metadata changed during read"
        ) from exc
    if current_identity != identity:
        raise _UnstableConversationSource(
            "Codex compressed metadata changed during read"
        )
    return _compressed_metadata_outcome(
        match, match_line, result, malformed_seen, foreign_seen
    )


def _compressed_metadata_outcome(
    match, match_line, result, malformed_seen, foreign_seen
):
    if (
        match is not None
        and match_line is not None
        and result.get("first_oversized_line") is not None
        and int(result["first_oversized_line"]) < match_line
    ):
        return None, "ambiguous_metadata_prefix"
    if match is not None:
        return match, "matched"
    if malformed_seen:
        return None, "invalid_metadata"
    if foreign_seen:
        return None, "foreign_workspace"
    return None, str(result["status"])


DISCOVERY_METADATA_KEYS = {
    "client",
    "conversation_id",
    "format",
    "source_path",
    "metadata_path",
    "source_bytes",
    "modified_at",
    "workspace_evidence",
    "content_available",
    "metadata_identity",
    "workspace_proof_sha256",
    "source_origin",
    "parent_conversation_id",
}
DISCOVERY_CLASSIFICATIONS = {
    "matched",
    "foreign_workspace",
    "unmatched",
    "invalid_metadata",
    "ambiguous_metadata_prefix",
}
HEX64_PATTERN = re.compile(r"^[0-9a-f]{64}$")


def _initial_codex_scan_stats(root: Path, archive_root: Path) -> dict[str, int | bool]:
    return {
        "root_present": (root.is_dir() and not root.is_symlink())
        or (archive_root.is_dir() and not archive_root.is_symlink()),
        "files_examined": 0,
        "workspace_matches": 0,
        "foreign_workspace_sources": 0,
        "unreadable_or_invalid": 0,
        "metadata_bytes_read": 0,
        "compressed_metadata_bytes_read": 0,
        "compressed_sources_examined": 0,
        "compressed_sources_omitted": 0,
        "compressed_sources_incomplete": 0,
        "compressed_source_timeouts": 0,
        "compressed_sources_skipped_time_budget": 0,
        "duplicate_conversations_omitted": 0,
        "metadata_retries": 0,
        "unstable_sources_omitted": 0,
        "discovery_index_hits": 0,
        "discovery_index_misses": 0,
        "discovery_index_written": False,
    }


def _discovery_index_paths(
    repo: Path,
    root: Path,
    archive_root: Path,
    limits: Mapping[str, Any],
) -> tuple[Path, Path, dict[str, Any]]:
    directory = _guard_repository_path(
        repo, repo / ".agents/working", "conversation discovery index"
    )
    index_path = _guard_repository_path(
        repo,
        directory / "conversation-discovery-v1.json",
        "conversation discovery index",
    )
    lock_path = _guard_repository_path(
        repo,
        directory / "conversation-discovery.lock",
        "conversation discovery lock",
    )
    header = {
        "schema_version": DISCOVERY_INDEX_SCHEMA_VERSION,
        "parser_version": DISCOVERY_INDEX_PARSER_VERSION,
        "repo_scope": str(repo),
        "roots": {
            "codex_sessions": str(root),
            "codex_archived_sessions": str(archive_root),
        },
        "maximum_metadata_scan_bytes": int(limits["maximum_metadata_scan_bytes"]),
        "maximum_line_bytes": int(limits["maximum_line_bytes"]),
    }
    return index_path, lock_path, header


def _raw_head_sha256(path: Path | str, expected_identity: Mapping[str, int]) -> str:
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0)
    fd = os.open(path, flags)
    try:
        observed = os.fstat(fd)
        if (
            not stat.S_ISREG(observed.st_mode)
            or _stat_identity(observed) != expected_identity
        ):
            raise _UnstableConversationSource(
                "conversation source metadata changed during head hash"
            )
        target = min(DISCOVERY_HEAD_HASH_BYTES, int(expected_identity["size"]))
        digest = hashlib.sha256()
        remaining = target
        while remaining > 0:
            chunk = os.read(fd, min(65536, remaining))
            if not chunk:
                break
            digest.update(chunk)
            remaining -= len(chunk)
    finally:
        os.close(fd)
    if remaining != 0:
        raise _UnstableConversationSource(
            "conversation source truncated during head hash"
        )
    return digest.hexdigest()


def _discovery_metadata_valid(
    metadata: Any, path_key: str, identity: Mapping[str, int]
) -> bool:
    if not isinstance(metadata, dict):
        return False
    if not set(metadata) <= DISCOVERY_METADATA_KEYS:
        return False
    return (
        metadata.get("client") == "codex"
        and metadata.get("source_path") == path_key
        and metadata.get("metadata_path") == path_key
        and metadata.get("content_available") is True
        and metadata.get("metadata_identity") == identity
        and isinstance(metadata.get("conversation_id"), str)
        and isinstance(metadata.get("modified_at"), str)
        and isinstance(metadata.get("workspace_proof_sha256"), str)
        and bool(HEX64_PATTERN.fullmatch(metadata["workspace_proof_sha256"]))
    )


def _discovery_entry_valid(entry: Any, path_key: str) -> bool:
    if not isinstance(entry, dict):
        return False
    allowed = {"identity", "head_sha256", "classification", "compressed", "metadata"}
    if not set(entry) <= allowed:
        return False
    identity = entry.get("identity")
    head = entry.get("head_sha256")
    classification = entry.get("classification")
    if (
        not _catalogue_identity_valid(identity)
        or not isinstance(head, str)
        or not HEX64_PATTERN.fullmatch(head)
        or not isinstance(entry.get("compressed"), bool)
        or classification not in DISCOVERY_CLASSIFICATIONS
    ):
        return False
    if classification == "matched":
        return _discovery_metadata_valid(entry.get("metadata"), path_key, identity)
    return "metadata" not in entry


def _read_discovery_index(path: Path) -> bytes | None:
    if path.is_symlink():
        raise ConversationInsightError(
            "conversation discovery index must be a regular file"
        )
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)
    try:
        fd = os.open(path, flags)
    except FileNotFoundError:
        return None
    with os.fdopen(fd, "rb") as handle:
        before = os.fstat(handle.fileno())
        if not stat.S_ISREG(before.st_mode):
            raise ConversationInsightError(
                "conversation discovery index must be a regular file"
            )
        if (
            handle.read(len(DISCOVERY_INDEX_OWNERSHIP_HEADER))
            != DISCOVERY_INDEX_OWNERSHIP_HEADER
        ):
            raise ConversationInsightError(
                "unowned conversation discovery index collision was refused"
            )
        if before.st_size > DISCOVERY_INDEX_MAXIMUM_BYTES:
            raise ConversationInsightError(
                "conversation discovery index byte limit exceeded"
            )
        handle.seek(0)
        raw = handle.read(DISCOVERY_INDEX_MAXIMUM_BYTES + 1)
        after = os.fstat(handle.fileno())
        if len(raw) != before.st_size or _stat_identity(before) != _stat_identity(
            after
        ):
            raise ConversationInsightError(
                "conversation discovery index changed during read"
            )
    return raw


def _load_discovery_index(
    path: Path, header: Mapping[str, Any]
) -> tuple[dict[str, Any], dict[str, Any], bool, str | None]:
    raw = _read_discovery_index(path)
    if raw is None:
        return {}, {}, False, None
    if not raw.startswith(DISCOVERY_INDEX_OWNERSHIP_HEADER):
        raise ConversationInsightError(
            "conversation discovery index ownership changed during read"
        )
    expected_sha256 = _sha256(raw)
    try:
        state = json.loads(raw)
    except (UnicodeDecodeError, json.JSONDecodeError):
        return {}, {}, True, expected_sha256
    if not isinstance(state, dict) or any(
        state.get(key) != value for key, value in header.items()
    ):
        return {}, {}, True, expected_sha256
    entries = state.get("entries")
    if not isinstance(entries, dict) or len(entries) > DISCOVERY_INDEX_MAXIMUM_ENTRIES:
        return {}, {}, True, expected_sha256
    directories = state.get("directory_listings", {})
    if (
        not isinstance(directories, dict)
        or len(directories) > DISCOVERY_DIRECTORY_MAXIMUM_ROWS
    ):
        directories = {}
    return entries, directories, False, expected_sha256


def _discovery_name_matches(name: str, kind: str) -> bool:
    if kind == "rollout":
        return name.startswith("rollout-") and name.endswith((".jsonl", ".jsonl.zst"))
    if kind == "antigravity":
        return name.endswith((".db", ".pb"))
    return name not in {"", ".", ".."}


class _DiscoveryDirectories:
    """Memoize names only. A matching entry still needs fresh leaf metadata."""

    def __init__(self, previous: Mapping[str, Any]):
        self.previous = previous
        self.current: dict[str, Any] = {}
        self.mounts = _discovery_mount_points(_local_mount_table())
        self.mount_cache: dict[str, int | None] = {}
        self.hits = 0
        self.scans = 0
        self.remaining_names = DISCOVERY_DIRECTORY_MAXIMUM_NAMES
        self.remaining_bytes = DISCOVERY_DIRECTORY_MAXIMUM_BYTES
        self.now = time.time_ns()

    def _mount_device(self, directory: str) -> int | None:
        scope = directory
        while scope not in self.mounts and scope not in self.mount_cache:
            parent = os.path.dirname(scope)
            if parent == scope:
                break
            scope = parent
        device = self.mounts.get(scope, self.mount_cache.get(scope))
        self.mount_cache[directory] = device
        return device

    def _identity(self, directory: str, info: os.stat_result) -> list[int] | None:
        if (
            not self.mounts
            or self.now - max(info.st_mtime_ns, info.st_ctime_ns)
            < DISCOVERY_REUSE_SETTLE_NS
            or self._mount_device(directory) != info.st_dev
        ):
            return None
        return [info.st_dev, info.st_ino, info.st_mtime_ns, info.st_ctime_ns]

    def _valid_names(self, names: Any, kind: str) -> bool:
        return (
            isinstance(names, list)
            and len(names) <= self.remaining_names
            and all(
                isinstance(name, str)
                and 0 < len(name) <= 255
                and "/" not in name
                and "\0" not in name
                and _discovery_name_matches(name, kind)
                for name in names
            )
        )

    def _remember(self, key: str, identity: list[int], names: list[str]) -> None:
        if (
            len(self.current) >= DISCOVERY_DIRECTORY_MAXIMUM_ROWS
            or len(names) > self.remaining_names
        ):
            return
        try:
            # Conservative UTF-8/JSON bound for names, key, stamps and indentation.
            name_bytes = sum(len(name.encode("utf-8")) for name in names)
            estimated = (
                160 + 12 * len(names) + 6 * (len(key.encode("utf-8")) + name_bytes)
            )
        except UnicodeEncodeError:
            return
        if estimated <= self.remaining_bytes:
            self.current[key] = {"identity": identity, "names": names}
            self.remaining_names -= len(names)
            self.remaining_bytes -= estimated

    def names(
        self, directory: str, kind: str, *, require_stable_ext4: bool = False
    ) -> list[str] | None:
        before = os.lstat(directory)
        if not stat.S_ISDIR(before.st_mode):
            return None
        key = f"{kind}:{directory}"
        identity = self._identity(directory, before)
        if require_stable_ext4 and identity is None:
            return None
        previous = self.previous.get(key)
        if (
            identity is not None
            and isinstance(previous, dict)
            and previous.get("identity") == identity
            and self._valid_names(previous.get("names"), kind)
        ):
            names = previous["names"]
            self._remember(key, identity, names)
            self.hits += 1
            return names
        self.scans += 1
        maximum_entries = self.remaining_names if require_stable_ext4 else None
        names, stable = _enumerate_discovery_names(
            directory, kind, before, maximum_entries
        )
        if names is None or (require_stable_ext4 and not stable):
            return None
        if identity is not None and stable:
            self._remember(key, identity, sorted(names))
        return names


def _scan_discovery_names(directory, kind, maximum_entries):
    directories = kind == "directory"
    names = []
    with os.scandir(directory) as scan:
        for index, entry in enumerate(scan):
            if maximum_entries is not None and index >= maximum_entries:
                return None
            if _discovery_name_matches(entry.name, kind) and (
                not directories or entry.is_dir(follow_symlinks=False)
            ):
                names.append(entry.name)
    return names


def _enumerate_discovery_names(directory, kind, before, maximum_entries):
    # Keep the enumeration on the same inode even if the final name changes.
    if os.scandir not in os.supports_fd or not hasattr(os, "O_NOFOLLOW"):
        return _scan_discovery_names(directory, kind, maximum_entries), False
    flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
    fd = os.open(directory, flags)
    try:
        if _stat_identity(os.fstat(fd)) != _stat_identity(before):
            return [], False
        names = _scan_discovery_names(fd, kind, maximum_entries)
        stable = _stat_identity(os.fstat(fd)) == _stat_identity(before)
        return names, stable
    finally:
        os.close(fd)


def _codex_candidate_paths(
    root: str,
    levels: int,
    directories: _DiscoveryDirectories,
    stats: dict[str, int | bool],
) -> Iterator[str]:
    try:
        names = directories.names(root, "directory" if levels else "rollout")
    except FileNotFoundError:
        return
    except OSError:
        stats["unreadable_or_invalid"] = int(stats["unreadable_or_invalid"]) + 1
        return
    for name in names or ():
        path = os.path.join(root, name)
        if levels:
            yield from _codex_candidate_paths(path, levels - 1, directories, stats)
        else:
            yield path


def _collect_codex_candidates(
    root: Path,
    archive_root: Path,
    stats: dict[str, int | bool],
    directories: _DiscoveryDirectories,
) -> list[tuple[int, float, str, bool, dict[str, int]]]:
    candidates: list[tuple[int, float, str, bool, dict[str, int]]] = []
    for source_root, priority, levels in ((root, 0, 3), (archive_root, 1, 0)):
        for path in _codex_candidate_paths(
            os.fspath(source_root), levels, directories, stats
        ):
            try:
                observed = os.lstat(path)
                if not stat.S_ISREG(observed.st_mode):
                    continue
                candidates.append(
                    (
                        priority,
                        observed.st_mtime,
                        path,
                        path.endswith(".jsonl.zst"),
                        _stat_identity(observed),
                    )
                )
            except OSError:
                stats["unreadable_or_invalid"] = int(stats["unreadable_or_invalid"]) + 1
    candidates.sort(key=lambda item: (item[3], item[0], -item[1], item[2]))
    return candidates


def _lookup_cached_discovery(
    entry: Any,
    path: str,
    identity: Mapping[str, int],
    compressed: bool,
    now_ns: int,
) -> tuple[bool, dict[str, Any] | None, str]:
    if not _discovery_entry_valid(entry, path):
        return False, None, "miss"
    if entry["compressed"] != compressed or entry["identity"] != identity:
        return False, None, "miss"
    newest_ns = max(int(identity["mtime_ns"]), int(identity["ctime_ns"]))
    if abs(now_ns - newest_ns) < DISCOVERY_REUSE_SETTLE_NS:
        try:
            if _raw_head_sha256(path, identity) != entry["head_sha256"]:
                return False, None, "miss"
        except (_UnstableConversationSource, OSError):
            return False, None, "miss"
    classification = str(entry["classification"])
    metadata = dict(entry["metadata"]) if classification == "matched" else None
    return True, metadata, classification


def _scan_codex_candidate_miss(
    path: Path,
    repo: Path,
    compressed: bool,
    limits: Mapping[str, Any],
    stats: dict[str, int | bool],
    compressed_deadline: float,
) -> tuple[dict[str, Any] | None, str, dict[str, Any] | None]:
    metadata: dict[str, Any] | None = None
    status = "unstable"
    for attempt in range(2):
        try:
            if compressed:
                remaining_bytes = ZSTD_METADATA_TOTAL_BYTES - int(
                    stats["compressed_metadata_bytes_read"]
                )
                remaining_time = compressed_deadline - time.monotonic()
                if remaining_bytes <= 0 or remaining_time <= 0:
                    stats["compressed_sources_skipped_time_budget"] = (
                        int(stats["compressed_sources_skipped_time_budget"]) + 1
                    )
                    return None, "time_budget", None
                metadata, status = _codex_zstd_metadata(
                    path,
                    repo,
                    min(int(limits["maximum_metadata_scan_bytes"]), remaining_bytes),
                    int(limits["maximum_line_bytes"]),
                    stats,
                    timeout_seconds=remaining_time,
                )
            else:
                metadata = _codex_metadata(
                    path,
                    repo,
                    int(limits["maximum_metadata_scan_bytes"]),
                    int(limits["maximum_line_bytes"]),
                    stats,
                )
                status = "matched" if metadata else "unmatched"
            break
        except _UnstableConversationSource:
            if attempt == 0:
                stats["metadata_retries"] = int(stats["metadata_retries"]) + 1
                continue
            stats["unstable_sources_omitted"] = (
                int(stats["unstable_sources_omitted"]) + 1
            )
            return None, "unstable", None
    if status not in DISCOVERY_CLASSIFICATIONS:
        return metadata, status, None
    try:
        identity = (
            dict(metadata["metadata_identity"])
            if metadata is not None
            else _source_identity(path)
        )
        head_sha256 = _raw_head_sha256(path, identity)
    except (_UnstableConversationSource, OSError, ConversationInsightError):
        return metadata, status, None
    cached_record: dict[str, Any] = {
        "identity": identity,
        "head_sha256": head_sha256,
        "classification": status,
        "compressed": compressed,
    }
    if status == "matched" and metadata is not None:
        cached_record["metadata"] = metadata
    return metadata, status, cached_record


def _record_codex_outcome(
    metadata: dict[str, Any] | None,
    status: str,
    compressed: bool,
    root_priority: int,
    stats: dict[str, int | bool],
    by_conversation: dict[str, tuple[int, bool, dict[str, Any]]],
) -> None:
    if metadata is None:
        if not compressed:
            return
        if status == "foreign_workspace":
            stats["foreign_workspace_sources"] = (
                int(stats["foreign_workspace_sources"]) + 1
            )
            return
        stats["compressed_sources_omitted"] = (
            int(stats["compressed_sources_omitted"]) + 1
        )
        stats["compressed_sources_incomplete"] = (
            int(stats["compressed_sources_incomplete"]) + 1
        )
        stats["unreadable_or_invalid"] = int(stats["unreadable_or_invalid"]) + 1
        if status == "time_limit":
            stats["compressed_source_timeouts"] = (
                int(stats["compressed_source_timeouts"]) + 1
            )
        return
    stats["workspace_matches"] = int(stats["workspace_matches"]) + 1
    key = str(metadata["conversation_id"])
    preference = (root_priority, compressed)
    previous = by_conversation.get(key)
    if previous is None:
        by_conversation[key] = (*preference, metadata)
        return
    stats["duplicate_conversations_omitted"] = (
        int(stats["duplicate_conversations_omitted"]) + 1
    )
    if preference < previous[:2]:
        by_conversation[key] = (*preference, metadata)


def _persist_discovery_index(
    index_path: Path,
    lock_path: Path,
    header: Mapping[str, Any],
    active_keys: set[str],
    new_entries: Mapping[str, dict[str, Any]],
    directory_listings: Mapping[str, Any],
) -> bool:
    with _transaction_lock(
        lock_path,
        wait_seconds=CACHE_LOCK_WAIT_SECONDS,
        reclaim_dead_generated=True,
    ):
        latest, _, invalid, expected_sha256 = _load_discovery_index(index_path, header)
        merged = (
            {
                key: value
                for key, value in latest.items()
                if key in active_keys and _discovery_entry_valid(value, key)
            }
            if not invalid
            else {}
        )
        merged.update(new_entries)
        if (
            not merged
            and not directory_listings
            and not invalid
            and expected_sha256 is None
        ):
            return False
        if len(merged) > DISCOVERY_INDEX_MAXIMUM_ENTRIES:
            keys = sorted(merged)[:DISCOVERY_INDEX_MAXIMUM_ENTRIES]
            merged = {key: merged[key] for key in keys}
        state = {**header, "entries": merged}
        # Directory lists are an optimization. Retain the existing metadata
        # catalogue when the optional listings cannot fit within both caps.
        if (
            directory_listings
            and len(_document_bytes(directory_listings))
            <= DISCOVERY_DIRECTORY_MAXIMUM_BYTES
        ):
            state["directory_listings"] = directory_listings
        encoded = DISCOVERY_INDEX_OWNERSHIP_HEADER + _document_bytes(state)[1:]
        if (
            len(encoded) > DISCOVERY_INDEX_MAXIMUM_BYTES
            and "directory_listings" in state
        ):
            del state["directory_listings"]
            encoded = DISCOVERY_INDEX_OWNERSHIP_HEADER + _document_bytes(state)[1:]
        if len(encoded) > DISCOVERY_INDEX_MAXIMUM_BYTES:
            raise ConversationInsightError(
                "conversation discovery index byte limit exceeded"
            )
        if expected_sha256 is None:
            _atomic_create(index_path, encoded)
            return True
        if _sha256(encoded) == expected_sha256:
            return False
        if (
            _hash_regular_file(index_path, "conversation discovery index")
            != expected_sha256
        ):
            raise ConversationInsightError(
                "conversation discovery index drift was refused"
            )
        _atomic_write(index_path, encoded)
        return True


def _discover_codex_sources(
    repo: Path,
    root: Path,
    archive_root: Path,
    sampling: Mapping[str, Any],
    cached_entries: Mapping[str, Any],
    directories: _DiscoveryDirectories,
) -> tuple[list[dict[str, Any]], dict[str, int | bool], set[str], dict[str, Any]]:
    stats = _initial_codex_scan_stats(root, archive_root)
    limits = sampling["limits"]
    if not stats["root_present"]:
        return [], stats, set(cached_entries), {}
    candidates = _collect_codex_candidates(root, archive_root, stats, directories)
    active_keys = {item[2] for item in candidates}
    sources_by_conversation: dict[str, tuple[int, bool, dict[str, Any]]] = {}
    new_entries: dict[str, dict[str, Any]] = {}
    now_ns = time.time_ns()
    compressed_deadline: float | None = None
    for root_priority, _modified, path, compressed, identity in candidates:
        stats["files_examined"] = int(stats["files_examined"]) + 1
        if compressed:
            stats["compressed_sources_examined"] = (
                int(stats["compressed_sources_examined"]) + 1
            )
            if compressed_deadline is None:
                compressed_deadline = time.monotonic() + ZSTD_METADATA_TOTAL_SECONDS
        hit, metadata, status = _lookup_cached_discovery(
            cached_entries.get(path), path, identity, compressed, now_ns
        )
        if hit:
            stats["discovery_index_hits"] = int(stats["discovery_index_hits"]) + 1
        else:
            stats["discovery_index_misses"] = int(stats["discovery_index_misses"]) + 1
            metadata, status, record = _scan_codex_candidate_miss(
                Path(path),
                repo,
                compressed,
                limits,
                stats,
                compressed_deadline if compressed_deadline is not None else 0.0,
            )
            if record is not None:
                new_entries[path] = record
        _record_codex_outcome(
            metadata,
            status,
            compressed,
            root_priority,
            stats,
            sources_by_conversation,
        )
    sources = [item[2] for item in sources_by_conversation.values()]
    sources.sort(
        key=lambda item: (str(item["modified_at"]), item["source_path"]),
        reverse=True,
    )
    return sources, stats, active_keys, new_entries


def _file_uri_paths(blob: bytes) -> list[Path]:
    paths: list[Path] = []
    for match in FILE_URI_PATTERN.finditer(blob):
        try:
            uri = match.group(0).decode("utf-8")
            parsed = urlparse(uri)
            candidate = Path(unquote(parsed.path)).resolve(strict=False)
        except (OSError, UnicodeDecodeError, ValueError):
            continue
        if candidate not in paths:
            paths.append(candidate)
    return paths


def _antigravity_metadata_matches(
    path: Path,
    repo: Path,
    maximum_scan_bytes: int,
    read_stats: dict[str, int] | None = None,
) -> bool | None:
    try:
        connection = sqlite3.connect(f"{path.as_uri()}?mode=ro&immutable=1", uri=True)
        try:
            scanned = 0
            for row in connection.execute("SELECT data FROM trajectory_metadata_blob"):
                if not row or not isinstance(row[0], bytes):
                    continue
                scanned += len(row[0])
                if read_stats is not None:
                    read_stats["metadata_bytes_read"] += len(row[0])
                if scanned > maximum_scan_bytes:
                    return False
                if repo in _file_uri_paths(row[0]):
                    return True
        finally:
            connection.close()
    except (OSError, sqlite3.Error):
        return None
    return False


def _antigravity_transcript(root: str, conversation_id: str):
    log_root = os.path.join(root, "brain", conversation_id, ".system_generated", "logs")
    for name in ("transcript_full.jsonl", "transcript.jsonl"):
        candidate = os.path.join(log_root, name)
        try:
            if stat.S_ISREG(os.lstat(candidate).st_mode):
                return candidate, _source_stat(Path(candidate))
        except (FileNotFoundError, NotADirectoryError):
            continue
    return None


def _discovery_brain_sessions(root, directories):
    try:
        names = directories.names(
            os.fspath(root / "brain"), "directory", require_stable_ext4=True
        )
    except OSError:
        return None
    return set(names) if names is not None else None


def _antigravity_workspace_proof(
    repo,
    path,
    observed,
    identity,
    directories,
    maximum_scan_bytes,
    cached,
    stats,
):
    stat_reusable = (
        observed.st_ctime_ns % 1_000_000_000 != 0
        and directories._identity(path, observed) is not None
    )
    if (
        stat_reusable
        and isinstance(cached, list)
        and len(cached) == 2
        and cached[0] == identity
        and type(cached[1]) is bool
    ):
        stats["metadata_cache_hits"] += 1
        return cached[1], cached
    metadata_path = Path(path)
    if _source_identity(metadata_path) != identity:
        raise ConversationInsightError("Antigravity metadata changed before read")
    matched = _antigravity_metadata_matches(
        metadata_path, repo, maximum_scan_bytes, stats
    )
    if matched is not None and _source_identity(metadata_path) != identity:
        raise ConversationInsightError("Antigravity metadata changed during read")
    return matched, [
        identity,
        matched,
    ] if stat_reusable and matched is not None else None


def _count_legacy_antigravity_sources(directory, names):
    count = 0
    for name in names:
        if name.endswith(".pb"):
            try:
                count += stat.S_ISREG(os.lstat(os.path.join(directory, name)).st_mode)
            except FileNotFoundError:
                continue
    return count


def _discover_antigravity_sources(
    repo: Path,
    root: Path,
    sampling: Mapping[str, Any],
    directories: _DiscoveryDirectories,
) -> tuple[list[dict[str, Any]], dict[str, int | bool]]:
    conversation_root = root / "conversations"
    stats: dict[str, int | bool] = {
        "root_present": conversation_root.is_dir()
        and not conversation_root.is_symlink(),
        "files_examined": 0,
        "workspace_matches": 0,
        "missing_transcripts": 0,
        "legacy_protobuf_skipped": 0,
        "metadata_bytes_read": 0,
    }
    if not stats["root_present"]:
        return [], stats
    maximum_scan_bytes = int(sampling["limits"]["maximum_metadata_scan_bytes"])
    sources: list[dict[str, Any]] = []
    try:
        names = directories.names(os.fspath(conversation_root), "antigravity") or ()
    except OSError:
        return [], stats
    brain_sessions = _discovery_brain_sessions(root, directories)
    root_name = os.fspath(root)
    conversation_dir = os.fspath(conversation_root)
    metadata_names = sorted(name for name in names if name.endswith(".db"))
    memo = (
        _SealedSamplerMemo(
            repo, "antigravity-workspaces", [root_name, maximum_scan_bytes]
        )
        if metadata_names
        else None
    )
    cached = memo.read() if memo is not None else {}
    current = {}
    stats["metadata_cache_hits"] = 0
    for name in metadata_names:
        path = os.path.join(conversation_dir, name)
        try:
            observed = os.lstat(path)
        except FileNotFoundError:
            continue
        if not stat.S_ISREG(observed.st_mode):
            continue
        metadata_identity = _stat_identity(observed)
        stats["files_examined"] = int(stats["files_examined"]) + 1
        matched, proof = _antigravity_workspace_proof(
            repo,
            path,
            observed,
            metadata_identity,
            directories,
            maximum_scan_bytes,
            cached.get(name),
            stats,
        )
        if proof is not None:
            current[name] = proof
        if not matched:
            continue
        stats["workspace_matches"] = int(stats["workspace_matches"]) + 1
        conversation_id = name[:-3] or name
        transcript = (
            _antigravity_transcript(root_name, conversation_id)
            if brain_sessions is None or conversation_id in brain_sessions
            else None
        )
        if transcript is None:
            stats["missing_transcripts"] = int(stats["missing_transcripts"]) + 1
            continue
        transcript_path, transcript_stat = transcript
        sources.append(
            {
                "client": "antigravity",
                "conversation_id": conversation_id,
                "format": "antigravity_transcript_jsonl_v1",
                "source_path": transcript_path,
                "metadata_path": path,
                "source_bytes": transcript_stat.st_size,
                "modified_at": max(
                    _timestamp(datetime.fromtimestamp(observed.st_mtime, timezone.utc)),
                    _timestamp(
                        datetime.fromtimestamp(transcript_stat.st_mtime, timezone.utc)
                    ),
                ),
                "workspace_evidence": "trajectory_metadata_blob.file_uri",
                "content_available": True,
                "metadata_identity": metadata_identity,
            }
        )
    stats["legacy_protobuf_skipped"] = _count_legacy_antigravity_sources(
        conversation_dir, names
    )
    if memo is not None and current != cached:
        memo.write(current)
    return sources, stats


def _discover_indexed_sources(
    repo, codex_root, archive_root, antigravity_root, sampling
):
    index_path, lock_path, header = _discovery_index_paths(
        repo, codex_root, archive_root, sampling["limits"]
    )
    cached, listings, invalid, _ = _load_discovery_index(index_path, header)
    directories = _DiscoveryDirectories(listings)
    codex, codex_stats, active, updated = _discover_codex_sources(
        repo, codex_root, archive_root, sampling, cached, directories
    )
    codex_stats["directory_listing_hits"] = directories.hits
    codex_stats["directory_listing_scans"] = directories.scans
    antigravity, antigravity_stats = _discover_antigravity_sources(
        repo, antigravity_root, sampling, directories
    )
    antigravity_stats["directory_listing_hits"] = (
        directories.hits - codex_stats["directory_listing_hits"]
    )
    antigravity_stats["directory_listing_scans"] = (
        directories.scans - codex_stats["directory_listing_scans"]
    )
    changed = (
        invalid or updated or (set(cached) - active) or directories.current != listings
    )
    if changed and os.environ.get("ANISGUARD_CONNECTED_SCOPE_READ_ONLY") != "1":
        codex_stats["discovery_index_written"] = _persist_discovery_index(
            index_path, lock_path, header, active, updated, directories.current
        )
    return codex, codex_stats, antigravity, antigravity_stats


def discover_conversations(
    repo_scope: str | os.PathLike[str],
    *,
    contract_path: Path | None = None,
    codex_sessions_root: str | os.PathLike[str] | None = None,
    codex_archived_sessions_root: str | os.PathLike[str] | None = None,
    antigravity_root: str | os.PathLike[str] | None = None,
    prefer_owner_history: bool = False,
) -> dict[str, Any]:
    """Discover usable client sources from exact workspace metadata only."""
    repo = _canonical_repository(repo_scope)
    sampling = load_conversation_sampling_policy(contract_path)
    roots = _conversation_input_roots(
        codex_sessions_root, codex_archived_sessions_root, antigravity_root
    )
    codex_sources, codex_stats, antigravity_sources, antigravity_stats = (
        _discover_indexed_sources(repo, *roots.values(), sampling)
    )
    sources = sorted(
        [*codex_sources, *antigravity_sources],
        key=lambda item: (str(item["modified_at"]), str(item["client"])),
        reverse=True,
    )
    maximum = int(sampling["limits"]["maximum_discovered_sources"])
    truncated = len(sources) > maximum
    if truncated:
        # Retain owner priority, per-client floors and age-stratified history.
        sources = _source_selection_order(
            sources,
            list(sampling["clients"]),
            int(sampling["limits"]["minimum_sources_per_available_client"]),
            maximum,
            prefer_owner_history=prefer_owner_history,
        )[:maximum]
    return {
        "success": True,
        "repo_scope": str(repo),
        "status": sampling["status"],
        "calibration": sampling["calibration"],
        "workspace_match": sampling["workspace_match"],
        "source_content_read": False,
        "original_sources_mutated": False,
        "source_count": len(sources),
        "source_count_by_client": {
            "codex": sum(item["client"] == "codex" for item in sources),
            "antigravity": sum(item["client"] == "antigravity" for item in sources),
        },
        "truncated": truncated,
        "roots": {name: str(path) for name, path in roots.items()},
        "scan": {"codex": codex_stats, "antigravity": antigravity_stats},
        "sources": sources,
    }


def _conversation_input_roots(
    codex_sessions_root, codex_archived_sessions_root, antigravity_root
):
    codex_root = _optional_directory(
        codex_sessions_root,
        Path.home() / ".codex" / "sessions",
        "Codex sessions root",
    )
    codex_archive_root = _optional_directory(
        codex_archived_sessions_root,
        (
            Path.home() / ".codex" / "archived_sessions"
            if codex_sessions_root is None
            else codex_root.parent / "archived_sessions"
        ),
        "Codex archived sessions root",
    )
    antigravity = _optional_directory(
        antigravity_root,
        Path.home() / ".gemini" / "antigravity",
        "Antigravity root",
    )
    return {
        "codex_sessions": codex_root,
        "codex_archived_sessions": codex_archive_root,
        "antigravity": antigravity,
    }


def _message_text(payload: Mapping[str, Any]) -> list[str]:
    content = payload.get("content")
    if not isinstance(content, list):
        return []
    values: list[str] = []
    for item in content:
        if not isinstance(item, Mapping):
            continue
        value = item.get("text")
        if not isinstance(value, str):
            value = item.get("input_text") or item.get("output_text")
        if not isinstance(value, str) or not value.strip():
            continue
        if value.lstrip().startswith(INJECTED_CONTEXT_PREFIXES):
            continue
        values.append(value)
    return values


def _strip_request_envelope(value: str) -> str:
    """Unwrap host-added <USER_REQUEST>/<ADDITIONAL_METADATA> wrappers."""
    text = value.strip()
    if text.startswith("<USER_REQUEST>"):
        inner, sep, _ = text[len("<USER_REQUEST>") :].partition("</USER_REQUEST>")
        if sep:
            return inner
    return text


def _normalized_text(value: str) -> str:
    text = value.replace("\r\n", "\n").replace("\r", "\n").strip()
    if "\t" in text or "  " in text:
        text = re.sub(r"[ \t]+", " ", text)
    if "\n\n\n" in text:
        text = re.sub(r"\n{3,}", "\n\n", text)
    return text


_PEM_BODY_LINE_RE = re.compile(r"^[A-Za-z0-9+/=]{16,}\s*$", re.MULTILINE)


def _redact_private_key_blocks(value: str) -> tuple[str, int]:
    private_parts: list[str] = []
    cursor = 0
    private_count = 0
    while match := PRIVATE_KEY_BEGIN_PATTERN.search(value, cursor):
        end = PRIVATE_KEY_END_PATTERN.search(value, match.end())
        if end is None:
            # Redact truncated/unclosed PEM private keys to EOF when followed by Base64 key body,
            # while remaining strictly O(N) on bare repeated headers with no key material.
            tail_probe = value[match.end() : match.end() + 512]
            if _PEM_BODY_LINE_RE.search(tail_probe):
                private_parts.extend(
                    (value[cursor : match.start()], "[redacted private key]")
                )
                private_count += 1
                cursor = len(value)
            break
        private_parts.extend((value[cursor : match.start()], "[redacted private key]"))
        private_count += 1
        cursor = end.end()
    if private_count:
        private_parts.append(value[cursor:])
        value = "".join(private_parts)
    return value, private_count


def _redact_sensitive(value: str) -> tuple[str, int]:
    redactions = 0

    def replace_value(match: re.Match[str]) -> str:
        nonlocal redactions
        redactions += 1
        return f"{match.group(1)}{match.group(2)}[redacted]"

    value = SENSITIVE_VALUE_PATTERN.sub(replace_value, value)
    value, private_count = _redact_private_key_blocks(value)
    guard_count = 0
    try:
        from anisguard.core import secret_guard

        guarded, hits = secret_guard.redact_secrets(value)
        if hits:
            value = guarded
            guard_count = len(hits)
    except ImportError:
        pass
    return value, redactions + private_count + guard_count


def _codex_message_payload(
    record: Mapping[str, Any],
) -> tuple[Mapping[str, Any], str] | None:
    if record.get("type") != "response_item":
        return None
    payload = record.get("payload")
    if not isinstance(payload, Mapping) or payload.get("type") != "message":
        return None
    role = payload.get("role")
    if role == "assistant" and payload.get("phase") != "final_answer":
        return None
    if role not in {"user", "assistant"}:
        return None
    return payload, role


def _codex_record_sections(
    record: Mapping[str, Any],
    source: Mapping[str, Any],
    line_number: int,
    current_turn: str | None = None,
) -> tuple[list[dict[str, Any]], bool]:
    message = _codex_message_payload(record)
    if message is None:
        return [], True
    payload, role = message
    turn_id = current_turn
    metadata = payload.get("internal_chat_message_metadata_passthrough")
    if isinstance(metadata, Mapping):
        turn_id = metadata.get("turn_id") or current_turn
    sections = []
    for part_index, text in enumerate(_message_text(payload)):
        normalized = _normalized_text(text)
        if normalized:
            sections.append(
                {
                    "client": "codex",
                    "conversation_id": source["conversation_id"],
                    "role": role,
                    "section_kind": (
                        "user_request" if role == "user" else "assistant_outcome"
                    ),
                    "timestamp": record.get("timestamp") or source["modified_at"],
                    "turn_id": turn_id,
                    "locator": f"response_item:line:{line_number}:part:{part_index}",
                    "source_path": source["source_path"],
                    "source_origin": source.get("source_origin", "unknown"),
                    "parent_conversation_id": source.get("parent_conversation_id"),
                    "attribution": (
                        "delegated_instruction"
                        if role == "user"
                        else "delegated_assistant_evidence"
                    )
                    if source.get("source_origin") == "delegated"
                    else (
                        "owner_statement" if role == "user" else "assistant_evidence"
                    ),
                    "text": normalized,
                }
            )
    return sections, False


def _antigravity_record_sections(
    record: Mapping[str, Any],
    source: Mapping[str, Any],
    line_number: int,
    current_turn: str | None,
) -> tuple[list[dict[str, Any]], str | None, bool]:
    record_type = record.get("type")
    text = record.get("content")
    if record_type == "USER_INPUT" and isinstance(text, str):
        if text.lstrip().startswith(INJECTED_CONTEXT_PREFIXES):
            return [], current_turn, True
        current_turn = f"step-{record.get('step_index', line_number)}"
        role = "user"
        section_kind = "user_request"
    elif record_type == "PLANNER_RESPONSE" and isinstance(text, str):
        role = "assistant"
        section_kind = "assistant_outcome"
    else:
        return [], current_turn, True
    normalized = _normalized_text(text)
    if not normalized:
        return [], current_turn, False
    return (
        [
            {
                "client": "antigravity",
                "conversation_id": source["conversation_id"],
                "role": role,
                "section_kind": section_kind,
                "timestamp": record.get("created_at") or source["modified_at"],
                "turn_id": current_turn,
                "locator": (
                    f"step:{record.get('step_index', line_number)}:line:{line_number}"
                ),
                "source_path": source["source_path"],
                "source_origin": "unknown",
                "attribution": "owner_statement"
                if role == "user"
                else "assistant_evidence",
                "text": normalized,
            }
        ],
        current_turn,
        False,
    )


def _record_sections(
    record: Mapping[str, Any],
    source: Mapping[str, Any],
    line_number: int,
    current_turn: str | None,
) -> tuple[list[dict[str, Any]], str | None, bool]:
    if source["client"] == "codex":
        if record.get("type") == "turn_context":
            payload = record.get("payload")
            turn_id = payload.get("turn_id") if isinstance(payload, Mapping) else None
            if isinstance(turn_id, str) and re.fullmatch(
                r"[A-Za-z0-9_./:-]{1,256}", turn_id
            ):
                current_turn = turn_id
        sections, excluded = _codex_record_sections(
            record, source, line_number, current_turn
        )
        return sections, current_turn, excluded
    return _antigravity_record_sections(record, source, line_number, current_turn)


def _query_terms(query: str) -> set[str]:
    lowered = query.casefold()
    terms = set(WORD_PATTERN.findall(lowered))
    # Keep stable identifiers and file stems, while also splitting paths and
    # hyphenated phrases so different wording can meet on a shared concept.
    if "." in lowered or "-" in lowered:
        terms.update(WORD_PART_PATTERN.findall(lowered))
    return terms - STOP_WORDS


def _relevance_terms(query: str) -> set[str]:
    without_paths = re.sub(r"(?:[A-Za-z]:[\\/]|/)[^\s,;]+", " ", query)
    return _query_terms(without_paths) - RELEVANCE_STOP_WORDS


def _owner_section(section: Mapping[str, Any]) -> bool:
    return section["role"] == "user" and section.get("source_origin") != "delegated"


def _head_tail_intent(normalized: str, maximum: int) -> str:
    head = maximum * 3 // 5
    tail = maximum - head - 3
    return f"{normalized[:head]}\n…\n{normalized[-tail:]}"


def _query_fragment_score(fragment: str, index: int, last_index: int) -> int:
    high_value_cues = (
        "do not",
        "don't",
        "must",
        "preserve",
        "current",
        "instead",
        "wrong",
        "stop",
        "without",
    )
    lowered = fragment.casefold()
    score = min(12, len(_query_terms(fragment)))
    if index in {0, last_index}:
        score += 100
    score += 16 * sum(cue in lowered for cue in high_value_cues)
    if "?" in fragment:
        score += 8
    if re.search(r"(?:^|\W)(?:t|r|n|s|x)\d{2,4}(?:\W|$)", lowered):
        score += 12
    if "/" in fragment or re.search(r"\.[a-z0-9]{1,8}(?:\W|$)", lowered):
        score += 8
    return score


def _select_query_fragments(fragments: list[str], maximum: int) -> dict[int, str]:
    last_index = len(fragments) - 1
    scored = [
        (_query_fragment_score(fragment, index, last_index), index, fragment)
        for index, fragment in enumerate(fragments)
    ]
    selected: dict[int, str] = {}
    budget = maximum - 3
    for _score, index, fragment in sorted(scored, reverse=True):
        separator = 1 if selected else 0
        if len(fragment) + separator <= budget:
            selected[index] = fragment
            budget -= len(fragment) + separator
    return selected


def _bounded_query_intent(query: str, maximum: int) -> tuple[str, bool]:
    """Reduce a large request without silently discarding its final constraint."""
    normalized = re.sub(r"[ \t]+", " ", query).strip()
    if len(normalized) <= maximum:
        return normalized, False

    fragments = [
        fragment.strip()
        for fragment in re.split(r"(?<=[.!?;])\s+|\n+", normalized)
        if fragment.strip()
    ]
    if len(fragments) <= 1:
        return _head_tail_intent(normalized, maximum), True

    selected = _select_query_fragments(fragments, maximum)
    if not selected:
        return _head_tail_intent(normalized, maximum), True
    intent = "\n".join(selected[index] for index in sorted(selected))
    if len(intent) > maximum:
        intent = intent[: maximum - 1] + "…"
    return intent, True


def _add_json_strings(value: Any, fragments: list[str]) -> None:
    if len(fragments) >= MAXIMUM_SEMANTIC_FRAGMENTS:
        return
    if isinstance(value, str):
        normalized = _normalized_text(value)
        if normalized:
            fragments.append(normalized[:8000])
        return
    if isinstance(value, Mapping):
        children = value.values()
    elif isinstance(value, list):
        children = value
    else:
        return
    for child in children:
        _add_json_strings(child, fragments)
        if len(fragments) >= MAXIMUM_SEMANTIC_FRAGMENTS:
            break


def _read_semantic_source(
    repo: Path, relative: str, remaining_bytes: int
) -> tuple[Path, int, str] | None:
    try:
        path = (
            state_path(repo, relative)
            if relative.startswith(".agents/")
            else repo / relative
        )
        resolved = path.resolve(strict=True)
        boundary = (
            storage_layout(repo).state_root if relative.startswith(".agents/") else repo
        )
        if (
            boundary not in resolved.parents
            or not resolved.is_file()
            or path.is_symlink()
        ):
            return None
        size = resolved.stat().st_size
        if size <= 0 or size > remaining_bytes:
            return None
        return resolved, size, resolved.read_text(encoding="utf-8")
    except (OSError, UnicodeError):
        return None


def _add_text_fragments(content: str, fragments: list[str]) -> None:
    for fragment in re.split(r"\n\s*\n|\n(?=#{1,6}\s)", content):
        normalized = _normalized_text(fragment)
        if normalized:
            fragments.append(normalized[:8000])
        if len(fragments) >= MAXIMUM_SEMANTIC_FRAGMENTS:
            break


def _semantic_source_records(repo: Path):
    """Read a small declared repository map; never scan the repository tree."""
    remaining_bytes = MAXIMUM_SEMANTIC_SOURCE_BYTES
    for relative in SEMANTIC_SOURCE_PATHS:
        if remaining_bytes <= 0:
            break
        source = _read_semantic_source(repo, relative, remaining_bytes)
        if source is None:
            continue
        resolved, size, content = source
        remaining_bytes -= size
        yield relative, resolved.suffix, content


def _semantic_fragments(records) -> tuple[list[str], list[str]]:
    fragments: list[str] = []
    sources: list[str] = []
    for relative, suffix, content in records:
        sources.append(relative)
        if suffix == ".json":
            try:
                _add_json_strings(json.loads(content), fragments)
            except json.JSONDecodeError:
                continue
        else:
            _add_text_fragments(content, fragments)
        if len(fragments) >= MAXIMUM_SEMANTIC_FRAGMENTS:
            break
    return fragments, sources


def _ledger_relationship_index(repo):
    path = repo / "capability_ledger.json"
    try:
        identity = _source_identity(path)
        if identity[
            "size"
        ] > MAXIMUM_SEMANTIC_SOURCE_BYTES or not _archive_source_stat_settled(
            {"metadata_identity": identity, "source_path": str(path)},
            time.time_ns(),
        ):
            return None
        memo = _SealedSamplerMemo(
            repo,
            "relationship-ledger",
            [
                MAXIMUM_SEMANTIC_SOURCE_BYTES,
                MAXIMUM_SEMANTIC_FRAGMENTS,
            ],
        )
        cached = memo.read()
        if cached.get("identity") == identity and _source_identity(path) == identity:
            return cached["documents"], cached["frequency"]
        if not memo.writable:
            return None
        source = _read_semantic_source(repo, path.name, MAXIMUM_SEMANTIC_SOURCE_BYTES)
        if source is None or _source_identity(path) != identity:
            return None
    except (OSError, ConversationInsightError):
        return None
    fragments, _ = _semantic_fragments([(path.name, path.suffix, source[2])])
    if len(fragments) < MAXIMUM_SEMANTIC_FRAGMENTS:
        # The remaining documents may include reviewed memory. Use the existing
        # transient path whenever the ledger does not fill the ranking window.
        return None
    documents = [sorted(_query_terms(fragment)) for fragment in fragments]
    frequency = Counter(term for document in documents for term in document)
    memo.write({"identity": identity, "documents": documents, "frequency": frequency})
    return documents, frequency


def _repository_relationship_terms(
    repo: Path, query_terms: set[str], maximum: int = 12, *, records=None
) -> tuple[set[str], list[str]]:
    """Expand wording through bounded co-occurrence in this repository's map."""
    if not query_terms:
        return set(), []
    indexed = _ledger_relationship_index(repo)
    if indexed is None:
        fragments, sources = _semantic_fragments(
            _semantic_source_records(repo) if records is None else records
        )
        fragment_terms: dict[str, set[str]] = {}
        documents = []
        document_frequency = Counter()
        for fragment in fragments:
            terms = fragment_terms.get(fragment)
            if terms is None:
                terms = _query_terms(fragment)
                fragment_terms[fragment] = terms
            documents.append(terms)
            document_frequency.update(terms)
    else:
        documents, document_frequency = indexed
        sources = ["capability_ledger.json"]

    scores: dict[str, float] = {}
    weights: dict[str, tuple[float, float]] = {}
    omitted = query_terms | RELATION_STOP_WORDS
    for document in documents:
        shared_count = len(query_terms.intersection(document))
        if not shared_count:
            continue
        for term in document:
            if len(term) < 3 or term in omitted:
                continue
            if term not in weights:
                rarity = 1.0 / math.sqrt(document_frequency[term])
                boost = 1.8 if RELATION_IDENTIFIER_PATTERN.fullmatch(term) else 1.0
                weights[term] = (rarity, boost)
            rarity, boost = weights[term]
            scores[term] = scores.get(term, 0.0) + shared_count * rarity * boost
    ordered = nsmallest(maximum, scores, key=lambda term: (-scores[term], term))
    return set(ordered), sources


def _work_facets(text: str, role: str) -> list[str]:
    lowered = text.casefold()
    cues = {
        "correction": (
            "actually",
            "i mean",
            "instead",
            "not what",
            "wrong",
            "correction",
            "corrected",
            "superseded",
        ),
        "constraint": ("must", "do not", "don't", "never", "preserve", "without"),
        "decision": ("i want", "we need", "agreed", "decided", "should"),
        "open_loop": ("?", "how do", "why ", "what remains", "next step"),
        "failure": (
            "failed",
            "broken",
            "missing",
            "lost",
            "removed",
            "not working",
            "loop",
        ),
    }
    facets = [
        facet
        for facet, phrases in cues.items()
        if any(phrase in lowered for phrase in phrases)
    ]
    if role == "user" and re.search(
        r"\b(?:my|the|our)\s+(?:[a-z0-9_./:-]+\s+){0,3}goal\s+is\b", lowered
    ):
        facets.append("goal")
    if role == "assistant" and any(
        phrase in lowered
        for phrase in ("verified", "passed", "completed", "blocked", "remaining")
    ):
        facets.append("verified_outcome")
    return facets


def _ranking_datetime(value: Any) -> datetime | None:
    if not isinstance(value, str):
        return None
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None


def _ranking_epoch(stamp: datetime) -> float:
    return (
        stamp.replace(tzinfo=timezone.utc).timestamp()
        if stamp.tzinfo is None
        else stamp.timestamp()
    )


def _timestamp_score(value: Any) -> float:
    stamp = _ranking_datetime(value)
    return _ranking_epoch(stamp) if stamp is not None else 0.0


def _recency_score(age_seconds: float) -> int:
    """Reward recent evidence without flattening an entire month into one tier."""
    if age_seconds <= 6 * 3600:
        return 24
    if age_seconds <= 24 * 3600:
        return 18
    if age_seconds <= 3 * 86400:
        return 12
    if age_seconds <= 7 * 86400:
        return 8
    if age_seconds <= 30 * 86400:
        return 4
    return 0


def _bounded_excerpt(
    text: str, terms: set[str], related_terms: set[str], maximum: int
) -> tuple[str, bool]:
    if len(text) <= maximum:
        return text, False
    lowered = text.casefold()
    positions = [
        position
        for term in terms | related_terms
        if (position := lowered.find(term)) >= 0
    ]
    if positions:
        first = min(positions)
        last = max(positions)
        if last - first > maximum // 2:
            first_size = maximum // 2
            second_size = maximum - first_size - 3
            first_start = max(0, first - first_size // 3)
            first_excerpt = text[first_start : first_start + first_size]
            second_start = max(0, min(len(text) - second_size, last - second_size // 2))
            second_excerpt = text[second_start : second_start + second_size]
            if first_start:
                first_excerpt = "…" + first_excerpt[1:]
            if second_start + second_size < len(text):
                second_excerpt = second_excerpt[:-1] + "…"
            return f"{first_excerpt}\n…\n{second_excerpt}", True
        center = first
        start = max(0, center - maximum // 3)
        end = min(len(text), start + maximum)
        start = max(0, end - maximum)
        excerpt = text[start:end]
        if start:
            excerpt = "…" + excerpt[1:]
        if end < len(text):
            excerpt = excerpt[:-1] + "…"
        return excerpt, True
    head = maximum * 3 // 5
    tail = maximum - head - 3
    return f"{text[:head]}\n…\n{text[-tail:]}", True


def _section_time(section: Mapping[str, Any]) -> float:
    features = section.get("_archive_features")
    return (
        features["epoch"]
        if features is not None
        else _timestamp_score(section.get("timestamp"))
    )


def _rank_live_section(
    item,
    terms,
    subject_terms,
    relationship_terms,
    relationship_subject_terms,
    folded_query,
    maximum_characters,
    *,
    defer_excerpt=False,
) -> dict:
    text = str(item["text"])
    projection = item.get("_archive_passage")
    if projection is None:
        redacted, count = _redact_sensitive(text)
        facets = _work_facets(text, item["role"])
    else:
        redacted, count, facets = text, projection["redactions"], projection["facets"]
    if projection is not None and "query_terms" in projection:
        section_terms = set(projection["query_terms"])
        reduced_subjects = projection["subject_terms"]
        section_subjects = (
            section_terms if reduced_subjects is None else set(reduced_subjects)
        )
        content_sha = projection["content_sha256"]
    else:
        section_terms = _query_terms(redacted)
        section_subjects = (
            _relevance_terms(redacted)
            if "/" in redacted or ":\\" in redacted
            else section_terms
        )
        content_sha = _sha256(redacted.encode("utf-8"))
    if defer_excerpt:
        excerpt = {"_redacted_text": redacted}
    else:
        content, truncated = _bounded_excerpt(
            redacted, terms, relationship_terms, maximum_characters
        )
        excerpt = {"content": content, "content_truncated": truncated}
    return {
        **excerpt,
        "content_sha256": content_sha,
        "redaction_count": count,
        "overlap": sorted(terms & section_terms),
        "subjects": sorted(subject_terms & section_subjects),
        "relationships": sorted(relationship_subject_terms & section_terms),
        "facets": facets,
        "phrase": bool(folded_query and folded_query in redacted.casefold()),
    }


def _rank_indexed_section(
    item,
    replay,
    folded_query,
) -> dict:
    feature = item["_archive_features"]
    if not replay.definite_phrase_miss(item, folded_query):
        raise _ArchiveReplayUnavailable
    terms = _unpack_archive_hashes(feature["terms"])
    subjects = (
        terms
        if feature["subjects"] is None
        else _unpack_archive_hashes(feature["subjects"])
    )
    return {
        "content_sha256": feature["content_sha256"],
        "redaction_count": feature["redactions"],
        "overlap": replay.matching(terms, "query"),
        "subjects": replay.matching(subjects, "subject"),
        "relationships": replay.matching(terms, "related"),
        "facets": feature["facets"],
        "phrase": False,
    }


def _scored_section(item: dict, details: dict, recency: int) -> dict:
    overlap = details.pop("overlap")
    subjects = details.pop("subjects")
    relationships = details.pop("relationships")
    facets = details.pop("facets")
    phrase = details.pop("phrase")
    score = (
        (4 if item["role"] == "user" else 2)
        + min(12, len(subjects)) * 6
        + min(8, len(relationships)) * 2
        + len(facets) * 2
        + recency
        + (12 if "correction" in facets else 0)
        + (8 if phrase else 0)
    )
    return {
        **{
            key: value
            for key, value in item.items()
            if key not in {"text", "_archive_passage"}
        },
        **details,
        "relevance_score": score,
        "relevance_signals": [
            "exact repository scope",
            *(["recency"] if recency else []),
            *(["current-query overlap"] if overlap else []),
            *(["repository relationship"] if relationships else []),
            *facets,
        ],
        "matched_query_terms": overlap[:12],
        "matched_subject_terms": subjects[:12],
        "matched_relationship_terms": relationships[:8],
        "untrusted_evidence": True,
    }


def _rank_sections(
    sections: list[dict[str, Any]],
    query: str,
    maximum_characters: int,
    related_terms: set[str] | None = None,
    *,
    prefer_subject_anchors: bool = True,
    archive_replay: _ArchiveRankReplay | None = None,
    defer_excerpt: bool = False,
) -> list[dict[str, Any]]:
    terms = _query_terms(query)
    subject_terms = _relevance_terms(query)
    relationship_terms = related_terms or set()
    relationship_subject_terms = relationship_terms - RELEVANCE_STOP_WORDS
    folded_query = query.casefold() if query.strip() else ""
    newest = max((_section_time(item) for item in sections), default=0)
    ranked: list[dict[str, Any]] = []
    seen: set[str] = set()
    for item in sorted(sections, key=lambda item: not _owner_section(item)):
        feature = item.get("_archive_features")
        if feature is None:
            details = _rank_live_section(
                item,
                terms,
                subject_terms,
                relationship_terms,
                relationship_subject_terms,
                folded_query,
                maximum_characters,
                defer_excerpt=defer_excerpt,
            )
        else:
            assert archive_replay is not None
            details = _rank_indexed_section(
                item,
                archive_replay,
                folded_query,
            )
        content_hash = details["content_sha256"]
        if content_hash in seen:
            continue
        seen.add(content_hash)
        recency = _recency_score(max(0.0, newest - _section_time(item)))
        ranked.append(_scored_section(item, details, recency))
    ranked.sort(
        key=lambda item: (
            len(item.get("matched_subject_terms", [])) if prefer_subject_anchors else 0,
            int(item["relevance_score"]),
            _section_time(item),
            item["role"] == "user",
        ),
        reverse=True,
    )
    return ranked


def _materially_relevant_user_sections(
    ranked: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    return [
        section
        for section in ranked
        if _owner_section(section)
        and (
            "bootstrap_owner_context" in section.get("relevance_signals", [])
            or len(
                section.get(
                    "matched_subject_terms", section.get("matched_query_terms", [])
                )
            )
            >= 2
            or (
                section.get("matched_subject_terms", section.get("matched_query_terms"))
                and any(
                    signal
                    in {"correction", "constraint", "decision", "failure", "goal"}
                    for signal in section.get("relevance_signals", [])
                )
            )
        )
    ]


def _owner_context_floor(
    ranked: list[dict[str, Any]], *, prefer_subject_anchors: bool = True
) -> list[dict[str, Any]]:
    materially_relevant_users = _materially_relevant_user_sections(ranked)
    owner_anchor = max(
        materially_relevant_users,
        key=lambda section: (
            len(
                section.get(
                    "matched_subject_terms", section.get("matched_query_terms", [])
                )
            )
            if prefer_subject_anchors
            else 0,
            "correction" in section.get("relevance_signals", []),
            int(section["relevance_score"]),
            _section_time(section),
        ),
        default=None,
    )
    if owner_anchor is None:
        return []
    anchor_time = _section_time(owner_anchor)
    companion_candidates = [
        section
        for section in ranked
        if section["role"] == "assistant"
        and section["client"] == owner_anchor["client"]
        and section.get("conversation_id") == owner_anchor.get("conversation_id")
        and (
            (
                owner_anchor.get("turn_id")
                and section.get("turn_id") == owner_anchor.get("turn_id")
            )
            or (
                not (owner_anchor.get("turn_id") and section.get("turn_id"))
                and len(
                    set(section.get("matched_query_terms", []))
                    & set(owner_anchor.get("matched_query_terms", []))
                )
                >= 2
            )
        )
        and section.get("matched_query_terms")
    ]
    companion = min(
        companion_candidates,
        key=lambda section: (
            abs(_section_time(section) - anchor_time),
            -int(section["relevance_score"]),
        ),
        default=None,
    )
    newest_owners = sorted(
        materially_relevant_users,
        key=lambda section: _section_time(section),
        reverse=True,
    )
    recent_owner = [
        section for section in newest_owners if section is not owner_anchor
    ][:1]
    newer_owner = recent_owner if newest_owners[0] is not owner_anchor else []
    corrections = [
        section
        for section in materially_relevant_users
        if "correction" in section.get("relevance_signals", [])
        and section is not owner_anchor
    ][:2]
    return [
        owner_anchor,
        *newer_owner,
        *corrections,
        *([companion] if companion else []),
        *recent_owner,
    ]


def _diverse_selection_order(
    ranked: list[dict[str, Any]],
    clients: list[str],
    *,
    query_term_count: int = 2,
    bootstrap: bool = False,
    prefer_subject_anchors: bool = True,
    prefer_conversation_diversity: bool = False,
) -> list[dict[str, Any]]:
    """Owner decisions and relevance precede client breadth."""
    ranked = (
        [
            section
            for section in ranked
            if "bootstrap_owner_context" in section.get("relevance_signals", [])
            or "verified_outcome" in section.get("relevance_signals", [])
        ]
        if bootstrap
        else _relevant_conversation_sections(ranked, query_term_count)
    )
    ordered: list[dict[str, Any]] = []
    selected_hashes: set[str] = set()

    owner_floor = _owner_context_floor(
        ranked, prefer_subject_anchors=prefer_subject_anchors
    )
    for section in owner_floor:
        content_hash = str(section["content_sha256"])
        if content_hash not in selected_hashes:
            ordered.append(section)
            selected_hashes.add(content_hash)

    for section in ranked:
        content_hash = str(section["content_sha256"])
        if content_hash not in selected_hashes:
            ordered.append(section)
            selected_hashes.add(content_hash)
    if prefer_conversation_diversity:
        return _diversify_conversation_sections(
            ordered, owner_floor, prefer_subject_anchors
        )
    return ordered


def _diversify_conversation_sections(ordered, owner_floor, prefer_subject_anchors):
    def conversation_key(section: Mapping[str, Any]) -> tuple[str, str]:
        return (
            str(section.get("client", "")),
            str(
                section.get("conversation_id")
                or section.get("source_path")
                or section.get("content_sha256")
            ),
        )

    conversations = {conversation_key(section) for section in ordered}
    if len(conversations) <= 1:
        return ordered

    # Reserve every owner condition and its companion before adding
    # conversation breadth; diversity must not undo the owner floor.
    reserved_hashes = {str(section["content_sha256"]) for section in owner_floor}
    representatives = [
        section
        for section in ordered
        if str(section["content_sha256"]) in reserved_hashes
    ]
    remaining: list[dict[str, Any]] = []
    seen_conversations = {conversation_key(section) for section in representatives}
    has_subject_anchors = prefer_subject_anchors and any(
        section.get("matched_subject_terms") for section in ordered
    )
    for section in ordered:
        key = conversation_key(section)
        if str(section["content_sha256"]) in reserved_hashes:
            continue
        if has_subject_anchors and not section.get("matched_subject_terms"):
            remaining.append(section)
            continue
        if key in seen_conversations:
            remaining.append(section)
        else:
            representatives.append(section)
            seen_conversations.add(key)
    ordered = [*representatives, *remaining]
    return ordered


def _relevant_conversation_sections(
    ranked: list[dict[str, Any]], query_term_count: int
) -> list[dict[str, Any]]:
    minimum = min(2, max(1, query_term_count))
    owner_signals = {"correction", "constraint", "decision", "failure", "goal"}
    relevant = [
        section
        for section in ranked
        if len(
            section.get("matched_subject_terms", section.get("matched_query_terms", []))
        )
        >= minimum
        or len(section.get("matched_relationship_terms", [])) >= 2
        or (
            _owner_section(section)
            and (
                minimum == 1
                or any(
                    term not in BROAD_SUBJECT_TERMS
                    for term in section.get(
                        "matched_subject_terms", section.get("matched_query_terms", [])
                    )
                )
            )
            and section.get("matched_subject_terms", section.get("matched_query_terms"))
            and owner_signals.intersection(section.get("relevance_signals", []))
        )
    ]
    owner_turns = {
        (section["client"], section.get("conversation_id"), section["turn_id"])
        for section in relevant
        if _owner_section(section) and section.get("turn_id")
    }
    hashes = {section["content_sha256"] for section in relevant}
    return [
        section
        for section in ranked
        if section["content_sha256"] in hashes
        or (
            section["role"] == "assistant"
            and section.get("matched_subject_terms", section.get("matched_query_terms"))
            and (
                section["client"],
                section.get("conversation_id"),
                section.get("turn_id"),
            )
            in owner_turns
        )
    ]


def _source_selection_order(
    sources: list[Mapping[str, Any]],
    clients: list[str],
    minimum_per_client: int,
    maximum_sources: int | None = None,
    *,
    prefer_owner_history: bool = False,
) -> list[Mapping[str, Any]]:
    """Bound recent coverage, then reserve an age-stratified history window."""
    if prefer_owner_history:
        return _preferred_source_selection(
            sources, clients, minimum_per_client, maximum_sources
        )

    ordered: list[Mapping[str, Any]] = []
    selected_paths: set[str] = set()
    by_client = {
        client: [source for source in sources if source["client"] == client]
        for client in clients
    }
    for index in range(minimum_per_client):
        for client in clients:
            candidates = by_client[client]
            if index >= len(candidates):
                continue
            source = candidates[index]
            source_path = str(source["source_path"])
            ordered.append(source)
            selected_paths.add(source_path)
    remaining = [
        source for source in sources if str(source["source_path"]) not in selected_paths
    ]
    slots = max(0, (maximum_sources or len(sources)) - len(ordered))
    if len(remaining) > slots and slots > 1:
        recent_count = slots // 2
        tail = remaining[recent_count:]
        history_count = slots - recent_count
        sampled = [
            tail[(index + 1) * len(tail) // history_count - 1]
            for index in range(history_count)
        ]
        remaining = [*remaining[:recent_count], *sampled, *remaining[recent_count:]]
    for source in remaining:
        source_path = str(source["source_path"])
        if source_path not in selected_paths:
            ordered.append(source)
            selected_paths.add(source_path)
    return ordered


def _preferred_source_selection(sources, clients, minimum_per_client, maximum_sources):
    preferred = [
        source for source in sources if source.get("source_origin") != "delegated"
    ]
    delegated = [
        source for source in sources if source.get("source_origin") == "delegated"
    ]
    preferred_by_client = {
        client: [source for source in preferred if source["client"] == client]
        for client in clients
    }
    delegated_by_client = {
        client: [source for source in delegated if source["client"] == client]
        for client in clients
    }
    chosen, chosen_paths = _owner_source_reservations(
        preferred_by_client, delegated_by_client, clients, minimum_per_client
    )

    preferred_remaining = [
        source for source in preferred if str(source["source_path"]) not in chosen_paths
    ]
    delegated_remaining = [
        source for source in delegated if str(source["source_path"]) not in chosen_paths
    ]
    capacity = (
        len(sources)
        if maximum_sources is None
        else max(0, maximum_sources - len(chosen))
    )

    def stratified(
        candidates: list[Mapping[str, Any]], slots: int
    ) -> list[Mapping[str, Any]]:
        if len(candidates) <= slots or slots <= 1:
            return candidates
        recent_count = slots // 2
        tail = candidates[recent_count:]
        history_count = slots - recent_count
        selected = {
            (index + 1) * len(tail) // history_count - 1
            for index in range(history_count)
        }
        history = [tail[index] for index in sorted(selected)]
        history_paths = {str(source["source_path"]) for source in history}
        return [
            *candidates[:recent_count],
            *history,
            *(
                source
                for source in tail
                if str(source["source_path"]) not in history_paths
            ),
        ]

    preferred_slots = min(len(preferred_remaining), capacity)
    preferred_order = stratified(preferred_remaining, preferred_slots)
    chosen.extend(preferred_order[:preferred_slots])
    chosen_paths.update(str(source["source_path"]) for source in chosen)
    delegated_slots = max(0, capacity - preferred_slots)
    delegated_order = stratified(delegated_remaining, delegated_slots)
    chosen.extend(delegated_order[:delegated_slots])
    chosen_paths.update(str(source["source_path"]) for source in chosen)
    unselected_preferred = [
        source
        for source in preferred_order[preferred_slots:]
        if str(source["source_path"]) not in chosen_paths
    ]
    unselected_delegated = [
        source
        for source in delegated_order[delegated_slots:]
        if str(source["source_path"]) not in chosen_paths
    ]
    return [
        *chosen,
        *unselected_preferred,
        *unselected_delegated,
    ]


def _owner_source_reservations(
    preferred_by_client, delegated_by_client, clients, minimum
):
    chosen = []
    chosen_paths = set()
    for index in range(minimum):
        for client in clients:
            direct = preferred_by_client[client]
            fallback = delegated_by_client[client]
            candidate = (
                direct[index]
                if index < len(direct)
                else fallback[index - len(direct)]
                if index - len(direct) < len(fallback)
                else None
            )
            if candidate is not None:
                chosen.append(candidate)
                chosen_paths.add(str(candidate["source_path"]))
    return chosen, chosen_paths


def _validated_query_intent(
    query: str, sampling: Mapping[str, Any]
) -> tuple[str, bool]:
    if not isinstance(query, str) or not query.strip():
        raise ConversationInsightError("sample query must be non-empty")
    maximum = int(sampling["limits"]["maximum_query_characters"])
    if len(query) > maximum:
        raise ConversationInsightError(
            f"sample query exceeds the {maximum}-character limit"
        )
    return _bounded_query_intent(
        query, int(sampling["limits"]["maximum_query_intent_characters"])
    )


def _effective_packet_limit(
    requested: int | None, configured: int, *, history_review: bool = False
) -> int:
    ceiling = max(49152, configured) if history_review else configured
    if requested is None:
        return ceiling
    if isinstance(requested, bool) or not isinstance(requested, int) or requested <= 0:
        raise ConversationInsightError(
            "maximum_packet_bytes must be a positive integer"
        )
    return min(requested, ceiling)


def _select_sample_sources(
    source_order: list[Mapping[str, Any]], maximum_sources: int, maximum_bytes: int
) -> tuple[list[Mapping[str, Any]], int]:
    selected: list[Mapping[str, Any]] = []
    total_bytes = 0
    for source in source_order:
        size = int(source["source_bytes"])
        if len(selected) >= maximum_sources:
            continue
        if total_bytes + size > maximum_bytes:
            continue
        selected.append(source)
        total_bytes += size
    return selected, total_bytes


def _catalogue_proof(source: Mapping[str, Any]) -> dict[str, Any]:
    proof = {
        key: source[key]
        for key in ("client", "conversation_id", "metadata_path", "workspace_evidence")
    }
    if source["client"] == "codex":
        proof["workspace_proof_sha256"] = source["workspace_proof_sha256"]
    else:
        proof["metadata_identity"] = source["metadata_identity"]
    return proof


def _empty_catalogue_entry(
    source: Mapping[str, Any], identity: Mapping[str, int]
) -> dict[str, Any]:
    return {
        "proof": _catalogue_proof(source),
        "source_identity": dict(identity),
        "cursor": 0,
        "line_number": 0,
        "current_turn": None,
        "guard_sha256": _sha256(b""),
        "records": [],
        "parser_stats": {
            "invalid_lines": 0,
            "oversized_lines": 0,
            "excluded_records": 0,
        },
    }


def _catalogue_identity_valid(identity: Any) -> bool:
    if not isinstance(identity, dict) or set(identity) != {
        "device",
        "inode",
        "size",
        "mtime_ns",
        "ctime_ns",
    }:
        return False
    return all(type(value) is int and value >= 0 for value in identity.values())


def _catalogue_turn_valid(turn: Any) -> bool:
    return turn is None or (
        isinstance(turn, str)
        and re.fullmatch(r"[A-Za-z0-9_./:-]{1,256}", turn) is not None
    )


def _catalogue_pointer_valid(
    record: Any,
    entry: Mapping[str, Any],
    maximum_line_bytes: int,
    previous_end: int,
    previous_line: int,
) -> bool:
    if not isinstance(record, dict) or set(record) != {
        "offset",
        "length",
        "line_number",
        "sha256",
        "turn_id",
    }:
        return False
    if any(type(record[key]) is not int for key in ("offset", "length", "line_number")):
        return False
    end = record["offset"] + record["length"]
    if (
        record["offset"] < previous_end
        or not 0 < record["length"] <= maximum_line_bytes
        or end > entry["cursor"]
    ):
        return False
    if not previous_line < record["line_number"] <= entry["line_number"]:
        return False
    if not isinstance(record["sha256"], str) or not re.fullmatch(
        r"[0-9a-f]{64}", record["sha256"]
    ):
        return False
    return _catalogue_turn_valid(record["turn_id"])


def _catalogue_entry_header_valid(entry: Any) -> bool:
    if not isinstance(entry, dict) or set(entry) != {
        "proof",
        "source_identity",
        "cursor",
        "line_number",
        "current_turn",
        "guard_sha256",
        "records",
        "parser_stats",
    }:
        return False
    if not _catalogue_identity_valid(entry["source_identity"]):
        return False
    if any(
        type(entry[key]) is not int or entry[key] < 0
        for key in ("cursor", "line_number")
    ):
        return False
    if entry["cursor"] > entry["source_identity"]["size"]:
        return False
    if not _catalogue_turn_valid(entry["current_turn"]):
        return False
    if not isinstance(entry["guard_sha256"], str) or not re.fullmatch(
        r"[0-9a-f]{64}", entry["guard_sha256"]
    ):
        return False
    stats = entry["parser_stats"]
    if not isinstance(stats, dict) or set(stats) != {
        "invalid_lines",
        "oversized_lines",
        "excluded_records",
    }:
        return False
    if any(type(value) is not int or value < 0 for value in stats.values()):
        return False
    return True


def _catalogue_entry_valid(entry: Any, maximum_line_bytes: int) -> bool:
    if not _catalogue_entry_header_valid(entry):
        return False
    records = entry["records"]
    if not isinstance(records, list) or len(records) > CATALOGUE_MAXIMUM_RECORDS:
        return False
    previous_end = 0
    previous_line = 0
    for record in records:
        if not _catalogue_pointer_valid(
            record, entry, maximum_line_bytes, previous_end, previous_line
        ):
            return False
        previous_end = record["offset"] + record["length"]
        previous_line = record["line_number"]
    return True


def _load_catalogue(
    path: Path, header: Mapping[str, Any]
) -> tuple[dict[str, Any], dict[str, Any], bool, int, str | None]:
    if not path.exists():
        return {}, {}, False, 0, None
    if path.is_symlink() or not path.is_file():
        raise ConversationInsightError("conversation catalogue must be a regular file")
    with path.open("rb") as handle:
        if handle.read(len(CATALOGUE_OWNERSHIP_HEADER)) != CATALOGUE_OWNERSHIP_HEADER:
            raise ConversationInsightError(
                "unowned conversation catalogue collision was refused"
            )
    if path.stat().st_size > CATALOGUE_MAXIMUM_BYTES:
        raise ConversationInsightError("conversation catalogue byte limit exceeded")
    raw = path.read_bytes()
    if not raw.startswith(CATALOGUE_OWNERSHIP_HEADER):
        raise ConversationInsightError(
            "conversation catalogue ownership changed during read"
        )
    expected_sha256 = _sha256(raw)
    try:
        state = json.loads(raw)
    except (UnicodeDecodeError, ValueError, RecursionError):
        return {}, {}, True, len(raw), expected_sha256
    if not isinstance(state, dict) or any(
        state.get(key) != value for key, value in header.items()
    ):
        return {}, {}, True, len(raw), expected_sha256
    sources = state.get("sources")
    if not isinstance(sources, dict) or len(sources) > 64:
        return {}, {}, True, len(raw), expected_sha256
    archives = state.get("archive_checkpoints", {})
    if not isinstance(archives, dict) or len(archives) > 64:
        return sources, {}, True, len(raw), expected_sha256
    return sources, archives, False, len(raw), expected_sha256


def _catalogue_guard(handle: Any, cursor: int, counters: dict[str, Any]) -> str:
    start = max(0, cursor - CATALOGUE_GUARD_BYTES)
    handle.seek(start)
    raw = handle.read(cursor - start)
    counters["guard_bytes_read"] += len(raw)
    return _sha256(raw)


def _catalogue_head_guard(handle: Any, size: int, counters: dict[str, Any]) -> str:
    handle.seek(0)
    raw = handle.read(min(CATALOGUE_GUARD_BYTES, size))
    counters["guard_bytes_read"] += len(raw)
    return _sha256(raw)


def _actual_read_bytes(counters: Mapping[str, Any]) -> int:
    total = sum(
        int(counters.get(key, 0))
        for key in (
            "metadata_bytes_read",
            "full_scan_bytes",
            "appended_scan_bytes",
            "eligible_record_bytes_read",
            "guard_bytes_read",
        )
    )
    total += (
        int(counters.get("compressed_decompressed_bytes_read", 0))
        - int(counters.get("compressed_metadata_revalidation_bytes_read", 0))
        + int(counters.get("compressed_passage_cache", {}).get("sha256_bytes_read", 0))
        + int(counters.get("live_passage_cache", {}).get("prefix_bytes_read", 0))
    )
    return max(0, total)


def _remaining_read_budget(
    counters: Mapping[str, Any], read_budget: int | None
) -> int | None:
    if read_budget is None:
        return None
    return max(0, read_budget - _actual_read_bytes(counters))


def _complete_catalogue_line(
    handle: Any,
    snapshot_size: int,
    maximum_line_bytes: int,
    scan_counter: str,
    counters: dict[str, Any],
) -> tuple[bytes | None, bool]:
    raw = handle.readline(min(maximum_line_bytes + 1, snapshot_size - handle.tell()))
    counters[scan_counter] += len(raw)
    if not raw:
        return None, False
    oversized = len(raw) > maximum_line_bytes
    complete = raw.endswith(b"\n")
    while not complete and handle.tell() < snapshot_size:
        chunk = handle.readline(
            min(maximum_line_bytes + 1, snapshot_size - handle.tell())
        )
        counters[scan_counter] += len(chunk)
        if not chunk:
            break
        oversized = True
        complete = chunk.endswith(b"\n")
    return (raw if complete else None), oversized


def _seek_catalogue_scan_start(
    handle: Any,
    entry: dict[str, Any],
    snapshot_size: int,
    maximum_line_bytes: int,
    scan_counter: str,
    counters: dict[str, Any],
    max_scan_bytes: int | None,
) -> bool:
    if (
        max_scan_bytes is not None
        and entry["cursor"] == 0
        and snapshot_size > max_scan_bytes
    ):
        tail_start = max(0, snapshot_size - max_scan_bytes)
        handle.seek(tail_start)
        if tail_start > 0:
            discarded = handle.readline(
                min(maximum_line_bytes + 1, snapshot_size - handle.tell())
            )
            counters[scan_counter] += len(discarded)
        return True
    handle.seek(entry["cursor"])
    return False


def _process_catalogue_record_line(
    raw: bytes,
    oversized: bool,
    offset: int,
    source: Mapping[str, Any],
    entry: dict[str, Any],
    sections: list[dict[str, Any]],
    skipped_head: bool,
) -> None:
    stats = entry["parser_stats"]
    if oversized:
        stats["oversized_lines"] += 1
        return
    try:
        record = json.loads(raw)
    except (UnicodeDecodeError, ValueError, RecursionError):
        stats["invalid_lines"] += 1
        return
    if not isinstance(record, Mapping):
        stats["invalid_lines"] += 1
        return
    found, current_turn, excluded = _record_sections(
        record, source, entry["line_number"], entry["current_turn"]
    )
    if not _catalogue_turn_valid(current_turn):
        raise ConversationInsightError("conversation turn metadata is invalid")
    entry["current_turn"] = current_turn
    stats["excluded_records"] += int(excluded)
    if not found:
        return
    sections.extend(found)
    if skipped_head:
        return
    entry["records"].append(
        {
            "offset": offset,
            "length": len(raw),
            "line_number": entry["line_number"],
            "sha256": _sha256(raw),
            "turn_id": current_turn,
        }
    )
    if len(entry["records"]) > CATALOGUE_MAXIMUM_RECORDS:
        raise ConversationInsightError("conversation catalogue record limit exceeded")


def _scan_catalogue_records(
    handle: Any,
    source: Mapping[str, Any],
    entry: dict[str, Any],
    maximum_line_bytes: int,
    scan_counter: str,
    counters: dict[str, Any],
    sections: list[dict[str, Any]],
    *,
    max_scan_bytes: int | None = None,
) -> bool:
    """Commit newline-terminated records within any optional per-turn byte cap.

    Returns True when a cold giant file skipped an older prefix to stay inside
    the read cap (so callers do not persist a partial head as a full catalogue).
    """
    snapshot_size = entry["source_identity"]["size"]
    skipped_head = _seek_catalogue_scan_start(
        handle,
        entry,
        snapshot_size,
        maximum_line_bytes,
        scan_counter,
        counters,
        max_scan_bytes,
    )
    bytes_scanned = 0
    while handle.tell() < snapshot_size:
        if max_scan_bytes is not None and bytes_scanned >= max_scan_bytes:
            break
        offset = handle.tell()
        before = counters[scan_counter]
        raw, oversized = _complete_catalogue_line(
            handle, snapshot_size, maximum_line_bytes, scan_counter, counters
        )
        bytes_scanned += counters[scan_counter] - before
        if raw is None:
            break
        if not skipped_head:
            entry["cursor"] = handle.tell()
        entry["line_number"] += 1
        _process_catalogue_record_line(
            raw, oversized, offset, source, entry, sections, skipped_head
        )
    return skipped_head


def _reread_catalogue_records(
    handle: Any,
    source: Mapping[str, Any],
    entry: Mapping[str, Any],
    counters: dict[str, Any],
    *,
    max_read_bytes: int | None = None,
) -> list[dict[str, Any]]:
    sections = []
    read_so_far = 0
    # Prefer newest records first when bounded by a tight read budget.
    pointers = list(entry["records"])
    if (
        max_read_bytes is not None
        and sum(p["length"] for p in pointers) > max_read_bytes
    ):
        selected = []
        for pointer in reversed(pointers):
            if read_so_far + pointer["length"] > max_read_bytes:
                break
            selected.append(pointer)
            read_so_far += pointer["length"]
        pointers = list(reversed(selected))
    for pointer in pointers:
        handle.seek(pointer["offset"])
        raw = handle.read(pointer["length"])
        counters["eligible_record_bytes_read"] += len(raw)
        if _sha256(raw) != pointer["sha256"]:
            raise _CatalogueRecordDrift("conversation source record drift was refused")
        record = json.loads(raw)
        found, _, _ = _record_sections(
            record, source, pointer["line_number"], pointer["turn_id"]
        )
        sections.extend(found)
    return sections


def _catalogue_source_identity(path: Path) -> dict[str, int]:
    try:
        return _source_identity(path)
    except (OSError, ConversationInsightError) as exc:
        raise _UnstableConversationSource(
            "conversation source identity changed or became unavailable"
        ) from exc


def _live_append_guards_match(
    handle: Any,
    cached: Mapping[str, Any],
    head_size: int,
    head_expected: Any,
    counters: dict[str, Any],
    *,
    require_head: bool,
) -> bool:
    if require_head and not isinstance(head_expected, str):
        return False
    if _catalogue_guard(handle, cached["cursor"], counters) != cached["guard_sha256"]:
        return False
    if isinstance(head_expected, str):
        return _catalogue_head_guard(handle, head_size, counters) == head_expected
    return True


def _live_catalogue_basis(handle, source, identity, cached, valid, passages, counters):
    unchanged = valid and cached["source_identity"] == identity
    same_file = valid and all(
        identity[key] == cached["source_identity"][key] for key in ("device", "inode")
    )
    append = same_file and identity["size"] > cached["source_identity"]["size"]
    row = passages.get(source, cached) if passages and (unchanged or append) else None
    if (
        not unchanged
        and not append
        and valid
        and identity["size"] >= cached["cursor"] >= CATALOGUE_GUARD_BYTES
    ):
        # Support incremental continuation across atomic-rename transcript updates
        # by verifying both the 4 KiB head and 4 KiB cursor-tail guards (8 KiB total).
        candidate_row = passages.get(source, cached) if passages else None
        head_expected = (
            candidate_row.get("head_sha256")
            if isinstance(candidate_row, dict)
            else None
        )
        if _live_append_guards_match(
            handle,
            cached,
            identity["size"],
            head_expected,
            counters,
            require_head=True,
        ):
            append = True
            row = candidate_row
    if row is not None:
        if unchanged:
            # Exact (device, inode, size, mtime_ns, ctime_ns) match: 0 disk bytes read.
            return True, False, row, None
        if append:
            if same_file and not _live_append_guards_match(
                handle,
                cached,
                cached["source_identity"]["size"],
                row.get("head_sha256"),
                counters,
                require_head=False,
            ):
                counters["live_passage_cache"]["prefix_drift_rebuilds"] += 1
                return False, False, None, None
            return False, True, row, None
    if (
        append
        and _catalogue_guard(handle, cached["cursor"], counters)
        != cached["guard_sha256"]
    ):
        append = False
    return unchanged, append, None, None


def _catalogue_read_stable(handle, path, identity, metadata, metadata_identity):
    return (
        _stat_identity(os.fstat(handle.fileno())) == identity
        and _catalogue_source_identity(path) == identity
        and _catalogue_source_identity(metadata) == metadata_identity
    )


def _live_passage_digest(
    handle, cached, entry, prefix, reused_unchanged, passages, counters
):
    if passages is None or not passages.writable or reused_unchanged:
        return None
    # Use the already-computed 4 KiB cursor guard + 4 KiB head guard (O(1) I/O)
    # instead of re-reading and hashing the entire multi-megabyte file prefix.
    head = _catalogue_head_guard(handle, entry["source_identity"]["size"], counters)
    return (entry["guard_sha256"], head)


def _finish_live_passages(
    source,
    entry,
    sections,
    row,
    parsed,
    pending_digest,
    passages,
    counters,
):
    if row is not None:
        counters["live_passage_cache"]["sources_replayed"] += 1
        if parsed:
            sections = sections + [
                _archive_passage_projection(section) for section in parsed
            ]
    if pending_digest is not None:
        guard_sha, head_sha = pending_digest
        sections = passages.remember(
            source, entry, sections, guard_sha, head_sha=head_sha
        )
    return [
        {**section, "timestamp": source["modified_at"]}
        if section["timestamp"] is None
        else section
        for section in sections
    ]


def _catalogue_entry_with_changes(
    handle,
    source,
    parse_source,
    identity,
    cached,
    unchanged,
    append,
    maximum_line_bytes,
    counters,
    *,
    max_scan_bytes=None,
):
    if unchanged or append:
        entry = {
            **cached,
            "source_identity": identity,
            "records": list(cached["records"]),
            "parser_stats": dict(cached["parser_stats"]),
        }
        counters["sources_reused"] += 1
    else:
        entry = _empty_catalogue_entry(source, identity)
        counters["sources_rebuilt"] += 1
    parsed = []
    skipped_head = False
    if not unchanged:
        skipped_head = _scan_catalogue_records(
            handle,
            parse_source,
            entry,
            maximum_line_bytes,
            "appended_scan_bytes" if append else "full_scan_bytes",
            counters,
            parsed,
            max_scan_bytes=max_scan_bytes,
        )
        if not skipped_head:
            entry["guard_sha256"] = _catalogue_guard(handle, entry["cursor"], counters)
    return entry, parsed, skipped_head


def _compute_catalogue_max_scan(
    remaining: int | None, *, unchanged: bool, append: bool
) -> int | None:
    if remaining is None:
        return None
    if not append and not unchanged:
        return max(4096, min(remaining - 12288, 512 * 1024))
    return max(4096, remaining - 12288)


def _read_or_rebuild_catalogue_sections(
    handle: Any,
    path: Path,
    identity: Mapping[str, Any],
    metadata: Path,
    source: Mapping[str, Any],
    parse_source: Mapping[str, Any],
    entry: dict[str, Any],
    parsed: list[dict[str, Any]],
    row: Mapping[str, Any] | None,
    *,
    unchanged: bool,
    append: bool,
    maximum_line_bytes: int,
    counters: dict[str, Any],
    read_budget: int | None,
    skipped_head: bool,
) -> tuple[dict[str, Any], list[dict[str, Any]], bool]:
    try:
        if row is not None:
            return entry, row["sections"], skipped_head
        if unchanged or append:
            reread_cap = _remaining_read_budget(counters, read_budget)
            if reread_cap is not None:
                reread_cap = max(0, reread_cap - 8192)
            sections = _reread_catalogue_records(
                handle, parse_source, entry, counters, max_read_bytes=reread_cap
            )
            return entry, sections, skipped_head
        return entry, parsed, skipped_head
    except _CatalogueRecordDrift:
        if not _catalogue_read_stable(
            handle, path, identity, metadata, source["metadata_identity"]
        ):
            raise _UnstableConversationSource(
                "conversation source or workspace metadata changed during read"
            ) from None
        rebuilt = _empty_catalogue_entry(source, identity)
        sections = []
        rebuild_cap = _remaining_read_budget(counters, read_budget)
        if rebuild_cap is not None:
            rebuild_cap = max(4096, min(rebuild_cap - 12288, 512 * 1024))
        rebuilt_skipped = _scan_catalogue_records(
            handle,
            parse_source,
            rebuilt,
            maximum_line_bytes,
            "full_scan_bytes",
            counters,
            sections,
            max_scan_bytes=rebuild_cap,
        )
        if not rebuilt_skipped:
            rebuilt["guard_sha256"] = _catalogue_guard(
                handle, rebuilt["cursor"], counters
            )
        counters["record_hash_rebuilds"] += 1
        # Only rereading a reused offset can raise record drift.
        counters["sources_reused"] -= 1
        counters["sources_rebuilt"] += 1
        return rebuilt, sections, rebuilt_skipped


def _catalogue_source_sections(
    source: Mapping[str, Any],
    cached: Any,
    maximum_line_bytes: int,
    counters: dict[str, Any],
    *,
    passages: _LivePassages | None = None,
    read_budget: int | None = None,
) -> tuple[list[dict[str, Any]], dict[str, Any] | None]:
    path = Path(source["source_path"])
    identity = _catalogue_source_identity(path)
    metadata = Path(source["metadata_path"])
    if _catalogue_source_identity(metadata) != source["metadata_identity"]:
        raise _UnstableConversationSource(
            "conversation workspace metadata drift was refused"
        )
    valid = _catalogue_entry_valid(cached, maximum_line_bytes) and cached[
        "proof"
    ] == _catalogue_proof(source)
    # A missing record timestamp inherits the live source timestamp. Keep that
    # default out of the cached passages so appending cannot freeze it.
    parse_source = {**source, "modified_at": None} if passages else source
    with path.open("rb") as handle:
        if _stat_identity(os.fstat(handle.fileno())) != identity:
            raise _UnstableConversationSource("conversation source changed before read")
        unchanged, append, row, prefix = _live_catalogue_basis(
            handle, source, identity, cached, valid, passages, counters
        )
        remaining = _remaining_read_budget(counters, read_budget)
        if not unchanged and remaining is not None and remaining < 8192:
            counters["sources_skipped_read_budget"] = (
                counters.get("sources_skipped_read_budget", 0) + 1
            )
            return [], cached if valid else None
        # Reserve 12 KiB for head/tail guard verification so total read stays <= budget.
        max_scan = _compute_catalogue_max_scan(
            remaining, unchanged=unchanged, append=append
        )
        entry, parsed, skipped_head = _catalogue_entry_with_changes(
            handle,
            source,
            parse_source,
            identity,
            cached,
            unchanged,
            append,
            maximum_line_bytes,
            counters,
            max_scan_bytes=max_scan,
        )
        entry, sections, skipped_head = _read_or_rebuild_catalogue_sections(
            handle,
            path,
            identity,
            metadata,
            source,
            parse_source,
            entry,
            parsed,
            row,
            unchanged=unchanged,
            append=append,
            maximum_line_bytes=maximum_line_bytes,
            counters=counters,
            read_budget=read_budget,
            skipped_head=skipped_head,
        )
        pending_digest = (
            None
            if skipped_head
            else _live_passage_digest(
                handle,
                cached,
                entry,
                prefix,
                row is not None and unchanged,
                passages,
                counters,
            )
        )
        if not _catalogue_read_stable(
            handle, path, identity, metadata, source["metadata_identity"]
        ):
            raise _UnstableConversationSource(
                "conversation source or workspace metadata changed during read"
            )
    if passages is not None and not skipped_head:
        sections = _finish_live_passages(
            source, entry, sections, row, parsed, pending_digest, passages, counters
        )
    elif skipped_head:
        sections = [
            {**section, "timestamp": source["modified_at"]}
            if section.get("timestamp") is None
            else section
            for section in sections
        ]
    counters["pending_partial_sources"] += int(
        skipped_head or entry["cursor"] < identity["size"]
    )
    return sections, (
        cached if (skipped_head and valid) else (None if skipped_head else entry)
    )


def _archive_record_pointers(records: Any, line_count: int) -> dict[int, str]:
    if not isinstance(records, list) or len(records) > CATALOGUE_MAXIMUM_RECORDS:
        return {}
    pointers = {}
    previous_line = 0
    for record in records:
        if not isinstance(record, dict) or set(record) != {"line_number", "sha256"}:
            return {}
        line_number, digest = record["line_number"], record["sha256"]
        if (
            type(line_number) is not int
            or not previous_line < line_number <= line_count
            or not isinstance(digest, str)
            or not HEX64_PATTERN.fullmatch(digest)
        ):
            return {}
        pointers[line_number] = digest
        previous_line = line_number
    return pointers


def _archive_checkpoint_metadata_valid(entry: Any, source: Mapping[str, Any]) -> bool:
    if not isinstance(entry, dict) or set(entry) - {"archive_hmac"} != {
        "parser_version",
        "proof",
        "source_identity",
        "stream_sha256",
        "stream_bytes",
        "line_count",
        "parser_stats",
        "records",
        "checkpoint_sha256",
    }:
        return False
    parser_stats = entry["parser_stats"]
    digest = entry["stream_sha256"]
    return (
        entry["parser_version"] == ARCHIVE_CHECKPOINT_PARSER_VERSION
        and entry["proof"] == _catalogue_proof(source)
        and entry["source_identity"] == source["metadata_identity"]
        and type(entry["line_count"]) is int
        and 0 < entry["line_count"] < ZSTD_MAXIMUM_LINES
        and type(entry["stream_bytes"]) is int
        and entry["stream_bytes"] >= entry["line_count"]
        and isinstance(digest, str)
        and bool(HEX64_PATTERN.fullmatch(digest))
        and isinstance(parser_stats, dict)
        and set(parser_stats)
        == {"invalid_lines", "oversized_lines", "excluded_records"}
        and all(type(value) is int and value >= 0 for value in parser_stats.values())
        and sum(parser_stats.values()) <= entry["line_count"]
    )


_ARCHIVE_PROOF_LIMIT = 64
_ARCHIVE_SPANS_LIMIT = 4 * 1024 * 1024
_ARCHIVE_SPANS_OWNER = "anisguard-conversation-archive-spans-v1"
_ARCHIVE_SPANS_RANKING_VERSION = "anisguard-archive-ranking-v4"
_ARCHIVE_HOT_MAGIC = b"anisguard-conversation-archive-hot-v1\0"
_ARCHIVE_HOT_RANKING_VERSION = "selection-redaction-v3"
_ARCHIVE_HOT_LIMIT = 256 * 1024
_ARCHIVE_HOT_ACCOUNTING = (
    "compressed_sources_read",
    "compressed_retained_section_count",
    "compressed_retained_section_bytes",
)
# Change the envelope version when parsed section, redaction, facet, or echo
# normalization semantics change.
_ARCHIVE_PASSAGES_MAGIC = b"anisguard-conversation-archive-passages-v1\0"
_ARCHIVE_PASSAGES_LIMIT = 2 * ZSTD_MAXIMUM_RETAINED_SECTION_BYTES
_LIVE_PASSAGES_MAGIC = b"anisguard-conversation-live-passages-v1\0"
_LIVE_PASSAGES_LIMIT = 16 * 1024 * 1024


def _private_archive_bytes(path: Path, maximum: int) -> bytes | None:
    if os.name != "posix":
        return None
    flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
    with os.fdopen(os.open(path, flags), "rb") as handle:
        before = os.fstat(handle.fileno())
        if (
            not stat.S_ISREG(before.st_mode)
            or before.st_uid != os.getuid()
            or stat.S_IMODE(before.st_mode) != 0o600
            or before.st_nlink != 1
            or not 0 < before.st_size <= maximum
        ):
            return None
        raw = handle.read(maximum + 1)
        identity = _stat_identity(before)
        if (
            len(raw) == before.st_size
            and identity == _stat_identity(os.fstat(handle.fileno()))
            and identity == _stat_identity(path.stat(follow_symlinks=False))
        ):
            return raw
    return None


class _RankedSample(NamedTuple):
    ranked_count: int
    selection_count: int
    selection: list[dict]
    parser: dict
    receipt: dict
    identity: dict
    relationship_terms: set[str]
    relationship_sources: list[str]


class _ArchiveEnvelopeInvalidTag(ValueError):
    """The encrypted archive envelope did not authenticate."""


class _NativeArchiveAESGCM:
    # OpenSSL 3 public evp.h constants.
    _GET_TAG = 0x10
    _SET_TAG = 0x11
    _EVP_MAX_BLOCK_LENGTH = 32
    _TAG_BYTES = 16

    def __init__(self, key: bytes, backend):
        if type(key) is not bytes or len(key) != 32:
            raise ValueError("archive AES-256-GCM requires a 32-byte key")
        self._key = key
        self._backend = backend

    def encrypt(self, nonce: bytes, data: bytes, aad: bytes) -> bytes:
        return self._crypt(nonce, data, aad, True)

    def decrypt(self, nonce: bytes, data: bytes, aad: bytes) -> bytes:
        return self._crypt(nonce, data, aad, False)

    def _payload_size(
        self, nonce: bytes, data: bytes, aad: bytes, encrypt: bool
    ) -> int:
        if any(type(value) is not bytes for value in (nonce, data, aad)):
            raise TypeError("archive AES-256-GCM requires bytes")
        if len(nonce) != 12:
            raise ValueError("archive AES-256-GCM requires a 12-byte nonce")

        tag_bytes = self._TAG_BYTES
        size = len(data) if encrypt else len(data) - tag_bytes
        if size < 0:
            raise _ArchiveEnvelopeInvalidTag
        # Match the upper bound of the existing archive and live envelopes.
        if size > 16 * 1024 * 1024 or len(aad) > 16 * 1024 * 1024:
            raise ValueError("archive AES-256-GCM input exceeds its byte limit")
        return size

    def _crypt(self, nonce: bytes, data: bytes, aad: bytes, encrypt: bool) -> bytes:
        size = self._payload_size(nonce, data, aad, encrypt)
        lib, cipher, ctypes = self._backend
        output = ctypes.create_string_buffer(size + self._EVP_MAX_BLOCK_LENGTH)
        final = ctypes.create_string_buffer(self._EVP_MAX_BLOCK_LENGTH)
        written = ctypes.c_int()
        error_mark = lib.ERR_set_mark()
        context = lib.EVP_CIPHER_CTX_new()
        try:
            if (
                not context
                or lib.EVP_CipherInit_ex2(
                    context, cipher, self._key, nonce, int(encrypt), None
                )
                != 1
            ):
                raise ValueError("archive AES-256-GCM initialization failed")
            if (
                aad
                and lib.EVP_CipherUpdate(
                    context, None, ctypes.byref(written), aad, len(aad)
                )
                != 1
            ):
                raise ValueError("archive AES-256-GCM associated data failed")
            if (
                lib.EVP_CipherUpdate(context, output, ctypes.byref(written), data, size)
                != 1
                or written.value != size
            ):
                raise ValueError("archive AES-256-GCM payload failed")
            return self._finish(context, data, output, final, size, encrypt)
        finally:
            if not encrypt:
                lib.OPENSSL_cleanse(output, ctypes.sizeof(output))
                lib.OPENSSL_cleanse(final, ctypes.sizeof(final))
            lib.EVP_CIPHER_CTX_free(context)
            if error_mark:
                lib.ERR_pop_to_mark()
            else:
                lib.ERR_clear_error()

    def _finish(self, context, data, output, final, size, encrypt):
        """Return payload bytes only after authenticated finalization."""
        lib, _, ctypes = self._backend
        written = ctypes.c_int()
        tag_bytes = self._TAG_BYTES
        if (
            not encrypt
            and lib.EVP_CIPHER_CTX_ctrl(
                context, self._SET_TAG, tag_bytes, ctypes.c_char_p(data[-tag_bytes:])
            )
            != 1
        ):
            raise ValueError("archive AES-256-GCM tag setup failed")
        if lib.EVP_CipherFinal_ex(context, final, ctypes.byref(written)) != 1:
            if not encrypt:
                raise _ArchiveEnvelopeInvalidTag
            raise ValueError("archive AES-256-GCM finalization failed")
        if written.value != 0:
            raise ValueError("archive AES-256-GCM returned unexpected final bytes")
        if encrypt:
            if (
                lib.EVP_CIPHER_CTX_ctrl(
                    context, self._GET_TAG, tag_bytes, ctypes.byref(output, size)
                )
                != 1
            ):
                raise ValueError("archive AES-256-GCM tag extraction failed")
            size += tag_bytes
        # Never construct or return the plaintext bytes before tag verification.
        return ctypes.string_at(output, size)


def _native_archive_aesgcm():
    """Use the optional OpenSSL 3 system library on Linux."""
    if not sys.platform.startswith("linux"):
        return None
    try:
        import ctypes

        lib = ctypes.CDLL("libcrypto.so.3")
        pointer, number, bytes_pointer = ctypes.c_void_p, ctypes.c_int, ctypes.c_char_p
        int_pointer = ctypes.POINTER(number)
        signatures = {
            "EVP_aes_256_gcm": (pointer, []),
            "EVP_CIPHER_CTX_new": (pointer, []),
            "EVP_CIPHER_CTX_free": (None, [pointer]),
            "EVP_CipherInit_ex2": (
                number,
                [pointer, pointer, bytes_pointer, bytes_pointer, number, pointer],
            ),
            "EVP_CipherUpdate": (
                number,
                [pointer, pointer, int_pointer, bytes_pointer, number],
            ),
            "EVP_CipherFinal_ex": (number, [pointer, pointer, int_pointer]),
            "EVP_CIPHER_CTX_ctrl": (number, [pointer, number, number, pointer]),
            "OPENSSL_cleanse": (None, [pointer, ctypes.c_size_t]),
            "ERR_set_mark": (number, []),
            "ERR_pop_to_mark": (number, []),
            "ERR_clear_error": (None, []),
        }
        for name, (result, arguments) in signatures.items():
            operation = getattr(lib, name)
            operation.restype = result
            operation.argtypes = arguments
    except (ImportError, OSError, AttributeError):
        return None

    cipher = lib.EVP_aes_256_gcm()
    if not cipher:
        return None
    backend = lib, cipher, ctypes
    # GCM submission to NIST, revised specification, test case 14.
    # Require a working provider for both directions before selecting it.
    probe = _NativeArchiveAESGCM(bytes(32), backend)
    nonce, plaintext = bytes(12), bytes(16)
    expected = bytes.fromhex(
        "cea7403d4d606b6e074ec5d3baf39d18d0d1c8a799996bf0265b98b5d48ab919"
    )
    try:
        if probe.encrypt(nonce, plaintext, b"") != expected:
            return None
        if probe.decrypt(nonce, expected, b"") != plaintext:
            return None
    except ValueError:
        return None
    return lambda key: _NativeArchiveAESGCM(key, backend), _ArchiveEnvelopeInvalidTag


@lru_cache(maxsize=1)
def _archive_hot_crypto():
    native = _native_archive_aesgcm()
    if native is not None:
        return native
    try:
        from cryptography.exceptions import InvalidTag
        from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    except (ImportError, OSError):
        return None
    return AESGCM, InvalidTag


def _archive_envelope_cipher(key: bytes | None, aad: bytes):
    crypto = _archive_hot_crypto() if key is not None else None
    if crypto is None:
        return None
    AESGCM, invalid_tag = crypto
    return AESGCM(hmac.digest(key, aad, "sha256")), invalid_tag


class _SealedSamplerMemo:
    """Private, optional generated metadata. A bad preimage remains untouched."""

    maximum_bytes = 3 * 1024 * 1024

    def __init__(self, repo: Path, kind: str, scope: list):
        self.preimage = None
        self.writable = False
        self.cipher = None
        self.magic = f"anisguard-conversation-{kind}-v1\0".encode("ascii")
        self.aad = self.magic + _canonical_json([str(repo), scope])
        try:
            directory = _guard_repository_path(
                repo, repo / ".agents/working", "conversation sampler memo"
            )
            self.path = _guard_repository_path(
                repo,
                directory / f"conversation-{kind}-v1.bin",
                "conversation sampler memo",
            )
            key_state = _archive_checkpoint_key(
                repo, directory / "conversation-archive-checkpoint.key", create=False
            )
            self.cipher = _archive_envelope_cipher(
                key_state[0] if key_state is not None else None, self.aad
            )
        except (OSError, ConversationInsightError):
            return
        self.writable = (
            self.cipher is not None
            and os.environ.get("ANISGUARD_CONNECTED_SCOPE_READ_ONLY") != "1"
        )

    def read(self):
        if self.cipher is None:
            return {}
        aes, invalid_tag = self.cipher
        try:
            raw = _private_archive_bytes(self.path, self.maximum_bytes)
            if raw is not None and raw.startswith(self.magic):
                start = len(self.magic)
                row = json.loads(
                    aes.decrypt(raw[start : start + 12], raw[start + 12 :], self.aad)
                )
                if isinstance(row, dict):
                    self.preimage = raw
                    return row
        except FileNotFoundError:
            return {}
        except (OSError, ValueError, RecursionError, invalid_tag):
            pass
        self.writable = False
        return {}

    def write(self, row):
        if not self.writable:
            return
        try:
            serialized = json.dumps(
                row, ensure_ascii=False, separators=(",", ":")
            ).encode()
            if len(serialized) + len(self.magic) + 28 > self.maximum_bytes:
                return
            nonce = os.urandom(12)
            raw = (
                self.magic + nonce + self.cipher[0].encrypt(nonce, serialized, self.aad)
            )
            lock = self.path.with_suffix(".lock")
            with _transaction_lock(lock, reclaim_dead_generated=True):
                if self.preimage is None:
                    _atomic_create(self.path, raw)
                elif (
                    _private_archive_bytes(self.path, self.maximum_bytes)
                    == self.preimage
                ):
                    _atomic_write(self.path, raw)
        except (OSError, ValueError, RecursionError):
            return


def _archive_hot_file_hash(
    source: Mapping[str, Any],
    accounting: dict,
    deadline: float,
    cancelled=None,
) -> str:
    if cancelled is not None and cancelled.is_set():
        raise _ArchiveReplayUnavailable
    path = Path(source["source_path"])
    identity = source["metadata_identity"]
    if _catalogue_source_identity(path) != identity:
        raise _ArchiveReplayUnavailable
    flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
    with os.fdopen(os.open(path, flags), "rb", buffering=0) as handle:
        before = os.fstat(handle.fileno())
        if not stat.S_ISREG(before.st_mode) or _stat_identity(before) != identity:
            raise _ArchiveReplayUnavailable
        digest = hashlib.sha256()
        remaining = identity["size"]
        while remaining:
            if time.monotonic() >= deadline or (
                cancelled is not None and cancelled.is_set()
            ):
                raise _ArchiveReplayUnavailable
            chunk = handle.read(min(1024 * 1024, remaining))
            if not chunk:
                raise _ArchiveReplayUnavailable
            remaining -= len(chunk)
            accounting["sha256_bytes_read"] += len(chunk)
            digest.update(chunk)
        if _stat_identity(os.fstat(handle.fileno())) != identity:
            raise _ArchiveReplayUnavailable
    if _catalogue_source_identity(path) != identity:
        raise _ArchiveReplayUnavailable
    return digest.hexdigest()


def _archive_hot_source_hashes(
    sources: list,
    accounting: dict,
    deadline: float,
    cancelled=None,
) -> list[str] | None:
    def hash_one(job):
        index, source = job
        read = {"sha256_bytes_read": 0}
        try:
            digest = _archive_hot_file_hash(source, read, deadline, cancelled)
        except (OSError, _UnstableConversationSource, _ArchiveReplayUnavailable):
            digest = None
        return index, digest, read["sha256_bytes_read"]

    jobs = sorted(
        enumerate(sources), key=lambda job: -job[1]["metadata_identity"]["size"]
    )
    reads = _run_archive_hash_jobs(jobs, hash_one)
    accounting["sha256_bytes_read"] += sum(size for _, _, size in reads)
    if any(digest is None for _, digest, _ in reads) or not _archive_sources_stable(
        sources
    ):
        return None
    return [digest for _, digest, _ in sorted(reads)]


def _run_archive_hash_jobs(jobs, hash_one):
    if (
        len(jobs) < 2
        or sum(job[1]["metadata_identity"]["size"] for job in jobs) < 4 * 1024 * 1024
    ):
        return list(map(hash_one, jobs))
    from concurrent.futures import ThreadPoolExecutor

    workers = max(1, min(4, len(jobs), (os.cpu_count() or 1) - 1))
    with ThreadPoolExecutor(max_workers=workers) as pool:
        if _start_archive_workers(pool, workers):
            return list(pool.map(hash_one, jobs))
    return list(map(hash_one, jobs))


def _archive_sources_stable(sources) -> bool:
    try:
        return all(
            _catalogue_source_identity(Path(source["source_path"]))
            == source["metadata_identity"]
            for source in sources
        )
    except _UnstableConversationSource:
        return False


def _archive_proof_sources(sources):
    return [
        {key: source[key] for key in ("source_path", "metadata_identity")}
        for source in sources
    ]


class _ArchiveHotWindow:
    """Authenticate bounded excerpts and prove the original archive roster."""

    def __init__(self, repo: Path, query_signature, cutoff_ns, deadline):
        self.repo = repo
        self.query_signature = query_signature
        self.cutoff_ns = cutoff_ns
        self.deadline = deadline
        self.accounting = {"sha256_bytes_read": 0}
        self.discovery = {}
        self.sources = []
        self.prefetch = None
        self.directory = _guard_repository_path(
            repo, repo / ".agents/working", "conversation archive hot cache"
        )
        self.path = _guard_repository_path(
            repo,
            self.directory / "conversation-archive-hot-v1.bin",
            "conversation archive hot cache",
        )
        self.aad = _ARCHIVE_HOT_MAGIC + os.fsencode(repo)

    def _cipher(self):
        key_state = _archive_checkpoint_key(
            self.repo,
            self.directory / "conversation-archive-checkpoint.key",
            create=False,
        )
        return _archive_envelope_cipher(
            key_state[0] if key_state is not None else None, self.aad
        )

    def _load(self) -> tuple[bytes | None, dict | None]:
        try:
            raw = _private_archive_bytes(self.path, _ARCHIVE_HOT_LIMIT)
        except FileNotFoundError:
            return None, None
        cipher = self._cipher()
        header = len(_ARCHIVE_HOT_MAGIC)
        if raw is None or cipher is None or not raw.startswith(_ARCHIVE_HOT_MAGIC):
            raise _ArchiveReplayUnavailable
        aes, invalid_tag = cipher
        try:
            data = aes.decrypt(raw[header : header + 12], raw[header + 12 :], self.aad)
            row = json.loads(data)
        except (ValueError, RecursionError, invalid_tag) as exc:
            raise _ArchiveReplayUnavailable from exc
        if not isinstance(row, dict):
            raise _ArchiveReplayUnavailable
        return raw, row

    def _catalogue_fingerprint(self) -> tuple[str, int]:
        checks = [
            ("conversation-catalogue-v1.json", CATALOGUE_MAXIMUM_BYTES),
            ("conversation-archive-spans-v1.json", _ARCHIVE_SPANS_LIMIT),
        ]
        digests = []
        bytes_read = 0
        for filename, maximum in checks:
            path = _guard_repository_path(
                self.repo, self.directory / filename, filename
            )
            raw = _private_archive_bytes(path, maximum)
            if raw is None:
                raise _ArchiveReplayUnavailable
            digests.append(_sha256(raw))
            bytes_read += len(raw)
        data = [
            self.discovery["roots"],
            self.discovery["sources"],
            self.sources,
            digests,
        ]
        return _sha256(_canonical_json(data)), bytes_read

    def _matching_row(self, roots):
        try:
            _, row = self._load()
            expected = (self.query_signature, self.cutoff_ns)
            if row is None or (row["query_signature"], row["cutoff_ns"]) != expected:
                return None
            if row["roots"] != {name: str(path) for name, path in roots.items()}:
                return None
            archive_root = roots["codex_archived_sessions"]
            live_root = roots["codex_sessions"]
            if not all(
                Path(source["source_path"]).parent == archive_root
                or Path(source["source_path"]).is_relative_to(live_root)
                for source in row["proof_sources"]
            ):
                return None
            return row
        except (OSError, KeyError, ValueError, _ArchiveReplayUnavailable):
            return None

    def prepare_proof(self, source_roots, rosters, cancelled):
        row = self._matching_row(source_roots)
        if row is not None:
            cached = row["proof_sources"]
            rosters["cached"] = cached
            if "current" in rosters and rosters["current"] != cached:
                return
            if cancelled.is_set() or time.monotonic() >= self.deadline:
                return
            proven = _archive_hot_stat_proof(row)
            if proven is not None:
                self.prefetch = (row, proven, True)
                return
            # A miss still needs time for ordinary discovery and extraction.
            proof_deadline = min(self.deadline, time.monotonic() + 0.25)
            digests = _archive_hot_source_hashes(
                cached, self.accounting, proof_deadline, cancelled
            )
            self.prefetch = (row, digests, False)

    def bind(self, discovery, sources):
        self.discovery = discovery
        self.sources = sources

    def _proof_sources(self):
        return _archive_proof_sources(self.sources)

    def read(self) -> _RankedSample | None:
        if self.prefetch is None:
            return None
        row, digests, stat_proof = self.prefetch
        try:
            if (
                digests != row["compressed_sha256"]
                or self._proof_sources() != row["proof_sources"]
            ):
                return None
            catalogue, bytes_read = self._catalogue_fingerprint()
            if catalogue != row["catalogue_fingerprint"]:
                return None
            if not _archive_sources_stable(self.sources):
                return None
            return self._replay(row, bytes_read, stat_proof)
        except (OSError, KeyError, ValueError, _ArchiveReplayUnavailable):
            return None

    def _replay(self, row, bytes_read, stat_proof) -> _RankedSample:
        receipt = _sample_counters(self.sources, self.discovery, None)
        receipt.update(row["accounting"])
        receipt.update(
            archive_checkpoint_proofs_written=False,
            actual_source_bytes_read=receipt["metadata_bytes_read"],
            catalogue_bytes_read=bytes_read,
            compressed_hot_window_hit=True,
            compressed_hot_window_written=False,
            compressed_hot_stat_identity_reused=stat_proof,
            compressed_source_text_persisted=True,
            compressed_stream_digests_reused=len(self.sources),
            invalid_cache_rebuilt=False,
        )
        receipt["compressed_parser_stats"].update(row["parser"])
        return _RankedSample(
            row["ranked_count"],
            row["selection_count"],
            row["selection"],
            row["parser"],
            receipt,
            row["identity"],
            set(row["relationship_terms"]),
            row["relationship_sources"],
        )

    def write(self, sample: _RankedSample) -> bool:
        receipt = sample.receipt
        if (
            os.environ.get("ANISGUARD_CONNECTED_SCOPE_READ_ONLY") == "1"
            or receipt["compressed_sources_read"] != len(self.sources)
            or receipt["compressed_sources_omitted_during_read"]
            or not sample.selection
        ):
            return False
        try:
            return self._store(sample)
        except (OSError, ValueError, _ArchiveReplayUnavailable):
            return False

    def _store(self, sample: _RankedSample) -> bool:
        cipher = self._cipher()
        if cipher is None:
            return False
        lock = _guard_repository_path(
            self.repo,
            self.directory / "conversation-archive-hot-v1.lock",
            "archive hot lock",
        )
        with _transaction_lock(lock, reclaim_dead_generated=True):
            before, _ = self._load()
            catalogue, _ = self._catalogue_fingerprint()
            digests = _archive_hot_source_hashes(
                self.sources, self.accounting, self.deadline
            )
            if digests is None:
                return False
            data = _canonical_json(
                {
                    "query_signature": self.query_signature,
                    "cutoff_ns": self.cutoff_ns,
                    "roots": self.discovery["roots"],
                    "proof_sources": self._proof_sources(),
                    "catalogue_fingerprint": catalogue,
                    "compressed_sha256": digests,
                    "ranked_count": sample.ranked_count,
                    "selection_count": sample.selection_count,
                    "selection": sample.selection,
                    "parser": sample.parser,
                    "identity": sample.identity,
                    "relationship_terms": sorted(sample.relationship_terms),
                    "relationship_sources": sample.relationship_sources,
                    "accounting": {
                        name: sample.receipt[name] for name in _ARCHIVE_HOT_ACCOUNTING
                    },
                }
            )
            nonce = os.urandom(12)
            raw = _ARCHIVE_HOT_MAGIC + nonce + cipher[0].encrypt(nonce, data, self.aad)
            if len(raw) > _ARCHIVE_HOT_LIMIT:
                return False
            if before is None:
                _atomic_create(self.path, raw)
            elif _private_archive_bytes(self.path, _ARCHIVE_HOT_LIMIT) == before:
                _atomic_write(self.path, raw)
            else:
                return False
        return True


def _archive_passage_projection(section: dict) -> dict:
    if "_archive_passage" in section:
        return section
    text = section["text"]
    redacted, count = _redact_sensitive(text)
    echo = (
        _sha256(_normalized_text(_strip_request_envelope(text)).encode("utf-8"))
        if section["role"] == "user"
        else None
    )
    terms = sorted(_query_terms(redacted))
    subjects = (
        sorted(_relevance_terms(redacted))
        if "/" in redacted or ":\\" in redacted
        else None
    )
    return {
        **section,
        "text": redacted,
        "_archive_passage": {
            "redactions": count,
            "facets": _work_facets(text, section["role"]),
            "echo": echo,
            "query_terms": terms,
            "subject_terms": subjects,
            "content_sha256": _sha256(redacted.encode("utf-8")),
        },
    }


class _LivePrefixDigests:
    """Verify old SHA-256 rows and upgrade them during the same source read."""

    def __init__(self, legacy_digest=None, *, upgrade=False):
        self.expected_legacy = legacy_digest
        self.legacy = hashlib.sha256() if legacy_digest is not None else None
        self.current = (
            hashlib.blake2b(digest_size=32, person=b"AnisLivePrefix1")
            if self.legacy is None or upgrade
            else None
        )

    def update(self, chunk):
        if self.legacy is not None:
            self.legacy.update(chunk)
        if self.current is not None:
            self.current.update(chunk)

    def matches(self, current_digest):
        if self.legacy is None:
            return self.current.hexdigest() == current_digest
        verified = self.legacy.hexdigest() == self.expected_legacy
        # The old digest only attests the old cursor. Only the current digest
        # is extended over new bytes when the upgraded evidence can be saved.
        self.legacy = None
        return verified


def _live_prefix_hash(handle, end, counters, *, digest=None, start=0):
    digest = _LivePrefixDigests() if digest is None else digest
    handle.seek(start)
    remaining = end - start
    while remaining:
        chunk = handle.read(min(256 * 1024, remaining))
        counters["live_passage_cache"]["prefix_bytes_read"] += len(chunk)
        if not chunk:
            raise _UnstableConversationSource("conversation prefix changed during read")
        remaining -= len(chunk)
        digest.update(chunk)
    return digest


class _LivePassages:
    """Authenticate redacted live passages and the precise catalogue they cover."""

    def __init__(self, repo, path, key, header, *, read_only, accounting):
        self.path = path
        self.aad = _LIVE_PASSAGES_MAGIC + _canonical_json(header)
        self.cipher = _archive_envelope_cipher(key, self.aad)
        self.writable = not read_only and self.cipher is not None
        self.accounting = accounting
        self.preimage = None
        self.rows = {}
        self.updates = {}
        if self.cipher is None:
            return
        aes, invalid_tag = self.cipher
        try:
            _guard_repository_path(repo, path, "live conversation passages")
            raw = _private_archive_bytes(path, _LIVE_PASSAGES_LIMIT)
            if raw is not None and raw.startswith(_LIVE_PASSAGES_MAGIC):
                start = len(_LIVE_PASSAGES_MAGIC)
                decoded = json.loads(
                    aes.decrypt(raw[start : start + 12], raw[start + 12 :], self.aad)
                )
                if isinstance(decoded, dict) and len(decoded) <= _ARCHIVE_PROOF_LIMIT:
                    self.preimage, self.rows = raw, decoded
                    self.accounting["cache_bytes_read"] = len(raw)
                    return
        except FileNotFoundError:
            return
        except (OSError, ValueError, RecursionError, invalid_tag):
            pass
        self.writable = False

    def get(self, source, entry):
        row = self.rows.get(source["source_path"])
        if not isinstance(row, dict):
            return None
        digest = row.get(
            "guard_sha256",
            row.get("prefix_blake2b256", row.get("prefix_sha256")),
        )
        return (
            row
            if row.get("entry") == entry
            and isinstance(row.get("sections"), list)
            and isinstance(digest, str)
            and HEX64_PATTERN.fullmatch(digest)
            else None
        )

    def remember(self, source, entry, sections, guard_sha256, *, head_sha=None):
        projected = [_archive_passage_projection(section) for section in sections]
        if any(
            PRIVATE_KEY_BEGIN_PATTERN.search(section["text"]) for section in projected
        ):
            # Incomplete key material cannot safely enter a generated cache.
            return projected
        row = {
            "entry": entry,
            "guard_sha256": guard_sha256,
            "prefix_blake2b256": guard_sha256,
            "sections": projected,
        }
        if isinstance(head_sha, str) and HEX64_PATTERN.fullmatch(head_sha):
            row["head_sha256"] = head_sha
        self.updates[source["source_path"]] = row
        return projected

    def save(self, active):
        if not self.updates:
            return
        rows = {
            path: row
            for path, row in (self.rows | self.updates).items()
            if active.get(path) == row["entry"]
        }
        try:
            # Prefer newly parsed rows when the bounded window is full.
            while rows:
                plaintext = json.dumps(
                    rows, ensure_ascii=False, separators=(",", ":")
                ).encode()
                if (
                    len(plaintext) + len(_LIVE_PASSAGES_MAGIC) + 28
                    <= _LIVE_PASSAGES_LIMIT
                ):
                    break
                evict = next(
                    (path for path in rows if path not in self.updates),
                    next(iter(rows)),
                )
                del rows[evict]
            if not rows:
                return
            nonce = os.urandom(12)
            raw = (
                _LIVE_PASSAGES_MAGIC
                + nonce
                + self.cipher[0].encrypt(nonce, plaintext, self.aad)
            )
            if self.preimage is None:
                _atomic_create(self.path, raw)
            elif (
                _private_archive_bytes(self.path, _LIVE_PASSAGES_LIMIT) == self.preimage
            ):
                _atomic_write(self.path, raw)
            else:
                return
        except (OSError, ValueError, RecursionError):
            return
        self.accounting["sources_written"] = len(self.updates.keys() & rows.keys())


class _ArchivePassages:
    """Reuse redacted ranking inputs from an authenticated, fully sampled archive."""

    def __init__(self, repo: Path, path: Path, key: bytes | None, *, read_only: bool):
        self.path = path
        self.repo = repo
        self.aad = (
            _ARCHIVE_PASSAGES_MAGIC
            + ARCHIVE_CHECKPOINT_PARSER_VERSION.encode("ascii")
            + b"\0"
            + os.fsencode(repo)
        )
        self.cipher = _archive_envelope_cipher(key, self.aad)
        self.entries: dict[str, dict] = {}
        self.pending: dict[str, tuple[Mapping[str, Any], dict]] = {}
        self.preimage: bytes | None = None
        self.writable = self.cipher is not None and not read_only
        self.pending_bytes = 0
        self.logical_bytes = 0
        self.accounting = {
            "sha256_bytes_read": 0,
            "cache_bytes_read": 0,
            "sources_replayed": 0,
            "sources_written": 0,
        }
        if self.cipher is not None:
            self._load()

    def _load(self) -> None:
        assert self.cipher is not None
        aes, invalid_tag = self.cipher
        try:
            _guard_repository_path(
                self.repo, self.path, "conversation archive passages"
            )
            raw = _private_archive_bytes(self.path, _ARCHIVE_PASSAGES_LIMIT)
            if raw is None or not raw.startswith(_ARCHIVE_PASSAGES_MAGIC):
                self.writable = False
                return
            self.accounting["cache_bytes_read"] = len(raw)
            header = len(_ARCHIVE_PASSAGES_MAGIC)
            plaintext = aes.decrypt(
                raw[header : header + 12], raw[header + 12 :], self.aad
            )
            rows = json.loads(plaintext)
        except FileNotFoundError:
            return
        except (OSError, ValueError, RecursionError, invalid_tag):
            self.writable = False
            return
        if isinstance(rows, dict) and len(rows) <= _ARCHIVE_PROOF_LIMIT:
            self.preimage = raw
            self.entries = rows
        else:
            self.writable = False

    @staticmethod
    def _source_key(source: Mapping[str, Any]) -> list:
        return [source["source_path"], source["metadata_identity"]]

    def get(self, checkpoint: _ArchiveCheckpoint) -> dict | None:
        if not checkpoint.reuse_digest or checkpoint.previous is None:
            return None
        if not _archive_source_stat_settled(checkpoint.source, time.time_ns()):
            return None
        row = self.entries.get(checkpoint.previous["checkpoint_sha256"])
        if not isinstance(row, dict) or row.get("source") != self._source_key(
            checkpoint.source
        ):
            return None
        proof = row.get("compressed_sha256")
        if (
            not isinstance(proof, str)
            or not HEX64_PATTERN.fullmatch(proof)
            or not isinstance(row.get("sections"), list)
            or type(row.get("retained_bytes")) is not int
            or row["retained_bytes"] < 0
        ):
            return None
        if not _archive_sources_stable([checkpoint.source]):
            return None
        return row

    def replay(self, checkpoint, available_bytes, deadline, counters):
        if time.monotonic() >= deadline:
            return None
        row = self.get(checkpoint)
        if row is None:
            return None
        entry = checkpoint.previous
        assert entry is not None
        found = row["sections"]
        text_bytes = row["retained_bytes"]
        if (
            entry["stream_bytes"] >= available_bytes
            or counters["compressed_retained_section_count"] + len(found)
            > ZSTD_MAXIMUM_RETAINED_SECTIONS
            or counters["compressed_retained_section_bytes"] + text_bytes
            > ZSTD_MAXIMUM_RETAINED_SECTION_BYTES
        ):
            return None
        self.logical_bytes += entry["stream_bytes"]
        self.accounting["sources_replayed"] += 1
        _account_indexed_archive(entry, found, text_bytes, counters)
        return found, entry

    def can_populate(self, source: Mapping[str, Any]) -> bool:
        return (
            self.writable
            and len(self.entries) + len(self.pending) < _ARCHIVE_PROOF_LIMIT
            and len(self.preimage or b"") + self.pending_bytes < _ARCHIVE_PASSAGES_LIMIT
            and _archive_source_stat_settled(source, time.time_ns())
        )

    def remember(self, source, entry, sections, *, deadline: float) -> None:
        if (
            entry is None
            or time.monotonic() >= deadline
            or not self.can_populate(source)
            or "archive_hmac" not in entry
        ):
            return
        try:
            row = {
                "source": self._source_key(source),
                "retained_bytes": sum(
                    len(section["text"].encode("utf-8")) for section in sections
                ),
                "sections": [
                    _archive_passage_projection(section) for section in sections
                ],
            }
            size = len(_canonical_json(row)) + 150
        except (ValueError, RecursionError):
            return
        if (
            len(self.preimage or b"") + self.pending_bytes + size
            < _ARCHIVE_PASSAGES_LIMIT
        ):
            self.pending[entry["checkpoint_sha256"]] = (source, row)
            self.pending_bytes += size

    def save(
        self, checkpoints, deadline: float, *, max_hash_bytes: int | None = None
    ) -> None:
        if not self.pending or time.monotonic() >= deadline:
            return
        try:
            self._store(checkpoints, deadline, max_hash_bytes=max_hash_bytes)
        except (OSError, ValueError, RecursionError):
            return

    def _store(
        self, checkpoints, deadline: float, *, max_hash_bytes: int | None = None
    ) -> None:
        assert self.cipher is not None
        active = {entry["checkpoint_sha256"] for entry in checkpoints.values()}
        pending = {
            digest: pair for digest, pair in self.pending.items() if digest in active
        }
        if max_hash_bytes is not None:
            fitted = {}
            used = 0
            for digest, (source, row) in pending.items():
                size = int(source.get("metadata_identity", {}).get("size", 0))
                if used + size > max_hash_bytes:
                    continue
                fitted[digest] = (source, row)
                used += size
            pending = fitted
        if not pending:
            return
        # Complete original compressed-byte proof, independent of the
        # decoded stream proof collected by the full parser.
        sources = [source for source, _ in pending.values()]
        digests = _archive_hot_source_hashes(sources, self.accounting, deadline)
        if digests is None:
            return
        kept = {digest: row for digest, row in self.entries.items() if digest in active}
        for (checkpoint_digest, (_, row)), source_digest in zip(
            pending.items(), digests, strict=True
        ):
            kept[checkpoint_digest] = {**row, "compressed_sha256": source_digest}
        nonce = os.urandom(12)
        sealed = self.cipher[0].encrypt(nonce, _canonical_json(kept), self.aad)
        raw = _ARCHIVE_PASSAGES_MAGIC + nonce + sealed
        if len(raw) > _ARCHIVE_PASSAGES_LIMIT:
            return
        path = _guard_repository_path(
            self.repo, self.path, "conversation archive passages"
        )
        if self.preimage is None:
            _atomic_create(path, raw)
        elif _private_archive_bytes(path, _ARCHIVE_PASSAGES_LIMIT) == self.preimage:
            _atomic_write(path, raw)
        else:
            return
        self.accounting["sources_written"] = len(pending)


class _ArchiveSpans:
    """Keep private, authenticated offsets separate from the shared catalogue."""

    def __init__(self, repo: Path, path: Path, key: bytes | None, *, read_only: bool):
        self.path = path
        self.repo = repo
        self.key = key
        self.entries: dict[str, Any] = {}
        self.preimage: bytes | None = None
        self.writable = False
        if key is None:
            return
        try:
            _guard_repository_path(repo, path, "conversation archive spans")
            raw = _private_archive_bytes(path, _ARCHIVE_SPANS_LIMIT)
            self._load(raw)
        except FileNotFoundError:
            self.writable = True
        except (OSError, ValueError, RecursionError):
            pass
        if read_only:
            self.writable = False

    def _load(self, raw: bytes | None) -> None:
        if raw is None:
            return
        state = json.loads(raw)
        if (
            not isinstance(state, dict)
            or state.get("generated_by") != _ARCHIVE_SPANS_OWNER
            or state.get("repo_scope") != str(self.repo)
        ):
            return
        entries = state.get("entries")
        if isinstance(entries, dict) and len(entries) <= _ARCHIVE_PROOF_LIMIT:
            self.preimage = raw
            self.entries = entries
            self.writable = True

    def sign(self, digest: str, spans: list) -> str:
        assert self.key is not None
        return hmac.new(
            self.key,
            b"anisguard-archive-spans-v1:" + _canonical_json([digest, spans]),
            "sha256",
        ).hexdigest()

    def get(self, entry: Mapping[str, Any], max_line: int) -> list | None:
        digest = entry["checkpoint_sha256"]
        row = self.entries.get(digest)
        if self.key is None or not isinstance(row, dict):
            return None
        positions, signature = row.get("spans"), row.get("signature")
        if (
            not isinstance(positions, list)
            or len(positions) != len(entry["records"])
            or not isinstance(signature, str)
            or not HEX64_PATTERN.fullmatch(signature)
        ):
            return None
        end = 0
        result = []
        for record, pair in zip(entry["records"], positions, strict=True):
            if not isinstance(pair, list) or len(pair) != 2:
                return None
            offset, size = pair
            if (
                type(offset) is not int
                or type(size) is not int
                or not end <= offset
                or not 1 <= size <= max_line
                or offset + size > entry["stream_bytes"]
            ):
                return None
            end = offset + size
            result.append((record["line_number"], offset, size))
        if not hmac.compare_digest(signature, self.sign(digest, positions)):
            return None
        return result

    def ranking_signature(self, digest: str, payload: bytes) -> str:
        assert self.key is not None
        return hmac.new(
            self.key,
            _ARCHIVE_SPANS_RANKING_VERSION.encode("ascii")
            + b":"
            + digest.encode("ascii")
            + b":"
            + payload,
            "sha256",
        ).hexdigest()

    def get_ranking(self, entry: Mapping[str, Any]) -> list | None:
        digest = entry["checkpoint_sha256"]
        row = self.entries.get(digest)
        if self.key is None or not isinstance(row, dict):
            return None
        payload, signature = row.get("ranking"), row.get("ranking_signature")
        if (
            not isinstance(payload, str)
            or not isinstance(signature, str)
            or not HEX64_PATTERN.fullmatch(signature)
        ):
            return None
        try:
            raw = payload.encode("utf-8")
            if not hmac.compare_digest(signature, self.ranking_signature(digest, raw)):
                return None
            ranking = json.loads(raw)
        except (ValueError, UnicodeError, RecursionError):
            return None
        if (
            not isinstance(ranking, list)
            or len(ranking) > ZSTD_MAXIMUM_RETAINED_SECTIONS
        ):
            return None
        return ranking

    def _add_ranking(self, digest: str, sections: list[dict]) -> None:
        if self.key is None or digest not in self.entries:
            return
        if not all(_archive_ranking_is_stable(section) for section in sections):
            return
        features = [
            _archive_section_features(self.key, section) for section in sections
        ]
        payload = _canonical_json(features)
        if len(payload) > _ARCHIVE_SPANS_LIMIT // 2:
            return
        row = self.entries[digest]
        row.update(
            ranking=payload.decode("utf-8"),
            ranking_signature=self.ranking_signature(digest, payload),
        )

    def put(self, checkpoint: _ArchiveCheckpoint, sections: list[dict]) -> None:
        entry = checkpoint.entry
        if not self.writable or entry is None:
            return
        digest = entry["checkpoint_sha256"]
        if checkpoint.replayed_spans:
            # Upgrade legacy safe offsets after a complete reread.
            if self.get_ranking(entry) is None:
                self._add_ranking(digest, sections)
            return
        positions = checkpoint.positions
        if len(positions) == len(entry["records"]):
            self.entries[digest] = {
                "spans": positions,
                "signature": self.sign(digest, positions),
            }
            self._add_ranking(digest, sections)

    def save(self, entries: Mapping[str, Any]) -> None:
        if not self.writable:
            return
        keep = {
            digest: self.entries[digest]
            for entry in entries.values()
            if (digest := entry["checkpoint_sha256"]) in self.entries
        }
        if not keep:
            return
        try:
            raw = (
                _canonical_json(
                    {
                        "generated_by": _ARCHIVE_SPANS_OWNER,
                        "repo_scope": str(self.repo),
                        "entries": keep,
                    }
                )
                + b"\n"
            )
        except (UnicodeError, RecursionError):
            return
        if raw == self.preimage or len(raw) > _ARCHIVE_SPANS_LIMIT:
            return
        try:
            _guard_repository_path(self.repo, self.path, "conversation archive spans")
            if self.preimage is None:
                _atomic_create(self.path, raw)
            elif (
                _private_archive_bytes(self.path, _ARCHIVE_SPANS_LIMIT) == self.preimage
            ):
                _atomic_write(self.path, raw)
        except (OSError, ConversationInsightError):
            return


def _archive_feature_hash(key: bytes, value: str) -> int:
    """Keep query-comparable keyed integers, never words or snippets."""
    return int.from_bytes(
        hashlib.blake2b(
            value.encode("utf-8"), key=key, digest_size=8, person=b"anisguard-rank1"
        ).digest(),
        "big",
    )


def _archive_phrase_parts(value: str) -> set[str]:
    words = re.findall(r"(?<=\s)\S+(?=\s)", value)
    # If the full query occurs anywhere, its interior words and their
    # adjacency must occur too. This is only a filter for definite misses.
    return set(words) | {a + "\0" + b for a, b in zip(words, words[1:])}


def _request_echo_hash(key: bytes, text: str) -> str:
    return hmac.new(
        key, b"anisguard-request-echo-v1:" + text.encode("utf-8"), "sha256"
    ).hexdigest()


def _archive_naive_timestamp(value: Any) -> bool:
    stamp = _ranking_datetime(value)
    return stamp is not None and stamp.tzinfo is None


def _archive_ranking_is_stable(section: Mapping[str, Any]) -> bool:
    return (
        _catalogue_turn_valid(section.get("turn_id"))
        and _ranking_datetime(section.get("timestamp")) is not None
    )


def _pack_archive_hashes(key: bytes, values: set[str]) -> str:
    hashes = array("Q", sorted(_archive_feature_hash(key, value) for value in values))
    if sys.byteorder == "little":
        hashes.byteswap()
    return base64.b64encode(hashes.tobytes()).decode("ascii")


def _unpack_archive_hashes(encoded: str) -> array:
    hashes = array("Q")
    hashes.frombytes(base64.b64decode(encoded, validate=True))
    if sys.byteorder == "little":
        hashes.byteswap()
    return hashes


def _archive_section_features(
    key: bytes,
    section: Mapping[str, Any],
) -> dict[str, Any]:
    text = section["text"]
    redacted, redactions = _redact_sensitive(text)
    terms = _query_terms(redacted)
    subjects = (
        _relevance_terms(redacted) if "/" in redacted or ":\\" in redacted else terms
    )
    fold = redacted.casefold()
    line, part = section["locator"].split(":")[2::2]
    stamp = _ranking_datetime(section.get("timestamp"))
    assert stamp is not None
    return {
        "line": int(line),
        "part": int(part),
        "role": section["role"],
        "epoch": _ranking_epoch(stamp),
        "naive_timestamp_utc": stamp.tzinfo is None,
        "turn": section.get("turn_id"),
        "bytes": len(text.encode("utf-8")),
        "content_sha256": _sha256(redacted.encode("utf-8")),
        "redactions": redactions,
        "terms": _pack_archive_hashes(key, terms),
        "subjects": None if subjects == terms else _pack_archive_hashes(key, subjects),
        "phrase_parts": _pack_archive_hashes(key, _archive_phrase_parts(fold)),
        "facets": _work_facets(text, section["role"]),
        "echo": _request_echo_hash(key, _normalized_text(_strip_request_envelope(text)))
        if section["role"] == "user"
        else None,
    }


class _ArchiveReplayUnavailable(Exception):
    """Revert to the exact full reader when selective evidence is insufficient."""


def _start_archive_workers(pool, workers: int) -> bool:
    """Reserve every reader before queueing any archive I/O."""
    from threading import Event

    release = Event()
    try:
        preflight = [pool.submit(release.wait) for _ in range(workers)]
    except RuntimeError:
        return False
    finally:
        release.set()
    for future in preflight:
        future.result()
    return True


class _ArchiveReadPlan(NamedTuple):
    path: str
    requested: dict[int, dict[str, dict]]
    rows: list[tuple[int, int, int]]
    selected_count: int
    maximum_bytes: int


class _ArchiveRankReplay:
    """Use authenticated metadata until a selected excerpt needs exact bytes."""

    def __init__(
        self, intent: str, related: set[str], max_line: int, maximum_characters: int
    ):
        self.intent = intent
        self.related = related
        self.query_terms = _query_terms(intent)
        self.subject_terms = _relevance_terms(intent)
        self.related_subjects = related - RELEVANCE_STOP_WORDS
        self.max_line = max_line
        self.maximum_characters = maximum_characters
        self.logical_bytes = 0
        self.decoded_bytes = 0
        self.attempt_counters: dict[str, Any] = {}
        self.phrase_parts = _archive_phrase_parts(intent.casefold())
        self.key: bytes | None = None
        self.query_hashes: dict[str, tuple[tuple[int, str], ...]] = {}
        self.sources: dict[
            str, tuple[Mapping[str, Any], dict[int, tuple[int, int]], dict[int, str]]
        ] = {}

    def register(self, checkpoint: _ArchiveCheckpoint, rows: list) -> list[dict]:
        assert checkpoint.spans is not None and checkpoint.key is not None
        assert checkpoint.previous is not None
        if self.key is None:
            self._bind_query_hashes(checkpoint.key)
        elif self.key != checkpoint.key:
            raise _ArchiveReplayUnavailable
        source = checkpoint.source
        path = source["source_path"]
        positions = {line: (offset, size) for line, offset, size in rows}
        features = checkpoint.spans.get_ranking(checkpoint.previous)
        if features is None:
            raise _ArchiveReplayUnavailable
        self.sources[path] = (source, positions, checkpoint.pointers)
        return [self.section(source, entry) for entry in features]

    @staticmethod
    def section(source: Mapping[str, Any], entry: Mapping[str, Any]) -> dict:
        role = entry["role"]
        owner = source.get("source_origin") != "delegated"
        return {
            "client": "codex",
            "conversation_id": source["conversation_id"],
            "role": role,
            "section_kind": "user_request" if role == "user" else "assistant_outcome",
            "timestamp": entry["epoch"],
            "turn_id": entry["turn"],
            "locator": f"response_item:line:{entry['line']}:part:{entry['part']}",
            "source_path": source["source_path"],
            "source_origin": source.get("source_origin", "unknown"),
            "parent_conversation_id": source.get("parent_conversation_id"),
            "attribution": ("owner_statement" if owner else "delegated_instruction")
            if role == "user"
            else ("assistant_evidence" if owner else "delegated_assistant_evidence"),
            "_archive_features": entry,
        }

    def _bind_query_hashes(self, key: bytes) -> None:
        self.key = key
        groups = {
            "query": self.query_terms,
            "subject": self.subject_terms,
            "related": self.related_subjects,
            "phrase": self.phrase_parts,
        }
        hashes = {
            term: _archive_feature_hash(key, term)
            for term in set().union(*groups.values())
        }
        # Keep both terms in the vanishingly rare event of a query hash collision.
        self.query_hashes = {
            name: tuple((hashes[term], term) for term in sorted(terms))
            for name, terms in groups.items()
        }

    @staticmethod
    def _has_hash(values: array, required: int) -> bool:
        position = bisect_left(values, required)
        return position < len(values) and values[position] == required

    def matching(self, values: array, kind: str) -> list[str]:
        return [
            term
            for required, term in self.query_hashes[kind]
            if self._has_hash(values, required)
        ]

    def definite_phrase_miss(
        self, section: Mapping[str, Any], folded_query: str
    ) -> bool:
        if not folded_query:
            return True
        values = _unpack_archive_hashes(section["_archive_features"]["phrase_parts"])
        return any(
            not self._has_hash(values, required)
            for required, _ in self.query_hashes["phrase"]
        )

    def _read_plan(self, path: str, selected: list[dict]) -> _ArchiveReadPlan:
        requested: dict[int, dict[str, dict]] = {}
        for section in selected:
            entry = section["_archive_features"]
            requested.setdefault(entry["line"], {})[section["locator"]] = section
        positions = self.sources[path][1]
        rows = [(line, *positions[line]) for line in sorted(requested)]
        return _ArchiveReadPlan(
            path, requested, rows, len(selected), rows[-1][1] + rows[-1][2]
        )

    def read_archive(
        self, plan: _ArchiveReadPlan, deadline: float
    ) -> tuple[dict | None, int]:
        path, requested, rows, selected_count, needed_bytes = plan
        source, _, hashes = self.sources[path]
        complete: dict[tuple[str, str], dict] = {}

        drifted = False

        def verify_row(raw: bytes, line: int) -> bool:
            nonlocal drifted
            if _sha256(raw) != hashes[line]:
                drifted = True
                return True
            _verified_archive_sections(raw, line, source, requested[line], complete)
            return False

        time_remaining = min(ZSTD_SOURCE_TIMEOUT_SECONDS, deadline - time.monotonic())
        if time_remaining <= 0:
            return None, 0
        identity = source["metadata_identity"]
        indexed = _IndexedArchiveReader(
            rows, {"line_count": 0, "oversized_lines": 0}, stop_after_last=True
        )
        decoded = _native_archive_prefix(
            Path(path),
            identity,
            needed_bytes,
            time.monotonic() + time_remaining,
            indexed,
            verify_row,
        )
        if decoded is None:
            scan = _zstd_scan_lines(
                Path(path),
                expected_identity=identity,
                maximum_bytes=needed_bytes,
                maximum_line_bytes=self.max_line,
                maximum_lines=ZSTD_MAXIMUM_LINES,
                timeout_seconds=max(
                    0.0, min(time_remaining, deadline - time.monotonic())
                ),
                on_line=verify_row,
                read_chunk_bytes=ZSTD_REPLAY_PIPE_BYTES,
                hash_stream=False,
                indexed=indexed,
            )
            status, count = scan["status"], scan["bytes_read"]
        else:
            status, count = decoded
        if drifted or status != "matched" or len(complete) != selected_count:
            return None, count
        return complete, count

    def _read_plans(
        self, plans: list[_ArchiveReadPlan], deadline: float
    ) -> list[tuple[dict | None, int]]:
        if len(plans) <= 1:
            return [self.read_archive(plan, deadline) for plan in plans]
        from concurrent.futures import ThreadPoolExecutor

        # Wait for every started worker before crediting bytes or falling back.
        # The results retain request order even if completion order differs.
        workers = min(4, len(plans))
        with ThreadPoolExecutor(max_workers=workers) as pool:
            if _start_archive_workers(pool, workers):
                return list(
                    pool.map(lambda plan: self.read_archive(plan, deadline), plans)
                )
        return [self.read_archive(plan, deadline) for plan in plans]

    def _materialize_requests(
        self, requests, maximum_bytes, deadline, counters, *, read_budget=None
    ) -> tuple[dict, set[str]]:
        plans = [self._read_plan(path, rows) for path, rows in requests.items()]
        allowance = maximum_bytes - counters["compressed_decompressed_bytes_read"]
        if read_budget is not None:
            remaining = _remaining_read_budget(counters, read_budget)
            if remaining is not None:
                allowance = min(allowance, remaining)
        skipped_paths: set[str] = set()
        if read_budget is not None:
            # Select only archive reads that fit cleanly inside the per-turn I/O cap
            # instead of triggering a full-archive decompression fallback.
            fitted: list[_ArchiveReadPlan] = []
            planned = 0
            for plan in sorted(plans, key=lambda item: item.maximum_bytes):
                if planned + plan.maximum_bytes <= allowance:
                    fitted.append(plan)
                    planned += plan.maximum_bytes
                else:
                    skipped_paths.add(plan.path)
            plans = fitted
        elif sum(plan.maximum_bytes for plan in plans) > allowance:
            raise _ArchiveReplayUnavailable
        if not plans:
            return {}, skipped_paths
        plans.sort(key=lambda plan: plan.maximum_bytes, reverse=True)
        reads = self._read_plans(plans, deadline)
        decoded = sum(count for _, count in reads)
        self.decoded_bytes += decoded
        counters["compressed_decompressed_bytes_read"] += decoded
        counters["actual_source_bytes_read"] += decoded
        if any(records is None for records, _ in reads):
            raise _ArchiveReplayUnavailable
        return (
            {key: record for records, _ in reads for key, record in records.items()},
            skipped_paths,
        )

    def materialize(
        self,
        order: list[dict],
        maximum_sections: int,
        maximum_bytes: int,
        deadline: float,
        counters: dict[str, Any],
        *,
        read_budget: int | None = None,
    ) -> None:
        requests: dict[str, list[dict]] = {}
        for row in order[:maximum_sections]:
            if "_archive_features" in row:
                requests.setdefault(row["source_path"], []).append(row)
        found, skipped_paths = self._materialize_requests(
            requests, maximum_bytes, deadline, counters, read_budget=read_budget
        )
        for path, (source, _, _) in self.sources.items():
            if _catalogue_source_identity(Path(path)) != source["metadata_identity"]:
                raise _ArchiveReplayUnavailable
        counters["compressed_selective_sources_decoded"] = len(requests) - len(
            skipped_paths
        )
        if skipped_paths:
            counters["compressed_sources_omitted_during_read"] = counters.get(
                "compressed_sources_omitted_during_read", 0
            ) + len(skipped_paths)
            reasons = counters.setdefault("compressed_source_omission_reasons", {})
            reasons["read_budget"] = reasons.get("read_budget", 0) + len(skipped_paths)
        order[:] = [
            row
            for row in order
            if "_archive_features" not in row
            or (row["source_path"], row["locator"]) in found
        ]
        if not found:
            return
        for index, row in enumerate(order[:maximum_sections]):
            if "_archive_features" not in row:
                continue
            actual = found[(row["source_path"], row["locator"])]
            ranked_item = self.render_selected(row, actual)
            order[index] = ranked_item

    def render_selected(self, section: dict, actual: dict) -> dict:
        feature = section["_archive_features"]
        lexical = _rank_live_section(
            actual,
            self.query_terms,
            self.subject_terms,
            self.related,
            self.related_subjects,
            self.intent.casefold(),
            self.maximum_characters,
        )
        # The line SHA already binds the full original record. Compare the exact
        # terms of this request as well, to catch an ambiguous term-hash match.
        if _selected_archive_ranking_changed(section, actual, feature, lexical):
            raise _ArchiveReplayUnavailable
        item = {
            key: value for key, value in section.items() if key != "_archive_features"
        }
        return {
            **item,
            "timestamp": actual["timestamp"],
            "content": lexical["content"],
            "content_truncated": lexical["content_truncated"],
        }


def _selected_archive_ranking_changed(section, actual, feature, lexical) -> bool:
    return any(
        (
            lexical["phrase"],  # The preselection authenticated a definite miss.
            lexical["content_sha256"] != feature["content_sha256"],
            lexical["redaction_count"] != feature["redactions"],
            lexical["facets"] != feature["facets"],
            lexical["overlap"][:12] != section["matched_query_terms"],
            lexical["subjects"][:12] != section["matched_subject_terms"],
            lexical["relationships"][:8] != section["matched_relationship_terms"],
            _timestamp_score(actual["timestamp"]) != feature["epoch"],
            _archive_naive_timestamp(actual["timestamp"])
            != feature["naive_timestamp_utc"],
            actual["turn_id"] != feature["turn"],
            actual["role"] != feature["role"],
        )
    )


def _verified_archive_sections(
    raw: bytes,
    line: int,
    source: Mapping[str, Any],
    wanted: Mapping[str, dict],
    result: dict[tuple[str, str], dict],
) -> None:
    record = json.loads(raw)
    # The original parse recorded every selected part's verified turn
    # attribution. A line can carry multiple parts but has one effective turn.
    first = next(iter(wanted.values()))
    sections, _ = _codex_record_sections(record, source, line, first["turn_id"])
    for section in sections:
        locator = section["locator"]
        if locator in wanted:
            result[(source["source_path"], locator)] = section


def _archive_checkpoint_key(
    repo: Path, path: Path, *, create: bool
) -> tuple[bytes, dict[str, str]] | None:
    """Open the private key and a bounded table of authenticated archive digests."""
    if os.name != "posix":
        return None
    try:
        _guard_repository_path(repo, path, "archive checkpoint key")
        if create and not path.exists():
            _atomic_create(path, os.urandom(32))
        maximum = 32 + 64 * _ARCHIVE_PROOF_LIMIT
        raw = _private_archive_bytes(path, maximum)
        if raw is None or len(raw) < 32 or (len(raw) - 32) % 64:
            return None
        proofs = {
            raw[offset : offset + 32].hex(): raw[offset + 32 : offset + 64].hex()
            for offset in range(32, len(raw), 64)
        }
        return raw[:32], proofs
    except (OSError, ConversationInsightError):
        return None


def _archive_proofs_for_cache(
    entries: Mapping[str, Any], proofs: Mapping[str, str]
) -> dict:
    resolved = {}
    for path, entry in entries.items():
        digest = entry.get("checkpoint_sha256") if isinstance(entry, dict) else None
        if isinstance(digest, str) and digest in proofs:
            resolved[path] = {**entry, "archive_hmac": proofs[digest]}
        else:
            resolved[path] = entry
    return resolved


def _update_archive_proofs(
    repo: Path,
    path: Path,
    state: tuple[bytes, dict[str, str]] | None,
    archives: Mapping[str, Any],
    *,
    read_only: bool,
) -> bool:
    if read_only or state is None:
        return False
    key, previous = state
    latest = {
        entry["checkpoint_sha256"]: entry["archive_hmac"]
        for entry in archives.values()
        if "archive_hmac" in entry
    }
    if latest == previous or len(latest) > _ARCHIVE_PROOF_LIMIT:
        return False
    if _archive_checkpoint_key(repo, path, create=False) != state:
        return False
    checked = b"".join(
        bytes.fromhex(digest + signature)
        for digest, signature in sorted(latest.items())
    )
    try:
        _atomic_write(path, key + checked)
    except OSError:
        return False
    return True


@lru_cache(maxsize=1)
def _archive_mountinfo_entries(raw: bytes) -> tuple[tuple[Path, str, str], ...]:
    mounts = []
    for line in raw.decode("utf-8").splitlines():
        info, kind = line.split(" - ", 1)
        fields = info.split()
        unescaped = re.sub(r"\\([0-7]{3})", lambda m: chr(int(m[1], 8)), fields[4])
        mounts.append((Path(unescaped), fields[2], kind))
    return tuple(mounts)


def _local_mount_table() -> tuple[tuple[Path, str, str], ...]:
    if sys.platform == "linux":
        try:
            # Read current kernel identities once per discovery, not per day.
            with Path("/proc/self/mountinfo").open("rb") as stream:
                raw = stream.read(1024 * 1024 + 1)
            if len(raw) <= 1024 * 1024:
                return _archive_mountinfo_entries(raw)
        except (OSError, ValueError, IndexError):
            pass
    return ()


def _ext4_mount_device(records: set[tuple[str, str]]) -> int | None:
    if len(records) != 1:
        return None
    ((number, kind),) = records
    if kind != "ext4":
        return None
    try:
        major, minor = number.split(":", 1)
        return os.makedev(int(major), int(minor))
    except (AttributeError, OSError, OverflowError, ValueError):
        return None


@lru_cache(maxsize=1)
def _discovery_mount_points(
    entries: tuple[tuple[Path, str, str], ...],
) -> dict[str, int | None]:
    mounts: dict[str, set[tuple[str, str]]] = {}
    for mount, number, kind in entries:
        if kind.split():
            mounts.setdefault(os.fspath(mount), set()).add((number, kind.split()[0]))
    return {path: _ext4_mount_device(records) for path, records in mounts.items()}


def _archive_stat_identity_supported(path: Path, device: int) -> bool:
    """Permit memoization only for an unambiguous local ext4 source mount."""
    mounts = _discovery_mount_points(_local_mount_table())
    scope = os.fspath(path)
    while scope not in mounts:
        parent = os.path.dirname(scope)
        if parent == scope:
            return False
        scope = parent
    return mounts[scope] == device


def _archive_stat_identity_supported_for(source: Mapping[str, Any]) -> bool:
    identity = source["metadata_identity"]
    return identity[
        "ctime_ns"
    ] % 1_000_000_000 != 0 and _archive_stat_identity_supported(
        Path(source["source_path"]), identity["device"]
    )


def _archive_source_stat_settled(source: Mapping[str, Any], now_ns: int) -> bool:
    identity = source["metadata_identity"]
    return (
        _catalogue_identity_valid(identity)
        and now_ns - max(identity["mtime_ns"], identity["ctime_ns"])
        >= DISCOVERY_REUSE_SETTLE_NS
        and _archive_stat_identity_supported_for(source)
    )


def _archive_hot_stat_proof(row: Mapping[str, Any]) -> list[str] | None:
    sources = row["proof_sources"]
    digests = row.get("compressed_sha256")
    if (
        not isinstance(digests, list)
        or len(digests) != len(sources)
        or not all(
            isinstance(digest, str) and HEX64_PATTERN.fullmatch(digest)
            for digest in digests
        )
    ):
        return None
    now_ns = time.time_ns()
    if all(
        _archive_source_stat_settled(source, now_ns) for source in sources
    ) and _archive_sources_stable(sources):
        return digests
    return None


class _ArchiveCheckpoint:
    """Bind selected offsets and the completed digest to a stable source identity."""

    def __init__(
        self,
        source: Mapping[str, Any],
        cached: Any,
        *,
        collect: bool,
        key: bytes | None = None,
        allow_digest_reuse: bool = True,
        spans: _ArchiveSpans | None = None,
    ):
        self.source = source
        self.collect = collect
        self.key = key
        self.previous = None
        self.entry = None
        self.drifted = False
        self.reuse_digest = False
        self.pointers: dict[int, str] = {}
        self.spans = spans
        self.positions: list[list[int]] = []
        self.position: list[int] = []
        self.replayed_spans = False
        if not _archive_checkpoint_metadata_valid(cached, source):
            return
        pointers = _archive_record_pointers(cached["records"], cached["line_count"])
        if (
            not isinstance(cached["records"], list)
            or len(pointers) != len(cached["records"])
            or len(pointers)
            < cached["line_count"] - sum(cached["parser_stats"].values())
        ):
            return
        digest = self._digest(cached)
        if cached["checkpoint_sha256"] != digest:
            return
        signature = cached.get("archive_hmac")
        if self.key is not None or "archive_hmac" in cached:
            # Freshly index legacy or damaged data before issuing any signature.
            if (
                self.key is None
                or not isinstance(signature, str)
                or HEX64_PATTERN.fullmatch(signature) is None
                or not hmac.compare_digest(signature, self._sign(digest))
            ):
                return
            self.reuse_digest = (
                allow_digest_reuse and _archive_stat_identity_supported_for(source)
            )
        self.previous = cached
        self.pointers = pointers

    def _sign(self, digest: str) -> str:
        assert self.key is not None
        return hmac.new(
            self.key,
            b"anisguard-archive-checkpoint-v1:" + digest.encode("ascii"),
            "sha256",
        ).hexdigest()

    @staticmethod
    def _digest(entry: Mapping[str, Any]) -> str:
        return _sha256(
            _canonical_json(
                {
                    key: value
                    for key, value in entry.items()
                    if key not in {"checkpoint_sha256", "archive_hmac"}
                }
            )
        )

    def line_reader(self, parse_line: Any) -> Any:
        if self.previous is None:
            return parse_line

        def replay_line(raw: bytes, line_number: int) -> bool:
            digest = self.pointers.get(line_number)
            if digest is None:
                return False
            if digest != _sha256(raw):
                self.drifted = True
                return True
            return parse_line(raw, line_number)

        return replay_line

    def record_position(self, offset: int, length: int) -> None:
        self.position = [offset, length]

    def position_recorder(self) -> Any:
        if (
            self.spans is not None
            and self.spans.writable
            and not self.replayed_spans
            and (self.collect or self.previous is not None)
        ):
            return self.record_position
        return None

    def index_reader(
        self, remaining_bytes: int, max_line: int
    ) -> _IndexedArchiveReader | None:
        previous = self.previous
        if (
            not self.reuse_digest
            or previous is None
            or self.spans is None
            or previous["stream_bytes"] >= remaining_bytes
        ):
            return None
        rows = self.spans.get(previous, max_line)
        if rows is None:
            return None
        self.replayed_spans = True
        return _IndexedArchiveReader(
            rows,
            {
                "line_count": previous["line_count"],
                "oversized_lines": previous["parser_stats"]["oversized_lines"],
            },
        )

    def remember(self, raw: bytes, line_number: int, *, relevant: bool) -> None:
        if relevant and self.position and (self.collect or self.previous is not None):
            self.positions.append(self.position)
        if relevant and self.previous is None and self.collect:
            if len(self.pointers) >= CATALOGUE_MAXIMUM_RECORDS:
                self.pointers.clear()
                self.positions.clear()
                self.collect = False
            else:
                self.pointers[line_number] = _sha256(raw)

    def verify(self, scan: Mapping[str, Any]) -> None:
        if self.drifted:
            raise _ArchiveCheckpointDrift("conversation archive checkpoint drifted")
        previous = self.previous
        if (
            previous is not None
            and scan["status"] == "complete"
            and (
                (
                    not self.reuse_digest
                    and previous["stream_sha256"] != scan["stream_sha256"]
                )
                or previous["stream_bytes"] != scan["bytes_read"]
                or previous["line_count"] != scan["lines_read"]
                or previous["parser_stats"]["oversized_lines"]
                != scan["oversized_lines"]
            )
        ):
            raise _ArchiveCheckpointDrift("conversation archive checkpoint drifted")

    def complete(
        self,
        scan: Mapping[str, Any],
        parser_stats: dict[str, int],
        sections: list[dict],
    ) -> None:
        if self.previous is not None:
            parser_stats.update(self.previous["parser_stats"])
            self.entry = self.previous
        elif self.collect:
            self.entry = {
                "parser_version": ARCHIVE_CHECKPOINT_PARSER_VERSION,
                "proof": _catalogue_proof(self.source),
                "source_identity": self.source["metadata_identity"],
                "stream_sha256": scan["stream_sha256"],
                "stream_bytes": scan["bytes_read"],
                "line_count": scan["lines_read"],
                "parser_stats": dict(parser_stats),
                "records": [
                    {"line_number": line, "sha256": digest}
                    for line, digest in self.pointers.items()
                ],
            }
            self.entry["checkpoint_sha256"] = self._digest(self.entry)
            if self.key is not None:
                self.entry["archive_hmac"] = self._sign(self.entry["checkpoint_sha256"])
        if self.spans is not None:
            self.spans.put(self, sections)


def _omit_compressed_source(
    counters: dict[str, Any], reason: str
) -> list[dict[str, Any]]:
    counters["compressed_sources_omitted"] += 1
    counters["compressed_sources_omitted_during_read"] += 1
    counters["compressed_sources_incomplete"] += 1
    omissions = counters["compressed_source_omission_reasons"]
    omissions[reason] = omissions.get(reason, 0) + 1
    return []


def _revalidate_archive_metadata(
    source: Mapping[str, Any],
    repo: Path,
    maximum_line_bytes: int,
    maximum_scan_bytes: int,
    deadline: float,
    counters: dict[str, Any],
) -> tuple[int, str | None]:
    stats = {"metadata_bytes_read": 0, "compressed_metadata_bytes_read": 0}
    verified, status = _codex_zstd_metadata(
        Path(source["source_path"]),
        repo,
        maximum_scan_bytes,
        maximum_line_bytes,
        stats,
        timeout_seconds=max(0.0, deadline - time.monotonic()),
    )
    decoded = stats["compressed_metadata_bytes_read"]
    counters["metadata_bytes_read"] += stats["metadata_bytes_read"]
    counters["compressed_metadata_revalidation_bytes_read"] += decoded
    counters["compressed_decompressed_bytes_read"] += decoded
    if (
        verified is not None
        and status == "matched"
        and verified["workspace_proof_sha256"] == source["workspace_proof_sha256"]
        and verified["conversation_id"] == source["conversation_id"]
    ):
        return decoded, None
    if status not in {"matched", "foreign_workspace", "source_changed"}:
        return decoded, status
    raise _UnstableConversationSource(
        "compressed conversation workspace proof changed before read"
    )


def _compressed_codex_sections(
    source: Mapping[str, Any],
    repo: Path,
    maximum_line_bytes: int,
    maximum_metadata_scan_bytes: int,
    maximum_source_bytes: int,
    counters: dict[str, Any],
    timeout_seconds: float,
    *,
    checkpoint: _ArchiveCheckpoint | None = None,
) -> list[dict[str, Any]]:
    """Parse a complete compressed rollout without caching transcript text."""
    path = Path(source["source_path"])
    checkpoint = checkpoint or _ArchiveCheckpoint(source, None, collect=False)
    if maximum_source_bytes <= 0:
        return _omit_compressed_source(counters, "byte_limit")
    deadline = time.monotonic() + min(ZSTD_SOURCE_TIMEOUT_SECONDS, timeout_seconds)
    counters.setdefault("compressed_metadata_revalidation_bytes_read", 0)
    identity = _catalogue_source_identity(path)
    if identity != source["metadata_identity"]:
        raise _UnstableConversationSource(
            "conversation workspace metadata drift was refused"
        )
    metadata_read = 0
    if not checkpoint.reuse_digest:
        metadata_read, omission = _revalidate_archive_metadata(
            source,
            repo,
            maximum_line_bytes,
            min(maximum_metadata_scan_bytes, maximum_source_bytes),
            deadline,
            counters,
        )
        if omission is not None:
            return _omit_compressed_source(counters, omission)
    counters.setdefault("compressed_retained_section_count", 0)
    counters.setdefault("compressed_retained_section_bytes", 0)
    counters.setdefault("compressed_sources_read", 0)
    counters.setdefault(
        "compressed_parser_stats",
        {"invalid_lines": 0, "oversized_lines": 0, "excluded_records": 0},
    )
    collector = _CompressedSectionCollector(source, checkpoint, counters)

    remaining_bytes = max(0, maximum_source_bytes - metadata_read)
    indexed_reader = checkpoint.index_reader(remaining_bytes, maximum_line_bytes)
    try:
        result = _zstd_scan_lines(
            path,
            expected_identity=identity,
            maximum_bytes=remaining_bytes,
            maximum_line_bytes=maximum_line_bytes,
            maximum_lines=ZSTD_MAXIMUM_LINES,
            timeout_seconds=max(0.0, deadline - time.monotonic()),
            on_line=checkpoint.line_reader(collector.parse),
            wanted_lines=checkpoint.pointers
            if checkpoint.previous is not None
            else None,
            hash_stream=not checkpoint.reuse_digest,
            on_span=checkpoint.position_recorder(),
            indexed=indexed_reader,
        )
    except OSError:
        result = {"status": "read_error", "bytes_read": 0, "oversized_lines": 0}
    collector.parser_stats["oversized_lines"] += int(result.get("oversized_lines", 0))
    counters["compressed_decompressed_bytes_read"] += int(result["bytes_read"])
    if _catalogue_source_identity(path) != identity:
        raise _UnstableConversationSource(
            "conversation source changed while compressed content was read"
        )
    checkpoint.verify(result)
    return _finish_compressed_sections(result, checkpoint, collector, counters)


def _finish_compressed_sections(result, checkpoint, collector, counters):
    if collector.invalid_record:
        return _omit_compressed_source(counters, "invalid_record")
    if collector.resource_limit:
        return _omit_compressed_source(counters, "retained_text_limit")
    if result["status"] != "complete":
        if result["status"] == "time_limit":
            counters["compressed_source_timeouts"] += 1
        return _omit_compressed_source(counters, result["status"])
    counters["compressed_stream_digests_reused"] = counters.get(
        "compressed_stream_digests_reused", 0
    ) + int(checkpoint.reuse_digest)
    checkpoint.complete(result, collector.parser_stats, collector.sections)
    counters["compressed_indexed_sources_read"] = counters.get(
        "compressed_indexed_sources_read", 0
    ) + int(checkpoint.replayed_spans)
    counters["compressed_sources_read"] += 1
    counters["compressed_retained_section_count"] += collector.retained_section_count
    counters["compressed_retained_section_bytes"] += collector.retained_section_bytes
    for key, value in collector.parser_stats.items():
        counters["compressed_parser_stats"][key] += value
    return collector.sections


class _CompressedSectionCollector:
    def __init__(self, source, checkpoint, counters):
        self.source = source
        self.checkpoint = checkpoint
        self.counters = counters
        self.sections: list[dict[str, Any]] = []
        self.parser_stats = {
            "invalid_lines": 0,
            "oversized_lines": 0,
            "excluded_records": 0,
        }
        self.current_turn: str | None = None
        self.invalid_record = False
        self.resource_limit = False
        self.retained_section_count = 0
        self.retained_section_bytes = 0

    def parse(self, raw: bytes, line_number: int) -> bool:
        try:
            record = json.loads(raw)
        except (UnicodeDecodeError, ValueError, RecursionError):
            self.parser_stats["invalid_lines"] += 1
            return False
        if not isinstance(record, dict):
            self.parser_stats["invalid_lines"] += 1
            return False
        try:
            found, next_turn, excluded = _record_sections(
                record, self.source, line_number, self.current_turn
            )
            if next_turn != self.current_turn and not _catalogue_turn_valid(next_turn):
                raise ConversationInsightError("conversation turn metadata is invalid")
            self.checkpoint.remember(
                raw,
                line_number,
                relevant=not excluded or next_turn != self.current_turn,
            )
            self.current_turn = next_turn
        except (ConversationInsightError, TypeError, ValueError, RecursionError):
            self.invalid_record = True
            return True
        return self._retain(found, excluded)

    def _retain(self, found, excluded):
        try:
            additional_bytes = _compressed_section_bytes(found)
        except (UnicodeEncodeError, ValueError):
            self.invalid_record = True
            return True
        if (
            int(self.counters["compressed_retained_section_count"])
            + self.retained_section_count
            + len(found)
            > ZSTD_MAXIMUM_RETAINED_SECTIONS
            or int(self.counters["compressed_retained_section_bytes"])
            + self.retained_section_bytes
            + additional_bytes
            > ZSTD_MAXIMUM_RETAINED_SECTION_BYTES
        ):
            self.resource_limit = True
            return True
        self.parser_stats["excluded_records"] += int(excluded)
        self.sections.extend(found)
        self.retained_section_count += len(found)
        self.retained_section_bytes += additional_bytes
        return False


def _compressed_section_bytes(found):
    additional_bytes = 0
    for section in found:
        additional_bytes += len(section["text"].encode("utf-8"))
        timestamp = section.get("timestamp")
        if not isinstance(timestamp, str) or len(timestamp) > 128:
            raise ValueError("compressed timestamp is not bounded text")
        timestamp.encode("utf-8")
    return additional_bytes


def _compressed_sampling_deadline(overall_deadline: float | None) -> float:
    bounded = time.monotonic() + ZSTD_SAMPLING_TOTAL_SECONDS
    if overall_deadline is None:
        return bounded
    return min(overall_deadline, bounded)


def _sample_compressed_archive(
    source: Mapping[str, Any],
    repo: Path,
    maximum_line_bytes: int,
    maximum_metadata_scan_bytes: int,
    maximum_total_source_bytes: int,
    counters: dict[str, Any],
    deadline: float,
    checkpoint: _ArchiveCheckpoint,
) -> tuple[list[dict[str, Any]], dict[str, Any] | None]:
    # A checkpoint rebuild shares the original source time and byte limits.
    deadline = min(deadline, time.monotonic() + ZSTD_SOURCE_TIMEOUT_SECONDS)
    for _ in range(2):
        remaining_time = deadline - time.monotonic()
        if remaining_time <= 0:
            return _omit_compressed_source(counters, "time_budget"), None
        try:
            found = _compressed_codex_sections(
                source,
                repo,
                maximum_line_bytes,
                maximum_metadata_scan_bytes,
                maximum_total_source_bytes
                - int(counters["compressed_decompressed_bytes_read"]),
                counters,
                remaining_time,
                checkpoint=checkpoint,
            )
        except _ArchiveCheckpointDrift:
            checkpoint = _ArchiveCheckpoint(
                source,
                None,
                collect=checkpoint.collect,
                key=checkpoint.key,
                spans=checkpoint.spans,
            )
        except (_UnstableConversationSource, OSError):
            counters["unstable_sources_omitted"] += 1
            return _omit_compressed_source(counters, "unstable"), None
        else:
            return found, checkpoint.entry
    return _omit_compressed_source(counters, "archive_checkpoint_drift"), None


def _encode_catalogue(
    header: Mapping[str, Any],
    entries: Mapping[str, Any],
    archive_entries: Mapping[str, Any],
) -> bytes:
    state = {**header, "sources": entries}
    if archive_entries:
        # Installed older samplers can continue using the bounded offsets.
        # Memoization proofs live with the private key, not in this schema.
        state["archive_checkpoints"] = {
            path: {key: value for key, value in entry.items() if key != "archive_hmac"}
            for path, entry in archive_entries.items()
        }
    encoded = CATALOGUE_OWNERSHIP_HEADER + _document_bytes(state)[1:]
    if len(encoded) <= CATALOGUE_MAXIMUM_BYTES:
        return encoded
    # Archive checkpoints are optional. Keep room for existing live offsets.
    if archive_entries:
        return _encode_catalogue(header, entries, {})
    raise ConversationInsightError("conversation catalogue byte limit exceeded")


def _retain_unselected_archive_checkpoints(
    entries: dict[str, Any],
    cached: Mapping[str, Any],
    discovered: list[Mapping[str, Any]],
    sampled: list[Mapping[str, Any]],
    key: bytes | None,
) -> None:
    if not cached:
        return
    sampled_paths = {source["source_path"] for source in sampled}
    remaining_records = CATALOGUE_MAXIMUM_RECORDS - sum(
        len(entry["records"]) for entry in entries.values()
    )
    for source in discovered:
        path = source["source_path"]
        if (
            path in sampled_paths
            or path not in cached
            or source.get("format") != "codex_jsonl_zstd_v1"
        ):
            continue
        checkpoint = _ArchiveCheckpoint(source, cached[path], collect=False, key=key)
        if checkpoint.previous is None or len(checkpoint.pointers) > remaining_records:
            continue
        try:
            if _catalogue_source_identity(Path(path)) != source["metadata_identity"]:
                continue
        except _UnstableConversationSource:
            continue
        entries[path] = checkpoint.previous
        remaining_records -= len(checkpoint.pointers)


def _preselect_archive_sections(
    replay: _ArchiveRankReplay,
    checkpoint: _ArchiveCheckpoint,
    maximum_bytes: int,
    deadline: float,
    counters: dict[str, Any],
) -> tuple[list[dict], Mapping[str, Any]]:
    if time.monotonic() >= deadline:
        raise _ArchiveReplayUnavailable
    entry = checkpoint.previous
    if not checkpoint.reuse_digest or entry is None or checkpoint.spans is None:
        raise _ArchiveReplayUnavailable
    rows = checkpoint.spans.get(entry, replay.max_line)
    if (
        rows is None
        or _catalogue_source_identity(Path(checkpoint.source["source_path"]))
        != entry["source_identity"]
    ):
        raise _ArchiveReplayUnavailable
    replay.logical_bytes += entry["stream_bytes"]
    if replay.logical_bytes >= maximum_bytes:
        raise _ArchiveReplayUnavailable
    found = replay.register(checkpoint, rows)
    retained = sum(row["_archive_features"]["bytes"] for row in found)
    _account_indexed_archive(entry, found, retained, counters)
    if (
        counters["compressed_retained_section_count"] > ZSTD_MAXIMUM_RETAINED_SECTIONS
        or counters["compressed_retained_section_bytes"]
        > ZSTD_MAXIMUM_RETAINED_SECTION_BYTES
    ):
        raise _ArchiveReplayUnavailable
    counters["compressed_ranked_sources"] = (
        counters.get("compressed_ranked_sources", 0) + 1
    )
    return found, entry


def _account_indexed_archive(entry, sections, retained_bytes, counters) -> None:
    counters["compressed_retained_section_count"] += len(sections)
    counters["compressed_retained_section_bytes"] += retained_bytes
    for key, value in entry["parser_stats"].items():
        counters["compressed_parser_stats"][key] += value
    for name in (
        "compressed_stream_digests_reused",
        "compressed_sources_read",
        "compressed_indexed_sources_read",
    ):
        counters[name] = counters.get(name, 0) + 1


def _sample_archive_for_ranking(
    checkpoint,
    passages,
    replay,
    repo,
    max_line,
    max_metadata,
    maximum_bytes,
    counters,
    deadline,
    *,
    read_budget: int | None = None,
) -> tuple[list[dict], dict | None]:
    source = checkpoint.source
    decoded = counters["compressed_decompressed_bytes_read"]
    if passages is not None:
        maximum_bytes -= passages.logical_bytes
        remaining = maximum_bytes - decoded - (replay.logical_bytes if replay else 0)
        cached = passages.replay(checkpoint, remaining, deadline, counters)
        if cached is not None:
            return cached
    if replay is not None and (
        passages is None
        or not passages.can_populate(source)
        or (
            read_budget is not None
            and (
                checkpoint.previous is None
                or checkpoint.previous.get("stream_bytes", 0)
                > (_remaining_read_budget(counters, read_budget) or 0)
            )
        )
    ):
        return _preselect_archive_sections(
            replay, checkpoint, maximum_bytes - decoded, deadline, counters
        )
    effective_max = maximum_bytes - (replay.logical_bytes if replay else 0)
    if read_budget is not None:
        remaining_read = _remaining_read_budget(counters, read_budget)
        assert remaining_read is not None
        known_stream = (
            checkpoint.previous.get("stream_bytes")
            if isinstance(checkpoint.previous, dict)
            else None
        )
        if remaining_read < 65536 or (
            isinstance(known_stream, int) and known_stream > remaining_read
        ):
            return _omit_compressed_source(counters, "read_budget"), checkpoint.previous
        effective_max = min(effective_max, decoded + remaining_read)
    found, entry = _sample_compressed_archive(
        source,
        repo,
        max_line,
        max_metadata,
        effective_max,
        counters,
        deadline,
        checkpoint,
    )
    if passages is not None:
        passages.remember(source, entry, found, deadline=deadline)
    return found, entry


def _save_archive_passages(
    passages, entries, deadline, counters, *, priming, read_budget: int | None = None
) -> None:
    if passages is None:
        return
    max_hash_bytes = _remaining_read_budget(counters, read_budget)
    passages.save(entries, deadline, max_hash_bytes=max_hash_bytes)
    stats = passages.accounting
    if priming or any(stats.values()):
        counters["compressed_passage_cache"] = stats
        counters["compressed_source_text_persisted"] = bool(
            stats["sources_replayed"] or stats["sources_written"]
        )


def _sample_counters(sources, discovery, archive_replay) -> dict[str, Any]:
    counters = {
        "schema_version": 1,
        "state_kind": "metadata_offsets",
        "source_byte_basis": "logical_reader_bytes",
        "append_integrity": "append_only_assumed",
        "partial_eof_policy": "pending_newline",
        "metadata_bytes_read": sum(
            int(item["metadata_bytes_read"]) for item in discovery["scan"].values()
        ),
        "compressed_decompressed_bytes_read": 0,
        "compressed_metadata_revalidation_bytes_read": 0,
        "compressed_sources_examined": sum(
            item.get("format") == "codex_jsonl_zstd_v1" for item in sources
        ),
        "compressed_sources_read": 0,
        "compressed_stream_digests_reused": 0,
        "compressed_sources_omitted": int(
            discovery["scan"]["codex"].get("compressed_sources_omitted", 0)
        ),
        "compressed_sources_omitted_during_read": 0,
        "compressed_sources_incomplete": int(
            discovery["scan"]["codex"].get("compressed_sources_incomplete", 0)
        ),
        "compressed_sources_skipped_time_budget": int(
            discovery["scan"]["codex"].get("compressed_sources_skipped_time_budget", 0)
        ),
        "compressed_source_timeouts": int(
            discovery["scan"]["codex"].get("compressed_source_timeouts", 0)
        ),
        "compressed_source_omission_reasons": {},
        "compressed_parser_stats": {
            "invalid_lines": 0,
            "oversized_lines": 0,
            "excluded_records": 0,
        },
        "compressed_retained_section_count": 0,
        "compressed_retained_section_bytes": 0,
        "compressed_source_text_persisted": False,
        "metadata_retries": sum(
            int(item.get("metadata_retries", 0)) for item in discovery["scan"].values()
        ),
        "full_scan_bytes": 0,
        "appended_scan_bytes": 0,
        "eligible_record_bytes_read": 0,
        "guard_bytes_read": 0,
        "sources_reused": 0,
        "sources_rebuilt": 0,
        "record_hash_rebuilds": 0,
        "unstable_sources_omitted": sum(
            int(item.get("unstable_sources_omitted", 0))
            for item in discovery["scan"].values()
        ),
        "pending_partial_sources": 0,
        "catalogue_generated_state_written": False,
        "transcript_text_persisted": False,
        "query_text_persisted": False,
    }
    if archive_replay is not None:
        archive_replay.attempt_counters = counters
    return counters


def _open_live_passage_cache(repo, directory, archive_key, header, read_only, counters):
    counters["live_passage_cache"] = {
        "cache_bytes_read": 0,
        "prefix_bytes_read": 0,
        "sources_replayed": 0,
        "sources_written": 0,
        "prefix_drift_rebuilds": 0,
    }
    return _LivePassages(
        repo,
        directory / "conversation-live-passages-v1.bin",
        archive_key,
        header,
        read_only=read_only,
        accounting=counters["live_passage_cache"],
    )


def _write_sample_catalogue(
    repo, path, header, entries, archive_entries, expected_sha256
):
    encoded = _encode_catalogue(header, entries, archive_entries)
    _guard_repository_path(repo, path, "conversation catalogue")
    if expected_sha256 is None:
        _atomic_create(path, encoded)
        return
    if _hash_regular_file(path, "conversation catalogue") != expected_sha256:
        raise ConversationInsightError("conversation catalogue drift was refused")
    _atomic_write(path, encoded)


def _preserve_skipped_lineage_source(
    source: Mapping[str, Any],
    cached: Mapping[str, Any],
    cached_archives: Mapping[str, Any],
    entries: dict[str, Any],
    archive_entries: dict[str, Any],
    counters: dict[str, Any],
) -> None:
    source_path = source["source_path"]
    if source.get("format") == "codex_jsonl_zstd_v1":
        if source_path in cached_archives:
            archive_entries[source_path] = cached_archives[source_path]
    elif source_path in cached:
        entries[source_path] = cached[source_path]
    counters["active_lineage_sources_skipped"] = (
        counters.get("active_lineage_sources_skipped", 0) + 1
    )


def _sample_compressed_source(
    source: Mapping[str, Any],
    cached_archives: Mapping[str, Any],
    archive_entries: dict[str, Any],
    sections: list[dict[str, Any]],
    archive_record_count: int,
    *,
    read_only: bool,
    archive_key: bytes | None,
    verify_archive_bytes: bool,
    spans: _ArchiveSpans,
    passages: _ArchivePassages | None,
    archive_replay: _ArchiveRankReplay | None,
    repo: Path,
    maximum_line_bytes: int,
    maximum_metadata_scan_bytes: int,
    maximum_total_source_bytes: int,
    counters: dict[str, Any],
    compressed_sampling_deadline: float | None,
    per_turn_read_budget: int | None,
) -> int:
    source_path = source["source_path"]
    checkpoint = _ArchiveCheckpoint(
        source,
        cached_archives.get(source_path),
        collect=not read_only and archive_record_count < CATALOGUE_MAXIMUM_RECORDS,
        key=archive_key,
        allow_digest_reuse=not verify_archive_bytes,
        spans=spans,
    )
    found, archive_entry = _sample_archive_for_ranking(
        checkpoint,
        passages,
        archive_replay,
        repo,
        maximum_line_bytes,
        maximum_metadata_scan_bytes,
        maximum_total_source_bytes,
        counters,
        compressed_sampling_deadline,
        read_budget=per_turn_read_budget,
    )
    if archive_entry is not None:
        archive_record_count += len(archive_entry["records"])
        if archive_record_count <= CATALOGUE_MAXIMUM_RECORDS:
            archive_entries[source_path] = archive_entry
    sections.extend(found)
    return archive_record_count


def _should_persist_sample_catalogue(
    *,
    read_only: bool,
    manage_catalogue: bool,
    archive_entries: Mapping[str, Any],
    cached_archives: Mapping[str, Any],
    invalid: bool,
    cached: Mapping[str, Any],
    entries: Mapping[str, Any],
    path: Path,
) -> bool:
    return (
        not read_only
        and (manage_catalogue or bool(archive_entries) or bool(cached_archives))
        and (
            invalid
            or cached != entries
            or cached_archives != archive_entries
            or not path.exists()
        )
    )


def _parse_sample_sources(
    sources: list[Mapping[str, Any]],
    maximum_line_bytes: int,
    maximum_metadata_scan_bytes: int,
    maximum_total_source_bytes: int,
    discovery: Mapping[str, Any],
    overall_deadline: float | None = None,
    *,
    verify_archive_bytes: bool = False,
    archive_replay: _ArchiveRankReplay | None = None,
    archive_deadline: float | None = None,
    allow_archive_passages: bool = False,
    prime_archive_passages: bool = False,
    per_turn_read_budget: int | None = None,
    skip_conversation_ids: set[str] | frozenset[str] = frozenset(),
) -> tuple[list[dict[str, Any]], dict[str, int], dict[str, Any]]:
    repo = Path(discovery["repo_scope"])
    directory = _guard_repository_path(
        repo, repo / ".agents/working", "conversation catalogue"
    )
    path = _guard_repository_path(
        repo, directory / "conversation-catalogue-v1.json", "conversation catalogue"
    )
    lock = _guard_repository_path(
        repo, directory / "conversation-catalogue.lock", "conversation catalogue lock"
    )
    header = {
        "schema_version": CATALOGUE_SCHEMA_VERSION,
        "parser_version": CATALOGUE_PARSER_VERSION,
        "repo_scope": str(repo),
        "roots": discovery["roots"],
        "maximum_line_bytes": maximum_line_bytes,
    }
    counters = _sample_counters(sources, discovery, archive_replay)
    sections: list[dict[str, Any]] = []
    parser_stats = {"invalid_lines": 0, "oversized_lines": 0, "excluded_records": 0}
    read_only = os.environ.get("ANISGUARD_CONNECTED_SCOPE_READ_ONLY") == "1"
    lock_ctx = (
        nullcontext()
        if read_only
        else _transaction_lock(
            lock, wait_seconds=CACHE_LOCK_WAIT_SECONDS, reclaim_dead_generated=True
        )
    )
    with lock_ctx:
        cached, cached_archives, invalid, cache_bytes, expected_cache_sha256 = (
            _load_catalogue(path, header)
        )
        counters["invalid_cache_rebuilt"] = invalid
        counters["catalogue_bytes_read"] = cache_bytes
        has_compressed_sources = any(
            item.get("format") == "codex_jsonl_zstd_v1" for item in sources
        )
        has_catalogue_sources = any(
            item.get("format") != "codex_jsonl_zstd_v1" for item in sources
        )
        live_cache_allowed = has_catalogue_sources and not verify_archive_bytes
        key_path = directory / "conversation-archive-checkpoint.key"
        proof_state = (
            _archive_checkpoint_key(repo, key_path, create=not read_only)
            if has_compressed_sources or cached_archives or live_cache_allowed
            else None
        )
        archive_key, archive_proofs = proof_state or (None, {})
        live_passages = (
            _open_live_passage_cache(
                repo, directory, archive_key, header, read_only, counters
            )
            if live_cache_allowed and archive_key is not None
            else None
        )
        spans = _ArchiveSpans(
            repo,
            directory / "conversation-archive-spans-v1.json",
            archive_key,
            read_only=read_only,
        )
        passage_cache_allowed = (
            allow_archive_passages
            and has_compressed_sources
            and not verify_archive_bytes
        )
        passages = (
            _ArchivePassages(
                repo,
                directory / "conversation-archive-passages-v1.bin",
                archive_key,
                read_only=read_only,
            )
            if passage_cache_allowed
            else None
        )
        cached_archives = _archive_proofs_for_cache(cached_archives, archive_proofs)
        compressed_sampling_deadline = (
            _compressed_sampling_deadline(overall_deadline)
            if archive_deadline is None
            else archive_deadline
        )
        entries: dict[str, Any] = {}
        archive_entries: dict[str, Any] = {}
        archive_record_count = 0
        for source in sources:
            if (
                skip_conversation_ids
                and source.get("conversation_id") in skip_conversation_ids
            ):
                _preserve_skipped_lineage_source(
                    source, cached, cached_archives, entries, archive_entries, counters
                )
            elif source.get("format") == "codex_jsonl_zstd_v1":
                archive_record_count = _sample_compressed_source(
                    source,
                    cached_archives,
                    archive_entries,
                    sections,
                    archive_record_count,
                    read_only=read_only,
                    archive_key=archive_key,
                    verify_archive_bytes=verify_archive_bytes,
                    spans=spans,
                    passages=passages,
                    archive_replay=archive_replay,
                    repo=repo,
                    maximum_line_bytes=maximum_line_bytes,
                    maximum_metadata_scan_bytes=maximum_metadata_scan_bytes,
                    maximum_total_source_bytes=maximum_total_source_bytes,
                    counters=counters,
                    compressed_sampling_deadline=compressed_sampling_deadline,
                    per_turn_read_budget=per_turn_read_budget,
                )
            else:
                _sample_live_transcript(
                    source,
                    cached.get(source["source_path"]),
                    entries,
                    sections,
                    parser_stats,
                    counters,
                    maximum_line_bytes,
                    live_passages,
                    read_budget=per_turn_read_budget,
                )
        _retain_unselected_archive_checkpoints(
            archive_entries,
            {} if read_only else cached_archives,
            discovery["sources"],
            sources,
            archive_key,
        )
        manage_catalogue = has_catalogue_sources or not has_compressed_sources
        if not manage_catalogue:
            entries = cached
        if _should_persist_sample_catalogue(
            read_only=read_only,
            manage_catalogue=manage_catalogue,
            archive_entries=archive_entries,
            cached_archives=cached_archives,
            invalid=invalid,
            cached=cached,
            entries=entries,
            path=path,
        ):
            _write_sample_catalogue(
                repo,
                path,
                header,
                entries,
                archive_entries,
                expected_cache_sha256,
            )
            counters["catalogue_generated_state_written"] = True
        counters["archive_checkpoint_proofs_written"] = _update_archive_proofs(
            repo, key_path, proof_state, archive_entries, read_only=read_only
        )
        spans.save(archive_entries)
        if live_passages is not None:
            live_passages.save(entries)
            counters["transcript_text_persisted"] = bool(
                live_passages.preimage or live_passages.accounting["sources_written"]
            )
        _save_archive_passages(
            passages,
            archive_entries,
            compressed_sampling_deadline,
            counters,
            priming=prime_archive_passages,
            read_budget=per_turn_read_budget,
        )
    counters["actual_source_bytes_read"] = _actual_read_bytes(counters)
    for key in parser_stats:
        parser_stats[key] += counters["compressed_parser_stats"][key]
    return sections, parser_stats, counters


def _sample_live_transcript(
    source,
    cached_entry,
    entries,
    sections,
    parser_stats,
    counters,
    maximum_line_bytes,
    live_passages,
    *,
    read_budget: int | None = None,
):
    try:
        found, entry = _catalogue_source_sections(
            source,
            cached_entry,
            maximum_line_bytes,
            counters,
            passages=live_passages,
            read_budget=read_budget,
        )
    except (_UnstableConversationSource, OSError):
        # A transient append/replacement race affects only that
        # source. Continue with other stable sources and report the
        # omission; no cached body from the changing source is served.
        counters["unstable_sources_omitted"] += 1
        if _catalogue_entry_valid(cached_entry, maximum_line_bytes) and cached_entry[
            "proof"
        ] == _catalogue_proof(source):
            # Keep the prior offsets so the next sample can
            # resume from its verified cursor instead of discarding it.
            entries[source["source_path"]] = cached_entry
        return
    if entry is not None:
        entries[source["source_path"]] = entry
        if (
            sum(len(item["records"]) for item in entries.values())
            > CATALOGUE_MAXIMUM_RECORDS
        ):
            raise ConversationInsightError(
                "conversation catalogue record limit exceeded"
            )
        for key in parser_stats:
            parser_stats[key] += entry["parser_stats"][key]
    sections.extend(found)


def _validated_caller_identity(
    current_conversation_id: str | None,
    current_turn_id: str | None,
    parent_conversation_id: str | None,
    ancestor_conversation_ids: list[str] | None,
    history_review: bool,
) -> dict[str, Any]:
    identity: dict[str, Any] = {}
    for field, value in (
        ("current_conversation_id", current_conversation_id),
        ("current_turn_id", current_turn_id),
        ("parent_conversation_id", parent_conversation_id),
    ):
        if value is not None:
            identity[field] = _identity_value(value, field)
    ancestors = [] if ancestor_conversation_ids is None else ancestor_conversation_ids
    if not isinstance(ancestors, list) or len(ancestors) > 16:
        raise ConversationInsightError(
            "ancestor_conversation_ids must contain at most 16 identities"
        )
    identity["ancestor_conversation_ids"] = list(
        dict.fromkeys(
            _identity_value(value, "ancestor_conversation_ids") for value in ancestors
        )
    )
    if type(history_review) is not bool:
        raise ConversationInsightError("history_review must be boolean")
    identity["history_review"] = history_review
    return identity


def _matches_request_echo(
    section: Mapping[str, Any],
    normalized_query: str,
    key: bytes | None,
) -> bool:
    if "_archive_features" in section:
        assert key is not None
        return section["_archive_features"]["echo"] == _request_echo_hash(
            key, normalized_query
        )
    if "_archive_passage" in section:
        return section["_archive_passage"]["echo"] == _sha256(
            normalized_query.encode("utf-8")
        )
    return (
        _normalized_text(_strip_request_envelope(str(section["text"])))
        == normalized_query
    )


def _continuity_identity_filter(
    sections: list[dict[str, Any]],
    sources: list[Mapping[str, Any]],
    identity: Mapping[str, Any],
    query: str,
    archive_key: bytes | None = None,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    current = identity.get("current_conversation_id")
    turn = identity.get("current_turn_id")
    lineage = _conversation_lineage(sources, identity, current)
    normalized_query = _normalized_text(query)
    latest_query = {
        section["conversation_id"]: index
        for index, section in enumerate(sections)
        if section["conversation_id"] == current
        and section["role"] == "user"
        and _matches_request_echo(section, normalized_query, archive_key)
    }
    omitted: dict[str, int] = {}
    kept = []
    for index, section in enumerate(sections):
        reason = _continuity_omission(
            section,
            lineage,
            identity,
            current,
            turn,
            latest_query.get(current) == index,
        )
        if reason:
            omitted[reason] = omitted.get(reason, 0) + 1
        else:
            kept.append(section)
    return kept, {
        "status": "conversation_and_turn"
        if current and turn
        else (
            "conversation_only"
            if current
            else ("ancestry_only" if lineage else "unavailable")
        ),
        "history_review": identity["history_review"],
        "active_lineage_filter_available": bool(lineage),
        "lineage_conversation_count": len(lineage),
        "omitted_sections": omitted,
        "source_origin_unavailable_count": sum(
            source.get("source_origin", "unknown") == "unknown" for source in sources
        ),
        "delegated_parent_unavailable_count": sum(
            source.get("source_origin") == "delegated"
            and not source.get("parent_conversation_id")
            for source in sources
        ),
    }


def _conversation_lineage(sources, identity, current):
    lineage = set(identity["ancestor_conversation_ids"])
    lineage.update(
        value for value in (current, identity.get("parent_conversation_id")) if value
    )
    # Walk verified session metadata both ways so children and siblings remain
    # excluded even when only their common parent appears in caller identity.
    if lineage:
        for _ in range(len(sources)):
            before = len(lineage)
            for source in sources:
                parent = source.get("parent_conversation_id")
                if source["conversation_id"] in lineage and parent:
                    lineage.add(parent)
                if parent in lineage:
                    lineage.add(source["conversation_id"])
            if len(lineage) == before:
                break
    return lineage


def _continuity_omission(section, lineage, identity, current, turn, is_latest_query):
    reason = None
    in_lineage = section["conversation_id"] in lineage
    if not identity["history_review"]:
        if section.get("source_origin") == "delegated":
            if in_lineage:
                reason = "active_delegated_lineage"
            elif section["role"] == "user":
                reason = "delegated_instruction_is_not_owner_statement"
        elif in_lineage and section["role"] == "assistant":
            reason = "active_lineage_assistant"
        elif in_lineage and section["role"] == "user":
            reason = "active_lineage_user"
        matches_latest_query = is_latest_query and (
            not section.get("turn_id") or not turn or turn.startswith("inv-")
        )
        if section["conversation_id"] == current and (
            (turn and section.get("turn_id") == turn) or matches_latest_query
        ):
            reason = "current_turn"
    return reason


def _without_unanswered_query_echo(
    sections: list[dict[str, Any]],
    query: str,
    archive_key: bytes | None = None,
) -> list[dict[str, Any]]:
    """Omit only a source's final user section when it repeats this request."""
    normalized_query = _normalized_text(query)
    last_by_source = {
        str(section["source_path"]): index for index, section in enumerate(sections)
    }
    return [
        section
        for index, section in enumerate(sections)
        if not (
            index == last_by_source[str(section["source_path"])]
            and section["role"] == "user"
            and _matches_request_echo(section, normalized_query, archive_key)
        )
    ]


def _collect_runtime_tree_members(runtime_root: Path) -> set[str] | None:
    actual: set[str] = set()
    for item in runtime_root.rglob("*"):
        if item.is_symlink():
            return None
        if not item.is_dir():
            actual.add(item.relative_to(runtime_root).as_posix())
            if len(actual) > 1025:
                return None
    return actual


def _verify_manifest_member_file(
    runtime_root: Path, rel_name: str, record: Any, flags: int
) -> bool:
    if not isinstance(record, dict):
        return False
    size = record.get("bytes")
    expected_hash = record.get("sha256")
    if (
        type(size) is not int
        or not 0 <= size <= 32 * 1024 * 1024
        or not isinstance(expected_hash, str)
    ):
        return False
    member = runtime_root / rel_name
    with os.fdopen(os.open(member, flags), "rb") as stream:
        info = os.fstat(stream.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_size != size:
            return False
        data = stream.read(size + 1)
    return len(data) == size and _sha256(data) == expected_hash


def _verify_manifest_members(
    runtime_root: Path, declaration: Mapping[str, Any]
) -> bool:
    entries = declaration.get("entries")
    files = declaration.get("files")
    runtime_id = declaration.get("runtime_id")
    if (
        not isinstance(entries, list)
        or not isinstance(files, dict)
        or len(files) > 1024
        or not isinstance(runtime_id, str)
    ):
        return False
    identity_blob = _canonical_json({"schema": 1, "entries": entries, "files": files})
    if _sha256(identity_blob) != runtime_id:
        return False
    actual = _collect_runtime_tree_members(runtime_root)
    if actual is None or actual != (set(files) | {"CONTEXT_RUNTIME.json"}):
        return False
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)
    return all(
        _verify_manifest_member_file(runtime_root, rel_name, record, flags)
        for rel_name, record in files.items()
    )


def _inprocess_runtime_receipt_matches(
    runtime_root_str: str, mtime_ns: int, size: int, runtime_id: str
) -> bool:
    for mod_name in ("prepare_context_runtime", "scripts.prepare_context_runtime"):
        mod = sys.modules.get(mod_name)
        getter = getattr(mod, "get_verified_runtime_receipt", None) if mod else None
        if callable(getter) and getter(runtime_root_str, mtime_ns, size) == runtime_id:
            return True
    return False


@lru_cache(maxsize=4)
def _cached_verified_runtime_identity(
    runtime_root_str: str, mtime_ns: int, size: int
) -> tuple[str, bool, str | None]:
    runtime_root = Path(runtime_root_str)
    manifest = runtime_root / "CONTEXT_RUNTIME.json"
    with manifest.open("rb") as handle:
        content = handle.read(512 * 1024 + 1)
    if len(content) > 512 * 1024:
        return "unavailable", False, None
    declaration = json.loads(content)
    runtime_id = (
        declaration.get("runtime_id") if isinstance(declaration, dict) else None
    )
    schema = (
        declaration.get("schema", declaration.get("schema_version"))
        if isinstance(declaration, dict)
        else None
    )
    compatible_schema = isinstance(declaration, dict) and (
        "schema" not in declaration
        or "schema_version" not in declaration
        or declaration["schema"] == declaration["schema_version"]
    )
    if not (
        compatible_schema
        and schema == 1
        and isinstance(runtime_id, str)
        and re.fullmatch(r"[A-Za-z0-9_./:-]{1,256}", runtime_id)
    ):
        return "unavailable", False, None
    if _inprocess_runtime_receipt_matches(
        runtime_root_str, mtime_ns, size, runtime_id
    ) or _verify_manifest_members(runtime_root, declaration):
        return "verified", True, runtime_id
    return "hash_mismatch", False, runtime_id


def _sampler_runtime_identity() -> dict[str, Any]:
    identity = {
        "resolved_sampler_path": str(Path(__file__).resolve()),
        "resolved_runtime_root": str(ROOT),
        "manifest_status": "absent",
        "manifest_hashes_verified": False,
    }
    manifest = ROOT / "CONTEXT_RUNTIME.json"
    try:
        if not manifest.exists():
            return identity
        if manifest.is_symlink() or not manifest.is_file():
            identity["manifest_status"] = "unavailable"
            return identity
        info = manifest.stat()
        status, verified, runtime_id = _cached_verified_runtime_identity(
            str(ROOT), info.st_mtime_ns, info.st_size
        )
        identity["manifest_status"] = status
        identity["manifest_hashes_verified"] = verified
        if runtime_id is not None:
            identity["manifest_runtime_id"] = runtime_id
    except (OSError, UnicodeDecodeError, json.JSONDecodeError, ValueError):
        identity["manifest_status"] = "unavailable"
    return identity


def _repo_configured_continuity_cap(repo: Path, contract_ceiling: int) -> int:
    """Honor .agents/shield_config.json continuity_packet_max_bytes when present."""
    try:
        config_path = _guard_repository_path(
            repo, repo / ".agents/shield_config.json", "repository shield config"
        )
        if not config_path.is_file() or config_path.is_symlink():
            return contract_ceiling
        raw = config_path.read_bytes()
        if len(raw) > 262144:
            return contract_ceiling
        saved = json.loads(raw.decode("utf-8"))
        if not isinstance(saved, dict):
            return contract_ceiling
        cap = saved.get("continuity_packet_max_bytes")
        if type(cap) is int and 1024 <= cap <= contract_ceiling:
            return cap
    except (OSError, ValueError, ConversationInsightError):
        return contract_ceiling
    return contract_ceiling


def _conversation_packet(
    *,
    discovery: Mapping[str, Any],
    sampling: Mapping[str, Any],
    query: str,
    query_intent: str,
    query_reduced: bool,
    selected_sources: list[Mapping[str, Any]],
    total_source_bytes: int,
    sources_skipped_for_budget: int,
    ranked_count: int,
    parser_stats: Mapping[str, int],
    relationship_terms: set[str],
    relationship_sources: list[str],
    effective_packet_bytes: int,
    configured_packet_bytes: int,
    now: datetime | None,
) -> dict[str, Any]:
    limits = sampling["limits"]
    return {
        "schema_version": 1,
        "packet_kind": "bounded_workspace_conversation_context",
        "repo_scope": discovery["repo_scope"],
        "generated_at": _timestamp(now),
        "sampler_runtime_identity": _sampler_runtime_identity(),
        "query_sha256": _sha256(query.encode("utf-8")),
        "query_text_stored": False,
        "query_input_characters": len(query),
        "query_intent_characters": len(query_intent),
        "query_reduced": query_reduced,
        "calibration": sampling["calibration"],
        "workspace_match": sampling["workspace_match"],
        "clients": sampling["clients"],
        "source_count": len(selected_sources),
        "source_count_by_client": {
            "codex": sum(item["client"] == "codex" for item in selected_sources),
            "antigravity": sum(
                item["client"] == "antigravity" for item in selected_sources
            ),
        },
        "source_bytes_read": total_source_bytes,
        "source_bytes_read_accounting": "selected_file_sizes",
        "sources_skipped_for_budget": sources_skipped_for_budget,
        "candidate_section_count": ranked_count,
        "parser_stats": parser_stats,
        "selection_policy": {
            "included_sections": sampling["included_sections"],
            "excluded_sections": sampling["excluded_sections"],
            "relevance_signals": sampling["relevance_signals"],
            "selection_floors": sampling["selection_floors"],
            "relationship_strategy": "bounded_repository_cooccurrence_v1",
            "relationship_sources": relationship_sources,
            "relationship_term_count": len(relationship_terms),
            "maximum_query_intent_characters": int(
                limits["maximum_query_intent_characters"]
            ),
            "maximum_sections": int(limits["maximum_sections"]),
            "maximum_section_characters": int(limits["maximum_section_characters"]),
            "maximum_packet_bytes": effective_packet_bytes,
            "configured_maximum_packet_bytes": configured_packet_bytes,
        },
        "memory_boundary": {
            "output_persisted": False,
            "output_is_memory_tier": False,
            "durable_memory_written": False,
            "original_sources_mutated": False,
            "complete_conversations_copied": False,
        },
        "sections": [],
    }


def _fill_packet_sections(
    packet: dict[str, Any],
    selection_order: list[dict[str, Any]],
    maximum_sections: int,
    maximum_packet_bytes: int,
    *,
    compact: bool = False,
) -> None:
    size = len(_serialize_packet({**packet, "packet_bytes": 0}, compact=compact))
    empty = len(_serialize_packet({"sections": []}, compact=compact))
    # Serializing one item under the same key preserves nested indentation.
    # For subsequent items, a separator replaces the first item's surrounding
    # newlines and indent (pretty) or adds one comma (compact).
    repeat_adjustment = 1 if compact else -2
    for rank, section in enumerate(selection_order[:maximum_sections], start=1):
        candidate = {**section, "rank": rank}
        measured = (
            len(_serialize_packet({"sections": [candidate]}, compact=compact)) - empty
        )
        size += measured + (repeat_adjustment if packet["sections"] else 0)
        if size > maximum_packet_bytes - 16:
            break
        packet["sections"].append(candidate)


def _add_archive_diagnostics(
    packet: dict,
    diagnostics: Mapping[str, Any],
    maximum: int,
    compact: bool,
) -> int:
    """Keep optional metrics within the packet allowance and return its zero-field size."""
    measured = {**packet, "packet_bytes": 0}
    if not diagnostics:
        return len(_serialize_packet(measured, compact=compact))
    receipt = packet["catalogue_receipt"]
    receipt.update(diagnostics)
    size = len(_serialize_packet(measured, compact=compact))
    if size + 16 <= maximum:
        return size
    for name in diagnostics:
        del receipt[name]
    size = len(_serialize_packet(measured, compact=compact))
    # One receipt field has the same nested indentation whether measured
    # alone or beside other fields. A nonempty receipt adds a separator and
    # shares the braces' surrounding indentation, just as section arrays do.
    empty_receipt_size = len(
        _serialize_packet({"catalogue_receipt": {}}, compact=compact)
    )
    for name, value in diagnostics.items():
        field_size = len(
            _serialize_packet({"catalogue_receipt": {name: value}}, compact=compact)
        )
        candidate_size = size + field_size - empty_receipt_size
        if receipt:
            candidate_size += 1 if compact else -2
        if candidate_size + 16 <= maximum:
            receipt[name] = value
            size = candidate_size
    return size


def _apply_sample_ranking(
    raw_sections,
    discovery,
    sampling,
    caller_identity,
    query,
    query_intent,
    relationship_terms,
    exclude_echo,
    bootstrap,
    replay,
) -> tuple[list[dict], list[dict], dict]:
    key = replay.key if replay else None
    sections, identity = _continuity_identity_filter(
        raw_sections, discovery["sources"], caller_identity, query, key
    )
    if exclude_echo:
        filtered = _without_unanswered_query_echo(sections, query, key)
        if len(filtered) != len(sections):
            identity["omitted_sections"]["unanswered_query_echo"] = len(sections) - len(
                filtered
            )
        sections = filtered
    ranked = _rank_sections(
        sections,
        query_intent,
        int(sampling["limits"]["maximum_section_characters"]),
        relationship_terms,
        prefer_subject_anchors=not bootstrap,
        archive_replay=replay,
        defer_excerpt=True,
    )
    if bootstrap:
        owner_facets = {
            "correction",
            "constraint",
            "decision",
            "failure",
            "open_loop",
            "goal",
        }
        for section in ranked:
            if _owner_section(section) and owner_facets.intersection(
                section["relevance_signals"]
            ):
                section["relevance_signals"].append("bootstrap_owner_context")
    selection = _diverse_selection_order(
        ranked,
        [
            client
            for client in sampling["clients"]
            if any(row["client"] == client for row in ranked)
        ],
        query_term_count=len(_relevance_terms(query_intent)),
        bootstrap=bootstrap,
        prefer_subject_anchors=not bootstrap,
        prefer_conversation_diversity=not caller_identity["history_review"],
    )
    return ranked, selection, identity


def _account_for_selective_retry(
    receipt: dict[str, Any],
    replay: _ArchiveRankReplay,
) -> None:
    attempt = replay.attempt_counters
    source_read_counters = (
        "full_scan_bytes",
        "appended_scan_bytes",
        "eligible_record_bytes_read",
        "guard_bytes_read",
        "compressed_decompressed_bytes_read",
    )
    receipt["compressed_selective_fallback_bytes"] = replay.decoded_bytes
    receipt["actual_source_bytes_read"] += sum(
        attempt.get(key, 0) for key in source_read_counters
    )
    for key in (*source_read_counters, "catalogue_bytes_read"):
        receipt[key] += attempt.get(key, 0)
    attempted_passages = attempt.get("compressed_passage_cache")
    if attempted_passages:
        passages = receipt.setdefault("compressed_passage_cache", {})
        for key in ("cache_bytes_read", "sha256_bytes_read", "sources_written"):
            passages[key] = passages.get(key, 0) + attempted_passages[key]
        receipt["actual_source_bytes_read"] += attempted_passages["sha256_bytes_read"]
        receipt["compressed_source_text_persisted"] |= bool(
            attempted_passages["sources_written"]
        )
    attempted_live = attempt.get("live_passage_cache")
    if attempted_live:
        live = receipt.setdefault("live_passage_cache", {})
        for key in ("cache_bytes_read", "prefix_bytes_read", "sources_written"):
            live[key] = live.get(key, 0) + attempted_live[key]
        receipt["actual_source_bytes_read"] += attempted_live["prefix_bytes_read"]
        receipt["transcript_text_persisted"] |= bool(attempted_live["sources_written"])
    for key in (
        "catalogue_generated_state_written",
        "archive_checkpoint_proofs_written",
    ):
        receipt[key] |= bool(attempt.get(key))
    receipt["selective_retry_live_sources"] = {
        "rebuilt": attempt.get("sources_rebuilt", 0),
        "reused": attempt.get("sources_reused", 0),
    }


def _sample_ranked_archive_context(
    discovery,
    sampling,
    selected_sources,
    caller_identity,
    query,
    query_intent,
    relationship_terms,
    relationship_sources,
    max_sections,
    overall_deadline,
    *,
    exclude_echo,
    bootstrap,
    prime_archive_passages,
) -> _RankedSample:
    limits = sampling["limits"]
    maximum_bytes = int(limits["maximum_total_source_bytes"])
    max_line = int(limits["maximum_line_bytes"])
    history_review = caller_identity["history_review"]
    selective = (
        not history_review
        and bool(_archive_phrase_parts(query_intent.casefold()))
        and any(
            source["format"] == "codex_jsonl_zstd_v1" for source in selected_sources
        )
    )
    replay = (
        _ArchiveRankReplay(
            query_intent,
            relationship_terms,
            max_line,
            int(limits["maximum_section_characters"]),
        )
        if selective
        else None
    )
    archive_deadline = _compressed_sampling_deadline(overall_deadline)
    per_turn_read_budget = (
        None
        if (history_review or prime_archive_passages)
        else PER_TURN_SOURCE_READ_BUDGET_BYTES
    )
    skip_conversation_ids = (
        frozenset()
        if history_review
        else frozenset(
            _conversation_lineage(
                discovery["sources"],
                caller_identity,
                caller_identity.get("current_conversation_id"),
            )
        )
    )
    failed_replay = None
    while True:
        spent = failed_replay.decoded_bytes if failed_replay is not None else 0
        try:
            raw, parser, receipt = _parse_sample_sources(
                selected_sources,
                max_line,
                int(limits["maximum_metadata_scan_bytes"]),
                maximum_bytes - spent,
                discovery,
                overall_deadline=overall_deadline,
                verify_archive_bytes=history_review,
                archive_replay=replay,
                archive_deadline=archive_deadline,
                allow_archive_passages=not history_review,
                prime_archive_passages=prime_archive_passages,
                per_turn_read_budget=per_turn_read_budget,
                skip_conversation_ids=skip_conversation_ids,
            )
            ranked, order, identity = _apply_sample_ranking(
                raw,
                discovery,
                sampling,
                caller_identity,
                query,
                query_intent,
                relationship_terms,
                exclude_echo,
                bootstrap,
                replay,
            )
            if receipt.get("active_lineage_sources_skipped"):
                identity["omitted_sections"]["active_lineage_sources"] = receipt[
                    "active_lineage_sources_skipped"
                ]
            if replay:
                replay.materialize(
                    order,
                    max_sections,
                    maximum_bytes,
                    archive_deadline,
                    receipt,
                    read_budget=per_turn_read_budget,
                )
        except (_ArchiveReplayUnavailable, _UnstableConversationSource):
            if replay is None:
                raise
            failed_replay = replay
            replay = None
            continue
        terms = _query_terms(query_intent)
        maximum_characters = int(limits["maximum_section_characters"])
        for item in order[:max_sections]:
            if "_redacted_text" in item:
                item["content"], item["content_truncated"] = _bounded_excerpt(
                    item.pop("_redacted_text"),
                    terms,
                    relationship_terms,
                    maximum_characters,
                )
        if failed_replay is not None:
            _account_for_selective_retry(receipt, failed_replay)
        return _RankedSample(
            len(ranked),
            len(order),
            order[:max_sections],
            parser,
            receipt,
            identity,
            relationship_terms,
            relationship_sources,
        )


def _archive_cutoff_ns(archive_only: bool, cutoff: str | None) -> int | None:
    if cutoff is None:
        return None
    if not archive_only:
        raise ConversationInsightError("archive cutoff requires archive-only sampling")
    timestamp = _parse_timestamp(cutoff, "archive cutoff")
    utc = datetime.fromisoformat(timestamp.replace("Z", "+00:00"))
    duration = utc - datetime(1970, 1, 1, tzinfo=timezone.utc)
    return (
        duration.days * 86400 + duration.seconds
    ) * 10**9 + duration.microseconds * 1000


def _archive_discovery_window(discovery, selected_sources):
    sources = [
        source
        for source in selected_sources
        if source["format"] == "codex_jsonl_zstd_v1"
    ]
    return {
        **discovery,
        "sources": sources,
        "source_count": len(sources),
        "source_count_by_client": {"codex": len(sources), "antigravity": 0},
    }


def _archive_hot_window(
    repo_scope,
    archive_only,
    cutoff_ns,
    query,
    query_intent,
    identity,
    sampling,
    exclude_echo,
    deadline,
) -> tuple[_ArchiveHotWindow | None, list | None]:
    if os.name != "posix" or not archive_only or identity["history_review"]:
        return None, None
    repo = _canonical_repository(repo_scope)
    records = list(_semantic_source_records(repo))
    semantic_inputs = [
        (path, suffix, _sha256(content.encode("utf-8")))
        for path, suffix, content in records
    ]
    signature = _sha256(
        _canonical_json(
            [
                _ARCHIVE_HOT_RANKING_VERSION,
                DISCOVERY_INDEX_PARSER_VERSION,
                CATALOGUE_PARSER_VERSION,
                ARCHIVE_CHECKPOINT_PARSER_VERSION,
                _ARCHIVE_SPANS_OWNER,
                _ARCHIVE_SPANS_RANKING_VERSION,
                query,
                query_intent,
                semantic_inputs,
                identity,
                sampling,
                exclude_echo,
            ]
        )
    )
    try:
        window = _ArchiveHotWindow(repo, signature, cutoff_ns, deadline)
    except ConversationInsightError:
        return None, records
    return window, records


def _sample_with_archive_window(
    discovery,
    sampling,
    selected_sources,
    caller_identity,
    query,
    query_intent,
    max_sections,
    overall_deadline,
    exclude_echo,
    bootstrap,
    window,
    records,
    *,
    prime_archive_passages,
) -> tuple[_RankedSample, _ArchiveHotWindow | None]:
    if window is not None and Path(discovery["repo_scope"]) != window.repo:
        window, records = None, None
    if window is not None:
        window.bind(discovery, selected_sources)
        cached = window.read()
        if cached is not None:
            return cached, window
    relationship_terms, relationship_sources = _repository_relationship_terms(
        Path(discovery["repo_scope"]), _query_terms(query_intent), records=records
    )
    sample = _sample_ranked_archive_context(
        discovery,
        sampling,
        selected_sources,
        caller_identity,
        query,
        query_intent,
        relationship_terms,
        relationship_sources,
        max_sections,
        overall_deadline,
        exclude_echo=exclude_echo,
        bootstrap=bootstrap,
        prime_archive_passages=prime_archive_passages,
    )
    return sample, window


def _sample_discovery(
    repo_scope,
    contract_path,
    history_review,
    source_roots,
    archive_only,
    sampling,
    archive_request,
    *,
    prime_archive_passages,
):
    def discover():
        discovery = discover_conversations(
            repo_scope,
            contract_path=contract_path,
            prefer_owner_history=not history_review,
            **source_roots,
        )
        selection = _select_sampling_window(
            discovery, sampling, history_review, archive_only, archive_request[0]
        )
        return discovery, selection

    if (
        os.name != "posix"
        or not archive_only
        or history_review
        or prime_archive_passages
    ):
        discovery, selection = discover()
        return discovery, None, None, selection
    if os.environ.get("ANISGUARD_CONNECTED_SCOPE_READ_ONLY") == "1":
        repo = _canonical_repository(repo_scope)
        try:
            hot_path = _guard_repository_path(
                repo,
                repo / ".agents/working/conversation-archive-hot-v1.bin",
                "conversation archive hot cache",
            )
            hot_exists = hot_path.exists()
        except ConversationInsightError:
            hot_exists = False
        if not hot_exists:
            discovery, selection = discover()
            return discovery, None, None, selection

    from concurrent.futures import ThreadPoolExecutor
    from threading import Event

    cancelled = Event()
    rosters = {}

    def prepare_proof():
        window, records = _archive_hot_window(
            repo_scope, archive_only, *archive_request
        )
        if window is not None:
            window.prepare_proof(
                _conversation_input_roots(**source_roots), rosters, cancelled
            )
        return window, records

    with ThreadPoolExecutor(max_workers=1) as pool:
        try:
            proof = pool.submit(prepare_proof)
        except RuntimeError:
            discovery, selection = discover()
            return discovery, None, None, selection
        try:
            discovery, selection = discover()
            rosters["current"] = _archive_proof_sources(selection[2])
            if "cached" in rosters and rosters["current"] != rosters["cached"]:
                cancelled.set()
            window, records = proof.result()
        finally:
            cancelled.set()
    return discovery, window, records, selection


def _select_sampling_window(
    discovery, sampling, history_review, archive_only, cutoff_ns
):
    limits = sampling["limits"]
    eligible_sources = discovery["sources"]
    if cutoff_ns is not None:
        eligible_sources = [
            source
            for source in eligible_sources
            if source["format"] != "codex_jsonl_zstd_v1"
            or source["metadata_identity"]["mtime_ns"] <= cutoff_ns
        ]
    order = _source_selection_order(
        eligible_sources,
        list(sampling["clients"]),
        int(limits["minimum_sources_per_available_client"]),
        int(limits["maximum_sampled_sources"]),
        prefer_owner_history=not history_review,
    )
    selected, total_bytes = _select_sample_sources(
        order,
        int(limits["maximum_sampled_sources"]),
        int(limits["maximum_total_source_bytes"]),
    )
    if archive_only:
        # Replay the archived contribution of the ordinary bounded source window.
        discovery = _archive_discovery_window(discovery, selected)
        order = selected = discovery["sources"]
        total_bytes = sum(source["source_bytes"] for source in selected)
    return discovery, order, selected, total_bytes


def _save_archive_window_receipt(window, packet, sample, supplemental, maximum):
    if window is None or maximum < 8192:
        return
    receipt = packet["catalogue_receipt"]
    replayed = sample.receipt.get("compressed_passage_cache", {}).get(
        "sources_replayed", 0
    )
    if (
        len(packet["sections"]) == len(sample.selection)
        and not sample.receipt.get("compressed_hot_window_hit")
        and replayed < len(window.sources)
        and window.write(sample)
    ):
        receipt["compressed_source_text_persisted"] = True
        supplemental["compressed_hot_window_written"] = True
    sha_bytes = window.accounting["sha256_bytes_read"]
    if sha_bytes or sample.receipt.get("compressed_hot_window_hit"):
        receipt["actual_source_bytes_read"] += sha_bytes
        supplemental["compressed_hot_source_sha256_bytes_read"] = sha_bytes


def _sample_source_coverage(discovery, source_order, selected, archive_only, cutoff_ns):
    sampled_paths = {source["source_path"] for source in selected}
    unsampled = [
        source for source in source_order if source["source_path"] not in sampled_paths
    ]
    coverage = {
        "strategy": "recent_and_history_strata",
        "discovered": len(discovery["sources"]),
        "unsampled": len(unsampled),
        "next_conversation_ids": [
            source["conversation_id"] for source in unsampled[:4]
        ],
        "complete_history_review": False,
    }
    if archive_only:
        coverage.update(archive_only=True, archive_cutoff_epoch_ns=cutoff_ns)
    return coverage


def sample_conversation_context(
    repo_scope: str | os.PathLike[str],
    query: str,
    *,
    contract_path: Path | None = None,
    codex_sessions_root: str | os.PathLike[str] | None = None,
    codex_archived_sessions_root: str | os.PathLike[str] | None = None,
    antigravity_root: str | os.PathLike[str] | None = None,
    maximum_packet_bytes: int | None = None,
    exclude_unanswered_query_echo: bool = False,
    compact: bool = False,
    current_conversation_id: str | None = None,
    current_turn_id: str | None = None,
    parent_conversation_id: str | None = None,
    ancestor_conversation_ids: list[str] | None = None,
    history_review: bool = False,
    archive_only: bool = False,
    archive_cutoff: str | None = None,
    prime_archive_passages: bool = False,
    now: datetime | None = None,
) -> dict[str, Any]:
    """Return relevant workspace sections and optionally prime redacted archive state."""
    if type(prime_archive_passages) is not bool:
        raise ConversationInsightError("prime_archive_passages must be boolean")
    if prime_archive_passages and (
        history_review or os.environ.get("ANISGUARD_CONNECTED_SCOPE_READ_ONLY") == "1"
    ):
        raise ConversationInsightError(
            "archive passage priming requires writable ordinary sampling"
        )
    overall_deadline = time.monotonic() + SAMPLE_OVERALL_ZSTD_BUDGET_SECONDS
    sampling = load_conversation_sampling_policy(contract_path)
    cutoff_ns = _archive_cutoff_ns(archive_only, archive_cutoff)
    caller_identity = _validated_caller_identity(
        current_conversation_id,
        current_turn_id,
        parent_conversation_id,
        ancestor_conversation_ids,
        history_review,
    )
    query_intent, query_reduced = _validated_query_intent(query, sampling)
    discovery, window, records, selection = _sample_discovery(
        repo_scope,
        contract_path,
        history_review,
        {
            "codex_sessions_root": codex_sessions_root,
            "codex_archived_sessions_root": codex_archived_sessions_root,
            "antigravity_root": antigravity_root,
        },
        archive_only,
        sampling,
        (
            cutoff_ns,
            query,
            query_intent,
            caller_identity,
            sampling,
            exclude_unanswered_query_echo,
            overall_deadline,
        ),
        prime_archive_passages=prime_archive_passages,
    )
    limits = sampling["limits"]
    contract_packet_bytes = int(limits["maximum_packet_bytes"])
    configured_packet_bytes = _repo_configured_continuity_cap(
        Path(discovery["repo_scope"]), contract_packet_bytes
    )
    effective_packet_bytes = _effective_packet_limit(
        maximum_packet_bytes,
        contract_packet_bytes if history_review else configured_packet_bytes,
        history_review=history_review,
    )
    discovery, source_order, selected_sources, total_source_bytes = selection
    sources_skipped_for_budget = len(source_order) - len(selected_sources)
    bootstrap = query == BOOTSTRAP_QUERY
    max_sections = 32 if history_review else int(limits["maximum_sections"])
    sample, window = _sample_with_archive_window(
        discovery,
        sampling,
        selected_sources,
        caller_identity,
        query,
        query_intent,
        max_sections,
        overall_deadline,
        exclude_unanswered_query_echo and not history_review,
        bootstrap,
        window,
        records,
        prime_archive_passages=prime_archive_passages,
    )
    (
        ranked_count,
        selection_count,
        selection_order,
        parser_stats,
        catalogue_receipt,
        identity_receipt,
        relationship_terms,
        relationship_sources,
    ) = sample
    compressed_scan = discovery["scan"]["codex"]
    compressed_activity = any(
        compressed_scan.get(key, 0)
        for key in (
            "compressed_sources_examined",
            "compressed_sources_omitted",
            "duplicate_conversations_omitted",
        )
    )
    if not compressed_activity:
        catalogue_receipt = {
            key: value
            for key, value in catalogue_receipt.items()
            if not key.startswith("compressed_")
        }
    packet = _conversation_packet(
        discovery=discovery,
        sampling=sampling,
        query=query,
        query_intent=query_intent,
        query_reduced=query_reduced,
        selected_sources=selected_sources,
        total_source_bytes=total_source_bytes,
        sources_skipped_for_budget=sources_skipped_for_budget,
        ranked_count=ranked_count,
        parser_stats=parser_stats,
        relationship_terms=relationship_terms,
        relationship_sources=relationship_sources,
        effective_packet_bytes=effective_packet_bytes,
        configured_packet_bytes=configured_packet_bytes,
        now=now,
    )
    supplemental_archive = {
        key: catalogue_receipt[key]
        for key in (
            "compressed_ranked_sources",
            "compressed_selective_sources_decoded",
            "compressed_selective_fallback_bytes",
            "selective_retry_live_sources",
            "compressed_hot_window_hit",
            "compressed_hot_window_written",
            "compressed_hot_stat_identity_reused",
            "compressed_hot_source_sha256_bytes_read",
            "compressed_passage_cache",
            "live_passage_cache",
        )
        if key in catalogue_receipt
    }
    _attach_sampler_telemetry(
        packet,
        catalogue_receipt,
        supplemental_archive,
        compressed_activity,
        effective_packet_bytes,
        configured_packet_bytes,
        relationship_sources,
        relationship_terms,
        limits,
        query_intent,
        bootstrap,
    )
    packet["caller_identity"] = identity_receipt
    packet["source_coverage"] = _sample_source_coverage(
        discovery, source_order, selected_sources, archive_only, cutoff_ns
    )
    _annotate_sample_coverage(
        packet,
        discovery,
        history_review,
        compressed_activity,
        compressed_scan,
        catalogue_receipt,
    )
    packet["irrelevant_sections_omitted"] = ranked_count - selection_count
    packet["relevant_sections_omitted_for_budget"] = selection_count
    minimum_packet = {**packet, "selected_section_count": 0, "packet_bytes": 0}
    if (
        len(_serialize_packet(minimum_packet, compact=compact)) + 8
        > effective_packet_bytes
    ):
        raise ConversationInsightError("conversation packet metadata exceeds its limit")
    _fill_packet_sections(
        packet,
        selection_order,
        max_sections,
        effective_packet_bytes,
        compact=compact,
    )
    packet["selected_section_count"] = len(packet["sections"])
    packet["relevant_sections_omitted_for_budget"] = selection_count - len(
        packet["sections"]
    )
    if selection_count > 0 and len(packet["sections"]) == 0:
        raise ConversationInsightError(
            "conversation packet allowance is insufficient for useful continuity"
        )
    _save_archive_window_receipt(
        window, packet, sample, supplemental_archive, effective_packet_bytes
    )
    zero_field_size = _add_archive_diagnostics(
        packet,
        supplemental_archive if effective_packet_bytes >= 8192 else {},
        effective_packet_bytes,
        compact,
    )
    # The serializer emits the byte count as decimal digits. Once its digit
    # width stabilizes, changing its value cannot change the packet size.
    payload_size = zero_field_size - 1
    total = zero_field_size
    while (actual := payload_size + len(str(total))) != total:
        total = actual
    packet["packet_bytes"] = total
    if packet["packet_bytes"] > effective_packet_bytes:
        raise ConversationInsightError("conversation context packet exceeds its limit")
    return packet


def _attach_sampler_telemetry(
    packet,
    catalogue_receipt,
    supplemental_archive,
    compressed_activity,
    effective_packet_bytes,
    configured_packet_bytes,
    relationship_sources,
    relationship_terms,
    limits,
    query_intent,
    bootstrap,
):
    if effective_packet_bytes < 8192:
        packet["selection_policy"] = {
            "budget_mode": "compact_for_envelope",
            "omitted_policy_lists": [
                "included_sections",
                "excluded_sections",
                "relevance_signals",
                "selection_floors",
            ],
            "relationship_strategy": "bounded_repository_cooccurrence_v1",
            "relationship_sources": relationship_sources,
            "relationship_term_count": len(relationship_terms),
            "maximum_query_intent_characters": int(
                limits["maximum_query_intent_characters"]
            ),
            "maximum_sections": int(limits["maximum_sections"]),
            "maximum_section_characters": int(limits["maximum_section_characters"]),
            "maximum_packet_bytes": effective_packet_bytes,
            "configured_maximum_packet_bytes": configured_packet_bytes,
            "client_reservation": "none_relevance_first",
            "subject_term_count": len(_relevance_terms(query_intent)),
            "bootstrap_facets": bootstrap,
        }
        packet["catalogue_receipt"] = {
            "schema_version": catalogue_receipt.get("schema_version", 1),
            "state_kind": catalogue_receipt.get("state_kind", "metadata_offsets"),
            "sources_rebuilt": catalogue_receipt.get("sources_rebuilt", 0),
            "sources_reused": catalogue_receipt.get("sources_reused", 0),
            "metadata_retries": catalogue_receipt.get("metadata_retries", 0),
            "unstable_sources_omitted": catalogue_receipt.get(
                "unstable_sources_omitted", 0
            ),
            "pending_partial_sources": catalogue_receipt.get(
                "pending_partial_sources", 0
            ),
            "full_scan_bytes": catalogue_receipt.get("full_scan_bytes", 0),
            "appended_scan_bytes": catalogue_receipt.get("appended_scan_bytes", 0),
            "catalogue_generated_state_written": catalogue_receipt.get(
                "catalogue_generated_state_written", False
            ),
            "omitted_telemetry": ["byte_accounting_counters"],
        }
    else:
        packet["catalogue_receipt"] = {
            key: value
            for key, value in catalogue_receipt.items()
            if key not in supplemental_archive
        }
        packet["selection_policy"]["client_reservation"] = "none_relevance_first"
        packet["selection_policy"]["subject_term_count"] = len(
            _relevance_terms(query_intent)
        )
        packet["selection_policy"]["bootstrap_facets"] = bootstrap
    if compressed_activity:
        packet["catalogue_receipt"].update(
            compressed_sources_read=catalogue_receipt.get("compressed_sources_read", 0),
            compressed_sources_omitted=catalogue_receipt.get(
                "compressed_sources_omitted", 0
            ),
            compressed_sources_omitted_during_read=catalogue_receipt.get(
                "compressed_sources_omitted_during_read", 0
            ),
            compressed_sources_incomplete=catalogue_receipt.get(
                "compressed_sources_incomplete", 0
            ),
            compressed_source_text_persisted=catalogue_receipt.get(
                "compressed_source_text_persisted", False
            ),
        )
        if effective_packet_bytes < 8192:
            packet["catalogue_receipt"]["omitted_telemetry"].append(
                "compressed_source_omission_reasons"
            )


def _annotate_sample_coverage(
    packet,
    discovery,
    history_review,
    compressed_activity,
    compressed_scan,
    catalogue_receipt,
):
    source_origins = {
        source.get("source_origin", "unknown") for source in discovery["sources"]
    }
    owner_history_priority = (
        not history_review
        and "delegated" in source_origins
        and bool(source_origins - {"delegated"})
    )
    if owner_history_priority:
        if "selection_floors" in packet["selection_policy"]:
            packet["selection_policy"]["selection_floors"] = [
                "direct and unknown sources per client first; delegated sources fill remaining slots",
                *packet["selection_policy"]["selection_floors"][1:],
            ]
        packet["selection_policy"]["source_origin_preference"] = (
            "direct and unknown first; delegated sources fill remaining slots"
        )
        packet["source_coverage"]["source_origin_preference"] = (
            "direct and unknown first; delegated sources fill remaining slots"
        )
    if compressed_activity:
        packet["source_coverage"].update(
            compressed_discovery_omissions=int(
                compressed_scan.get("compressed_sources_omitted", 0)
            ),
            compressed_sources_omitted_during_read=int(
                catalogue_receipt.get("compressed_sources_omitted_during_read", 0)
            ),
            duplicate_conversations_omitted=int(
                compressed_scan.get("duplicate_conversations_omitted", 0)
            ),
        )


def _decode_hex_cli_value(value: str | None, field: str) -> str | None:
    """Decode shell-safe native sidecar arguments without persisting them."""
    if value is None:
        return None
    if not value or len(value) % 2:
        raise ConversationInsightError(f"{field} must be non-empty even-length hex")
    try:
        decoded = bytes.fromhex(value).decode("utf-8")
    except (ValueError, UnicodeDecodeError) as exc:
        raise ConversationInsightError(f"{field} must contain UTF-8 hex") from exc
    if not decoded:
        raise ConversationInsightError(f"{field} must decode to non-empty text")
    return decoded


def _one_cli_value(plain: str | None, encoded: str | None, field: str) -> str:
    decoded = _decode_hex_cli_value(encoded, f"{field}-hex")
    if (plain is None) == (decoded is None):
        raise ConversationInsightError(
            f"provide exactly one of --{field} or --{field}-hex"
        )
    return plain if plain is not None else str(decoded)


def _load_json_file(path: str) -> Any:
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ConversationInsightError(f"Could not read JSON input: {path}") from exc


def _public_sampler_error_code(error: ConversationInsightError) -> str:
    # Child-process diagnostics are a protocol boundary: never expose exception
    # text containing a source path or conversation content to the host.
    if isinstance(error, _ConversationCacheLockBusy):
        return "catalogue_lock_busy"
    return {
        "Codex metadata changed during read": "workspace_metadata_drift",
        "Antigravity metadata changed during read": "workspace_metadata_drift",
        "conversation workspace metadata drift was refused": "workspace_metadata_drift",
        "conversation source changed before read": "source_snapshot_drift",
        "conversation source or workspace metadata changed during read": (
            "source_snapshot_drift"
        ),
        "conversation catalogue drift was refused": "catalogue_drift",
        "conversation catalogue ownership changed during read": "catalogue_drift",
        "unowned conversation catalogue collision was refused": "catalogue_collision",
        "conversation discovery index drift was refused": "catalogue_drift",
        "conversation discovery index ownership changed during read": (
            "catalogue_drift"
        ),
        "unowned conversation discovery index collision was refused": (
            "catalogue_collision"
        ),
        "conversation discovery index byte limit exceeded": (
            "catalogue_limit_exceeded"
        ),
        "conversation discovery index must be a regular file": ("catalogue_collision"),
        "conversation source became unavailable during catalogue read": (
            "source_unavailable"
        ),
        "conversation catalogue byte limit exceeded": "catalogue_limit_exceeded",
        "conversation catalogue record limit exceeded": "catalogue_limit_exceeded",
        "archive passage priming requires writable ordinary sampling": (
            "archive_passage_priming_unavailable"
        ),
        "conversation packet metadata exceeds its limit": (
            "conversation_packet_budget_insufficient"
        ),
        "conversation packet allowance is insufficient for useful continuity": (
            "conversation_packet_budget_insufficient"
        ),
    }.get(str(error), "conversation_sampler_failed")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Preview and apply reviewed conversation insight candidates."
    )
    parser.add_argument("--contract", type=Path, default=None)
    subparsers = parser.add_subparsers(dest="command", required=True)

    inspect_parser = subparsers.add_parser("inspect")
    inspect_parser.add_argument("--repo-scope", required=True)

    discover_parser = subparsers.add_parser("discover")
    discover_parser.add_argument("--repo-scope", required=True)
    discover_parser.add_argument("--codex-sessions-root")
    discover_parser.add_argument("--antigravity-root")

    sample_parser = subparsers.add_parser("sample")
    sample_parser.add_argument("--repo-scope")
    sample_parser.add_argument("--repo-scope-hex")
    sample_parser.add_argument("--query")
    sample_parser.add_argument("--query-hex")
    sample_parser.add_argument("--caller-identity-hex")
    sample_parser.add_argument("--current-conversation-id")
    sample_parser.add_argument("--current-turn-id")
    sample_parser.add_argument("--parent-conversation-id")
    sample_parser.add_argument(
        "--ancestor-conversation-id", action="append", default=[]
    )
    sample_parser.add_argument("--history-review", action="store_true")
    sample_parser.add_argument("--archive-only", action="store_true")
    sample_parser.add_argument("--archive-cutoff")
    sample_parser.add_argument(
        "--prime-archive-passages",
        action="store_true",
        help="Build private redacted replay data for the selected settled archives.",
    )
    sample_parser.add_argument("--maximum-packet-bytes", type=int)
    sample_parser.add_argument("--exclude-unanswered-query-echo", action="store_true")
    sample_parser.add_argument("--compact", action="store_true")
    sample_parser.add_argument("--codex-sessions-root")
    sample_parser.add_argument("--antigravity-root")

    preview_parser = subparsers.add_parser("preview")
    preview_parser.add_argument("--repo-scope", required=True)
    preview_parser.add_argument("--request", required=True)

    apply_parser = subparsers.add_parser("apply")
    apply_parser.add_argument("--repo-scope", required=True)
    apply_parser.add_argument("--preview", required=True)
    apply_parser.add_argument("--ack", required=True)

    reverse_parser = subparsers.add_parser("reverse")
    reverse_parser.add_argument("--repo-scope", required=True)
    reverse_parser.add_argument("--receipt-id", required=True)

    promote_parser = subparsers.add_parser("promote")
    promote_parser.add_argument("--repo-scope", required=True)
    promote_parser.add_argument("--candidate-id", required=True)
    promote_parser.add_argument("--reviewer", default="owner")
    promote_parser.add_argument("--binary-path", default=None)

    args = parser.parse_args(argv)
    repo_scope = None
    try:
        if args.command == "inspect":
            result = inspect_candidates(args.repo_scope, contract_path=args.contract)
        elif args.command == "discover":
            result = discover_conversations(
                args.repo_scope,
                contract_path=args.contract,
                codex_sessions_root=args.codex_sessions_root,
                antigravity_root=args.antigravity_root,
            )
        elif args.command == "sample":
            repo_scope = _one_cli_value(
                args.repo_scope, args.repo_scope_hex, "repo-scope"
            )
            query = _one_cli_value(args.query, args.query_hex, "query")
            identity = _cli_sampler_identity(args)
            result = sample_conversation_context(
                repo_scope,
                query,
                contract_path=args.contract,
                codex_sessions_root=args.codex_sessions_root,
                antigravity_root=args.antigravity_root,
                maximum_packet_bytes=args.maximum_packet_bytes,
                exclude_unanswered_query_echo=args.exclude_unanswered_query_echo,
                compact=args.compact,
                archive_only=args.archive_only,
                archive_cutoff=args.archive_cutoff,
                prime_archive_passages=args.prime_archive_passages,
                **identity,
            )
        elif args.command == "preview":
            result = preview_import(
                args.repo_scope,
                _load_json_file(args.request),
                contract_path=args.contract,
            )
        elif args.command == "apply":
            result = apply_import(
                args.repo_scope,
                _load_json_file(args.preview),
                args.ack,
                contract_path=args.contract,
            )
        elif args.command == "promote":
            result = promote_candidate(
                args.repo_scope,
                args.candidate_id,
                reviewer=args.reviewer,
                contract_path=args.contract,
                native_binary=args.binary_path,
            )
        else:
            result = reverse_import(
                args.repo_scope,
                args.receipt_id,
                contract_path=args.contract,
            )
    except ConversationInsightError as exc:
        if args.command == "sample" and args.compact:
            try:
                canonical_scope = str(_canonical_repository(repo_scope))
            except ConversationInsightError:
                canonical_scope = None
            err_packet = {
                "packet_kind": "bounded_workspace_conversation_error",
                "repo_scope": canonical_scope,
                "error_code": _public_sampler_error_code(exc),
            }
            sys.stdout.buffer.write(_serialize_packet(err_packet, compact=True))
            return 2
        parser.error(str(exc))
    compact = bool(getattr(args, "compact", False))
    output_bytes = _serialize_packet(result, compact=compact)
    sys.stdout.buffer.write(output_bytes)
    return 0


def _cli_sampler_identity(args):
    identity = {
        "current_conversation_id": args.current_conversation_id,
        "current_turn_id": args.current_turn_id,
        "parent_conversation_id": args.parent_conversation_id,
        "ancestor_conversation_ids": args.ancestor_conversation_id,
        "history_review": args.history_review,
    }
    if args.caller_identity_hex is not None:
        if any(value for value in identity.values()):
            raise ConversationInsightError("caller identity supplied twice")
        try:
            identity = json.loads(
                _decode_hex_cli_value(args.caller_identity_hex, "caller-identity")
            )
        except json.JSONDecodeError as exc:
            raise ConversationInsightError(
                "caller identity must be a JSON object"
            ) from exc
        if not isinstance(identity, dict) or set(identity) - {
            "current_conversation_id",
            "current_turn_id",
            "parent_conversation_id",
            "ancestor_conversation_ids",
            "history_review",
        }:
            raise ConversationInsightError(
                "caller identity contains unsupported fields"
            )
    return identity


if __name__ == "__main__":
    raise SystemExit(main())
