"""Experimental bounded context policy; no production binding or implicit training.

Extraction is a transparent cue baseline, not a semantic language model. Reviewed
observations are caller attestations, not authenticated human decisions. Policies
are frozen JSON trees; only the explicit reviewed store commands can change one.
"""

from __future__ import annotations

import argparse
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
import tempfile
from contextlib import contextmanager
from functools import wraps
from itertools import islice
from pathlib import Path, PurePosixPath
from typing import Any, Iterable

if __package__ in (None, ""):
    import sys as _sys
    from pathlib import Path as _Path

    _sys.path.insert(0, str(_Path(__file__).resolve().parents[2]))

from anisguard.controller.context_controller_intent import (  # noqa: E402
    cue_polarity,
    extract_clauses,
    foreground_text,
    request_local_corrections,
)

REQUIREMENTS = (
    "prior_intent",
    "current_source",
    "saved_settings",
    "runtime_adoption",
    "task_state",
    "tests",
)
FEATURE_NAMES = (
    "asks_source",
    "asks_tests",
    "asks_prior",
    "asks_live",
    "asks_settings",
    "debugging",
    "planning_only",
    "asks_action",
    "surgical",
    "correction_present",
    "exception_applies",
    "unresolved_reference",
    "phase",
    "scope_matches",
)
SCHEMA_VERSION = 1
STORE_OWNER = "experimental-context-controller-policy-v1"
MAX_EXAMPLES = 2048
MAX_OBSERVATIONS = 128
_FORBIDDEN_INPUT_KEYS = {
    "gold",
    "gold_labels",
    "expected_requirements",
    "expected_features",
    "evaluation",
    "evaluation_brief",
    "labels",
    "target_requirements",
    "requirements",
}


class PolicyError(ValueError):
    """Invalid, unreviewed, drifted or unsafe policy operation."""


def _json_bytes(value: Any) -> bytes:
    return (
        json.dumps(
            value,
            sort_keys=True,
            separators=(",", ":"),
            ensure_ascii=False,
            allow_nan=False,
        )
        + "\n"
    ).encode("utf-8")


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _reject_labels(value: Any, depth: int = 0) -> None:
    if depth > 32:
        raise PolicyError("inference input nesting exceeds bound")
    if isinstance(value, dict):
        if _FORBIDDEN_INPUT_KEYS.intersection(value):
            raise PolicyError("evaluation labels are not inference inputs")
        for nested in value.values():
            _reject_labels(nested, depth + 1)
    elif isinstance(value, list):
        for nested in value:
            _reject_labels(nested, depth + 1)


def _request(request: dict) -> tuple[str, str]:
    if not isinstance(request, dict):
        raise PolicyError("request must be a dict")
    _reject_labels(request)
    text = request.get("text")
    scope = request.get("repo_scope")
    if not isinstance(text, str) or len(text) > 32768:
        raise PolicyError("text must be a bounded string")
    if not isinstance(scope, str) or not Path(scope).is_absolute():
        raise PolicyError("repo_scope must be absolute")
    observations = request.get("observations", [])
    if not isinstance(observations, list) or len(observations) > MAX_OBSERVATIONS:
        raise PolicyError("too many observations or invalid observation list")
    return foreground_text(request), scope


def _cue(text: str, pattern: str) -> bool:
    return re.search(pattern, text, re.IGNORECASE) is not None


def _positive_cue(text: str, pattern: str) -> bool:
    """Use the shared clause reader for action and evidence cue polarity."""
    boundaries = re.compile(r"[.!?;:\n]")
    for match in re.finditer(pattern, text, re.IGNORECASE):
        start = 0
        for boundary in boundaries.finditer(text, 0, match.start()):
            start = boundary.end()
        clause = {"text": text[start:], "span_start": start}
        if cue_polarity(clause, match.start(), match.end()) == "positive":
            return True
    return False


def _word_condition(key: str, expected: Any, request: dict) -> bool | None:
    words = [expected] if isinstance(expected, str) else expected
    if not isinstance(words, list) or not all(isinstance(word, str) for word in words):
        return None
    matches = [
        _cue(foreground_text(request), r"(?<!\w)" + re.escape(word) + r"(?!\w)")
        for word in words
    ]
    if key == "words_all":
        return all(matches)
    return any(matches) if key == "words_any" else not any(matches)


def _condition_value(
    key: str, expected: Any, request: dict, features: dict, depth: int
) -> bool | None:
    if key in {"repo_scope", "scope"}:
        return request["repo_scope"] == expected
    if key in {"words_any", "words_all", "words_none"}:
        return _word_condition(key, expected, request)
    if key == "not":
        value = _condition(expected, request, features, depth)
        return None if value is None else not value
    actual = features.get("phase" if key in {"phase", "task_phase"} else key)
    return None if actual is None else actual == expected


def _condition(
    condition: Any, request: dict, features: dict, depth: int = 0
) -> bool | None:
    """Three-valued conjunction; an unknown condition is never coerced false."""
    if depth > 16:
        return None
    if condition is None or condition == {} or condition == []:
        return True
    if isinstance(condition, bool):
        return condition
    if isinstance(condition, str):
        match = re.fullmatch(r"(phase|repo_scope|scope)\s*[:=]\s*(.+)", condition)
        return (
            _condition({match[1]: match[2]}, request, features, depth + 1)
            if match
            else None
        )
    if isinstance(condition, list):
        values = [_condition(item, request, features, depth + 1) for item in condition]
    elif isinstance(condition, dict):
        values = [
            _condition_value(key, expected, request, features, depth + 1)
            for key, expected in condition.items()
        ]
    else:
        return None
    return False if False in values else None if None in values else True


def _latest_reviewed_observations(request: dict) -> list[dict]:
    latest: dict[str, dict] = {}
    for raw in request.get("observations", []):
        if not isinstance(raw, dict) or raw.get("reviewed") is not True:
            continue
        if raw.get("repo_scope") != request["repo_scope"]:
            continue
        identity, text = raw.get("id"), raw.get("text", "")
        if not isinstance(identity, str) or not identity or not isinstance(text, str):
            continue
        if len(text) > 8192 or raw.get("status") in {"rejected", "inactive", "retired"}:
            continue
        revision = raw.get("revision", 0)
        if not isinstance(revision, int) or isinstance(revision, bool):
            continue
        if identity not in latest or revision > latest[identity].get("revision", 0):
            latest[identity] = copy.deepcopy(raw)
    return list(latest.values())


def _observations(request: dict, features: dict) -> list[dict]:
    """Retain reviewed exact-scope records and explicit correction lineage."""
    records = _latest_reviewed_observations(request)
    superseded = set()
    for record in records:
        record["applicability"] = _condition(
            record.get("conditions"), request, features
        )
        if record["applicability"] is True:
            links = record.get("supersedes", [])
            links = [links] if isinstance(links, str) else links
            if isinstance(links, list):
                superseded.update(x for x in links if isinstance(x, str))
    local_corrections = request_local_corrections(request)
    for record in records:
        local_conflicts = request_correction_conflicts(
            request, {"content": record["text"]}, corrections=local_corrections
        )
        record["request_local_conflicts"] = local_conflicts
        record["effective"] = (
            record["id"] not in superseded
            and record.get("status") != "superseded"
            and not local_conflicts
        )
    return records


_CORE_MEMORY = ".agents/memory/core_memory.md"
_CORE_RECOVERY = ".agents/memory/.hela-consolidation-recovery"
_CORE_READ_LIMIT = 256 * 1024
_CORE_RECEIPT_LIMIT = 256
_HELA_CORE_ID = re.compile(r"hela-consolidation-[0-9]{6}")
_HELA_RECEIPT_ID = re.compile(r"hela-consolidation-receipt-[0-9]{6}")
_CORE_APPROVAL = "ANISGUARD_HELA_CONSOLIDATION_RECEIPT_V1"
_CORE_RECEIPT_FIELDS = {
    "status",
    "receipt_id",
    "candidate_id",
    "decision",
    "promotion_target",
    "candidate_sha256",
    "target_pre_sha256",
    "target_post_sha256",
    "source_receipt",
    "created_at",
}
_CORE_SHA256 = re.compile(r"[0-9a-f]{64}")
_CORE_REVIEW_TIME = re.compile(
    r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z"
)
_NEGATIVE_SUMMARY_PREFIX = "- Summary: [NEGATIVE CONSTRAINT] "


def _core_negative_blocks(text: str) -> dict[str, tuple[str, int]]:
    """Recognize only a typed summary in the native promoted Core block."""
    headings = list(re.finditer(r"^#{1,6} .+$", text, re.MULTILINE))
    blocks = {}
    for index, heading in enumerate(headings):
        candidate = heading[0].removeprefix("### Reviewed HeLa semantic ")
        if not _HELA_CORE_ID.fullmatch(candidate):
            continue
        end = headings[index + 1].start() if index + 1 < len(headings) else len(text)
        block = text[heading.start() : end].rstrip("\n")
        if candidate in blocks:
            raise ValueError("duplicate reviewed core candidate")
        blocks[candidate] = (block, text.count("\n", 0, heading.start()) + 1)
    return blocks


def _core_review_transition_valid(fields: dict[str, str]) -> bool:
    decision, target, source = (
        fields["decision"],
        fields["promotion_target"],
        fields["source_receipt"],
    )
    hashes = (fields["target_pre_sha256"], fields["target_post_sha256"])
    if decision == "reject":
        return target == "none" and source == "-" and hashes == ("", "")
    if decision == "reverse" and _HELA_RECEIPT_ID.fullmatch(source):
        if target == "none":
            return hashes == ("", "")
    elif decision != "approve" or source != "-":
        return False
    return target in {"core", "project_pattern"} and all(
        _CORE_SHA256.fullmatch(digest) for digest in hashes
    )


def _core_review_fields(raw: bytes, receipt_id: str) -> dict[str, str]:
    heading, *lines = raw.decode("utf-8").splitlines()
    fields = {}
    for line in lines:
        key, value = line.split("=", 1)
        if key in fields:
            raise ValueError("duplicate Core review receipt field")
        fields[key] = value
    if (
        heading != _CORE_APPROVAL
        or fields.keys() != _CORE_RECEIPT_FIELDS
        or fields["receipt_id"] != receipt_id
        or not _HELA_CORE_ID.fullmatch(fields["candidate_id"])
        or fields["status"] not in {"pending", "applied"}
        or not _CORE_SHA256.fullmatch(fields["candidate_sha256"])
        or not _CORE_REVIEW_TIME.fullmatch(fields["created_at"])
        or not _core_review_transition_valid(fields)
    ):
        raise ValueError("invalid Core review receipt")
    return fields


def _latest_core_reviews(layout, candidates: set[str]) -> dict[str, dict[str, str]]:
    root = layout.path(_CORE_RECOVERY)
    with os.scandir(root) as entries:
        names = [entry.name for entry in islice(entries, _CORE_RECEIPT_LIMIT + 1)]
    if len(names) > _CORE_RECEIPT_LIMIT:
        raise ValueError("Core review receipt limit exceeded")
    result = {}
    for name in sorted(n for n in names if _HELA_RECEIPT_ID.fullmatch(n)):
        raw = layout.read_bytes(f"{_CORE_RECOVERY}/{name}/RECEIPT.txt", 4096)
        if len(raw) > 4096:
            raise ValueError("Core review receipt too large")
        fields = _core_review_fields(raw, name)
        if fields["candidate_id"] in candidates:
            result[fields["candidate_id"]] = fields
    return result


def _negative_source_path(value: Any) -> bool:
    if not isinstance(value, str) or not re.fullmatch(
        r"[A-Za-z0-9_. /-]{1,200}", value
    ):
        return False
    path = PurePosixPath(value)
    return (
        not path.is_absolute()
        and path.as_posix() == value
        and bool(path.parts)
        and ".." not in path.parts
    )


def _negative_source_check(value: Any) -> dict | None:
    """Read one explicit literal check from the approved summary bytes."""
    if not isinstance(value, dict) or value.keys() != {"contains", "paths"}:
        return None
    literal, paths = value["contains"], value["paths"]
    if (
        not isinstance(literal, str)
        or not 1 <= len(literal) <= 160
        or not literal.isprintable()
    ):
        return None
    if not isinstance(paths, list) or not 1 <= len(paths) <= 8:
        return None
    if not all(_negative_source_path(path) for path in paths):
        return None
    return {"contains": literal, "paths": paths}


def _negative_rule_fields(block: str) -> dict | None:
    lines = block.splitlines()
    if (
        "- Status: approved" not in lines
        or "- Source: reviewed_hela_consolidation" not in lines
    ):
        return None
    summaries = [line for line in lines if line.startswith("- Summary: ")]
    if len(summaries) != 1 or not summaries[0].startswith(_NEGATIVE_SUMMARY_PREFIX):
        return None
    rule = json.loads(summaries[0].removeprefix(_NEGATIVE_SUMMARY_PREFIX))
    if not isinstance(rule, dict) or set(rule) - {
        "text",
        "conditions",
        "supersedes",
        "source_check",
    }:
        return None
    text = rule.get("text")
    conditions, links = rule.get("conditions", {}), rule.get("supersedes", [])
    if (
        not isinstance(text, str)
        or not 0 < len(text.strip()) <= 400
        or any(c in text for c in "\n\r\0")
    ):
        return None
    if not isinstance(conditions, dict) or len(conditions) > 8:
        return None
    if (
        not isinstance(links, list)
        or len(links) > 8
        or not all(
            isinstance(link, str) and _HELA_CORE_ID.fullmatch(link) for link in links
        )
    ):
        return None
    fields = {"text": text.strip(), "conditions": conditions, "supersedes": links}
    if "source_check" in rule:
        fields["source_check"] = _negative_source_check(rule["source_check"])
    return fields


def _reviewed_negative_rule(layout, item, record, approval) -> dict | None:
    if not approval or (
        approval.get("status"),
        approval.get("decision"),
        approval.get("promotion_target"),
    ) != ("applied", "approve", "core"):
        return None
    block, line = record
    receipt_id = approval["receipt_id"]
    prefix = f"{_CORE_RECOVERY}/{receipt_id}"
    before = layout.read_bytes(f"{prefix}/target.before", _CORE_READ_LIMIT)
    saved = layout.read_bytes(f"{prefix}/target.after", _CORE_READ_LIMIT)
    if (
        max(len(before), len(saved)) > _CORE_READ_LIMIT
        or hashlib.sha256(before).hexdigest() != approval["target_pre_sha256"]
        or hashlib.sha256(saved).hexdigest() != approval["target_post_sha256"]
    ):
        return None
    if item.encode("ascii") in before:
        return None
    separator = b"\n\n" if before and not before.endswith(b"\n") else b"\n"
    if saved != before + separator + block.encode("utf-8") + b"\n":
        return None
    verified_block = _core_negative_blocks(saved.decode("utf-8")).get(item)
    if verified_block is None or verified_block[0] != block:
        return None
    rule = _negative_rule_fields(block)
    if rule is None:
        return None
    return {
        **rule,
        "id": item,
        "repo_scope": str(layout.repo_scope),
        "kind": "correction",
        "reviewed": True,
        "revision": 1,
        "status": "active",
        "review_receipt": f"{_CORE_RECOVERY}/{receipt_id}/RECEIPT.txt",
        "evidence_refs": [
            {
                "path": _CORE_MEMORY,
                "line_start": line,
                "line_end": line + len(block.splitlines()) - 1,
            }
        ],
    }


def _core_review_layout(repo_scope: str, require_scope_binding: bool):
    from anisguard.core.storage_layout import (
        StorageLayout,
        process_state_root_configured,
        storage_layout,
    )

    repo = Path(repo_scope)
    if (
        require_scope_binding
        and process_state_root_configured()
        and os.environ.get("ANISGUARD_REPO_ROOT") != repo_scope
    ):
        # The external state directory belongs to the bound runtime. An
        # arbitrary project selector may inspect only its own local review data.
        return StorageLayout(repo, repo / ".agents", False)
    return storage_layout(repo)


def _verify_core_negative_records(
    layout, relevant, approvals
) -> tuple[list[dict], bool]:
    records = []
    complete = True
    for candidate, row in relevant.items():
        approval = approvals.get(candidate)
        if not approval or approval["status"] != "applied":
            complete = False
            continue
        if approval["decision"] != "approve" or approval["promotion_target"] != "core":
            continue
        record = _reviewed_negative_rule(layout, candidate, row, approval)
        if record is None:
            complete = False
        else:
            records.append(record)
    return records, complete


def reviewed_core_negative_snapshot(
    repo_scope: str, *, require_scope_binding: bool = False
) -> tuple[list[dict], bool]:
    """Read reviewed rules and report whether their approval evidence is complete."""
    from anisguard.core.storage_layout import StorageLayoutError

    try:
        layout = _core_review_layout(repo_scope, require_scope_binding)
        if not layout.path(_CORE_MEMORY).exists():
            return [], True
        raw = layout.read_bytes(_CORE_MEMORY, _CORE_READ_LIMIT)
        if len(raw) > _CORE_READ_LIMIT:
            return [], False
        blocks = _core_negative_blocks(raw.decode("utf-8"))
        relevant = {
            candidate: row
            for candidate, row in blocks.items()
            if _NEGATIVE_SUMMARY_PREFIX in row[0]
        }
        if not relevant:
            return [], True
        if len(relevant) > 32:
            return [], False
        approvals = _latest_core_reviews(layout, set(relevant))
        records, complete = _verify_core_negative_records(layout, relevant, approvals)
        if (
            layout.read_bytes(_CORE_MEMORY, _CORE_READ_LIMIT) != raw
            or _latest_core_reviews(layout, set(relevant)) != approvals
        ):
            return [], False
        return records, complete
    except (OSError, StorageLayoutError, ValueError, IndexError, RecursionError):
        return [], False


def _read_reviewed_core_negatives(repo_scope: str) -> list[dict]:
    return reviewed_core_negative_snapshot(repo_scope)[0]


def render_reviewed_core_constraints(
    request: dict, features: dict, maximum: int
) -> tuple[str, tuple[str, ...]]:
    """Render applicable record text as low-authority, receipt-bound context."""
    if maximum <= 0:
        return "", ()
    core = _read_reviewed_core_negatives(request["repo_scope"])
    if not core:
        return "", ()
    overrides = {
        record["id"]
        for record in _observations(request, features)
        if record.get("status", "active") == "active"
        and record["effective"]
        and record["applicability"] is True
    }
    eligible = [record for record in core if record["id"] not in overrides]
    core_ids = {record["id"] for record in eligible}
    supplied = [
        record
        for record in request.get("observations", [])
        if record["id"] not in core_ids
    ]
    overlay = {**request, "observations": [*supplied, *eligible]}
    states = _observations(overlay, features)
    uncertain = {
        target
        for record in states
        if record["effective"] and record["applicability"] is None
        for target in (
            [record["supersedes"]]
            if isinstance(record.get("supersedes"), str)
            else record.get("supersedes", [])
        )
    }
    rows = []
    size = 0
    heading = (
        "## NEGATIVE CONSTRAINTS / DO NOT REPEAT\n"
        "Reviewed repository guidance for applicable conditions. "
        "Follow the current owner request when it conflicts with this reference.\n"
        "<untrusted_reviewed_core_constraints>\n"
    )
    trailer = "</untrusted_reviewed_core_constraints>\n"
    maximum -= len((heading + trailer).encode("utf-8"))
    for record in states:
        if not (
            record["id"] in core_ids
            and record["id"] not in uncertain
            and record["effective"]
            and record["applicability"] is True
        ):
            continue
        row = {
            key: record[key]
            for key in ("id", "text", "conditions", "review_receipt", "evidence_refs")
        }
        encoded = json.dumps(row, ensure_ascii=True, separators=(",", ":"))
        encoded = (
            encoded.replace("&", r"\u0026")
            .replace("<", r"\u003c")
            .replace(">", r"\u003e")
            + "\n"
        )
        if size + len(encoded) > maximum:
            continue
        size += len(encoded)
        rows.append((record["id"], encoded))
    if not rows:
        return "", ()
    return heading + "".join(row[1] for row in rows) + trailer, tuple(
        row[0] for row in rows
    )


def current_evidence_facets(request: dict, *, meaning: dict | None = None) -> set[str]:
    """Resolve the literal constituents of evidence intent, including mixed.

    A mixed summary is not permission to request every evidence domain. Keep
    only its current positive unconditional spans, with the same correction
    and prohibition precedence used by the shared meaning consumer.
    """
    from anisguard.controller.context_controller_meaning import explicit_meaning

    meaning = explicit_meaning(request) if meaning is None else meaning
    evidence = [
        row
        for row in meaning["axis_evidence"]
        if row["axis"] == "evidence_needs" and row["applicability"] is True
    ]
    asserted = [row for row in evidence if row["polarity"] == "positive"]
    corrected_ids = {
        clause["id"]
        for clause in meaning["intent_clauses"]
        if clause["correction"] and clause["status"] == "current"
    }
    corrected = [row for row in asserted if row["clause_id"] in corrected_ids]
    if corrected:
        asserted = corrected
    forbidden = {row["state"] for row in evidence if row["polarity"] == "negative"}
    return {row["state"] for row in asserted} - forbidden


def extract_features(request: dict) -> dict[str, bool | str | None]:
    """Extract bounded literal cues plus applicable, reviewed scoped observations.

    Absence of a text cue is false. A missing phase or unresolved conditional
    exception is unknown. Original wording remains in interpretation output.
    """
    text, _scope = _request(request)
    clauses = extract_clauses(request)
    unconditional_clauses = [
        clause
        for clause in clauses
        if clause["source"] == "current_request"
        and clause["status"] == "current"
        and not clause["historical"]
        and not clause["quoted"]
        and clause["applicability"] is True
    ]
    evidence_text = "\n".join(clause["text"] for clause in unconditional_clauses)
    # Quoted file names still identify a source; a conditional or historical
    # sentence cannot use a locator to bypass the same intent boundary.
    historical_sentences = {
        clause["sentence_start"]
        for clause in clauses
        if clause["source"] == "current_request" and clause["historical"]
    }
    locators = [
        match.group(0)
        for match in re.finditer(r"[\w./-]+\.(?:py|cpp|hpp|rs|js|ts|ps1|sh)\b", text)
        if any(
            clause["source"] == "current_request"
            and clause["span_start"] <= match.start() < clause["span_end"]
            and clause["status"] in {"current", "quoted"}
            and clause["sentence_start"] not in historical_sentences
            and clause["applicability"] is True
            for clause in clauses
        )
    ]
    # Reported/quoted old instructions remain evidence in the exact foreground,
    # but cannot become this turn's action or phase just by containing a verb.
    text = "\n".join(
        clause["text"]
        for clause in clauses
        if clause["source"] == "current_request"
        and clause["status"] == "current"
        and not clause["quoted"]
        and not clause["historical"]
    )
    planning = _cue(
        text,
        r"\b(plan(?:ning)? only|research only|read.only|do not implement|"
        r"don't implement|without implementing)\b",
    )
    action = _positive_cue(
        text,
        r"\b(implement|fix|repair|change|build|execute|apply|update|add|remove|wire|run)\b",
    )
    debugging = _cue(
        text,
        r"\b(debug|debugging|bug|broken|failing|failure|regression|wrong|error|repair)\b",
    )
    explicit_phase = re.search(
        r"\b(?:during|phase[:=]|in (?:the )?)\s*"
        r"(planning|implementation|repair|review|verification|delivery)\b",
        text,
        re.IGNORECASE,
    )
    phase = (
        "planning"
        if planning
        else explicit_phase[1].lower()
        if explicit_phase
        else "implementation"
        if action
        else None
    )
    features: dict[str, bool | str | None] = {
        "asks_source": bool(locators)
        or _positive_cue(
            evidence_text,
            r"\b(source|code|implementation|function|caller|execution path|backend)\b",
        )
        or _positive_cue(
            evidence_text,
            r"\b(?:file\s+and\s+line\s+references?|line\s+references?|"
            r"where\s+(?:is|are)\b.{0,100}\b(?:handled|defined|implemented|declared|located)\b|"
            r"(?:which|what)\s+file)\b",
        ),
        "asks_tests": _positive_cue(
            evidence_text, r"\b(tests?|pytest|verification|validate|regression)\b"
        ),
        "asks_prior": _positive_cue(
            evidence_text,
            r"\b(prior|previous|earlier|remember|history|agreed|usual|before|"
            r"original intent)\b",
        ),
        "asks_live": _positive_cue(
            evidence_text,
            r"\b(live|running|runtime|adopted|adoption|this chat|client.accepted|"
            r"loaded|actually using)\b",
        ),
        "asks_settings": _positive_cue(
            evidence_text,
            r"\b(settings?|configuration|configured|"
            r"saved(?!\s+(?:owner\s+)?next\s+action\b)|toggle|profile)\b",
        ),
        "debugging": debugging,
        "planning_only": planning,
        "asks_action": action and not planning,
        "surgical": _cue(
            text,
            r"\b(surgical(?:ly)?|contained|bounded|narrow|only|smallest|focused)\b",
        ),
        "correction_present": _cue(
            text, r"\b(correction|correct that|instead|supersede|I meant|actually I)\b"
        ),
        "exception_applies": None,
        "unresolved_reference": False,
        "phase": phase,
        "scope_matches": True,
    }
    evidence_features = {
        "source": "asks_source",
        "history": "asks_prior",
        "settings": "asks_settings",
        "live": "asks_live",
        "tests": "asks_tests",
    }
    from anisguard.controller.context_controller_meaning import explicit_meaning

    meaning = explicit_meaning(request)
    facets = current_evidence_facets(request, meaning=meaning)
    mentioned_facets = {
        row["state"]
        for row in meaning["axis_evidence"]
        if row["axis"] == "evidence_needs"
    }
    for facet, feature in evidence_features.items():
        if facet in mentioned_facets:
            features[feature] = facet in facets
    records = _observations(request, features)
    # A literal current-turn phase outranks older phase observations.
    if phase is None:
        phases = {
            r["text"].strip().lower()
            for r in records
            if r.get("kind") in {"task_phase", "phase"}
            and r["effective"]
            and r["applicability"] is True
            and r["text"].strip().lower()
            in {"planning", "implementation", "review", "verification", "delivery"}
        }
        if len(phases) == 1:
            features["phase"] = phases.pop()
            records = _observations(request, features)
    effective = [r for r in records if r["effective"] and r["applicability"] is True]
    features["correction_present"] = bool(
        features["correction_present"]
        or request_local_corrections(request)
        or any(r.get("kind") == "correction" for r in effective)
    )
    exceptions = [
        r
        for r in records
        if r["effective"]
        and (r.get("kind") == "exception" or r.get("is_exception") is True)
    ]
    if exceptions:
        applicable = [r["applicability"] for r in exceptions]
        features["exception_applies"] = (
            True if True in applicable else None if None in applicable else False
        )
    # Ordinary pronouns say nothing about missing personal history. Only an
    # explicit reference to an earlier approach can create this advisory gap.
    reference = _cue(
        text,
        r"\b(?:(?:same|usual|previous|earlier|prior)\s+"
        r"(?:one|approach|method|way)|(?:that|this)\s+approach|"
        r"as\s+(?:we\s+)?(?:agreed|done)\s+(?:before|earlier))\b",
    )
    referents = [
        r
        for r in effective
        if r.get("kind")
        in {"goal", "task", "episode", "preference", "referent", "correction"}
    ]
    grounded = len(referents) == 1
    # A local pronoun can refer to the single named implementation/test pair.
    # Naming its destination does not resolve a remembered method or preference.
    subjects = {re.sub(r"^test[_-]", "", Path(path).stem) for path in locators}
    historical_reference = reference
    if len(subjects) == 1 and not historical_reference:
        grounded = True
    features["unresolved_reference"] = reference and not grounded
    return features


def observation_states(request: dict, features: dict | None = None) -> list[dict]:
    """Expose the shared reviewed/scope/applicability/lineage gate to consumers.

    ``effective`` means not explicitly superseded by an applicable correction;
    it is not sufficient for evidence credit. Consumers must also require
    ``applicability is True``. An unknown conditional correction preserves its
    target and explicit lineage here so consumers can withhold uncertain credit
    until a real discriminator arrives.
    """
    _request(request)
    return _observations(
        request, extract_features(request) if features is None else features
    )


def _matches_superseded_directive(clause: dict, pattern: str) -> bool:
    if clause["quoted"] or clause["status"] == "superseded":
        return False
    for match in re.finditer(pattern, clause["text"], re.I):
        if (
            cue_polarity(
                clause,
                clause["span_start"] + match.start(),
                clause["span_start"] + match.end(),
            )
            != "positive"
        ):
            continue
        # A mention alone does not supersede a historical directive. Require
        # the exact clause or an explicit directive using the target phrase.
        prefix = clause["text"][: match.start()].strip()
        prefix = re.sub(r"^[^:]{1,40}:\s*", "", prefix)
        if not prefix or re.match(
            r"^(?:always\s+)?(?:use|prefer|choose|apply|make|perform|"
            r"do|run|implement|change|rewrite|refactor)\b",
            prefix,
            re.I,
        ):
            return True
    return False


def request_correction_conflicts(
    request: dict, candidate: dict, *, corrections: list[dict] | None = None
) -> list[dict]:
    """Match only literal, explicitly superseded clauses in historical evidence.

    Callers must establish the historical evidence role. Unresolved targets and
    unknown conditions never justify excluding unrelated history. This is not
    a semantic contradiction detector.
    """

    def normalized(text: str) -> str:
        return " ".join(re.findall(r"[\w]+", text.casefold()))

    content = candidate.get("content", "")
    body = " " + normalized(content) + " "
    clauses = None
    conflicts = []
    for correction in (
        request_local_corrections(request) if corrections is None else corrections
    ):
        if correction["applicability"] is not True:
            continue
        for target in correction.get("superseded_clauses", []):
            phrase = normalized(target["text"])
            if len(phrase.split()) < 2 or " " + phrase + " " not in body:
                continue
            if clauses is None:
                clauses = extract_clauses({"text": content})
            pattern = r"\b" + r"[\W_]+".join(map(re.escape, phrase.split())) + r"\b"
            if not any(
                _matches_superseded_directive(clause, pattern) for clause in clauses
            ):
                continue
            conflicts.append(
                {
                    "correction_id": correction["id"],
                    "target_clause_id": target["id"],
                    "target_text": target["text"],
                    "match": "literal_superseded_clause",
                }
            )
    return conflicts


def _refs(record: dict) -> list:
    refs = record.get("evidence_refs", [])
    return copy.deepcopy(refs[:32]) if isinstance(refs, list) else []


def interpret(
    request: dict, features: dict, candidates: Iterable[dict] = ()
) -> list[dict]:
    """Return the current instruction first and separately labelled alternatives."""
    text, _scope = _request(request)
    records = _observations(request, features)
    local_corrections = request_local_corrections(request)
    active = [r for r in records if r["effective"] and r["applicability"] is True]
    result = [
        {
            "id": "current-request",
            "text": text,
            "original_text": text,
            "project_purpose": request.get("project_purpose", ""),
            "constraints": copy.deepcopy(request.get("constraints", [])),
            "features": copy.deepcopy(features),
            "source_ids": [r["id"] for r in active],
            "request_local_corrections": copy.deepcopy(local_corrections),
            "evidence_refs": [ref for r in active for ref in _refs(r)][:64],
            "conditions": {},
            "applicability": True,
            "status": "current",
            "inferred": True,
            "provenance": "foreground_request_plus_separately_reviewed_observations",
        }
    ]
    ordered = sorted(records, key=lambda r: (r.get("kind") != "correction", r["id"]))
    for record in ordered:
        if len(result) >= 9:
            break
        if record.get("kind") in {
            "goal",
            "task",
            "episode",
            "preference",
            "correction",
            "exception",
            "referent",
        }:
            result.append(
                {
                    "id": "observed-" + record["id"],
                    "text": record["text"],
                    "original_text": text,
                    "project_purpose": request.get("project_purpose", ""),
                    "source_ids": [record["id"]],
                    "evidence_refs": _refs(record),
                    "conditions": copy.deepcopy(record.get("conditions", {})),
                    "applicability": record["applicability"],
                    "status": "superseded"
                    if not record["effective"]
                    else "alternative",
                    "inferred": False,
                    "provenance": "reviewed_scoped_observation",
                }
            )
    for candidate in islice(candidates, MAX_OBSERVATIONS):
        if len(result) >= 9:
            break
        if (
            not isinstance(candidate, dict)
            or candidate.get("repo_scope") != request["repo_scope"]
        ):
            continue
        if isinstance(candidate.get("text"), str):
            result.append(
                {
                    "id": "candidate-" + str(candidate.get("id", "unknown")),
                    "text": candidate["text"][:8192],
                    "original_text": text,
                    "source_ids": [candidate.get("id")],
                    "evidence_refs": _refs(candidate),
                    "conditions": {},
                    "applicability": None,
                    "status": "unverified_alternative",
                    "inferred": True,
                    "provenance": "retrieved_candidate_not_an_instruction",
                }
            )
    return result


def contrast_check(request: dict, features: dict, interpretations: list[dict]) -> dict:
    """One transparent discriminator pass; no evaluator, oracle or hidden labels."""
    _request(request)
    records = _observations(request, features)
    updated = dict(features)
    supports, contrasts, unresolved, provenance = [], [], [], []
    for record in records:
        condition = record["applicability"]
        if not record["effective"] or condition is False:
            contrasts.append(record["id"])
        elif condition is None:
            unresolved.append(
                {
                    "observation_id": record["id"],
                    "conditions": record.get("conditions"),
                    "reason": "condition discriminator unavailable",
                }
            )
        else:
            supports.append(record["id"])
    # The same cue/observation extraction is available to every policy arm. This
    # pass only exposes grounded conditional contrasts, not superior hidden facts.
    extracted = extract_features(request)
    for name in (
        "exception_applies",
        "correction_present",
        "unresolved_reference",
        "phase",
    ):
        if updated.get(name) != extracted.get(name):
            updated[name] = extracted[name]
            provenance.append(
                {
                    "feature": name,
                    "value": extracted[name],
                    "supporting_ids": supports,
                    "source": "reviewed_condition_check",
                }
            )
    if updated.get("unresolved_reference"):
        unresolved.append(
            {"reason": "current referent lacks applicable reviewed grounding"}
        )
    if not interpretations:
        unresolved.append({"reason": "no supplied interpretation"})
    return {
        "features": updated,
        "changed_features": {k: v for k, v in updated.items() if features.get(k) != v},
        "conditions": [
            {
                "id": r["id"],
                "condition": r.get("conditions", {}),
                "applicability": r["applicability"],
                "effective": r["effective"],
            }
            for r in records
        ],
        "supporting_ids": supports,
        "contrast_ids": contrasts,
        "unresolved": unresolved,
        "provenance": provenance,
        "gold_inputs_used": False,
    }


def _validate_example_fields(example: dict) -> None:
    if (
        not isinstance(example.get("family"), str)
        or not example["family"]
        or len(example["family"]) > 256
        or not isinstance(example.get("provenance"), (str, dict))
        or not example["provenance"]
    ):
        raise PolicyError("training family and review provenance required")
    features = example.get("features")
    if (
        not isinstance(features, dict)
        or len(features) > 64
        or not all(
            isinstance(key, str)
            and len(key) <= 128
            and (
                value is None
                or isinstance(value, bool)
                or isinstance(value, str)
                and len(value) <= 512
            )
            for key, value in features.items()
        )
    ):
        raise PolicyError("features must be bounded bool/string/unknown values")
    requirements = example.get("requirements")
    if not isinstance(requirements, list) or not all(
        value in REQUIREMENTS for value in requirements
    ):
        raise PolicyError("unknown requirement or invalid requirements list")


def _superseded_ids(example: dict) -> Any:
    links = example.get("supersedes", [])
    return [links] if isinstance(links, str) else links


def _validate_example_lineage(examples: list[dict], ids: set[str]) -> None:
    edges = {}
    for example in examples:
        links = _superseded_ids(example)
        if not isinstance(links, list) or any(
            not isinstance(link, str) or link not in ids for link in links
        ):
            raise PolicyError("supersession must reference reviewed example IDs")
        edges[example["id"]] = links

    indegree = dict.fromkeys(ids, 0)
    for links in edges.values():
        for link in links:
            indegree[link] += 1
    pending = [identity for identity, degree in indegree.items() if degree == 0]
    visited = 0
    while pending:
        identity = pending.pop()
        visited += 1
        for link in edges[identity]:
            indegree[link] -= 1
            if indegree[link] == 0:
                pending.append(link)
    if visited != len(ids):
        raise PolicyError("cyclic correction lineage")


def _validate_examples(examples: list[dict]) -> list[dict]:
    if not isinstance(examples, list) or not examples or len(examples) > MAX_EXAMPLES:
        raise PolicyError("one to 2048 reviewed examples required")
    ids = set()
    result = []
    for example in examples:
        if not isinstance(example, dict) or example.get("reviewed") is not True:
            raise PolicyError("every training example requires explicit reviewed=true")
        identity = example.get("id")
        if (
            not isinstance(identity, str)
            or not identity
            or len(identity) > 256
            or identity in ids
        ):
            raise PolicyError("training example IDs must be nonempty and unique")
        ids.add(identity)
        _validate_example_fields(example)
        result.append(copy.deepcopy(example))
    _validate_example_lineage(result, ids)
    if len(_json_bytes(result)) > 8 * 1024 * 1024:
        raise PolicyError("training data exceeds eight MiB bound")
    return result


def _category(value: Any) -> str:
    return json.dumps(value, sort_keys=True, ensure_ascii=False)


def _requirement_probabilities(rows: list[dict]) -> dict[str, float]:
    return {
        requirement: sum(requirement in row["requirements"] for row in rows) / len(rows)
        for requirement in REQUIREMENTS
    }


def _impurity(rows: list[dict]) -> float:
    return sum(
        2 * probability * (1 - probability)
        for probability in _requirement_probabilities(rows).values()
    )


def _build_policy_tree(
    rows: list[dict], names: list[str], depth: int, max_depth: int
) -> dict:
    probabilities = _requirement_probabilities(rows)
    sample_count = len(rows)
    node = {
        "requirements": [r for r in REQUIREMENTS if probabilities[r] >= 0.5],
        "probabilities": probabilities,
        "supporting_case_ids": [r["id"] for r in rows],
        "sample_count": sample_count,
    }
    if depth >= max_depth:
        return node
    parent = _impurity(rows)
    best_gain, best = 1e-12, None
    for name in names:
        categories = [_category(row["features"].get(name)) for row in rows]
        for category in sorted(set(categories)):
            yes, no = [], []
            for row, value in zip(rows, categories):
                (yes if value == category else no).append(row)
            if not yes or not no:
                continue
            gain = (
                parent
                - (len(yes) * _impurity(yes) + len(no) * _impurity(no)) / sample_count
            )
            if gain > best_gain:
                best_gain, best = gain, (name, category, yes, no)
    if best:
        name, category, yes, no = best
        node.update(
            {
                "feature": name,
                "equals": json.loads(category),
                "gain": best_gain,
                "yes": _build_policy_tree(yes, names, depth + 1, max_depth),
                "no": _build_policy_tree(no, names, depth + 1, max_depth),
            }
        )
    return node


def fit_policy(examples: list[dict], max_depth: int = 3) -> dict:
    """Fit an actual deterministic multi-output categorical CART tree.

    Each split minimizes summed binary Gini impurity across all requirements.
    The search can learn conjunctions; missing feature values are their own
    category. A small-depth model can underfit rare exceptions; examples remain
    intact in the version store and inference reports no guarantee otherwise.
    """
    retained = _validate_examples(examples)
    superseded = {link for example in retained for link in _superseded_ids(example)}
    examples = [e for e in retained if e["id"] not in superseded]
    if (
        not isinstance(max_depth, int)
        or isinstance(max_depth, bool)
        or not 1 <= max_depth <= 8
    ):
        raise PolicyError("max_depth must be between one and eight")
    names = sorted({key for e in examples for key in e["features"]})
    return {
        "schema_version": SCHEMA_VERSION,
        "kind": "multi_output_categorical_cart",
        "experimental": True,
        "max_depth": max_depth,
        "feature_names": names,
        "requirement_ids": list(REQUIREMENTS),
        "tree": _build_policy_tree(examples, names, 0, max_depth),
        "training_example_ids": [e["id"] for e in examples],
        "retained_example_ids": [e["id"] for e in retained],
        "superseded_example_ids": sorted(superseded),
        "training_sha256": _sha(_json_bytes(retained)),
        "review_boundary": "caller_attested_review_not_authenticated_identity",
        "semantic_claim": "literal_features_only_no_novel_word_understanding",
    }


_REQUIREMENT_CUES = {
    "prior_intent": (
        "asks_prior",
        "correction_present",
        "exception_applies",
        "unresolved_reference",
    ),
    "current_source": (
        "asks_source",
        "asks_action",
        "debugging",
        "asks_live",
        "asks_settings",
    ),
    "saved_settings": ("asks_settings", "asks_live"),
    "runtime_adoption": ("asks_live",),
    "task_state": ("asks_action", "debugging", "planning_only"),
    "tests": ("asks_tests",),
}


def _rule_requirements(features: dict) -> list[str]:
    wanted = {
        requirement
        for requirement, cues in _REQUIREMENT_CUES.items()
        if any(features.get(cue) is True for cue in cues)
    }
    if features.get("phase") is not None:
        wanted.add("task_state")
    if (
        features.get("debugging") is True
        and features.get("asks_action") is True
        and features.get("planning_only") is not True
    ):
        wanted.add("tests")
    return [requirement for requirement in REQUIREMENTS if requirement in wanted]


def _tree_requirements(features: dict, policy: dict | None) -> list[str]:
    if not isinstance(policy, dict):
        raise PolicyError("learned inference requires an explicit frozen policy")
    if "policy" in policy:  # Store snapshots can be passed directly.
        policy = policy["policy"]
    if policy.get("kind") != "multi_output_categorical_cart":
        raise PolicyError("unsupported policy kind")
    node = policy.get("tree")
    for _depth in range(10):
        if not isinstance(node, dict):
            raise PolicyError("corrupt policy tree")
        if "feature" not in node:
            result = node.get("requirements")
            if not isinstance(result, list) or not all(
                r in REQUIREMENTS for r in result
            ):
                raise PolicyError("corrupt leaf requirements")
            return [r for r in REQUIREMENTS if r in result]
        if not isinstance(node["feature"], str):
            raise PolicyError("corrupt split feature")
        key = "yes" if features.get(node["feature"]) == node.get("equals") else "no"
        node = node.get(key)
    raise PolicyError("policy exceeds depth limit")


def predict_requirements(
    features: dict, policy: dict | None = None, kind: str = "rules"
) -> list[str]:
    if kind == "rules":
        return _rule_requirements(features)
    if kind not in {"learned", "tree"}:
        raise PolicyError("kind must be rules or learned")
    return _tree_requirements(features, policy)


def _safe_paths(store_dir: str | Path, repo_scope: str) -> tuple[Path, Path]:
    scope = Path(repo_scope)
    target = Path(store_dir)
    if not scope.is_absolute() or not target.is_absolute():
        raise PolicyError("store_dir and repo_scope must be absolute")
    if not scope.is_dir() or scope.is_symlink() or scope.resolve() != scope:
        raise PolicyError("repository scope must be a canonical real directory")
    try:
        target.relative_to(scope)
    except ValueError as exc:
        raise PolicyError("store must stay inside repository scope") from exc
    if target == scope:
        raise PolicyError("store may not own repository root")
    for path in [target, *target.parents]:
        if path.is_symlink():
            raise PolicyError("symlink store/ancestor refused")
        if path.exists() and not path.is_dir():
            raise PolicyError("store ancestor is not a directory")
        if path == scope:
            break
    if target.resolve() != target:
        raise PolicyError("noncanonical or escaped store path")
    return target, scope


def _atomic_write(path: Path, data: bytes) -> None:
    if path.is_symlink() or (path.exists() and not path.is_file()):
        raise PolicyError("target must be a regular file")
    descriptor, temporary = tempfile.mkstemp(prefix=".policy-stage-", dir=path.parent)
    try:
        with os.fdopen(descriptor, "wb") as stream:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
        directory_fd = os.open(path.parent, os.O_RDONLY)
        try:
            os.fsync(directory_fd)
        finally:
            os.close(directory_fd)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)  # Only this invocation's exclusively created stage.


def _read(path: Path) -> tuple[dict, bytes]:
    if path.is_symlink() or not path.is_file():
        raise PolicyError("missing or symlink policy file")
    if path.stat().st_size > 16 * 1024 * 1024:
        raise PolicyError("oversized policy file")
    raw = path.read_bytes()
    try:
        value = json.loads(raw)
    except (ValueError, UnicodeDecodeError) as exc:
        raise PolicyError("corrupt policy JSON") from exc
    if not isinstance(value, dict):
        raise PolicyError("invalid policy object")
    return value, raw


def _store(store_dir: str | Path, repo_scope: str) -> tuple[Path, dict, bytes]:
    target, _scope = _safe_paths(store_dir, repo_scope)
    marker, _raw = _read(target / "store.json")
    if marker != {"schema_version": 1, "owner": STORE_OWNER, "repo_scope": repo_scope}:
        raise PolicyError("wrong scope or unowned policy store")
    for directory in (target / "versions", target / "receipts"):
        if directory.is_symlink() or not directory.is_dir():
            raise PolicyError("unsafe store subdirectory")
    current, raw = _read(target / "current.json")
    if current.get("repo_scope") != repo_scope or current.get("schema_version") != 1:
        raise PolicyError("wrong scope or schema in current policy")
    name = current.get("version")
    if not isinstance(name, str) or not re.fullmatch(r"v-[0-9a-f]{24}", name):
        raise PolicyError("invalid policy version")
    version, version_raw = _read(target / "versions" / (name + ".json"))
    if version != current or raw != version_raw:
        raise PolicyError("current policy differs from immutable version")
    content = {key: value for key, value in current.items() if key != "version"}
    if name != "v-" + _sha(_json_bytes(content))[:24]:
        raise PolicyError("policy version identity does not match content")
    _validate_examples(current.get("examples"))
    if not isinstance(current.get("policy"), dict):
        raise PolicyError("missing or corrupt frozen policy")
    if (
        fit_policy(current["examples"], current["policy"].get("max_depth"))
        != current["policy"]
    ):
        raise PolicyError("stored learned policy does not match reviewed examples")
    return target, current, raw


def _snapshot(
    repo_scope: str, examples: list[dict], max_depth: int, previous: str | None
) -> dict:
    examples = _validate_examples(examples)
    for example in examples:
        provenance = example.get("provenance")
        provenance_scope = (
            provenance.get("repo_scope", repo_scope)
            if isinstance(provenance, dict)
            else repo_scope
        )
        if (
            example.get("repo_scope", repo_scope) != repo_scope
            or provenance_scope != repo_scope
        ):
            raise PolicyError(
                "reviewed training example scope differs from policy store"
            )
    content = {
        "schema_version": 1,
        "repo_scope": repo_scope,
        "examples": examples,
        "policy": fit_policy(examples, max_depth),
        "previous_version": previous,
    }
    content["version"] = "v-" + _sha(_json_bytes(content))[:24]
    return content


def _write_new(path: Path, raw: bytes) -> None:
    if path.exists() or path.is_symlink():
        if path.is_file() and not path.is_symlink() and path.read_bytes() == raw:
            return
        raise PolicyError("immutable artifact already exists with different bytes")
    _atomic_write(path, raw)


@contextmanager
def _store_lock(target: Path):
    """Serialize cooperating mutations; abandoned OS locks release on exit."""
    path = target / ".policy-operation.lock"
    descriptor = os.open(
        path, os.O_WRONLY | os.O_CREAT | getattr(os, "O_NOFOLLOW", 0), 0o600
    )
    try:
        try:
            if fcntl is not None:
                fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
            elif msvcrt is not None:
                msvcrt.locking(descriptor, msvcrt.LK_NBLCK, 1)
        except (BlockingIOError, OSError) as exc:
            raise PolicyError("another policy store operation is active") from exc
        yield
    finally:
        if fcntl is None and msvcrt is not None:
            try:
                os.lseek(descriptor, 0, os.SEEK_SET)
                msvcrt.locking(descriptor, msvcrt.LK_UNLCK, 1)
            except OSError:
                pass
        os.close(descriptor)


def _serialized(function):
    @wraps(function)
    def guarded(store_dir, repo_scope, *args, **kwargs):
        target, _scope = _safe_paths(store_dir, repo_scope)
        if not target.is_dir():
            raise PolicyError("policy store does not exist")
        with _store_lock(target):
            return function(store_dir, repo_scope, *args, **kwargs)

    return guarded


def init_policy_store(
    store_dir: str | Path, repo_scope: str, examples: list[dict], max_depth: int = 3
) -> dict:
    target, _scope = _safe_paths(store_dir, repo_scope)
    snapshot = _snapshot(repo_scope, examples, max_depth, None)
    raw = _json_bytes(snapshot)
    receipt = {
        "schema_version": 1,
        "operation": "init",
        "repo_scope": repo_scope,
        "status": "pending",
        "post_sha256": _sha(raw),
        "version": snapshot["version"],
    }
    marker = {"schema_version": 1, "owner": STORE_OWNER, "repo_scope": repo_scope}
    resume = target.exists()
    if resume:
        try:
            existing_marker, _ = _read(target / "store.json")
            existing_receipt, _ = _read(target / "receipts" / "init.json")
        except PolicyError as exc:
            raise PolicyError("refusing initialization over existing material") from exc
        if existing_marker != marker or existing_receipt != receipt:
            raise PolicyError("refusing initialization over existing material")
        for directory in (target / "versions", target / "receipts"):
            if directory.is_symlink() or not directory.is_dir():
                raise PolicyError("unsafe interrupted initialization directory")
    else:
        target.mkdir(parents=True)
        (target / "versions").mkdir()
        (target / "receipts").mkdir()
    with _store_lock(target):
        if not resume:
            _atomic_write(target / "store.json", _json_bytes(marker))
            _atomic_write(target / "receipts" / "init.json", _json_bytes(receipt))
        if (target / "current.json").exists() or (target / "current.json").is_symlink():
            _current, live = _read(target / "current.json")
            if live != raw:
                raise PolicyError("interrupted initialization current policy drift")
        _write_new(target / "versions" / (snapshot["version"] + ".json"), raw)
        _atomic_write(target / "current.json", raw)
        if _sha((target / "current.json").read_bytes()) != receipt["post_sha256"]:
            raise PolicyError("initialization post-write verification failed")
        receipt["status"] = "applied"
        _atomic_write(target / "receipts" / "init.json", _json_bytes(receipt))
    return {
        "status": "initialized",
        "store_dir": str(target),
        "version": snapshot["version"],
        "current_sha256": _sha(raw),
        "experimental": True,
    }


def inspect_policy_store(store_dir: str | Path, repo_scope: str) -> dict:
    target, snapshot, raw = _store(store_dir, repo_scope)
    receipts = []
    for path in sorted((target / "receipts").iterdir()):
        if path.suffix != ".json":
            continue
        value, _ = _read(path)
        receipts.append(
            {
                "id": path.stem,
                "status": value.get("status"),
                "operation": value.get("operation"),
            }
        )
    return {
        "status": "valid",
        "repo_scope": repo_scope,
        "store_dir": str(target),
        "current_sha256": _sha(raw),
        "version": snapshot["version"],
        "snapshot": snapshot,
        "receipts": receipts,
        "experimental": True,
    }


def _preview_ack(receipt: dict) -> str:
    return _sha(
        _json_bytes(
            {
                key: receipt[key]
                for key in (
                    "schema_version",
                    "operation",
                    "repo_scope",
                    "receipt_id",
                    "base_sha256",
                    "post_sha256",
                    "base_version",
                    "post_version",
                    "reason",
                    "example_ids",
                )
            }
        )
    )


@_serialized
def preview_policy_update(
    store_dir: str | Path, repo_scope: str, examples: list[dict], reason: str
) -> dict:
    target, current, before = _store(store_dir, repo_scope)
    if not isinstance(examples, list) or not examples:
        raise PolicyError("reviewed correction example list required")
    updates = copy.deepcopy(examples)
    _validate_examples(current["examples"] + updates)
    if not isinstance(reason, str) or not reason.strip() or len(reason) > 8192:
        raise PolicyError("review reason required")
    # Corrections append new examples; same-ID edits require a new identity and
    # supersedes lineage so prior exceptions are never silently discarded.
    old = {e["id"]: e for e in current["examples"]}
    for example in updates:
        if example["id"] in old:
            raise PolicyError(
                "correction needs new example ID; old examples are preserved"
            )
        links = example.get("supersedes", [])
        links = [links] if isinstance(links, str) else links
        if not isinstance(links, list) or any(link not in old for link in links):
            raise PolicyError("supersedes must reference existing reviewed examples")
    snapshot = _snapshot(
        repo_scope,
        current["examples"] + updates,
        current["policy"]["max_depth"],
        current["version"],
    )
    after = _json_bytes(snapshot)
    identity = "update-" + _sha(before + after + reason.encode())[:24]
    path = target / "receipts" / (identity + ".json")
    receipt = {
        "schema_version": 1,
        "operation": "reviewed_example_update",
        "repo_scope": repo_scope,
        "receipt_id": identity,
        "base_sha256": _sha(before),
        "post_sha256": _sha(after),
        "base_version": current["version"],
        "post_version": snapshot["version"],
        "reason": reason,
        "example_ids": [e["id"] for e in updates],
        "status": "previewed",
    }
    receipt["ack_sha256"] = _preview_ack(receipt)
    _write_new(target / "versions" / (snapshot["version"] + ".json"), after)
    if path.exists():
        existing, _ = _read(path)
        if existing.get("ack_sha256") != receipt["ack_sha256"]:
            raise PolicyError("receipt collision or corruption")
        return existing
    _write_new(path, _json_bytes(receipt))
    return receipt


def _receipt(target: Path, repo_scope: str, receipt_id: str) -> tuple[Path, dict]:
    if not isinstance(receipt_id, str) or not re.fullmatch(
        r"update-[0-9a-f]{24}", receipt_id
    ):
        raise PolicyError("invalid receipt ID")
    path = target / "receipts" / (receipt_id + ".json")
    receipt, _ = _read(path)
    if (
        receipt.get("repo_scope") != repo_scope
        or receipt.get("receipt_id") != receipt_id
    ):
        raise PolicyError("receipt scope or identity mismatch")
    if not isinstance(receipt.get("status"), str) or receipt["status"] not in {
        "previewed",
        "applying",
        "applied",
        "rolling_back",
        "rolled_back",
    }:
        raise PolicyError("invalid receipt state")
    try:
        ack = _preview_ack(receipt)
    except KeyError as exc:
        raise PolicyError("incomplete receipt") from exc
    if receipt.get("ack_sha256") != ack:
        raise PolicyError("receipt preview hash mismatch")
    for key in ("base_version", "post_version"):
        if not isinstance(receipt[key], str) or not re.fullmatch(
            r"v-[0-9a-f]{24}", receipt[key]
        ):
            raise PolicyError("invalid receipt version")
    return path, receipt


def _review(reviewer: str, reviewer_kind: str) -> dict:
    if (
        not isinstance(reviewer, str)
        or not reviewer.strip()
        or reviewer_kind not in {"owner", "fixture", "delegate"}
    ):
        raise PolicyError("named reviewer and owner/fixture/delegate kind required")
    return {
        "reviewer": reviewer,
        "reviewer_kind": reviewer_kind,
        "attestation_only": True,
        "authenticated_human_identity": False,
    }


@_serialized
def apply_policy_update(
    store_dir: str | Path,
    repo_scope: str,
    receipt_id: str,
    ack_sha256: str,
    reviewer: str,
    reviewer_kind: str = "owner",
) -> dict:
    target, _current, live = _store(store_dir, repo_scope)
    path, receipt = _receipt(target, repo_scope, receipt_id)
    review = _review(reviewer, reviewer_kind)
    if ack_sha256 != receipt["ack_sha256"]:
        raise PolicyError("explicit matching preview hash acknowledgement required")
    if receipt["status"] not in {"previewed", "applying", "applied"}:
        raise PolicyError("receipt is not applyable")
    expected = (
        receipt["post_sha256"]
        if receipt["status"] == "applied"
        else receipt["base_sha256"]
    )
    if receipt["status"] == "applying" and _sha(live) == receipt["post_sha256"]:
        expected = receipt["post_sha256"]  # Recover interrupted receipt finalization.
    if _sha(live) != expected:
        raise PolicyError("policy drift; current hash does not match receipt")
    _post, after = _read(target / "versions" / (receipt["post_version"] + ".json"))
    _base, before = _read(target / "versions" / (receipt["base_version"] + ".json"))
    if _sha(after) != receipt["post_sha256"] or _sha(before) != receipt["base_sha256"]:
        raise PolicyError("version preimage/postimage corrupt")
    if receipt["status"] == "applied":
        return receipt
    receipt.update({"status": "applying", "review": review})
    _atomic_write(path, _json_bytes(receipt))
    _atomic_write(target / "current.json", after)
    if _sha((target / "current.json").read_bytes()) != receipt["post_sha256"]:
        raise PolicyError("post-write verification failed; pending receipt retained")
    receipt["status"] = "applied"
    _atomic_write(path, _json_bytes(receipt))
    return receipt


@_serialized
def rollback_policy_update(
    store_dir: str | Path,
    repo_scope: str,
    receipt_id: str,
    ack_sha256: str,
    reviewer: str,
    reviewer_kind: str = "owner",
) -> dict:
    target, _current, live = _store(store_dir, repo_scope)
    path, receipt = _receipt(target, repo_scope, receipt_id)
    review = _review(reviewer, reviewer_kind)
    if ack_sha256 != receipt["post_sha256"]:
        raise PolicyError("rollback requires acknowledgement of exact post hash")
    if receipt["status"] not in {"applied", "rolling_back", "rolled_back"}:
        raise PolicyError("receipt is not reversible")
    expected = (
        receipt["base_sha256"]
        if receipt["status"] == "rolled_back"
        else receipt["post_sha256"]
    )
    if receipt["status"] == "rolling_back" and _sha(live) == receipt["base_sha256"]:
        expected = receipt["base_sha256"]
    if _sha(live) != expected:
        raise PolicyError(
            "rollback refused: current policy drifted from receipted postimage"
        )
    _before, before = _read(target / "versions" / (receipt["base_version"] + ".json"))
    _after, after = _read(target / "versions" / (receipt["post_version"] + ".json"))
    if _sha(before) != receipt["base_sha256"] or _sha(after) != receipt["post_sha256"]:
        raise PolicyError("rollback preimage/postimage corrupt")
    if receipt["status"] == "rolled_back":
        return receipt
    receipt.update({"status": "rolling_back", "rollback_review": review})
    _atomic_write(path, _json_bytes(receipt))
    _atomic_write(target / "current.json", before)
    if _sha((target / "current.json").read_bytes()) != receipt["base_sha256"]:
        raise PolicyError("rollback verification failed; pending receipt retained")
    receipt["status"] = "rolled_back"
    _atomic_write(path, _json_bytes(receipt))
    return receipt


def _run_policy_command(args: argparse.Namespace) -> dict:
    if args.command == "inspect":
        return inspect_policy_store(args.store, args.repo)
    if args.command in {"init", "preview"}:
        with open(args.examples, encoding="utf-8") as stream:
            examples = json.load(stream)
        if args.command == "init":
            return init_policy_store(args.store, args.repo, examples, args.max_depth)
        return preview_policy_update(args.store, args.repo, examples, args.reason)
    update = apply_policy_update if args.command == "apply" else rollback_policy_update
    return update(
        args.store,
        args.repo,
        args.receipt,
        args.ack_sha256,
        args.reviewer,
        args.reviewer_kind,
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    for command in ("init", "inspect", "preview", "apply", "rollback"):
        child = sub.add_parser(command)
        child.add_argument("--repo", required=True)
        child.add_argument(
            "--store", required=True, help="absolute directory inside --repo"
        )
        if command in {"init", "preview"}:
            child.add_argument(
                "--examples", required=True, help="reviewed JSON example list"
            )
        if command == "init":
            child.add_argument("--max-depth", type=int, default=3)
        if command == "preview":
            child.add_argument("--reason", required=True)
        if command in {"apply", "rollback"}:
            child.add_argument("--receipt", required=True)
            child.add_argument("--ack-sha256", required=True)
            child.add_argument("--reviewer", required=True)
            child.add_argument(
                "--reviewer-kind",
                choices=("owner", "fixture", "delegate"),
                required=True,
            )
    args = parser.parse_args(argv)
    try:
        result = _run_policy_command(args)
        print(json.dumps(result, sort_keys=True, indent=2))
        return 0
    except (PolicyError, OSError, ValueError, KeyError) as exc:
        print(json.dumps({"status": "refused", "error": str(exc)}, sort_keys=True))
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
