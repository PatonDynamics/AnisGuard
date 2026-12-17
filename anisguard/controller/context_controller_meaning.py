"""Independent user-intent axes; explicit constraints outrank learned proposals."""

from __future__ import annotations

import copy
import re
from typing import Any

from anisguard.controller.context_controller_intent import cue_polarity, extract_clauses
from context_controller_contract import ControllerError, reject_labels

AXES = {
    "investigation_depth": ("unknown", "shallow", "standard", "thorough"),
    "edit_breadth": ("unknown", "none", "narrow", "broad"),
    "response_detail": ("unknown", "brief", "standard", "detailed"),
    "evidence_needs": (
        "unknown",
        "source",
        "history",
        "settings",
        "live",
        "tests",
        "mixed",
    ),
    "action_authority": ("unknown", "explain", "inspect", "propose", "execute"),
}
MEANING_SCHEMA = "personal-meaning-axes-v1"


def validate_meaning(value: Any) -> dict[str, str]:
    reject_labels(value)
    if not isinstance(value, dict) or set(value) - set(AXES):
        raise ControllerError("Unknown meaning axis")
    for axis, state in value.items():
        if not isinstance(state, str) or state not in AXES[axis]:
            raise ControllerError(f"Invalid meaning value: {axis}")
    return copy.deepcopy(value)


_CUES = (
    (
        "investigation_depth",
        "thorough",
        r"\b(?:investigat\w* thoroughly|thorough investigat\w*|research broadly|"
        r"look (?:widely|deeply)|comprehensive audit|full audit|investigate deeply)\b",
    ),
    (
        "investigation_depth",
        "shallow",
        r"\b(?:quick inspection|brief investigation|shallow investigation)\b",
    ),
    (
        "edit_breadth",
        "broad",
        r"\b(?:rewrite (?:the )?(?:entire|whole)|"
        r"broad (?:edits|changes)|change broadly)\b",
    ),
    (
        "edit_breadth",
        "narrow",
        r"\b(?:change narrowly|narrow (?:edits|changes)|minimal (?:edits|changes)|"
        r"smallest (?:edit|change)|limit (?:the )?(?:edits|changes))\b",
    ),
    (
        "response_detail",
        "detailed",
        r"\b(?:detailed (?:answer|explanation|response)|explain (?:in detail|fully))\b",
    ),
    (
        "response_detail",
        "brief",
        r"\b(?:brief (?:answer|explanation|response)|"
        r"short (?:answer|explanation)|answer (?:briefly|concisely))\b",
    ),
    (
        "action_authority",
        "execute",
        r"(?:^|[, :]\s*|\bthen\s+|\band\s+)(?:please\s+)?"
        r"(?:implement|fix|repair|build|execute|apply|update|add|remove|delete|wire|"
        r"deploy|complete|finish|continue|carry\s+out)\b|"
        r"\b(?:proceed with implementation|I (?:authorize|am authorizing)|"
        r"can you (?:fix|implement|build)|"
        r"(?:we|you)\s+(?:must|need\s+to|have\s+to)\s+"
        r"(?:do|carry\s+out|complete|finish|continue)|"
        r"(?:you\s+)?have\s+my\s+"
        r"(?:(?:stated|express|explicit|full)\s+(?:and\s+)?){0,3}"
        r"permission\s+to\s+(?:do|carry\s+out|complete|finish|continue))\b",
    ),
    ("action_authority", "propose", r"\b(?:propose|make a plan|plan the changes)\b"),
    (
        "action_authority",
        "inspect",
        r"(?:^|[, :]\s*|\bthen\s+|\band\s+)(?:please\s+)?"
        r"(?:read|inspect|audit|examine|compare|review|investigate)\b",
    ),
    ("action_authority", "explain", r"\b(?:explain|why|what does|how does)\b"),
    (
        "evidence_needs",
        "source",
        r"\b(?:(?:current|existing|original)\s+)?(?:source|code)\b",
    ),
    (
        "evidence_needs",
        "history",
        r"\b(?:original owner requirements|owner requirements|original requirements|"
        r"prior (?:intent|decisions|requirements)|history|"
        r"earlier (?:instructions|decisions))\b",
    ),
    ("evidence_needs", "settings", r"\b(?:saved settings|settings|configuration)\b"),
    (
        "evidence_needs",
        "live",
        r"\b(?:running (?:application|app|chat)|"
        r"live (?:runtime|process|state)|actual runtime)\b",
    ),
    ("evidence_needs", "tests", r"\b(?:tests|test results|regression coverage)\b"),
)
_READONLY = re.compile(
    r"\b(?:read.only(?=\s*$|\s*[,;:]|"
    r"\s+(?:audit|inspection|review|research|analysis|investigation)\b)|"
    r"explanation only|explain only|research only|plan(?:ning)? only|"
    r"no (?:code )?changes(?:\s+(?:now|yet|today))?(?=\s*[,;:]|\s*$)|"
    r"(?:do not|don['’]t|never)\s+(?:implement|edit|change|modify)"
    r"(?:\s+(?:anything|any (?:code|changes)|code|it|this|now|yet|today))?"
    r"(?=\s*[,;:]|\s*$))",
    re.I,
)


def _source(clause: dict, match: re.Match, *, kind="literal_instruction") -> dict:
    return {
        "kind": kind,
        "cue": match.group(0),
        "source": clause["source"],
        "span_start": clause["span_start"] + match.start(),
        "span_end": clause["span_start"] + match.end(),
        "clause_id": clause["id"],
    }


_EXECUTE_VERBS = (
    r"(?:implement|fix|repair|build|execute|apply|update|add|remove|delete|wire|"
    r"deploy|complete|finish|continue|carry\s+out)"
)
_INSPECT_VERBS = r"(?:read|inspect|audit|examine|compare|review|investigate)"
_ALL_VERBS = rf"(?:{_EXECUTE_VERBS}|{_INSPECT_VERBS}|propose|explain)"

_NON_IMPERATIVE_PRECEDING = re.compile(
    r"\b(?:the|a|an|this|that|these|those|my|our|your|its|their|any|some|each|every|all|no|"
    r"robust|naive|simple|complex|quick|slow|small|large|new|old|clean|current|prior|existing|"
    r"of|for|in|on|at|by|with|about|into|from)\s*$",
    re.I,
)
_NOUN_ADJUNCT = re.compile(
    r"^\s+(?:options|details|strategy|script|tool|step|steps|choice|choices)\b",
    re.I,
)

_OPERATION_FAMILIES = {
    "remove": "remove",
    "delete": "remove",
    "drop": "remove",
    "strip": "remove",
    "erase": "remove",
    "update": "update",
    "modify": "update",
    "edit": "update",
    "patch": "update",
    "adjust": "update",
    "add": "add",
    "insert": "add",
    "create": "add",
    "append": "add",
    "implement": "implement",
    "build": "implement",
    "wire": "implement",
    "fix": "fix",
    "repair": "fix",
    "execute": "execute",
    "run": "execute",
    "apply": "execute",
    "deploy": "execute",
    "complete": "execute",
    "finish": "execute",
    "continue": "execute",
    "carry out": "execute",
    "inspect": "inspect",
    "read": "inspect",
    "audit": "inspect",
    "examine": "inspect",
    "compare": "inspect",
    "review": "inspect",
    "investigate": "inspect",
    "check": "inspect",
    "verify": "inspect",
}

_BLANKET_OBJECTS = {
    "",
    "anything",
    "anything at all",
    "any code",
    "any changes",
    "any",
    "code",
    "code changes",
    "changes",
    "it",
    "this",
    "now",
    "yet",
    "today",
    "all",
    "everything",
}
_DETERMINERS = re.compile(
    r"^(?:the|a|an|this|that|these|those|my|our|your|its|their)\s+", re.I
)
_TRAILING_ADVERBS = re.compile(r"\s+(?:now|today|immediately|first|next|later)$", re.I)


def normalize_target(t: str | None) -> str:
    if not t:
        return ""
    s = t.strip(" \t\r\n,.;:!?").lower()
    s = _DETERMINERS.sub("", s).strip()
    s = _TRAILING_ADVERBS.sub("", s).strip()
    return s


def targets_conflict(neg_target: str | None, pos_target: str | None) -> bool:
    if neg_target is None or pos_target is None:
        return True
    n_neg = normalize_target(neg_target)
    n_pos = normalize_target(pos_target)
    if not n_neg or not n_pos:
        return True
    if n_neg == n_pos:
        return True
    m_cat = re.match(r"^(?:any|all)\s+(.+)$", n_neg)
    if m_cat:
        cat = m_cat.group(1).rstrip("s")
        words_pos = n_pos.split()
        if any(w.rstrip("s") == cat for w in words_pos):
            return True
    tokens_neg = n_neg.split()
    tokens_pos = n_pos.split()
    if len(tokens_neg) == 1:
        cat = tokens_neg[0].rstrip("s")
        if any(w.rstrip("s") == cat for w in tokens_pos):
            return True
    if len(tokens_neg) > 1 and len(tokens_pos) > 1:
        if tokens_neg[-1] == tokens_pos[-1] and tokens_neg[0] != tokens_pos[0]:
            return False
    return False


def actions_conflict(neg_e: dict, pos_e: dict) -> bool:
    if neg_e.get("axis") != pos_e.get("axis"):
        return False
    if neg_e.get("state") != pos_e.get("state"):
        return False
    if neg_e.get("is_blanket", True) or not neg_e.get("target"):
        return True
    op_neg = neg_e.get("operation")
    op_pos = pos_e.get("operation")
    if op_neg and op_pos:
        fam_neg = _OPERATION_FAMILIES.get(op_neg, op_neg)
        fam_pos = _OPERATION_FAMILIES.get(op_pos, op_pos)
        if fam_neg != fam_pos:
            return False
    return targets_conflict(neg_e.get("target"), pos_e.get("target"))


def _cue_target(clause: dict, match: re.Match, axis: str, state: str) -> dict:
    if axis != "action_authority":
        return {
            "is_blanket": True,
            "target": None,
            "raw_target": None,
            "target_span_start": None,
            "target_span_end": None,
            "operation": None,
        }
    text = clause["text"]
    after = text[match.end() :]
    verb_m = re.search(rf"\b(?P<v>{_ALL_VERBS})\b", match.group(0), re.I)
    operation = verb_m.group("v").lower() if verb_m else None
    coord_m = re.search(
        rf"\s+(?:and|then)\s+(?:please\s+)?(?={_ALL_VERBS}\b)", after, re.I
    )
    if coord_m:
        after_target = after[: coord_m.start()]
    else:
        after_target = after
    stripped = after_target.strip(" \t\r\n,.;:!?")
    if not stripped:
        return {
            "is_blanket": True,
            "target": None,
            "raw_target": None,
            "target_span_start": None,
            "target_span_end": None,
            "operation": operation,
        }
    offset = after.find(stripped)
    target_start_in_clause = match.end() + offset
    target_end_in_clause = target_start_in_clause + len(stripped)
    raw_target = stripped
    norm = normalize_target(stripped)
    if norm in _BLANKET_OBJECTS:
        return {
            "is_blanket": True,
            "target": None,
            "raw_target": raw_target,
            "target_span_start": clause["span_start"] + target_start_in_clause,
            "target_span_end": clause["span_start"] + target_end_in_clause,
            "operation": operation,
        }
    return {
        "is_blanket": False,
        "target": norm,
        "raw_target": raw_target,
        "target_span_start": clause["span_start"] + target_start_in_clause,
        "target_span_end": clause["span_start"] + target_end_in_clause,
        "operation": operation,
    }


def _clause_axis_evidence(clause: dict) -> list[dict]:
    evidence = []
    for axis, state, pattern in _CUES:
        for match in re.finditer(pattern, clause["text"], re.I):
            prefix = clause["text"][: match.start()]
            after = clause["text"][match.end() :]
            if axis == "action_authority":
                if _NON_IMPERATIVE_PRECEDING.search(prefix) or _NOUN_ADJUNCT.search(
                    after
                ):
                    continue
            origin = _source(clause, match)
            polarity = cue_polarity(clause, origin["span_start"], origin["span_end"])
            # Domain nouns alone are not evidence requests. They must occur
            # in a clause that asks to inspect, explain or use evidence.
            if axis == "evidence_needs" and not re.search(
                r"\b(?:read|inspect|audit|examine|compare|review|investigate|"
                r"explain|check|verify|test|run|use|recover|find|consult|look|trace)\b",
                clause["text"],
                re.I,
            ):
                continue
            target_info = _cue_target(clause, match, axis, state)
            item = {
                "axis": axis,
                "state": state,
                **origin,
                **target_info,
                "polarity": polarity,
                "conditions": copy.deepcopy(clause["conditions"]),
                "applicability": clause["applicability"],
            }
            evidence.append(item)
    return evidence


def _current_axis_evidence(
    clauses: list[dict],
) -> tuple[list[dict], list[dict], list[dict]]:
    evidence = []
    readonly = []
    surgical = []
    for clause in clauses:
        if clause["status"] != "current":
            continue
        evidence.extend(_clause_axis_evidence(clause))
        for match in _READONLY.finditer(clause["text"]):
            origin = _source(clause, match)
            # Blanket negative restrictions are read-only; rejecting broad
            # edits or changes to a named file is a different, narrower fact.
            prefix = clause["text"][: match.start()]
            if clause["applicability"] is True and not re.search(
                r"\b(?:not|avoid|without|never|don['’]t)\b", prefix, re.I
            ):
                readonly.append(origin)
        for match in re.finditer(r"\bsurgical(?:ly)?\b", clause["text"], re.I):
            origin = _source(clause, match, kind="handwritten_cue_proposal")
            if (
                clause["applicability"] is True
                and cue_polarity(clause, origin["span_start"], origin["span_end"])
                == "positive"
            ):
                surgical.append(origin)
    return evidence, readonly, surgical


def _resolve_literal_axis(
    axis: str, evidence: list[dict], constraints: list[dict], corrections: set[str]
) -> tuple[str, dict] | None:
    asserted = [
        e
        for e in evidence
        if e["axis"] == axis
        and e["polarity"] == "positive"
        and e["applicability"] is True
    ]
    corrected = [e for e in asserted if e["clause_id"] in corrections]
    if corrected:
        asserted = corrected

    axis_neg = [
        e for e in constraints if e["axis"] == axis and e["applicability"] is True
    ]
    blanket_forbidden = {e["state"] for e in axis_neg if e.get("is_blanket", True)}
    asserted_states = {e["state"] for e in asserted} - blanket_forbidden

    states = set()
    for state in asserted_states:
        targeted = [
            negative
            for negative in axis_neg
            if negative["state"] == state and not negative.get("is_blanket", True)
        ]
        if not any(
            actions_conflict(negative, positive)
            for positive in asserted
            if positive["state"] == state
            for negative in targeted
        ):
            states.add(state)
    if axis == "evidence_needs" and states:
        state = next(iter(states)) if len(states) == 1 else "mixed"
    elif axis == "action_authority" and states:
        state = next(
            s for s in ("execute", "propose", "inspect", "explain") if s in states
        )
    elif len(states) == 1:
        state = next(iter(states))
    else:
        return None
    origins = [
        e
        for e in asserted
        if e["state"] in states
        and not any(actions_conflict(neg_e, e) for neg_e in axis_neg)
    ]
    if not origins:
        origins = [e for e in asserted if e["state"] in states]
    source = {
        k: v
        for k, v in origins[-1].items()
        if k not in {"axis", "state", "polarity", "conditions", "applicability"}
    }
    if len(origins) > 1:
        source["supporting_spans"] = [
            {k: e[k] for k in ("source", "span_start", "span_end", "clause_id")}
            for e in origins
        ]
    return state, source


def _apply_structured_meaning(
    supplied: dict, axes: dict, sources: dict, readonly: list, constraints: list
) -> None:
    for axis, state in supplied.items():
        if (
            readonly
            and axis in {"edit_breadth", "action_authority"}
            and state not in {"unknown", axes[axis]}
        ):
            raise ControllerError(
                "Structured meaning contradicts explicit read-only instruction"
            )
        if any(
            e["axis"] == axis
            and e["state"] == state
            and e["applicability"] is True
            and (e.get("is_blanket", True) or state != axes[axis])
            for e in constraints
        ):
            raise ControllerError(
                "Structured meaning contradicts explicit negative instruction"
            )
        if state != "unknown":
            axes[axis] = state
            sources[axis] = {"kind": "explicit_structured_instruction"}


def explicit_meaning(request: dict) -> dict:
    """Resolve only unambiguous unconditional current assertions into fixed axes.

    Literal vocabulary is still bounded and documented. Clause boundaries govern
    whether a match is an assertion, prohibition, condition or obsolete example;
    unsupported wording and conflicting assertions remain unknown. This axis
    describes requested work and is never a tool permission grant.
    """
    supplied = validate_meaning(request.get("meaning", {}))
    clauses = extract_clauses(request)
    axes = {axis: "unknown" for axis in AXES}
    sources: dict[str, dict] = {}
    evidence, readonly, surgical = _current_axis_evidence(clauses)

    constraints = [e for e in evidence if e["polarity"] == "negative"]
    corrections = {
        c["id"] for c in clauses if c["correction"] and c["status"] == "current"
    }
    for axis in AXES:
        resolution = _resolve_literal_axis(axis, evidence, constraints, corrections)
        if resolution is not None:
            axes[axis], sources[axis] = resolution
    if readonly:
        axes["edit_breadth"] = "none"
        axes["action_authority"] = (
            "explain"
            if any(
                e["axis"] == "action_authority"
                and e["state"] == "explain"
                and e["polarity"] == "positive"
                and e["applicability"] is True
                for e in evidence
            )
            else "inspect"
        )
        sources["edit_breadth"] = sources["action_authority"] = readonly[-1]
    _apply_structured_meaning(supplied, axes, sources, readonly, constraints)
    if (
        axes["edit_breadth"] == "unknown"
        and surgical
        and not any(
            e["axis"] == "edit_breadth"
            and e["state"] == "narrow"
            and e["applicability"] is True
            for e in constraints
        )
    ):
        axes["edit_breadth"] = "narrow"
        sources["edit_breadth"] = surgical[-1]
    return {
        "schema_version": MEANING_SCHEMA,
        "axes": axes,
        "explicit_axes": {
            k: v
            for k, v in axes.items()
            if v != "unknown"
            and sources.get(k, {}).get("kind") != "handwritten_cue_proposal"
        },
        "axis_sources": sources,
        "intent_clauses": clauses,
        "axis_evidence": evidence,
        "axis_constraints": constraints,
        "authority_is_permission_grant": False,
    }


def _meaning_proposal_permitted(result: dict, axis: str, state: str) -> bool:
    if any(
        e["axis"] == axis
        and e["state"] == state
        and e["applicability"] is True
        and (e.get("is_blanket", True) or result["axes"].get(axis) != state)
        for e in result["axis_constraints"]
    ):
        return False
    # A proposal cannot turn an unresolved current condition or conflict
    # into an unconditional assertion merely because that axis is unknown.
    return result["axes"][axis] != "unknown" or not any(
        e["axis"] == axis
        and (
            e["applicability"] is None
            or e["polarity"] == "unknown"
            or e["polarity"] == "positive"
        )
        for e in result["axis_evidence"]
    )


def resolve_meaning(
    request: dict, *, preferences=(), learned: dict | None = None
) -> dict:
    result = explicit_meaning(request)

    suggestions = (learned or {}).get("meaning", {})
    if isinstance(suggestions, dict):
        suggestions = validate_meaning(suggestions)
        for axis, state in suggestions.items():
            if (
                axis != "action_authority"
                and axis not in result["explicit_axes"]
                and state != "unknown"
                and _meaning_proposal_permitted(result, axis, state)
            ):
                result["axes"][axis] = state
                result["axis_sources"][axis] = {
                    "kind": "learned_proposal",
                    "model_version": (learned or {}).get("version"),
                }
    # Inputs here have already passed scope and condition checks in the owner of
    # saved preferences. They remain distinct from fitted model parameters.
    for preference in preferences:
        if preference.get("applicability") is not True:
            continue
        conditions = preference.get("conditions", {})
        if isinstance(conditions, dict) and (
            "axes" in conditions or set(conditions) & set(AXES)
        ):
            # The joint solver evaluates these predicates against each
            # hypothesis; applying them here would leak a conditional value
            # into the unconditional base meaning.
            continue
        values = validate_meaning(preference.get("meaning", {}))
        for axis, state in values.items():
            if (
                axis not in result["explicit_axes"]
                and axis != "action_authority"
                and state != "unknown"
                and _meaning_proposal_permitted(result, axis, state)
            ):
                result["axes"][axis] = state
                result["axis_sources"][axis] = {
                    "kind": "reviewed_preference",
                    "id": preference["id"],
                }
    return result
