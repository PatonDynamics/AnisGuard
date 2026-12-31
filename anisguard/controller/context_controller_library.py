"""Mode-gated bridge from an ordinary controller request to source-library scope.

This returns source identities only. Repository source remains separate from
AnisGuard's repository and shared memory tiers.
"""

from __future__ import annotations

import os
import re
from pathlib import Path
from typing import Any

from anisguard.core import repository_library_controls as controls

MAX_SCOPE_PATHS = 100
MAX_REASON_CHARS = 240
MAX_HOST_REQUEST_CHARS = 12000


def _reason(value: Any) -> str:
    text = " ".join(str(value or "").split())
    return (text or "Repository source scope is unavailable.")[:MAX_REASON_CHARS]


def _base_result(
    repo_scope: str,
    mode: str | None,
    active_path: str | None,
    limit: int | None,
) -> dict[str, Any]:
    return {
        "schema_version": 1,
        "repo_scope": repo_scope,
        "status": "unavailable",
        "mode": mode or "unknown",
        "active_path": active_path,
        "allowed_paths": {},
        "packet_id": None,
        "normal_limit": limit,
        "effective_limit": None,
        "total_eligible": None,
        "omitted_count": None,
        "next_offset": None,
        "dependency_manifest": None,
        "reason": None,
        "fallback_reason": None,
        "retrieval_basis": None,
        "freshness": None,
        "query_truncated": None,
        "query_chars_used": None,
        "request_chars": None,
    }


def _put_packet_metadata(result: dict[str, Any], packet: dict[str, Any]) -> None:
    result["packet_id"] = packet.get("packet_id")
    for key in ("normal_limit", "effective_limit", "total_eligible", "omitted_count"):
        value = packet.get(key)
        if type(value) is int and value >= 0:
            result[key] = value
    next_offset = packet.get("next_offset")
    if next_offset is None or (type(next_offset) is int and next_offset >= 0):
        result["next_offset"] = next_offset
    manifest = packet.get("dependency_manifest")
    if isinstance(manifest, dict):
        result["dependency_manifest"] = manifest
    freshness = packet.get("freshness")
    if isinstance(freshness, str):
        result["freshness"] = freshness


def _unavailable(
    result: dict[str, Any], reason: Any, packet: dict[str, Any] | None = None
) -> dict[str, Any]:
    if packet is not None:
        _put_packet_metadata(result, packet)
    result["status"] = "unavailable"
    result["allowed_paths"] = {}
    result["reason"] = _reason(reason)
    return result


def _lexical_fallback(result: dict[str, Any], reason: str) -> dict[str, Any]:
    """Request bounded native source retrieval, independently of graph scope."""
    result["status"] = "lexical_fallback"
    result["allowed_paths"] = None
    result["fallback_reason"] = reason
    result["retrieval_basis"] = "native_exact_repo_lexical"
    result["reason"] = (
        "No active source path was supplied; use bounded native source retrieval "
        "within this exact repository."
        if reason == "active_path_absent"
        else "No source graph has been built; use bounded native source retrieval "
        "within this exact repository."
    )
    return result


def _known_absent_graph(library: Any, root: Path) -> bool:
    """Prove absence rather than treating a failed graph parse as no graph.

    Source Graph's public inspection intentionally folds invalid/unreadable caches
    into not_analyzed. An existing cache must therefore take the strict scope
    path, even when that inspection cannot recognize its contents.
    """
    graph = library.source_graph
    with graph._lock(root):
        try:
            with graph._cache_directory() as directory:
                os.stat(
                    graph._cache_name(root, "."),
                    dir_fd=directory,
                    follow_symlinks=False,
                )
        except FileNotFoundError:
            pass
        else:
            return False

        identity = graph.inspect_identity(str(root), ".")
        if (
            not isinstance(identity, dict)
            or identity.get("repo_scope") != str(root)
            or identity.get("selection") != "."
            or identity.get("status") != "not_analyzed"
            or identity.get("freshness") != "not_analyzed"
            or identity.get("graph_id") is not None
        ):
            return False
        report = library.inspect(str(root))
        if not isinstance(report, dict) or report.get("repo_scope") != str(root):
            return False
        graph_state = report.get("graph")
        if not isinstance(graph_state, dict) or graph_state.get("graph_id") is not None:
            return False
        if report.get("database_state") == "absent":
            return (
                report.get("status") == "not_built"
                and report.get("freshness") == "not_built"
                and graph_state.get("state") == "not_checked"
                and graph_state.get("unknown_reason") == "not_built"
            )
        return (
            report.get("database_state") == "recognized"
            and report.get("status") == "partial"
            and report.get("freshness") == "unknown"
            and report.get("source_inventory_changed") is False
            and report.get("graph_changed") is False
            and report.get("graph_capture_missing") is False
            and graph_state.get("state") == "not_analyzed"
            and graph_state.get("freshness") == "not_analyzed"
            and graph_state.get("unknown_reason") == "graph_not_analyzed_not_analyzed"
        )


def _host_context(request: Any) -> dict[str, Any] | None:
    if not isinstance(request, dict):
        return None
    context = request.get("host_context")
    return context if isinstance(context, dict) else None


def _automatic_relation_mode(repo_scope, result):
    try:
        mode_state = controls.source_scope_mode(repo_scope)
    except (controls.LibraryControlsError, OSError, ValueError, TypeError) as exc:
        result["reason"] = _reason(exc)
        return None

    if mode_state.get("repo_scope") != str(repo_scope):
        result["reason"] = "The repository-library controls returned a foreign scope."
        return None
    mode = mode_state.get("effective_mode")
    result["mode"] = mode
    if mode == "off":
        result["status"] = "off"
        result["lexical_fallback_eligible"] = False
        result["reason"] = (
            "Automatic source retrieval is disabled by the effective Off mode."
        )
        return None
    if mode == "manual":
        result["status"] = "manual"
        result["lexical_fallback_eligible"] = False
        result["reason"] = "Automatic source retrieval is disabled in Manual mode."
        return None
    if mode != "auto":
        result["reason"] = "The effective repository-library mode is unknown."
        return None
    return mode_state


def _relation_seed_identities(library, seeds):
    identities: list[dict[str, str]] = []
    for item in seeds:
        if not isinstance(item, dict):
            raise library.LibraryError("Relation seed is malformed.", 400)
        path = library._safe_relative_path(item.get("path"))
        digest = item.get("sha256")
        if (
            path != item.get("path")
            or not isinstance(digest, str)
            or re.fullmatch(r"[0-9a-f]{64}", digest) is None
            or path in {seed["path"] for seed in identities}
        ):
            raise library.LibraryError("Relation seed identity is invalid.", 400)
        identities.append({"path": path, "sha256": digest})
    return identities


def _relation_focus_identity(library, result, focus, identities):
    def reject_focus(message: str) -> None:
        result["focus_status"] = "invalid"
        result["priority_anchors"] = []
        raise library.LibraryError(message, 400)

    allowed_focus_keys = {
        "path",
        "source_sha256",
        "line_start",
        "line_end",
        "name",
        "declaration_line",
    }
    if not isinstance(focus, dict) or set(focus) - allowed_focus_keys:
        reject_focus("Relation focus is malformed.")
    try:
        focus_path = library._safe_relative_path(focus.get("path"))
    except library.LibraryError:
        reject_focus("Relation focus path is not canonical.")
    focus_sha = focus.get("source_sha256")
    line_start, line_end = focus.get("line_start"), focus.get("line_end")
    declaration_line = focus.get("declaration_line", line_start)
    name = focus.get("name")
    if (
        focus_path != focus.get("path")
        or not isinstance(focus_sha, str)
        or re.fullmatch(r"[0-9a-f]{64}", focus_sha) is None
        or type(line_start) is not int
        or type(line_end) is not int
        or type(declaration_line) is not int
        or line_start < 1
        or line_end < line_start
        or not line_start <= declaration_line <= line_end
        or (
            name is not None
            and (not isinstance(name, str) or not name or len(name) > 256)
        )
        or not any(
            item["path"] == focus_path and item["sha256"] == focus_sha
            for item in identities
        )
    ):
        reject_focus("Relation focus must match a canonical current seed window.")
    return {
        "path": focus_path,
        "source_sha256": focus_sha,
        "line_start": line_start,
        "line_end": line_end,
        "name": name,
        "declaration_line": declaration_line,
    }


def _ready_relation_scope(scope, repo_scope, max_paths, result):
    if (
        not isinstance(scope, dict)
        or scope.get("repo_scope") != repo_scope
        or scope.get("status") != "ready"
        or not isinstance(scope.get("paths"), list)
        or len(scope["paths"]) > max_paths
        or not isinstance(scope.get("relations"), list)
        or len(scope["relations"]) > 64
        or not isinstance(scope.get("coverage"), dict)
    ):
        result["relation_scope"] = (
            scope if isinstance(scope, dict) else result["relation_scope"]
        )
        result["reason"] = (
            scope.get("reason")
            if isinstance(scope, dict)
            else "The library returned an invalid relation scope."
        )
        return None

    scope = dict(scope)
    result["relation_scope"] = scope
    return scope


def _relation_path_records(library, paths, identities, result):
    path_records: dict[str, str] = {}
    for item in paths:
        if not isinstance(item, dict):
            result["reason"] = "The library returned a malformed relation path."
            return None
        try:
            path = library._safe_relative_path(item.get("path"))
        except library.LibraryError:
            result["reason"] = "The library returned a non-canonical relation path."
            return None
        digest = item.get("sha256")
        if (
            path != item.get("path")
            or not isinstance(digest, str)
            or re.fullmatch(r"[0-9a-f]{64}", digest) is None
            or path in path_records
            or item.get("locator_status") not in {"available", "missing"}
            or not isinstance(item.get("locators"), list)
        ):
            result["reason"] = "The library returned an invalid relation path identity."
            return None
        path_records[path] = digest

    for seed in identities:
        if path_records.get(seed["path"]) != seed["sha256"]:
            result["reason"] = "The library omitted or changed a lexical seed."
            return None

    return path_records


def _matches_focus_declaration(
    relation: dict[str, Any],
    evidence: dict[str, Any],
    locator_type: str,
    focus_identity: dict[str, Any],
) -> bool:
    endpoint = "target" if locator_type == "target_declaration" else "source"
    path_key = f"{endpoint}_path"
    digest_key = f"{endpoint}_sha256"
    if (
        evidence.get("locator_type") != locator_type
        or evidence.get("path") != focus_identity["path"]
        or relation.get(path_key) != focus_identity["path"]
        or evidence.get("sha256") != focus_identity["source_sha256"]
        or relation.get(digest_key) != focus_identity["source_sha256"]
        or evidence.get("line") != focus_identity["declaration_line"]
        or evidence.get("end_line") != focus_identity["line_end"]
    ):
        return False
    expected_name = focus_identity["name"]
    return expected_name is None or evidence.get("name") == expected_name


def _focus_relation_indices(relations, focus_identity):
    incoming_focus_relations = []
    outgoing_focus_relations = []
    if focus_identity is None:
        return incoming_focus_relations, outgoing_focus_relations
    for relation_index, relation in enumerate(relations):
        if not isinstance(relation, dict) or relation.get("kind") != "calls":
            continue
        evidence_rows = relation.get("evidence", [])
        if not isinstance(evidence_rows, list):
            continue
        if any(
            isinstance(evidence, dict)
            and _matches_focus_declaration(
                relation, evidence, "target_declaration", focus_identity
            )
            for evidence in evidence_rows
        ):
            incoming_focus_relations.append(relation_index)
        elif any(
            isinstance(evidence, dict)
            and _matches_focus_declaration(
                relation, evidence, "source_declaration", focus_identity
            )
            for evidence in evidence_rows
        ):
            outgoing_focus_relations.append(relation_index)
    return incoming_focus_relations, outgoing_focus_relations


def _relation_endpoints(relation, path_records, result):
    if not isinstance(relation, dict):
        result["reason"] = "The library returned malformed relation evidence."
        return None
    left, right = relation.get("source_path"), relation.get("target_path")
    left_digest, right_digest = path_records.get(left), path_records.get(right)
    if (
        left_digest is None
        or right_digest is None
        or left_digest != relation.get("source_sha256")
        or right_digest != relation.get("target_sha256")
        or relation.get("confidence") != "static"
        or relation.get("runtime_use") is not False
        or not isinstance(relation.get("kind"), str)
        or not relation["kind"]
        or len(relation["kind"]) > 64
    ):
        result["reason"] = (
            "The library returned stale or unsupported relation evidence."
        )
        return None
    return left, right


def _relation_anchor(evidence, relation, path_records, left, right):
    if not isinstance(evidence, dict):
        return None
    path, digest = evidence.get("path"), evidence.get("sha256")
    line, end = evidence.get("line"), evidence.get("end_line")
    current_digest = path_records.get(path)
    if (
        current_digest is None
        or current_digest != digest
        or type(line) is not int
        or line < 1
        or type(end) is not int
        or end < line
    ):
        return None
    locator_type = evidence.get("locator_type")
    if locator_type == "target_declaration":
        if relation["kind"] != "calls" or path != right:
            return None
        role = "callee"
    elif locator_type == "source_declaration":
        if relation["kind"] != "calls" or path != left:
            return None
        role = "caller"
    elif relation["kind"] == "calls" and path == left:
        # A callsite is caller context. It never proves the target
        # declaration, even in a reciprocal A->B/B->A relation pair.
        role = "caller"
    else:
        # Imports and other static links provide useful file context,
        # but do not define a caller/callee symbol contract. The native
        # plan's consumer role is its supported non-caller context label.
        role = "consumer"
    return {
        "path": path,
        "source_sha256": digest,
        "line_start": line,
        "line_end": end,
        "role": role,
        "required": True,
    }


def _anchor_key(anchor):
    return (
        anchor["path"],
        anchor["source_sha256"],
        anchor["line_start"],
        anchor["line_end"],
        anchor["role"],
    )


class _RelationPlan:
    """Collect valid native-plan anchors and account for omitted windows."""

    def __init__(self, path_records, relations, focus_identity):
        self.path_records = path_records
        incoming, outgoing = _focus_relation_indices(relations, focus_identity)
        self.incoming = set(incoming)
        self.outgoing = set(outgoing)
        self.ordered_indices = (
            incoming
            + outgoing
            + [
                index
                for index in range(len(relations))
                if index not in self.incoming and index not in self.outgoing
            ]
        )
        self.linked_paths = set()
        self.wire_relations = []
        self.wire_relation_keys = set()
        self.anchors_by_path = {}
        self.omitted_anchors = {}
        self.incoming_priority_candidates = []
        self.outgoing_priority_candidates = []
        self.target_declaration_coverage = []
        self.missing = []

    def collect(self, relations, result):
        for index in self.ordered_indices:
            relation = relations[index]
            endpoints = _relation_endpoints(relation, self.path_records, result)
            if endpoints is None:
                return False
            left, right = endpoints
            self._add_wire_relation(relation, left, right)
            self.linked_paths.update(endpoints)
            declaration_found = self._add_relation_anchors(relation, index, left, right)
            if relation["kind"] == "calls":
                self._record_target_declaration(
                    relation, index, left, right, declaration_found
                )
        return True

    def _add_wire_relation(self, relation, left, right):
        wire_key = (
            left,
            relation["source_sha256"],
            right,
            relation["target_sha256"],
            relation["kind"],
        )
        if wire_key not in self.wire_relation_keys:
            self.wire_relation_keys.add(wire_key)
            self.wire_relations.append(
                {
                    "source_path": left,
                    "source_sha256": relation["source_sha256"],
                    "target_path": right,
                    "target_sha256": relation["target_sha256"],
                    "kind": relation["kind"],
                }
            )

    def _add_relation_anchors(self, relation, relation_index, left, right):
        target_declaration_found = False
        evidence_rows = relation.get("evidence", [])
        if not isinstance(evidence_rows, list):
            return False
        for evidence in evidence_rows:
            candidate = _relation_anchor(
                evidence, relation, self.path_records, left, right
            )
            if candidate is None:
                continue
            self._admit_anchor(candidate)
            path = candidate["path"]
            locator_type = evidence.get("locator_type")
            if (
                relation_index in self.incoming
                and relation["kind"] == "calls"
                and path == left
                and "locator_type" not in evidence
            ):
                self.incoming_priority_candidates.append(candidate)
            if (
                relation_index in self.outgoing
                and relation["kind"] == "calls"
                and path == right
                and locator_type == "target_declaration"
            ):
                self.outgoing_priority_candidates.append(candidate)
            if candidate["role"] == "callee":
                target_declaration_found = True
        return target_declaration_found

    def _admit_anchor(self, candidate):
        candidates_for_path = self.anchors_by_path.setdefault(candidate["path"], [])
        if candidate in candidates_for_path:
            return
        if len(candidates_for_path) < 8:
            candidates_for_path.append(candidate)
        else:
            key = _anchor_key(candidate)
            self.omitted_anchors[key] = {
                **candidate,
                "reason": "per_path_anchor_limit",
            }

    def _record_target_declaration(
        self, relation, relation_index, left, right, target_declaration_found
    ):
        status = "available" if target_declaration_found else "missing"
        self.target_declaration_coverage.append(
            {
                "edge_id": relation.get("edge_id"),
                "relation_index": relation_index,
                "source_path": left,
                "target_path": right,
                "status": status,
            }
        )
        if not target_declaration_found:
            self.missing.append(
                {
                    "path": right,
                    "role": "callee",
                    "edge_id": relation.get("edge_id"),
                    "relation_index": relation_index,
                    "reason": "missing_current_target_declaration",
                }
            )

    def publish(self, scope, result, focus_identity):
        self._publish_locator_coverage(scope)
        self._publish_source_plan(scope, result)
        if focus_identity is not None:
            _publish_focus_anchors(
                result,
                result["source_plan"]["anchors"],
                self.incoming_priority_candidates + self.outgoing_priority_candidates,
                bool(self.incoming or self.outgoing),
            )
        result["missing_locators"] = self.missing
        result["status"] = "ready"
        result["reason"] = None

    def _publish_locator_coverage(self, scope):
        for path in sorted(self.linked_paths):
            if not self.anchors_by_path.get(path):
                self.missing.append(
                    {
                        "path": path,
                        "role": "path",
                        "reason": "no_current_declaration_or_relation_callsite_locator",
                    }
                )
        scope["locator_coverage"] = [
            {
                "path": path,
                "status": "available" if self.anchors_by_path.get(path) else "missing",
            }
            for path in sorted(self.linked_paths)
        ]
        scope["target_declaration_coverage"] = self.target_declaration_coverage
        if self.missing:
            coverage = dict(scope["coverage"])
            coverage["state"] = "partial"
            coverage["completeness"] = "partial"
            coverage["missing_locator_paths"] = sum(
                item.get("role") == "path" for item in self.missing
            )
            coverage["missing_target_declarations"] = sum(
                item.get("role") == "callee" for item in self.missing
            )
            scope["coverage"] = coverage

    def _publish_source_plan(self, scope, result):
        # Retain one exact required window for every linked path before adding
        # additional call sites or declarations; max_paths is at most twelve.
        primary = [
            self.anchors_by_path[path][0]
            for path in sorted(self.linked_paths)
            if self.anchors_by_path.get(path)
        ]
        extras = [
            anchor
            for path in sorted(self.linked_paths)
            for anchor in self.anchors_by_path.get(path, [])[1:]
        ]
        all_admitted = primary + extras
        for anchor in all_admitted[24:]:
            key = _anchor_key(anchor)
            self.omitted_anchors[key] = {**anchor, "reason": "plan_anchor_limit"}
        result["source_plan_coverage"] = {
            "state": "partial" if self.omitted_anchors else "complete",
            "admitted_window_count": min(24, len(all_admitted)),
            "omitted_window_count": len(self.omitted_anchors),
            "omitted_windows": list(self.omitted_anchors.values())[:24],
            "omitted_window_details_omitted": max(0, len(self.omitted_anchors) - 24),
        }
        if self.omitted_anchors:
            scope["coverage"] = {
                **scope["coverage"],
                "state": "partial",
                "completeness": "partial",
                "omitted_required_windows": len(self.omitted_anchors),
            }
        result["source_plan"] = {
            "schema_version": 1,
            "strategy": "bm25",
            "max_pool": 100,
            "anchors": all_admitted[:24],
            "relations": self.wire_relations[:64],
        }


def _publish_focus_anchors(
    result, admitted_anchors, priority_candidates, focus_matched
):
    admitted_keys = {_anchor_key(anchor) for anchor in admitted_anchors}
    priority_anchors = []
    priority_seen = set()
    for anchor in priority_candidates:
        key = _anchor_key(anchor)
        if key in admitted_keys and key not in priority_seen:
            priority_seen.add(key)
            priority_anchors.append(anchor)
    result["priority_anchors"] = priority_anchors[:24]
    result["focus_status"] = "matched" if focus_matched else "no_matching_relation"


def prepare_relation_scope(
    repo_scope: str,
    seeds: list[dict[str, str]],
    *,
    max_paths: int = 12,
    focus: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Prepare bounded current graph evidence for lexical source seeds.

    This augments native lexical retrieval; it does not narrow its eligibility.
    Only current hash-bound graph facts and precise call/declaration locators
    enter the native plan. Optional focus priority stays outside the native
    source-plan schema. Off and Manual do not inspect the library.
    """
    result: dict[str, Any] = {
        "schema_version": 1,
        "repo_scope": str(repo_scope),
        "status": "unavailable",
        "lexical_fallback_eligible": True,
        "relation_scope": {
            "status": "unavailable",
            "reason": None,
            "paths": [],
            "relations": [],
            "coverage": {
                "state": "unknown",
                "examined_edges": 0,
                "omitted_paths": 0,
                "omitted_relations": 0,
            },
            "locator_coverage": [],
        },
        "source_plan": None,
        "reason": None,
    }
    mode_state = _automatic_relation_mode(repo_scope, result)
    if mode_state is None:
        return result
    if type(max_paths) is not int or not 1 <= max_paths <= 12:
        result["reason"] = "The relation-scope path limit must be between 1 and 12."
        return result
    if not isinstance(seeds, list) or not 1 <= len(seeds) <= 2:
        result["reason"] = "Relation scope requires one or two lexical seed identities."
        return result
    if len(seeds) > max_paths:
        result["reason"] = (
            "The relation-scope path limit cannot be smaller than its seeds."
        )
        return result

    try:
        from anisguard.core import repository_library as library
    except (ImportError, OSError, RuntimeError) as exc:
        result["reason"] = _reason(exc)
        return result

    try:
        identities = _relation_seed_identities(library, seeds)
        focus_identity = (
            _relation_focus_identity(library, result, focus, identities)
            if focus is not None
            else None
        )
        scope = library.relation_scope(
            mode_state["repo_scope"], identities, max_paths=max_paths
        )
    except (
        OSError,
        RuntimeError,
        controls.LibraryControlsError,
        library.LibraryError,
        ValueError,
        TypeError,
    ) as exc:
        result["reason"] = _reason(exc)
        return result

    scope = _ready_relation_scope(scope, mode_state["repo_scope"], max_paths, result)
    if scope is None:
        return result
    path_records = _relation_path_records(library, scope["paths"], identities, result)
    if path_records is None:
        return result
    plan = _RelationPlan(path_records, scope["relations"], focus_identity)
    if plan.collect(scope["relations"], result):
        plan.publish(scope, result, focus_identity)
    return result


def prepare_source_scope(
    repo_scope: str,
    request: dict[str, Any],
    *,
    max_bytes: int = 8192,
    limit: int = 10,
) -> dict[str, Any]:
    """Prepare the automatic source policy for the current controller turn.

    Off and Manual return before importing or inspecting the source library.
    Auto uses native exact-repository lexical retrieval when no active anchor
    or graph exists. Otherwise one receipted controls query returns only current,
    hash-bound relative paths; invalid or stale explicit scopes remain closed.
    """
    context = _host_context(request)
    active_path = context.get("active_path") if context else None
    active_for_result = active_path if isinstance(active_path, str) else None
    safe_limit = limit if type(limit) is int and 1 <= limit <= MAX_SCOPE_PATHS else None

    try:
        mode_state = controls.source_scope_mode(repo_scope)
    except (controls.LibraryControlsError, OSError, ValueError, TypeError) as exc:
        result = _base_result(str(repo_scope), None, active_for_result, safe_limit)
        return _unavailable(result, exc)

    effective_mode = mode_state["effective_mode"]
    result = _base_result(
        mode_state["repo_scope"], effective_mode, active_for_result, safe_limit
    )

    if effective_mode != "auto":
        return _inactive_source_scope(result, effective_mode)

    bound_error = _source_scope_bounds_error(safe_limit, max_bytes)
    if bound_error is not None:
        return _unavailable(result, bound_error)
    if not isinstance(request, dict) or (
        request.get("host_context") is not None and context is None
    ):
        return _unavailable(result, "The host context is malformed.")
    raw_request = (
        context.get("current_request") if context is not None else request.get("text")
    )
    if not isinstance(raw_request, str) or not raw_request.strip():
        return _unavailable(result, "The host did not provide the raw current request.")
    request_chars = len(raw_request)
    result["request_chars"] = request_chars
    if request_chars > MAX_HOST_REQUEST_CHARS:
        return _unavailable(
            result, "The raw current request exceeds the host request limit."
        )

    if active_path is None:
        return _lexical_fallback(result, "active_path_absent")
    if not isinstance(active_path, str) or not active_path:
        return _unavailable(result, "The host did not provide an exact active path.")

    try:
        from anisguard.core import repository_library as library
    except (ImportError, OSError, RuntimeError) as exc:
        return _unavailable(result, exc)

    return _request_source_scope(
        library,
        mode_state["repo_scope"],
        active_path,
        safe_limit,
        raw_request,
        max_bytes,
        result,
    )


def _source_scope_bounds_error(safe_limit, max_bytes):
    if safe_limit is None:
        return "The source-scope limit must be between 1 and 100."
    if type(max_bytes) is not int or not 1024 <= max_bytes <= 131072:
        return "The source-scope byte limit is outside the supported range."
    return None


def _inactive_source_scope(result, effective_mode):
    if effective_mode == "off":
        result["status"] = "off"
        result["allowed_paths"] = None
        result["reason"] = (
            "Automatic source retrieval is disabled by the effective Off mode."
        )
        return result

    if effective_mode == "manual":
        result["status"] = "manual"
        result["reason"] = (
            "Automatic source retrieval is disabled in Manual mode; "
            "use an explicit repository-library query."
        )
        return result

    return _unavailable(result, "The effective repository-library mode is unknown.")


def _request_source_scope(
    library, repo_scope, active_path, safe_limit, raw_request, max_bytes, result
):
    try:
        controls._require_supported_platform()
        relative = library._safe_relative_path(active_path)
        if relative != active_path:
            return _unavailable(
                result, "The active path is not canonical and repository-relative."
            )
        root = Path(repo_scope)
        library._safe_stat(root, relative)
        if _known_absent_graph(library, root):
            return _lexical_fallback(result, "source_graph_absent")
        query_text = raw_request[: library.MAX_QUERY_CHARS]
        result["query_truncated"] = len(raw_request) > library.MAX_QUERY_CHARS
        result["query_chars_used"] = len(query_text)
        if not query_text.strip():
            return _unavailable(
                result, "The bounded current request contains no searchable text."
            )
        packet = controls.dispatch(
            repo_scope,
            "query",
            {
                "query": query_text,
                "active_path": relative,
                "limit": safe_limit,
                "max_bytes": max_bytes,
                "offset": 0,
                "packet_format": "scope",
            },
        )
    except (
        controls.LibraryControlsError,
        library.LibraryError,
        library.source_graph.SourceGraphError,
        OSError,
        ValueError,
        TypeError,
    ) as exc:
        return _unavailable(result, exc)

    return _apply_source_scope_packet(
        library, packet, repo_scope, relative, safe_limit, result
    )


def _apply_source_scope_packet(
    library, packet, repo_scope, relative, safe_limit, result
):
    _put_packet_metadata(result, packet if isinstance(packet, dict) else {})
    if not isinstance(packet, dict):
        return _unavailable(result, "The library returned an invalid scope packet.")

    manifest = packet.get("dependency_manifest")
    items = packet.get("items")
    page_paths = manifest.get("page_paths") if isinstance(manifest, dict) else None
    expansion_basis = (
        manifest.get("expansion_basis") if isinstance(manifest, dict) else None
    )

    if (
        packet.get("repo_scope") != repo_scope
        or packet.get("packet_format") != "scope"
        or packet.get("active_path") != relative
        or packet.get("status") != "ready"
        or packet.get("freshness") != "current"
        or packet.get("stale_candidate_count", 0) != 0
        or expansion_basis
        != "current_hash_bound_static_edges_and_matching_user_reported_history"
        or not isinstance(items, list)
        or not isinstance(page_paths, list)
        or len(items) > MAX_SCOPE_PATHS
    ):
        return _unavailable(
            result,
            "The source library returned a stale, partial, or unsupported scope.",
            packet,
        )

    allowed_paths: dict[str, str] = {}
    for item in items:
        if not isinstance(item, dict):
            return _unavailable(
                result, "The source library returned an invalid path entry.", packet
            )
        path = item.get("path")
        sha256 = item.get("sha256")
        try:
            canonical_path = library._safe_relative_path(path)
        except library.LibraryError:
            return _unavailable(
                result, "The source library returned a non-canonical path.", packet
            )
        if (
            canonical_path != path
            or not isinstance(sha256, str)
            or re.fullmatch(r"[0-9a-f]{64}", sha256) is None
            or path in allowed_paths
        ):
            return _unavailable(
                result, "The source library returned an invalid path identity.", packet
            )
        allowed_paths[path] = sha256

    if (
        not allowed_paths
        or relative not in allowed_paths
        or list(allowed_paths) != page_paths
        or page_paths[0] != relative
        or not isinstance(packet.get("packet_id"), str)
        or not 1 <= len(packet["packet_id"]) <= 128
        or packet.get("normal_limit") != safe_limit
        or type(packet.get("effective_limit")) is not int
        or type(packet.get("total_eligible")) is not int
        or type(packet.get("omitted_count")) is not int
        or packet["total_eligible"] < len(allowed_paths)
        or packet["omitted_count"] != packet["total_eligible"] - len(allowed_paths)
        or (manifest.get("eligible_path_count") != packet["total_eligible"])
        or (
            packet["omitted_count"] > 0
            and packet.get("next_offset") != len(allowed_paths)
        )
        or (packet["omitted_count"] == 0 and packet.get("next_offset") is not None)
        or (
            packet.get("next_offset") is not None
            and (
                type(packet.get("next_offset")) is not int
                or not 0 < packet["next_offset"] <= packet["total_eligible"]
            )
        )
    ):
        return _unavailable(
            result,
            "The source library returned an inconsistent scope manifest.",
            packet,
        )

    result["status"] = "ready"
    result["allowed_paths"] = allowed_paths
    result["retrieval_basis"] = "hash_bound_repository_library"
    result["reason"] = None
    return result
