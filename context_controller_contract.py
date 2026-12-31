"""Versioned ports for the opt-in context experiment, never production settings.

Observations are supplied evidence with provenance, not instructions. Evaluation
labels are deliberately rejected at the request boundary. Derived state belongs
to one invocation; policies are immutable versions selected by the caller.
"""

from __future__ import annotations

import copy
import hashlib
import json
import math
from contextlib import contextmanager
from contextvars import ContextVar
from pathlib import Path, PurePosixPath, PureWindowsPath
from typing import Any, Literal, TypedDict, cast

from anisguard.core.storage_layout import (
    StorageLayout,
    StorageLayoutError,
    storage_layout,
)

_EVIDENCE_LAYOUT: ContextVar[StorageLayout | None] = ContextVar(
    "controller_evidence_layout", default=None
)

SCHEMA_VERSION = 1
REQUIREMENTS = (
    "prior_intent",
    "current_source",
    "saved_settings",
    "runtime_adoption",
    "task_state",
    "tests",
)


class ControllerError(ValueError):
    """A request, configuration or evidence boundary could not be satisfied."""


class Observation(TypedDict, total=False):
    id: str
    kind: str
    text: str
    repo_scope: str
    reviewed: bool
    revision: int
    conditions: dict[str, Any]
    supersedes: list[str]
    evidence_refs: list[Any]
    status: str


class ContextRequestOptions(TypedDict, total=False):
    meaning: dict[str, str]
    task_id: str
    host_context: "HostRequestContext"


class HostRequestContext(TypedDict, total=False):
    """Lossless boundaries between foreground wording and supplied context."""

    current_request: str
    active_path: str
    conversation_context: str
    active_task: str
    frontier_context: str


class ContextRequest(ContextRequestOptions):
    schema_version: int
    request_id: str
    repo_scope: str
    text: str
    project_purpose: str
    observations: list[Observation]
    constraints: list[str]


class ConfigurationOptions(TypedDict, total=False):
    packet_profile: Literal["standard", "token_saver"]


class Configuration(ConfigurationOptions):
    schema_version: int
    mode: Literal["isolated", "shadow"]
    policy: Literal["rules", "learned"]
    order: Literal["interpret_first", "recall_first"]
    contrast: bool
    max_bytes: int
    max_candidates: int
    max_revisions: int
    timeout_s: float
    task_guidance: Literal["off", "context", "linear"]


class Candidate(TypedDict, total=False):
    id: str
    path: str
    line_start: int
    line_end: int
    content: str
    source_sha256: str
    score: float
    record_id: str
    status: str
    supersedes: Any
    requirement_ids: list[str]


class Requirement(TypedDict):
    id: str
    query: str
    tier: str
    mandatory: bool
    dependencies: list[str]
    origin_ids: list[str]


DEFAULT_CONFIG: Configuration = {
    "schema_version": 1,
    "mode": "isolated",
    "policy": "rules",
    "order": "interpret_first",
    "contrast": False,
    "max_bytes": 8192,
    "max_candidates": 12,
    "max_revisions": 2,
    "timeout_s": 10.0,
    "task_guidance": "linear",
}


def digest(value: Any) -> str:
    return hashlib.sha256(
        json.dumps(
            value,
            sort_keys=True,
            ensure_ascii=False,
            separators=(",", ":"),
            allow_nan=False,
        ).encode()
    ).hexdigest()


# Independent rendered allowances. Current source and task evidence keep their
# existing max_bytes setting when conversation history, Genesis (<=8 KiB),
# capability backpack, or compact Session-1 global bootstrap is present.
FOUNDATION_MAX_BYTES = 12288
CONTINUITY_MAX_BYTES = 65536
EVIDENCE_MAX_BYTES = 49152


def delivery_budget(evidence_max_bytes: int, continuity_max_bytes: int = 0) -> dict:
    if (
        type(evidence_max_bytes) is not int
        or not 1024 <= evidence_max_bytes <= EVIDENCE_MAX_BYTES
        or type(continuity_max_bytes) is not int
        or not 0 <= continuity_max_bytes <= CONTINUITY_MAX_BYTES
    ):
        raise ControllerError("Invalid independent delivery allowances")
    return {
        "schema_version": 1,
        "evidence_max_bytes": evidence_max_bytes,
        "continuity_max_bytes": continuity_max_bytes,
        "foundation_max_bytes": FOUNDATION_MAX_BYTES,
        "total_max_bytes": evidence_max_bytes
        + continuity_max_bytes
        + FOUNDATION_MAX_BYTES,
    }


def packet_sections(parts: dict[str, str], budget: dict) -> tuple[str, list[dict]]:
    names = ("evidence", "continuity", "foundation")
    if list(parts) != list(names):
        raise ControllerError("Invalid packet section order")
    sections = []
    for name in names:
        data = parts[name].encode("utf-8")
        if len(data) > budget[name + "_max_bytes"]:
            raise ControllerError(f"{name} exceeded its independent allowance")
        sections.append(
            {
                "name": name,
                "utf8_bytes": len(data),
                "sha256": hashlib.sha256(data).hexdigest(),
            }
        )
    return "".join(parts.values()), sections


def validate_packet_sections(
    packet: str, sections: Any, budget: Any, evidence_max_bytes: int
) -> int:
    if (
        not isinstance(budget, dict)
        or any(type(value) is not int for value in budget.values())
        or budget
        != delivery_budget(evidence_max_bytes, budget.get("continuity_max_bytes"))
    ):
        raise ControllerError("Invalid frozen delivery budget")
    names = ("evidence", "continuity", "foundation")
    if not isinstance(sections, list) or len(sections) != len(names):
        raise ControllerError("Missing bounded packet sections")
    data = packet.encode("utf-8")
    offset = 0
    for name, section in zip(names, sections):
        if (
            not isinstance(section, dict)
            or set(section) != {"name", "utf8_bytes", "sha256"}
            or section.get("name") != name
            or type(section.get("utf8_bytes")) is not int
            or not 0 <= section["utf8_bytes"] <= budget[name + "_max_bytes"]
        ):
            raise ControllerError("Invalid packet section accounting")
        end = offset + section["utf8_bytes"]
        span = data[offset:end]
        try:
            span.decode("utf-8")
        except UnicodeDecodeError as error:
            raise ControllerError("Packet section splits UTF-8 text") from error
        if (
            len(span) != section["utf8_bytes"]
            or hashlib.sha256(span).hexdigest() != section["sha256"]
        ):
            raise ControllerError(
                "Packet section identity differs from delivered bytes"
            )
        offset = end
    if offset != len(data) or len(data) > budget["total_max_bytes"]:
        raise ControllerError("Unaccounted or oversized packet bytes")
    return budget["total_max_bytes"]


def reject_labels(value: Any, depth: int = 0) -> None:
    if depth > 16:
        raise ControllerError("Input nesting exceeds the bounded contract")
    forbidden = {
        "gold",
        "evaluation",
        "evaluation_labels",
        "labels",
        "expected",
        "expected_features",
        "expected_requirements",
        "training_label",
        "feature_labels",
        "requirement_labels",
    }
    if isinstance(value, dict):
        for key, item in value.items():
            if str(key).lower() in forbidden:
                raise ControllerError(
                    f"Evaluation label is not a controller input: {key}"
                )
            reject_labels(item, depth + 1)
    elif isinstance(value, list):
        for item in value:
            reject_labels(item, depth + 1)


def text_field(value: Any, name: str, maximum: int, *, empty: bool = False) -> str:
    if (
        not isinstance(value, str)
        or len(value) > maximum
        or (not empty and not value.strip())
    ):
        raise ControllerError(f"Invalid {name}")
    if "\x00" in value:
        raise ControllerError(f"NUL in {name}")
    return value


def validate_host_context(value: Any) -> HostRequestContext:
    """Validate bounded host context without treating prose as instructions."""
    fields = {
        "current_request": (12000, False),
        "active_path": (512, False),
        "conversation_context": (2500, True),
        "active_task": (2500, True),
        "frontier_context": (2500, True),
    }
    if not isinstance(value, dict) or set(value) - set(fields):
        raise ControllerError("Unknown or invalid host request context fields")
    if "current_request" not in value:
        raise ControllerError("Host request context requires current_request")
    result: dict[str, str] = {}
    for key, item in value.items():
        maximum, empty = fields[key]
        result[key] = text_field(item, f"host context {key}", maximum, empty=empty)
    return cast(HostRequestContext, result)


def validate_active_path(root: Path, value: Any) -> str:
    """Require an explicit canonical relative path to a regular repo file."""
    name = text_field(value, "active path", 512)
    relative = PurePosixPath(name)
    if (
        relative.is_absolute()
        or not relative.parts
        or relative.as_posix() != name
        or "\\" in name
        or PureWindowsPath(name).drive
        or any(part in {"", ".", ".."} for part in relative.parts)
    ):
        raise ControllerError("Active path must be canonical and repository-relative")
    scoped_path(root, name, exists=True)
    return name


def scoped_path(root: Path, name: str, *, exists: bool = False) -> Path:
    """Reject traversal/symlinks rather than silently rebinding a reference."""
    path = Path(name)
    path = path if path.is_absolute() else root / path
    if ".." in path.parts:
        raise ControllerError("Parent traversal in evidence reference")
    try:
        relative = path.relative_to(root)
    except ValueError as error:
        raise ControllerError("Foreign evidence reference") from error
    current = root
    for part in relative.parts:
        current = current / part
        if current.is_symlink():
            raise ControllerError("Symlink evidence reference")
    resolved = path.resolve()
    if not resolved.is_relative_to(root):
        raise ControllerError("Foreign evidence reference")
    if exists and not resolved.is_file():
        raise ControllerError("Missing evidence file")
    return resolved


@contextmanager
def evidence_read_scope(root: Path):
    """Bind one layout per controller turn and recheck it before delivery."""
    layout = storage_layout(root)
    token = _EVIDENCE_LAYOUT.set(layout)
    try:
        yield
        layout.check()
    finally:
        _EVIDENCE_LAYOUT.reset(token)


def _candidate_reference(root: Path, name: str) -> tuple[Path, Path | None]:
    layout = _EVIDENCE_LAYOUT.get()
    if layout is None or layout.repo_scope != root:
        layout = storage_layout(root)
    if layout.explicit:
        try:
            return layout.memory_reference(name), layout.state_root
        except StorageLayoutError:
            pass
        path = Path(name)
        absolute = path if path.is_absolute() else root / path
        if layout.state_root != root / ".agents" and absolute.is_relative_to(
            root / ".agents"
        ):
            raise ControllerError(
                "Developer state is outside the selected state namespace"
            )
    return scoped_path(root, name), None


def candidate_evidence_path(root: Path, name: str) -> Path:
    """Source references stay in-repo; curated memory has one process boundary."""
    return _candidate_reference(root, name)[0]


def relative_evidence_path(root: Path, name: str) -> str:
    path, memory_root = _candidate_reference(root, name)
    if memory_root is not None:
        return str(Path(".agents") / path.relative_to(memory_root))
    return str(path.relative_to(root))


def observation_refs(observation: dict[str, Any], root: Path) -> list[str]:
    refs = observation.get("evidence_refs", [])
    if not isinstance(refs, list) or len(refs) > 8:
        raise ControllerError("Invalid observation evidence references")
    result = []
    for ref in refs:
        name = ref.get("path") if isinstance(ref, dict) else ref
        name = text_field(name, "evidence path", 512)
        if isinstance(ref, dict):
            start = ref.get("line_start", 1)
            end = ref.get("line_end", start)
            if (
                type(start) is not int
                or type(end) is not int
                or not 1 <= start <= end <= 10000000
            ):
                raise ControllerError("Invalid evidence reference line span")
        path = candidate_evidence_path(root, name)
        import os

        result.append(os.path.relpath(path, root))
    return result


def validate_candidate(value: Any, root: Path) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise ControllerError("Candidate must be an object")
    text_field(value.get("id"), "candidate identity", 256)
    name = text_field(value.get("path"), "candidate path", 2048)
    candidate_evidence_path(root, name)
    text_field(value.get("content"), "candidate body", 4 * 1024 * 1024, empty=True)
    sha = value.get("source_sha256")
    if (
        not isinstance(sha, str)
        or len(sha) != 64
        or any(c not in "0123456789abcdef" for c in sha)
    ):
        raise ControllerError("Candidate has no valid source identity")
    start, end = value.get("line_start"), value.get("line_end")
    if type(start) is not int or type(end) is not int or not 1 <= start <= end:
        raise ControllerError("Invalid candidate line span")
    score = value.get("score")
    if (
        isinstance(score, bool)
        or not isinstance(score, (float, int))
        or not math.isfinite(score)
    ):
        raise ControllerError("Invalid candidate score")
    return copy.deepcopy(value)


def _validate_observation_links(observation, root):
    """Check conditions, predecessor IDs and the repository evidence locators."""
    conditions = observation.get("conditions", {})
    if not isinstance(conditions, dict) or len(conditions) > 16:
        raise ControllerError("Invalid conditions")
    supersedes = observation.get("supersedes", [])
    if isinstance(supersedes, str):
        supersedes = [supersedes]
    if not isinstance(supersedes, list) or len(supersedes) > 16:
        raise ControllerError("Invalid supersession links")
    for old in supersedes:
        text_field(old, "superseded observation", 160)
    observation_refs(observation, root)


def _validate_request_observations(observations, root_text, root):
    if not isinstance(observations, list) or len(observations) > 32:
        raise ControllerError("At most 32 bounded observations are accepted")
    seen: set[str] = set()
    for observation in observations:
        if not isinstance(observation, dict):
            raise ControllerError("Invalid observation")
        identifier = text_field(observation.get("id"), "observation id", 160)
        if identifier in seen:
            raise ControllerError("Duplicate observation id")
        seen.add(identifier)
        if observation.get("repo_scope") != root_text:
            raise ControllerError("Foreign observation scope")
        text_field(observation.get("text"), "observation text", 4000)
        text_field(observation.get("kind"), "observation kind", 80)
        if type(observation.get("reviewed")) is not bool:
            raise ControllerError("Observation review must be explicit")
        revision = observation.get("revision")
        if type(revision) is not int or revision < 1:
            raise ControllerError("Observation revision must be a positive integer")
        if observation.get("status", "active") not in {
            "active",
            "superseded",
            "inactive",
            "unresolved",
        }:
            raise ControllerError("Invalid observation temporal status")
        _validate_observation_links(observation, root)


def _validate_request_controls(value, root):
    """Validate bounded foreground controls without changing their values."""
    constraints = value.get("constraints", [])
    if not isinstance(constraints, list) or len(constraints) > 16:
        raise ControllerError("Invalid constraints")
    for constraint in constraints:
        text_field(constraint, "constraint", 1000)
    if "task_id" in value:
        text_field(value["task_id"], "task_id", 160)
    if "host_context" in value:
        host_context = validate_host_context(value["host_context"])
        if "active_path" in host_context:
            validate_active_path(root, host_context["active_path"])
    if "meaning" in value:
        from anisguard.controller.context_controller_meaning import validate_meaning

        validate_meaning(value["meaning"])


def validate_request(value: Any) -> ContextRequest:
    if not isinstance(value, dict):
        raise ControllerError("Request must be an object")
    reject_labels(value)
    allowed = {
        "schema_version",
        "request_id",
        "repo_scope",
        "text",
        "project_purpose",
        "observations",
        "constraints",
        "meaning",
        "task_id",
        "host_context",
    }
    if set(value) - allowed or value.get("schema_version") != SCHEMA_VERSION:
        raise ControllerError("Unknown request fields or schema")
    root_text = text_field(value.get("repo_scope"), "repo_scope", 2048)
    root = Path(root_text)
    if not root.is_absolute() or not root.is_dir() or root.is_symlink():
        raise ControllerError("Repository must be an existing absolute directory")
    if str(root.resolve()) != root_text:
        raise ControllerError("Repository scope must be canonical")
    for key, maximum in (
        ("request_id", 160),
        ("text", 12000),
        ("project_purpose", 4000),
    ):
        text_field(value.get(key), key, maximum)
    _validate_request_observations(value.get("observations", []), root_text, root)
    _validate_request_controls(value, root)
    # Return a private snapshot; no stage can mutate the caller's owner wording.
    result = copy.deepcopy(value)
    result.setdefault("observations", [])
    result.setdefault("constraints", [])
    return cast(ContextRequest, result)


def validate_config(value: Any) -> Configuration:
    if not isinstance(value, dict) or set(value) - {*DEFAULT_CONFIG, "packet_profile"}:
        raise ControllerError("Unknown experimental configuration")
    result = {**DEFAULT_CONFIG, **value}
    if result["schema_version"] != 1:
        raise ControllerError("Unsupported experimental configuration schema")
    for name, allowed in (
        ("mode", {"isolated", "shadow"}),
        ("policy", {"rules", "learned"}),
        ("order", {"interpret_first", "recall_first"}),
    ):
        if result[name] not in allowed:
            raise ControllerError(f"Invalid {name}")
    if not isinstance(result["task_guidance"], str) or result["task_guidance"] not in {
        "off",
        "context",
        "linear",
    }:
        raise ControllerError("Invalid task guidance mode")
    if type(result["contrast"]) is not bool:
        raise ControllerError("contrast must be Boolean")
    validate_packet_profile(result.get("packet_profile", "standard"))
    for name, low, high in (
        ("max_bytes", 1024, 49152),
        ("max_candidates", 1, 24),
        ("max_revisions", 0, 2),
    ):
        if type(result[name]) is not int or not low <= result[name] <= high:
            raise ControllerError(f"Invalid {name}")
    if (
        isinstance(result["timeout_s"], bool)
        or not isinstance(result["timeout_s"], (int, float))
        or not 0.1 <= result["timeout_s"] <= 30
    ):
        raise ControllerError("Invalid timeout_s")
    return cast(Configuration, result)


def validate_packet_profile(value: Any) -> None:
    if value not in ("standard", "token_saver"):
        raise ControllerError("Invalid controller packet profile")
