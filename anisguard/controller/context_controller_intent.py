"""Bounded literal clause evidence for current instructions.

This is a conservative structural reader, not a general language model. It keeps
unresolved conditions and ambiguous polarity visible instead of claiming to have
resolved them. Offsets are Python string offsets in the named original source.
"""

from __future__ import annotations

import copy
import hashlib
import re
from functools import lru_cache

from context_controller_contract import ControllerError, reject_labels


def foreground_text(request: dict) -> str:
    """Select the host's foreground boundary without reading prose headings."""
    context = request.get("host_context")
    if isinstance(context, dict) and isinstance(context.get("current_request"), str):
        return context["current_request"]
    if isinstance(request.get("current_request"), str):
        return request["current_request"]
    text = request.get("text", "")
    return text if isinstance(text, str) else ""


def verification_terms(text: str) -> tuple[set[str], set[str]]:
    """Project foreground test wording into literal and companion search terms."""
    words = re.findall(r"[a-z0-9]+", text.casefold()[:350])
    literal = set(words) - {
        "a",
        "an",
        "and",
        "are",
        "does",
        "for",
        "from",
        "how",
        "in",
        "is",
        "it",
        "of",
        "on",
        "or",
        "show",
        "test",
        "tests",
        "the",
        "to",
        "trace",
        "what",
        "when",
        "where",
        "which",
        "with",
    }
    companions: set[str] = set()
    if "httplistener" in literal or {"http", "listener"} <= literal:
        companions.update(("httplistener", "loopback", "binding"))
    if {"write", "request"} <= literal or {"protected", "mutation"} <= literal:
        companions.update(
            (
                "post",
                "token",
                "authentication",
                "authorization",
                "route",
                "dispatch",
                "reject",
            )
        )
    return literal, companions - literal


_NEGATION = re.compile(
    r"\b(?:not|never|no|avoid|without|neither|nor|don['’]t|doesn['’]t|"
    r"shouldn['’]t|mustn['’]t|can['’]t|cannot|won['’]t)\b",
    re.I,
)
_CONDITION = re.compile(
    r"\b(?:only\s+(?:if|when|after)|provided\s+that|in\s+case|"
    r"if|unless|when|once|until)\b",
    re.I,
)
_DEFERRED = re.compile(
    r"^\s*(?:later\b|in\s+the\s+future\b|next\s+session\b|at\s+a\s+later\s+(?:time|date|point|stage)\b|"
    r"deferred\b)",
    re.I,
)
_HISTORY = re.compile(
    r"^\s*(?:previously\b|earlier\b|in the past\b|last time\b|"
    r"(?:the\s+)?(?:old|previous|earlier)\s+(?:request|instruction|requirement|goal)\b|"
    r"(?:I|we|you|the agent|the assistant)\s+(?:(?:previously|earlier)\s+)?"
    r"(?:said|asked|requested|wanted|wrote|thought)\b|history\s*:)",
    re.I,
)
_CORRECTION = re.compile(
    r"^\s*(?:correction\b|actually\b|I\s+(?:now\s+)?"
    r"(?:correct|replace|withdraw|retract)\b)|"
    r"\b(?:that|this|it|the above)\s+(?:is|was|has been)\s+superseded\b",
    re.I,
)
_INTERROGATIVE_LEAD = re.compile(
    r"^\s*(?:is|are|was|were|do|does|did|can|could|should|would|will|"
    r"what|why|how|where|when|which|who|whom|whose|have|has|had)\b",
    re.I,
)
_SUPERSESSION = re.compile(
    r"\b(?:superseded|retracted|withdrawn|no longer applies|no longer current)\b",
    re.I,
)
_BOUNDARY = re.compile(
    r"[.!?;\n]+|\b(?:but|however|yet|whereas)\b|"
    r"\b(?:instead of|rather than|instead)\b|"
    r",\s*(?=and\s+others\s+if\b)|"
    r",\s*(?=(?:now|today|later|in\s+the\s+future)\b)",
    re.I,
)


def _identity(prefix: str, source: str, text: str, start: int, end: int) -> str:
    material = f"{source}\0{text}\0{start}:{end}".encode("utf-8")
    return prefix + hashlib.sha256(material).hexdigest()[:20]


def _quoted_ranges(text: str) -> list[tuple[int, int]]:
    """Quoted examples, code and block quotes cannot become current orders."""
    ranges = []
    # An unfinished fence is quoted through the end, rather than executable prose.
    for match in re.finditer(r"```[\s\S]*?(?:```|\Z)|~~~[\s\S]*?(?:~~~|\Z)", text):
        ranges.append(match.span())
    for pattern in (
        r"(?m)^\s*>[^\n]*",
        r"`[^`\n]*(?:`|\n|\Z)",
    ):
        for match in re.finditer(pattern, text):
            ranges.append(match.span())
    pairs = {'"': '"', "“": "”", "'": "'", "‘": "’"}
    position = 0
    while position < len(text):
        opening = text[position]
        if opening not in pairs or (
            opening == "'" and position and text[position - 1].isalnum()
        ):
            position += 1
            continue
        stop = position + 1
        while stop < len(text) and text[stop] != "\n":
            if text[stop] == pairs[opening] and not (
                opening in {"'", "‘"}
                and text[stop - 1].isalnum()
                and stop + 1 < len(text)
                and text[stop + 1].isalnum()
            ):
                stop += 1
                break
            stop += 1
        ranges.append((position, stop))
        position = stop
    # Merge overlaps so quote boundaries remain disjoint, including fenced code.
    merged: list[tuple[int, int]] = []
    for start, end in sorted(ranges):
        if merged and start <= merged[-1][1]:
            merged[-1] = (merged[-1][0], max(end, merged[-1][1]))
        else:
            merged.append((start, end))
    return merged


def _trim(text: str, start: int, end: int) -> tuple[int, int]:
    while start < end and text[start].isspace():
        start += 1
    while end > start and text[end - 1].isspace():
        end -= 1
    return start, end


def _conditions(text: str, source: str, start: int, end: int) -> list[dict]:
    result = []
    for match in _CONDITION.finditer(text, start, end):
        # The conditional predicate ends at the consequent, when that boundary
        # is explicit. A postfix condition extends to the sentence boundary.
        boundary = re.search(r",|\bthen\b", text[match.end() : end], re.I)
        stop = match.end() + boundary.start() if boundary else end
        a, b = _trim(text, match.start(), stop)
        result.append(
            {
                "text": text[a:b],
                "source": source,
                "span_start": a,
                "span_end": b,
                "marker": match.group(0).lower(),
            }
        )
    return result


def cue_polarity(clause: dict, start: int, end: int) -> str:
    """Classify a cue's local syntactic polarity, leaving double negatives open.

    Commas end a negative scope only for the following cue; conjunctions keep
    it, so 'do not implement and deploy' cannot authorize the second verb.
    """
    text = clause["text"]
    local = start - clause["span_start"]
    prefix = text[:local]
    prefix = prefix[prefix.rfind(",") + 1 :]
    # Match offsets belong to the original prefix. Slice once after finding
    # the last valid boundary, so an earlier conjunction cannot shift a later
    # "except" past its prohibition.
    contrast_end = 0
    for contrast_match in re.finditer(
        r"\b(?:but|however|instead|yet|except|and)\b", prefix, re.I
    ):
        if contrast_match.group(0).lower() != "and" or not any(
            neg.group(0).lower() != "avoid"
            for neg in _NEGATION.finditer(prefix[: contrast_match.start()])
        ):
            contrast_end = contrast_match.end()
    prefix = prefix[contrast_end:]
    negatives = [
        neg
        for neg in _NEGATION.finditer(prefix)
        if neg.group(0).lower() != "without"
        # "Without" normally excludes the whole following noun/gerund phrase,
        # including modifiers such as "regression tests". Exempt only a literal
        # non-negating preface followed by an imperative in this cue's span.
        or not re.match(
            r"^\s*(?:delay|hesitation|further\s+ado)\s+"
            r"(?:(?:please|just|then)\s+)?"
            r"(?:run|fix|repair|change|build|execute|apply|update|add|remove|"
            r"wire|check|inspect|explain|implement|validate|test)\b",
            prefix[neg.end() :] + text[local : end - clause["span_start"]],
            re.I,
        )
    ]
    cue = text[local : end - clause["span_start"]]
    negatives += list(_NEGATION.finditer(cue))
    if re.search(r"\bnot\s+(?:only|necessarily|always)\b", prefix, re.I):
        return "unknown"
    if len(negatives) > 1:
        return "unknown"
    suffix = text[end - clause["span_start"] :]
    if re.match(
        r"\s+(?:(?:is|are|was|were)\s+)?(?:not\b|forbidden\b|prohibited\b|"
        r"disallowed\b|unacceptable\b|off limits\b)",
        suffix,
        re.I,
    ):
        return "unknown" if negatives else "negative"
    return "negative" if negatives else "positive"


@lru_cache(maxsize=64)
def _source_clauses_cached(text: str, source: str) -> tuple[dict, ...]:
    quoted = _quoted_ranges(text)
    mask, connector, points, boundary_spans = _clause_boundaries(text, quoted)
    clauses = []
    sentence_spans = _visible_sentence_spans(mask, len(text))
    sentence_index = 0
    history_seen = False
    for a, b in zip(points, points[1:]):
        if (a, b) in boundary_spans:
            continue
        start, end = _trim(text, a, b)
        if start == end:
            continue
        is_quoted = any(a <= start and end <= b for a, b in quoted)
        while (
            sentence_index + 1 < len(sentence_spans)
            and start > sentence_spans[sentence_index][1]
        ):
            sentence_index += 1
        parent_start, parent_end = sentence_spans[sentence_index]
        value = text[start:end]
        sentence_text = text[parent_start:parent_end].strip()
        ends_with_question = (
            parent_end < len(text) and text[parent_end : parent_end + 1] == "?"
        )
        interrogative = not is_quoted and (
            ends_with_question
            or bool(_INTERROGATIVE_LEAD.match(value))
            or bool(_INTERROGATIVE_LEAD.match(sentence_text))
        )
        conditions = _local_clause_conditions(
            text, mask, source, start, end, value, is_quoted
        )
        historical = bool(_HISTORY.search(value)) and not is_quoted
        preceding = connector.get(a, "")
        target = preceding in {"instead of", "rather than"} and not interrogative
        explicit_correction = (
            not is_quoted
            and not historical
            and not interrogative
            and bool(_CORRECTION.search(value))
        )
        correction = explicit_correction
        if not interrogative and (
            preceding == "instead"
            or (re.match(r"(?:now|today)\b", value, re.I) and history_seen)
        ):
            correction = not is_quoted
        item = {
            "id": _identity("request-clause-", source, text, start, end),
            "source": source,
            "text": value,
            "span_start": start,
            "span_end": end,
            "sentence_start": parent_start,
            "sentence_end": parent_end,
            "quoted": is_quoted,
            "historical": historical,
            "interrogative": interrogative,
            "explicit_correction": explicit_correction,
            "conditions": conditions,
            "applicability": None if conditions else True,
            "correction": correction,
            "supersedes": [],
            "status": "quoted"
            if is_quoted
            else "superseded"
            if target
            else "historical"
            if historical
            else "current",
        }
        item["polarity"] = cue_polarity(item, start, end)
        _link_clause_history(clauses, item, value, target)
        clauses.append(item)
        history_seen = history_seen or historical
    return tuple(clauses)


def _source_clauses(text: str, source: str) -> list[dict]:
    return [
        {
            **item,
            "conditions": [dict(c) for c in item["conditions"]],
            "supersedes": list(item["supersedes"]),
        }
        for item in _source_clauses_cached(text, source)
    ]


def _clause_boundaries(text, quoted):
    # Mask quoted punctuation while retaining character offsets.
    visible = list(text)
    for start, end in quoted:
        visible[start:end] = " " * (end - start)
    mask = "".join(visible)
    boundaries = list(_BOUNDARY.finditer(mask))
    cuts = {0, len(text)}
    connector = {}
    for match in boundaries:
        cuts.update(match.span())
        connector[match.end()] = match.group(0).strip().lower()
    for start, end in quoted:
        cuts.update((start, end))
    points = sorted(cuts)
    boundary_spans = {match.span() for match in boundaries}
    return mask, connector, points, boundary_spans


def _visible_sentence_spans(mask, text_length):
    sentence_start = 0
    sentence_spans = []
    for match in re.finditer(r"[.!?;\n]+", mask):
        sentence_spans.append((sentence_start, match.start()))
        sentence_start = match.end()
    sentence_spans.append((sentence_start, text_length))
    return sentence_spans


def _local_clause_conditions(text, mask, source, start, end, value, is_quoted):
    # A contrast boundary ends the preceding conditional scope. Copying all
    # conditions from the parent sentence onto every clause made an early
    # "when" silently neutralise later instructions after "but". Conditions
    # inside this clause still govern it, including postfix forms such as
    # "deploy only if tests pass".
    conditions = _conditions(mask, source, start, end)
    # Keep original wording after using the mask for syntax boundaries.
    for condition in conditions:
        condition["text"] = text[condition["span_start"] : condition["span_end"]]
    deferred_m = _DEFERRED.match(value)
    if deferred_m and not is_quoted:
        d_start = start + deferred_m.start()
        d_end = start + deferred_m.end()
        conditions.append(
            {
                "text": text[d_start:d_end].strip(),
                "source": source,
                "span_start": d_start,
                "span_end": d_end,
                "marker": deferred_m.group(0).strip().lower(),
            }
        )
    return conditions


def _link_clause_history(clauses, item, value, target):
    if target and clauses and not item["quoted"] and not item.get("interrogative"):
        old = clauses[-1]
        if (
            not old["quoted"]
            and not old["historical"]
            and not old.get("interrogative")
            and old["sentence_start"] == item["sentence_start"]
        ):
            # Only elevate an inline "instead of / rather than" contrast to a
            # request-local correction when the clause explicitly signals a
            # correction/retraction (e.g. "Correction: use X instead of Y").
            # Ordinary design requirements ("Derive X instead of hardcoding Y")
            # still keep the rejected clause marked superseded for polarity
            # without emitting a false-positive correction record.
            if old.get("explicit_correction") or old.get("correction"):
                old["correction"] = True
                old["supersedes"].append(item["id"])
    if (
        item["correction"]
        and clauses
        and not item["conditions"]
        and not item.get("interrogative")
    ):
        previous = next(
            (
                c
                for c in reversed(clauses)
                if not c["quoted"] and not c.get("interrogative")
            ),
            None,
        )
        if previous and (
            _SUPERSESSION.search(value) or re.match(r"(?:now|today)\b", value, re.I)
        ):
            previous["status"] = "superseded"
            item["supersedes"].append(previous["id"])


def extract_clauses(request: dict) -> list[dict]:
    """Preserve current literal clauses and separate explicit constraint sources."""
    if not isinstance(request, dict):
        raise ControllerError("Intent request must be an object")
    reject_labels(request)
    clauses = _source_clauses(foreground_text(request), "current_request")
    constraints = request.get("constraints", [])
    if not isinstance(constraints, list) or not all(
        isinstance(c, str) for c in constraints
    ):
        raise ControllerError("Intent constraints must be strings")
    for index, constraint in enumerate(constraints):
        clauses.extend(_source_clauses(constraint, f"constraints[{index}]"))
    return clauses


def request_local_corrections(request: dict) -> list[dict]:
    """Explicit foreground corrections are transient evidence, never reviewed data."""
    clauses = extract_clauses(request)
    indexed = {clause["id"]: clause for clause in clauses}
    text = foreground_text(request)
    result = []
    for clause in clauses:
        if (
            clause["source"] != "current_request"
            or not clause["correction"]
            or clause["status"] != "current"
            or clause["quoted"]
            or clause["historical"]
        ):
            continue
        start, end = clause["span_start"], clause["span_end"]
        targets = [indexed[x] for x in clause["supersedes"] if x in indexed]
        if targets and all(
            t["sentence_start"] == clause["sentence_start"] for t in targets
        ):
            start, end = _trim(text, clause["sentence_start"], clause["sentence_end"])
        result.append(
            {
                "id": _identity(
                    "request-correction-", "current_request", text, start, end
                ),
                "kind": "current_request_correction",
                "source": "current_request",
                "text": text[start:end],
                "span_start": start,
                "span_end": end,
                "conditions": copy.deepcopy(clause["conditions"]),
                "applicability": clause["applicability"],
                "reviewed": False,
                "supersedes": list(clause["supersedes"]),
                "superseded_clauses": [
                    {
                        key: target[key]
                        for key in ("id", "source", "text", "span_start", "span_end")
                    }
                    for target in targets
                ],
            }
        )
    return result
