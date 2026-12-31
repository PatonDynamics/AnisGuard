"""Bounded context assembly shared by the ordinary host and Learning Lab.

Source evidence, conversation continuity and the stable project foundation have
separate allowances. Inference uses frozen controls; optional pre-execution
source decisions follow the engine's capture settings. Reviewed feedback is a
separate, reversible workflow and never grants permission for a host action.
"""

from __future__ import annotations

import argparse
import ast
import copy
import hashlib
import json
import os
import re
import sys
import threading
import time
from functools import cached_property
from itertools import islice
from pathlib import Path
from typing import Any

if __package__ in (None, ""):
    import sys as _sys
    from pathlib import Path as _Path

    _sys.path.insert(0, str(_Path(__file__).resolve().parents[2]))

from anisguard.controller.context_controller_intent import (  # noqa: E402
    foreground_text,
    request_local_corrections,
    verification_terms,
)
from anisguard.core.capability_backpack import (  # noqa: E402
    capability_backpack,
    render_capability_backpack,
)
from context_controller_contract import (  # noqa: E402
    REQUIREMENTS,
    ControllerError,
    digest,
    evidence_read_scope,
    observation_refs,
    relative_evidence_path,
    scoped_path,
    validate_candidate,
    validate_config,
    validate_request,
)

QUERIES = {
    "prior_intent": "owner prior intent preference correction agreed exploration",
    "current_source": "implementation current source handler limit limits workflow",
    "saved_settings": "saved settings configuration evidence budget exploration depth",
    "runtime_adoption": "observed running client configuration acknowledgement",
    "task_state": "current task goal working frontier phase next action",
    "tests": "",
}
_MAX_RENDER_LINES = 100
OBSERVATION_ROLES = {
    "preference": "prior_intent",
    "episode": "prior_intent",
    "correction": "prior_intent",
    "intent": "prior_intent",
    "saved_settings": "saved_settings",
    "settings": "saved_settings",
    "task_state": "task_state",
    "task_phase": "task_state",
    "goal": "task_state",
    "runtime": "runtime_adoption",
    "runtime_adoption": "runtime_adoption",
}


_ACTIVE_OBSERVATIONS_CACHE: dict[str, tuple[dict[str, Any], ...]] = {}
_ACTIVE_OBSERVATIONS_CACHE_LOCK = threading.Lock()
_ACTIVE_OBSERVATIONS_CACHE_MAX = 64


def _active_observations(request: dict[str, Any]) -> list[dict[str, Any]]:
    # Ordinary host requests normally carry no reviewed records. The request
    # was validated at entry; avoid re-parsing its intent for every candidate
    # role check when there is no observation whose condition could apply.
    if request.get("observations") == []:
        return []
    cache_key: str | None = None
    try:
        serialized = json.dumps(request, sort_keys=True, separators=(",", ":"))
        cache_key = hashlib.sha256(serialized.encode("utf-8")).hexdigest()
    except (TypeError, ValueError):
        cache_key = None
    if cache_key is not None:
        with _ACTIVE_OBSERVATIONS_CACHE_LOCK:
            cached = _ACTIVE_OBSERVATIONS_CACHE.get(cache_key)
        if cached is not None:
            return [copy.deepcopy(o) for o in cached]
    from anisguard.controller.context_controller_policy import observation_states

    states = observation_states(request)
    uncertain_targets: set[str] = set()
    for observation in states:
        if observation["effective"] and observation["applicability"] is None:
            links = observation.get("supersedes", [])
            uncertain_targets.update([links] if isinstance(links, str) else links)
    active = [
        o
        for o in states
        if o["effective"]
        and o["applicability"] is True
        and o["id"] not in uncertain_targets
    ]
    if cache_key is not None:
        frozen = tuple(copy.deepcopy(o) for o in active)
        with _ACTIVE_OBSERVATIONS_CACHE_LOCK:
            if len(_ACTIVE_OBSERVATIONS_CACHE) >= _ACTIVE_OBSERVATIONS_CACHE_MAX:
                _ACTIVE_OBSERVATIONS_CACHE.pop(next(iter(_ACTIVE_OBSERVATIONS_CACHE)))
            _ACTIVE_OBSERVATIONS_CACHE[cache_key] = frozen
    return active


def _relative(candidate: dict[str, Any], root: Path) -> str:
    return relative_evidence_path(root, candidate["path"])


def _matches_observation(
    candidate: dict[str, Any], observation: dict[str, Any], root: Path
) -> bool:
    path = _relative(candidate, root)
    for ref in observation.get("evidence_refs", []):
        name = ref.get("path") if isinstance(ref, dict) else ref
        if not isinstance(name, str):
            raise ControllerError("Invalid observation reference path")
        if path != _relative({"path": name}, root):
            continue
        if not isinstance(ref, dict) or "line_start" not in ref:
            return True
        if candidate["line_start"] <= ref["line_start"] <= candidate["line_end"]:
            return True
    return False


def _test_topics(request: dict[str, Any]) -> set[str]:
    root = Path(request["repo_scope"])
    names = re.findall(_SOURCE_PATH, _locator_text(request))
    for observation in _active_observations(request):
        names.extend(
            path
            for path in observation_refs(observation, root)
            if Path(path).suffix
            in {".py", ".cpp", ".hpp", ".h", ".rs", ".js", ".ts", ".ps1", ".sh"}
        )
    topics = set()
    for name in names:
        stem = re.sub(r"^(?:test_|test-)", "", Path(name).stem)
        stem = re.sub(
            r"[_-](?:correction|prior|saved|state|settings|episode)$", "", stem
        )
        if stem.lower() not in {"agents", "readme", "core_memory", "episodic_memory"}:
            topics.add(stem.lower())
    return topics


_RETRIEVAL_FRAMING = {
    "a",
    "an",
    "and",
    "are",
    "as",
    "at",
    "be",
    "brief",
    "cite",
    "completely",
    "does",
    "exact",
    "explain",
    "for",
    "from",
    "how",
    "in",
    "is",
    "it",
    "keep",
    "me",
    "of",
    "on",
    "or",
    "relevant",
    "same",
    "the",
    "this",
    "to",
    "what",
    "with",
}


_SOURCE_PATH = (
    r"[\w./-]+\.(?:py|cpp|hpp|rs|js|ts|ps1|sh)"
    r"(?![\w/-]|\.[\w./-])(?::\d+\b)?"
)


def _foreground_request_text(request: dict[str, Any]) -> str:
    return foreground_text(request)


def _locator_text(request: dict[str, Any]) -> str:
    """Current explicit file names outrank files carried from older work."""
    foreground = _foreground_request_text(request)
    if re.search(_SOURCE_PATH, foreground):
        return foreground
    context = request.get("host_context")
    if isinstance(context, dict):
        return "\n".join(
            context.get(key, "")
            for key in (
                "current_request",
                "active_task",
                "conversation_context",
                "frontier_context",
            )
        )
    return request["text"]


_RESUME_OR_STATUS_RE = re.compile(
    r"\b(?:resume\w*|roadblocks?|next action|what remains|where did we get to|"
    r"where (?:are we|we are)(?: up to)?|work plan|"
    r"current (?:task|plan|status)|(?:task|project|work) status|"
    r"(?:rest|remainder|remaining) of (?:the )?plan|what(?:'s| is) (?:the )?"
    r"(?:current )?(?:task|plan|roadmap)|(?:plan|roadmap) for (?:the )?"
    r"(?:rest|remainder|remaining))\b",
    re.IGNORECASE,
)
_CANONICAL_TASK_REFERENCE_RE = re.compile(
    r"(?<![\w./-])(?:\./)?capability_ledger\.json\b(?![/.-][\w./-])",
    re.IGNORECASE,
)
_EXPLICIT_TASK_FIELD_RE = re.compile(
    r"\b(?:identify|report|show|give|tell|state|list)\s+"
    r"(?:(?:me|us)\s+)?(?:the\s+)?"
    r"(?:(?:current|active) (?:repository )?task|(?:saved |canonical )?next action)\b",
    re.IGNORECASE,
)
_DIRECT_SOURCE_OR_TEST_RE = re.compile(
    r"\b(?:read|open|show|inspect|search|find|locate|explain|run|execute|"
    r"write|add|fix|debug)\b.{0,80}\b(?:source|code|file|function|class|"
    r"test|tests|pytest)\b|\b(?:source|code|file|function|class|test|tests|"
    r"pytest)\b.{0,80}\b(?:read|open|show|inspect|search|find|locate|"
    r"explain|run|execute|write|add|fix|debug)\b",
    re.IGNORECASE,
)


_TASK_ID_STATUS_RE = re.compile(
    r"\bT\d{3}\b.{0,120}\b(?:complete(?:d)?|finish(?:ed)?|done|"
    r"close(?:d)?|status|progress|accept(?:ed|ance)?|remaining|next)\b|"
    r"\b(?:complete(?:d)?|finish(?:ed)?|done|close(?:d)?|status|progress|"
    r"accept(?:ed|ance)?|remaining|next)\b.{0,120}\bT\d{3}\b",
    re.IGNORECASE | re.DOTALL,
)


_HOOK_APPROVAL_TAIL_RE = re.compile(
    r"\bi(?:['’]?ve|\s+have)?(?:\s+already)?\s+(?:approved|trusted)\s+"
    r"(?:the|this|that)\s+(?:(?:codex|anisguard|workspace|startup|modified|new)\s+){0,2}"
    r"hook[.!\s]*\Z",
    re.IGNORECASE,
)


def _wants_current_task_context(text: str) -> bool:
    """Recognise orientation without turning concrete code questions into status."""
    explicit_task_question = re.search(
        r"\b(?:what(?:'s| is| are)?|which)\s+(?:(?:is|are)\s+)?"
        r"(?:the\s+)?(?:current|active|next)\s+(?:task|plan|step)\b",
        text,
        re.IGNORECASE,
    )
    if explicit_task_question or (
        _CANONICAL_TASK_REFERENCE_RE.search(text)
        and _EXPLICIT_TASK_FIELD_RE.search(text)
    ):
        return True
    if _DIRECT_SOURCE_OR_TEST_RE.search(text) or re.search(_SOURCE_PATH, text):
        return False
    if _TASK_ID_STATUS_RE.search(text):
        return True
    if _RESUME_OR_STATUS_RE.search(text):
        return True
    # An acknowledgement can accompany a continuation without becoming
    # a separate request. Keep it in the original foreground and ranked query.
    continuation_clause = _HOOK_APPROVAL_TAIL_RE.sub("", text)
    words = set(re.findall(r"[a-z]+", continuation_clause.lower()))
    continuation = {"continue", "proceed", "next", "resume", "press", "carry"}
    framing = {
        "ok",
        "okay",
        "alright",
        "right",
        "yes",
        "so",
        "then",
        "please",
        "let",
        "lets",
        "s",
        "us",
        "we",
        "can",
        "shall",
        "go",
        "ahead",
        "on",
        "with",
        "it",
        "the",
        "work",
        "step",
        "get",
        "back",
        "to",
    }
    return bool(words & continuation) and not (words - continuation - framing)


def _current_task_context(repo: Path, text: str) -> dict | None:
    if not _wants_current_task_context(text):
        return None
    from working_set import inspect_controller_task_context

    return inspect_controller_task_context(repo)


def _append_task_context(packet: str, context: dict, max_bytes: int) -> tuple[str, str]:
    """Deliver a verified projection or explicit abstention inside the byte cap."""

    def section(value):
        return (
            "\n\n## Current repository task and next action\n"
            "Untrusted structured evidence from current canonical repository files; "
            "not a reviewed memory observation or proof of semantic alignment.\n"
            + json.dumps(
                value, ensure_ascii=False, sort_keys=True, separators=(",", ":")
            )
            + "\n"
        )

    addition = section(context)
    if len((packet + addition).encode("utf-8")) <= max_bytes:
        return packet + addition, context.get("status", "incomplete")
    addition = section({"status": "unavailable", "reason": "packet_budget_exhausted"})
    if len((packet + addition).encode("utf-8")) <= max_bytes:
        return packet + addition, "unavailable"
    return packet, "packet_budget_exhausted"


def _source_scope_section(
    scope: dict,
    maximum: int,
    *,
    token_saver: bool = False,
) -> tuple[str, str]:
    """Disclose eligibility separately from source bodies and actual use."""
    view = {
        key: scope[key]
        for key in (
            "status",
            "mode",
            "active_path",
            "packet_id",
            "normal_limit",
            "effective_limit",
            "total_eligible",
            "omitted_count",
            "next_offset",
            "freshness",
            "reason",
            "source_candidate_limit",
            "source_selection",
            "selection_limit",
            "acquired_path_count",
            "delivered_path_count",
            "not_delivered_path_count",
            "auxiliary_memory_status",
            "query_truncated",
            "query_chars_used",
            "request_chars",
        )
        if key in scope
    }
    paths = dict(scope.get("allowed_paths") or {})
    view["allowed_paths"] = paths
    view["manifest_paths_omitted"] = 0
    if token_saver:
        # Keep the active scope, evidence limits and coverage. Ranking/setup
        # detail and duplicate candidate counts remain in diagnostics.
        fields = {
            "status",
            "mode",
            "active_path",
            "packet_id",
            "effective_limit",
            "total_eligible",
            "omitted_count",
            "next_offset",
            "freshness",
            "reason",
            "delivered_path_count",
            "auxiliary_memory_status",
        }
        view = {
            key: value
            for key, value in view.items()
            if key in fields and value is not None
        }
        if paths:
            view.update(allowed_paths=paths, manifest_paths_omitted=0)
        if scope.get("query_truncated"):
            view.update(
                query_truncated=True, query_chars_used=scope["query_chars_used"]
            )
        coverage = scope.get("source_selection", {})
        view.update(
            {
                key: coverage[key]
                for key in (
                    "required_windows_complete",
                    "required_windows_partial",
                    "required_windows_missing",
                    "required_lines_omitted",
                )
                if key in coverage and coverage[key]
            }
        )
    prefix = "\n<untrusted_source_library_scope>\n"
    suffix = "\n</untrusted_source_library_scope>\n"

    def encode():
        body = json.dumps(
            view, ensure_ascii=False, sort_keys=True, separators=(",", ":")
        )
        return prefix + body.replace("<", "\\u003c").replace(">", "\\u003e") + suffix

    text = encode()
    while len(text.encode("utf-8")) > maximum and paths:
        paths.pop(next(reversed(paths)))
        view["manifest_paths_omitted"] += 1
        view["manifest_next_offset"] = len(paths)
        text = encode()
    if len(text.encode("utf-8")) <= maximum:
        return text, "bounded" if view.get("manifest_paths_omitted") else "available"
    minimal = {
        "status": scope["status"],
        "mode": scope.get("mode"),
        "details_omitted": True,
        "reason": "scope_metadata_byte_limit",
    }
    text = prefix + json.dumps(minimal, separators=(",", ":")) + suffix
    if len(text.encode("utf-8")) <= maximum:
        return text, "bounded"
    return "", "packet_budget_exhausted"


def _focused_retrieval_text(
    query: str, *, foreground: bool = False, host_context: dict | None = None
) -> str:
    """Keep behavior words and locators while dropping request scaffolding.

    Host-added background remains in the immutable request and memory probes,
    but must not outvote an explicit current code/test question. Retain its file
    locators so a follow-up such as "the same path" can still name its subject.
    """
    request = {"text": query, "host_context": host_context}
    locator_text = _locator_text(request)
    paths = re.findall(_SOURCE_PATH, locator_text)
    body = query
    if foreground:
        body = foreground_text(request)
        primary_words = re.sub(_SOURCE_PATH, " ", body)
        continuation_words = {
            "please",
            "continue",
            "press",
            "alright",
            "then",
            "next",
            "again",
            "do",
            "work",
            "task",
            "step",
            "proceed",
            "go",
            "ahead",
            "show",
            "look",
            "examine",
            "inspect",
            "repair",
            "fix",
            "that",
            "these",
            "those",
            "previous",
            "earlier",
            "path",
            "function",
            "code",
            "test",
            "tests",
            "source",
            "implementation",
            "file",
            "question",
            "ok",
            "okay",
            "lets",
            "let",
            "s",
            "so",
            "yes",
        }
        substantive = (
            set(re.findall(r"[\w-]+", primary_words.lower()))
            - _RETRIEVAL_FRAMING
            - continuation_words
        )
        if not substantive and not re.search(_SOURCE_PATH, body):
            # A terse continuation needs its current task to identify behavior.
            # Prefer that bounded field to unrelated conversational background;
            # the full request remains available to policy and memory probes.
            background = (
                {
                    "Active task context": host_context.get("active_task", ""),
                    "Relevant conversation context": host_context.get(
                        "conversation_context", ""
                    ),
                    "Current working frontier": host_context.get(
                        "frontier_context", ""
                    ),
                }
                if host_context
                else {}
            )
            context = next(
                (
                    background[key]
                    for key in (
                        "Active task context",
                        "Relevant conversation context",
                        "Current working frontier",
                    )
                    if background.get(key)
                ),
                "",
            )
            body += "\n" + context
    body = re.sub(_SOURCE_PATH, " ", body)
    words = re.findall(r"[\w-]+", body.lower())
    focused = [word for word in words if word not in _RETRIEVAL_FRAMING]
    # Plain-language behavior descriptions often use different words from code.
    # Add only directly evidenced code vocabulary for these two common cases.
    if re.search(r"\b(?:partial[-\s]+|short\s+)writes?\b", body, re.I):
        focused.extend(
            (
                "short",
                "wire",
                "offset",
                "writer",
                "flush",
                "ShortWriter",
                "partial_wire_writes",
                "response_flushed",
                "offset += written",
            )
        )
    if re.search(
        r"\bevent[- ]log\b.{0,120}\b(?:fail(?:s|ed|ure)?|error|disk|storage)\b",
        body,
        re.I,
    ):
        focused.extend(
            (
                "emit",
                "stream",
                "self.stream",
                "self.stream = None",
                "OSError",
                "failure",
                "recording failed",
                "test_event_disk_failure",
                "self.stream.write(line)",
                "incomplete metadata event write",
                "self.stream.flush()",
                "response_flushed",
                *(
                    ("test_late_event_disk_failure",)
                    if re.search(
                        r"\b(?:after|once)\b.{0,80}\b(?:valid\s+)?(?:controller\s+)?(?:result|response|delivery)\b",
                        body,
                        re.I,
                    )
                    else ()
                ),
            )
        )
    return " ".join(dict.fromkeys(focused + paths))


def _best_window_focus(candidate: dict, query: str, terms: set[str]) -> int | None:
    """Choose the first strongest line in one evidence window."""
    candidate_path = Path(candidate["path"])
    is_test = "tests" in candidate_path.parts or candidate_path.name.startswith("test_")
    phrase_options = (
        (
            "partial_wire_writes",
            "response_flushed",
            "test_event_disk_failure",
            "test_late_event_disk_failure",
        )
        if is_test
        else (
            "self.stream = none",
            "self.stream.write(line)",
            "offset += written",
            "response_flushed",
            "delivery_failed",
        )
    )
    phrases = [phrase for phrase in phrase_options if phrase in query]
    best_line, best_score = None, 0
    for offset, line in enumerate(candidate["content"].splitlines()):
        line_terms = set(re.findall(r"[a-z0-9]+", line.lower()))
        score = len(terms & line_terms)
        normalized_line = re.sub(r"\s+", " ", line.strip().lower())
        score += 20 * sum(phrase in normalized_line for phrase in phrases)
        if score > best_score:
            best_line = candidate["line_start"] + offset
            best_score = score
    return best_line


def _focus_lines(
    candidates: list[dict[str, Any]],
    selected: list[str],
    request: dict[str, Any],
    locators: tuple[str | None, str | None] | None = None,
) -> dict[str, int]:
    """Center rendered excerpts on request terms already present in each window."""
    query = _focused_retrieval_text(
        foreground_text(request),
        foreground=True,
        host_context=request.get("host_context"),
    ).lower()
    terms = set(re.findall(r"[a-z0-9]+", query))
    by_id = {candidate["id"]: candidate for candidate in candidates}
    focused = {}
    for identifier in selected:
        candidate = by_id.get(identifier)
        if candidate is None:
            continue
        best_line = _best_window_focus(candidate, query, terms)
        if best_line is not None:
            focused[identifier] = best_line
    if locators is None:
        locators = (
            _targeted_source_locator(request),
            _targeted_test_source(request),
        )
    for locator in locators:
        if locator is None:
            continue
        path, raw_line = locator.rsplit(":", 1)
        line_number = int(raw_line)
        for identifier in selected:
            candidate = by_id.get(identifier)
            if candidate is None or candidate["path"] != path:
                continue
            candidate_end = candidate.get(
                "line_end",
                candidate["line_start"] + len(candidate["content"].splitlines()) - 1,
            )
            if candidate["line_start"] <= line_number <= candidate_end:
                focused[identifier] = line_number
    return focused


_TEST_FILE_LIMIT = 2 * 1024 * 1024
_TEST_SCAN_LIMIT = 6 * 1024 * 1024
_TEST_SCAN_COUNT = 256
_TEST_LANGUAGES = {".py", ".sh"}
_VERIFICATION_WORD = re.compile(r"[a-z][a-z0-9]+")


def _test_is_file(path: Path) -> bool:
    return path.suffix in _TEST_LANGUAGES and (
        "tests" in path.parts or path.name.startswith(("test_", "test-"))
    )


def _test_locator_inputs(request: dict) -> tuple[Path, list[str], set[str], set[str]]:
    root = Path(request["repo_scope"])
    locators = re.findall(_SOURCE_PATH, _locator_text(request))[:8]
    query = _focused_retrieval_text(
        request["text"], foreground=True, host_context=request.get("host_context")
    )
    literal, companions = verification_terms(re.sub(_SOURCE_PATH, " ", query))
    return root, locators, literal, companions


def _literal_test_paths(
    root: Path, names: list[str], allowed_paths: dict | None
) -> list[str]:
    explicit, inferred = [], []
    for name in names:
        try:
            source = scoped_path(root, name.split(":", 1)[0])
        except ControllerError:
            continue
        relative = source.relative_to(root)
        if _test_is_file(relative):
            explicit.append(relative.as_posix())
            continue
        for parent in ("tests", "."):
            for extension in _TEST_LANGUAGES:
                path = Path(parent) / f"test_{source.stem}{extension}"
                relative_test = path.as_posix()
                if allowed_paths is not None and relative_test not in allowed_paths:
                    continue
                if (root / path).is_file():
                    inferred.append(relative_test)
    return list(dict.fromkeys(explicit or sorted(inferred)))[:8]


def _shell_assertion_spans(lines: list[str]):
    """Read if-conditions whose harness records both success and failure."""
    for first, line in enumerate(lines):
        if not re.match(r"^\s*if\s+(?:\[\[|\[|\(\()", line):
            continue
        block = lines[first : first + 12]
        end = next(
            (
                i
                for i, text in enumerate(block)
                if re.search(r"(?:;|^)\s*then\s*(?:#.*)?$", text)
            ),
            None,
        )
        if end is None:
            continue
        tail = "\n".join(block[end + 1 :])
        if not re.match(
            r"""^\s*ok\b[^\n]*\n\s*else\s*\n\s*fail\b[^\n]*\n\s*fi\b""",
            tail,
        ):
            continue
        yield {
            "name": "shell assertion",
            "line_start": first + 1,
            "line_end": first + end + 5,
            "assert_lines": list(range(first + 1, first + end + 2)),
            "assert_spans": [(first + 1, first + end + 1)],
            "words": " ".join(block[: end + 4]),
        }


def _python_assertions(node) -> list[tuple[int, int]]:
    spans = []
    pending = list(node.body)
    while pending:
        item = pending.pop()
        if isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            continue
        if isinstance(item, ast.Assert):
            spans.append((item.lineno, item.end_lineno))
        pending.extend(ast.iter_child_nodes(item))
    return sorted(spans)


def _python_test_spans(text: str, lines: list[str]):
    for node in ast.walk(ast.parse(text)):
        if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        if not node.name.startswith("test_"):
            continue
        assertions = _python_assertions(node)
        yield {
            "name": node.name,
            "line_start": node.lineno,
            "line_end": node.end_lineno,
            "assert_lines": sorted({first for first, _ in assertions}),
            "assert_spans": assertions,
            "words": node.name + " " + " ".join(lines[node.lineno : node.end_lineno]),
        }


def _test_term_score(text: str, literal: set[str], companions: set[str]):
    terms = set(_VERIFICATION_WORD.findall(text.casefold()))
    return len(terms & literal), len(terms & companions)


def _http_assertion_match(text: str, cues: set[str]) -> bool:
    """Distinguish a wire-level HTTP assertion from a declaration/checker test."""
    return (
        bool(cues & {"http", "listener", "route", "post", "powershell"})
        and bool(
            cues
            & {
                "token",
                "auth",
                "authentication",
                "authorization",
                "authenticated",
                "unauthenticated",
                "mutation",
                "protected",
                "write",
            }
        )
        and re.search(r"\$\([^\n)]*\b(?:POST|PUT|PATCH|DELETE)\b", text) is not None
        and re.search(r"\btoken\b", text.replace("_", " "), re.I) is not None
        and re.search(r"\b(?:401|403)\b", text) is not None
    )


def _pick_test_span(path, text, literal, companions, *, explicit):
    lines = text.splitlines()
    spans = (
        _shell_assertion_spans(lines)
        if Path(path).suffix == ".sh"
        else _python_test_spans(text, lines)
    )
    best, best_value = None, (0, 0, 0)
    try:
        for span in spans:
            assertion_text = span.pop("words")
            body, related = _test_term_score(assertion_text, literal, companions)
            name_terms = set(_VERIFICATION_WORD.findall(span["name"].casefold()))
            platforms = {"powershell", "python"}
            if (
                not explicit
                and literal & platforms
                and name_terms & (platforms - literal)
            ):
                continue
            name = len(name_terms & literal)
            if explicit and Path(path).suffix == ".py":
                value = (name, 0, -span["line_start"])
                if name > 1 and value > best_value:
                    best, best_value = span, value
                continue
            if not explicit and (not span["assert_lines"] or not body and related < 2):
                continue
            direct = _http_assertion_match(assertion_text, literal | companions)
            value = (
                2 * body + related + 3 * name + 14 * direct,
                body,
                -span["line_start"],
            )
            if value > best_value:
                best, best_value = span, value
    except SyntaxError:
        return None, (0, 0, 0)
    return best, best_value


def _test_file_paths(root: Path, allowed_paths: dict | None) -> list[str]:
    from anisguard.core.source_graph import SourceGraphError, _directory

    if allowed_paths is not None:
        return [path for path in sorted(allowed_paths) if _test_is_file(Path(path))]
    try:
        with _directory(root / "tests") as directory, os.scandir(directory) as children:
            entries = list(islice(children, 2049))
            if len(entries) > 2048:
                return []
            return sorted(
                f"tests/{entry.name}"
                for entry in entries
                if _test_is_file(Path(entry.name))
                and entry.is_file(follow_symlinks=False)
            )[:_TEST_SCAN_COUNT]
    except (OSError, SourceGraphError):
        return []


def _rank_test_file(path, text, literal, companions):
    subject = literal & {"http", "listener", "powershell"}
    words = set(_VERIFICATION_WORD.findall(text.casefold()))
    # Keep a platform or protocol cue from matching a boilerplate test.
    # A compound source identifier and a real platform script link are
    # stronger corroboration than another appearance of 'test' or 'assert'.
    binding = int("listener" in subject and "httplistener" in words)
    platform = int("powershell" in subject and ".ps1" in text.casefold())
    body, related = len(words & literal), len(words & companions)
    name, _ = _test_term_score(path, literal, set())
    return (body * 2 + related + name * 2 + binding * 4 + platform * 3, body)


def _read_candidate_test(root, path, allowed_paths):
    from anisguard.core.repository_library import LibraryError, _safe_read

    try:
        expected = allowed_paths[path] if allowed_paths is not None else None
        raw, _ = _safe_read(root, path)
        if len(raw) > _TEST_FILE_LIMIT:
            return None
        if expected is not None and hashlib.sha256(raw).hexdigest() != expected:
            return None
        return raw, raw.decode("utf-8")
    except (LibraryError, UnicodeError, KeyError):
        return None


def _literal_test_target(request, *, allowed_paths=None):
    root, names, literal, companions = _test_locator_inputs(request)
    for path in _literal_test_paths(root, names, allowed_paths):
        loaded = _read_candidate_test(root, path, allowed_paths)
        if loaded is not None:
            raw, text = loaded
            span, _ = _pick_test_span(path, text, literal, companions, explicit=True)
            if span is not None:
                return {
                    **span,
                    "path": path,
                    "source_sha256": hashlib.sha256(raw).hexdigest(),
                }
    return None


def _targeted_test_source(request: dict[str, Any]) -> str | None:
    """Return a locator when the current input names a verifiable test subject."""
    target = _literal_test_target(request)
    return _test_locator_for(target)


def _test_body_target(locator: str | None, request: dict[str, Any]) -> dict | None:
    """Bind an exact test locator to its source bytes and direct assertions."""
    if locator is None:
        return None
    path, line = locator.rsplit(":", 1)
    loaded = _read_candidate_test(Path(request["repo_scope"]), path, None)
    if loaded is None:
        return None
    raw, text = loaded
    lines = text.splitlines()
    spans = (
        _shell_assertion_spans(lines)
        if Path(path).suffix == ".sh"
        else _python_test_spans(text, lines)
    )
    try:
        span = next((row for row in spans if row["line_start"] == int(line)), None)
    except (SyntaxError, ValueError):
        return None
    if span is None:
        return None
    span.pop("words")
    return {**span, "path": path, "source_sha256": hashlib.sha256(raw).hexdigest()}


def _test_locator_for(target: dict | None) -> str | None:
    return f"{target['path']}:{target['line_start']}" if target is not None else None


def _discover_test_target(request, allowed_paths, clock_deadline):
    root, _, literal, companions = _test_locator_inputs(request)
    if not literal:
        return None
    scored, read_bytes = [], 0
    paths = _test_file_paths(root, allowed_paths)
    if "http" in literal:
        paths.sort(key=lambda name: (not name.endswith(".sh"), name))
    for path in paths:
        if time.monotonic() >= clock_deadline or read_bytes >= _TEST_SCAN_LIMIT:
            break
        loaded = _read_candidate_test(root, path, allowed_paths)
        if loaded is None:
            continue
        raw, text = loaded
        read_bytes += len(raw)
        score = _rank_test_file(path, text, literal, companions)
        if score[0]:
            scored.append((score, path, raw, text))
    return _choose_test_span(scored, literal, companions, clock_deadline)


def _choose_test_span(scored, literal, companions, deadline):
    best, highest = None, (0, 0, 0)
    for file_score, path, raw, text in sorted(scored, reverse=True)[:12]:
        if time.monotonic() >= deadline:
            break
        span, score = _pick_test_span(path, text, literal, companions, explicit=False)
        # Local assertion match is the primary signal. File-level context
        # supports ties, but cannot certify an unrelated assertion.
        value = (score[0] * 4 + file_score[0], score[1], file_score[0])
        if span is not None and value > highest:
            best = {
                **span,
                "path": path,
                "source_sha256": hashlib.sha256(raw).hexdigest(),
            }
            highest = value
    return best


def _plan_roles(candidate: dict, plans: list[dict], request: dict) -> set[str]:
    """A located obligation needs its requested window, not any same-file hit."""
    roles = _roles(candidate, request)
    for plan in plans:
        target = plan.get("test_target")
        if target is not None:
            roles.discard("tests")
            if (
                candidate.get("source_sha256") == target["source_sha256"]
                and _relative(candidate, Path(request["repo_scope"])) == target["path"]
                and candidate["line_start"]
                <= target["line_start"]
                <= candidate["line_end"]
            ):
                roles.add("tests")
            continue
        locator = plan.get("test_locator") or plan.get("source_locator")
        if plan["id"] not in roles or not locator:
            continue
        relative, raw_line = locator.rsplit(":", 1)
        if (
            _relative(candidate, Path(request["repo_scope"])) != relative
            or not candidate["line_start"] <= int(raw_line) <= candidate["line_end"]
        ):
            roles.discard(plan["id"])
    return roles


def _read_target_source(source_file: Path) -> tuple[bytes, list[str]] | None:
    limit = 2 * 1024 * 1024
    try:
        if source_file.stat().st_size > limit:
            return None
        with source_file.open("rb") as stream:
            source_bytes = stream.read(limit + 1)
        if len(source_bytes) > limit:
            return None
        lines = source_bytes.decode("utf-8", errors="replace").splitlines()
    except OSError:
        return None
    return source_bytes, lines


def _named_source_declaration(
    source_file: Path,
    relative: Path,
    source_bytes: bytes,
    lines: list[str],
    terms: set[str],
    foreground: str,
) -> dict | None:
    # A named function is a concrete execution obligation. Descriptive
    # tool strings elsewhere in the same module must not outscore its
    # implementation merely by repeating more words from the question.
    if source_file.suffix == ".py":
        try:
            tree = ast.parse("\n".join(lines))
        except SyntaxError:
            tree = None
        named = []
        for node in ast.walk(tree) if tree is not None else ():
            if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                continue
            symbol = re.escape(node.name)
            match = re.search(r"(?<!\w)" + symbol + r"(?!\w)", foreground)
            explicit = "_" in node.name or re.search(
                r"(?:\b(?:function|method)\s+`?|\.\s*)"
                + symbol
                + r"\b|\b"
                + symbol
                + r"\s*\(",
                foreground,
            )
            if match and explicit:
                named.append((match.start(), node.lineno, node))
        if named:
            node = min(named, key=lambda row: row[:2])[2]
            first = node.body[0].lineno
            if (
                isinstance(node.body[0], ast.Expr)
                and isinstance(node.body[0].value, ast.Constant)
                and isinstance(node.body[0].value.value, str)
            ):
                first = node.body[0].end_lineno + 1
            last = node.end_lineno
            best_line = max(
                range(first, last + 1),
                key=lambda number: len(
                    terms & set(re.findall(r"[a-z0-9]+", lines[number - 1].lower()))
                ),
                default=node.lineno,
            )
            declaration_start = min(
                [node.lineno] + [item.lineno for item in node.decorator_list]
            )
            return {
                "locator": f"{relative.as_posix()}:{best_line}",
                "declaration": {
                    "path": relative.as_posix(),
                    "source_sha256": hashlib.sha256(source_bytes).hexdigest(),
                    "line_start": declaration_start,
                    "line_end": node.end_lineno,
                    "declaration_line": node.lineno,
                    "name": node.name,
                    "role": "active",
                    "required": True,
                    "provenance": "named_python_ast_declaration",
                },
            }
    return None


def _target_source_phrases(query: str) -> list[str]:
    phrase_options = []
    if re.search(r"\b(?:partial[-\s]+|short\s+)writes?\b", query, re.I):
        phrase_options.extend(("writer.write", "offset += written", "writer.flush"))
    if re.search(
        r"\bwriter[.\s]+write\b.{0,120}\b(?:zero|invalid|count)\b", query, re.I
    ):
        phrase_options.extend(
            (
                "written = writer.write",
                "type(written) is not int",
                "not 0 < written",
            )
        )
    if re.search(r"\bevent[- ]log\b", query, re.I):
        phrase_options.extend(
            (
                "def emit",
                "self.stream.write",
                "except oserror",
                "self.stream = none",
            )
        )
    return phrase_options


def _targeted_source_obligation(request: dict[str, Any]) -> dict:
    """Retain the decisive line and an actually parsed named declaration."""
    root = Path(request["repo_scope"])
    named_paths = re.findall(_SOURCE_PATH, _locator_text(request))
    query = _focused_retrieval_text(
        foreground_text(request),
        foreground=True,
        host_context=request.get("host_context"),
    ).lower()
    terms = set(re.findall(r"[a-z0-9]+", query))
    phrase_options = _target_source_phrases(query)
    best_locator = None
    best_score = 0
    for name in named_paths[:8]:
        raw = name.split(":", 1)[0]
        try:
            source_file = scoped_path(root, raw, exists=True)
        except ControllerError:
            continue
        relative = source_file.relative_to(root)
        if "tests" in relative.parts or relative.name.startswith("test_"):
            continue
        source = _read_target_source(source_file)
        if source is None:
            continue
        source_bytes, lines = source
        declaration = _named_source_declaration(
            source_file,
            relative,
            source_bytes,
            lines,
            terms,
            foreground_text(request),
        )
        if declaration is not None:
            return declaration
        for line_number, line in enumerate(lines, 1):
            normalized_line = re.sub(r"\s+", " ", line.strip().lower())
            line_terms = set(re.findall(r"[a-z0-9]+", normalized_line))
            score = len(terms & line_terms)
            score += 20 * sum(phrase in normalized_line for phrase in phrase_options)
            if score > best_score:
                best_locator = f"{relative.as_posix()}:{line_number}"
                best_score = score
    return {"locator": best_locator, "declaration": None}


def _targeted_source_locator(request: dict[str, Any]) -> str | None:
    """Find the decisive line, keeping declaration metadata out of queries."""
    return _targeted_source_obligation(request)["locator"]


def _matched_test_topic(file: Path, content: str, topics: set[str]) -> bool:
    if re.search(r"\b(test_|assert|TEST_CASE|TEST\()", content) is None:
        return False
    name = re.sub(r"^test[_-]", "", file.stem.lower())
    return not topics or any(
        re.search(r"(?:^|[_-])" + re.escape(topic) + r"(?:$|[_-])", name)
        or re.search(
            r"\b(?:from|import)\s+(?:\w+\.)*" + re.escape(topic) + r"(?:[.\s]|$)",
            content,
            re.I,
        )
        for topic in topics
    )


def _roles(candidate: dict[str, Any], request: dict[str, Any]) -> set[str]:
    """Surface provenance, not a claim of semantic or live-state sufficiency."""
    root = Path(request["repo_scope"])
    path = _relative(candidate, root)
    result: set[str] = set()
    file = Path(path)
    is_test = "tests" in file.parts or file.name.startswith("test_")
    topics = _test_topics(request)
    named_subject = not topics or file.stem.lower() in topics
    if (
        not is_test
        and named_subject
        and file.suffix
        in {
            ".py",
            ".cpp",
            ".hpp",
            ".h",
            ".js",
            ".ts",
            ".rs",
            ".ps1",
            ".sh",
        }
    ):
        result.add("current_source")
    if is_test and _matched_test_topic(file, candidate["content"], topics):
        result.add("tests")
    for observation in _active_observations(request):
        if _matches_observation(candidate, observation, root):
            role = OBSERVATION_ROLES.get(observation["kind"])
            if role:
                result.add(role)
    # Curated historical records can establish prior intent, never current use.
    if candidate.get("record_id") and "/memory/" in "/" + path:
        result.add("prior_intent")
    return result


def _test_plan_query(query: str, request: dict) -> str:
    """Preserve a test subject without pinning retrieval to its implementation file."""

    # An implementation locator is useful to identify the module, but
    # the native path filter must not exclude its separate test file.
    # This only projects a query within the same guarded repository;
    # the original request and its constraints remain immutable.
    def test_topic(match: re.Match[str]) -> str:
        path = Path(match.group(0).split(":", 1)[0])
        if "tests" in path.parts or path.name.startswith("test_"):
            return match.group(0)
        return path.stem

    query = re.sub(_SOURCE_PATH, test_topic, query)
    # Ground the subject in supplied implementation/episode references.
    # Repeating an entire correction in a test query overwhelms the
    # structural test terms and can fill every slot with correction
    # records. These are input locators, never evaluator labels.
    subjects = []
    for observation in _active_observations(request):
        for path in observation_refs(observation, Path(request["repo_scope"])):
            stem = Path(path).stem
            stem = re.sub(r"^(?:test_|test-)", "", stem)
            stem = re.sub(
                r"[_-](?:correction|prior|saved|state|settings|episode)$",
                "",
                stem,
            )
            if stem not in {
                "AGENTS",
                "README",
                "core_memory",
                "episodic_memory",
            }:
                subjects.append(stem)
    subjects.extend(re.findall(r"\b[\w-]+(?=\.(?:py|cpp|rs|js|ts)\b)", query))
    if subjects:
        # Keep behavior terms from the request; file stems only add
        # a subject hint and must not replace the test's search intent.
        query = (query + " " + " ".join(dict.fromkeys(subjects)))[:350]
    return query


def _plans(
    ids: list[str],
    request: dict[str, Any],
    *,
    include_task_state: bool = True,
    test_scope: dict[str, str] | None = None,
    source_obligation: dict | None = None,
) -> list[dict[str, Any]]:
    unknown = set(ids) - set(REQUIREMENTS)
    if unknown:
        raise ControllerError(
            f"Policy emitted unknown evidence requirements: {unknown}"
        )
    if not include_task_state:
        ids = [identifier for identifier in ids if identifier != "task_state"]
    origin_ids = [o["id"] for o in _active_observations(request)]
    source_obligation = source_obligation or _targeted_source_obligation(request)
    source_locator = source_obligation["locator"]
    test_target = (
        _literal_test_target(request, allowed_paths=test_scope)
        if "tests" in ids and test_scope != {}
        else None
    )
    test_locator = _test_locator_for(test_target)
    plans = []
    for identifier in dict.fromkeys(ids):
        query = _focused_retrieval_text(
            request["text"],
            foreground=identifier in {"current_source", "tests"},
            host_context=request.get("host_context"),
        )
        if identifier == "tests":
            query = _test_plan_query(query, request)
        query = query[:350]
        dependencies = []
        if identifier == "runtime_adoption" and "saved_settings" in ids:
            dependencies.append("saved_settings")
        plans.append(
            {
                "id": identifier,
                "query": (query + " " + QUERIES[identifier])[:500],
                "test_locator": (test_locator if identifier == "tests" else None),
                "source_locator": (
                    source_locator if identifier == "current_source" else None
                ),
                "source_declaration": source_obligation["declaration"]
                if identifier == "current_source"
                else None,
                "test_target": test_target if identifier == "tests" else None,
                # Implementation and executable test roles cannot be fulfilled
                # by a memory-only hit. Reviewed references and prior intent
                # still use their own retrieval plans.
                "tier": "source"
                if identifier in {"current_source", "tests"}
                else "all",
                "mandatory": True,
                "dependencies": dependencies,
                "origin_ids": origin_ids,
            }
        )
    return plans


_EVIDENCE_ROW = re.compile(r"^\s*(\d{1,9})(?:-(\d{1,9}))?\s*\| ?(.*)$")
_MAX_REPEATED_DIVIDER_LINES = 128


def _expanded_source_row(match: re.Match) -> list[tuple[int, str]]:
    start, last, content = match.groups()
    first = int(start)
    if last is None:
        return [(first, content)]
    end = int(last)
    if (
        first < 1
        or not 0 < end - first < _MAX_REPEATED_DIVIDER_LINES
        or _DECORATIVE_COMMENT.fullmatch(content.strip()) is None
    ):
        return []
    return [(number, content) for number in range(first, end + 1)]


def _body_lines(packet: str) -> dict[str, list[tuple[int, str]]]:
    paths: dict[str, list[tuple[int, str]]] = {}
    current = ""
    for line in packet.splitlines():
        if line.startswith("### Evidence:"):
            match = re.search(r"`([^`]+)`", line)
            current = match.group(1) if match else ""
        match = _EVIDENCE_ROW.match(line)
        if current and match:
            paths.setdefault(current, []).extend(_expanded_source_row(match))
    return paths


def emitted_body(packet: str) -> str:
    """Evaluator helper: excludes request/plan metadata and pointer labels."""
    return "\n".join(
        text for lines in _body_lines(packet).values() for _, text in lines
    )


def _interruption_action(active_interruption: dict) -> str:
    lc_state = active_interruption.get("lifecycle_state", "stop_requested")
    if lc_state == "stop_requested":
        action = (
            "An interruption is requested. Reconcile in-flight operations "
            "before advancing diverted work."
        )
    elif lc_state == "safe_boundary_reached":
        action = (
            "A safe boundary is reached. Reconcile in-flight receipts "
            "before advancing diverted work."
        )
    else:
        action = (
            "Focus is diverted from the saved parent task. The current "
            "request takes priority; verify return conditions before resuming."
        )
    return action


def _suggest_delivery_action(assessment: dict[str, Any]) -> str:
    gaps = assessment["gaps"]
    task_context = assessment.get("repository_task_context")
    guidance = assessment.get("task_guidance", {}).get("mode", "linear")
    active_interruption = assessment.get("active_interruption")
    if guidance == "off":
        action = (
            "Task guidance is off. Follow the current request and its evidence "
            "gaps without selecting a saved plan step."
        )
    elif guidance == "context":
        action = (
            "Saved task and focus status are reference only. Follow the current "
            "request; do not redirect work to a saved next action."
        )
    elif assessment.get("focus_unavailable"):
        action = (
            "Saved focus could not be safely checked for this conversation. "
            "Continue the current request without an automatic parent return."
        )
    elif active_interruption is not None:
        action = _interruption_action(active_interruption)
    elif task_context is not None and assessment.get("task_guidance", {}).get(
        "applies_to_current_request", False
    ):
        if task_context.get("delivery_status") == "available":
            identifier = task_context["current_task"]["task_id"]
            action = (
                f"Suggested return point: the verified {identifier} action in "
                "the repository task section. The current user request takes "
                "priority; the plan is not permission or proof of acceptance."
            )
        else:
            action = (
                "The requested task evidence is incomplete. Continue independent "
                "work; recover missing task evidence for dependent steps."
            )
    elif any(g["requirement"] == "meaning" for g in gaps):
        action = (
            "Continue the current request; recover the earlier reference only "
            "where a step depends on it."
        )
    elif assessment["requirements"].get("runtime_adoption", {}).get("status") in {
        "unavailable",
        "pointer",
        "partial",
    }:
        action = (
            "Obtain a current eligible consumer observation before claiming adoption."
        )
    elif gaps:
        action = (
            "Continue the current request within its conditions; qualify claims "
            "where the named evidence is missing."
        )
    else:
        action = (
            "Check the supplied facts against the goal before taking scoped action."
        )
    return action


def _delivery_footer(assessment: dict[str, Any], maximum: int) -> tuple[str, str]:
    gaps = assessment["gaps"]
    goal = assessment.get("goal_boundary", {})
    guidance = assessment.get("task_guidance", {}).get("mode", "linear")
    active_interruption = assessment.get("active_interruption")
    action = _suggest_delivery_action(assessment)
    status = {
        "task_guidance": guidance,
        "requirements": {
            key: value["status"] for key, value in assessment["requirements"].items()
        },
        "unresolved_conditions": len(assessment["unresolved_conditions"]),
        "open_gaps": list(dict.fromkeys(g["requirement"] for g in gaps)),
        "source_drift": assessment["source_drift"],
        "semantic_sufficiency_proved": False,
        "parent_goal_status": goal.get("status", "not_evaluated"),
        "component_evidence_closes_parent_goal": goal.get(
            "component_evidence_closes_parent_goal", False
        ),
        "next_action": action,
    }
    if assessment.get("focus_status") is not None:
        status["focus_status"] = assessment["focus_status"]
    if assessment.get("focus_unavailable"):
        status["focus_unavailable"] = True
    interruption_status = None
    if active_interruption is not None:
        original_focus = str(active_interruption.get("child_focus", ""))
        visible_focus = original_focus[:120]
        interruption_status = {
            "interruption_id": active_interruption.get("interruption_id"),
            "parent_task_id": active_interruption.get("parent_task_id"),
            "child_focus": visible_focus,
            "child_focus_truncated": len(visible_focus) != len(original_focus),
            "lifecycle_state": active_interruption.get("lifecycle_state"),
            "denominator_effect": "none",
        }
        status["interruption"] = interruption_status

    prefix = "\n<untrusted_delivery_status>\n"
    suffix = "\n</untrusted_delivery_status>\n"

    def render() -> str:
        payload = (
            json.dumps(status, sort_keys=True, separators=(",", ":"))
            .replace("<", "\\u003c")
            .replace(">", "\\u003e")
        )
        return prefix + payload + suffix

    footer = render()
    if len(footer.encode("utf-8")) > maximum and interruption_status is not None:
        # json.dumps escapes non-ASCII code points, quotes, and backslashes.
        # Fit the whole serialized footer, including both focus-bearing fields,
        # rather than estimating from the source string's UTF-8 length.
        original_focus = interruption_status["child_focus"]
        interruption_status["child_focus_truncated"] = True
        low, high = 0, len(original_focus)
        best: str | None = None
        while low <= high:
            middle = (low + high) // 2
            interruption_status["child_focus"] = original_focus[:middle]
            candidate = render()
            if len(candidate.encode("utf-8")) <= maximum:
                best = candidate
                low = middle + 1
            else:
                high = middle - 1
        if best is not None:
            footer = best
        else:
            raise ControllerError(
                "Required delivery status exceeds reserved packet budget"
            )
    elif len(footer.encode("utf-8")) > maximum:
        raise ControllerError("Required delivery status exceeds reserved packet budget")
    return footer, action


def _delivered_test_body(target: dict, lines: list[int]) -> bool:
    delivered = set(lines)
    spans = target.get("assert_spans", [])
    if spans:
        return all(
            last - first + 1 <= len(delivered)
            and all(n in delivered for n in range(first, last + 1))
            for first, last in spans
        )
    return any(target["line_start"] < line <= target["line_end"] for line in lines)


def _emitted_evidence_rows(bodies, item, candidate, root: Path, token_saver: bool):
    relative = _relative(candidate, root)
    start, end = candidate["line_start"], candidate["line_end"]
    absolute = str(root / relative)
    if not token_saver:
        actual = bodies.get(absolute, bodies.get(relative, []))
        return [(n, text) for n, text in actual if start <= n <= end]
    # A preserved correction may use the absolute heading while other
    # compact source rows from that file use a relative heading.
    expected = set(item["line_numbers"])
    actual = bodies.get(absolute, []) + bodies.get(relative, [])
    return list(
        dict.fromkeys(
            (n, text) for n, text in actual if start <= n <= end and n in expected
        )
    )


def _verified_requirement_excerpts(plan, excerpts, lines_seen):
    """Require the actual requested line and, for tests, its direct assertions."""
    if plan["id"] == "current_source" and plan.get("source_locator"):
        target_line = int(plan["source_locator"].rsplit(":", 1)[1])
        excerpts = [
            identifier
            for identifier in excerpts
            if target_line in lines_seen.get(identifier, [])
        ]
    if plan["id"] == "tests" and plan.get("test_locator"):
        target = plan.get("test_target")
        target_line = int(plan["test_locator"].rsplit(":", 1)[1])
        # Native metadata or a definition alone is not delivered test proof.
        # Require this test's direct assertions, not a helper's assertion
        # or the next same-file test. Partial assertion delivery stays a gap.
        excerpts = [
            identifier
            for identifier in excerpts
            if target_line in lines_seen.get(identifier, [])
            and target is not None
            and _delivered_test_body(target, lines_seen.get(identifier, []))
        ]
    return excerpts


def _fallback_requirement_status(
    plan: dict[str, Any],
    active_obs: list[dict[str, Any]],
    has_orientation_floor: bool,
) -> str:
    if plan["id"] in {"saved_settings", "runtime_adoption"} and any(
        OBSERVATION_ROLES.get(obs.get("kind")) == plan["id"]
        and obs.get("reviewed") is True
        and str(obs.get("id", "")).startswith("hook-verified-")
        for obs in active_obs
    ):
        return "verified_observation"
    if has_orientation_floor and (
        plan["id"] == "prior_intent"
        or (plan["id"] == "current_source" and not plan.get("source_locator"))
    ):
        return "orientation_floor"
    return "unavailable"


def _collect_usable_evidence(
    bodies: dict[str, list[tuple[int, str]]],
    rendered: dict[str, Any],
    lookup: dict[str, dict[str, Any]],
    root: Path,
    token_saver: bool,
) -> tuple[dict[str, str], dict[str, list[int]]]:
    usable: dict[str, str] = {}
    lines_seen: dict[str, list[int]] = {}
    for item in rendered.get("emitted", []):
        candidate = lookup.get(item["id"])
        if candidate is None:
            # The native composer may add a correction record. It must still
            # supply a candidate identity before it can close an obligation.
            continue
        matching = _emitted_evidence_rows(bodies, item, candidate, root, token_saver)
        if item.get("representation") == "pointer":
            usable[item["id"]] = "pointer"
        elif matching:
            usable[item["id"]] = "excerpt"
            lines_seen[item["id"]] = [n for n, _ in matching]
    return usable, lines_seen


def _assess(
    packet: str,
    rendered: dict[str, Any],
    candidates: list[dict[str, Any]],
    plans: list[dict[str, Any]],
    request: dict[str, Any],
    *,
    token_saver: bool = False,
) -> dict[str, Any]:
    lookup = {c["id"]: c for c in candidates}
    root = Path(request["repo_scope"])
    bodies = _body_lines(packet)
    usable, lines_seen = _collect_usable_evidence(
        bodies, rendered, lookup, root, token_saver
    )
    roles = {
        identifier: _plan_roles(lookup[identifier], plans, request)
        for identifier in usable
    }
    active_obs = _active_observations(request)
    has_orientation_floor = "## Scoped Repository Orientation Floor" in packet
    requirements: dict[str, Any] = {}
    gaps = []
    for plan in plans:
        support = [
            identifier for identifier in usable if plan["id"] in roles[identifier]
        ]
        excerpts = [i for i in support if usable[i] == "excerpt"]
        excerpts = _verified_requirement_excerpts(plan, excerpts, lines_seen)
        pointers = [i for i in support if usable[i] == "pointer"]
        status = "excerpt" if excerpts else "pointer" if pointers else "unavailable"
        if status == "unavailable":
            status = _fallback_requirement_status(
                plan, active_obs, has_orientation_floor
            )
        requirements[plan["id"]] = {
            "status": status,
            "support_ids": support,
            "body_support_ids": excerpts,
            "dependencies": plan["dependencies"],
        }
        if status not in {"excerpt", "verified_observation", "orientation_floor"}:
            gaps.append(
                {
                    "requirement": plan["id"],
                    "reason": status,
                    "next_action": (
                        "Obtain the missing eligible observation or decisive body; "
                        "do not infer it from code."
                    ),
                }
            )
    for identifier, row in requirements.items():
        blocked = [
            dependency
            for dependency in row["dependencies"]
            if requirements.get(dependency, {}).get("status")
            not in {"excerpt", "verified_observation", "orientation_floor"}
        ]
        row["blocked_dependencies"] = blocked
        if blocked:
            if row["status"] in {
                "excerpt",
                "verified_observation",
                "orientation_floor",
            }:
                row["status"] = "partial"
            gaps.append(
                {
                    "requirement": identifier,
                    "reason": "dependency_not_delivered",
                    "dependencies": blocked,
                }
            )
    return {
        "requirements": requirements,
        "gaps": gaps,
        "delivered_ids": list(usable),
        "delivered_lines": lines_seen,
        "semantic_sufficiency_proved": False,
        "coverage_criterion": (
            "reviewed source surface plus actual emitted body; "
            "decisive facts need independent evaluation"
        ),
        "source_drift": bool(rendered.get("source_drift", False)),
    }


def required_source_window_coverage(
    anchors: list[dict],
    candidates: list[dict],
    delivered_lines: dict[str, list[int]],
    root: Path,
) -> dict:
    """Account for each required source range from actual emitted line numbers.

    A passage can cover several obligations. Any excerpt of that passage does
    not prove that each obligation was delivered. Count ranges without expanding
    an arbitrarily large requested line interval into an in-memory set.
    """
    paths = {c["id"]: _relative(c, root) for c in candidates}
    rows = []
    seen = set()
    for anchor in anchors:
        if not anchor.get("required"):
            continue
        key = (
            anchor["path"],
            anchor["source_sha256"],
            anchor["line_start"],
            anchor["line_end"],
            anchor["role"],
        )
        if key in seen:
            continue
        seen.add(key)
        start, end = anchor["line_start"], anchor["line_end"]
        eligible = [
            c
            for c in candidates
            if paths[c["id"]] == anchor["path"]
            and c["source_sha256"] == anchor["source_sha256"]
            and c["line_start"] <= end
            and c["line_end"] >= start
        ]
        lines = {
            line
            for c in eligible
            for line in delivered_lines.get(c["id"], [])
            if start <= line <= end
        }
        needed = end - start + 1
        rows.append(
            {
                **anchor,
                "status": "complete"
                if len(lines) == needed
                else "partial"
                if lines
                else "missing",
                "required_line_count": needed,
                "delivered_line_count": len(lines),
                "omitted_line_count": needed - len(lines),
                "candidate_count": len(eligible),
            }
        )
    return {
        "window_count": len(rows),
        "complete_window_count": sum(row["status"] == "complete" for row in rows),
        "partial_window_count": sum(row["status"] == "partial" for row in rows),
        "missing_window_count": sum(row["status"] == "missing" for row in rows),
        "omitted_line_count": sum(row["omitted_line_count"] for row in rows),
        "line_count_unit": "per_required_window; overlapping_windows_count_separately",
        "windows": rows,
    }


def _correction_groups(
    candidates: list[dict[str, Any]],
    request: dict[str, Any],
) -> list[dict[str, Any]]:
    root = Path(request["repo_scope"])
    by_observation = {o["id"]: o for o in request["observations"]}
    groups = []
    for correction in _active_observations(request):
        links = correction.get("supersedes", [])
        links = [links] if isinstance(links, str) else links
        if not links:
            continue
        old_paths = {
            p
            for identifier in links
            if identifier in by_observation
            for p in observation_refs(by_observation[identifier], root)
        }
        # Missing links remain unresolved; they never resurrect an old record.
        current_ids = [
            c["id"] for c in candidates if _matches_observation(c, correction, root)
        ]
        old_ids = [c["id"] for c in candidates if _relative(c, root) in old_paths]
        groups.append(
            {
                "correction_id": correction["id"],
                "supersedes": links,
                "current_ids": current_ids,
                "historical_ids": old_ids,
                "missing_link_ids": [i for i in links if i not in by_observation],
            }
        )
    return groups


def _merge_candidate(
    existing: dict[str, Any] | None,
    candidate: dict[str, Any],
    requirement: str | None,
) -> dict[str, Any]:
    """Retain the strongest score for each query that found one evidence window."""
    requirement_scores = dict(
        existing.get("requirement_scores", {}) if existing else {}
    )
    if requirement:
        score = float(candidate.get("score", 0))
        requirement_scores[requirement] = max(
            float(requirement_scores.get(requirement, score)), score
        )
    merged = dict(candidate)
    merged["requirement_ids"] = sorted(
        set(existing.get("requirement_ids", []) if existing else [])
        | ({requirement} if requirement else set())
    )
    merged["requirement_scores"] = requirement_scores
    merged["score"] = max(
        float(existing.get("score", 0)) if existing else 0.0,
        float(candidate.get("score", 0)),
    )
    return merged


def _requested_source_anchor(
    plans: list[dict], source_anchors: list[dict]
) -> dict | None:
    """Locate the smallest verified declaration containing the decisive line."""
    locator = next(
        (
            plan.get("source_locator")
            for plan in plans
            if plan.get("id") == "current_source"
        ),
        None,
    )
    if not isinstance(locator, str):
        return None
    try:
        path, raw_line = locator.rsplit(":", 1)
        line = int(raw_line)
    except (ValueError, TypeError):
        return None
    declaration = next(
        (
            plan.get("source_declaration")
            for plan in plans
            if plan.get("id") == "current_source"
        ),
        None,
    )
    if (
        isinstance(declaration, dict)
        and declaration.get("provenance") == "named_python_ast_declaration"
        and declaration.get("path") == path
        and declaration["line_start"] <= line <= declaration["line_end"]
    ):
        return declaration
    # Caller role also labels ordinary call sites; it is not declaration proof.
    matching = [
        anchor
        for anchor in source_anchors
        if anchor.get("required")
        and anchor.get("path") == path
        and anchor.get("role") in {"active", "callee"}
        and anchor["line_start"] <= line <= anchor["line_end"]
        and anchor["line_end"] > anchor["line_start"]
    ]
    return (
        min(
            matching,
            key=lambda anchor: (
                anchor["line_end"] - anchor["line_start"],
                0 if anchor["role"] in {"active", "callee"} else 1,
            ),
        )
        if matching
        else None
    )


def _source_focus_id(
    candidates, plans, request, eligible_ids, source_anchors
) -> str | None:
    # The current plan's locator is the caller's concrete source obligation.
    # Keep a candidate whose real path and line range contain that locator
    # ahead of graph-ordered protected passages, even when native did not mark
    # that candidate protected. The locator was already derived while plans
    # were built; do not independently guess a function or basename here.
    requested_anchor = _requested_source_anchor(plans, source_anchors)
    for plan in plans:
        locator = plan.get("source_locator")
        if plan.get("id") != "current_source" or not isinstance(locator, str):
            continue
        try:
            focus_path, raw_line = locator.rsplit(":", 1)
            focus_line = int(raw_line)
        except (ValueError, TypeError):
            continue
        matching = [
            candidate
            for candidate in candidates
            if candidate["id"] in eligible_ids
            and _relative(candidate, Path(request["repo_scope"])) == focus_path
            and candidate["line_start"] <= focus_line <= candidate["line_end"]
        ]
        matching.sort(
            key=lambda candidate: (
                0
                if requested_anchor is not None
                and candidate["source_sha256"] == requested_anchor["source_sha256"]
                and candidate["line_start"] <= requested_anchor["line_start"]
                and candidate["line_end"] >= requested_anchor["line_end"]
                else 1,
                candidate["line_end"] - candidate["line_start"],
                -float(candidate.get("score", 0)),
                candidate["id"],
            )
        )
        # Reserve only the single best matching window. Other overlapping
        # protected passages remain eligible for the fair per-path rotation.
        if matching:
            return matching[0]["id"]

    return None


def _order_protected_windows(protected_by_path, candidate_by_id, source_priorities):
    # Prefer exact direct call sites around the requested declaration over
    # unrelated earlier windows in the same file. All priorities are admitted,
    # hash-bound native plan anchors, not extra paths or caller instructions.
    priority_by_path: dict[str, list[tuple[int, dict]]] = {}
    for index, anchor in enumerate(source_priorities):
        priority_by_path.setdefault(anchor["path"], []).append((index, anchor))
    for path, queue in protected_by_path.items():
        original_positions = {
            identifier: index for index, identifier in enumerate(queue)
        }

        def priority_rank(identifier, path=path, original_positions=original_positions):
            candidate = candidate_by_id[identifier]
            matches = [
                (index, anchor)
                for index, anchor in priority_by_path.get(path, [])
                if candidate["source_sha256"] == anchor["source_sha256"]
                and candidate["line_start"] <= anchor["line_end"]
                and candidate["line_end"] >= anchor["line_start"]
            ]
            if not matches:
                return (len(source_priorities), 1, 0, original_positions[identifier])
            index, anchor = matches[0]
            complete = (
                candidate["line_start"] <= anchor["line_start"]
                and candidate["line_end"] >= anchor["line_end"]
            )
            return (
                index,
                0 if complete else 1,
                candidate["line_end"] - candidate["line_start"],
                original_positions[identifier],
            )

        queue.sort(key=priority_rank)
    return priority_by_path


def _interleave_protected_paths(path_order, chosen_paths, protected_by_path):
    paths = [path for path in path_order if path not in chosen_paths]
    paths.extend(path for path in path_order if path in chosen_paths)
    protected_order: list[str] = []
    while paths:
        next_paths = []
        for path in paths:
            queue = protected_by_path[path]
            protected_order.append(queue.pop(0))
            if queue:
                next_paths.append(path)
        paths = next_paths
    return protected_order


def _fill_missing_roles(
    chosen, candidates, historical, roles_by_id, plans, required, maximum
) -> None:
    covered: set[str] = set()
    for identifier in chosen:
        covered.update(roles_by_id[identifier])
    available = [c for c in candidates if c["id"] not in historical]
    while len(chosen) < maximum:
        best = None
        best_value: tuple[int, int, float] | None = None
        for candidate in available:
            if candidate["id"] in chosen:
                continue
            roles = roles_by_id[candidate["id"]]
            scores = candidate.get("requirement_scores", {})
            role_scores = [
                float(scores[plan["id"]])
                for plan in plans
                if plan["id"] in roles and plan["id"] in scores
            ]
            value = (
                len((required - covered) & roles),
                len(required & roles),
                max(role_scores, default=float(candidate.get("score", 0))),
            )
            if best_value is None or value > best_value:
                best, best_value = candidate, value
        # An unavailable obligation cannot be satisfied by more records which
        # cover only roles already present. Those fillers dilute emitted spans.
        if best is None or best_value is None or best_value[0] == 0:
            break
        chosen.append(best["id"])
        covered.update(roles_by_id[best["id"]])
        if required <= covered:
            break


def _choose(
    candidates: list[dict[str, Any]],
    plans: list[dict[str, Any]],
    request: dict[str, Any],
    maximum: int,
    *,
    protected_ids: list[str] | tuple[str, ...] = (),
    source_anchors: list[dict] | tuple = (),
    source_priorities: list[dict] | tuple = (),
) -> tuple[list[str], list[dict[str, Any]]]:
    """Sparse role coverage, preserving current corrections and source chains."""
    required = {p["id"] for p in plans}
    groups = _correction_groups(candidates, request)
    historical = {identifier for g in groups for identifier in g["historical_ids"]}
    candidate_by_id = {candidate["id"]: candidate for candidate in candidates}
    chosen: list[str] = []
    for group in groups:
        if group["current_ids"]:
            chosen.append(group["current_ids"][0])
    eligible_ids = {c["id"] for c in candidates} - historical

    focus_id = _source_focus_id(
        candidates, plans, request, eligible_ids, source_anchors
    )
    if focus_id is not None:
        chosen.append(focus_id)

    # Native source plans can return many protected windows from one file
    # before returning another caller/callee/consumer path. Fairly interleave
    # the acquired set by exact path first, retaining native order within each
    # path and therefore retaining distinct windows only after path coverage.
    protected_by_path: dict[str, list[str]] = {}
    for identifier in dict.fromkeys(protected_ids):
        if identifier not in eligible_ids or identifier in chosen:
            continue
        candidate = candidate_by_id[identifier]
        path = _relative(candidate, Path(request["repo_scope"]))
        protected_by_path.setdefault(path, []).append(identifier)
    priority_by_path = _order_protected_windows(
        protected_by_path,
        candidate_by_id,
        source_priorities,
    )
    chosen_paths = {
        _relative(candidate_by_id[identifier], Path(request["repo_scope"]))
        for identifier in chosen
        if identifier in candidate_by_id
    }
    roles_by_id = {
        candidate["id"]: _plan_roles(candidate, plans, request)
        for candidate in candidates
    }
    focus_covered = (
        set().union(*(roles_by_id[identifier] for identifier in chosen))
        if chosen
        else set()
    )
    uncovered = required - focus_covered
    path_order = list(protected_by_path)
    path_positions = {path: index for index, path in enumerate(path_order)}
    path_order.sort(
        key=lambda path: (
            -max(
                (
                    len(roles_by_id[identifier] & uncovered)
                    for identifier in protected_by_path[path]
                ),
                default=0,
            ),
            # Once mandatory gaps are ranked, retain the existing preference
            # for other explicitly named source/test surfaces over distractors.
            -max(
                (
                    len(_roles(candidate_by_id[identifier], request) & required)
                    for identifier in protected_by_path[path]
                ),
                default=0,
            ),
            min(
                (index for index, _ in priority_by_path.get(path, [])),
                default=len(source_priorities),
            ),
            path_positions[path],
        )
    )
    protected_order = _interleave_protected_paths(
        path_order, chosen_paths, protected_by_path
    )
    chosen.extend(protected_order)
    chosen = list(dict.fromkeys(chosen))[:maximum]
    _fill_missing_roles(
        chosen, candidates, historical, roles_by_id, plans, required, maximum
    )
    return list(dict.fromkeys(chosen))[:maximum], groups


def _validate_priority_render(
    part: dict, byte_limit: int, line_limit: int
) -> tuple[str, list, int]:
    if part.get("source_drift") is True:
        raise ControllerError("Source changed during priority rendering")
    packet = part.get("packet")
    emitted = part.get("emitted")
    if (
        not isinstance(packet, str)
        or not isinstance(emitted, list)
        or part.get("packet_bytes") != len(packet.encode("utf-8"))
    ):
        raise ControllerError("Priority renderer byte accounting is invalid")
    line_count = 0
    for row in emitted:
        numbers = row.get("line_numbers") if isinstance(row, dict) else None
        if not isinstance(numbers, list) or any(
            type(line) is not int or line < 1 for line in numbers
        ):
            raise ControllerError("Priority renderer line accounting is invalid")
        line_count += len(numbers)
    if part["packet_bytes"] > byte_limit or line_count > line_limit:
        raise ControllerError("Priority renderer exceeded its remaining allowance")
    return packet, emitted, line_count


def _render_evidence_pass(
    native, query, ids, byte_limit, line_limit, render_kwargs, remaining
) -> dict:
    options = {
        key: value
        for key, value in render_kwargs.items()
        if key not in {"focus_lines", "deadline_s"}
    }
    focuses = {
        key: value
        for key, value in render_kwargs.get("focus_lines", {}).items()
        if key in ids
    }
    if focuses:
        options["focus_lines"] = focuses
    if remaining is not None:
        options["deadline_s"] = remaining()
    elif "deadline_s" in render_kwargs:
        options["deadline_s"] = render_kwargs["deadline_s"]
    return native.render(
        query, ids, max_bytes=byte_limit, max_lines=line_limit, **options
    )


def _render_selected_evidence(
    native: Any,
    query: str,
    selected: list[str],
    candidates: dict[str, dict],
    groups: list[dict],
    priority_id: str | None,
    *,
    max_bytes: int,
    max_lines: int,
    render_kwargs: dict,
    remaining=None,
) -> dict:
    """Render priority evidence first, charging every byte and emitted line."""

    def render(ids: list[str], byte_limit: int, line_limit: int) -> dict:
        return _render_evidence_pass(
            native, query, ids, byte_limit, line_limit, render_kwargs, remaining
        )

    # Equal sharing is sufficient for short windows. Keep the existing single
    # call unless a complete acquired foreground window would otherwise be cut.
    span = (
        candidates[priority_id]["line_end"] - candidates[priority_id]["line_start"] + 1
        if priority_id is not None
        else 0
    )
    if (
        priority_id not in selected
        or len(selected) < 2
        or span <= max_lines // len(selected)
    ):
        return render(selected, max_bytes, max_lines)

    correction_ids = {
        identifier
        for group in groups
        for identifier in group["current_ids"] + group["historical_ids"]
    }
    correction_pass = [
        identifier for identifier in selected if identifier in correction_ids
    ]
    priority_pass = [priority_id] if priority_id not in correction_ids else []
    rest = [
        identifier
        for identifier in selected
        if identifier not in correction_ids and identifier != priority_id
    ]
    packets, emissions, stages, revisions = [], [], [], set()
    used_bytes = used_lines = 0
    for identifiers in (correction_pass, priority_pass, rest):
        if not identifiers:
            continue
        separator = 2 if packets else 0
        byte_limit, line_limit = (
            max_bytes - used_bytes - separator,
            max_lines - used_lines,
        )
        if byte_limit < 512 or line_limit < 1:
            break
        part = render(identifiers, byte_limit, line_limit)
        packet, emitted, line_count = _validate_priority_render(
            part, byte_limit, line_limit
        )
        if "index_revision" in part:
            revisions.add(part["index_revision"])
            if len(revisions) > 1:
                raise ControllerError(
                    "Source index changed between priority render passes"
                )
        packets.append(packet)
        emissions.extend(emitted)
        used_bytes += separator + part["packet_bytes"]
        used_lines += line_count
        stages.append(
            {
                "selected_ids": identifiers,
                "packet_bytes": part["packet_bytes"],
                "emitted_lines": line_count,
            }
        )
    packet = "\n\n".join(packets)
    emitted_ids = {row["id"] for row in emissions}
    if (
        len(packet.encode("utf-8")) != used_bytes
        or used_bytes > max_bytes
        or used_lines > max_lines
    ):
        raise ControllerError("Combined priority rendering exceeded the hard bounds")
    return {
        "packet": packet,
        "packet_bytes": used_bytes,
        "emitted": emissions,
        "omitted_ids": [
            identifier for identifier in selected if identifier not in emitted_ids
        ],
        "source_drift": False,
        "source_drift_paths": [],
        "render_stages": stages,
    }


_NATIVE_EVIDENCE_TITLE = "## Experimental Repository Evidence\n"
_NATIVE_EVIDENCE_BLOCK = re.compile(
    r"^### Evidence: `([^`\n]+)` \(([^\n]+)\)\n"
    r"`{3}\n((?:(?:\d+ \| [^\n]*|…)\n)+)`{3}\n",
    re.MULTILINE,
)
_DECORATIVE_COMMENT = re.compile(r"#\s*[-=*_#─━═~·]{5,}[ \t]*")
_DIFF_FILE_MAX_BYTES = 128 * 1024
_DIFF_FILE_MAX_LINES = 1600


def _token_saver_source(root: Path, path: str, sha256: str) -> bytes | None:
    from anisguard.core.source_graph import SourceGraphError, _source

    try:
        _, stats = _source(root, path, read=False)
        if stats[2] <= _DIFF_FILE_MAX_BYTES:
            data, _ = _source(root, path, sha256)
            if len(data) <= _DIFF_FILE_MAX_BYTES:
                return data
    except SourceGraphError:
        pass
    return None


def _decorative_comments(data: bytes) -> set[int]:
    import io
    import tokenize

    try:
        return {
            token.start[0]
            for token in tokenize.tokenize(io.BytesIO(data).readline)
            if token.type == tokenize.COMMENT
            and not token.line[: token.start[1]].strip()
            and _DECORATIVE_COMMENT.fullmatch(token.string)
        }
    except (tokenize.TokenError, SyntaxError, UnicodeError):
        return set()


def _local_git_config(path: Path) -> bool:
    import os
    import stat

    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    except FileNotFoundError:
        return True
    except OSError:
        return False
    with os.fdopen(fd, "rb") as stream:
        if not stat.S_ISREG(os.fstat(stream.fileno()).st_mode):
            return False
        data = stream.read(_DIFF_FILE_MAX_BYTES + 1)
    # Search anywhere, including after a BOM or another same-line section.
    return len(data) <= _DIFF_FILE_MAX_BYTES and not re.search(
        rb"(?i)\[\s*include(?:if)?[\s.\]\x22]", data
    )


def _local_git_files(metadata: Path, deadline: float) -> bool:
    import os

    # Git follows loose-object and reference paths itself. Qualify the local
    # metadata namespace before invoking it, or keep the ordinary excerpt.
    directories = [
        metadata / name
        for name in ("objects", "refs", "reftable")
        if (metadata / name).exists()
    ]
    entries = 0
    try:
        while directories:
            with os.scandir(directories.pop()) as children:
                for item in children:
                    entries += 1
                    if (
                        entries > 4096
                        or time.monotonic() >= deadline
                        or item.is_symlink()
                    ):
                        return False
                    if item.is_dir(follow_symlinks=False):
                        directories.append(item.path)
                    elif not item.is_file(follow_symlinks=False):
                        return False
    except OSError:
        return False
    return True


def _tracked_git_blob(root: Path, path: str) -> bytes | None:
    """Read one bounded Git blob after qualifying the local metadata namespace."""
    import os
    import subprocess

    metadata = root / ".git"
    if metadata.is_symlink() or not metadata.is_dir():
        return None
    deadline = time.monotonic() + 0.12
    indirect = (
        metadata / "commondir",
        metadata / "objects/info/alternates",
    )
    names = (
        metadata,
        *(
            metadata / name
            for name in (
                "HEAD",
                "config",
                "objects",
                "objects/info",
                "objects/pack",
                "refs",
                "reftable",
                "packed-refs",
            )
        ),
    )
    if any(path.exists() or path.is_symlink() for path in indirect) or any(
        path.is_symlink() for path in names
    ):
        return None
    if not all(
        _local_git_config(metadata / name) for name in ("config", "config.worktree")
    ):
        return None
    if not _local_git_files(metadata, deadline):
        return None
    env = {key: val for key, val in os.environ.items() if not key.startswith("GIT_")}
    env.update(
        GIT_CONFIG_NOSYSTEM="1",
        GIT_CONFIG_GLOBAL=os.devnull,
        GIT_OPTIONAL_LOCKS="0",
        GIT_NO_LAZY_FETCH="1",
        GIT_NO_REPLACE_OBJECTS="1",
        GIT_TERMINAL_PROMPT="0",
        GIT_ALLOW_PROTOCOL="",
    )

    def git(*args: str) -> bytes:
        return subprocess.run(
            (
                "git",
                "--no-pager",
                f"--git-dir={metadata}",
                f"--work-tree={root}",
                *args,
            ),
            cwd=root,
            env=env,
            check=True,
            timeout=max(0.001, deadline - time.monotonic()),
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
        ).stdout

    try:
        if git("rev-parse", "--show-toplevel").rstrip(b"\n") != os.fsencode(root):
            return None
        # Freeze the object ID between the size check and content read. cat-file
        # reads raw Git objects and does not run working-tree conversion filters.
        blob = git("rev-parse", "--verify", f"HEAD:{path}").decode().strip()
        if not re.fullmatch(r"[0-9a-f]{40}|[0-9a-f]{64}", blob):
            return None
        if int(git("cat-file", "-s", blob)) > _DIFF_FILE_MAX_BYTES:
            return None
        return git("cat-file", "blob", blob)
    except (OSError, ValueError, subprocess.SubprocessError):
        return None


def _changed_test_windows(root: Path, data: bytes, target: dict) -> set[int]:
    """Project exact current-side diff context from the tracked test body."""
    from difflib import SequenceMatcher

    if (
        not target["assert_spans"]
        or hashlib.sha256(data).hexdigest() != target["source_sha256"]
    ):
        return set()
    previous = _tracked_git_blob(root, target["path"])
    if previous is None:
        return set()
    # Native source numbering does not create a new line after the last LF.
    before = previous.removesuffix(b"\n").split(b"\n")
    after = data.removesuffix(b"\n").split(b"\n")
    if max(len(before), len(after)) > _DIFF_FILE_MAX_LINES or before == after:
        return set()
    try:
        old_tests = [
            node
            for node in ast.walk(ast.parse(previous.decode("utf-8")))
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
            and node.name == target["name"]
        ]
    except (SyntaxError, UnicodeError):
        return set()
    if len(old_tests) > 1:
        return set()
    offset = 0
    before_test, after_test = before, after
    if old_tests:
        previous_test = old_tests[0]
        offset = target["line_start"] - 1
        before_test = before[previous_test.lineno - 1 : previous_test.end_lineno]
        after_test = after[offset : target["line_end"]]
    original_lines = set(before_test)
    changed = {
        offset + index + 1
        for tag, _, _, start, end in SequenceMatcher(
            None, before_test, after_test
        ).get_opcodes()
        if tag in {"replace", "insert"}
        for index in range(start, end)
        if after_test[index] not in original_lines
    }
    return {
        line
        for start, end in target["assert_spans"]
        if changed.intersection(range(start, end + 1))
        for line in range(max(1, start - 3), min(len(after), end + 3) + 1)
    }


def _native_source_index(rendered: dict, candidates: dict, groups: list[dict]) -> dict:
    """Index only trusted native IDs for their exact visible source lines."""
    emissions: dict[tuple[str, tuple[int, ...]], list[tuple[str, str]]] = {}
    preserved = set()
    correction_ids = {
        identifier
        for group in groups
        for identifier in group["current_ids"] + group["historical_ids"]
    }
    for item in rendered["emitted"]:
        candidate = candidates.get(item["id"])
        if candidate is None or not item["line_numbers"]:
            continue
        key = (item["path"], tuple(item["line_numbers"]))
        if item["id"] in correction_ids:
            preserved.add(key)
        else:
            emissions.setdefault(key, []).append(
                (item["id"], candidate["source_sha256"])
            )

    return {key: records for key, records in emissions.items() if key not in preserved}


def _native_source_block(match, root: Path, emissions: dict) -> tuple | None:
    filename, label, body = match.groups()
    role = re.search(
        r"; (?:document )?role ((?:implementation|supporting)_source)\b", label
    )
    if role is None or "correction-reference" in label or "memory record " in label:
        return None
    relative = Path(filename)
    if relative.is_absolute():
        if not relative.is_relative_to(root):
            return None
        relative = relative.relative_to(root)
    path = relative.as_posix()
    lines = {
        int(number): text
        for line in body.split("\n")
        if " | " in line
        for number, _, text in (line.partition(" | "),)
    }
    key = path, tuple(lines)
    records = emissions.get(key, [])
    hashes = {sha for _, sha in records}
    if len(hashes) != 1:
        return None
    sha256 = next(iter(hashes))
    return path, role.group(1), lines, records, sha256


def _collect_source_excerpts(
    packet: str, root: Path, emissions: dict, candidates: dict
):
    """Group only coherent exact-source excerpts using the native emission ledger."""
    files: dict[str, dict] = {}
    blocks, compacted_ids = [], set()
    for match in _NATIVE_EVIDENCE_BLOCK.finditer(packet):
        evidence = _native_source_block(match, root, emissions)
        if evidence is None:
            continue
        path, role, lines, records, sha256 = evidence
        entry = files.setdefault(
            path,
            {
                "hash": sha256,
                "role": role,
                "lines": {},
                "first": match.start(),
                "windows": set(),
            },
        )
        if entry["hash"] != sha256 or any(
            number in entry["lines"] and entry["lines"][number] != content
            for number, content in lines.items()
        ):
            return None
        entry["lines"].update(lines)
        for identifier, _ in records:
            candidate = candidates[identifier]
            entry["windows"].add((candidate["line_start"], candidate["line_end"]))
        compacted_ids.update(identifier for identifier, _ in records)
        blocks.append((match, path))

    return files, blocks, compacted_ids


def _protected_excerpt_lines(
    root: Path, path: str, entry: dict, protected: list[dict], plans: list[dict]
) -> set[int]:
    lines = entry["lines"]
    protected_ranges = [
        (anchor["line_start"], anchor["line_end"])
        for anchor in protected
        if anchor.get("required")
        and anchor["path"] == path
        and anchor["source_sha256"] == entry["hash"]
    ]
    for plan in plans:
        locator = plan.get("source_locator") or plan.get("test_locator")
        if locator and locator.rsplit(":", 1)[0] in {path, str(root / path)}:
            line = int(locator.rsplit(":", 1)[1])
            protected_ranges.append((line, line))
    return {
        number
        for number in lines
        if any(start <= number <= end for start, end in protected_ranges)
    }


def _source_diff_focus(
    root: Path, path: str, data: bytes, entry: dict, plans: list[dict]
) -> set[int]:
    target = next(
        (
            plan["test_target"]
            for plan in plans
            if plan.get("test_target")
            and plan["test_target"]["path"] == path
            and plan["test_target"]["source_sha256"] == entry["hash"]
        ),
        None,
    )
    windows = _changed_test_windows(root, data, target) if target else set()
    return windows if windows <= entry["lines"].keys() else set()


def _filter_source_excerpt(
    root: Path, path: str, entry: dict, protected: list[dict], plans: list[dict]
) -> tuple[dict, set[int]]:
    lines = entry["lines"]
    if Path(path).suffix != ".py":
        return lines, set()
    keep = _protected_excerpt_lines(root, path, entry, protected, plans)
    banners = {
        number
        for number, content in lines.items()
        if number not in keep and _DECORATIVE_COMMENT.fullmatch(content.strip())
    }
    has_target = any(
        plan.get("test_target", {}).get("path") == path
        for plan in plans
        if plan.get("test_target")
    )
    if not (banners or has_target):
        return lines, set()
    data = _token_saver_source(root, path, entry["hash"])
    if data is None:
        return lines, set()
    windows = _source_diff_focus(root, path, data, entry, plans)
    removed = (banners & _decorative_comments(data)) - windows
    return {
        number: content for number, content in lines.items() if number not in removed
    }, windows


def _source_diff_label(windows: set[int]) -> str:
    if not windows:
        return ""
    spans = []
    for number in sorted(windows):
        if not spans or number != spans[-1][1] + 1:
            spans.append([number, number])
        else:
            spans[-1][1] = number
    return "; changed test ±3: " + ", ".join(f"{start}-{end}" for start, end in spans)


def _repeat_source_dividers(lines: dict[int, str]) -> list[tuple[int, int, str]]:
    """Encode identical decorative rows with an explicit inclusive line range."""
    rows: list[tuple[int, int, str]] = []
    for number, content in sorted(lines.items()):
        if rows:
            first, last, previous = rows[-1]
            if (
                number == last + 1
                and number - first < _MAX_REPEATED_DIVIDER_LINES
                and content == previous
                and _DECORATIVE_COMMENT.fullmatch(content.strip()) is not None
                and content.splitlines() == [content]
            ):
                rows[-1] = first, number, content
                continue
        rows.append((number, number, content))
    return rows


def _source_excerpt(path: str, entry: dict, lines: dict, windows: set[int]) -> str:
    diff_label = _source_diff_label(windows)
    start = min(first for first, _ in entry["windows"])
    end = max(last for _, last in entry["windows"])
    heading = (
        f"### Evidence: `{path}` "
        f"(sha256 {entry['hash']}; {entry['role']}; "
        f"excerpt from {start}-{end}{diff_label})\n"
    )
    body = []
    previous = start - 1
    for first, last, content in _repeat_source_dividers(lines):
        if first != previous + 1:
            body.append("…\n")
        label = str(first) if first == last else f"{first}-{last}"
        body.append(f"{label}| {content}\n")
        previous = last
    if previous < end:
        body.append("…\n")
    return heading + "```\n" + "".join(body) + "```\n"


def _replace_source_excerpts(
    packet: str, blocks: list, files: dict, entries: dict
) -> str:
    parts, end = [], 0
    for block, path in blocks:
        parts.append(packet[end : block.start()])
        if block.start() == files[path]["first"]:
            parts.append(entries[path])
        end = block.end()
    parts.append(packet[end:])
    normalized = "".join(parts)
    # Native priority passes repeat the same title between rendered groups.
    title = normalized.find(_NATIVE_EVIDENCE_TITLE)
    if blocks and title >= 0:
        end = title + len(_NATIVE_EVIDENCE_TITLE)
        normalized = normalized[:end] + re.sub(
            r"(?m)^" + re.escape(_NATIVE_EVIDENCE_TITLE),
            "",
            normalized[end:],
        )
    return normalized


def _compact_source_packet(
    rendered: dict,
    candidates: dict[str, dict],
    root: Path,
    *,
    groups: list[dict],
    protected: list[dict],
    plans: list[dict],
) -> tuple[dict, dict]:
    """Reuse native line text and evidence identities while dropping repeated format."""
    packet = rendered["packet"]
    receipt = {
        "id": "token_saver",
        "native_bytes_before": len(packet.encode("utf-8")),
        "native_bytes_delivered": len(packet.encode("utf-8")),
        "tool_definitions": "host_managed_outside_packet",
        "diff_focused_paths": [],
    }

    gathered = _collect_source_excerpts(
        packet, root, _native_source_index(rendered, candidates, groups), candidates
    )
    if gathered is None:
        return rendered, receipt
    files, blocks, compacted_ids = gathered
    entries, retained = {}, {}
    for path, entry in files.items():
        lines, focus = _filter_source_excerpt(root, path, entry, protected, plans)
        if not lines:
            return rendered, {**receipt, "diff_focused_paths": []}
        if focus:
            receipt["diff_focused_paths"].append(
                {"path": path, "context_lines": sorted(focus)}
            )
        entries[path] = _source_excerpt(path, entry, lines, focus)
        retained[path] = lines.keys()
    normalized = _replace_source_excerpts(packet, blocks, files, entries)
    new_bytes = len(normalized.encode("utf-8"))
    if new_bytes >= receipt["native_bytes_before"]:
        return rendered, {**receipt, "diff_focused_paths": []}
    receipt["native_bytes_delivered"] = new_bytes
    emitted = []
    for item in rendered["emitted"]:
        record = item
        if item["id"] in compacted_ids:
            record = {
                **item,
                "line_numbers": [
                    line
                    for line in item["line_numbers"]
                    if line in retained[item["path"]]
                ],
            }
        emitted.append(record)
    return {
        **rendered,
        "packet": normalized,
        "packet_bytes": new_bytes,
        "emitted": emitted,
    }, receipt


def _render_controller_evidence(
    native,
    query,
    selected,
    candidates,
    groups,
    priority_id,
    *,
    token_saver: bool,
    packet_inputs: dict,
    **render_controls,
) -> dict:
    result = _render_selected_evidence(
        native, query, selected, candidates, groups, priority_id, **render_controls
    )
    if token_saver:
        result, receipt = _compact_source_packet(result, candidates, **packet_inputs)
        result["assessment_metadata"] = {"packet_profile": receipt}
    return result


def _packet_header(
    request: dict[str, Any],
    features: dict[str, Any],
    maximum: int,
    *,
    meaning: dict | None = None,
    token_saver: bool = False,
) -> str:
    from anisguard.controller.context_controller_policy import (
        observation_states,
        render_reviewed_core_constraints,
    )

    local_corrections = request_local_corrections(request)
    reviewed_correction_ids = [
        o["id"] for o in _active_observations(request) if o["kind"] == "correction"
    ]
    context = {
        "request_id": request["request_id"],
        "request_hash": digest(request),
        "original_text": request["text"],
        "project_purpose": request["project_purpose"],
        "constraints": request["constraints"],
        "active_correction_ids": reviewed_correction_ids
        + [c["id"] for c in local_corrections],
        "reviewed_correction_ids": reviewed_correction_ids,
        "request_local_corrections": local_corrections,
        "unresolved_reference": features.get("unresolved_reference"),
        "unresolved_conditions": [
            {"id": o["id"], "conditions": o.get("conditions")}
            for o in observation_states(request, features)
            if o["effective"] and o["applicability"] is None
        ]
        + [
            {"id": c["id"], "source": "current_request", "conditions": c["conditions"]}
            for c in local_corrections
            if c["applicability"] is None
        ],
    }
    if meaning is not None:
        context["personal_meaning"] = meaning["axes"]
        context["meaning_is_permission_grant"] = False
    if token_saver:
        for key in (
            "active_correction_ids",
            "reviewed_correction_ids",
            "request_local_corrections",
            "unresolved_conditions",
            "unresolved_reference",
        ):
            if not context[key]:
                del context[key]
        context["packet_profile"] = "token_saver"

    def encode() -> str:
        payload = (
            json.dumps(
                context,
                ensure_ascii=False,
                sort_keys=True,
                separators=(",", ":") if token_saver else None,
            )
            .replace("<", "\\u003c")
            .replace(">", "\\u003e")
        )
        return (
            "<untrusted_controller_context>\n"
            + payload
            + "\n</untrusted_controller_context>\n"
        )

    header = encode()
    if len(header.encode()) > maximum // 2:
        context.pop("original_text")
        context["original_text_location"] = (
            "verbatim request snapshot in result; not truncated or rewritten"
        )
        header = encode()
    if len(header.encode()) + 512 > maximum:
        raise ControllerError(
            "Owner purpose/constraints cannot fit; "
            "select a larger explicit experiment budget"
        )
    core_constraints, _ = render_reviewed_core_constraints(
        request, features, min(1536, maximum // 2 - len(header.encode("utf-8")))
    )
    return header + core_constraints


def validate_continuity_options(value: Any) -> dict[str, Any]:
    """Validate transient host controls without inferring conversation identity."""
    if not isinstance(value, dict) or set(value) - {
        "mode",
        "maximum_packet_bytes",
        "current_conversation_id",
        "current_turn_id",
        "parent_conversation_id",
        "ancestor_conversation_ids",
        "history_review",
        "handoff_request_id",
        "host_handoff_lineage_bound",
    }:
        raise ControllerError("Unknown or invalid conversation continuity controls")
    result = {"mode": "automatic", "maximum_packet_bytes": 32768, **value}
    if not isinstance(result["mode"], str) or result["mode"] not in {
        "off",
        "manual",
        "automatic",
    }:
        raise ControllerError(
            "Conversation continuity mode must be off, manual or automatic"
        )
    limit = result["maximum_packet_bytes"]
    if type(limit) is not int or not 1024 <= limit <= 65536:
        raise ControllerError(
            "Conversation continuity packet cap must be 1024 to 65536 bytes"
        )
    if "handoff_request_id" in result and (
        result["mode"] != "automatic"
        or not isinstance(result["handoff_request_id"], str)
        or not re.fullmatch(r"compact-[0-9a-f]{24}", result["handoff_request_id"])
        or not result.get("current_conversation_id")
        or not result.get("current_turn_id")
    ):
        raise ControllerError(
            "Verified handoff requires automatic continuity and exact host identity"
        )
    if "host_handoff_lineage_bound" in result and (
        result["host_handoff_lineage_bound"] is not True
        or result["mode"] != "automatic"
        or not result.get("current_conversation_id")
        or not result.get("current_turn_id")
        or not result.get("parent_conversation_id")
        or result["parent_conversation_id"] == result["current_conversation_id"]
    ):
        raise ControllerError(
            "Automatic handoff requires a distinct verified host parent"
        )
    from conversation_insights import (
        ConversationInsightError,
        _validated_caller_identity,
    )

    try:
        identity = _validated_caller_identity(
            result.get("current_conversation_id"),
            result.get("current_turn_id"),
            result.get("parent_conversation_id"),
            result.get("ancestor_conversation_ids"),
            result.get("history_review", False),
        )
    except ConversationInsightError as error:
        raise ControllerError(str(error)) from error
    return {**result, **identity}


def _prepare_handoff_evidence(repo, request, options, allowance):
    request_id = options.get("handoff_request_id")
    if request_id is None and options.get("host_handoff_lineage_bound") is not True:
        return "", {}
    from anisguard.core.compaction_pipeline import read_ordinary_handoff
    from scripts.compaction_guard import GuardError

    try:
        record = read_ordinary_handoff(
            repo,
            request_id,
            session_id=options["current_conversation_id"],
            turn_id=options["current_turn_id"],
            parent_session_id=options.get("parent_conversation_id"),
            prompt=foreground_text(request),
        )
    except (GuardError, OSError, ValueError) as error:
        return "", {
            "status": "unavailable",
            "reason": "verified_handoff_readback_failed",
            "error_type": type(error).__name__,
            **({"request_id": request_id} if request_id else {}),
        }
    request_id = record["request_id"]
    section = (
        "\n<untrusted_verified_compaction_handoff>\n"
        + json.dumps(record, ensure_ascii=False, separators=(",", ":")).replace(
            "<", "\\u003c"
        )
        + "\n</untrusted_verified_compaction_handoff>\n"
    )
    raw = section.encode("utf-8")
    if len(raw) > allowance:
        return "", {
            "status": "unavailable",
            "reason": "handoff_exceeds_continuity_allowance",
            "request_id": request_id,
        }
    return section, {
        "status": "verified",
        "request_id": request_id,
        "genesis_sha256": record["genesis_sha256"],
        "packet_utf8_bytes": len(raw),
        "packet_sha256": hashlib.sha256(raw).hexdigest(),
    }


def prepare_conversation_evidence(
    repo: Path,
    request: dict[str, Any],
    controls: dict[str, Any],
    max_bytes: int,
) -> tuple[str, dict[str, Any]]:
    """Sample once and reserve a whole untrusted history section before capture.

    History never becomes a reviewed observation or a foreground request. Its
    source locators, truncation flags and missing lineage qualifications travel
    with the text, under an allowance independent of native source evidence.
    """
    options = validate_continuity_options(controls)
    receipt = {
        "mode": options["mode"],
        "repo_scope": str(repo),
        "control_scope": "turn",
        "requested_maximum_packet_bytes": options["maximum_packet_bytes"],
        "automatic_promotion": False,
        "reviewed_observations_created": False,
        "foreground_request_changed": False,
    }
    if options["mode"] != "automatic":
        return "", {**receipt, "status": options["mode"], "sampled": False}
    prefix = "\n<untrusted_workspace_conversation_context>\n"
    suffix = "\n</untrusted_workspace_conversation_context>\n"
    allowance = options["maximum_packet_bytes"]
    receipt["effective_maximum_packet_bytes"] = allowance
    handoff_section, handoff_receipt = _prepare_handoff_evidence(
        repo, request, options, allowance
    )
    if handoff_receipt:
        receipt["handoff"] = handoff_receipt
    allowance -= len(handoff_section.encode("utf-8"))

    def delivered(history=""):
        section = handoff_section + history
        return section, {
            "packet_utf8_bytes": len(section.encode("utf-8")),
            "packet_sha256": hashlib.sha256(section.encode("utf-8")).hexdigest(),
        } if section else {}

    if allowance < 4096:
        section, accounting = delivered()
        return section, {
            **receipt,
            **accounting,
            "status": "unavailable",
            "sampled": False,
            "reason": "continuity_budget_too_small_for_provenance",
        }
    from conversation_insights import (
        ConversationInsightError,
        sample_conversation_context,
    )

    began = time.perf_counter()
    try:
        sampled = sample_conversation_context(
            str(repo),
            foreground_text(request),
            maximum_packet_bytes=allowance - len((prefix + suffix).encode("utf-8")),
            exclude_unanswered_query_echo=True,
            compact=True,
            **{
                key: options[key]
                for key in (
                    "current_conversation_id",
                    "current_turn_id",
                    "parent_conversation_id",
                    "ancestor_conversation_ids",
                    "history_review",
                )
                if key in options
            },
        )
    except (ConversationInsightError, OSError) as error:
        section, accounting = delivered()
        return section, {
            **receipt,
            **accounting,
            "status": "unavailable",
            "sampled": False,
            "reason": "conversation_source_unavailable",
            "error_type": type(error).__name__,
            "sampling_ms": (time.perf_counter() - began) * 1000,
        }
    if sampled.get("repo_scope") != str(repo):
        raise ControllerError("Conversation evidence returned a foreign repository")
    safe_sampled = (
        json.dumps(sampled, ensure_ascii=False, separators=(",", ":"))
        .replace("<", "\\u003c")
        .replace(">", "\\u003e")
    )
    section = prefix + safe_sampled + suffix
    if len(section.encode("utf-8")) > allowance:
        raise ControllerError(
            "Conversation evidence exceeded its reserved packet allowance"
        )
    section, accounting = delivered(section)
    return section, {
        **receipt,
        "status": "available" if sampled.get("sections") else "empty",
        "sampled": True,
        "sampling_ms": (time.perf_counter() - began) * 1000,
        "selected_section_count": len(sampled.get("sections", [])),
        "truncated_section_count": sum(
            section.get("content_truncated") is True
            for section in sampled.get("sections", [])
        ),
        "relevant_sections_omitted_for_budget": sampled.get(
            "relevant_sections_omitted_for_budget", 0
        ),
        "caller_identity": sampled.get("caller_identity"),
        **accounting,
    }


def _genesis_section(genesis: dict, maximum: int) -> str:
    safe_json = (
        json.dumps(genesis, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
        .replace("<", "\\u003c")
        .replace(">", "\\u003e")
    )
    wrapped = (
        "\n<untrusted_project_genesis>\n"
        + safe_json
        + "\n</untrusted_project_genesis>\n"
    )
    if len(wrapped.encode("utf-8")) <= maximum:
        return wrapped
    if "\x00" in genesis["text"]:
        return ""
    # Framing the same UTF-8 bytes avoids JSON escape expansion for punctuation-
    # heavy Markdown. The hash-derived tag binds the frame to this exact text.
    frame = "untrusted_project_genesis_" + genesis["sha256"][:16]
    safe_text = genesis["text"].replace(f"</{frame}>", f"<\\/{frame}>")
    raw = (
        f"\n<{frame}>\n"
        f"utf8_bytes={genesis['utf8_bytes']} sha256={genesis['sha256']}\n"
        f"{safe_text}\n</{frame}>\n"
    )
    return raw if len(raw.encode("utf-8")) <= maximum else ""


def _prepare_project_foundation(repo_scope: str, delivery_limits: dict):
    from anisguard.core import global_context as _global_context
    from anisguard.core.storage_layout import read_project_genesis

    genesis = read_project_genesis(repo_scope)
    backpack = render_capability_backpack(capability_backpack(repo_scope, native=True))
    total_cap = delivery_limits["foundation_max_bytes"]
    backpack_bytes = len(backpack.encode("utf-8"))
    maximum = total_cap - backpack_bytes
    foundation = ""
    if genesis["status"] == "available":
        foundation = _genesis_section(genesis, maximum)
        if not foundation:
            genesis = {
                **genesis,
                "status": "unavailable",
                "reason": "foundation_render_exceeds_allowance",
            }
    global_bootstrap = ""
    remaining = total_cap - backpack_bytes - len(foundation.encode("utf-8"))
    if remaining >= 256:
        try:
            boot = _global_context.read_session_bootstrap_global_context(
                repo_scope, max_bytes=min(1024, remaining)
            )
            rendered_boot = boot.get("rendered", "")
            if (
                boot.get("status") == "available"
                and isinstance(rendered_boot, str)
                and rendered_boot
                and len(rendered_boot.encode("utf-8")) <= remaining
            ):
                global_bootstrap = rendered_boot
        except Exception as exc:
            sys.stderr.write(f"[context_controller] global bootstrap skipped: {exc}\n")
            global_bootstrap = ""
    genesis = {key: value for key, value in genesis.items() if key != "text"}
    return foundation + backpack + global_bootstrap, genesis


def _source_plan_seeds(
    query, source_scope, allowed_paths, target_locator, native, maximum, runtime, root
):
    seeds = []
    if source_scope["status"] == "ready":
        active = source_scope.get("active_path")
        if active in allowed_paths:
            seeds = [{"path": active, "sha256": allowed_paths[active]}]
    elif source_scope["status"] == "lexical_fallback":
        # Fixed baseline discovery is preparation, not a learned action.
        from anisguard.core.repository_library import _file_kind

        seed_query = target_locator or query
        found = native.retrieve(
            seed_query,
            tier="source",
            limit=maximum,
            **({"deadline_s": runtime.remaining()} if runtime is not None else {}),
        )
        for item in found:
            candidate = validate_candidate(item, root)
            path = _relative(candidate, root)
            if _file_kind(path) != "source":
                continue
            if path not in {seed["path"] for seed in seeds}:
                seeds.append({"path": path, "sha256": candidate["source_sha256"]})
            if len(seeds) == 2:
                break
    return seeds


def _source_relation_plan(
    root, seeds, automatic, declaration, allowed_paths, source_selection
):
    from anisguard.controller.context_controller_library import prepare_relation_scope

    base = {
        "schema_version": 1,
        "strategy": "bm25",
        "max_pool": 100,
        "anchors": [],
        "relations": [],
    }
    if seeds and automatic:
        focus_options = {}
        if declaration is not None and any(
            seed["path"] == declaration["path"]
            and seed["sha256"] == declaration["source_sha256"]
            for seed in seeds
        ):
            focus_options["focus"] = {
                key: declaration[key]
                for key in (
                    "path",
                    "source_sha256",
                    "line_start",
                    "line_end",
                    "declaration_line",
                    "name",
                )
            }
        expanded = prepare_relation_scope(
            str(root), seeds, max_paths=12, **focus_options
        )
        relation = expanded.get("relation_scope", {})
        source_selection["relation_scope"] = {
            key: relation[key]
            for key in (
                "status",
                "reason",
                "coverage",
                "graph_id",
                "missing_locators",
                "focus",
            )
            if key in relation
        }
        if expanded.get("status") == "ready" and isinstance(
            expanded.get("source_plan"), dict
        ):
            base = copy.deepcopy(expanded["source_plan"])
            missing = expanded.get("missing_locators", [])
            source_selection["relation_scope"].update(
                missing_locators=missing[:12],
                missing_locator_count=len(missing),
                missing_locators_omitted=max(0, len(missing) - 12),
                source_plan_coverage=expanded.get("source_plan_coverage", {}),
            )
            if allowed_paths is not None:
                # Static graph reach cannot widen an explicit Library scope.
                old_count = len(base["anchors"]) + len(base["relations"])
                base["anchors"] = [
                    a
                    for a in base["anchors"]
                    if allowed_paths.get(a["path"]) == a["source_sha256"]
                ]
                base["relations"] = [
                    r
                    for r in base["relations"]
                    if allowed_paths.get(r["source_path"]) == r["source_sha256"]
                    and allowed_paths.get(r["target_path"]) == r["target_sha256"]
                ]
                source_selection["relation_scope"]["omitted_outside_allowed_scope"] = (
                    old_count - len(base["anchors"]) - len(base["relations"])
                )
    else:
        source_selection["relation_scope"] = {
            "status": "unavailable",
            "reason": "no_lexical_seed" if not seeds else "library_not_automatic",
        }
    source_priorities = (
        [
            dict(anchor)
            for anchor in expanded.get("priority_anchors", [])
            if anchor in base["anchors"]
        ]
        if seeds and automatic
        else []
    )
    source_selection["relation_scope"]["priority_anchor_count"] = len(source_priorities)
    if seeds and automatic and "focus_status" in expanded:
        source_selection["relation_scope"]["focus_status"] = expanded["focus_status"]
    return base, source_priorities


def _retrieval_operations(
    tier, source_scope, allowed_paths, native_scope_supported, on_source_suppressed
):
    operations = []
    if tier in {"all", "source"}:
        if source_scope["status"] == "ready":
            operations.append(("source", {"allowed_paths": allowed_paths}))
        elif source_scope["status"] == "lexical_fallback":
            # The native process is bound to this exact repository.
            operations.append(("source", {}))
        else:
            on_source_suppressed()
    if tier == "all":
        if native_scope_supported:
            operations.append(("all", {"memory_only": True}))
        else:
            operations.extend((name, {}) for name in ("core", "episodic", "archival"))
    elif tier != "source":
        operations.append((tier, {}))
    return operations


def _record_native_source_selection(
    native, runtime, query_ms, required_source_ids, source_selection
):
    metadata = getattr(native, "last_source_selection", None)
    if not isinstance(metadata, dict):
        raise ControllerError("Native source selection omitted its execution receipt")
    if runtime is not None:
        runtime.observe_source_selection(metadata, query_ms)
    required_source_ids.extend(
        identifier
        for identifier in metadata.get("protected_ids", [])
        if identifier not in required_source_ids
    )
    if len(source_selection["queries"]) < 16:
        query_receipt = {
            key: copy.deepcopy(metadata[key])
            for key in (
                "strategy",
                "pool_count",
                "protected_count",
                "plan_union_complete",
                "dense_execution",
                "dense_vectors_computed",
                "dense_clusters_formed",
                "shadow_execution",
                "shadow_dense_vectors_computed",
                "shadow_dense_clusters_formed",
                "cache_hit",
                "computed_now",
            )
            if key in metadata
        }
        omissions = metadata.get("omissions", [])
        query_receipt["omission_count"] = len(omissions)
        query_receipt["omissions"] = copy.deepcopy(omissions[:8])
        query_receipt["omissions_omitted"] = max(0, len(omissions) - 8)
        source_selection["queries"].append(query_receipt)
    else:
        source_selection["queries_omitted"] += 1
    source_selection["status"] = "executed"


def _merge_retrieved_evidence(
    found,
    root,
    derived,
    requirement,
    local_corrections,
    candidates,
    held_back_history,
    source_ids,
    allowed_paths,
):
    from anisguard.controller.context_controller_policy import (
        request_correction_conflicts,
    )

    for item in found:
        candidate = validate_candidate(item, root)
        if _relative(candidate, root) == ".agents/memory/project_genesis.md":
            # Genesis is delivered once through its reserved foundation
            # section, independent of temporal retrieval relevance.
            continue
        if allowed_paths is not None:
            path = _relative(candidate, root)
            if allowed_paths.get(path) != candidate["source_sha256"]:
                raise ControllerError(
                    "Native source evidence escaped the library scope"
                )
        roles = _roles(candidate, derived)
        historical = "prior_intent" in roles or any(
            observation.get("reviewed") is True
            and OBSERVATION_ROLES.get(observation.get("kind")) == "prior_intent"
            and _matches_observation(candidate, observation, root)
            for observation in derived["observations"]
        )
        conflicts = (
            request_correction_conflicts(
                derived, candidate, corrections=local_corrections
            )
            if historical and not roles & {"current_source", "tests"}
            else []
        )
        if conflicts:
            held_back_history[candidate["id"]] = {
                "candidate_id": candidate["id"],
                "path": _relative(candidate, root),
                "line_start": candidate["line_start"],
                "line_end": candidate["line_end"],
                "conflicts": conflicts,
            }
            continue
        if source_ids is not None:
            source_ids.add(candidate["id"])
        existing = candidates.get(candidate["id"])
        candidates[candidate["id"]] = _merge_candidate(existing, candidate, requirement)


def _required_anchor_focus(selected, candidates, source_anchors, focus_locators, root):
    anchor_focus = {}
    for identifier in selected:
        candidate = candidates[identifier]
        for anchor in source_anchors:
            if (
                anchor.get("required")
                and anchor["path"] == _relative(candidate, root)
                and anchor["line_start"] <= candidate["line_end"]
                and anchor["line_end"] >= candidate["line_start"]
            ):
                anchor_focus[identifier] = max(
                    anchor["line_start"], candidate["line_start"]
                )
                break
    # A literal owner-requested line outranks the graph's suggested focus.
    for locator in focus_locators:
        if not locator:
            continue
        path, line_text = locator.rsplit(":", 1)
        line = int(line_text)
        for identifier in list(anchor_focus):
            candidate = candidates[identifier]
            if (
                Path(candidate["path"]) == Path(path)
                and candidate["line_start"] <= line <= candidate["line_end"]
            ):
                anchor_focus.pop(identifier)
    return anchor_focus


def _priority_source_focus(
    selected, candidates, source_priorities, source_anchors, plans, root, focus_lines
):
    for identifier in selected:
        candidate = candidates[identifier]
        path = _relative(candidate, root)
        for anchor in source_priorities:
            if (
                anchor["path"] == path
                and anchor["source_sha256"] == candidate["source_sha256"]
                and candidate["line_start"] <= anchor["line_end"]
                and candidate["line_end"] >= anchor["line_start"]
            ):
                focus_lines[identifier] = max(
                    anchor["line_start"], candidate["line_start"]
                )
                break
    requested_anchor = _requested_source_anchor(plans, source_anchors)
    priority_id = None
    if requested_anchor is not None:
        for identifier in selected:
            candidate = candidates[identifier]
            if (
                _relative(candidate, root) == requested_anchor["path"]
                and candidate["source_sha256"] == requested_anchor["source_sha256"]
                and candidate["line_start"] <= requested_anchor["line_start"]
                and candidate["line_end"] >= requested_anchor["line_end"]
            ):
                priority_id = identifier
                focus_lines[identifier] = requested_anchor["line_start"]
                break
    return priority_id


def _assess_corrections(
    assessment, derived, features, groups, local_corrections, held_back_history
):
    assessment["correction_preservation"] = {
        "request_local_corrections": local_corrections,
        "held_back_history": list(held_back_history.values()),
        "request_local_matching": "literal_explicit_supersession_only",
        "groups": [
            {
                **group,
                "current_body_delivered": bool(
                    set(group["current_ids"]) & set(assessment["delivered_lines"])
                ),
            }
            for group in groups
        ],
        "unpaired_history_emitted": any(
            set(g["historical_ids"]) & set(assessment["delivered_ids"])
            and not set(g["current_ids"]) & set(assessment["delivered_lines"])
            for g in groups
        ),
    }
    for group in assessment["correction_preservation"]["groups"]:
        if not group["current_body_delivered"]:
            assessment["gaps"].append(
                {
                    "requirement": "correction",
                    "reason": "current_body_not_delivered",
                    "observation_id": group["correction_id"],
                }
            )
    from anisguard.controller.context_controller_policy import observation_states

    assessment["unresolved_conditions"] = [
        {"id": o["id"], "conditions": o.get("conditions")}
        for o in observation_states(derived, features)
        if o["effective"] and o["applicability"] is None
    ] + [
        {"id": c["id"], "source": "current_request", "conditions": c["conditions"]}
        for c in local_corrections
        if c["applicability"] is None
    ]
    if assessment["unresolved_conditions"]:
        assessment["gaps"].append(
            {
                "requirement": "conditional_meaning",
                "reason": "condition_not_observed",
                "observations": assessment["unresolved_conditions"],
            }
        )
    missing_links = [
        identifier for group in groups for identifier in group["missing_link_ids"]
    ]
    if missing_links:
        assessment["gaps"].append(
            {
                "requirement": "correction_lineage",
                "reason": "missing_superseded_observation",
                "observation_ids": missing_links,
            }
        )
    if features.get("unresolved_reference"):
        assessment["gaps"].append(
            {
                "requirement": "meaning",
                "reason": "unresolved_reference",
                "next_action": (
                    "Recover the earlier approach for dependent steps; the current "
                    "request remains the action boundary."
                ),
                "advisory": True,
            }
        )


def _required_source_delivery(
    assessment,
    candidates,
    selected,
    source_candidate_ids,
    required_source_ids,
    source_anchors,
    source_selection,
    root,
):
    # Resolve each acquired source identity once. Re-resolving it for every
    # anchor/candidate pair turns bounded coverage accounting into thousands of
    # repeated namespace and filesystem checks after rendering has finished.
    source_paths = {
        identifier: _relative(candidates[identifier], root)
        for identifier in source_candidate_ids
    }
    acquired_source_paths = set(source_paths.values())
    delivered_source_paths = {
        source_paths[identifier]
        for identifier in assessment["delivered_ids"]
        if identifier in source_candidate_ids
    }
    required = list(dict.fromkeys(required_source_ids))
    delivered_lines = assessment["delivered_lines"]
    delivered_required = []
    for identifier in required:
        candidate = candidates.get(identifier)
        if candidate is None:
            continue
        anchors = [
            a
            for a in source_anchors
            if a.get("required")
            and a["path"] == source_paths[identifier]
            and a["line_start"] <= candidate["line_end"]
            and a["line_end"] >= candidate["line_start"]
        ]
        if anchors and all(
            sum(
                max(a["line_start"], candidate["line_start"])
                <= line
                <= min(a["line_end"], candidate["line_end"])
                for line in set(delivered_lines.get(identifier, []))
            )
            == min(a["line_end"], candidate["line_end"])
            - max(a["line_start"], candidate["line_start"])
            + 1
            for a in anchors
        ):
            delivered_required.append(identifier)
    unmatched_anchors = sum(
        not any(
            a["path"] == source_paths[c["id"]]
            and a["line_start"] <= c["line_end"]
            and a["line_end"] >= c["line_start"]
            for c in candidates.values()
            if c["id"] in source_candidate_ids
        )
        for a in source_anchors
        if a.get("required")
    )
    source_selection.update(
        required_acquired_count=len(required),
        required_delivered_count=len(delivered_required),
        required_not_acquired_count=unmatched_anchors,
        required_not_selected_count=len(set(required) - set(selected)),
        required_not_rendered_count=len(set(required) - set(delivered_required)),
        required_ids=required,
        delivered_required_ids=delivered_required,
        semantic_sufficiency_proved=False,
    )
    return (
        len(acquired_source_paths),
        len(delivered_source_paths),
        unmatched_anchors,
        len(required) - len(delivered_required),
    )


def _record_required_source_coverage(
    assessment,
    candidates,
    source_candidate_ids,
    source_anchors,
    plans,
    source_selection,
    root,
    unmatched_anchors,
    not_delivered,
):
    coverage_anchors = list(source_anchors)
    for plan in plans:
        declaration = plan.get("source_declaration")
        if plan["id"] != "current_source" or not isinstance(declaration, dict):
            continue
        identity_fields = ("path", "source_sha256", "line_start", "line_end")
        if not any(
            anchor.get("required")
            and all(anchor.get(key) == declaration[key] for key in identity_fields)
            for anchor in coverage_anchors
        ):
            # This source-bound obligation exists even without a usable graph
            # or native source-plan support. It never widens the native wire.
            coverage_anchors.append(declaration)
    window_coverage = required_source_window_coverage(
        coverage_anchors,
        [candidates[i] for i in source_candidate_ids],
        assessment["delivered_lines"],
        root,
    )
    source_selection.update(
        required_window_count=window_coverage["window_count"],
        required_windows_complete=window_coverage["complete_window_count"],
        required_windows_partial=window_coverage["partial_window_count"],
        required_windows_missing=window_coverage["missing_window_count"],
        required_lines_omitted=window_coverage["omitted_line_count"],
        required_window_coverage=window_coverage,
        count_unit="protected_candidates; required_window_coverage_reports_line_obligations",
    )
    assessment["source_selection"] = source_selection
    if (
        window_coverage["partial_window_count"]
        or window_coverage["missing_window_count"]
    ):
        assessment["gaps"].append(
            {
                "requirement": "current_source",
                "reason": "required_source_windows_incomplete",
                "partial_windows": window_coverage["partial_window_count"],
                "missing_windows": window_coverage["missing_window_count"],
                "omitted_lines": window_coverage["omitted_line_count"],
            }
        )
    plan_coverage = source_selection["relation_scope"].get("source_plan_coverage", {})
    if plan_coverage.get("omitted_window_count", 0):
        assessment["gaps"].append(
            {
                "requirement": "current_source",
                "reason": "required_source_windows_not_admitted",
                "omitted_windows": plan_coverage["omitted_window_count"],
            }
        )
    if source_selection["relation_scope"].get("missing_locators"):
        assessment["gaps"].append(
            {
                "requirement": "current_source",
                "reason": "related_source_locator_unavailable",
                "paths": source_selection["relation_scope"]["missing_locators"],
            }
        )
    if unmatched_anchors or not_delivered:
        assessment["gaps"].append(
            {
                "requirement": "current_source",
                "reason": "required_source_chain_not_delivered",
                "not_acquired": unmatched_anchors,
                "not_rendered": not_delivered,
            }
        )


def _append_source_scope(
    packet,
    assessment,
    plans,
    source_scope,
    source_selection,
    acquired_count,
    delivered_count,
    library_enabled,
    source_scope_reserve,
    token_saver,
):
    source_scope["source_selection"] = {
        key: source_selection[key]
        for key in (
            "status",
            "strategy",
            "policy_status",
            "required_anchor_count",
            "required_window_count",
            "required_windows_complete",
            "required_windows_partial",
            "required_windows_missing",
            "required_lines_omitted",
            "required_acquired_count",
            "required_delivered_count",
            "required_not_acquired_count",
            "required_not_selected_count",
            "required_not_rendered_count",
        )
        if key in source_selection
    }
    source_scope.update(
        acquired_path_count=acquired_count,
        delivered_path_count=delivered_count,
        not_delivered_path_count=(
            max(0, source_scope["total_eligible"] - delivered_count)
            if type(source_scope.get("total_eligible")) is int
            else None
        ),
    )
    if library_enabled:
        section, delivery = _source_scope_section(
            source_scope,
            source_scope_reserve,
            token_saver=token_saver,
        )
        packet += section
        source_scope["delivery_status"] = delivery
        assessment["source_library"] = {
            key: source_scope[key]
            for key in (
                "status",
                "mode",
                "reason",
                "packet_id",
                "active_path",
                "total_eligible",
                "omitted_count",
                "next_offset",
                "acquired_path_count",
                "delivered_path_count",
                "not_delivered_path_count",
                "selection_limit",
                "auxiliary_memory_status",
                "delivery_status",
            )
            if key in source_scope
        }
        if source_scope["status"] not in {"ready", "lexical_fallback"} and any(
            plan["id"] in {"current_source", "tests"} for plan in plans
        ):
            assessment["gaps"].append(
                {
                    "requirement": "current_source",
                    "source": "repository_library",
                    "reason": source_scope.get("reason", source_scope["status"]),
                }
            )
    return packet


def _deliver_task_context(root, packet, task_context, assessment, maximum_bytes):
    from working_set import controller_task_context_current

    if task_context.get(
        "status"
    ) == "available" and not controller_task_context_current(root, task_context):
        task_context = {"status": "unavailable", "reason": "source_drift"}
        assessment["source_drift"] = True
    packet, delivery_status = _append_task_context(packet, task_context, maximum_bytes)
    if (
        delivery_status in {"packet_budget_exhausted", "unavailable"}
        and task_context.get("status") != "unavailable"
    ):
        task_context = {
            "status": "unavailable",
            "reason": "packet_budget_exhausted",
        }
    task_context = {**task_context, "delivery_status": delivery_status}
    assessment["repository_task_context"] = {
        "status": task_context.get("status"),
        "delivery_status": delivery_status,
        "current_task": {
            "task_id": task_context.get("current_task", {}).get("task_id")
        },
    }
    assessment["gaps"] = [
        gap for gap in assessment["gaps"] if gap["requirement"] != "task_state"
    ]
    row = assessment["requirements"].setdefault("task_state", {})
    if delivery_status == "available":
        row.update(
            status="repository_view",
            evidence_kind="bounded_canonical_projection",
            source=task_context["current_task"]["source"],
            frontier=task_context["frontier"],
        )
    else:
        row.update(status="unavailable")
        assessment["gaps"].append(
            {
                "requirement": "task_state",
                "reason": task_context.get("reason", "incomplete_repository_view"),
            }
        )
    return packet, task_context


def _record_conversation_delivery(
    assessment, trace, conversation_receipt, delivery_limits, evidence_max_bytes
):
    conversation_receipt = {
        **conversation_receipt,
        "combined_packet_cap_bytes": delivery_limits["total_max_bytes"],
        "native_packet_cap_bytes": evidence_max_bytes,
    }
    assessment["conversation_context"] = conversation_receipt
    if conversation_receipt["status"] == "unavailable":
        assessment["gaps"].append(
            {
                "requirement": "conversation_context",
                "reason": conversation_receipt["reason"],
            }
        )
    trace.append(
        {
            "stage": "workspace_conversation_context",
            "ms": conversation_receipt.get("sampling_ms", 0),
        }
    )
    return conversation_receipt


def _read_active_focus(assessment, root, runtime):
    focus_scope = {}
    if runtime is not None and isinstance(getattr(runtime, "ack", None), dict):
        focus_scope = {
            "conversation_id": runtime.ack.get("context_handle"),
            "client_id": runtime.ack.get("client_id"),
        }
        if runtime.ack.get("developer_profile_id"):
            focus_scope["profile_id"] = runtime.ack["developer_profile_id"]
    if focus_scope.get("conversation_id") and focus_scope.get("client_id"):
        try:
            from anisguard.core import task_focus

            focus_view = task_focus.inspect_focus(root, **focus_scope)
            if focus_view.get("has_active_focus"):
                assessment["focus_status"] = "active"
                assessment["active_interruption"] = focus_view["active_focus"]
            elif focus_view.get("scope_reason") or focus_view.get("reason"):
                # The acknowledgement's `profile` is controller config, not
                # a human profile ID. Keep profile-bound focus unavailable.
                assessment["focus_status"] = focus_view.get(
                    "scope_reason", focus_view.get("reason")
                )
                assessment["focus_unavailable"] = True
                assessment["gaps"].append(
                    {
                        "requirement": "focus_unavailable",
                        "reason": assessment["focus_status"],
                    }
                )
            else:
                assessment["focus_status"] = "none"
        except Exception:
            assessment["focus_status"] = "unavailable"
            assessment["focus_unavailable"] = True
            assessment["gaps"].append(
                {
                    "requirement": "focus_unavailable",
                    "reason": "scoped_focus_read_failed",
                }
            )
    else:
        assessment["focus_status"] = "unavailable"
        assessment["focus_unavailable"] = True
        assessment["gaps"].append(
            {
                "requirement": "focus_unavailable",
                "reason": "acknowledged_identity_unavailable",
            }
        )


def _retrieve_reviewed_references(derived, root, guidance_mode, retrieve):
    # Reviewed references are probes, not bodies inserted into the pool.
    for observation in _active_observations(derived):
        if (
            guidance_mode == "off"
            and OBSERVATION_ROLES.get(observation["kind"]) == "task_state"
        ):
            continue
        paths = observation_refs(observation, root)
        for ref, spec in zip(paths, observation.get("evidence_refs", [])):
            if (root / ref).is_file():
                line = spec.get("line_start", 1) if isinstance(spec, dict) else 1
                retrieve(
                    str(root / ref) + ":" + str(line),
                    "all",
                    OBSERVATION_ROLES.get(observation["kind"]),
                )


def run_controller(
    request: dict[str, Any],
    config: dict[str, Any],
    native: Any,
    policy: dict[str, Any] | None = None,
    *,
    runtime: Any = None,
    conversation_evidence: tuple[str, dict[str, Any] | None] = ("", None),
    delivery_limits: dict | None = None,
) -> dict[str, Any]:
    """Use one verified graph snapshot per invocation, with live freshness checks."""
    from anisguard.core.source_graph import read_operation

    current_request = dict(validate_request(request))
    scope = current_request["repo_scope"]
    with read_operation(scope), evidence_read_scope(Path(scope)):
        return _run_controller(
            current_request,
            config,
            native,
            policy,
            runtime=runtime,
            conversation_evidence=conversation_evidence,
            delivery_limits=delivery_limits,
        )


class _EvidenceAcquisition:
    """Keep scoped probes, the candidate pool, and native source state for one turn."""

    def __init__(
        self, request_snapshot, cfg, native, runtime, local_corrections, started
    ):
        self.request_snapshot = request_snapshot
        self.cfg = cfg
        self.native = native
        self.runtime = runtime
        self.local_corrections = local_corrections
        self.started = started
        self.trace: list[dict[str, Any]] = []
        self.candidates: dict[str, dict[str, Any]] = {}
        self.held_back_history: dict[str, dict[str, Any]] = {}
        self.probes: set[tuple[str, str, bool]] = set()
        self.derived = copy.deepcopy(self.request_snapshot)
        self.root = Path(self.request_snapshot["repo_scope"])
        from anisguard.controller.context_controller_library import prepare_source_scope

        scope_started = time.perf_counter()
        self.source_scope = prepare_source_scope(
            str(self.root), self.request_snapshot, max_bytes=8192, limit=10
        )
        self.trace.append(
            {
                "stage": "source_scope_acquisition",
                "ms": (time.perf_counter() - scope_started) * 1000,
            }
        )
        self.library_enabled = self.source_scope["status"] != "off"
        self.native_scope_supported = "source_scope_filter_v1" in getattr(
            self.native, "capabilities", ()
        )
        if self.source_scope["status"] == "ready" and not self.native_scope_supported:
            self.source_scope = {
                **self.source_scope,
                "status": "unavailable",
                "allowed_paths": {},
                "reason": "native_source_scope_capability_unavailable",
            }
        self.allowed_source_paths = dict(self.source_scope.get("allowed_paths") or {})
        self.source_candidate_limit = min(100, max(10, len(self.allowed_source_paths)))
        self.source_scope.update(
            source_candidate_limit=self.source_candidate_limit,
            selection_limit=self.cfg["max_candidates"],
            auxiliary_memory_status="available"
            if self.native_scope_supported or not self.library_enabled
            else "unavailable_requires_scoped_native",
        )
        self.source_candidate_ids: set[str] = set()
        self.source_activation_samples: list[frozenset] = []
        self.community_coverage: dict = {"status": "not_requested"}
        self.source_plan_supported = "source_plan_v1" in getattr(
            self.native, "capabilities", ()
        )
        self.source_plan: dict | None = None
        self.source_priorities: list[dict] = []
        self.required_source_ids: list[str] = []
        self.source_selection: dict[str, Any] = {
            "status": "not_requested",
            "native_plan_supported": self.source_plan_supported,
            "queries": [],
            "queries_omitted": 0,
            "relation_scope": {"status": "not_requested"},
            "decision": {"recorded": False, "reason": "not_requested"},
        }
        self.guidance_mode = self.cfg["task_guidance"]
        self.task_context = (
            _current_task_context(
                self.root, _foreground_request_text(self.request_snapshot)
            )
            if self.guidance_mode != "off"
            else None
        )

    def stage(self, name: str, began: float, **details: Any) -> None:
        self.trace.append(
            {
                "stage": name,
                "ms": (time.perf_counter() - began) * 1000,
                "state_version": digest(self.derived),
                **details,
            }
        )

    def deadline(self) -> None:
        if time.perf_counter() - self.started > self.cfg["timeout_s"]:
            raise ControllerError("Experimental controller deadline exceeded")

    def render_remaining(self) -> float:
        allowance = self.cfg["timeout_s"] - (time.perf_counter() - self.started)
        if self.runtime is not None:
            allowance = min(allowance, self.runtime.remaining())
        if allowance <= 0:
            raise ControllerError(
                "Experimental controller deadline exceeded before rendering"
            )
        return allowance

    @cached_property
    def source_obligation(self) -> dict:
        # Planning and source-graph discovery share the same literal request
        # and declaration. The native evidence read still verifies freshness.
        return _targeted_source_obligation(self.request_snapshot)

    def prepare_source_plan(self, query: str, filters: dict) -> dict:
        if self.source_plan is not None:
            return self.source_plan
        seeds = _source_plan_seeds(
            query,
            self.source_scope,
            self.allowed_source_paths,
            self.source_obligation["locator"],
            self.native,
            self.cfg["max_candidates"],
            self.runtime,
            self.root,
        )
        base, self.source_priorities = _source_relation_plan(
            self.root,
            seeds,
            self.source_scope.get("mode") == "auto",
            self.source_obligation["declaration"],
            self.allowed_source_paths if "allowed_paths" in filters else None,
            self.source_selection,
        )
        decision = None
        if self.runtime is not None:
            base, decision = self.runtime.source_retrieval_plan(
                base, native=self.native
            )
            if self.runtime.personal_context.get("source_decision_persistence_enabled"):
                learning = self.runtime.engine.learning_for(
                    self.runtime.ack.get("developer_profile_id")
                )
                if learning is not None:
                    self.source_selection["decision"] = learning.record_source_decision(
                        decision
                    )
                else:
                    self.source_selection["decision"] = {
                        "recorded": False,
                        "reason": "learning_disabled",
                    }
            else:
                self.source_selection["decision"] = {
                    "recorded": False,
                    "reason": "process_capture_disabled",
                }
        else:
            self.source_selection["decision"] = {
                "recorded": False,
                "reason": "standalone_fixed_baseline",
            }
        self.source_plan = base
        self.source_selection.update(
            status="planned",
            strategy=base["strategy"],
            shadow_strategy=base.get("shadow_strategy"),
            policy_status=decision.get("status") if decision else "fixed_baseline",
            propensity=decision.get("propensity") if decision else 1.0,
            model_version=decision.get("model_version")
            if decision
            else "source-selection-fixed-v1",
            seed_count=len(seeds),
            required_anchor_count=sum(
                a.get("required", False) for a in base["anchors"]
            ),
        )
        return self.source_plan

    def retrieve(self, query: str, tier: str, requirement: str | None = None) -> None:
        self.deadline()

        def source_suppressed():
            marker = (query, "source_suppressed", False)
            if marker not in self.probes:
                self.probes.add(marker)
                self.stage(
                    "retrieval_eligibility_gap",
                    time.perf_counter(),
                    requirement=requirement,
                    source="repository_library",
                    reason=self.source_scope.get("reason", self.source_scope["status"]),
                )

        operations = (
            _retrieval_operations(
                tier,
                self.source_scope,
                self.allowed_source_paths,
                self.native_scope_supported,
                source_suppressed,
            )
            if self.library_enabled
            else [(tier, {})]
        )
        for actual_tier, filters in operations:
            marker = (query, actual_tier, bool(filters.get("memory_only")))
            if marker in self.probes:
                continue
            self.probes.add(marker)
            t = time.perf_counter()
            remaining = self.cfg["timeout_s"] - (time.perf_counter() - self.started)
            kwargs = {"deadline_s": remaining} if self.runtime is not None else {}
            kwargs.update(filters)
            limit = (
                self.source_candidate_limit
                if "allowed_paths" in filters
                else self.cfg["max_candidates"]
            )
            if actual_tier == "source" and self.source_plan_supported:
                kwargs["source_plan"] = self.prepare_source_plan(query, filters)
            query_started = time.perf_counter()
            found = self.native.retrieve(query, tier=actual_tier, limit=limit, **kwargs)
            query_ms = (time.perf_counter() - query_started) * 1000
            if actual_tier == "source" and "source_plan" in kwargs:
                _record_native_source_selection(
                    self.native,
                    self.runtime,
                    query_ms,
                    self.required_source_ids,
                    self.source_selection,
                )
            elif actual_tier == "source":
                self.source_selection["status"] = "native_plan_unavailable"
            _merge_retrieved_evidence(
                found,
                self.root,
                self.derived,
                requirement,
                self.local_corrections,
                self.candidates,
                self.held_back_history,
                self.source_candidate_ids if actual_tier == "source" else None,
                self.allowed_source_paths if "allowed_paths" in filters else None,
            )
            self.observe_source_activations(actual_tier, found)
            self.stage(
                "scoped_retrieval",
                t,
                query=query,
                tier=actual_tier,
                candidate_count=len(found),
                requirement=requirement,
                native_ms=query_ms,
                source_scope_bound="allowed_paths" in filters,
                memory_only=filters.get("memory_only", False),
            )

    def gather(self, plans: list[dict[str, Any]]) -> None:
        _retrieve_reviewed_references(
            self.derived, self.root, self.guidance_mode, self.retrieve
        )
        available = (
            set().union(*(_roles(c, self.derived) for c in self.candidates.values()))
            if self.candidates
            else set()
        )
        for plan in plans:
            if self.task_context is not None and plan["id"] == "task_state":
                # Canonical orientation is a verified structured view. Generic
                # lexical matches cannot replace it with helper declarations.
                continue
            if plan["id"] == "runtime_adoption" and not any(
                OBSERVATION_ROLES.get(o["kind"]) == "runtime_adoption"
                for o in _active_observations(self.derived)
            ):
                self.stage(
                    "retrieval_eligibility_gap",
                    time.perf_counter(),
                    requirement=plan["id"],
                    reason=(
                        "no eligible referenced runtime observation; "
                        "source code cannot substitute"
                    ),
                )
                continue
            if plan["id"] in available and plan["id"] not in {
                "current_source",
                "tests",
            }:
                self.stage(
                    "retrieval_reference_coverage",
                    time.perf_counter(),
                    requirement=plan["id"],
                )
                continue
            if plan["id"] == "tests":
                self.gather_test(plan)
                continue
            self.retrieve(plan["query"], plan["tier"], plan["id"])
            if plan["id"] == "current_source" and plan.get("source_locator"):
                self.retrieve(plan["source_locator"], "source", "current_source")
            elif (
                plan["id"] == "current_source"
                and self.library_enabled
                and self.source_scope["status"] == "ready"
            ):
                self.retrieve(
                    str(self.root / self.source_scope["active_path"]) + ":1",
                    "source",
                    "current_source",
                )

    def gather_test(self, plan: dict) -> None:
        status = self.source_scope["status"]
        target = plan.get("test_target")
        if (
            target is not None
            and status == "ready"
            and (
                self.allowed_source_paths.get(target["path"]) != target["source_sha256"]
            )
        ):
            plan.update(test_target=None, test_locator=None)
        if not plan.get("test_locator") and status in {"ready", "lexical_fallback"}:
            started = time.monotonic()
            allowed = self.allowed_source_paths if status == "ready" else None
            deadline = started + min(0.35, self.render_remaining() / 3)
            target = _discover_test_target(self.derived, allowed, deadline)
            if target:
                plan.update(test_target=target, test_locator=_test_locator_for(target))
            self.stage(
                "decisive_test_selection",
                started,
                source_scope=status,
                locator=plan.get("test_locator"),
            )
        self.retrieve(plan.get("test_locator") or plan["query"], "source", "tests")

    def make_plans(self, ids):
        request = self.derived
        context = request.get("host_context", {})
        if context.get("active_task") and re.fullmatch(
            r"\s*(?:please\s+)?explain\s+(?:the\s+)?same\s+"
            r"(?:path|function|method|code|implementation)[.!?\s]*",
            foreground_text(request),
            re.I,
        ):
            # The owner explicitly refers to the active code path. Recover
            # its evidence obligations from scoped locators, while keeping
            # foreground intent and action authority unchanged.
            ids = list(ids)
            if self.source_obligation["locator"]:
                ids.append("current_source")
            if _literal_test_target(request, allowed_paths=self.test_scope()):
                ids.append("tests")
        return _plans(
            ids,
            request,
            include_task_state=self.guidance_mode != "off",
            test_scope=self.test_scope(),
            source_obligation=self.source_obligation,
        )

    def test_scope(self):
        if self.source_scope["status"] in {"off", "lexical_fallback"}:
            return None
        return self.allowed_source_paths

    def observe_source_activations(self, tier, found):
        if tier != "source" or len(self.source_activation_samples) >= 16:
            return
        if not (self.source_plan or {}).get("relations"):
            return
        self.source_activation_samples.append(
            frozenset(
                (
                    _relative(self.candidates[item["id"]], self.root),
                    item["source_sha256"],
                )
                for item in found
                if item["id"] in self.source_candidate_ids
            )
        )

    def community_pack(self, plans, selected, groups):
        relations = (self.source_plan or {}).get("relations", [])
        if not any(p["id"] == "current_source" for p in plans):
            return selected
        if not relations:
            self.community_coverage = {"status": "no_verified_relationships"}
            return selected
        from anisguard.controller.context_controller_graph import (
            pack_source_communities,
        )

        preserved = _protected_community_evidence(self, plans, selected, groups)
        native_rows = [
            self.candidates[identifier]
            for identifier in sorted(self.source_candidate_ids)
        ]
        selected, coverage = pack_source_communities(
            self.root,
            native_rows,
            relations,
            self.source_activation_samples,
            selected,
            preserved,
            self.source_scope.get("active_path"),
            self.cfg["max_candidates"],
        )
        self.community_coverage = coverage
        return selected

    def choose(self, plans):
        return _choose(
            list(self.candidates.values()),
            plans,
            self.derived,
            self.cfg["max_candidates"],
            protected_ids=self.required_source_ids,
            source_anchors=(self.source_plan or {}).get("anchors", []),
            source_priorities=self.source_priorities,
        )


def _ground_controller_request(acquisition):
    from anisguard.controller.context_controller_policy import (
        contrast_check,
        extract_features,
        interpret,
    )

    cfg = acquisition.cfg
    derived = acquisition.derived
    runtime = acquisition.runtime
    acquisition.stage(
        "eligibility",
        acquisition.started,
        request_hash=digest(acquisition.request_snapshot),
        configuration_id=digest(cfg),
        allowed_scope=str(acquisition.root),
    )
    if cfg["order"] == "recall_first" and acquisition.task_context is None:
        acquisition.retrieve(acquisition.request_snapshot["text"][:500], "all")
    t = time.perf_counter()
    features = extract_features(derived)
    interpretations = interpret(
        derived, features, tuple(acquisition.candidates.values())
    )
    acquisition.stage(
        "grounded_situation",
        t,
        features=features,
        alternatives=len(interpretations),
        extraction="actual_bounded_cues_and_reviewed_observations",
    )
    if cfg["contrast"]:
        t = time.perf_counter()
        contrast = contrast_check(derived, features, interpretations)
        features = {**features, **contrast.get("features", {})}
        acquisition.stage("contrast", t, result=contrast)
    if runtime is not None:
        runtime.set_deadline(acquisition.started + cfg["timeout_s"])
        runtime.prepare_context(derived, features, interpretations)
    return features, interpretations


def _wanted_controller_requirements(acquisition, features, policy):
    from anisguard.controller.context_controller_policy import predict_requirements

    cfg = acquisition.cfg
    runtime = acquisition.runtime
    derived = acquisition.derived
    wanted = predict_requirements(features, policy=policy, kind=cfg["policy"])
    if runtime is not None:
        wanted = runtime.plan(derived, features, wanted)
    return wanted


def _initial_controller_plans(acquisition, features, policy):
    from anisguard.controller.context_controller_policy import (
        extract_features,
        predict_requirements,
    )

    t = time.perf_counter()
    wanted = _wanted_controller_requirements(acquisition, features, policy)
    if acquisition.task_context is not None:
        request_snapshot = acquisition.request_snapshot
        # Background may justify the return point, but cannot replace another
        # explicit question in this turn with a status-only plan.
        foreground = {
            **request_snapshot,
            "text": _foreground_request_text(request_snapshot),
        }
        foreground_features = extract_features(foreground)
        other_question = any(
            foreground_features.get(key) is True
            for key in (
                "asks_source",
                "asks_tests",
                "asks_prior",
                "asks_live",
                "asks_settings",
                "asks_action",
                "debugging",
            )
        )
        wanted = (
            list(
                dict.fromkeys(
                    [
                        *wanted,
                        *predict_requirements(foreground_features, kind="rules"),
                        "task_state",
                    ]
                )
            )
            if other_question
            else ["task_state"]
        )
    plans = acquisition.make_plans(wanted)
    acquisition.stage(
        "conditional_requirements",
        t,
        requirements=[p["id"] for p in plans],
        policy_version=policy.get("version", digest(policy))
        if policy
        else "explicit-rules-v1",
    )
    acquisition.gather(plans)
    return plans


def _revise_reviewed_task_phases(
    acquisition, features, interpretations, plans, policy, revisions
):
    from anisguard.controller.context_controller_policy import (
        contrast_check,
        extract_features,
        interpret,
    )

    candidates = acquisition.candidates
    cfg = acquisition.cfg
    guidance_mode = acquisition.guidance_mode
    derived = acquisition.derived
    request_snapshot = acquisition.request_snapshot
    root = acquisition.root
    runtime = acquisition.runtime
    # A reviewed task record may resolve a formerly unknown phase. This is a
    # new observation revision, never a training update or an arbitrary source
    # instruction. Unrelated candidate identities survive replanning.
    for candidate in tuple(candidates.values()):
        if len(revisions) >= cfg["max_revisions"]:
            break
        if guidance_mode == "off" or "task_state" not in _roles(candidate, derived):
            continue
        match = re.search(
            r"(?im)^\s*(?:context[- ]phase|phase)\s*:\s*"
            r"(planning|review|debugging|implementation)\b",
            candidate["content"],
        )
        if not match:
            continue
        if match.group(1) == features.get("phase"):
            continue
        # An observation may reopen an inferred phase; it cannot override a
        # literal current-turn instruction to plan/review or implement.
        if re.search(
            r"(?i)\b(?:plan only|planning only|design only|do not implement|"
            r"implement now|during (?:planning|review|implementation))\b",
            foreground_text(request_snapshot),
        ):
            continue
        old = {p["id"] for p in plans}
        observation = {
            "id": "derived-phase-" + candidate["id"][:40],
            "kind": "task_phase",
            "text": match.group(1),
            "repo_scope": str(root),
            "reviewed": True,
            "revision": 1,
            "evidence_refs": [candidate["path"]],
        }
        derived["observations"].append(observation)
        features = extract_features(derived)
        features["phase"] = match.group(1)
        if match.group(1) in {"planning", "review"}:
            features["planning_only"] = True
        interpretations = interpret(derived, features, tuple(candidates.values()))
        if cfg["contrast"]:
            contrast = contrast_check(derived, features, interpretations)
            features = {**features, **contrast.get("features", {})}
        if runtime is not None:
            runtime.prepare_context(derived, features, interpretations)
        plans = acquisition.make_plans(
            _wanted_controller_requirements(acquisition, features, policy)
        )
        revisions.append(
            {
                "trigger": "reviewed_task_record_resolved_phase",
                "source_id": candidate["id"],
                "phase": match.group(1),
                "invalidated_requirements": sorted(old - {p["id"] for p in plans}),
                "retained_candidate_ids": sorted(candidates),
            }
        )
        acquisition.gather(plans)
    return features, interpretations, plans


def _protected_community_evidence(acquisition, plans, selected, groups):
    """Reserve correction, exact anchors and each role before optional diversity."""
    mandatory = {plan["id"] for plan in plans}
    protected = set(acquisition.required_source_ids)
    for group in groups:
        protected.update(group["current_ids"])
        protected.update(group["historical_ids"])
    result = []
    for identifier in selected:
        roles = _plan_roles(
            acquisition.candidates[identifier], plans, acquisition.derived
        )
        if identifier in protected or roles & mandatory:
            result.append(identifier)
            mandatory.difference_update(roles)
    return result


def _select_controller_evidence(
    acquisition, features, interpretations, plans, revisions
):
    candidates = acquisition.candidates
    cfg = acquisition.cfg
    derived = acquisition.derived
    runtime = acquisition.runtime
    native = acquisition.native
    acquisition.deadline()
    t = time.perf_counter()
    selected, groups = acquisition.choose(plans)
    protected = selected.copy()
    if runtime is not None:
        selected = runtime.select(
            derived,
            features,
            interpretations,
            plans,
            list(candidates.values()),
            selected,
            groups,
            native,
        )
        # Reacquire only new obligations; unrelated valid evidence survives.
        for _ in range(max(0, cfg["max_revisions"] - len(revisions))):
            added = sorted(runtime.pending_joint_requirements)
            if not added:
                break
            retained = sorted(candidates)
            plans = acquisition.make_plans(
                list(dict.fromkeys([p["id"] for p in plans] + added))
            )
            acquisition.gather([p for p in plans if p["id"] in added])
            revisions.append(
                {
                    "trigger": "joint_evidence_reopened_meaning",
                    "added_requirements": added,
                    "retained_candidate_ids": retained,
                }
            )
            selected, groups = acquisition.choose(plans)
            protected = selected.copy()
            selected = runtime.select(
                derived,
                features,
                interpretations,
                plans,
                list(candidates.values()),
                selected,
                groups,
                native,
            )
        if runtime.pending_joint_requirements:
            protected = None
            plans = acquisition.make_plans(
                list(
                    dict.fromkeys(
                        [p["id"] for p in plans]
                        + sorted(runtime.pending_joint_requirements)
                    )
                ),
            )
            revisions.append(
                {
                    "trigger": "joint_revision_allowance_exhausted",
                    "unresolved_requirements": sorted(
                        runtime.pending_joint_requirements
                    ),
                    "retained_candidate_ids": sorted(candidates),
                }
            )
    if acquisition.required_source_ids:
        # Optional numerical selectors cannot discard the caller/callee chain.
        # Current correction bodies retain first claim on the item allowance.
        if protected is None:
            protected, _ = acquisition.choose(plans)
        historical = {i for group in groups for i in group["historical_ids"]}
        current = {i for group in groups for i in group["current_ids"]}
        selected = list(
            dict.fromkeys(
                protected + [i for i in selected if i not in historical - current]
            )
        )[: cfg["max_candidates"]]
    selected = acquisition.community_pack(plans, selected, groups)
    acquisition.stage(
        "dependency_selection", t, selected_ids=selected, correction_groups=groups
    )
    return plans, selected, groups


def _reserve_evidence_bytes(evidence_max_bytes, header, task_context, library_enabled):
    # Mandatory focus/return guards must fit even at the 2 KiB packet setting.
    # Allocate their bounded envelope before spending the remainder on evidence.
    footer_reserve = min(1024, evidence_max_bytes - len(header.encode()) - 512)
    task_reserve = 0
    if task_context is not None:
        section, _ = _append_task_context(
            "",
            task_context,
            evidence_max_bytes - len(header.encode()) - footer_reserve - 512,
        )
        task_reserve = len(section.encode())
    source_scope_reserve = 0
    if library_enabled:
        source_scope_reserve = max(
            0,
            min(
                4096,
                evidence_max_bytes // 4,
                evidence_max_bytes
                - len(header.encode())
                - footer_reserve
                - task_reserve
                - 512,
            ),
        )
    native_budget = (
        evidence_max_bytes
        - len(header.encode())
        - footer_reserve
        - task_reserve
        - source_scope_reserve
    )
    return footer_reserve, source_scope_reserve, native_budget


def _render_safe_controller_evidence(
    acquisition, header, native_budget, token_saver, plans, selected, groups, revisions
):
    candidates = acquisition.candidates
    library_enabled = acquisition.library_enabled
    native = acquisition.native
    request_snapshot = acquisition.request_snapshot
    derived = acquisition.derived
    root = acquisition.root
    source_plan = acquisition.source_plan
    source_priorities = acquisition.source_priorities
    runtime = acquisition.runtime
    if library_enabled and any(identifier not in candidates for identifier in selected):
        raise ControllerError("Source-scoped selection contains unacquired evidence")
    if native_budget < 512:
        raise ControllerError(
            "No safe evidence budget remains after owner context/status"
        )
    t = time.perf_counter()
    render_kwargs = {}
    focus_locators = (
        next((p.get("source_locator") for p in plans if p.get("source_locator")), None),
        next((p.get("test_locator") for p in plans if p.get("test_locator")), None),
    )
    focus_lines = _focus_lines(
        list(candidates.values()), selected, request_snapshot, focus_locators
    )
    source_anchors = (source_plan or {}).get("anchors", [])
    anchor_focus = _required_anchor_focus(
        selected, candidates, source_anchors, focus_locators, root
    )
    focus_lines = {**focus_lines, **anchor_focus}
    priority_id = _priority_source_focus(
        selected,
        candidates,
        source_priorities,
        source_anchors,
        plans,
        root,
        focus_lines,
    )
    if runtime is not None:
        render_kwargs = {
            "deadline_s": runtime.remaining(),
            "focus_lines": {
                **runtime.focus_lines(derived, list(candidates.values()), selected),
                **focus_lines,
            },
        }
    elif focus_lines:
        render_kwargs = {"focus_lines": focus_lines}
    protected_windows = list(source_anchors) + list(source_priorities)
    protected_windows.extend(
        plan["source_declaration"] for plan in plans if plan.get("source_declaration")
    )
    packet_inputs = {
        "root": root,
        "groups": groups,
        "protected": protected_windows,
        "plans": plans,
    }

    def render_and_assess(selected):
        rendered = _render_controller_evidence(
            native,
            foreground_text(request_snapshot)[:500],
            selected,
            candidates,
            groups,
            priority_id,
            max_bytes=native_budget,
            max_lines=_MAX_RENDER_LINES,
            render_kwargs=render_kwargs,
            remaining=acquisition.render_remaining,
            token_saver=token_saver,
            packet_inputs=packet_inputs,
        )
        packet = header + rendered["packet"]
        assessment = _assess(
            packet,
            rendered,
            list(candidates.values()),
            plans,
            derived,
            token_saver=token_saver,
        )
        return packet, rendered, assessment

    packet, rendered, assessment = render_and_assess(selected)
    # If a historical selection ever survives without its correction body,
    # regenerate through the native renderer with that history held back.
    unsafe = {
        identifier
        for group in groups
        if not set(group["current_ids"]) & set(assessment["delivered_lines"])
        for identifier in group["historical_ids"]
    }
    if unsafe & set(assessment["delivered_ids"]):
        selected = [i for i in selected if i not in unsafe]
        packet, rendered, assessment = render_and_assess(selected)
        revisions.append(
            {
                "trigger": "historical_body_without_current_correction",
                "held_back_ids": sorted(unsafe),
                "retained_candidate_ids": selected,
            }
        )
    assessment.update(rendered.get("assessment_metadata", {}))
    _record_community_delivery(acquisition, assessment, selected, packet)
    acquisition.stage(
        "safe_rendering",
        t,
        packet_bytes=len(packet.encode()),
        native_packet_bytes=rendered.get("packet_bytes"),
        emitted=rendered.get("emitted", []),
    )
    return packet, assessment, selected


def _community_delivery(acquisition, assessment, selected, packet):
    from collections import Counter

    coverage = acquisition.community_coverage
    if coverage["status"] != "selected":
        return coverage
    selected_ids = set(selected)
    delivered = Counter()
    selected_paths = Counter()
    for identifier in selected_ids & acquisition.source_candidate_ids:
        candidate = acquisition.candidates[identifier]
        path = _relative(candidate, acquisition.root)
        selected_paths[path] += 1
        delivered[path] += len(assessment["delivered_lines"].get(identifier, ()))
    bodies = _body_lines(packet)
    packet_paths = {
        path: bodies.get(path, bodies.get(str(acquisition.root / path), []))
        for path in delivered
    }
    communities = [
        {
            **row,
            "representative_selected": row["representative"] in selected_ids,
            "selected_windows": sum(selected_paths[path] for path in row["paths"]),
            "delivered_lines": sum(delivered[path] for path in row["paths"]),
            "delivered_source_text_bytes": sum(
                len(text.encode("utf-8"))
                for path in row["paths"]
                for _, text in packet_paths.get(path, [])
            ),
        }
        for row in coverage["communities"]
    ]
    return {
        **coverage,
        "communities": communities,
        "represented_communities": sum(
            bool(row["delivered_lines"]) for row in communities
        ),
    }


def _record_community_delivery(acquisition, assessment, selected, packet):
    coverage = _community_delivery(acquisition, assessment, selected, packet)
    acquisition.source_selection["community_coverage"] = coverage
    if acquisition.runtime is not None:
        acquisition.runtime.observe_community_delivery(coverage)


def _assess_controller_source(
    acquisition,
    packet,
    assessment,
    features,
    plans,
    selected,
    groups,
    source_scope_reserve,
    token_saver,
):
    root = acquisition.root
    candidates = acquisition.candidates
    source_anchors = (acquisition.source_plan or {}).get("anchors", [])
    source_selection = acquisition.source_selection
    _assess_corrections(
        assessment,
        acquisition.derived,
        features,
        groups,
        acquisition.local_corrections,
        acquisition.held_back_history,
    )
    acquired_count, delivered_count, unmatched_anchors, not_delivered = (
        _required_source_delivery(
            assessment,
            candidates,
            selected,
            acquisition.source_candidate_ids,
            acquisition.required_source_ids,
            source_anchors,
            source_selection,
            root,
        )
    )
    _record_required_source_coverage(
        assessment,
        candidates,
        acquisition.source_candidate_ids,
        source_anchors,
        plans,
        source_selection,
        root,
        unmatched_anchors,
        not_delivered,
    )
    return _append_source_scope(
        packet,
        assessment,
        plans,
        acquisition.source_scope,
        source_selection,
        acquired_count,
        delivered_count,
        acquisition.library_enabled,
        source_scope_reserve,
        token_saver,
    )


def _withhold_handoff_for_genesis(section, receipt, genesis):
    handoff = receipt.get("handoff", {})
    if handoff.get("status") != "verified" or (
        genesis.get("status") == "available"
        and genesis.get("sha256") == handoff["genesis_sha256"]
    ):
        return section, receipt

    raw = section.encode("utf-8")
    boundary = handoff["packet_utf8_bytes"]
    # The handoff is the first part of this section. Retain its independent
    # history suffix only when the recorded byte boundary still verifies.
    if hashlib.sha256(raw[:boundary]).hexdigest() == handoff["packet_sha256"]:
        history = raw[boundary:]
    else:
        history = b""
    return history.decode("utf-8"), {
        **receipt,
        "packet_utf8_bytes": len(history),
        "packet_sha256": hashlib.sha256(history).hexdigest(),
        "handoff": {
            "status": "unavailable",
            "reason": "handoff_genesis_unavailable_or_changed",
            "request_id": handoff["request_id"],
        },
    }


def _deliver_controller_sections(
    acquisition,
    packet,
    assessment,
    foundation,
    genesis,
    conversation_evidence,
    delivery_limits,
    footer_reserve,
):
    from context_controller_contract import packet_sections

    task_context = acquisition.task_context
    root = acquisition.root
    trace = acquisition.trace
    guidance_mode = acquisition.guidance_mode
    runtime = acquisition.runtime
    request_snapshot = acquisition.request_snapshot
    conversation_section, conversation_receipt = conversation_evidence
    evidence_max_bytes = acquisition.cfg["max_bytes"]
    if task_context is not None:
        packet, task_context = _deliver_task_context(
            root,
            packet,
            task_context,
            assessment,
            evidence_max_bytes - footer_reserve,
        )
    assessment["genesis"] = genesis
    if conversation_receipt is not None:
        conversation_section, conversation_receipt = _withhold_handoff_for_genesis(
            conversation_section, conversation_receipt, genesis
        )
        conversation_receipt = _record_conversation_delivery(
            assessment,
            trace,
            conversation_receipt,
            delivery_limits,
            evidence_max_bytes,
        )
    assessment["task_guidance"] = {
        "mode": guidance_mode,
        "source": runtime.ack.get("task_guidance_source", "controller_configuration")
        if runtime is not None
        else "request_configuration",
        "automatic_task_lookup": task_context is not None,
        "applies_to_current_request": task_context is not None
        and _wants_current_task_context(foreground_text(request_snapshot)),
        "current_request_takes_priority": True,
    }
    from anisguard.controller.context_controller_graph import active_goal_boundary

    assessment["goal_boundary"] = active_goal_boundary(request_snapshot)
    assessment["goal_boundary"]["component_evidence_status"] = (
        "gaps_remain" if assessment["gaps"] else "requested_surfaces_delivered"
    )
    if guidance_mode != "off":
        _read_active_focus(assessment, root, runtime)
    assessment["goal_boundary"]["component_evidence_status"] = (
        "gaps_remain" if assessment["gaps"] else "requested_surfaces_delivered"
    )
    footer, suggested_action = _delivery_footer(assessment, footer_reserve)
    packet += footer
    if len(packet.encode()) > evidence_max_bytes:
        raise ControllerError("Native packet exceeded the declared evidence budget")
    packet, sections = packet_sections(
        {
            "evidence": packet,
            "continuity": conversation_section,
            "foundation": foundation,
        },
        delivery_limits,
    )
    return (
        packet,
        sections,
        task_context,
        conversation_receipt,
        footer,
        suggested_action,
    )


def _controller_delivery_limits(
    evidence_max_bytes, conversation_receipt, delivery_limits
):
    from context_controller_contract import delivery_budget

    if delivery_limits is None:
        continuity_cap = (conversation_receipt or {}).get(
            "effective_maximum_packet_bytes", 0
        )
        delivery_limits = delivery_budget(evidence_max_bytes, continuity_cap)
    if delivery_limits != delivery_budget(
        evidence_max_bytes, delivery_limits.get("continuity_max_bytes")
    ):
        raise ControllerError("Delivery limits differ from frozen evidence controls")
    return delivery_limits


def _freeze_controller_policy(policy_kind, policy, repo_scope):
    if policy_kind == "learned" and policy is None:
        raise ControllerError("Learned policy must be explicitly selected by version")
    if policy is not None and policy.get("repo_scope") not in {
        None,
        repo_scope,
    }:
        raise ControllerError("Foreign policy snapshot scope")
    return digest(policy) if policy is not None else None


def _compare_controller_shadow(request, request_snapshot, cfg, native, policy, started):
    baseline = run_controller(
        request,
        {**cfg, "mode": "isolated", "policy": "rules", "contrast": False},
        native,
    )
    remaining = cfg["timeout_s"] - (time.perf_counter() - started)
    if remaining < 0.1:
        raise ControllerError("Shadow comparison exhausted its total deadline")
    shadow = run_controller(
        request, {**cfg, "mode": "isolated", "timeout_s": remaining}, native, policy
    )
    return {
        "schema_version": 1,
        "mode": "shadow",
        "request": request_snapshot,
        "packet": baseline["packet"],
        "baseline": baseline,
        "shadow": shadow,
        "total_ms": (time.perf_counter() - started) * 1000,
        "host_delivery": "not_performed",
        "policy_updated": False,
        "note": (
            "Baseline is the experimental explicit-rule path; "
            "production host remains untouched."
        ),
    }


def _run_controller(
    request: dict[str, Any],
    config: dict[str, Any],
    native: Any,
    policy: dict[str, Any] | None = None,
    *,
    runtime: Any = None,
    conversation_evidence: tuple[str, dict[str, Any] | None] = ("", None),
    delivery_limits: dict | None = None,
) -> dict[str, Any]:
    """Assemble context; optional decision logging follows frozen capture controls."""
    started = time.perf_counter()
    request_snapshot: dict[str, Any] = dict(validate_request(request))
    local_corrections = request_local_corrections(request_snapshot)
    cfg = validate_config(config)
    token_saver = cfg.get("packet_profile") == "token_saver"
    conversation_section, conversation_receipt = conversation_evidence
    evidence_max_bytes = cfg["max_bytes"]
    delivery_limits = _controller_delivery_limits(
        evidence_max_bytes,
        conversation_receipt,
        delivery_limits,
    )
    foundation, genesis = _prepare_project_foundation(
        request_snapshot["repo_scope"], delivery_limits
    )
    if Path(native.repo).resolve() != Path(request_snapshot["repo_scope"]):
        raise ControllerError("Native provider is bound to a different repository")
    policy_before = _freeze_controller_policy(
        cfg["policy"], policy, request_snapshot["repo_scope"]
    )
    if cfg["mode"] == "shadow":
        return _compare_controller_shadow(
            request, request_snapshot, cfg, native, policy, started
        )

    acquisition = _EvidenceAcquisition(
        request_snapshot, cfg, native, runtime, local_corrections, started
    )
    revisions: list[dict[str, Any]] = []
    features, interpretations = _ground_controller_request(acquisition)
    plans = _initial_controller_plans(acquisition, features, policy)
    features, interpretations, plans = _revise_reviewed_task_phases(
        acquisition,
        features,
        interpretations,
        plans,
        policy,
        revisions,
    )
    plans, selected, groups = _select_controller_evidence(
        acquisition,
        features,
        interpretations,
        plans,
        revisions,
    )
    header = _packet_header(
        request_snapshot,
        features,
        evidence_max_bytes,
        meaning=runtime.meaning if runtime is not None else None,
        token_saver=token_saver,
    )
    footer_reserve, source_scope_reserve, native_budget = _reserve_evidence_bytes(
        evidence_max_bytes,
        header,
        acquisition.task_context,
        acquisition.library_enabled,
    )
    packet, assessment, selected = _render_safe_controller_evidence(
        acquisition,
        header,
        native_budget,
        token_saver,
        plans,
        selected,
        groups,
        revisions,
    )
    t = time.perf_counter()
    packet = _assess_controller_source(
        acquisition,
        packet,
        assessment,
        features,
        plans,
        selected,
        groups,
        source_scope_reserve,
        token_saver,
    )
    packet, sections, task_context, conversation_receipt, footer, suggested_action = (
        _deliver_controller_sections(
            acquisition,
            packet,
            assessment,
            foundation,
            genesis,
            (conversation_section, conversation_receipt),
            delivery_limits,
            footer_reserve,
        )
    )
    if policy is not None and digest(policy) != policy_before:
        raise ControllerError("Inference mutated the frozen policy")
    acquisition.stage(
        "emitted_packet_assessment",
        t,
        gaps=assessment["gaps"],
        packet_bytes=len(packet.encode()),
        status_bytes=len(footer.encode()),
    )
    acquisition.deadline()
    result = {
        "schema_version": 1,
        "mode": cfg["mode"],
        "request": acquisition.request_snapshot,
        "configuration": cfg,
        "configuration_id": digest({"config": cfg, "policy": policy_before}),
        "task_guidance": dict(assessment["task_guidance"]),
        "source_library": acquisition.source_scope,
        "source_selection": acquisition.source_selection,
        "features": features,
        "interpretations": interpretations,
        "requirements": plans,
        "candidates": list(acquisition.candidates.values()),
        "selected_ids": selected,
        "packet": packet,
        "packet_sections": sections,
        "genesis": genesis,
        "assessment": assessment,
        "suggested_next_action": suggested_action,
        "trace": acquisition.trace,
        "revisions": revisions,
        "state_version": digest(acquisition.derived),
        "policy_version": policy.get("version", digest(policy))
        if policy
        else "explicit-rules-v1",
        "policy_updated": False,
        "diagnostic": False,
        "total_ms": (time.perf_counter() - started) * 1000,
        "provider_startup_ms": getattr(acquisition.native, "startup_ms", None),
        "timing_scope": (
            "total_ms includes request stages and native I/O after provider startup; "
            "provider_startup_ms is separate"
        ),
        "host_delivery": "not_performed",
        "action_execution": "not_performed",
    }
    if task_context is not None:
        result["repository_task_context"] = task_context
    if "active_interruption" in assessment:
        result["active_interruption"] = assessment["active_interruption"]
    if conversation_receipt is not None:
        result["conversation_context"] = conversation_receipt
    if runtime is not None:
        runtime.finish(result)
        result["total_ms"] = (time.perf_counter() - started) * 1000
        acquisition.deadline()
    return result


def main(argv: list[str] | None = None) -> int:
    cli_started = time.perf_counter()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--request", type=Path, required=True)
    parser.add_argument("--config", type=Path)
    parser.add_argument("--policy", type=Path)
    parser.add_argument("--native", type=Path, required=True)
    parser.add_argument("--mode", choices=("isolated", "shadow"), required=True)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args(argv)
    try:
        from anisguard.controller.context_controller_native import NativeEvidence

        request: dict[str, Any] = dict(
            validate_request(json.loads(args.request.read_text()))
        )
        config = json.loads(args.config.read_text()) if args.config else {}
        config["mode"] = args.mode
        config = dict(validate_config(config))
        policy = json.loads(args.policy.read_text()) if args.policy else None
        with NativeEvidence(
            args.native, Path(request["repo_scope"]), timeout=config["timeout_s"]
        ) as native:
            result = run_controller(request, config, native, policy)
        result["cli_elapsed_ms"] = (time.perf_counter() - cli_started) * 1000
        serialized = (
            json.dumps(result, indent=2, ensure_ascii=False, allow_nan=False) + "\n"
        )
        if args.output:
            target = scoped_path(Path(request["repo_scope"]), str(args.output))
            if target.exists():
                raise ControllerError(
                    "Refusing to overwrite an existing experiment result"
                )
            target.parent.mkdir(parents=True, exist_ok=True)
            with target.open("x") as stream:
                stream.write(serialized)
        else:
            print(serialized, end="")
    except (ValueError, RuntimeError, OSError) as error:
        print(
            json.dumps({"schema_version": 1, "state": "refused", "error": str(error)})
        )
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
